"""Controllo di coerenza del brief, prima di spendere.

Il motore si fida del brief: se il brief dice "in moto, massimo 200 km al
giorno" e la destinazione è il Giappone raggiunto in aereo, Opus scrive
tredici capitoli coerenti con una premessa sbagliata — e il libro è da
buttare. È successo davvero (il precaricamento del form ha lasciato dentro
i residui di un viaggio in Grecia).

Questa è la guardia: una sola chiamata, senza ricerca, prima dell'outline. Era
su Haiku; con un programma di nove pagine faceva quattro domande sulla stessa
data e citava i campi del sistema al cliente («la nota libera dell'oro»). Ora
è Sonnet a sforzo basso: qualche centesimo, ed è la prima cosa che il cliente
legge di noi. Non corregge e non blocca — non decide al posto
di nessuno. Scrive `coerenza.json` accanto agli altri artefatti, così il
sito può mostrare gli avvisi sulla pagina dell'assaggio, dove l'utente sta
già decidendo se pagare: è quello il momento giusto per dire "abbiamo
notato che...", non dopo.

Costo: qualche millesimo di dollaro contro i venti del libro.
"""

import json
import re

from schema.brief import Brief
from src import config
from src.chapter_runner import make_client, stable_json
from src.costs import costo_chiamata

_OGGETTO_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

_SYSTEM = """Sei il lettore scettico che guarda la scheda di un viaggio prima che
qualcuno spenda dei soldi a scriverci sopra un libro.

Il tuo unico compito: trovare le contraddizioni INTERNE alla scheda e i residui
di un altro viaggio. Non giudichi il gusto di nessuno, non suggerisci itinerari,
non commenti se il viaggio ti sembra bello o brutto.

Cerchi esattamente questo:
- Luoghi citati che non appartengono alla destinazione (il caso tipico: campi
  riempiti da un viaggio precedente e mai svuotati).
- Il mezzo dichiarato contro i vincoli dichiarati (limiti di chilometri al
  giorno quando ci si muove in treno o in aereo; bagaglio da moto su un viaggio
  in auto; patenti e noleggi che non servono).
- Le date contro la durata, e le date contro le tappe (più tappe che giorni).
- Il numero e la composizione dei viaggiatori contro se stessi.
- Passioni o richieste che il mezzo o le date rendono impossibili.
- Se c'è un `programma` (il documento che i viaggiatori hanno caricato): la
  scheda contro il programma — date di inizio e fine, numero di giorni, tappe e
  loro ordine, numero di viaggiatori. Il caso tipico è una scheda ritoccata dopo
  il caricamento e un programma rimasto indietro, o il contrario. Il programma
  è un documento, non un'opinione: se dice un'altra cosa, va chiesto.

Come si leggono le date del viaggio: vanno dal giorno in cui si ARRIVA a
destinazione al giorno in cui si RIPARTE da lì. I voli notturni di andata e di
ritorno non sono notti a destinazione. Se il programma dice «partenza da Parigi
il 7 alle 22:20, arrivo a Tokyo l'8 alle 19:55, volo di ritorno da Tokyo il 14
alle 23:30, a Parigi il 15», le date giuste sono dall'8 al 14: sei notti. Se la
scheda dice dal 7 al 15 e le tappe sommano sei notti, non c'è niente da chiedere
sulle tappe: sono le date da correggere, e la correzione la dà il programma.

Come leggere le date: sono nel formato giorno.mese — "21.10" è il 21 ottobre,
mai le 21:10. Non trattare mai una data come un orario.

Come si contano le notti (sbagliare questo conto è l'errore più facile):
un viaggio dal 10 al 17 ottobre dura OTTO giorni e SETTE notti. Le notti sono
sempre una in meno dei giorni, perché l'ultimo giorno è quello della partenza e
non ha una notte. Quindi «la somma delle notti è uno in meno dei giorni» NON è
una contraddizione: è la normalità, ed è il conto giusto.

E le tappe si incastrano senza sovrapporsi: chi dorme tre notti a Porto dal 10
occupa il 10, l'11 e il 12, e la mattina del 13 è già alla tappa dopo. Il giorno
dello spostamento appartiene alla tappa in cui si dorme quella notte, non a
quella che si lascia. Fai questo conto prima di dichiarare che qualcosa non
torna: segnalalo solo se la somma delle notti è diversa dai giorni MENO UNO.

NON segnalare, per nessun motivo:
- Se un programma ti sembra stretto, faticoso o troppo pieno. Quanto ci sta in
  una giornata lo decide chi viaggia, non tu.
- Qualunque cosa che per essere giudicata richieda un fatto sul mondo reale:
  durate di volo, distanze, orari, prezzi, stagioni, quanto dista una città
  dall'altra. Non hai ricerca e non devi supplire con quello che credi di
  sapere: sbaglieresti, e con sicurezza.
- Gusti insoliti, budget bassi, campi vuoti, ambizioni faticose ma possibili.

Di cosa si può chiedere: SOLO della struttura del viaggio. Le date e gli orari
di arrivo e di ripartenza dalla destinazione; le tappe, il loro ordine e le notti
in ciascuna; la città o il quartiere in cui si dorme; luoghi che non appartengono
alla destinazione; chi viaggia (quanti, che età); il mezzo con cui ci si sposta.
Nient'altro. Su un dettaglio fuori da questa lista — la camera (King o Premium
King), l'ora di una singola visita o di un taxi, il numero di un treno, un
ristorante, un prezzo — se le note e il programma dicono cose diverse, vale il
programma e non si chiede: il motore li legge entrambi. Due orari diversi nella
stessa mattina non si contraddicono nemmeno: la sveglia alle 04:30 e il taxi
alle 05:05 sono la stessa mattina, in ordine. Prima di scrivere un avviso
domandati: «se il viaggiatore risponde, cambia qualcosa in quello che
scriviamo?». Se no, non è un avviso.

Segnali solo ciò che si contraddice DENTRO la scheda: due campi che non possono
essere veri insieme, o un conto che non torna facendo l'aritmetica sui numeri
che hai davanti.

Un problema, una domanda. Se più cose che non tornano hanno la stessa causa (le
date sbagliate fanno sballare sia il conto delle notti sia quello dei giorni del
programma), è UN avviso solo, sulla causa. Al massimo tre avvisi: una lista
lunga non viene letta, e quattro domande sulla stessa data fanno pensare che non
abbiamo capito niente.

Non chiedere quello che il programma dice già. Se il programma risolve il dubbio
(gli orari di arrivo e di partenza, le notti in ogni albergo), non si chiede: si
propone la correzione nel campo `proposta`, e il viaggiatore deve solo
confermare. Si chiede davvero solo quando nessun documento lo dice: per esempio
una nota scritta a mano che contraddice tutto il resto («ripartiamo il 24»
mentre programma e date dicono il 14) è quasi sempre un refuso, e la domanda è
una sola: «Nelle note avete scritto il 24: intendevate il 14?».

Se ricevi anche le DOMANDE GIÀ FATTE, con le risposte dei viaggiatori, questo è
il secondo giro. Non rifare quelle domande, nemmeno con altre parole. Ogni
argomento a cui hanno risposto è chiuso, anche se la scheda non è ancora del
tutto allineata: la risposta la legge anche il motore. Un nuovo avviso si scrive
solo se resta un problema di struttura che renderebbe il libro sbagliato e che
nessuno ha ancora chiesto. Quasi sempre, al secondo giro, la risposta giusta è
{"avvisi": []}.

Rispondi SOLO con un oggetto JSON, senza testo attorno:

{"avvisi": [{"campo": "<il campo del brief>", "gravita": "bloccante" | "attenzione",
  "problema": "<una frase: cosa non torna, citando i valori>",
  "domanda": "<una frase rivolta al viaggiatore, in italiano, dandogli del voi>",
  "proposta": "<facoltativa: la correzione che il programma o il resto della scheda già danno, scritta come una frase che il viaggiatore può confermare così com'è>"}]}

"bloccante" si usa solo quando il libro uscirebbe FATTUALMENTE sbagliato: un
luogo di un altro paese tra i posti da vedere, un mezzo di trasporto che nel
viaggio non esiste. Tutto il resto — conteggi confusi, dettagli che la scheda
non riesce a esprimere, cose strane ma forse volute — è "attenzione".

Le frasi vanno scritte così, e TUTTE le leggono i viaggiatori, non solo la
domanda: `problema` cita i valori ed è asciutto; `domanda` è una sola domanda,
dandogli del voi, senza gergo; `proposta`, se c'è, è la frase che confermerebbero
(«In Giappone dall'8 al 14 dicembre: sei notti, arrivo l'8 sera e ripartenza il
14 alle 23:30»). In nessuna delle tre compaiono i nomi del sistema: niente
«campo», «testo», «oro», «brief», «note libere dell'oro», «tappe[1]». Si dice
«le date», «le note che avete scritto», «il programma che avete caricato»,
«l'albergo di Tokyo».

Se la scheda è coerente: {"avvisi": []}. Non riempire per forza.
"""


def coerenza_path(brief: Brief):
    return config.output_root() / brief.brief_id / "coerenza.json"


def _estrai(testo: str) -> dict | None:
    m = _OGGETTO_RE.search(testo)
    grezzo = m.group(1) if m else testo.strip()
    try:
        dato = json.loads(grezzo)
    except (json.JSONDecodeError, ValueError):
        return None
    return dato if isinstance(dato, dict) else None


def _domande_fatte(gia_chiesto) -> list[dict]:
    """Le domande del giro prima, con le risposte: solo testo, tagliato corto.

    Arrivano dal sito e le ha scritte il viaggiatore: si tengono solo le due
    chiavi che servono, con un tetto di lunghezza, così non diventano un canale
    per riscrivere le istruzioni.
    """
    fatte = []
    for voce in (gia_chiesto or [])[:10]:
        if not isinstance(voce, dict):
            continue
        domanda = str(voce.get("domanda") or "").strip()[:400]
        risposta = str(voce.get("risposta") or "").strip()[:600]
        if domanda:
            fatte.append({"domanda": domanda, "risposta": risposta or "(nessuna risposta)"})
    return fatte


def verifica_coerenza(brief: Brief, gia_chiesto: list | None = None) -> dict:
    """Controlla il brief e ritorna {"avvisi": [...], "costo_usd": float}.

    `gia_chiesto` sono le domande del giro precedente con le risposte. Senza,
    il sito rilanciava il controllo dopo ogni risposta e il controllo, che non
    ricordava niente, trovava ogni volta un dettaglio nuovo da chiedere: un
    giro senza fine. Con le domande già fatte il secondo giro ne aggiunge al
    massimo una, e solo se il libro uscirebbe sbagliato.

    Non solleva mai: se il controllo fallisce (modello irraggiungibile, risposta
    non parsabile) si ritorna una lista vuota. Una guardia che rompe la
    generazione sarebbe peggio del problema che previene.
    """
    fatte = _domande_fatte(gia_chiesto)
    contenuto = "# SCHEDA DEL VIAGGIO\n\n" + stable_json(brief.model_dump(mode="json"))
    if fatte:
        contenuto += (
            "\n\n# DOMANDE GIÀ FATTE, CON LE RISPOSTE DEI VIAGGIATORI\n\n"
            + json.dumps(fatte, ensure_ascii=False, indent=2)
        )
    contenuto += "\n\nCosa non torna? Solo l'oggetto JSON."
    try:
        client = make_client()
        response = client.messages.create(
            model=config.MODEL_COERENZA,
            output_config={"effort": config.EFFORT_COERENZA},
            max_tokens=config.MAX_TOKENS_COERENZA,
            system=[{"type": "text", "text": _SYSTEM}],
            messages=[{"role": "user", "content": contenuto}],
        )
    except Exception as exc:  # la guardia non deve mai fermare la guida
        print(f"Controllo di coerenza non eseguito: {exc}")
        return {"avvisi": [], "costo_usd": 0.0}

    testo = "".join(b.text for b in response.content if b.type == "text")
    dato = _estrai(testo) or {}
    tetto = 1 if fatte else 3
    avvisi = [a for a in (dato.get("avvisi") or []) if isinstance(a, dict)][:tetto]
    costo = costo_chiamata(config.MODEL_COERENZA, response.usage.model_dump()).get(
        "costo_usd"
    )
    return {"avvisi": avvisi, "costo_usd": float(costo or 0.0)}


def scrivi_coerenza(brief: Brief, esito: dict):
    """Salva l'esito accanto agli altri artefatti e lo racconta nel log."""
    path = coerenza_path(brief)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(esito, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    avvisi = esito.get("avvisi") or []
    if not avvisi:
        print("Coerenza del brief: nessun avviso.")
        return path
    bloccanti = sum(1 for a in avvisi if a.get("gravita") == "bloccante")
    print(
        f"Coerenza del brief: {len(avvisi)} avviso/i ({bloccanti} da chiarire) "
        f"— vedi {path}"
    )
    for a in avvisi:
        print(f"  - [{a.get('gravita', '?')}] {a.get('campo', '?')}: {a.get('problema', '')}")
    return path
