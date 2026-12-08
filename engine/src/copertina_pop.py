"""La copertina «manifesto»: un colore pieno, il luogo in grande, l'anno, un'icona.

È lo stile della collana da dicembre 2026 (config.COPERTINA_STILE = "pop").
Ogni libro porta il suo «progetto», un dizionario piccolo:

    {
      "stile": "pop",
      "titolo": "New York",          # il luogo; in copertina va in maiuscolo
      "nome": "Il taxi giallo",      # cosa raffigura l'icona: per i log e per chi la giudica
      "fondo": "#1F6F78",            # uno dei FONDI qui sotto
      "colore_titolo": "#FFF4E0",
      "colore_anno": "#F2C230",
      "forme": [{"tipo": "rettangolo", "colore": "#F2C230", "n": [30, 94, 140, 66, 14]}, ...]
    }

L'icona è fatta di forme semplici in un riquadro 200×200 (y cresce verso il
basso), dipinte in ordine: la prima sta sotto. Non si accetta SVG scritto da
fuori, solo queste forme coi loro numeri: così nel PDF finisce solo quello che
il motore ha costruito, e niente può chiedere file o indirizzi.

    tracciato   "d": solo comandi assoluti M L C Q S Z, numeri a coppie x,y
    cerchio     "n": [cx, cy, r]
    ellisse     "n": [cx, cy, rx, ry]
    rettangolo  "n": [x, y, larghezza, altezza, raggio degli angoli]
    linea       "n": [x1, y1, x2, y2, spessore]   (estremi arrotondati)
    testo       "n": [x, y, corpo], "testo": "TAXI"   (centrato su x, y è la base)

Cosa resta fermo, e perché:
- il fondo copre retro, dorso e fronte, al vivo: il libro chiuso è un oggetto solo;
- i fondi sono una tavolozza chiusa, provata per la stampa: niente colori al neon
  che in quadricromia diventano altro;
- il titolo è Archivo Black, il corpo lo decide la sua larghezza misurata sul font,
  così riempie la riga senza mai uscire;
- il titolo e l'anno devono staccarsi dal fondo (contrasto almeno 3:1); le scritte
  piccole prendono un colore che si legge (almeno 4,5:1).
"""

import html
import io
import math
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from schema.brief import Brief
from src import config
from src.copertina import ABBONDANZA_MM, DORSO_MIN_TESTO_MM, PAGINA_MM, _attacco, _date
from src.pdf import STAMPA_DIR, _elenco_nomi, titolo_libro

# La tavolozza dei fondi: colori da manifesto, pieni e accesi, scelti dentro
# quello che la quadricromia sa stampare (niente RGB al neon, che in stampa si
# spegne). Niente celeste: è il colore che il disegnatore sceglie pensando al
# cielo dietro il soggetto, e le copertine finivano tutte uguali.
FONDI = {
    "rosso": "#E63329",
    "corallo": "#F26A55",
    "arancio": "#F47B20",
    "giallo": "#FFCB05",
    "lime": "#A6CE39",
    "verde": "#11804A",
    "turchese": "#00A19A",
    "petrolio": "#0F6E76",
    "cobalto": "#1F4E9E",
    "viola": "#6B3FA0",
    "rosa": "#EC5A9A",
    "notte": "#1B2440",
}
# I colori per il titolo e l'anno che il disegnatore può proporre, coi fondi su cui si leggono.
INCHIOSTRI = {"crema": "#FFF8EE", "giallo": "#FFCB05", "notte": "#1B2440", "rosso scuro": "#B8281F"}
CARTA = "#FFF8EE"
INCHIOSTRO = "#1E1A16"

COLORE_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PATH_RE = re.compile(r"^[MLCSQZ0-9\s,.\-]+$")
SCRITTA_RE = re.compile(r"^[A-Z0-9 .'&\-]{1,8}$")
NUMERI = {"cerchio": 3, "ellisse": 4, "rettangolo": 5, "linea": 5, "testo": 3}
TIPI = ("tracciato", *NUMERI)
MAX_FORME = 40     # oltre, un'icona non è più semplice: si vede che sono tante forme messe insieme

PT = 25.4 / 72                       # millimetri in un punto tipografico
MARGINE = 14.0                       # mm dal taglio: sinistra, destra e alto del fronte
LARGHEZZA_TITOLO = PAGINA_MM[0] - 2 * MARGINE
INTERLINEA_TITOLO = 0.92
SPAZIATURA_TITOLO = -0.01            # em, tra le lettere
SPAZIO_PAROLE = 0.16                 # em in più tra le parole: lo spazio di Archivo Black è stretto
CORPO_MAX = {1: 84.0, 2: 54.0, 3: 46.0}   # una riga: anche un nome corto («ROMA») è un manifesto
LARGHEZZA_ICONA = 104.0             # mm, al massimo
ALTEZZA_ICONA = 116.0
CORPO_ANNO = 28.0
FONT_TITOLO = STAMPA_DIR / "fonts" / "Archivo-Black.ttf"


# ---------------------------------------------------------------- colori

def _luminanza(colore: str) -> float:
    def lineare(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (lineare(int(colore[i:i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrasto(a: str, b: str) -> float:
    """Il rapporto di contrasto WCAG tra due colori #rrggbb: da 1 (uguali) a 21."""
    chiaro, scuro = sorted((_luminanza(a), _luminanza(b)), reverse=True)
    return (chiaro + 0.05) / (scuro + 0.05)


def abbinamenti() -> dict[str, list[str]]:
    """Per ogni fondo, gli inchiostri che ci si leggono sopra come titolo (contrasto almeno 3)."""
    return {nome: [n for n, c in INCHIOSTRI.items() if contrasto(c, fondo) >= 3.0]
            for nome, fondo in FONDI.items()}


def colore_testo(p: dict) -> str:
    """Il colore delle scritte piccole: quello del titolo o dell'anno se si legge (4,5:1),
    se no il più leggibile tra titolo, anno, carta e inchiostro (sul rosso pieno
    niente arriva a 4,5: la crema si ferma a 4,1, e si legge bene lo stesso)."""
    for c in (p["colore_titolo"], p["colore_anno"]):
        if contrasto(c, p["fondo"]) >= 4.5:
            return c
    return max((p["colore_titolo"], p["colore_anno"], CARTA, INCHIOSTRO), key=lambda c: contrasto(c, p["fondo"]))


# ---------------------------------------------------------------- validazione

def _numero(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _dentro(*xs) -> bool:
    return all(-2 <= x <= 202 for x in xs)


def _difetto_forma(f: dict, vietate: set[str]) -> str | None:
    tipo, n = f.get("tipo"), f.get("n") or []
    if tipo not in TIPI:
        return f"tipo «{tipo}» sconosciuto"
    if not COLORE_RE.match(str(f.get("colore", ""))):
        return "colore non valido"
    if tipo == "tracciato":
        d = str(f.get("d", ""))
        if not d or len(d) > 4000 or not PATH_RE.match(d) or not d.lstrip().startswith("M"):
            return "tracciato non valido (solo M L C Q S Z assoluti, e comincia con M)"
        numeri = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", d)]
        if len(numeri) % 2:
            return "tracciato: i numeri vanno a coppie x,y"
        if not _dentro(*numeri):
            return "tracciato: esce dal riquadro 200×200"
        return None
    attesi = NUMERI[tipo]
    if tipo == "rettangolo" and len(n) == 4:
        n = [*n, 0]
    if len(n) != attesi or not all(_numero(x) for x in n):
        return f"«n» deve avere {attesi} numeri"
    if tipo == "cerchio" and not (_dentro(n[0], n[1]) and 0 < n[2] <= 110):
        return "cerchio fuori misura"
    if tipo == "ellisse" and not (_dentro(n[0], n[1]) and 0 < n[2] <= 110 and 0 < n[3] <= 110):
        return "ellisse fuori misura"
    if tipo == "rettangolo" and not (_dentro(n[0], n[1], n[0] + n[2], n[1] + n[3])
                                     and n[2] > 0 and n[3] > 0 and n[4] >= 0):
        return "rettangolo fuori dal riquadro"
    if tipo == "linea" and not (_dentro(*n[:4]) and 1 <= n[4] <= 24):
        return "linea fuori dal riquadro o spessore fuori misura (1–24)"
    if tipo == "testo":
        scritta = str(f.get("testo", ""))
        if not SCRITTA_RE.match(scritta):
            return "testo: da 1 a 8 lettere maiuscole o cifre"
        if any(p in vietate for p in re.findall(r"[A-Z]{3,}", scritta)):
            return "testo: non si scrive il nome del luogo nell'icona"
        if not (_dentro(n[0], n[1]) and 6 <= n[2] <= 40):
            return "testo fuori dal riquadro o corpo fuori misura (6–40)"
    return None


def valida_pop(p: dict) -> list[str]:
    """I difetti di un progetto «manifesto»: colori, contrasti, forme, titolo."""
    errori = []
    titolo = str(p.get("titolo", "")).strip()
    if not titolo or len(titolo) > 28:
        errori.append("titolo: da 1 a 28 caratteri")
    fondo = str(p.get("fondo", ""))
    if fondo.upper() not in {c.upper() for c in FONDI.values()}:
        errori.append("fondo: deve essere uno dei fondi della collana")
    for campo in ("colore_titolo", "colore_anno"):
        c = str(p.get(campo, ""))
        if not COLORE_RE.match(c):
            errori.append(f"{campo}: colore non valido")
        elif COLORE_RE.match(fondo) and contrasto(c, fondo) < 3.0:
            errori.append(f"{campo}: si legge poco sul fondo (contrasto {contrasto(c, fondo):.1f}, serve almeno 3)")
    forme = p.get("forme") or []
    if not (1 <= len(forme) <= MAX_FORME):
        errori.append(f"forme: da 1 a {MAX_FORME}")
    vietate = {w for w in re.findall(r"[A-Z]{3,}", _maiuscolo(titolo))}
    for i, f in enumerate(forme):
        difetto = _difetto_forma(f if isinstance(f, dict) else {}, vietate)
        if difetto:
            errori.append(f"forme[{i}]: {difetto}")
    return errori


# ---------------------------------------------------------------- disegno

def _n(x) -> str:
    return f"{float(x):.2f}".rstrip("0").rstrip(".")


def icona_svg(forme: list[dict]) -> str:
    """Le forme dell'icona come elementi SVG, nel riquadro 0 0 200 200."""
    parti = []
    for f in forme:
        tipo, c, n = f["tipo"], f["colore"], list(f.get("n") or [])
        if tipo == "tracciato":
            parti.append(f'<path d="{html.escape(f["d"])}" fill="{c}"/>')
        elif tipo == "cerchio":
            parti.append(f'<circle cx="{_n(n[0])}" cy="{_n(n[1])}" r="{_n(n[2])}" fill="{c}"/>')
        elif tipo == "ellisse":
            parti.append(f'<ellipse cx="{_n(n[0])}" cy="{_n(n[1])}" rx="{_n(n[2])}" ry="{_n(n[3])}" fill="{c}"/>')
        elif tipo == "rettangolo":
            r = min(float(n[4]) if len(n) > 4 else 0.0, n[2] / 2, n[3] / 2)
            parti.append(f'<rect x="{_n(n[0])}" y="{_n(n[1])}" width="{_n(n[2])}" height="{_n(n[3])}" '
                         f'rx="{_n(r)}" ry="{_n(r)}" fill="{c}"/>')
        elif tipo == "linea":
            parti.append(f'<line x1="{_n(n[0])}" y1="{_n(n[1])}" x2="{_n(n[2])}" y2="{_n(n[3])}" '
                         f'stroke="{c}" stroke-width="{_n(n[4])}" stroke-linecap="round"/>')
        elif tipo == "testo":
            parti.append(f'<text x="{_n(n[0])}" y="{_n(n[1])}" font-family="Archivo pesante" font-weight="900" '
                         f'font-size="{_n(n[2])}" text-anchor="middle" fill="{c}">{html.escape(f["testo"])}</text>')
    return "".join(parti)


def _punti_tracciato(d: str) -> list[tuple[float, float]]:
    """I punti per cui passa davvero un tracciato, curve comprese (campionate):
    i punti di controllo di una curva stanno fuori dal disegno, e non contano."""
    pezzi = re.findall(r"[MLCSQZ]|-?\d+(?:\.\d+)?", d)
    punti, i, cmd = [], 0, None
    x = y = inizio_x = inizio_y = 0.0
    ultimo_c2 = None

    def numeri(k):
        nonlocal i
        valori = [float(v) for v in pezzi[i:i + k]]
        if len(valori) < k or any(v in "MLCSQZ" for v in pezzi[i:i + k]):
            raise ValueError("tracciato corto")
        i += k
        return valori

    def campiona(f):
        punti.extend(f(t / 16) for t in range(1, 17))

    while i < len(pezzi):
        if pezzi[i] in "MLCSQZ":
            cmd, i = pezzi[i], i + 1
            if cmd == "Z":
                x, y, ultimo_c2 = inizio_x, inizio_y, None
                continue
        if cmd in ("M", "L"):
            x, y = numeri(2)
            if cmd == "M":
                inizio_x, inizio_y, cmd = x, y, "L"
            punti.append((x, y))
            ultimo_c2 = None
        elif cmd == "Q":
            cx, cy, ex, ey = numeri(4)
            x0, y0 = x, y
            campiona(lambda t: ((1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * ex,
                                (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * ey))
            x, y, ultimo_c2 = ex, ey, None
        elif cmd in ("C", "S"):
            if cmd == "C":
                c1x, c1y, c2x, c2y, ex, ey = numeri(6)
            else:
                c2x, c2y, ex, ey = numeri(4)
                c1x, c1y = (2 * x - ultimo_c2[0], 2 * y - ultimo_c2[1]) if ultimo_c2 else (x, y)
            x0, y0 = x, y
            campiona(lambda t: ((1 - t) ** 3 * x0 + 3 * (1 - t) ** 2 * t * c1x + 3 * (1 - t) * t * t * c2x + t ** 3 * ex,
                                (1 - t) ** 3 * y0 + 3 * (1 - t) ** 2 * t * c1y + 3 * (1 - t) * t * t * c2y + t ** 3 * ey))
            x, y, ultimo_c2 = ex, ey, (c2x, c2y)
        else:
            raise ValueError("tracciato senza comando")
    return punti


def riquadro_icona(forme: list[dict]) -> tuple[float, float, float, float]:
    """Il rettangolo che contiene davvero il disegno (x0, y0, x1, y1), dentro il 200×200.

    Il disegnatore può lasciare spazio vuoto nel suo riquadro (una torre tutta in
    basso): la copertina impagina il disegno, non il riquadro."""
    xs, ys = [], []
    for f in forme:
        tipo, n = f["tipo"], [float(v) for v in f.get("n") or []]
        if tipo == "tracciato":
            try:
                punti = _punti_tracciato(f["d"])
            except (ValueError, TypeError):
                numeri = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", f["d"])]
                punti = list(zip(numeri[0::2], numeri[1::2]))
            xs += [p[0] for p in punti]
            ys += [p[1] for p in punti]
        elif tipo == "cerchio":
            xs += [n[0] - n[2], n[0] + n[2]]
            ys += [n[1] - n[2], n[1] + n[2]]
        elif tipo == "ellisse":
            xs += [n[0] - n[2], n[0] + n[2]]
            ys += [n[1] - n[3], n[1] + n[3]]
        elif tipo == "rettangolo":
            xs += [n[0], n[0] + n[2]]
            ys += [n[1], n[1] + n[3]]
        elif tipo == "linea":
            m = n[4] / 2
            xs += [min(n[0], n[2]) - m, max(n[0], n[2]) + m]
            ys += [min(n[1], n[3]) - m, max(n[1], n[3]) + m]
        elif tipo == "testo":
            mezza = len(f.get("testo", "")) * n[2] * 0.4
            xs += [n[0] - mezza, n[0] + mezza]
            ys += [n[1] - n[2] * 0.75, n[1]]
    if not xs:
        return 0.0, 0.0, 200.0, 200.0
    x0, x1 = max(-2.0, min(xs)), min(202.0, max(xs))
    y0, y1 = max(-2.0, min(ys)), min(202.0, max(ys))
    return x0, y0, max(x1, x0 + 1), max(y1, y0 + 1)


# ---------------------------------------------------------------- il titolo

def _maiuscolo(testo: str) -> str:
    return " ".join(testo.upper().split())


@lru_cache(maxsize=1)
def _metriche():
    from fontTools.ttLib import TTFont

    font = TTFont(str(FONT_TITOLO))
    return font.getBestCmap(), font["hmtx"], font["head"].unitsPerEm


def larghezza_em(riga: str) -> float:
    """La larghezza di una riga del titolo in em, misurata sul font (senza crenatura: per eccesso)."""
    cmap, hmtx, upm = _metriche()
    riserva = cmap.get(ord("M"))
    avanzi = sum(hmtx[cmap.get(ord(ch), riserva)][0] for ch in riga)
    return avanzi / upm + SPAZIATURA_TITOLO * len(riga) + SPAZIO_PAROLE * riga.count(" ")


def _corpo(righe: list[str]) -> float:
    k = len(righe)
    return min(CORPO_MAX[k], *(LARGHEZZA_TITOLO / (larghezza_em(r) * PT) for r in righe))


def impagina_titolo(titolo: str) -> tuple[list[str], float]:
    """Le righe del titolo e il corpo in punti: il più grande che sta nella larghezza.

    Una riga sola finché il corpo resta grande; altrimenti si va a capo tra le
    parole, nel punto che lascia le righe più equilibrate.
    """
    parole = _maiuscolo(titolo).split()
    scelta = ([" ".join(parole)], _corpo([" ".join(parole)]))
    for k in (2, 3):
        if len(parole) < k:
            break
        migliori = None
        for tagli in _tagli(len(parole), k):
            righe = [" ".join(parole[a:b]) for a, b in zip((0, *tagli), (*tagli, len(parole)))]
            corpo = _corpo(righe)
            if migliori is None or corpo > migliori[1]:
                migliori = (righe, corpo)
        if scelta[1] < 44 and migliori[1] > scelta[1] * 1.15:
            scelta = migliori
    return scelta


def _tagli(n: int, k: int):
    from itertools import combinations

    return combinations(range(1, n), k - 1)


# ---------------------------------------------------------------- la copertina

def _anno(brief: Brief) -> str:
    return str(brief.date.inizio.year) if brief.date.inizio else ""


def costruisci_html(brief: Brief, libro: dict, dorso_mm: float, progetto: dict,
                    solo_fronte: bool = False, coperto: bool = False) -> str:
    """La copertina distesa per la tipografia; con `solo_fronte`, il fronte da
    solo, 148×210 senza abbondanza, per il PDF digitale. Con `coperto` il titolo
    c'è ma non si vede: per chi deve riconoscere il luogo dalla sola icona."""
    ab = 0.0 if solo_fronte else ABBONDANZA_MM
    pw, ph = PAGINA_MM
    if solo_fronte:
        dorso_mm = 0.0
    larghezza = pw if solo_fronte else 2 * ab + 2 * pw + dorso_mm
    altezza = 2 * ab + ph
    fx = 0.0 if solo_fronte else ab + pw + dorso_mm   # dove comincia il fronte
    dorso_x = ab + pw

    fondo, c_titolo, c_anno = progetto["fondo"], progetto["colore_titolo"], progetto["colore_anno"]
    testo = colore_testo(progetto)
    righe, corpo = impagina_titolo(str(progetto["titolo"]))
    anno = _anno(brief)

    # Dall'alto in giù: titolo, anno, poi l'icona al centro dello spazio che resta.
    titolo_top = ab + 16.0
    titolo_h = len(righe) * corpo * INTERLINEA_TITOLO * PT
    anno_top = titolo_top + titolo_h + 2.5
    # L'anno chiude il titolo a destra: sotto la fine della riga più lunga, non al margine.
    titolo_largo = min(LARGHEZZA_TITOLO, max(larghezza_em(r) for r in righe) * corpo * PT)
    sotto = anno_top + CORPO_ANNO * PT + 6.0 if anno else titolo_top + titolo_h + 8.0
    fondo_icona = ab + ph - 22.0
    # L'icona: il disegno vero, ritagliato con un filo d'aria, il più grande che
    # sta nei limiti, al centro dello spazio tra l'anno e le scritte in basso.
    x0, y0, x1, y1 = riquadro_icona(progetto["forme"])
    x0, y0, x1, y1 = x0 - 2, y0 - 2, x1 + 2, y1 + 2
    spazio = fondo_icona - sotto
    k = min(LARGHEZZA_ICONA / (x1 - x0), ALTEZZA_ICONA / (y1 - y0), spazio / (y1 - y0))
    icona_w, icona_h = (x1 - x0) * k, (y1 - y0) * k
    icona_x = fx + (pw - icona_w) / 2
    icona_y = sotto + (spazio - icona_h) / 2
    vista = f"{_n(x0)} {_n(y0)} {_n(x1 - x0)} {_n(y1 - y0)}"

    nomi = _elenco_nomi(brief.viaggiatori.nomi)
    date = _date(brief)
    attacco = _attacco(libro, parole=60)
    titolo_html = "<br>".join(html.escape(r) for r in righe)

    dorso = ""
    if not solo_fronte and dorso_mm >= DORSO_MIN_TESTO_MM:
        corpo_pt = min(8.5, (dorso_mm - 2.2) / 25.4 * 72)
        dorso = f"""
<div class="dorso" style="left:{dorso_x + dorso_mm / 2:.3f}mm; top:{ab + ph / 2:.3f}mm;
     width:{ph - 30:.1f}mm; font-size:{corpo_pt:.1f}pt">
  <span class="marchio-dorso">{html.escape(config.MARCHIO)}</span>
  <span class="titolo-dorso">{html.escape(_maiuscolo(titolo_libro(brief, libro)))}</span>
</div>"""

    retro = "" if solo_fronte else f"""
<div class="retro" style="left:{ab + 18:.3f}mm; top:{ab + 24:.3f}mm">
  {f'<p class="attacco">{html.escape(attacco)}</p>' if attacco else ''}
</div>
<div class="retro" style="left:{ab + 18:.3f}mm; top:{ab + 150:.3f}mm">
  <p class="dedica">Questo libro è stato scritto per {html.escape(nomi or "voi")}, per questo viaggio e per
  queste date: non esiste in nessun'altra copia.</p>
  {f'<p class="date">{html.escape(date)}</p>' if date else ''}
</div>
<div class="retro marchio" style="left:{ab + 18:.3f}mm; top:{ab + ph - 16:.3f}mm">{html.escape(config.MARCHIO)}</div>
"""

    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8">
<link rel="stylesheet" href="libro.css">
<style>
@page {{ size: {larghezza:.3f}mm {altezza:.3f}mm; margin: 0; }}
@page :first {{ margin: 0; @top-left {{ content: none; }} @top-right {{ content: none; }}
  @bottom-left {{ content: none; }} @bottom-right {{ content: none; }} }}
html, body {{ margin: 0; }}
body {{ position: relative; width: {larghezza:.3f}mm; height: {altezza:.3f}mm; color: {testo}; }}
p {{ margin: 0; text-indent: 0; }}
.fondo {{ position: absolute; left: 0; top: 0; width: {larghezza:.3f}mm; height: {altezza:.3f}mm;
         background: {fondo}; }}
.titolo {{ position: absolute; left: {fx + MARGINE:.3f}mm; top: {titolo_top:.3f}mm; width: {LARGHEZZA_TITOLO + 4:.3f}mm;
          margin: 0; color: {c_titolo}; font-family: "Archivo pesante", sans-serif; font-weight: 900;
          font-size: {corpo:.2f}pt; line-height: {INTERLINEA_TITOLO}; letter-spacing: {SPAZIATURA_TITOLO}em;
          word-spacing: {SPAZIO_PAROLE}em; white-space: nowrap; hyphens: none; text-align: left;{' visibility: hidden;' if coperto else ''} }}
.anno {{ position: absolute; left: {fx + MARGINE:.3f}mm; top: {anno_top:.3f}mm; width: {titolo_largo:.3f}mm;
        text-align: right; color: {c_anno}; font-family: "Archivo pesante", sans-serif; font-weight: 800;
        font-size: {CORPO_ANNO}pt; line-height: 1; }}
.icona {{ position: absolute; left: {icona_x:.3f}mm; top: {icona_y:.3f}mm; width: {icona_w:.3f}mm; height: {icona_h:.3f}mm; }}
.piede {{ position: absolute; left: {fx + MARGINE:.3f}mm; top: {ab + ph - 16:.3f}mm; width: {LARGHEZZA_TITOLO:.3f}mm;
         display: flex; justify-content: space-between; align-items: baseline; }}
.per {{ font-family: "Archivo libro", sans-serif; font-weight: 500; font-size: 8.5pt; letter-spacing: 0.06em; }}
.marchio {{ font-family: "Archivo libro", sans-serif; font-weight: 500; font-size: 6.5pt;
           letter-spacing: 0.3em; text-transform: uppercase; opacity: 0.8; }}
.retro {{ position: absolute; width: {pw - 36:.3f}mm; text-align: left; }}
.attacco {{ font-family: "Garamond libro", serif; font-style: italic; font-size: 11.5pt; line-height: 1.5;
           text-align: left; hyphens: auto; }}
.dedica {{ font-family: "Garamond libro", serif; font-size: 9.5pt; line-height: 1.5; opacity: 0.9; }}
.date {{ font-family: "Archivo libro", sans-serif; font-weight: 500; font-size: 7pt; letter-spacing: 0.16em;
        text-transform: uppercase; margin-top: 3mm; opacity: 0.9; }}
.dorso {{ position: absolute; height: 0; transform-origin: 0 0;
         transform: rotate(-90deg) translate(-50%, -0.5em); white-space: nowrap;
         display: flex; justify-content: space-between; align-items: center; }}
.titolo-dorso {{ font-family: "Archivo pesante", sans-serif; font-weight: 800; letter-spacing: 0.04em;
                word-spacing: 0.12em; color: {c_titolo}; }}
.marchio-dorso {{ font-family: "Archivo libro", sans-serif; font-size: 0.72em; font-weight: 500;
                 letter-spacing: 0.2em; text-transform: uppercase; opacity: 0.85; }}
</style></head><body>
<div class="fondo"></div>
<p class="titolo">{titolo_html}</p>
{f'<p class="anno">{anno}</p>' if anno else ''}
<svg class="icona" xmlns="http://www.w3.org/2000/svg" viewBox="{vista}">{icona_svg(progetto["forme"])}</svg>
<div class="piede">
  <span class="per">{html.escape("per " + nomi) if nomi else ""}</span>
  <span class="marchio">{html.escape(config.MARCHIO)}</span>
</div>
{retro}
{dorso}
</body></html>"""


def scrivi_copertina(brief: Brief, libro: dict, dorso_mm: float, progetto: dict,
                     destinazione: Path, solo_fronte: bool = False, coperto: bool = False) -> Path:
    """La copertina in PDF: distesa per la tipografia, o il solo fronte per il PDF."""
    from weasyprint import HTML

    errori = valida_pop(progetto)
    if errori:
        raise ValueError("Progetto di copertina non valido: " + "; ".join(errori))
    destinazione.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=costruisci_html(brief, libro, dorso_mm, progetto, solo_fronte, coperto),
         base_url=str(STAMPA_DIR) + "/").write_pdf(str(destinazione))
    return destinazione


def png_fronte(brief: Brief, libro: dict, progetto: dict, coperto: bool = False, scala: float = 1.6) -> bytes:
    """Il fronte come si vedrà, in PNG: per chi giudica l'icona."""
    import pypdfium2 as pdfium

    with tempfile.TemporaryDirectory() as d:
        pdf = scrivi_copertina(brief, libro, 0, progetto, Path(d) / "fronte.pdf", solo_fronte=True, coperto=coperto)
        documento = pdfium.PdfDocument(str(pdf))
        try:
            immagine = documento[0].render(scale=scala).to_pil().convert("RGB")
        finally:
            documento.close()
    buf = io.BytesIO()
    immagine.save(buf, "PNG")
    return buf.getvalue()
