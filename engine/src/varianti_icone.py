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
    ("colori audaci",
     "scegli tu il soggetto e osa con i colori: un fondo e un abbinamento che non ci si aspetta, "
     "sempre ben leggibili."),
]

# Le mete della libreria curata: chiave -> (titolo sulla copertina, tappe del viaggio tipo).
# Giappone, New York, Parigi e Portogallo hanno già la loro icona in libreria.
DESTINAZIONI = {
    "usa_ovest": ("California", ["Los Angeles", "Grand Canyon", "Monument Valley", "Las Vegas", "Yosemite",
                                 "San Francisco"]),
    "thailandia": ("Thailandia", ["Bangkok", "Chiang Mai", "Krabi", "Koh Samui"]),
    "marocco": ("Marocco", ["Marrakech", "Fès", "Merzouga", "Essaouira"]),
    "vietnam": ("Vietnam", ["Hanoi", "Baia di Halong", "Hoi An", "Ho Chi Minh"]),
    "messico": ("Messico", ["Città del Messico", "Mérida", "Chichén Itzá", "Tulum"]),
    "egitto": ("Egitto", ["Il Cairo", "Giza", "Luxor", "Assuan"]),
    "islanda": ("Islanda", ["Reykjavík", "Vík", "Jökulsárlón", "Akureyri"]),
    "andalusia": ("Andalusia", ["Siviglia", "Granada", "Cordova", "Ronda"]),
    "scozia": ("Scozia", ["Edimburgo", "Highlands", "Isola di Skye"]),
    "norvegia": ("Norvegia", ["Oslo", "Bergen", "Fiordi", "Lofoten"]),
    "irlanda": ("Irlanda", ["Dublino", "Galway", "Scogliere di Moher", "Dingle"]),
    "grecia": ("Grecia", ["Atene", "Santorini", "Naxos", "Milos"]),
    "londra": ("Londra", ["Londra"]),
    "barcellona": ("Barcellona", ["Barcellona"]),
    "amsterdam": ("Amsterdam", ["Amsterdam"]),
    "madrid": ("Madrid", ["Madrid", "Toledo", "Segovia"]),
}


def cartella() -> Path:
    return config.output_root() / "_icone_varianti"


def brief_di(chiave: str) -> Brief:
    _, tappe = DESTINAZIONI[chiave]
    return Brief.model_validate({
        "brief_id": f"_icone_varianti/{chiave}", "date": {"inizio": "2027-05-10", "fine": "2027-05-20"},
        "tappe": [{"ordine": i + 1, "luogo": t, "notti": 2} for i, t in enumerate(tappe)],
        "viaggiatori": {"nomi": []}})


def disegna_variante(client, chiave: str, indice: int) -> dict:
    """Una bozza: il disegno al volo con l'indicazione `indice`. Niente sul volume:
    torna tutto, PNG compreso, e chi raccoglie scrive."""
    titolo_meta, _ = DESTINAZIONI[chiave]
    esito = ic.disegna_icona(client, brief_di(chiave), {"capitoli": []}, ic.carica_icone(),
                             indicazione=INDICAZIONI[indice][1])
    passata = esito["voce"] is not None
    scelta = esito if passata else (esito.get("ultima") or {})
    return {"chiave": chiave, "indice": indice, "lettera": LETTERE[indice], "passata": passata,
            "voce": scelta.get("voce"), "titolo": scelta.get("titolo") or titolo_meta, "png": scelta.get("png"),
            "giri": esito["giri"], "costo_usd": esito["costo_usd"]}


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
    stato = "" if v.get("passata") else "<br><span class='no'>il lettore non l'ha riconosciuta</span>"
    return (f"<b>{lettera}</b> · {html.escape(v['voce'].get('nome', ''))}<br>"
            f"<span class='piccolo'>{html.escape(etichetta)} · alla cieca «{html.escape(str(cieca.get('luogo', '')))}» "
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
    """«islanda=B, thailandia=a» -> {"islanda": "B", "thailandia": "A"}."""
    scelte = {}
    for pezzo in testo.split(","):
        if not pezzo.strip():
            continue
        chiave, _, lettera = pezzo.partition("=")
        chiave, lettera = chiave.strip().lower(), lettera.strip().upper()
        if chiave not in DESTINAZIONI or len(lettera) != 1 or lettera not in LETTERE:
            raise ValueError(f"scelta non valida: «{pezzo.strip()}» (scrivi meta=lettera, es. islanda=B)")
        scelte[chiave] = lettera
    return scelte


def approva(scelte: dict[str, str]) -> list[dict]:
    """Mette le varianti scelte tra le icone del motore. Ritorna cosa ha approvato."""
    f_approvate = cartella() / "approvate.json"
    try:
        approvate = json.loads(f_approvate.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        approvate = {}
    fatte = []
    for chiave, lettera in scelte.items():
        d = cartella() / chiave
        dati = json.loads((d / f"{lettera}.json").read_text(encoding="utf-8"))
        voce = dict(dati.get("voce") or {})
        if not voce:
            raise ValueError(f"{chiave} {lettera}: questa variante non c'è (non riuscita)")
        titolo, tappe = DESTINAZIONI[chiave]
        voce["luoghi"] = list(dict.fromkeys([*(voce.get("luoghi") or []), titolo, *tappe]))
        voce.update({"approvata": True, "variante": lettera})
        png = d / f"{lettera}.png"
        ic._registra(chiave, voce, png.read_bytes() if png.exists() else None)
        approvate[chiave] = voce
        fatte.append({"chiave": chiave, "lettera": lettera, "nome": voce.get("nome")})
    f_approvate.write_text(json.dumps(approvate, ensure_ascii=False, indent=1), encoding="utf-8")
    return fatte
