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


def componi(voce: dict, titolo: str) -> dict:
    """Icona + titolo = il progetto della copertina."""
    return {"stile": "pop", "titolo": titolo, "nome": voce.get("nome", ""), "fondo": voce["fondo"],
            "colore_titolo": voce["colore_titolo"], "colore_anno": voce["colore_anno"], "forme": voce["forme"]}


def _luoghi_del_viaggio(brief) -> list[str]:
    return [re.sub(r"\s*\(.*?\)", "", t.luogo).strip() for t in sorted(brief.tappe, key=lambda t: t.ordine)]


# ---------------------------------------------------------------- la scelta

def scelta_del_motore(brief, icone: dict) -> dict | None:
    """Senza modello: la prima icona che appartiene a una tappa."""
    luoghi = [l.lower() for l in _luoghi_del_viaggio(brief)]
    for chiave, voce in icone.items():
        if any(any(lv.lower() in l or l in lv.lower() for l in luoghi) for lv in voce.get("luoghi", [])):
            unici = list(dict.fromkeys(_luoghi_del_viaggio(brief)))
            return {"icona": chiave, "titolo": unici[0] if len(unici) == 1 else voce["luoghi"][0]}
    return None


def _istruzioni_scelta(brief, libro: dict, icone: dict) -> str:
    from src.copertina import _attacco

    a_mano = set(carica_icone()) | {k for k, v in icone.items() if v.get("approvata")}
    voci = "\n".join(f'- "{k}": {v["nome"]} (luoghi: {", ".join(v.get("luoghi") or [])}; {v.get("tratti", "")})'
                     + (" [scelta a mano]" if k in a_mano else "") for k, v in icone.items())
    quando = f"dal {brief.date.inizio} al {brief.date.fine}" if brief.date.inizio else "date non note"
    return f"""Scegli l'icona della copertina di una guida di viaggio scritta per un viaggio preciso. La copertina è un manifesto: un colore pieno, il nome del luogo in grande, un'icona al centro.

Il viaggio: tappe {", ".join(_luoghi_del_viaggio(brief))}; {quando}.
L'attacco del libro: «{_attacco(libro, parole=80)}»

Le icone disponibili (già disegnate):
{voci}

Scegli:
- "icona": la chiave dell'icona che un lettore associa subito a QUESTO viaggio; null se nessuna è di questo viaggio. Mai un'icona di un altro paese, e mai quella di un posto che nel viaggio è solo di passaggio. Se più icone vanno bene, preferisci quelle [scelta a mano].
- "titolo": il luogo del viaggio come lo dice un lettore italiano, al massimo tre parole (il paese per un viaggio in più città, la città per un viaggio in una città sola).

Rispondi SOLO con JSON: {{"icona": "...", "titolo": "..."}}"""


def scelta_del_modello(client, brief, libro: dict, icone: dict) -> tuple[dict | None, float]:
    """{"icona": chiave o None, "titolo"}; None se la risposta non si può usare."""
    response = client.messages.create(model=MODELLO, max_tokens=4000, output_config={"effort": "low"},
                                      messages=[{"role": "user", "content": _istruzioni_scelta(brief, libro, icone)}])
    costo = costo_chiamata(MODELLO, response.usage.model_dump()).get("costo_usd") or 0.0
    testo = "".join(b.text for b in response.content if b.type == "text")
    inizio, fine = testo.find("{"), testo.rfind("}")
    if inizio < 0 or fine < inizio:
        return None, costo
    s = json.loads(testo[inizio:fine + 1])
    if "icona" not in s:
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
    "required": ["nessuno", "nome", "luoghi", "tratti", "titolo", "fondo", "colore_titolo", "colore_anno", "forme"],
    "properties": {
        "nessuno": {"type": "boolean"},
        "nome": {"type": "string"},
        "luoghi": {"type": "array", "items": {"type": "string"}},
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
  - "testo": "n" = [x, y, corpo] e "testo": una scritta che fa parte dell'oggetto (TAXI sull'insegna), al massimo 8 lettere maiuscole, centrata su x con la base a y. Mai il nome del luogo.
  I campi che una forma non usa restano vuoti: "d": "", "testo": "", "n": [].
- Nessun numero sotto -2 o sopra 202.
- Lo stile è quello dei pittogrammi dei manifesti di viaggio: forme geometriche piene e semplici, simmetriche quando il soggetto lo è, il soggetto di fronte o di profilo. Niente contorni neri attorno alle forme, niente sfumature, niente ombre realistiche: le parti si distinguono per colore.
- Da 3 a 6 colori nell'icona, pieni e caldi, mai al neon. Il colore principale dell'icona deve staccarsi bene dal fondo.
- Nessun dettaglio sotto le 4 unità; le linee spesse almeno 3. Meglio venti forme giuste che cento piccole: da 3 a 60 forme.
- Le parti che nel vero si toccano, nel disegno si sovrappongono: niente pezzi sospesi.
- Un soggetto solo, mai un collage.
- Niente bandiere, scritte o simboli aggiunti per far capire il paese: il nome del luogo è già scritto in grande sopra l'icona. Una bandiera solo se fa davvero parte del soggetto.

I colori della copertina:
- "fondo": uno di questi, per nome: """ + ", ".join(f"{k} ({v})" for k, v in FONDI.items()) + """. È il colore di un manifesto pop, non il cielo dietro il soggetto: pieno e acceso, scelto perché l'icona ci salti fuori sopra e perché metta allegria. Un'icona gialla sta bene sul cobalto o sul viola, una scura sul giallo, sul lime o sul corallo.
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

Il viaggio: tappe {", ".join(_luoghi_del_viaggio(brief))}; {quando}.
L'attacco del libro: «{_attacco(libro, parole=80)}»

{REGOLE}

Tre icone della libreria, approvate, come esempio di misura, densità e stile (i colori sono in #rrggbb; tu per il fondo scrivi il nome):
{_esempi(libreria)}

Scegli il soggetto: l'oggetto o il simbolo che un lettore italiano associa subito a questo viaggio e che si riconosce anche disegnato con poche forme: un monumento (la Tour Eiffel), un mezzo (il taxi giallo, il tram di Lisbona), un cibo o un oggetto tipico (il pastel de nata, la gondola, il bretzel). Preferisci un soggetto che sta bene da solo al centro di una copertina e che metta allegria. Se il viaggio non ha nessun simbolo, metti "nessuno": true e lascia vuoti gli altri campi.{f'''

Per questa copertina in particolare: {indicazione}''' if indicazione else ''}

Ragiona prima sulla forma vera: le parti, le proporzioni, cosa la distingue da un oggetto qualsiasi. Poi traccia le coordinate.

Campi: "nome" (il soggetto in italiano), "luoghi" (le tappe e i paesi a cui appartiene, come li scrive un viaggiatore italiano), "tratti" (una frase: cosa lo rende riconoscibile), "titolo" (il luogo del viaggio come lo dice un lettore italiano, al massimo tre parole: il paese per un viaggio in più città, la città per un viaggio in una città sola), "fondo", "colore_titolo", "colore_anno", "forme"."""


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


def _giudizio_istruzioni(nome: str, luogo: str, cieco: dict) -> str:
    return f"""Questa è la copertina di una guida di viaggio per {luogo}. Lo stile della collana è fisso: un fondo di colore pieno, il nome del luogo in grande in alto («{luogo}»), l'anno, un'icona piatta al centro e le scritte piccole in basso. L'icona dovrebbe essere: {nome}.

Un lettore ha guardato l'icona senza sapere cosa doveva essere e ha detto che raffigura: «{_visto(cieco)}» (sicurezza {cieco.get("sicurezza")}/10).

Chi guarda questa copertina sa già che è una guida di {luogo}: il titolo è lì sopra, e il libro l'ha comprato per quel viaggio. L'icona non deve far indovinare il paese da sola: deve raffigurare bene il suo soggetto, e il soggetto deve appartenere a quel viaggio. Che esista anche altrove non è un difetto: un cammello per il Marocco va benissimo anche se i cammelli ci sono anche a Dubai, la paella va bene per Valencia anche se la si mangia in tutta la Spagna, l'acquedotto per Segovia anche se di acquedotti romani ce ne sono altri. È un difetto solo se il soggetto richiama chiaramente un ALTRO posto (la Tour Eiffel su una guida di Roma) o se non c'entra con questo viaggio.

Si giudicano l'icona e i colori; l'impaginazione e i caratteri sono fissi e non sono difetti.
- "sembra": cosa raffigura a prima vista, in poche parole.
- "riconoscibile": true se il soggetto si capisce (il lettore l'ha detto, o qualcosa di equivalente: «un dromedario» per «un cammello»; oppure chiunque, sapendo che è {nome}, lo vede subito) E il soggetto appartiene al viaggio a {luogo}.
- "voto": da 1 a 10. 9–10: un manifesto di viaggio da appendere, pulito e allegro; 8: chiaro e piacevole, piccoli difetti; 6–7: si capisce a fatica, oppure è goffo; sotto 6: sembra altro, o è brutto.
- "problemi": i difetti concreti che si possono correggere nel disegno, ognuno con il punto dove sta e cosa fare: proporzioni sbagliate, pezzi staccati o sovrapposti male, forme che sembrano altro, dettagli troppo piccoli, l'icona che si confonde col fondo, troppi colori o colori che stonano, il titolo che si legge male sul fondo, un'aria da clipart. Non chiedere mai di aggiungere bandiere, scritte o simboli per far capire il paese: lo dice il titolo. Vuoto se non ce ne sono."""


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


def _voce(dati: dict) -> dict:
    fondo = FONDI.get(dati.get("fondo"), dati.get("fondo"))
    return {"nome": dati["nome"].strip(), "luoghi": [l for l in dati.get("luoghi") or [] if l.strip()],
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
            _immagine(png), {"type": "text", "text": _giudizio_istruzioni(voce["nome"], titolo, cieco)}]}],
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
