"""Le icone delle mete più richieste, scelte a mano tra quattro varianti.

Il critico del disegno al volo sa dire se un'icona si riconosce, non se è
bella: sulla Tour Eiffel le versioni che promuoveva erano più brutte della
prima. Per le mete che contano di più quindi sceglie il proprietario:

1. `varianti_icone` (modal_app) disegna quattro prime bozze per meta, ognuna
   con un'indicazione diversa perché vengano davvero diverse, e le impagina
   in un PDF, una pagina per meta con le copertine A, B, C, D affiancate;
2. `approva_icone` mette le scelte tra le icone del motore (sul volume,
   _copertine/icone.json) e in _icone_varianti/approvate.json, che si può
   portare nella libreria del repository.

Le bozze che il lettore alla cieca non ha riconosciuto si fanno vedere lo
stesso, segnate: la decisione è di chi guarda.
"""

import html
import json
from pathlib import Path

from schema.brief import Brief
from src import config
from src import icona_copertina as ic
from src.copertina_pop import FONDI

LETTERE = "ABCD"

# (etichetta sul foglio, indicazione al disegnatore)
INDICAZIONI = [
    ("il simbolo più famoso",
     "disegna il simbolo più famoso del viaggio, quello che chiunque associa subito a questa meta."),
    ("un oggetto o un cibo",
     "disegna un oggetto, un mezzo di trasporto o un cibo tipico del viaggio, non un monumento."),
    ("un altro soggetto",
     "disegna un monumento, un animale o un paesaggio del viaggio diverso dal simbolo più famoso, "
     "che si riconosca lo stesso."),
    ("il migliore per te",
     "scegli tu il soggetto che ti sembra il migliore per questa copertina, diverso da quelli già disegnati."),
]

# Le mete della libreria curata: chiave -> (titolo sulla copertina, [(tappa, notti), ...]).
# Le notti dicono la base del viaggio: Madrid con due gite è un viaggio a Madrid.
# Giappone, New York, Parigi e Portogallo hanno già la loro icona in libreria.
DESTINAZIONI = {
    "usa_ovest": ("California", [("Los Angeles", 3), ("Grand Canyon", 1), ("Monument Valley", 1), ("Las Vegas", 2),
                                 ("Yosemite", 2), ("San Francisco", 3)]),
    "thailandia": ("Thailandia", [("Bangkok", 3), ("Chiang Mai", 3), ("Krabi", 3), ("Koh Samui", 3)]),
    "marocco": ("Marocco", [("Marrakech", 3), ("Fès", 2), ("Merzouga", 1), ("Essaouira", 2)]),
    "vietnam": ("Vietnam", [("Hanoi", 3), ("Baia di Halong", 1), ("Hoi An", 3), ("Ho Chi Minh", 3)]),
    "messico": ("Messico", [("Città del Messico", 3), ("Mérida", 2), ("Chichén Itzá", 1), ("Tulum", 3)]),
    "egitto": ("Egitto", [("Il Cairo", 3), ("Luxor", 2), ("Crociera sul Nilo", 3), ("Assuan", 1)]),
    "islanda": ("Islanda", [("Reykjavík", 2), ("Vík", 1), ("Jökulsárlón", 1), ("Akureyri", 2), ("Snæfellsnes", 1)]),
    "andalusia": ("Andalusia", [("Siviglia", 3), ("Cordova", 1), ("Granada", 2), ("Ronda", 1)]),
    "scozia": ("Scozia", [("Edimburgo", 3), ("Highlands", 2), ("Isola di Skye", 2)]),
    "norvegia": ("Norvegia", [("Oslo", 2), ("Bergen", 2), ("Fiordi", 3), ("Lofoten", 3)]),
    "irlanda": ("Irlanda", [("Dublino", 3), ("Galway", 2), ("Scogliere di Moher", 1), ("Dingle", 2)]),
    "grecia": ("Grecia", [("Atene", 2), ("Santorini", 3), ("Naxos", 3), ("Milos", 2)]),
    "londra": ("Londra", [("Londra", 5)]),
    "barcellona": ("Barcellona", [("Barcellona", 5)]),
    "amsterdam": ("Amsterdam", [("Amsterdam", 4)]),
    "madrid": ("Madrid", [("Madrid", 5), ("Toledo", 0), ("Segovia", 0)]),
}


def cartella() -> Path:
    return config.output_root() / "_icone_varianti"


def brief_di(chiave: str) -> Brief:
    _, tappe = DESTINAZIONI[chiave]
    return Brief.model_validate({
        "brief_id": f"_icone_varianti/{chiave}", "date": {"inizio": "2027-05-10", "fine": "2027-05-20"},
        "tappe": [{"ordine": i + 1, "luogo": t, "notti": n} for i, (t, n) in enumerate(tappe)],
        "viaggiatori": {"nomi": []}})


def disegna_variante(client, chiave: str, indice: int, precedenti: list[dict] = (), extra: str = "") -> dict:
    """Una bozza: il disegno al volo con l'indicazione `indice`. Niente sul volume:
    torna tutto, PNG compreso, e chi raccoglie scrive.

    `precedenti`: le varianti già disegnate per questa meta ({lettera, nome, fondo}),
    perché questa venga diversa: un altro fondo, e se si può un altro soggetto.
    `extra`: un'indicazione di chi sceglie («la paella, senza bandiera»): vince sulle altre.
    """
    titolo_meta, _ = DESTINAZIONI[chiave]
    indicazione = INDICAZIONI[indice][1] + f" Il titolo della copertina è «{titolo_meta}»: scrivi questo in \"titolo\"."
    if precedenti:
        gia = "; ".join(f"{p['lettera']}: {p['nome']} su fondo {p.get('fondo_nome') or p.get('fondo')}" for p in precedenti)
        indicazione += (f" Per questa meta sono già state disegnate altre varianti ({gia}): usa un fondo diverso da "
                        "tutti questi (sempre del carattere del luogo), e un soggetto diverso se l'indicazione lo permette.")
    if extra:
        indicazione += f" Soprattutto, chi sceglie le copertine chiede: {extra}"
    esito = ic.disegna_icona(client, brief_di(chiave), {"capitoli": []}, ic.carica_icone(), indicazione=indicazione)
    passata = esito["voce"] is not None
    scelta = esito if passata else (esito.get("ultima") or {})
    return {"chiave": chiave, "indice": indice, "lettera": LETTERE[indice], "passata": passata,
            "voce": scelta.get("voce"), "titolo": scelta.get("titolo") or titolo_meta, "png": scelta.get("png"),
            "giri": esito["giri"], "costo_usd": esito["costo_usd"]}


def _riassunto(v: dict) -> dict:
    voce = v.get("voce") or {}
    nome_fondo = next((n for n, c in FONDI.items() if c.upper() == str(voce.get("fondo", "")).upper()), voce.get("fondo"))
    return {"lettera": v["lettera"], "nome": voce.get("nome", ""), "fondo_nome": nome_fondo}


def disegna_meta(client, chiave: str, indici: list[int], precedenti: list[dict] = (), extra: str = "") -> list:
    """Le varianti di una meta, una dopo l'altra: ognuna sa cosa hanno fatto le altre.
    Un errore su una variante non ferma le altre: al suo posto c'è l'eccezione."""
    precedenti, fatte = list(precedenti), []
    for i in indici:
        try:
            v = disegna_variante(client, chiave, i, precedenti, extra)
        except Exception as exc:
            fatte.append(exc)
            continue
        fatte.append(v)
        if v.get("voce"):
            precedenti.append(_riassunto(v))
    return fatte


def precedenti_di(chiave: str, escluse: list[int]) -> list[dict]:
    """Le varianti già sul volume per questa meta (tranne quelle da rifare)."""
    fuori = {LETTERE[i] for i in escluse}
    out = []
    for lettera in LETTERE:
        if lettera in fuori:
            continue
        try:
            dati = json.loads((cartella() / chiave / f"{lettera}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if dati.get("voce"):
            out.append(_riassunto(dati))
    return out


def gia_fatta(chiave: str, lettera: str) -> bool:
    """C'è già una bozza disegnata per questa meta e questa lettera (riconosciuta o no)?"""
    try:
        dati = json.loads((cartella() / chiave / f"{lettera}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(dati.get("voce"))


def mete_presenti() -> list[str]:
    """Le mete che hanno almeno una bozza sul volume, nell'ordine di DESTINAZIONI."""
    return [c for c in DESTINAZIONI if any(gia_fatta(c, l) for l in LETTERE)]


def salva_variante(v: dict) -> None:
    d = cartella() / v["chiave"]
    d.mkdir(parents=True, exist_ok=True)
    if v.get("png"):
        (d / f"{v['lettera']}.png").write_bytes(v["png"])
    else:
        (d / f"{v['lettera']}.png").unlink(missing_ok=True)
    (d / f"{v['lettera']}.json").write_text(
        json.dumps({k: x for k, x in v.items() if k != "png"}, ensure_ascii=False, indent=1), encoding="utf-8")


def _didascalia(v: dict | None, lettera: str, indice: int) -> str:
    etichetta = INDICAZIONI[indice][0] if indice < len(INDICAZIONI) else ""
    if not v or not v.get("voce"):
        return f"<b>{lettera}</b> · {html.escape(etichetta)}<br><span class='no'>non riuscita</span>"
    ultimo = next((g for g in reversed(v.get("giri") or []) if "voto" in g), {})
    cieca = ultimo.get("alla_cieca") or {}
    stato = "" if v.get("passata") else "<br><span class='no'>bocciata dal critico</span>"
    return (f"<b>{lettera}</b> · {html.escape(v['voce'].get('nome', ''))}<br>"
            f"<span class='piccolo'>{html.escape(etichetta)} · alla cieca «{html.escape(ic._visto(cieca))}» "
            f"{cieca.get('sicurezza', '')}/10 · voto {ultimo.get('voto', '')}</span>{stato}")


def foglio(chiavi: list[str], quante: int = len(LETTERE)) -> Path:
    """Il PDF da guardare: una pagina per meta, le varianti affiancate."""
    from weasyprint import HTML

    pagine = []
    for chiave in chiavi:
        d = cartella() / chiave
        celle = []
        for i, lettera in enumerate(LETTERE[:quante]):
            try:
                v = json.loads((d / f"{lettera}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                v = None
            png = d / f"{lettera}.png"
            immagine = f'<img src="{png.as_uri()}">' if png.exists() else '<div class="vuota"></div>'
            celle.append(f'<figure>{immagine}<figcaption>{_didascalia(v, lettera, i)}</figcaption></figure>')
        titolo = DESTINAZIONI.get(chiave, (chiave, []))[0]
        pagine.append(f'<section><h1>{html.escape(titolo)} <span>{html.escape(chiave)}</span></h1>'
                      f'<div class="riga">{"".join(celle)}</div></section>')
    documento = f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><style>
@page {{ size: A4 landscape; margin: 10mm; }}
body {{ font-family: sans-serif; color: #222; }}
section {{ break-after: page; }}
h1 {{ font-size: 16pt; margin: 0 0 4mm; }} h1 span {{ font-size: 9pt; color: #888; font-weight: normal; }}
.riga {{ display: flex; gap: 4mm; }}
figure {{ margin: 0; width: 66mm; }}
img, .vuota {{ width: 66mm; height: 93.6mm; display: block; border: 0.3pt solid #ccc; }}
.vuota {{ background: #f2f2f2; }}
figcaption {{ font-size: 9pt; margin-top: 2mm; line-height: 1.35; }}
.piccolo {{ font-size: 7.5pt; color: #555; }} .no {{ font-size: 7.5pt; color: #b8281f; }}
</style></head><body>{"".join(pagine)}</body></html>"""
    cartella().mkdir(parents=True, exist_ok=True)
    uscita = cartella() / "varianti.pdf"
    HTML(string=documento, base_url=str(cartella())).write_pdf(str(uscita))
    return uscita


def leggi_scelte(testo: str) -> dict[str, str]:
    """«islanda=B, andalusia=A+C» -> {"islanda": "B", "andalusia": "AC"}. Più lettere per una
    meta: più icone, e per ogni libro il motore sceglie quella delle sue tappe."""
    scelte = {}
    for pezzo in testo.split(","):
        if not pezzo.strip():
            continue
        chiave, _, lettere = pezzo.partition("=")
        chiave = chiave.strip().lower()
        lettere = "".join(dict.fromkeys(l for l in lettere.upper() if l.isalpha()))
        if chiave not in DESTINAZIONI or not lettere or any(l not in LETTERE for l in lettere):
            raise ValueError(f"scelta non valida: «{pezzo.strip()}» (scrivi meta=lettera, es. islanda=B o andalusia=A+C)")
        scelte[chiave] = lettere
    return scelte


DOVE = """Un'icona di copertina di una guida di viaggio raffigura: {nome} ({tratti}).
È un luogo preciso (un monumento, un edificio, un ponte, un paesaggio di un posto) o un soggetto che vale ovunque nel paese o nella regione (un cibo, un oggetto, un mezzo, un animale, un abito)?
Se è un luogo preciso, scrivi in "dove" sempre la città o il paese abitato dove si trova (Madrid per la Puerta del Sol: chi viaggia scrive la città, non la piazza), poi se vuoi il nome del sito, in italiano e nella lingua del posto se è diversa («Cordova», «Córdoba»; «Chichén Itzá»). Mai regioni, stati, contee o paesi (non «Yucatán», «Arizona», «Messico»): un viaggio in quella regione non passa per forza da lì. Solo alfabeto latino. Se vale ovunque, "dove" è una lista vuota.
Rispondi SOLO con JSON: {{"dove": [...]}}"""


SCHEMA_DOVE = {"type": "object", "additionalProperties": False, "required": ["dove"],
               "properties": {"dove": {"type": "array", "items": {"type": "string"}}}}


def dove_di(client, voce: dict) -> list[str]:
    """Per le bozze disegnate prima che esistesse «dove»: lo chiede a Sonnet.

    Se la risposta non si legge, si ferma: trattare un monumento come un'icona
    «che vale ovunque» la metterebbe su viaggi che non ci passano."""
    for _ in range(2):
        response = client.messages.create(
            model=ic.MODELLO, max_tokens=2000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA_DOVE}},
            messages=[{"role": "user", "content": DOVE.format(nome=voce.get("nome", ""), tratti=voce.get("tratti", ""))}])
        dati = ic.primo_json("".join(b.text for b in response.content if b.type == "text"))
        if dati is not None and isinstance(dati.get("dove"), list):
            return [str(d).strip() for d in dati["dove"] if str(d).strip()]
    raise ValueError(f"Non riesco a capire dove sta «{voce.get('nome')}»: rilancia l'approvazione.")


def leggi_dove(testo: str) -> dict[str, list[str]]:
    """«grecia_a=Santorini|Mykonos; marocco_c=» -> {"grecia_a": ["Santorini", "Mykonos"], "marocco_c": []}.
    Vuoto dopo l'uguale: l'icona vale ovunque nella meta."""
    fuori = {}
    for pezzo in testo.split(";"):
        if not pezzo.strip():
            continue
        chiave, uguale, luoghi = pezzo.partition("=")
        if not uguale or not chiave.strip():
            raise ValueError(f"«{pezzo.strip()}»: scrivi icona=luogo|luogo (es. grecia_a=Santorini|Mykonos) "
                             "o icona= per «ovunque»")
        fuori[chiave.strip().lower()] = [l.strip() for l in luoghi.split("|") if l.strip()]
    return fuori


def _pulisci_dove(dove: list[str], chiave_meta: str) -> list[str]:
    """Via il nome della meta quando è un paese o una regione («Messico» in una meta di più
    tappe): «Città del Messico» lo contiene, e la piramide finirebbe su un viaggio che a
    Chichén Itzá non va."""
    titolo, tappe = DESTINAZIONI[chiave_meta]
    if len(tappe) > 1:
        dove = [d for d in dove if ic._semplice(d) != ic._semplice(titolo)]
    return dove


def approva(scelte: dict[str, str], client=None, dove: dict[str, list[str]] | None = None) -> list[dict]:
    """Mette le varianti scelte tra le icone del motore, al posto di quelle scelte
    prima per la stessa meta. Ritorna cosa ha approvato.

    `dove`: dove vale un'icona, deciso da chi sceglie ({"marocco_c": []} = ovunque):
    vince su quello che dice Sonnet."""
    dove = dove or {}
    for k in dove:
        meta, _, lettera = k.rpartition("_")
        if scelte.get(meta, "").find(lettera.upper()) < 0:
            raise ValueError(f"«{k}»: questa icona non è tra quelle che approvi ({k} = meta_lettera, es. grecia_a)")
    f_approvate = cartella() / "approvate.json"
    try:
        approvate = json.loads(f_approvate.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        approvate = {}
    fatte = []
    for chiave, lettere in scelte.items():
        d = cartella() / chiave
        voci = {}
        for lettera in lettere:
            try:
                dati = json.loads((d / f"{lettera}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                dati = {}
            voce = dict(dati.get("voce") or {})
            if not voce:
                raise ValueError(f"{chiave} {lettera}: questa variante non c'è (non riuscita)")
            k = f"{chiave}_{lettera.lower()}"
            if k in dove:
                voce["dove"] = dove[k]
            else:
                if "dove" not in voce and client is not None:
                    voce["dove"] = dove_di(client, voce)
                voce["dove"] = _pulisci_dove(voce.get("dove") or [], chiave)
            titolo, tappe = DESTINAZIONI[chiave]
            # I luoghi: dove vale l'icona se è un soggetto generico. Se è un luogo
            # preciso conta «dove» (vedi icona_copertina.pertinente).
            voce["luoghi"] = list(dict.fromkeys([*(voce.get("luoghi") or []), titolo, *(t for t, _ in tappe)]))
            voce.update({"approvata": True, "meta": chiave, "variante": lettera})
            voci[f"{chiave}_{lettera.lower()}"] = (voce, d / f"{lettera}.png")
        ic.togli_approvate(chiave)
        for k in [k for k in approvate if k == chiave or k.startswith(chiave + "_")]:
            del approvate[k]
        for k, (voce, png) in voci.items():
            ic._registra(k, voce, png.read_bytes() if png.exists() else None)
            approvate[k] = voce
            fatte.append({"chiave": k, "lettera": voce["variante"], "nome": voce.get("nome"),
                          "dove": voce.get("dove") or []})
    f_approvate.write_text(json.dumps(approvate, ensure_ascii=False, indent=1), encoding="utf-8")
    return fatte
