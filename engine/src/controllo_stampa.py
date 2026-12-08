"""Il controllo dei file di stampa, prima che vadano a Lulu.

Lulu controlla le misure, non l'aspetto: un numero di pagina a 2 mm dal
taglio, un'immagine sgranata o un font non incorporato passano il suo
controllo ed escono storti dalla tipografia. Questi sono i controlli fatti a
mano sul libro di Elena (dicembre 2026), resi automatici: formato con
l'abbondanza, numero di pagine, font, distanza del testo dal taglio,
risoluzione delle immagini, dorso della copertina.

Le coordinate: pypdfium2 dà i caratteri nello spazio della pagina PDF, lo
stesso del TrimBox. Nell'interno il TrimBox è il formato A5 (l'abbondanza sta
fuori, a coordinate negative); nella copertina il PDF non dichiara il taglio e
il TrimBox coincide con il foglio intero, quindi l'abbondanza si toglie a mano.
"""

from pathlib import Path

ABBONDANZA = 3.175
A5 = (148.0, 210.0)
MM = 25.4 / 72
DISTANZA_MIN_INTERNO = 4.0   # mm dal taglio: la lama può scostarsi di qualche mm
DISTANZA_MIN_COPERTINA = 6.0
DPI_MIN = 300
PAGINE_MIN = 32


def _font_non_incorporati(percorso: Path) -> list[str]:
    import pypdf

    mancanti = set()
    for pagina in pypdf.PdfReader(str(percorso)).pages:
        risorse = pagina.get("/Resources") or {}
        for font in (risorse.get("/Font") or {}).values():
            font = font.get_object()
            descr = font.get("/FontDescriptor")
            if descr is None and "/DescendantFonts" in font:
                descr = font["/DescendantFonts"][0].get_object().get("/FontDescriptor")
            descr = descr.get_object() if descr is not None else {}
            if not any(k in descr for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                mancanti.add(str(font.get("/BaseFont")))
    return sorted(mancanti)


def _taglio(pagina, abbondanza_da_togliere: float) -> tuple[float, float, float, float]:
    """Il riquadro di taglio in mm, nelle coordinate della pagina."""
    l, b, r, t = pagina.get_trimbox()
    a = abbondanza_da_togliere
    return l * MM + a, b * MM + a, r * MM - a, t * MM - a


def _caratteri(pagina):
    tp = pagina.get_textpage()
    for c in range(tp.count_chars()):
        car = tp.get_text_range(c, 1)
        if car.strip():
            yield car, tuple(v * MM for v in tp.get_charbox(c))


def _immagini_dpi(documento) -> list[tuple[int, int]]:
    """(pagina, DPI effettivi) per ogni immagine raster."""
    import pypdfium2.raw as R

    esiti = []
    for i in range(len(documento)):
        for o in documento[i].get_objects(max_depth=5):
            if o.type == R.FPDF_PAGEOBJ_IMAGE:
                larghezza_px, _ = o.get_px_size()
                l, _, r, _ = o.get_bounds()
                if r > l:
                    esiti.append((i + 1, round(larghezza_px / ((r - l) / 72))))
    return esiti


def controlla(interno: Path, copertina: Path, dorso_mm: float) -> dict:
    """Controlla i due file di stampa. Ritorna {"esito", "controlli": [...], ...}.

    Ogni controllo è {"nome", "ok", "dettaglio"}. "esito" è "ok" se passano
    tutti, altrimenti "da_guardare": non ferma niente, lo dice.
    """
    import pypdfium2 as pdfium

    controlli = []

    def segna(nome: str, ok: bool, dettaglio: str) -> None:
        controlli.append({"nome": nome, "ok": bool(ok), "dettaglio": dettaglio})

    # --- interno
    doc = pdfium.PdfDocument(str(interno))
    pagine = len(doc)
    attese = (A5[0] + 2 * ABBONDANZA, A5[1] + 2 * ABBONDANZA)
    formati = {tuple(round(v * MM, 2) for v in doc[i].get_size()) for i in range(pagine)}
    giusto = all(abs(fw - attese[0]) < 0.1 and abs(fh - attese[1]) < 0.1 for fw, fh in formati)
    segna("Formato dell'interno", giusto,
          f"{' / '.join(f'{fw:.2f} × {fh:.2f} mm' for fw, fh in sorted(formati))} "
          f"(atteso {attese[0]:.2f} × {attese[1]:.2f}: A5 più l'abbondanza)")
    segna("Numero di pagine", pagine % 2 == 0 and pagine >= PAGINE_MIN,
          f"{pagine} pagine (pari e almeno {PAGINE_MIN} per la brossura)")

    vicino, dove = 99.0, ""
    for i in range(pagine):
        tl, tb, tr, tt = _taglio(doc[i], 0.0)
        for car, (l, b, r, t) in _caratteri(doc[i]):
            d = min(l - tl, tr - r, b - tb, tt - t)
            if d < vicino:
                vicino, dove = d, f"pagina {i + 1}, «{car}»"
    segna("Testo lontano dal taglio (interno)", vicino >= DISTANZA_MIN_INTERNO,
          f"il carattere più vicino è a {vicino:.1f} mm ({dove}); minimo {DISTANZA_MIN_INTERNO:.0f} mm")

    # --- copertina
    cop = pdfium.PdfDocument(str(copertina))
    w, h = (v * MM for v in cop[0].get_size())
    atteso_w = 2 * A5[0] + dorso_mm + 2 * ABBONDANZA
    segna("Formato della copertina",
          abs(w - atteso_w) < 0.3 and abs(h - (A5[1] + 2 * ABBONDANZA)) < 0.3,
          f"{w:.2f} × {h:.2f} mm (atteso {atteso_w:.2f} × {A5[1] + 2 * ABBONDANZA:.2f}: retro, dorso di {dorso_mm:.2f} mm, fronte)")
    x0 = ABBONDANZA + A5[0]
    x1 = x0 + dorso_mm
    sul_dorso, vicino_cop = [], 99.0
    for car, (l, b, r, t) in _caratteri(cop[0]):
        if r > x0 and l < x1:
            sul_dorso.append(car)
            continue
        a, z = (ABBONDANZA, x0) if r <= x0 else (x1, w - ABBONDANZA)
        vicino_cop = min(vicino_cop, l - a, z - r, b - ABBONDANZA, h - ABBONDANZA - t)
    segna("Testo lontano dal taglio (copertina)", vicino_cop >= DISTANZA_MIN_COPERTINA,
          f"il testo più vicino è a {vicino_cop:.1f} mm dal bordo di retro o fronte; minimo {DISTANZA_MIN_COPERTINA:.0f} mm")
    if sul_dorso:
        segna("Testo sul dorso", dorso_mm >= 6.0,
              f"«{''.join(sul_dorso)[:40]}» su un dorso di {dorso_mm:.1f} mm"
              + ("" if dorso_mm >= 6.0 else ": troppo sottile, la scritta rischia di finire storta"))

    # --- tutti e due
    mancanti = _font_non_incorporati(interno) + _font_non_incorporati(copertina)
    segna("Font incorporati", not mancanti,
          "tutti incorporati" if not mancanti else "mancano: " + ", ".join(mancanti))
    dpi = _immagini_dpi(doc) + _immagini_dpi(cop)
    bassi = [(p, v) for p, v in dpi if v < DPI_MIN]
    segna("Risoluzione delle immagini", not bassi,
          ("nessuna immagine raster" if not dpi else
           f"{len(dpi)} {'immagine' if len(dpi) == 1 else 'immagini'}, la meno definita a {min(v for _, v in dpi)} DPI (minimo {DPI_MIN})")
          + ("" if not bassi else "; sotto il minimo: " + ", ".join(f"p{p} {v} DPI" for p, v in bassi)))

    return {
        "esito": "ok" if all(c["ok"] for c in controlli) else "da_guardare",
        "pagine": pagine,
        "dorso_mm": round(dorso_mm, 2),
        "controlli": controlli,
    }
