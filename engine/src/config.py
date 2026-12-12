"""Costanti di configurazione del motore di generazione."""

import os
from pathlib import Path

# Radice engine/ (config.py sta in engine/src/).
ENGINE_ROOT = Path(__file__).resolve().parents[1]


# Il nome con cui il libro è firmato: frontespizio, nota finale, intestazioni.
# In un posto solo, perché l'ultima volta che è cambiato il sito si chiamava già
# in un modo e il libro stampava ancora l'altro.
MARCHIO = "Strada Leggendo"


def output_root() -> Path:
    """Radice degli artefatti generati (stato, capitoli, guida, costi, asset).

    Default: engine/output (invariato per gli usi da CLI in locale). Su un host
    come Modal si punta a una Volume durevole impostando la variabile d'ambiente
    GUIDE_OUTPUT_ROOT (es. /data/output), senza toccare il codice.
    """
    env = os.environ.get("GUIDE_OUTPUT_ROOT")
    return Path(env) if env else ENGINE_ROOT / "output"


def assets_db_path() -> Path:
    """Percorso del DB SQLite degli asset, sotto la radice di output."""
    return output_root() / "assets.sqlite"


# Mix di modelli per ruolo. La scrittura del capitolo resta su Opus, la parte
# più costosa per intelligenza richiesta; critico e fixer vanno su Sonnet 5,
# che riverifica fatti e giudica a un costo per token nettamente inferiore.
# Sovrascrivibili da variabile d'ambiente: per provare un modello diverso basta
# cambiare un secret su Modal e ridiployare, senza toccare il codice. Vale solo
# per i modelli Anthropic — il motore usa la ricerca web server-side, la cache
# esplicita a blocchi e il formato usage di questa API.
MODEL_GENERATION = os.environ.get("GUIDE_MODELLO_SCRITTURA", "claude-opus-5-5")
MODEL_CRITIC = os.environ.get("GUIDE_MODELLO_CRITICO", "claude-sonnet-5")
MODEL_FIXER = MODEL_CRITIC
# L'outline è ragionamento strutturale, senza ricerca: sta su Opus per qualità,
# ma è una sola chiamata piccola (pochi centesimi).
MODEL_OUTLINE = "claude-opus-5-5"
MAX_TOKENS_OUTLINE = 4000
# Intervista di intake: una conversazione breve che, partendo dal brief del
# form, chiede il poco che manca per tarare la guida. Nessuna ricerca, poche
# domande: Sonnet 5 dà domande sensate a costo contenuto.
MODEL_INTERVISTA = "claude-sonnet-5"
MAX_TOKENS_INTERVISTA = 4000
# Recupero del blocco META quando il capitolo è valido ma il generatore ha
# omesso solo il META finale: un compito puramente estrattivo (nessuna ricerca,
# nessuna riscrittura), affidato al modello più economico. ID verificato sui
# docs Anthropic: Haiku 4.5 = "claude-haiku-4-5".
MODEL_META_SALVAGE = "claude-haiku-4-5"
MAX_TOKENS_META_SALVAGE = 4000  # un capitolo pieno di nomi tronca un JSON da 2000
# Controllo di coerenza del brief, prima di spendere: cerca contraddizioni
# interne e residui di un altro viaggio (un campo del form rimasto pieno). È
# lettura critica di una scheda, non ricerca né scrittura: sta sul modello più
# economico e costa millesimi contro i venti dollari del libro.
# Era Haiku 4.5: su un programma lungo faceva domande doppie e citava al
# cliente i nomi dei campi. Sonnet a sforzo basso costa qualche centesimo, ed è
# la prima cosa del motore che il cliente legge. Il tetto comprende il
# ragionamento, che con effort basso resta breve.
MODEL_COERENZA = "claude-sonnet-5-5"
EFFORT_COERENZA = "low"
MAX_TOKENS_COERENZA = 6000

# Le mappe dei capitoli sulle tappe. Il modello legge il capitolo già scritto e
# ne elenca i luoghi con le parole da cercare — MAI le coordinate, che vengono
# dal geocoder di OpenStreetMap. È estrazione da un testo, non scrittura: Haiku.
# Spegnibili senza ridiploy: un libro senza mappe resta un libro intero.
MAPPE_ATTIVE = os.environ.get("GUIDE_MAPPE", "1") != "0"
MODEL_MAPPE = "claude-haiku-4-5"
# Le gite del viaggio si leggono da tutti i capitoli insieme, trentamila parole:
# Haiku su un testo così lungo ne perdeva una o due a ogni giro, e ogni giro
# diverso. Una chiamata per libro: Sonnet, a sforzo basso, qualche centesimo.
MODEL_GITE = "claude-sonnet-5-5"
EFFORT_GITE = "low"
# La copertina di un luogo che la libreria non ha: la sagoma si disegna al
# momento. Disegnare un monumento in coordinate è ragionamento spaziale, e un
# disegno sbagliato è la prima cosa che il cliente vede: Opus, sforzo alto.
# Un giudice separato guarda la copertina resa in PNG; si ridisegna al massimo
# COPERTINA_GIRI volte, poi o passa o resta la copertina con la mappa.
COPERTINA_AL_VOLO = os.environ.get("GUIDE_COPERTINA_AL_VOLO", "1") != "0"
MODEL_COPERTINA = "claude-opus-5-5"
EFFORT_COPERTINA = "high"
COPERTINA_GIRI = 3
COPERTINA_VOTO_MIN = 8
# Quando un'icona passa ma il critico elenca difetti: quanti giri per correggerli.
# Zero: provato sulla Tour Eiffel, le rifiniture inseguivano i ritocchi del
# critico, ridisegnavano da capo e venivano più brutte della prima versione.
COPERTINA_RIFINITURE = 0
# Lo stile della copertina dei libri nuovi: "pop" (il manifesto: colore pieno,
# luogo in grande, un'icona) oppure "illustrata" (cielo e sagoma in controluce).
# I libri già fatti tengono la loro: lo stile è scritto nel loro copertina.json.
COPERTINA_STILE = os.environ.get("GUIDE_COPERTINA_STILE", "pop").strip() or "pop"
MAX_TOKENS_MAPPE = 6000
MAPPE_MAX_LUOGHI = 30       # oltre, la legenda non sta in una pagina
MAPPE_MIN_LUOGHI = 4        # sotto, una pagina di mappa non orienta nessuno
# Chi siamo, per i server di OpenStreetMap: lo chiedono le loro regole d'uso.
MAPPE_UA = "StradaLeggendo-Motore/1.0 (mappe dei capitoli)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Overpass pubblico va giù spesso sotto carico (502, 504): si prova il server
# principale e poi due copie degli stessi dati, nell'ordine.
OVERPASS_URL = ("https://overpass-api.de/api/interpreter",
                "https://overpass.kumi.systems/api/interpreter",
                "https://overpass.private.coffee/api/interpreter")
# Natural Earth (dominio pubblico) per la mappa del paese: confini, regioni,
# laghi, nomi dei mari. Nell'immagine Modal i file stanno già qui; altrove si
# scaricano una volta, dalla versione fissata, nella cache delle mappe.
# Il libro stampato (Lulu). L'indirizzo a cui Lulu scrive per problemi su un
# ordine: il nostro, non quello del cliente.
STAMPA_EMAIL = os.environ.get("GUIDE_STAMPA_EMAIL", "")
NATURAL_EARTH_DIR = Path(os.environ.get("GUIDE_NATURAL_EARTH", str(ENGINE_ROOT.parent / "naturalearth")))
NATURAL_EARTH_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
NATURAL_EARTH_FILE = ("ne_10m_admin_0_countries", "ne_10m_admin_1_states_provinces",
                      "ne_10m_lakes", "ne_10m_geography_marine_polys")

WEB_SEARCH_TOOL_TYPE = "web_search_20260209"

# Sforzo (`output_config.effort`): quanto il modello ragiona prima di
# rispondere, e quindi quanti token di uscita paga. Il valore di sistema, se non
# si dice niente, è "high" — cioè finora abbiamo pagato il massimo su OGNI
# chiamata senza averlo deciso. Il ragionamento si paga a prezzo di uscita
# ($25/M su Opus), ed è la voce più grossa del conto di un libro.
#
# La scrittura resta alta: è il prodotto. La verifica scende: controllare che un
# luogo esista non è un lavoro di ragionamento profondo, ed è la chiamata che
# nell'ultimo libro ha prodotto 118.000 token di uscita.
EFFORT_GENERATION_DEFAULT = "high"
EFFORT_CRITIC_DEFAULT = "low"
EFFORT_OUTLINE_DEFAULT = "medium"

_EFFORT_AMMESSI = {"low", "medium", "high", "xhigh", "max"}


def _effort(nome_var: str, default: str) -> str:
    """Lo sforzo effettivo, letto dall'ambiente A OGNI CHIAMATA.

    Letto una volta sola all'import, un container già caldo terrebbe il valore
    vecchio anche dopo aver cambiato il secret: si crederebbe di star provando
    una configurazione e si starebbe misurando quella di prima. Letto qui, un
    singolo run può imporre il proprio sforzo senza ridiploy — come già fa il
    tetto di spesa. Un valore non valido viene ignorato invece di far fallire
    la generazione: uno sforzo scritto male non deve costare un libro.
    """
    val = (os.environ.get(nome_var) or "").strip().lower()
    return val if val in _EFFORT_AMMESSI else default


def effort_generazione() -> str:
    return _effort("GUIDE_EFFORT_GENERAZIONE", EFFORT_GENERATION_DEFAULT)


def effort_critico() -> str:
    return _effort("GUIDE_EFFORT_CRITICO", EFFORT_CRITIC_DEFAULT)


def effort_outline() -> str:
    return _effort("GUIDE_EFFORT_OUTLINE", EFFORT_OUTLINE_DEFAULT)
EFFORT_LEGGERO = "low"   # intervista (Sonnet)
# ATTENZIONE: Haiku 4.5 NON accetta output_config.effort — la chiamata
# verrebbe rifiutata. Coerenza e recupero del META girano su Haiku e non
# devono passarlo.

# Su Opus 4.8 il ragionamento è SPENTO se non lo si chiede — ed è quello che
# facevamo. Non è un risparmio: senza, il modello tende a scrivere il proprio
# ragionamento dentro la risposta visibile, che poi paghiamo uguale e dobbiamo
# ripulire (è da lì che arrivano preamboli e «note di lavoro»). Acceso, il
# ragionamento resta fuori dal testo e la spesa si governa con lo sforzo.
THINKING_ADATTIVO = {"type": "adaptive"}

MAX_TOKENS_CHAPTER = 64000  # in streaming (chapter_runner.run_one_generation)
# Tetti generosi per i ruoli di verifica: su Sonnet 5 il thinking adattivo è
# attivo di default e consuma il budget di output prima della risposta. Con
# tetti bassi (es. 4000) il verdetto veniva troncato e perso.
MAX_TOKENS_CRITIC = 16000
# Il fixer non riemette più il capitolo: produce solo un oggetto JSON di patch
# (le sostituzioni testuali mirate), quindi un tetto molto più basso è sufficiente.
MAX_TOKENS_FIXER = 8000

# Interruttore del loop di correzione (fixer + seconda critica). Spento da
# luglio a dicembre 2026, quando i libri li leggeva una persona sola: bastava
# sapere i problemi. Riacceso per i clienti: nel libro del Giappone il critico
# aveva trovato una mostra inventata e un cambio di metro sbagliato, e con il
# fixer spento sono finiti in stampa. Si spegne senza ridiploy con GUIDE_FIXER=0.
# Acceso o spento, NESSUN alert ferma il libro: quello che resta dopo la
# correzione va nella lista da_rivedere (run_chapter.run_chapter).
def fixer_attivo() -> bool:
    return (os.environ.get("GUIDE_FIXER") or "1").strip() != "0"

# Ampiezza dell'assaggio gratuito. True: si scrive fino al PRIMO capitolo di
# tappa incluso (introduzione, contesto e la prima tappa vera) — l'assaggio che
# convince, perché parla dei loro luoghi, ma costa di più per utente gratuito.
# False: ci si ferma al primo capitolo (la sola introduzione), molto più
# economico ma meno convincente.
ANTEPRIMA_FINO_A_TAPPA = False
# Tetto contato dal server, indipendente da quello che decide il modello:
# l'assaggio non scrive mai più di questi capitoli. Senza tetto, con
# ANTEPRIMA_FINO_A_TAPPA acceso, un indice con la prima "tappa" in fondo
# farebbe scrivere all'assaggio quasi tutto il libro, gratis.
ANTEPRIMA_MAX_CAPITOLI = 3
# Tetti di ricerca, tarati sul mandato ristretto: si verificano i luoghi, i
# collegamenti, i fatti storici e le date fisse — non prezzi, tariffe e orari.
# Ogni ricerca è un'andata e ritorno che rimanda al modello tutta la
# conversazione cresciuta fino a lì, quindi la ventesima costa il triplo della
# quinta: tagliare qui è la leva più efficace sul costo di un libro.
MAX_SEARCHES_PER_CHAPTER = 30
# I capitoli non di tappa (introduzione, contesto, collegamento, congedo,
# apparati) non raccomandano 5-6 nomi propri: tetto più basso. Con 8 non ci
# stavano — un collegamento Tokyo→Hakone finiva il budget a metà — ma quelle
# ricerche se ne andavano in prezzi di pass e orari, che ora non si verificano
# più. Dodici bastavano per quello che conta, che il collegamento esista e
# come; ma nel libro del Giappone contesto e collegamento le hanno finite prima
# di verificare i nomi citati («verifica_incompleta»): 16 per gli altri tipi e
# 30 per le tappe (erano 22), circa 0,10-0,20 $ in più a capitolo.
MAX_SEARCHES_NON_TAPPA = 16
MAX_SEARCHES_CRITIC = 10
# La seconda passata di critica ha un mandato ristretto (solo le correzioni del
# fixer e i punti già segnalati), quindi un budget di ricerche molto più piccolo:
# non deve riverificare l'intero capitolo.
MAX_SEARCHES_CRITIC_2 = 6


# Tetto di spesa dell'intera guida in USD: controllato cumulativamente durante
# l'orchestrazione. Superato il tetto, la guida si ferma.
MAX_COSTO_GUIDA_USD = 40.0


def max_costo_guida_usd() -> float:
    """Tetto di spesa effettivo, con override da GUIDE_MAX_COSTO_USD.

    Default: MAX_COSTO_GUIDA_USD. La variabile d'ambiente permette un budget
    per-run senza modificare il codice (es. un tetto basso per un test di
    collegamento che genera solo l'outline e il primo capitolo). Letta a ogni
    controllo, così un container caldo rispetta comunque il valore del run.
    """
    val = os.environ.get("GUIDE_MAX_COSTO_USD")
    if val:
        try:
            return float(val)
        except ValueError:
            pass
    return MAX_COSTO_GUIDA_USD


# Tetto di spesa del GIORNO per tutto il motore, contato sul volume (src/spesa.py).
# È il freno del motore se GATE_SECRET esce: le quote del sito (10 €/giorno,
# limiti per email, Turnstile) valgono solo per chi passa dal sito. Deciso il
# 12 dicembre 2026: 100 $, libri pagati inclusi. 0 lo spegne.
TETTO_GIORNO_USD = 100.0


def tetto_giorno_usd() -> float:
    """Tetto del giorno, con override da GUIDE_TETTO_GIORNO_USD (0 = spento)."""
    val = os.environ.get("GUIDE_TETTO_GIORNO_USD")
    if val:
        try:
            return float(val)
        except ValueError:
            pass
    return TETTO_GIORNO_USD

# Tabella prezzi in USD per 1 milione di token, per modello (listino pubblico
# Anthropic). `cache_write` è il costo di scrittura in cache con TTL UN'ORA
# (2x l'input), che è quello che usiamo: la vita della cache si conta
# dall'INIZIO della chiamata e il tempo di generazione ci rientra, quindi con i
# 5 minuti di default il prefisso scadeva perfino dentro un singolo capitolo e
# si ripagava più volte. `cache_read` è la lettura (0.10x l'input).
PRICING = {
    # Opus 5.5: stesso mestiere di 4.8 a un quinto in meno sia in entrata che in
    # uscita, e la lettura di cache a 0.20 — un rapporto migliore del solito
    # 0.10x dell'input. È il modello con cui scriviamo.
    "claude-opus-5-5": {
        "input": 4.00,
        "output": 20.00,
        "cache_write": 8.00,    # 2 * input (TTL 1h)
        "cache_read": 0.20,     # listino esplicito, non 0.10 * input
    },
    "claude-opus-5": {
        "input": 5.00,
        "output": 25.00,
        "cache_write": 10.00,   # 2 * input (TTL 1h)
        "cache_read": 0.50,    # 0.10 * input
    },
    "claude-opus-4-8": {
        "input": 5.00,
        "output": 25.00,
        "cache_write": 10.00,   # 2 * input (TTL 1h)
        "cache_read": 0.50,    # 0.10 * input
    },
    "claude-sonnet-5-5": {
        "input": 2.00,
        "output": 10.00,
        "cache_write": 4.00,   # 2 * input (TTL 1h)
        "cache_read": 0.10,    # su Sonnet 5.5 la lettura costa la metà che su Sonnet 5
    },
    "claude-sonnet-5": {
        "input": 2.00,
        "output": 10.00,
        "cache_write": 4.00,   # 2 * input (TTL 1h)
        "cache_read": 0.20,    # 0.10 * input
    },
    "claude-haiku-4-5": {
        "input": 1.00,
        "output": 5.00,
        "cache_write": 2.00,   # 2 * input (TTL 1h)
        "cache_read": 0.10,    # 0.10 * input
    },
}

# Costo delle ricerche web server-side: 10 USD ogni 1000 ricerche.
WEB_SEARCH_COST_PER_SEARCH = 10.0 / 1000.0
