"""L'icona della copertina «manifesto»: dalla libreria, o disegnata al momento.

La libreria (stampa/icone/libreria.json) è la prima scelta: icone riviste a mano,
ognuna con i suoi colori. Sonnet sceglie quella del viaggio e il titolo; se
nessuna è di questo viaggio, l'icona si disegna, negli stessi tre passi della
sagoma (src/disegno_copertina.py), al massimo config.COPERTINA_GIRI volte:

1. il disegnatore (Opus) sceglie il simbolo del viaggio (un monumento, un mezzo,
   un cibo, un oggetto) e lo compone con le forme di src/copertina_pop.py, con
   il fondo e i colori del titolo;
2. il motore lo valida e lo rende in PNG, esattamente come verrà stampato;
3. un lettore guarda la copertina col titolo coperto e dice a che luogo gli fa
   pensare; poi un critico, che sa cosa doveva essere, dà il voto e i difetti.
   Se non basta, il disegnatore vede l'immagine e i difetti, e ridisegna.

Se nessun giro passa, la copertina torna allo stile di prima (la sagoma in
controluce, se la libreria ne ha una del viaggio) o alla mappa. Le icone
riuscite si salvano sul volume (_copertine/icone.json, con il PNG accanto): il
libro dopo, nello stesso posto, le riusa senza ridisegnare.
"""

import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone

from src import config
from src.copertina_pop import FONDI, INCHIOSTRI, TIPI, abbinamenti, png_fronte, valida_pop
from src.costs import costo_chiamata

LIBRERIA = config.ENGINE_ROOT / "stampa" / "icone" / "libreria.json"
MODELLO = "claude-sonnet-5-5"


def _avanza(riga: str) -> None:
    """Una riga di avanzamento, subito: il disegno dura minuti, e chi guarda i log deve vedere che lavora."""
    print(riga, flush=True)


# ---------------------------------------------------------------- le icone

def carica_icone() -> dict:
    try:
        return json.loads(LIBRERIA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def file_disegnate():
    from src.disegno_copertina import cartella

    return cartella() / "icone.json"


def carica_disegnate() -> dict:
    try:
        return json.loads(file_disegnate().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def icone_complete() -> dict:
    """La libreria più le icone disegnate per libri passati; a parità di chiave vince la libreria.

    Solo quelle che passano la validazione di oggi: un'icona disegnata con un
    fondo che la tavolozza non ha più si ridisegna, non si stampa.
    """
    libreria = carica_icone()
    # Prima la libreria, poi le icone scelte a mano tra le varianti
    # (src/varianti_icone.py), poi le altre disegnate al volo. Un'icona
    # disegnata con lo stesso soggetto di una della libreria non si offre.
    nomi = {_nome(v) for v in libreria.values()}
    disegnate = {k: v for k, v in carica_disegnate().items() if k not in libreria and _nome(v) not in nomi}
    approvate = {k: v for k, v in disegnate.items() if v.get("approvata")}
    tutte = {**libreria, **approvate, **{k: v for k, v in disegnate.items() if k not in approvate}}
    return {k: v for k, v in tutte.items() if not valida_pop(componi(v, "Prova"))}


def _nome(voce: dict) -> str:
    return re.sub(r"[^a-z]", "", (voce.get("nome") or "").lower().replace("tour ", "torre "))


def _registra(chiave: str, voce: dict, png: bytes | None) -> None:
    """Aggiunge l'icona alle disegnate, rileggendo il file subito prima: due libri
    possono finire insieme, e nessuno deve cancellare l'altro."""
    f = file_disegnate()
    f.parent.mkdir(parents=True, exist_ok=True)
    tutte = carica_disegnate()
    tutte[chiave] = voce
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(tutte, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)
    if png:
        (f.parent / f"icona_{chiave}.png").write_bytes(png)


def togli_approvate(meta: str) -> None:
    """Toglie dalle icone le approvate di una meta: una nuova scelta prende il loro posto."""
    f = file_disegnate()
    tutte = carica_disegnate()
    via = [k for k, v in tutte.items() if v.get("approvata") and (v.get("meta") == meta or k == meta)]
    if not via:
        return
    for k in via:
        del tutte[k]
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(tutte, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def componi(voce: dict, titolo: str) -> dict:
    """Icona + titolo = il progetto della copertina."""
    return {"stile": "pop", "titolo": titolo, "nome": voce.get("nome", ""), "fondo": voce["fondo"],
            "colore_titolo": voce["colore_titolo"], "colore_anno": voce["colore_anno"], "forme": voce["forme"]}


def _luoghi_del_viaggio(brief) -> list[str]:
    return [re.sub(r"\s*\(.*?\)", "", t.luogo).strip() for t in sorted(brief.tappe, key=lambda t: t.ordine)]


def _tappe_con_notti(brief) -> str:
    """«Madrid (5 notti), Toledo (1 notte)»: dove si dorme di più è la base del viaggio."""
    pezzi = []
    for t in sorted(brief.tappe, key=lambda t: t.ordine):
        nome = re.sub(r"\s*\(.*?\)", "", t.luogo).strip()
        pezzi.append(f"{nome} ({t.notti} nott{'e' if t.notti == 1 else 'i'})" if t.notti else f"{nome} (in giornata)")
    return ", ".join(pezzi)


# Le lettere che senza accento non diventano una lettera latina: si scrivono come
# le scrive chi non le ha sulla tastiera (Svolvær → Svolvaer, Łódź → Lodz).
_TRASLITTERA = str.maketrans({"æ": "ae", "Æ": "ae", "ø": "o", "Ø": "o", "ł": "l", "Ł": "l", "ß": "ss",
                              "œ": "oe", "Œ": "oe", "ð": "d", "Ð": "d", "þ": "th", "Þ": "th", "đ": "d", "Đ": "d"})


def _semplice(testo: str) -> str:
    """Minuscolo e senza accenti: «Córdoba» e «cordoba», «Svolvær» e «Svolvaer» si trovano."""
    testo = testo.translate(_TRASLITTERA)
    return unicodedata.normalize("NFKD", testo).encode("ascii", "ignore").decode().lower().strip()


def pertinente(voce: dict, brief) -> bool:
    """L'icona sta nel viaggio? Un luogo preciso («dove») solo se è tra le tappe;
    un soggetto generico se i suoi luoghi toccano le tappe. Controllo del motore,
    per nomi: la scelta di Sonnet guarda anche i nomi diversi della stessa città."""
    tappe = [t for t in (_semplice(l) for l in _luoghi_del_viaggio(brief)) if t]
    # Parole intere, e niente nomi di una o due lettere: «Å» (un paese delle Lofoten)
    # senza accento è «a», e starebbe dentro quasi ogni tappa.
    luoghi = [x for x in (_semplice(l) for l in (voce.get("dove") or voce.get("luoghi") or [])) if len(x) >= 3]
    return any(_contiene(t, l) or _contiene(l, t) for l in luoghi for t in tappe)


def _contiene(testo: str, nome: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(nome)}(?![a-z0-9])", testo))


# Come si sceglie il titolo: la base del viaggio, non sempre il paese.
REGOLA_TITOLO = ("il luogo del viaggio come lo dice un lettore italiano, al massimo tre parole: la città se il "
                 "viaggio ha base lì, anche con qualche gita fuori (Madrid con Toledo e Segovia è «Madrid»); la "
                 "regione se il viaggio gira una regione (Andalusia, Highlands); il paese solo se il viaggio lo "
                 "attraversa (Giappone, Vietnam)")

# Quando un'icona sta nel viaggio.
REGOLA_LUOGO = ("Il soggetto deve stare nel viaggio. Se è un luogo preciso (un monumento, un edificio, un ponte, "
                "un paesaggio di un posto), deve essere in una delle tappe, meglio quella dove si dorme di più: la "
                "Mezquita solo se si passa da Cordova, l'acquedotto di Segovia non per un viaggio che a Segovia non "
                "va. Altrimenti un soggetto del paese o della regione che vale ovunque nel viaggio: un cibo, un "
                "oggetto, un mezzo, un animale. Mai il monumento di un posto dove il viaggio non passa.")


# ---------------------------------------------------------------- la scelta

def scelta_del_motore(brief, icone: dict) -> dict | None:
    """Senza modello: la prima icona che sta nel viaggio (vedi pertinente)."""
    for chiave, voce in icone.items():
        if pertinente(voce, brief):
            return {"icona": chiave, "titolo": _titolo_del_motore(brief, voce)}
    return None


def _titolo_del_motore(brief, voce: dict) -> str:
    """La base del viaggio se c'è (più di metà delle notti in un posto), se no il luogo dell'icona."""
    unici = list(dict.fromkeys(_luoghi_del_viaggio(brief)))
    notti = {}
    for t in brief.tappe:
        nome = re.sub(r"\s*\(.*?\)", "", t.luogo).strip()
        notti[nome] = notti.get(nome, 0) + (t.notti or 0)
    totale = sum(notti.values())
    base = max(notti, key=notti.get) if notti else ""
    if len(unici) == 1 or (totale and notti.get(base, 0) * 2 > totale):
        return (unici[0] if len(unici) == 1 else base)[:28]
    return (voce.get("luoghi") or [unici[0] if unici else ""])[0][:28]


def _istruzioni_scelta(brief, libro: dict, icone: dict) -> str:
    from src.copertina import _attacco

    a_mano = set(carica_icone()) | {k for k, v in icone.items() if v.get("approvata")}
    def dove(v):
        return (f'luogo preciso, si trova a: {", ".join(v["dove"])}' if v.get("dove")
                else f'vale ovunque in: {", ".join(v.get("luoghi") or [])}')

    voci = "\n".join(f'- "{k}": {v["nome"]} ({dove(v)}; {v.get("tratti", "")})'
                     + (" [scelta a mano]" if k in a_mano else "") for k, v in icone.items())
    quando = f"dal {brief.date.inizio} al {brief.date.fine}" if brief.date.inizio else "date non note"
    return f"""Scegli l'icona della copertina di una guida di viaggio scritta per un viaggio preciso. La copertina è un manifesto: un colore pieno, il nome del luogo in grande, un'icona al centro.

Il viaggio: tappe {_tappe_con_notti(brief)}; {quando}.
L'attacco del libro: «{_attacco(libro, parole=80)}»

Le icone disponibili (già disegnate):
{voci}

Scegli:
- "icona": la chiave dell'icona che un lettore associa subito a QUESTO viaggio; null se nessuna è di questo viaggio. {REGOLA_LUOGO} Un'icona «luogo preciso» va solo se quel posto è tra le tappe (anche scritto in un'altra lingua: Cordova e Córdoba sono la stessa città). Mai un'icona di un altro paese. Se più icone vanno bene, preferisci quelle [scelta a mano] e quelle della tappa dove si dorme di più.
- "titolo": {REGOLA_TITOLO}.

Rispondi SOLO con JSON: {{"icona": "...", "titolo": "..."}}"""


def primo_json(testo: str) -> dict | None:
    """Il primo oggetto JSON di una risposta, anche se dopo il modello ha scritto altro."""
    inizio = testo.find("{")
    if inizio < 0:
        return None
    try:
        dati, _ = json.JSONDecoder().raw_decode(testo[inizio:])
    except ValueError:
        return None
    return dati if isinstance(dati, dict) else None


def scelta_del_modello(client, brief, libro: dict, icone: dict) -> tuple[dict | None, float]:
    """{"icona": chiave o None, "titolo"}; None se la risposta non si può usare."""
    response = client.messages.create(model=MODELLO, max_tokens=4000, output_config={"effort": "low"},
                                      messages=[{"role": "user", "content": _istruzioni_scelta(brief, libro, icone)}])
    costo = costo_chiamata(MODELLO, response.usage.model_dump()).get("costo_usd") or 0.0
    s = primo_json("".join(b.text for b in response.content if b.type == "text"))
    if not s or "icona" not in s:
        return None, costo
    icona, titolo = s.get("icona"), str(s.get("titolo") or "").strip()
    if icona is None:
        return {"icona": None, "titolo": titolo}, costo
    if icona not in icone or not (1 <= len(titolo) <= 28):
        return None, costo
    return {"icona": icona, "titolo": titolo}, costo


# ---------------------------------------------------------------- il disegno

SCHEMA_ICONA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["nessuno", "nome", "luoghi", "dove", "tratti", "titolo", "fondo", "colore_titolo", "colore_anno",
                 "forme"],
    "properties": {
        "nessuno": {"type": "boolean"},
        "nome": {"type": "string"},
        "luoghi": {"type": "array", "items": {"type": "string"}},
        "dove": {"type": "array", "items": {"type": "string"}},
        "tratti": {"type": "string"},
        "titolo": {"type": "string"},
        "fondo": {"type": "string", "enum": list(FONDI)},
        "colore_titolo": {"type": "string"},
        "colore_anno": {"type": "string"},
        "forme": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["tipo", "colore", "n", "d", "testo"],
            "properties": {"tipo": {"type": "string", "enum": list(TIPI)}, "colore": {"type": "string"},
                           "n": {"type": "array", "items": {"type": "number"}},
                           "d": {"type": "string"}, "testo": {"type": "string"}}}},
    },
}

REGOLE = """Le regole del disegno:
- Il riquadro è 200×200 unità; y cresce verso il basso. Sul libro è largo circa 11 cm: un'unità è poco più di mezzo millimetro.
- L'icona sta al centro, tra x=10 e x=190 e tra y=15 e y=185, e riempie il riquadro: almeno 140 unità nel suo lato più lungo. Se poggia a terra, la base sta tra y=165 e y=180.
- Le forme si dipingono in ordine: la prima sta sotto. I tipi:
  - "tracciato": "d" con i soli comandi assoluti M, L, C, Q, S, Z, i numeri sempre a coppie x,y, e comincia con M. Si riempie del colore. Niente minuscole, niente H, V, A.
  - "cerchio": "n" = [cx, cy, r]
  - "ellisse": "n" = [cx, cy, rx, ry]
  - "rettangolo": "n" = [x, y, larghezza, altezza, raggio degli angoli]
  - "linea": "n" = [x1, y1, x2, y2, spessore], con gli estremi arrotondati
  - "testo": "n" = [x, y, corpo] e "testo": solo l'insegna che l'oggetto ha davvero e che aiuta a riconoscerlo (TAXI sul taxi di New York, TUK TUK sul tuk-tuk). Mai la scritta di un altro oggetto (TAXI su un tuk-tuk), mai un marchio (CADILLAC), mai parole a caso (BANK su un autobus), mai il nome del luogo. Al massimo 8 lettere maiuscole, centrata su x con la base a y.
  I campi che una forma non usa restano vuoti: "d": "", "testo": "", "n": [].
- Nessun numero sotto -2 o sopra 202.
- Lo stile è quello dei pittogrammi dei manifesti di viaggio: forme geometriche piene e semplici, simmetriche quando il soggetto lo è, il soggetto di fronte o di profilo. Niente contorni neri attorno alle forme, niente sfumature, niente ombre realistiche: le parti si distinguono per colore.
- Da 3 a 6 colori nell'icona, pieni, mai al neon. Il colore principale dell'icona deve staccarsi bene dal fondo.
- Semplice e al punto: si deve capire in un secondo, anche in piccolo. Nessun dettaglio sotto le 4 unità; le linee spesse almeno 3. Da 3 a 25 forme: meglio dieci forme giuste che trenta piccole.
- Le parti che nel vero si toccano, nel disegno si sovrappongono: niente pezzi sospesi.
- Un soggetto solo, da solo: mai un collage e mai una scena. Niente contorno intorno al soggetto (palme, mare, onde, sole, montagne o piramidi sullo sfondo, nuvole, prato), salvo che sia parte del soggetto stesso. Niente soggetti che per leggersi chiedono tanti dettagli (volti, maschere, persone): si vede che sono tante forme messe insieme.
- Niente bandiere, scritte o simboli aggiunti per far capire il paese: il nome del luogo è già scritto in grande sopra l'icona. Una bandiera solo se fa davvero parte del soggetto.

I colori della copertina:
- "fondo": uno di questi, per nome: """ + ", ".join(f"{k} ({v})" for k, v in FONDI.items()) + """. È il colore di un manifesto pop, non il cielo dietro il soggetto: pieno e acceso, scelto perché l'icona ci salti fuori sopra, ma del carattere del luogo: caldi per il Marocco o l'Egitto, freddi per l'Islanda o la Norvegia, il blu per la Grecia. Pop sì, fuori luogo no: niente rosa a Marrakech, niente rosso in Islanda.
- "colore_titolo": il colore del nome del luogo, grande in alto: deve leggersi benissimo sul fondo (contrasto almeno 3:1). Per ogni fondo, questi si leggono: """ + "; ".join(
    f"{f}: " + ", ".join(f"{n} ({INCHIOSTRI[n]})" for n in ns) for f, ns in abbinamenti().items()) + """. Puoi usare anche un colore dell'icona, se si legge altrettanto bene: lega titolo e disegno. Il titolo resta di un colore pieno e deciso: se un colore dell'icona gli è vicino ma non uguale (due gialli, due rossi), cambia quello dell'icona, non il titolo.
- "colore_anno": un secondo colore, per l'anno sotto il titolo, diverso dal titolo e anche lui ben leggibile sul fondo."""


def _esempi(libreria: dict) -> str:
    return "\n".join(json.dumps({"nome": v["nome"], "tratti": v.get("tratti", ""), "fondo": v["fondo"],
                                 "colore_titolo": v["colore_titolo"], "colore_anno": v["colore_anno"],
                                 "forme": v["forme"]}, ensure_ascii=False)
                     for v in list(libreria.values())[:3])


def _istruzioni(brief, libro: dict, libreria: dict, indicazione: str = "") -> str:
    from src.copertina import _attacco

    quando = f"dal {brief.date.inizio} al {brief.date.fine}" if brief.date.inizio else "date non note"
    return f"""Disegni l'icona della copertina di una guida di viaggio scritta per un viaggio preciso. Lo stile della collana è fisso, quello di un manifesto: un fondo di colore pieno, il nome del luogo in grande in alto, l'anno, e al centro un'icona piatta. Il tuo lavoro è l'icona, con i colori della copertina.

Il viaggio: tappe {_tappe_con_notti(brief)}; {quando}.
L'attacco del libro: «{_attacco(libro, parole=80)}»

{REGOLE}

Tre icone della libreria, approvate, come esempio di misura, densità e stile (i colori sono in #rrggbb; tu per il fondo scrivi il nome):
{_esempi(libreria)}

Scegli il soggetto: l'oggetto o il simbolo che un lettore italiano associa subito a questo viaggio e che si riconosce anche disegnato con poche forme: un monumento (la Tour Eiffel), un mezzo (il taxi giallo, il tram di Lisbona), un cibo o un oggetto tipico (il pastel de nata, la gondola, il bretzel). Preferisci un soggetto che sta bene da solo al centro di una copertina e che metta allegria. Deve essere il motivo per cui si va in quel posto, o il simbolo che tutti gli associano: non una curiosità di secondo piano (in Islanda non si va per una chiesa di Reykjavík, e il suo cavallo non è il simbolo del paese). {REGOLA_LUOGO} Se il viaggio non ha nessun simbolo, metti "nessuno": true e lascia vuoti gli altri campi.{f'''

Per questa copertina in particolare: {indicazione}''' if indicazione else ''}

Ragiona prima sulla forma vera: le parti, le proporzioni, cosa la distingue da un oggetto qualsiasi. Poi traccia le coordinate.

Campi: "nome" (il soggetto in italiano), "luoghi" (la regione e il paese a cui appartiene, come li scrive un viaggiatore italiano), "dove" (se il soggetto è un luogo preciso: sempre la città o il paese abitato dove si trova, perché chi viaggia scrive la città e non la piazza (Madrid per la Puerta del Sol), poi se vuoi il nome del sito, in italiano e nella lingua del posto se è diversa, come «Cordova», «Córdoba»; mai regioni, stati o paesi; vuoto se è un soggetto che vale ovunque nel paese o nella regione, come un cibo, un oggetto, un mezzo, un animale), "tratti" (una frase: cosa lo rende riconoscibile), "titolo" ({REGOLA_TITOLO}), "fondo", "colore_titolo", "colore_anno", "forme"."""


# Il lettore alla cieca dice solo COSA vede, non dove: chi ha in mano il libro
# sa già dove va (il titolo è lì sopra, e il libro l'ha comprato per quel
# viaggio). Chiedergli di indovinare il paese faceva bocciare un cammello per il
# Marocco («potrebbe essere Dubai») e aggiungere bandiere a caso per farsi capire.
CIECO = """Questa è l'icona sulla copertina di una guida di viaggio. Cosa raffigura? Dillo in poche parole, come lo diresti a un amico («un cammello», «un acquedotto romano», «una padella di paella»): "cosa". E quanto ne sei sicuro da 1 a 10: "sicurezza"."""

SCHEMA_SOGGETTO = {
    "type": "object",
    "additionalProperties": False,
    "required": ["cosa", "sicurezza"],
    "properties": {"cosa": {"type": "string"}, "sicurezza": {"type": "integer"}},
}


def _visto(cieco: dict) -> str:
    """Cosa ha visto il lettore alla cieca (anche nei giri salvati prima, che avevano «luogo»)."""
    return str(cieco.get("cosa") or cieco.get("luogo") or "")


def _giudizio_istruzioni(nome: str, luogo: str, cieco: dict, tappe: str = "") -> str:
    paragrafo_tappe = (f"\n\nLe tappe del viaggio: {tappe}. Se il soggetto è un luogo preciso (un monumento, un "
                       "edificio, un ponte), deve essere in una di queste tappe: la Mezquita solo se il viaggio "
                       "passa da Cordova.") if tappe else ""
    return f"""Questa è la copertina di una guida di viaggio per {luogo}. Lo stile della collana è fisso: un fondo di colore pieno, il nome del luogo in grande in alto («{luogo}»), l'anno, un'icona piatta al centro e le scritte piccole in basso. L'icona dovrebbe essere: {nome}.

Un lettore ha guardato l'icona senza sapere cosa doveva essere e ha detto che raffigura: «{_visto(cieco)}» (sicurezza {cieco.get("sicurezza")}/10).

Chi guarda questa copertina sa già che è una guida di {luogo}: il titolo è lì sopra, e il libro l'ha comprato per quel viaggio. L'icona non deve far indovinare il paese da sola: deve raffigurare bene il suo soggetto, e il soggetto deve appartenere a quel viaggio. Che esista anche altrove non è un difetto: un cammello per il Marocco va benissimo anche se i cammelli ci sono anche a Dubai, la paella va bene per Valencia anche se la si mangia in tutta la Spagna, l'acquedotto per Segovia anche se di acquedotti romani ce ne sono altri. È un difetto solo se il soggetto richiama chiaramente un ALTRO posto (la Tour Eiffel su una guida di Roma) o se non c'entra con questo viaggio.{paragrafo_tappe}

Si giudicano l'icona e i colori; l'impaginazione e i caratteri sono fissi e non sono difetti.
- "sembra": cosa raffigura a prima vista, in poche parole.
- "riconoscibile": true se il soggetto si capisce (il lettore l'ha detto, o qualcosa di equivalente: «un dromedario» per «un cammello»; oppure chiunque, sapendo che è {nome}, lo vede subito) E il soggetto appartiene al viaggio a {luogo}{" e alle sue tappe" if tappe else ""}.
- "voto": da 1 a 10. 9–10: un manifesto di viaggio da appendere, pulito e allegro; 8: chiaro e piacevole, piccoli difetti; 6–7: si capisce a fatica, oppure è goffo; sotto 6: sembra altro, o è brutto.
- "problemi": i difetti concreti che si possono correggere nel disegno, ognuno con il punto dove sta e cosa fare: proporzioni sbagliate, pezzi staccati o sovrapposti male, forme che sembrano altro, dettagli troppo piccoli, l'icona che si confonde col fondo, troppi colori o colori che stonano, il titolo che si legge male sul fondo, un'aria da clipart, una scena dove basterebbe il soggetto da solo, scritte che non sono l'insegna vera dell'oggetto (un marchio, una parola a caso, la scritta di un altro oggetto). Non chiedere mai di aggiungere bandiere, scritte o simboli per far capire il paese: lo dice il titolo. Vuoto se non ce ne sono."""


def _forma_pulita(f: dict) -> dict:
    tipo = f.get("tipo")
    pulita = {"tipo": tipo, "colore": str(f.get("colore", "")).upper()}
    if tipo == "tracciato":
        pulita["d"] = str(f.get("d", "")).strip()
    else:
        pulita["n"] = [round(float(x), 2) for x in f.get("n") or []]
    if tipo == "testo":
        pulita["testo"] = str(f.get("testo", "")).strip()
    return pulita


def _dove_pulito(dove: list, luoghi: list) -> list[str]:
    """Le località di un luogo preciso, senza le regioni e i paesi che il disegnatore
    ha messo anche tra i «luoghi» («Yucatán», «Messico»): un viaggio lì non passa per
    forza dal monumento. Se restasse vuoto si tiene com'era: meglio troppo stretto
    che un monumento «che vale ovunque»."""
    dove = [str(d).strip() for d in dove if str(d).strip()]
    regioni = {_semplice(str(l)) for l in luoghi}
    stretto = [d for d in dove if _semplice(d) not in regioni and len(_semplice(d)) >= 3]
    return stretto or dove


def _voce(dati: dict) -> dict:
    fondo = FONDI.get(dati.get("fondo"), dati.get("fondo"))
    return {"nome": dati["nome"].strip(), "luoghi": [l for l in dati.get("luoghi") or [] if l.strip()],
            "dove": _dove_pulito(dati.get("dove") or [], dati.get("luoghi") or []),
            "tratti": dati.get("tratti", "").strip(), "fondo": fondo,
            "colore_titolo": str(dati.get("colore_titolo", "")).upper(),
            "colore_anno": str(dati.get("colore_anno", "")).upper(),
            "forme": [_forma_pulita(f) for f in dati.get("forme") or []]}


def disegna_icona(client, brief, libro: dict, libreria: dict, cartella_giri=None, indicazione: str = "") -> dict:
    """Disegna, giudica, ridisegna. Ritorna {voce, titolo, png, giri, costo_usd, ultima};
    voce è None se il viaggio non ha un simbolo o se nessun disegno ha passato il giudice.
    `ultima` è l'ultimo disegno valido, anche bocciato ({voce, titolo, png}): per
    farlo vedere a chi sceglie a mano. `indicazione` orienta la scelta del soggetto."""
    from src.disegno_copertina import SCHEMA_GIUDIZIO, _chiama, _immagine

    messaggi = [{"role": "user", "content": _istruzioni(brief, libro, libreria, indicazione)}]
    costo, giri, migliore, rifiniture, ultima = 0.0, [], None, 0, None
    for giro in range(1, config.COPERTINA_GIRI + 1):
        _avanza(f"Icona al volo, giro {giro}: il disegnatore sta disegnando (qualche minuto)…")
        risposta, dati, c = _chiama(client, messaggi, SCHEMA_ICONA, 32000)
        costo += c
        messaggi.append({"role": "assistant", "content": risposta.content})
        if dati.get("nessuno"):
            print(f"Icona al volo: il viaggio non ha un simbolo da disegnare ({dati.get('tratti') or ''}).")
            return {"voce": None, "titolo": None, "png": None, "giri": giri, "costo_usd": round(costo, 4),
                    "ultima": ultima}
        voce = _voce(dati)
        titolo = (dati.get("titolo") or "").strip()[:28] or voce["nome"][:28]
        progetto = componi(voce, titolo)
        errori = valida_pop(progetto)
        if errori:
            _avanza(f"Icona al volo, giro {giro}: il disegno non passa il controllo ({'; '.join(errori[:3])}).")
            giri.append({"giro": giro, "errori": errori})
            if migliore is not None:
                break   # la rifinitura non è valida: resta la versione che passava
            messaggi.append({"role": "user", "content": "Il disegno non passa il controllo: " + "; ".join(errori)
                             + ". Correggi e rimanda il disegno intero, con le stesse regole."})
            continue
        _avanza(f"Icona al volo, giro {giro}: {voce['nome']}, {len(voce['forme'])} forme, fondo {dati.get('fondo')}; "
                "la guardano il lettore alla cieca e il critico…")
        png = png_fronte(brief, libro, progetto, coperto=True)
        _, cieco, c = _chiama(client, [{"role": "user", "content": [
            _immagine(png), {"type": "text", "text": CIECO}]}], SCHEMA_SOGGETTO, 4000, effort="low")
        costo += c
        png = png_fronte(brief, libro, progetto)
        _, giudizio, c = _chiama(client, [{"role": "user", "content": [
            _immagine(png), {"type": "text", "text": _giudizio_istruzioni(voce["nome"], titolo, cieco,
                                                                          _tappe_con_notti(brief))}]}],
            SCHEMA_GIUDIZIO, 8000)
        costo += c
        ultima = {"voce": voce, "titolo": titolo, "png": png}
        if cartella_giri is not None:
            cartella_giri.mkdir(parents=True, exist_ok=True)
            (cartella_giri / f"icona_giro_{giro}.png").write_bytes(png)
        voto = int(giudizio.get("voto") or 0)
        passa = bool(giudizio.get("riconoscibile")) and voto >= config.COPERTINA_VOTO_MIN
        giri.append({"giro": giro, "voto": voto, "alla_cieca": cieco, "sembra": giudizio.get("sembra"),
                     "problemi": giudizio.get("problemi") or []})
        _avanza(f"Icona al volo, giro {giro}: {voce['nome']}; alla cieca «{_visto(cieco)}» "
                f"({cieco.get('sicurezza')}/10); voto {voto}{' (passa)' if passa else ''}; "
                f"difetti: {'; '.join(giudizio.get('problemi') or []) or 'nessuno'}.")
        problemi = "\n".join(f"- {p}" for p in giudizio.get("problemi") or []) or "- (nessuno elencato)"
        if passa:
            # A parità di voto vince la più recente: è quella che ha corretto i
            # difetti dell'altra (il critico dà quasi sempre 8, a ogni giro).
            if migliore is None or voto >= migliore["voto"]:
                migliore = {"voce": voce, "titolo": titolo, "png": png, "voto": voto}
            # Passa. Se il critico ha ancora difetti, UN giro di rifinitura: il
            # primo corregge i difetti veri (proporzioni, pezzi che sembrano
            # altro); dopo, il critico trova sempre qualche ritocco, e rifinire
            # ancora costa senza migliorare.
            if (voto >= 9 or not giudizio.get("problemi") or rifiniture >= config.COPERTINA_RIFINITURE
                    or giro == config.COPERTINA_GIRI):
                break
            rifiniture += 1
            _avanza(f"Icona al volo, giro {giro}: passa, ma ci sono difetti da correggere: un giro di rifinitura.")
            messaggi.append({"role": "user", "content": [
                _immagine(png),
                {"type": "text", "text": f"Ecco la copertina come viene stampata. Va già bene (voto {voto}/10, un lettore la riconosce), ma un critico ha trovato questi difetti:\n{problemi}\n\nRifinisci l'icona correggendoli, e rimandala intera. Stesso soggetto; i colori cambiali solo dove i difetti lo chiedono."}]})
            continue
        if migliore is not None:
            break   # la rifinitura è venuta peggio: resta la versione che passava
        messaggi.append({"role": "user", "content": [
            _immagine(png),
            {"type": "text", "text": f"Ecco la copertina come viene stampata. Un lettore che la guarda dice che sembra: «{giudizio.get('sembra')}» (voto {voto}/10). I problemi:\n{problemi}\n\nRidisegna l'icona intera correggendoli. Stesso soggetto, salvo che non si possa rendere riconoscibile: allora scegline un altro del viaggio."}]})
    esito = {"voce": None, "titolo": None, "png": None, "giri": giri, "costo_usd": round(costo, 4), "ultima": ultima}
    if migliore:
        migliore["voce"].update({"disegnata": True, "voto": migliore["voto"],
                                 "quando": datetime.now(timezone.utc).isoformat()})
        esito.update(voce=migliore["voce"], titolo=migliore["titolo"], png=migliore["png"])
    else:
        print("Icona al volo: nessun disegno ha passato il giudice.", file=sys.stderr)
    return esito


# ---------------------------------------------------------------- tutto insieme

def prepara_pop(brief, libro: dict, client=None, cartella_giri=None, ridisegna: bool = False) -> dict:
    """Sceglie o disegna l'icona. Ritorna {progetto, scelta, scelto_da, costo_usd, disegno};
    progetto è None se il libro non ha un'icona.

    Con `ridisegna` non guarda le icone già disegnate e ne disegna una nuova, che
    prende il posto di quella disegnata prima con lo stesso nome (per le prove).
    """
    from src.disegno_copertina import chiave_libera

    icone = icone_complete()
    scelta, costo, da, disegno = None, 0.0, "motore", None
    if client is not None and icone and not ridisegna:
        _avanza(f"Icona: cerco tra le {len(icone)} icone già disegnate…")
        try:
            scelta, costo = scelta_del_modello(client, brief, libro, icone)
            da = MODELLO
        except Exception as exc:
            print(f"Icona: la scelta del modello non è riuscita ({exc!r}), scelgo io.", file=sys.stderr, flush=True)
        # La regola vale sempre: un'icona di un luogo preciso solo se quel luogo è tra le tappe.
        voce = icone.get((scelta or {}).get("icona") or "")
        if voce and voce.get("dove") and not pertinente(voce, brief):
            _avanza(f"Icona: «{scelta['icona']}» è di {', '.join(voce['dove'])}, che non è tra le tappe: non la uso.")
            scelta = None
    if scelta is None and not ridisegna:
        scelta, da = scelta_del_motore(brief, icone), "motore"
    if scelta and scelta.get("icona"):
        _avanza(f"Icona: «{scelta['icona']}» dalla libreria (scelta: {da}).")
    elif client is not None and config.COPERTINA_AL_VOLO:
        _avanza(f"Icona: nessuna icona della libreria è di questo viaggio, la disegno "
                f"(fino a {config.COPERTINA_GIRI} giri).")
    if not (scelta and scelta.get("icona")) and client is not None and config.COPERTINA_AL_VOLO:
        try:
            esito = disegna_icona(client, brief, libro, carica_icone(), cartella_giri)
            costo += esito["costo_usd"]
            disegno = {"giri": esito["giri"], "costo_usd": esito["costo_usd"]}
            if esito["voce"]:
                chiave = chiave_libera(esito["voce"]["nome"], carica_icone() if ridisegna else icone)
                _registra(chiave, esito["voce"], esito["png"])
                icone[chiave] = esito["voce"]
                scelta, da = {"icona": chiave, "titolo": esito["titolo"]}, config.MODEL_COPERTINA
                disegno["icona"] = chiave
        except Exception as exc:
            print(f"Icona: il disegno al volo non è riuscito ({exc!r}).", file=sys.stderr)
    progetto = None
    if scelta and scelta.get("icona"):
        progetto = componi(icone[scelta["icona"]], scelta["titolo"])
        errori = valida_pop(progetto)
        if errori:
            print(f"Icona: progetto non valido ({errori}).", file=sys.stderr)
            progetto = None
    return {"progetto": progetto, "scelta": scelta, "scelto_da": da, "costo_usd": round(costo, 4), "disegno": disegno}
