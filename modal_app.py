"""Wrapper Modal del motore di generazione guide.

Espone il motore Python (engine/) come servizio su Modal:

* `genera_guida` — funzione lunga (~30-45 min) che esegue l'orchestrazione di
  una guida intera su una Volume durevole, isolata per `job_id`. Commit della
  Volume a ogni capitolo, così l'avanzamento è leggibile dal vivo.
* `web` — app FastAPI con tre endpoint: avvio del job, stato/avanzamento,
  download degli artefatti (guida.md e da_rivedere.md).

La generazione dura molto più del timeout di una richiesta HTTP: per questo
l'endpoint di avvio fa `spawn()` della funzione e restituisce subito un
`job_id`; il frontend fa polling di `GET /jobs/{job_id}`.

Prerequisiti di deploy:
    pip install modal
    modal setup                       # oppure MODAL_TOKEN_ID/SECRET in env
    modal deploy modal_app.py

La chiave Anthropic e gli altri segreti stanno nel secret Modal
`anthropic-secret`, mai nel frontend: dove va ogni valore, e come rinnovare la
chiave senza spegnere la porta, è in CHIAVI.md.

Il deploy stampa l'URL pubblico dell'endpoint `web`, da passare al frontend.
"""

import modal

app = modal.App("travelguide")

# Radice degli artefatti sulla Volume durevole (sopravvive a riavvii e redeploy).
OUTPUT_ROOT = "/data/output"


def _impronta(v: str) -> str:
    """Le prime otto cifre dello sha256: dice se due segreti sono lo STESSO.

    La lunghezza non basta — due segreti diversi lunghi uguale sono il caso
    normale, non l'eccezione. L'impronta si confronta, non si inverte, quindi
    puo' stare nei log. E' calcolata esattamente come la calcola il sito
    (sha256 utf-8, primi 8 caratteri esadecimali), cosi' le due righe si
    leggono affiancate: impronte uguali = stesso segreto, e il problema e'
    altrove.
    """
    import hashlib

    return hashlib.sha256(v.encode("utf-8")).hexdigest()[:8]


def _url_evento() -> str:
    """L'indirizzo a cui bussare quando un lavoro cambia fase.

    Era un percorso cucito nel codice sotto SITO_BASE_URL, ed e' esattamente
    la trappola in cui siamo caduti: se la porta non abita su quel dominio,
    l'unico modo di spostarla era un redeploy. Con SITO_EVENTO_URL si punta a
    un indirizzo qualsiasi — tipico il caso di una funzione Supabase, che vive
    su https://<ref>.supabase.co/functions/v1/<nome> e non sul dominio del
    sito — cambiando un secret su Modal.
    """
    import os

    esplicito = (os.environ.get("SITO_EVENTO_URL") or "").strip()
    if esplicito:
        return esplicito
    base = (os.environ.get("SITO_BASE_URL") or "").strip().rstrip("/")
    return f"{base}/api/public/motore-evento" if base else ""


def _avvisa_sito(job_id: str, fase: str, extra: dict | None = None) -> None:
    """Dice al sito che un lavoro ha cambiato fase, così può mandare l'email.

    Senza questo, un cambio di fase lo nota solo il browser mentre fa polling —
    cioè proprio nel caso in cui l'email NON serve. Il motore è l'unico che sa
    davvero quando l'assaggio è pronto o il libro è finito, quindi è lui a
    bussare. Un avviso fallito non deve mai far fallire la generazione: si
    registra e si tira dritto.
    """
    import json
    import os
    import sys
    import urllib.error
    import urllib.request

    url = _url_evento()
    segreto = (os.environ.get("GATE_SECRET") or "").strip()
    if not url:
        print(
            f"avviso al sito saltato ({fase}): ne' SITO_EVENTO_URL ne' SITO_BASE_URL impostati",
            file=sys.stderr,
        )
        return
    if not segreto:
        print(f"avviso al sito saltato ({fase}): GATE_SECRET non impostato", file=sys.stderr)
        return

    # Il nostro segreto viaggia sempre in X-Gate-Secret. Authorization e'
    # ambiguo: se davanti c'e' il gateway di Supabase, quell'header lo legge lui
    # e si aspetta la chiave anon, non il nostro segreto — glielo diamo solo se
    # ce l'hanno detto (SITO_EVENTO_APIKEY). Altrimenti resta il ripiego per le
    # piattaforme che filtrano gli header non standard.
    apikey = (os.environ.get("SITO_EVENTO_APIKEY") or "").strip()
    headers = {
        "Content-Type": "application/json",
        "X-Gate-Secret": segreto,
        # Senza uno User-Agent da browser molte protezioni di frontiera
        # rispondono 403 a "Python-urllib" senza mai passare la richiesta
        # all'app.
        "User-Agent": "StradaLeggendo-Motore/1.0",
        "Accept": "application/json",
    }
    if apikey:
        headers["apikey"] = apikey
        headers["Authorization"] = f"Bearer {apikey}"
    else:
        headers["Authorization"] = f"Bearer {segreto}"

    richiesta = urllib.request.Request(
        url,
        data=json.dumps({**(extra or {}), "job_id": job_id, "fase": fase}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        risposta = urllib.request.urlopen(richiesta, timeout=20)
        print(f"avviso al sito ({fase}): {risposta.status}")
    except urllib.error.HTTPError as exc:
        try:
            corpo = exc.read().decode("utf-8", "replace")[:400]
        except Exception:
            corpo = "(corpo non leggibile)"
        print(
            f"avviso al sito RIFIUTATO ({fase}): HTTP {exc.code} da {url}\n"
            f"  server: {exc.headers.get('server', '?')}\n"
            f"  content-type: {exc.headers.get('content-type', '?')}\n"
            f"  segreto inviato: impronta {_impronta(segreto)} / {len(segreto)} caratteri"
            f"{' + apikey ' + str(len(apikey)) + ' caratteri' if apikey else ''}\n"
            f"  corpo: {corpo}",
            file=sys.stderr,
        )
        if 300 <= exc.code < 400:
            # Un rimando non è un rifiuto: il dominio manda tutto altrove (tipico
            # quando il sito passa al dominio vero). Non lo seguiamo da soli:
            # porteremmo il segreto dove dice un'intestazione che non controlliamo.
            print(
                f"  rimanda a: {exc.headers.get('location', '?')}\n"
                f"  verdetto: il sito si è SPOSTATO — metti il nuovo indirizzo in "
                f"SITO_BASE_URL (o SITO_EVENTO_URL) nel secret di Modal",
                file=sys.stderr,
            )
            return
        _controprova(url, exc.code, corpo)
    except Exception as exc:
        print(f"avviso al sito non riuscito ({fase}): {type(exc).__name__}: {exc}", file=sys.stderr)


def _controprova(url: str, codice: int, corpo: str) -> None:
    """Dice se la porta esiste, bussando a una che di sicuro non esiste.

    Distinguere «l'app ci ha respinti» da «la richiesta non e' mai arrivata
    all'app» guardando solo la risposta e' indovinare: un 403 con scritto
    "Forbidden" lo produce sia un controllo del segreto scritto male sia una
    piattaforma che non ha nessun gestore per quel percorso. La differenza si
    misura, e costa una richiesta sola: si bussa a un indirizzo inventato,
    senza segreto. Se risponde IDENTICO, non stiamo parlando con la nostra
    app — su quel dominio non c'e' nessuna porta, e il segreto e' innocente.
    """
    import sys
    import urllib.error
    import urllib.request

    finto = url.rsplit("/", 1)[0] + "/questa-porta-non-esiste-mai"
    try:
        r = urllib.request.urlopen(
            urllib.request.Request(
                finto,
                data=b"{}",
                headers={"Content-Type": "application/json", "User-Agent": "StradaLeggendo-Motore/1.0"},
                method="POST",
            ),
            timeout=20,
        )
        codice_finto, corpo_finto = r.status, r.read().decode("utf-8", "replace")[:200]
    except urllib.error.HTTPError as exc:
        codice_finto = exc.code
        try:
            corpo_finto = exc.read().decode("utf-8", "replace")[:200]
        except Exception:
            corpo_finto = ""
    except Exception as exc:
        print(f"  controprova non eseguita: {type(exc).__name__}: {exc}", file=sys.stderr)
        return

    uguale = codice_finto == codice and corpo_finto.strip()[:200] == corpo.strip()[:200]
    print(
        f"  controprova su un indirizzo inventato: HTTP {codice_finto} {corpo_finto!r}\n"
        f"  verdetto: "
        + (
            "IDENTICA alla nostra — la porta non esiste su questo dominio, "
            "la richiesta non raggiunge mai l'app e il segreto non c'entra"
            if uguale
            else "DIVERSA dalla nostra — la porta esiste e ci ha respinti davvero: "
            "il problema e' il segreto o il modo in cui lo leggiamo"
        ),
        file=sys.stderr,
    )


def libro_sbloccato(dir_job: str) -> bool:
    """Il libro intero di questo lavoro si può servire?

    Un lavoro nato come assaggio (c'è anteprima.md) si sblocca solo col
    pagamento, che /completa segna in completamento.json. I lavori senza
    assaggio (libri scritti per intero da Cloud Shell) restano liberi. È la
    seconda serratura: se un giorno un assaggio scrivesse per errore il libro
    intero, il motore non lo dichiara completo e non ne serve i file.
    """
    import os

    if not os.path.exists(os.path.join(dir_job, "anteprima.md")):
        return True
    return os.path.exists(os.path.join(dir_job, "completamento.json"))


def prezzo_eur(capitoli: int) -> int:
    """Prezzo del libro in base alla sua dimensione (numero di capitoli).

    Il costo di produzione cresce col numero di capitoli, quindi il prezzo lo
    segue: un weekend non paga come un viaggio di tre settimane. Il numero
    esatto lo conosciamo dopo l'outline, quindi al paywall si mostra il prezzo
    di QUESTO libro, non un listino astratto.
    """
    if capitoli <= 7:
        return 19
    if capitoli <= 12:
        return 29
    if capitoli <= 18:
        return 39
    return 49

# Immagine: dipendenze del motore + FastAPI, e la cartella engine/ montata a
# /root/engine (prompt, schema e src inclusi).
engine_image = (
    modal.Image.debian_slim(python_version="3.11")
    # Impaginazione del PDF: WeasyPrint disegna il testo attraverso Pango, che è
    # una libreria di sistema. E senza i caratteri Noto, un nome giapponese come
    # 新幹線 esce nel libro come una fila di rettangoli vuoti.
    .apt_install(
        "libpango-1.0-0",
        "libpangoft2-1.0-0",
        "libharfbuzz0b",
        "libffi8",
        "libjpeg62-turbo",
        "shared-mime-info",
        "fonts-noto-core",
        "fonts-noto-cjk",
    )
    .pip_install(
        "anthropic>=0.40",
        "pydantic>=2.7",
        "fastapi[standard]",
        "weasyprint>=66",
        "markdown>=3.6",
        # Le mappe dei capitoli: geometrie (shapely), disegno (matplotlib) e il
        # PNG senza canale alfa che ogni lettore PDF sa mostrare (pillow).
        "matplotlib>=3.9",
        "shapely>=2.0",
        "pillow>=10",
        # Contare le pagine del libro per il preventivo di stampa.
        "pypdf>=4",
        # La copertina disegnata al volo si guarda come immagine prima di
        # tenerla: il fronte del PDF reso in PNG per il giudice.
        "pypdfium2>=4",
    )
    # Natural Earth per la mappa del paese: confini, regioni, laghi, mari. Si
    # scarica una volta, quando si costruisce l'immagine, dalla versione fissata:
    # un libro non deve dipendere da GitHub mentre si impagina.
    .run_commands(
        "mkdir -p /root/naturalearth && cd /root/naturalearth && python -c \""
        "import urllib.request as u; b='https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/'; "
        "[u.urlretrieve(b + n + '.geojson', n + '.geojson') for n in ("
        "'ne_10m_admin_0_countries', 'ne_10m_admin_1_states_provinces', "
        "'ne_10m_lakes', 'ne_10m_geography_marine_polys')]\""
    )
    .add_local_dir("engine", remote_path="/root/engine")
)

# Volume per gli artefatti (stato.json, capitoli, guida.md, da_rivedere.md, costi).
output_volume = modal.Volume.from_name("travelguide-output", create_if_missing=True)

# Secret con la chiave Anthropic usata dal motore. Il secret di tipo "Anthropic"
# di Modal espone la chiave come ANTHROPIC_API_KEY; il motore legge invece
# GUIDE_ENGINE_KEY. Il ponte in genera_guida accetta l'uno o l'altro nome.
anthropic_secret = modal.Secret.from_name("anthropic-secret")
# Le chiavi della Print API di Lulu: LULU_CLIENT_KEY e LULU_CLIENT_SECRET
# (sandbox), LULU_PRODUZIONE_CLIENT_KEY e LULU_PRODUZIONE_CLIENT_SECRET
# (produzione). L'ambiente lo sceglie l'ordine; LULU_AMBIENTE non si legge più.
# Un secret a parte: aggiungerle a anthropic-secret con --force lo
# riscriverebbe intero (vedi CHIAVI.md).
lulu_secret = modal.Secret.from_name("lulu-secret")


def _prepara_ambiente() -> None:
    """Mette engine/ sul path, ci si posiziona dentro e punta l'output alla Volume."""
    import os
    import sys

    if "/root/engine" not in sys.path:
        sys.path.insert(0, "/root/engine")
    os.chdir("/root/engine")
    os.environ["GUIDE_OUTPUT_ROOT"] = OUTPUT_ROOT


# Il valore che ogni variabile aveva dal secret, letto la prima volta che un run
# la tocca in questo container — cioè prima di qualunque modifica.
_VALORI_DEL_SECRET: dict[str, str | None] = {}


def _per_questo_run(nome: str, valore: str | None) -> None:
    """Imposta `nome` per il run che sta partendo; senza valore torna quello del secret."""
    import os

    base = _VALORI_DEL_SECRET.setdefault(nome, os.environ.get(nome))
    nuovo = valore if valore is not None else base
    if nuovo is None:
        os.environ.pop(nome, None)
    else:
        os.environ[nome] = nuovo


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret],
    # Quanto dura davvero: un capitolo costa 15-20 minuti (venti-quaranta
    # andate e ritorni col modello, ognuna con le sue ricerche, tutte in fila).
    # Un libro da 14 capitoli sono quindi 4-5 ore, e il tetto di 2 ore che c'era
    # prima lo tagliava a metà — puntualmente, verso il settimo capitolo, senza
    # lasciare traccia se non un input cancellato. Sei ore danno margine anche a
    # un libro lungo con qualche ritentativo.
    timeout=6 * 60 * 60,
    cpu=1.0,
    memory=2048,
)
def genera_guida(
    brief_dict: dict,
    job_id: str,
    tetto_usd: float | None = None,
    anteprima: bool = False,
    effort: str | None = None,
) -> int:
    """Esegue la guida intera per un brief. Ritorna il codice d'uscita del motore.

    `brief_id` viene forzato a `job_id`: gli artefatti del job vivono in
    OUTPUT_ROOT/{job_id}, isolati e ritrovabili dallo stato. La Volume viene
    committata a ogni capitolo (via on_progress) e alla fine, così il polling
    dell'endpoint vede l'avanzamento e poi gli artefatti finali. `tetto_usd`, se
    fornito, impone un budget di spesa al run (utile per un test di collegamento
    a basso costo: la guida si ferma dopo l'outline e il primo capitolo).
    """
    _prepara_ambiente()

    # Ponte sulla chiave: il motore legge GUIDE_ENGINE_KEY, il secret Anthropic
    # di Modal fornisce ANTHROPIC_API_KEY. Accetta l'uno o l'altro.
    import os

    chiave = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if chiave:
        os.environ["GUIDE_ENGINE_KEY"] = chiave
    # Tetto e sforzo del singolo run: servono a una prova a basso costo o a
    # confrontare due configurazioni senza ridiployare. Valgono SOLO per questo
    # run. Un container caldo serve più run di fila, e prima un valore scritto
    # qui restava per i run dopo: un libro pagato, partito nello stesso
    # container dopo una prova a 2 $, si sarebbe fermato a 2 $. Ogni run quindi
    # riparte dal valore del secret, e la prova lo cambia solo per sé.
    _per_questo_run("GUIDE_MAX_COSTO_USD", None if tetto_usd is None else str(tetto_usd))
    _per_questo_run("GUIDE_EFFORT_GENERAZIONE", str(effort) if effort else None)

    from schema.brief import Brief
    from src.battito import Battito
    from src.guide_runner import orchestrazione

    import json
    from datetime import datetime, timezone

    dir_job = os.path.join(OUTPUT_ROOT, job_id)
    brief_dict = dict(brief_dict)
    brief_dict["brief_id"] = job_id
    try:
        brief = Brief.model_validate(brief_dict)
    except Exception as exc:
        # Una scheda rotta deve lasciare traccia come ogni altro arresto: senza,
        # il sito aspetta per sempre un job che non è mai partito.
        os.makedirs(dir_job, exist_ok=True)
        with open(os.path.join(dir_job, "ERRORE.txt"), "w", encoding="utf-8") as f:
            f.write(f"Scheda non valida: {exc}\n")
        output_volume.commit()
        _avvisa_sito(job_id, "interrotta")
        raise

    def _battito() -> None:
        """Segno di vita del job: se si ferma, l'endpoint se ne accorge."""
        os.makedirs(dir_job, exist_ok=True)
        tmp = os.path.join(dir_job, ".battito.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": datetime.now(timezone.utc).isoformat()}, f)
        os.replace(tmp, os.path.join(dir_job, "battito.json"))

    # Batte da solo ogni 5 minuti per tutta la scrittura, non solo quando cambia
    # lo stato: un capitolo lungo non deve far comparire «interrotta» sul sito.
    battito = Battito(_battito, output_volume.commit)

    # Il brief resta accanto al job: dopo il pagamento si completa il libro senza
    # che il client debba rimandarlo (e senza potersi inventare un brief diverso).
    os.makedirs(dir_job, exist_ok=True)

    # Un run che riparte cancella i segni della fermata precedente. Senza
    # questo, ARRESTO.txt resta sul disco e l'endpoint continua a dichiarare la
    # fase 'interrotta' per tutto il tempo in cui il motore sta scrivendo: la UI
    # mostrerebbe "la scrittura si è interrotta" mentre i capitoli arrivano.
    for segno in ("ARRESTO.txt", "ERRORE.txt"):
        try:
            os.remove(os.path.join(dir_job, segno))
        except FileNotFoundError:
            pass

    with open(os.path.join(dir_job, "brief.json"), "w", encoding="utf-8") as f:
        json.dump(brief_dict, f, ensure_ascii=False)

    def _pubblica(_stato: dict) -> None:
        # Rende visibile stato.json (e i file già scritti) all'endpoint web.
        battito.ora()

    battito.ora()
    try:
        with battito:
            rc = orchestrazione(brief, on_progress=_pubblica, anteprima=anteprima)
    except Exception as exc:
        # Un crash (credito esaurito, errore API, ecc.) non deve lasciare la UI
        # a girare a vuoto: lascia una traccia leggibile dall'endpoint. Il
        # battito qui si è già fermato: dopo l'errore non batte più.
        with open(os.path.join(dir_job, "ERRORE.txt"), "w", encoding="utf-8") as f:
            f.write(f"{type(exc).__name__}: {exc}\n")
        battito.ora(scrivi=False)
        _avvisa_sito(job_id, "interrotta")
        raise
    battito.ora(scrivi=False)

    # 0 = libro completo, 2 = assaggio pronto, 1 = fermata (tetto, gate, riassunto).
    fase = {0: "completa", 2: "anteprima"}.get(rc, "interrotta")
    if anteprima and fase == "completa":
        # Non deve succedere (l'assaggio si ferma prima): se succede, al sito non
        # si dice «completa», che è il segnale del libro pronto.
        import sys

        print(f"Job {job_id}: assaggio finito come libro intero, segnalato come assaggio.",
              file=sys.stderr)
        fase = "anteprima"
    _avvisa_sito(job_id, fase)
    return rc


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret],
    timeout=60 * 60,
    cpu=1.0,
    memory=2048,
)
def genera_mappe(job_id: str, rifai: bool = False, solo: list | None = None) -> dict:
    """Aggiunge le mappe (del viaggio e delle città) a un libro finito, e ne rifà il PDF.

    Per i libri scritti prima che le mappe esistessero; quelli nuovi le hanno
    già, perché il motore le prepara da sé prima di impaginare. Nessun capitolo
    si riscrive: Haiku rilegge i capitoli sulle tappe (pochi centesimi l'uno) e
    il resto lo fa OpenStreetMap.
    """
    _prepara_ambiente()
    import json
    import os
    import sys
    from pathlib import Path

    chiave = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if chiave:
        os.environ["GUIDE_ENGINE_KEY"] = chiave

    from schema.brief import Brief
    from src.guide_runner import carica_stato, costruisci_libro
    from src.mappe import prepara_mappe
    from src.outline import carica_outline
    from src.pdf import scrivi_pdf

    output_volume.reload()
    d = os.path.join(OUTPUT_ROOT, job_id)
    with open(os.path.join(d, "brief.json"), encoding="utf-8") as f:
        brief_dict = json.load(f)
    brief_dict["brief_id"] = job_id
    brief = Brief.model_validate(brief_dict)
    assignments = carica_outline(brief)
    libro = costruisci_libro(brief, assignments, carica_stato(brief, assignments))
    esiti = prepara_mappe(brief, assignments, libro, rifai=rifai, solo=solo)
    if solo is None or "copertina" in solo:
        try:
            from src.chapter_runner import make_client
            from src.scelta_copertina import prepara_copertina

            prepara_copertina(brief, libro, client=make_client(), rifai=rifai or bool(solo))
        except Exception as exc:
            print(f"Job {job_id}: copertina non preparata: {exc!r}", file=sys.stderr)
    output_volume.commit()

    # Il PDF si rifà in un file accanto e poi prende il posto del vecchio: chi
    # lo sta scaricando in questo momento riceve il vecchio intero, mai uno a metà.
    nuovo = Path(d) / "libro.nuovo.pdf"
    scrivi_pdf(brief, libro, nuovo)
    os.replace(nuovo, Path(d) / "libro.pdf")
    output_volume.commit()
    riepilogo = {
        "mappe": [e["numero"] for e in esiti if not e.get("saltata")],
        "viaggio": "pronta" if os.path.exists(os.path.join(d, "mappe", "paese.png")) else "assente",
        "saltate": {e["numero"]: e["saltata"] for e in esiti if e.get("saltata")},
        "non_trovati": {e["numero"]: [m["etichetta"] for m in e["non_trovati"]] for e in esiti},
        "costo_usd": round(sum(e.get("costo_usd") or 0 for e in esiti), 4),
    }
    print(f"Job {job_id}: mappe {riepilogo}", file=sys.stderr)
    return riepilogo


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret, lulu_secret],
    timeout=15 * 60,
    memory=2048,
)
def anteprima_stampa(job_id: str) -> dict:
    """«Rifai i PDF» dalla pagina admin: il PDF del libro e i file di stampa, senza ordine.

    Rifà libro.pdf con l'impaginazione attuale del motore (il cliente scarica
    quello nuovo) e prepara anteprima-interno.pdf e anteprima-copertina.pdf con
    il loro controllo automatico. Non tocca interno.pdf e copertina.pdf, quelli
    degli ordini, e non scrive niente a Lulu.
    """
    _prepara_ambiente()
    import json
    import os
    import sys
    from pathlib import Path

    from schema.brief import Brief
    from src.guide_runner import carica_stato, costruisci_libro
    from src.ordini_stampa import prepara_anteprima
    from src.outline import carica_outline
    from src.pdf import scrivi_pdf

    output_volume.reload()
    d = os.path.join(OUTPUT_ROOT, job_id)
    with open(os.path.join(d, "brief.json"), encoding="utf-8") as f:
        brief_dict = json.load(f)
    brief_dict["brief_id"] = job_id
    brief = Brief.model_validate(brief_dict)
    assignments = carica_outline(brief)
    libro = costruisci_libro(brief, assignments, carica_stato(brief, assignments))
    # Accanto e poi al posto del vecchio: chi lo sta scaricando riceve il vecchio intero.
    nuovo = Path(d) / "libro.nuovo.pdf"
    scrivi_pdf(brief, libro, nuovo)
    os.replace(nuovo, Path(d) / "libro.pdf")
    dati = prepara_anteprima(brief, libro)
    output_volume.commit()
    esito = (dati.get("controllo") or {}).get("esito", "non eseguito")
    print(f"Anteprima di stampa {job_id}: {dati['pagine']} pagine, dorso {dati['dorso_mm']} mm, "
          f"controllo {esito}.", file=sys.stderr)
    return {"pagine": dati["pagine"], "controllo": esito}


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret, lulu_secret],
    timeout=30 * 60,
    memory=2048,
)
def ordina_stampa(job_id: str, richiesta: dict, base_url: str) -> dict:
    """Prepara i file di stampa e crea l'ordine su Lulu. Lo chiama SOLO /jobs/{id}/stampa.

    `base_url`: l'indirizzo pubblico del motore, da cui Lulu scarica i file
    attraverso un link firmato che scade.
    """
    _prepara_ambiente()
    import json
    import os
    import sys
    import time

    from schema.brief import Brief
    from src.guide_runner import carica_stato, costruisci_libro
    from src.ordini_stampa import ordina
    from src.outline import carica_outline

    output_volume.reload()
    d = os.path.join(OUTPUT_ROOT, job_id)
    with open(os.path.join(d, "brief.json"), encoding="utf-8") as f:
        brief_dict = json.load(f)
    brief_dict["brief_id"] = job_id
    brief = Brief.model_validate(brief_dict)
    assignments = carica_outline(brief)
    libro = costruisci_libro(brief, assignments, carica_stato(brief, assignments))

    scade = int(time.time()) + 7 * 24 * 3600

    def url_file(nome: str) -> str:
        return f"{base_url.rstrip('/')}/stampa-file/{job_id}/{nome}?scade={scade}&firma={_firma_file(job_id, nome, scade)}"

    try:
        dati = ordina(brief, libro, richiesta, url_file, pubblica=output_volume.commit)
    except Exception as exc:
        output_volume.commit()
        print(f"Stampa {job_id}: ordine non riuscito: {exc!r}", file=sys.stderr)
        raise
    output_volume.commit()
    print(f"Stampa {job_id}: ordine Lulu {dati['lulu']['id']} ({dati['lulu']['ambiente']}), "
          f"{dati['file']['pagine']} pagine, dorso {dati['file']['dorso_mm']} mm.")
    return {"lulu_id": dati["lulu"]["id"], "stato": dati["lulu"]["stato"]}


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret],
    timeout=30 * 60,
    cpu=1.0,
    memory=2048,
)
def rifai_copertina(job_id: str) -> str:
    """Rifà la copertina di un libro finito con lo stile di oggi, e il suo libro.pdf.

    Per i libri fatti prima della copertina «manifesto»:
        modal run modal_app.py::rifai_copertina --job-id <id>
    Poi «Rifai i PDF» dalla pagina admin prepara i file di stampa con la
    copertina nuova. Gli ordini già partiti non cambiano: i loro file restano
    quelli. Torna la copertina scelta, come stringa JSON.
    """
    import json
    import os
    import re

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job_id):
        raise ValueError("job_id non valido")
    genera_mappe.local(job_id, False, ["copertina"])
    with open(os.path.join(OUTPUT_ROOT, job_id, "copertina.json"), encoding="utf-8") as f:
        dati = json.load(f)
    riepilogo = json.dumps({k: dati.get(k) for k in ("stile", "scelta", "scelto_da", "costo_usd", "disegno")},
                           ensure_ascii=False, indent=1)
    print(riepilogo, flush=True)  # `modal run` non stampa quello che la funzione ritorna
    return riepilogo


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret],
    timeout=30 * 60,
    memory=2048,
)
def prova_copertina(luogo: str, nomi: str = "Ludovica,Filippo", ridisegna: bool = False) -> str:
    """Disegna al volo la copertina di un viaggio finto a `luogo`, senza libro.

    Per vedere come se la cava il disegno al volo prima che tocchi a un cliente.
    Il PNG finisce sulla Volume in output/_prove_copertina/<luogo>/: si scarica
    con `modal volume get`. Torna una stringa (il riepilogo in JSON), non un
    dizionario con oggetti del motore, perché la si legge da fuori.
    Con `--ridisegna` l'icona si disegna di nuovo anche se ce n'è già una.
    """
    _prepara_ambiente()
    import json
    import os
    import re
    from pathlib import Path

    chiave = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if chiave:
        os.environ["GUIDE_ENGINE_KEY"] = chiave
    from schema.brief import Brief
    from src.chapter_runner import make_client
    from src.copertina_illustrata import scrivi_copertina
    from src.scelta_copertina import file_copertina, prepara_copertina

    output_volume.reload()
    bid = "_prove_copertina/" + re.sub(r"[^a-z0-9]+", "_", luogo.lower()).strip("_")
    brief = Brief.model_validate({"brief_id": bid, "date": {"inizio": "2027-04-10", "fine": "2027-04-15"},
                                  "tappe": [{"ordine": 1, "luogo": luogo, "notti": 5}],
                                  "viaggiatori": {"nomi": [n.strip() for n in nomi.split(",") if n.strip()]}})
    print(f"Prova copertina: {luogo} (per {nomi}), stile {os.environ.get('GUIDE_COPERTINA_STILE') or 'pop'}.", flush=True)
    progetto = prepara_copertina(brief, {"capitoli": []}, client=make_client(), rifai=True, ridisegna=ridisegna)
    d = Path(OUTPUT_ROOT) / bid
    if progetto:
        scrivi_copertina(brief, {"capitoli": []}, 0, progetto, d / "fronte.pdf", solo_fronte=True)
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(d / "fronte.pdf"))
        doc[0].render(scale=2).to_pil().convert("RGB").save(d / "fronte.png")
        doc.close()
    output_volume.commit()
    dati = json.loads(file_copertina(bid).read_text(encoding="utf-8"))
    riepilogo = json.dumps({"cartella": f"output/{bid}", "stile": dati.get("stile") or "illustrata",
                            "scelta": dati.get("scelta"), "scelto_da": dati.get("scelto_da"),
                            "costo_usd": dati.get("costo_usd"), "disegno": dati.get("disegno")},
                           ensure_ascii=False, indent=1)
    # `modal run` non stampa quello che la funzione ritorna: il riepilogo va nei log.
    print(riepilogo, flush=True)
    return riepilogo


@app.function(
    image=engine_image,
    secrets=[anthropic_secret],
    timeout=2 * 60 * 60,
    memory=2048,
    max_containers=8,   # otto mete alla volta: abbastanza veloce, senza sbattere sui limiti dell'API
)
def disegna_varianti_meta(chiave: str, indici: list, precedenti: list, extra: str = "") -> list:
    """Le bozze d'icona di una meta, una dopo l'altra (src/varianti_icone.py):
    ognuna sa cosa hanno fatto le altre, così vengono diverse. Non scrive sul
    volume: torna tutto, PNG compresi, e varianti_icone raccoglie."""
    _prepara_ambiente()
    import os

    chiave_api = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if chiave_api:
        os.environ["GUIDE_ENGINE_KEY"] = chiave_api
    from src.chapter_runner import make_client
    from src.varianti_icone import disegna_meta

    return [r if isinstance(r, dict) else repr(r)
            for r in disegna_meta(make_client(), chiave, indici, precedenti, extra)]


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    timeout=4 * 60 * 60,
    memory=2048,
)
def varianti_icone(mete: str = "", quante: int = 4, rifai: bool = False, lettere: str = "",
                   indicazione: str = "") -> str:
    """Quattro bozze d'icona per ogni meta della libreria curata, in un PDF da guardare.

        modal run --detach modal_app.py::varianti_icone                  # tutte le mete
        modal run --detach modal_app.py::varianti_icone --mete islanda,grecia
        modal run --detach modal_app.py::varianti_icone --mete islanda --rifai
        modal run --detach modal_app.py::varianti_icone --mete barcellona --lettere B \\
            --indicazione "la paella, senza bandiera"

    Il PDF finisce in output/_icone_varianti/varianti.pdf: una pagina per meta,
    le copertine A, B, C, D affiancate. Poi si sceglie con approva_icone.
    Le bozze di una meta si disegnano una dopo l'altra (ognuna con un fondo
    diverso dalle altre), le mete otto alla volta. Ogni meta si salva appena
    è pronta; se il giro si interrompe, rilanciandolo riparte da quelle che
    mancano. Con --rifai le ridisegna tutte; con --lettere solo quelle, e
    --indicazione dice al disegnatore cosa vuoi (vince sulle altre indicazioni).
    """
    _prepara_ambiente()
    from src.varianti_icone import (DESTINAZIONI, INDICAZIONI, LETTERE, foglio, gia_fatta, precedenti_di,
                                    salva_variante)

    chiavi = [m.strip().lower() for m in mete.split(",") if m.strip()] or list(DESTINAZIONI)
    sconosciute = [c for c in chiavi if c not in DESTINAZIONI]
    if sconosciute:
        raise ValueError(f"Mete sconosciute: {sconosciute}. Quelle possibili: {', '.join(DESTINAZIONI)}")
    quante = max(1, min(int(quante), len(INDICAZIONI)))
    output_volume.reload()
    scelte_lettere = [LETTERE.index(l) for l in dict.fromkeys(lettere.upper()) if l in LETTERE]
    lavori = []
    for c in chiavi:
        if scelte_lettere:
            indici = scelte_lettere
        else:
            indici = [i for i in range(quante) if rifai or not gia_fatta(c, LETTERE[i])]
        if indici:
            lavori.append((c, indici, precedenti_di(c, indici), indicazione.strip()))
    da_fare = sum(len(ix) for _, ix, _, _ in lavori)
    print(f"Varianti: {len(chiavi)} mete × {quante}; da disegnare {da_fare} bozze, otto mete alla volta…", flush=True)
    costo, mancate, senza_credito = 0.0, [], False
    for (c, indici, _, _), risultati in zip(lavori, disegna_varianti_meta.starmap(lavori, return_exceptions=True)):
        if not isinstance(risultati, list):
            risultati = [repr(risultati)] * len(indici)
        for i, r in zip(indici, risultati):
            if not isinstance(r, dict):
                senza_credito = senza_credito or "credit balance" in str(r)
                print(f"  {c} {LETTERE[i]}: errore {r}", flush=True)
                mancate.append(f"{c} {LETTERE[i]}")
                if not gia_fatta(c, LETTERE[i]):   # una bozza buona di prima non si cancella
                    salva_variante({"chiave": c, "indice": i, "lettera": LETTERE[i], "passata": False, "voce": None,
                                    "titolo": DESTINAZIONI[c][0], "png": None, "giri": [], "costo_usd": 0.0})
                continue
            salva_variante(r)
            costo += r.get("costo_usd") or 0.0
            nome = (r.get("voce") or {}).get("nome") or "nessuna"
            stato = "passata" if r["passata"] else ("bocciata dal critico" if r.get("voce") else "non riuscita")
            print(f"  {c} {r['lettera']}: {nome} ({stato}), ${r.get('costo_usd') or 0:.2f}", flush=True)
        output_volume.commit()   # subito: se il giro si interrompe, questa meta resta
    pdf = foglio(chiavi, quante)
    output_volume.commit()
    riepilogo = (f"Fatto: {da_fare - len(mancate)} bozze nuove su {da_fare}, costo ${costo:.2f}.\n"
                 f"Il foglio, con {len(chiavi)} mete: /output/_icone_varianti/{pdf.name}"
                 + (f"\nNon riuscite per errore: {', '.join(mancate)} (rilancia: riparte da queste)" if mancate else "")
                 + ("\nIL CREDITO ANTHROPIC È FINITO: ricaricalo su console.anthropic.com (Plans & Billing) "
                    "e rilancia." if senza_credito else ""))
    print(riepilogo, flush=True)
    return riepilogo


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    timeout=10 * 60,
)
def foglio_varianti(mete: str = "") -> str:
    """Rifà il PDF delle varianti con le bozze già sul volume, senza disegnare niente.

        modal run modal_app.py::foglio_varianti

    Senza --mete mette tutte le mete che hanno almeno una bozza.
    """
    _prepara_ambiente()
    from src.varianti_icone import LETTERE, foglio, gia_fatta, mete_presenti

    output_volume.reload()
    chiavi = [m.strip().lower() for m in mete.split(",") if m.strip()] or mete_presenti()
    if not chiavi:
        riepilogo = "Nessuna bozza sul volume: lancia prima varianti_icone."
    else:
        pdf = foglio(chiavi)
        output_volume.commit()
        conti = ", ".join(f"{c} {sum(gia_fatta(c, l) for l in LETTERE)}/4" for c in chiavi)
        riepilogo = f"Foglio con {len(chiavi)} mete: /output/_icone_varianti/{pdf.name}\nBozze per meta: {conti}"
    print(riepilogo, flush=True)
    return riepilogo


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret],
    timeout=10 * 60,
)
def approva_icone(scelte: str, dove: str = "") -> str:
    """Mette tra le icone del motore le varianti scelte nel foglio di varianti_icone.

        modal run modal_app.py::approva_icone --scelte "islanda=B, andalusia=A+B+C"

    Più lettere per una meta: più icone, e per ogni libro il motore sceglie
    quella che sta nelle sue tappe (la Mezquita solo se si passa da Cordova).
    Una nuova scelta per una meta prende il posto di quella di prima. Le
    scelte finiscono anche in output/_icone_varianti/approvate.json.

    --dove "marocco_c=; grecia_a=Santorini|Mykonos|Naxos" decide a mano dove
    vale un'icona (vuoto dopo l'uguale: ovunque); per le altre lo dice Sonnet.
    """
    _prepara_ambiente()
    import os

    chiave_api = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if chiave_api:
        os.environ["GUIDE_ENGINE_KEY"] = chiave_api
    from src.chapter_runner import make_client
    from src.varianti_icone import approva, leggi_dove, leggi_scelte

    output_volume.reload()
    fatte = approva(leggi_scelte(scelte), client=make_client(), dove=leggi_dove(dove))
    output_volume.commit()
    riepilogo = "Approvate: " + "; ".join(
        f"{f['chiave']} ({f['nome']}" + (f", solo per viaggi a {', '.join(f['dove'])})" if f["dove"] else ", ovunque)")
        for f in fatte)
    print(riepilogo, flush=True)
    return riepilogo


@app.function(
    image=engine_image,
    volumes={"/data": output_volume},
    secrets=[anthropic_secret],
    timeout=60 * 60,
    cpu=1.0,
    memory=2048,
)
def prova_capitolo(job_id: str, numero: int, etichetta: str = "prova") -> str:
    """Riscrive UN capitolo di un libro finito, su una copia, con le regole di oggi.

    Per confrontare il prima e il dopo quando cambiano le regole di scrittura,
    sul libro di un cliente vero ma senza toccarlo: si copia il lavoro in
    output/<job>_<etichetta>, si toglie solo quel capitolo e lo si fa riscrivere
    dalla pipeline normale (scrittura, critico, correttore), con i riassunti dei
    capitoli prima. Accanto finiscono prima.pdf e dopo.pdf, con quel solo
    capitolo, e confronto.json con i numeri. Torna il riepilogo come stringa.
    """
    _prepara_ambiente()
    import json
    import os
    import re
    import shutil
    from pathlib import Path

    chiave = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if chiave:
        os.environ["GUIDE_ENGINE_KEY"] = chiave
    from schema.brief import Brief
    from src.guide_runner import carica_stato, costruisci_libro, salva_stato
    from src.outline import carica_outline
    from src.pdf import scrivi_pdf
    from src.run_chapter import esegui_capitolo

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", etichetta or ""):
        raise ValueError("etichetta non valida")
    output_volume.reload()
    sorgente = Path(OUTPUT_ROOT) / job_id
    copia = Path(OUTPUT_ROOT) / f"{job_id}_{etichetta}"
    if copia.exists():
        shutil.rmtree(copia)
    shutil.copytree(sorgente, copia, ignore=shutil.ignore_patterns("libro*.pdf", "stampa", "copertina_giri"))
    for f in copia.glob(f"cap_{numero:02d}*"):
        f.unlink()

    def brief_di(cartella: Path) -> Brief:
        b = json.loads((cartella / "brief.json").read_text(encoding="utf-8"))
        b["brief_id"] = cartella.name
        return Brief.model_validate(b)

    def solo_capitolo(b: Brief, destinazione: Path) -> dict:
        assegnati = carica_outline(b)
        libro = costruisci_libro(b, assegnati, carica_stato(b, assegnati))
        libro["capitoli"] = [c for c in libro["capitoli"] if c["numero"] == numero]
        scrivi_pdf(b, libro, destinazione)
        return libro["capitoli"][0] if libro["capitoli"] else {}

    prima = solo_capitolo(brief_di(sorgente), copia / "prima.pdf")

    brief = brief_di(copia)
    assegnati = carica_outline(brief)
    stato = carica_stato(brief, assegnati)
    a = next(x for x in assegnati if x.numero == numero)
    a.riassunti_precedenti = [stato["capitoli"].get(str(x.numero), {}).get("riassunto") or ""
                              for x in assegnati if x.numero < numero]
    res = esegui_capitolo(brief, a)
    stato["capitoli"].setdefault(str(numero), {}).update({
        "stato": "approvato" if res.get("consegnabile") else "fallito",
        "path": res["cap_path"], "riassunto": res["riassunto"],
        "costo": res.get("costo_usd"), "verdetto": res.get("verdetto")})
    salva_stato(brief, stato)
    output_volume.commit()
    dopo = solo_capitolo(brief, copia / "dopo.pdf")

    def numeri(cap: dict) -> dict:
        md = cap.get("corpo_md") or ""
        return {"parole": len(md.split()), "nomi_in_grassetto": len(set(re.findall(r"\*\*([^*\n]{2,60})\*\*", md))),
                "sezioni": cap.get("sezioni"), "box": re.findall(r"^> \*\*([^*]+)\*\*", md, re.M)}

    confronto = {"capitolo": numero, "cartella": f"output/{copia.name}", "costo_usd": res.get("costo_usd"),
                 "verdetto": res.get("verdetto"), "problemi": res.get("problemi"),
                 "prima": numeri(prima), "dopo": numeri(dopo)}
    (copia / "confronto.json").write_text(json.dumps(confronto, ensure_ascii=False, indent=1), encoding="utf-8")
    output_volume.commit()
    return json.dumps(confronto, ensure_ascii=False, indent=1)


@app.function(image=engine_image, secrets=[lulu_secret], timeout=120)
def collega_lulu(url_motore: str = "https://filippomanfroni--travelguide-web.modal.run",
                 ambiente: str = "sandbox") -> str:
    """Prova le chiavi Lulu di un ambiente e iscrive lì il webhook degli ordini.

    Si lancia a mano dopo aver creato o cambiato lulu-secret, una volta per
    ambiente ('sandbox', 'produzione'): usa le stesse chiavi del motore,
    quindi se qui va, va anche negli ordini.
    """
    _prepara_ambiente()
    from src import lulu

    try:
        ambiente = lulu.ambiente_valido(ambiente)
    except ValueError as exc:
        return str(exc)
    with lulu.con_ambiente(ambiente):
        try:
            esito = lulu.prova_chiavi()
        except RuntimeError as exc:  # chiavi mancanti: lo si dice, non si esplode
            esito = f"NO: {exc}"
        print(esito)
        if not esito.startswith("OK"):
            return esito
        try:
            w = lulu.webhook(url_motore.rstrip("/") + "/lulu/webhook")
        except Exception as exc:
            w = exc
    # Un errore torna come testo: un'eccezione del motore, dall'altra parte,
    # arriva come «No module named 'src'» e non si legge.
    if isinstance(w, Exception):
        riga = f"{esito} Ma il webhook non si è iscritto: {w}"
        print(riga)
        return riga
    riga = f"{esito} Webhook {w.get('id')} su {w.get('url')}, attivo: {w.get('is_active')}."
    print(riga)
    return riga


# I soli file che /stampa-file serve, e solo con un link firmato: quelli
# dell'ordine (li scarica Lulu) e quelli dell'anteprima (li scarica la redazione).
FILE_DI_STAMPA = ("interno.pdf", "copertina.pdf", "anteprima-interno.pdf", "anteprima-copertina.pdf")


def _firma_file(job_id: str, nome: str, scade: int) -> str:
    """La firma dei link ai file di stampa: solo chi l'ha ricevuta da noi li scarica."""
    import hashlib
    import hmac
    import os

    # Senza chiave si fallisce: una firma con la chiave vuota la saprebbe
    # rifare chiunque, e i PDF di stampa sarebbero aperti a tutti.
    chiave = (os.environ.get("LULU_CLIENT_SECRET") or "").strip().encode()
    if not chiave:
        raise RuntimeError("LULU_CLIENT_SECRET mancante: niente firme per i file di stampa.")
    return hmac.new(chiave, f"stampa-file|{job_id}|{nome}|{scade}".encode(), hashlib.sha256).hexdigest()


@app.function(image=engine_image, volumes={"/data": output_volume},
              secrets=[anthropic_secret, lulu_secret])
@modal.asgi_app()
def web():
    """App FastAPI: intervista di intake, avvio job, stato/avanzamento, artefatti."""
    import json
    import os
    import sys
    import uuid
    from datetime import datetime, timezone

    from fastapi import FastAPI, HTTPException, Request
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import PlainTextResponse

    # Prepara l'ambiente per importare il motore (l'intervista chiama Claude) e
    # fai il ponte sulla chiave: make_client legge GUIDE_ENGINE_KEY, il secret
    # fornisce ANTHROPIC_API_KEY.
    _prepara_ambiente()
    _chiave = os.environ.get("GUIDE_ENGINE_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if _chiave:
        os.environ["GUIDE_ENGINE_KEY"] = _chiave

    # Segreto della "porta": gli endpoint che spendono (intervista, generate)
    # accettano solo chiamate col header X-Gate-Secret corrispondente. Finché
    # GATE_SECRET non è configurato nel secret Modal, il controllo è inattivo:
    # così il cutover si fa senza finestre rotte (prima si costruisce la porta,
    # poi si imposta il segreto e si ridiploya).
    # Confronto insensibile a spazi e a-capo: incollando il segreto nei pannelli
    # di Modal/Supabase ci finisce spesso un carattere invisibile in coda, e il
    # sintomo (403 con il segreto "giusto") è impossibile da diagnosticare a occhio.
    _gate = (os.environ.get("GATE_SECRET") or "").strip()
    if not _gate:
        # Stato pericoloso e silenzioso: senza segreto gli endpoint che spendono
        # sono aperti a chiunque. Va gridato nei log e visibile da /health.
        print(
            "ATTENZIONE: PORTA DISATTIVATA — GATE_SECRET assente: "
            "/intervista e /generate sono aperti al pubblico.",
            file=sys.stderr,
        )

    def _controlla_porta(request: Request) -> None:
        if not _gate:
            return
        ricevuto = (request.headers.get("X-Gate-Secret") or "").strip()
        if not _hmac.compare_digest(ricevuto.encode(), _gate.encode()):
            # Solo le lunghezze: aiutano a capire (0 = header assente) senza
            # esporre il segreto nei log.
            print(
                f"porta: segreto non corrispondente "
                f"(atteso {len(_gate)} caratteri, ricevuti {len(ricevuto)})",
                file=sys.stderr,
            )
            raise HTTPException(status_code=403, detail="Accesso non consentito.")

    if _gate and len(_gate) < 32:
        # Un segreto corto o scelto a mano si indovina offline: ogni link firmato
        # (HMAC con questa chiave) permette di provare candidati senza bussare.
        print(
            f"ATTENZIONE: GATE_SECRET di soli {len(_gate)} caratteri. "
            "Generarne uno con `openssl rand -hex 32` e metterlo su Modal e su Lovable.",
            file=sys.stderr,
        )

    def _prenota(tipo: str, usd: float | None = None, rif: str = "") -> None:
        """Prenota la spesa sul tetto del giorno, o risponde 429 (vedi src/spesa.py).

        Va chiamata DOPO la porta e PRIMA di spendere. Il registro sta sul
        volume: si ricarica per vedere le voci degli altri container e si
        pubblica subito, così la voce conta anche per loro.
        """
        from pathlib import Path

        from src import spesa

        try:
            output_volume.reload()
        except Exception as exc:  # file aperti da un'altra richiesta: si conta con quel che si vede
            print(f"tetto del giorno: ricarica del volume non riuscita ({exc})", file=sys.stderr)
        if usd is None:
            usd = spesa.STIME[tipo]
        try:
            voce = spesa.prenota(Path(OUTPUT_ROOT) / "_spesa", tipo, usd, rif)
        except spesa.TettoSuperato as exc:
            print(f"{tipo} {rif}: rifiutato, {exc}", file=sys.stderr)
            raise HTTPException(
                status_code=429,
                detail="Tetto di spesa del giorno raggiunto: il lavoro non è partito.",
            )
        except OSError as exc:  # il registro è un freno, non deve rompere le porte
            print(f"tetto del giorno: registro non scrivibile ({exc})", file=sys.stderr)
            return
        if voce is not None:
            try:
                output_volume.commit()
            except Exception as exc:  # la voce resta nel container: conterà al prossimo commit
                print(f"tetto del giorno: pubblicazione della voce non riuscita ({exc})", file=sys.stderr)

    # Niente /docs, /redoc e /openapi.json: non hanno segreti, ma descrivono a
    # chiunque tutta la superficie del motore. Il sito non li usa.
    api = FastAPI(title="TravelGuide Engine", docs_url=None, redoc_url=None, openapi_url=None)

    # Le letture di un lavoro (stato, libro.pdf, libro.json, i .md, lo stato
    # della stampa) contengono il libro pagato e i dati del viaggio. Le apre
    # soltanto: il segreto della porta nell'header (il server del sito), oppure
    # un link firmato e a scadenza che il server del sito chiede a
    # POST /jobs/{id}/link e passa al browser. L'ID del lavoro da solo non basta:
    # finisce nella cronologia, nei log e nei link inoltrati.
    # GATE_LETTURE=1 nel secret chiude davvero; finché manca, le letture senza
    # porta passano ma si scrivono nei log: così si diploya prima il motore,
    # poi il sito passa al proxy, poi si chiude senza rompere niente.
    import hashlib
    import hmac as _hmac
    import re as _re
    import time as _time

    from fastapi.responses import JSONResponse

    _letture_chiuse = (os.environ.get("GATE_LETTURE") or "").strip() == "1"
    # Tutto ciò che sta sotto /jobs/{id}, a qualunque profondità: con un solo
    # livello, /jobs/{id}/stampa/anteprima restava fuori dalla porta e dava a
    # chiunque i link ai PDF di stampa (segnalato l'11 dicembre 2026).
    _LETTURA_RE = _re.compile(r"^/jobs/([A-Za-z0-9_-]{1,80})(?:/.*)?$")

    def _firma_lettura(job_id: str, scade: int) -> str:
        return _hmac.new(_gate.encode(), f"lettura|{job_id}|{scade}".encode(), hashlib.sha256).hexdigest()

    def _lettura_consentita(request: Request, job_id: str) -> bool:
        if not _gate:
            return True
        if _hmac.compare_digest((request.headers.get("X-Gate-Secret") or "").strip(), _gate):
            return True
        try:
            scade = int(request.query_params.get("scade") or 0)
        except ValueError:
            return False
        firma = request.query_params.get("firma") or ""
        return scade >= _time.time() and _hmac.compare_digest(_firma_lettura(job_id, scade), firma)

    @api.middleware("http")
    async def _porta_letture(request: Request, call_next):
        # Un percorso sotto /jobs/ con un ID fuori dal formato non arriva alle
        # rotte, con qualunque metodo: il filtro della porta e le rotte devono
        # vedere gli stessi ID, se no un ID scritto a mano (un punto, %00, ..)
        # scavalca la porta o fa rispondere 500.
        if request.url.path.startswith("/jobs/") and not _LETTURA_RE.match(request.url.path):
            return JSONResponse({"detail": "Lavoro non trovato."}, status_code=404)
        trovato = _LETTURA_RE.match(request.url.path) if request.method in ("GET", "HEAD") else None
        if trovato and not _lettura_consentita(request, trovato.group(1)):
            if _letture_chiuse:
                return JSONResponse({"detail": "Accesso non consentito."}, status_code=403)
            print(f"porta letture: {request.method} {request.url.path} senza porta né firma "
                  f"(passa: GATE_LETTURE non attivo)", file=sys.stderr)
        return await call_next(request)

    # Prototipo: il frontend (Lovable) sta su un altro dominio → CORS aperto.
    # Aggiunto DOPO la porta delle letture, così è lo strato più esterno e
    # anche un 403 della porta porta le intestazioni CORS (il browser mostra il
    # 403, non un errore CORS incomprensibile).
    api.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _job_dir(job_id: str) -> str:
        # Seconda serratura sugli ID: ogni gestore che apre la cartella di un
        # lavoro passa da qui, quindi nessuno legge fuori da OUTPUT_ROOT.
        if not _re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job_id or ""):
            raise HTTPException(status_code=404, detail="Lavoro non trovato.")
        return os.path.join(OUTPUT_ROOT, job_id)

    def _leggi_json(path: str):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    @api.get("/health")
    def health():
        # `porta` dice se il lucchetto è attivo, senza rivelare il segreto:
        # basta un curl per accorgersi di averlo perso in un redeploy.
        return {"ok": True, "porta": "attiva" if _gate else "DISATTIVATA",
                "letture": "chiuse" if (_gate and _letture_chiuse) else "aperte"}

    @api.post("/jobs/{job_id}/link")
    def link_firmato(job_id: str, request: Request, payload: dict | None = None):
        """Un link firmato e a scadenza per le letture di un lavoro (dietro la porta).

        Lo chiede il server del sito e lo passa al browser del cliente, che così
        scarica il PDF direttamente da qui senza mai vedere il segreto. Il link
        vale per tutte le letture di quel lavoro e solo di quello, fino a
        `scade` (secondi Unix). Durata in minuti nel corpo: 1–1440, default 30.
        """
        _controlla_porta(request)
        _job_valido(job_id)
        if not _gate:
            raise HTTPException(status_code=503, detail="Porta non configurata: niente link firmati.")
        try:
            minuti = int((payload or {}).get("minuti") or 30)
        except (TypeError, ValueError):
            minuti = 30
        scade = int(_time.time()) + 60 * max(1, min(1440, minuti))
        query = f"scade={scade}&firma={_firma_lettura(job_id, scade)}"
        base = str(request.base_url).rstrip("/").replace("http://", "https://", 1)
        return {"scade": scade, "query": query,
                "pdf": f"{base}/jobs/{job_id}/libro.pdf?{query}",
                "libro_json": f"{base}/jobs/{job_id}/libro.json?{query}"}

    @api.post("/intervista")
    def intervista(payload: dict, request: Request):
        """Un turno di conversazione sulla scheda del viaggio.

        Due modi, col campo opzionale `modo`:

        * assente o "intake" — l'intervista di conoscenza prima di scrivere.
        * "correzione" — la scheda esiste già e il viaggiatore sta rispondendo
          ai punti che non tornavano. Mandato diverso, prompt diverso: qui non
          si fanno domande sui gusti e si chiude appena la scheda è a posto.
          Il campo opzionale `avvisi` porta i punti aperti (le voci di
          `avvisi_brief`), così l'autore sa a cosa si sta rispondendo.

        body: {"brief": {...}, "messaggi": [{"ruolo": "assistant"|"user", "testo": "..."}],
               "modo": "intake"|"correzione", "avvisi": [{...}], "impronta": "a1b2c3d4"}
        Ritorna {"azione": "domanda"|"fine", "messaggio": "...",
        "opzioni": ["..."], "brief": {...}|null, "impronta": "a1b2c3d4"}.
        `opzioni` sono risposte brevi tappabili (chip) che accompagnano una
        domanda; [] quando non servono o alla chiusura. A ogni turno il frontend
        accoda la domanda dell'AI e la risposta dell'utente in `messaggi` e
        richiama; a "fine" usa il brief arricchito.

        `impronta` dice DI QUALE viaggio è la conversazione. Il motore la
        restituisce a ogni turno; il frontend la rimanda al turno dopo. Se non
        corrisponde alle destinazioni della scheda, la conversazione è il residuo
        di un altro viaggio e il motore la scarta invece di continuarla — è
        successo davvero: una scheda dell'Umbria con sopra l'intervista del
        Giappone. Campo facoltativo: chi non lo manda si comporta come prima.
        """
        _controlla_porta(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Payload non valido.")
        brief = payload.get("brief") or {}
        messaggi = payload.get("messaggi") or []
        if not isinstance(brief, dict) or not brief:
            raise HTTPException(status_code=400, detail="Brief mancante o non valido.")
        modo = "correzione" if payload.get("modo") == "correzione" else "intake"
        avvisi = payload.get("avvisi")
        avvisi = avvisi if isinstance(avvisi, list) else None
        impronta = payload.get("impronta")
        impronta = impronta.strip() if isinstance(impronta, str) else None
        _prenota("intervista")
        from src.intervista import passo_intervista

        return passo_intervista(brief, messaggi, modo, avvisi, impronta)

    @api.post("/prova-avviso")
    def prova_avviso(request: Request, payload: dict | None = None):
        """Manda al sito un avviso finto, per provare il ciclo delle email.

        Finora l'unico modo di verificare l'avviso motore→sito era scrivere un
        capitolo e aspettare: un dollaro e venti minuti per sapere se un header
        arriva a destinazione. Qui l'avviso parte subito, con la stessa identica
        funzione usata in produzione, e la diagnosi finisce nei log.

        body opzionale: {"job_id": "...", "fase": "anteprima"|"completa"|"interrotta"}
        """
        _controlla_porta(request)
        dati = payload if isinstance(payload, dict) else {}
        job_id = str(dati.get("job_id") or "prova")
        fase = str(dati.get("fase") or "anteprima")
        _avvisa_sito(job_id, fase)
        return {
            "ok": True,
            "inviato_a": _url_evento() or None,
            "fase": fase,
            "nota": "L'esito e' nei log di Modal: cerca 'avviso al sito'.",
        }

    @api.post("/scheda/controlla")
    def controlla_scheda(payload: dict, request: Request):
        """Cosa manca o non torna nella scheda, con regole fisse e senza AI.

        body: {"brief": {...}} → {"problemi": [{campo, messaggio}]}

        `campo` è uno fra date, nomi, viaggiatori, tappe, mezzo: dice al sito
        quale controllo mostrare per correggere. Lista vuota: si può scrivere.
        Sono le stesse regole che /generate fa rispettare, per ogni strada con
        cui si arriva al riepilogo. Non costa niente e non prenota spesa: si
        può chiamare a ogni modifica della scheda.
        """
        _controlla_porta(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Payload non valido.")
        dato = payload.get("brief") or {}
        if not isinstance(dato, dict) or not dato:
            raise HTTPException(status_code=400, detail="Brief mancante o non valido.")
        from schema.brief import problemi_scheda

        try:
            return {"problemi": problemi_scheda(dato)}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Scheda non valida: {exc}")

    @api.post("/coerenza")
    def coerenza(payload: dict, request: Request):
        """Controlla una scheda PRIMA di scrivere, e ritorna i punti che non tornano.

        body: {"brief": {...}, "gia_chiesto"?: [{"domanda", "risposta"}]}
              → {"avvisi": [{campo, gravita, problema, domanda, proposta?}]}

        `gia_chiesto` sono le domande del giro prima con le risposte del
        viaggiatore. Va mandato ogni volta che il controllo si rilancia dopo
        delle risposte: senza, il controllo non sa cosa ha già chiesto e trova
        ogni volta un dettaglio nuovo. Con, torna al massimo una domanda.

        `proposta`, quando c'è, è la correzione che il programma caricato già
        dà («in Giappone dall'8 al 14 dicembre»): il sito la mostra con un
        «Sì, è così» che la manda come risposta, invece di far scrivere il cliente.

        Esiste per una ragione di sequenza. Lo stesso controllo gira anche dentro
        la generazione, ma lì è tardi: quando gli avvisi compaiono, il motore ha
        già cominciato a scrivere sulla scheda sbagliata. Chiamato qui — dopo il
        form e l'intervista, prima di /generate — il viaggiatore corregge le date
        mentre correggere non costa ancora niente.

        Costa qualche centesimo e una decina di secondi. Se fallisce, ritorna
        una lista vuota: non deve mai impedire di partire.
        """
        _controlla_porta(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Payload non valido.")
        dato = payload.get("brief") or {}
        if not isinstance(dato, dict) or not dato:
            raise HTTPException(status_code=400, detail="Brief mancante o non valido.")

        from schema.brief import Brief
        from src.coerenza import verifica_coerenza

        dato = dict(dato)
        dato.setdefault("brief_id", "controllo")
        try:
            brief = Brief.model_validate(dato)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Scheda non valida: {exc}")
        gia_chiesto = payload.get("gia_chiesto")
        _prenota("coerenza")
        esito = verifica_coerenza(
            brief, gia_chiesto=gia_chiesto if isinstance(gia_chiesto, list) else None
        )
        return {"avvisi": esito.get("avvisi") or []}

    @api.post("/generate")
    def generate(brief: dict, request: Request):
        """Avvia l'assaggio di un libro. Ritorna il job_id per il polling.

        Da qui esce solo l'assaggio, con il tetto di spesa e lo sforzo
        configurati sul server. I campi `_tetto_usd`, `_effort` e `_anteprima`
        nel body si tolgono dal brief e si IGNORANO: prima `_tetto_usd` e
        `_effort` passavano al run, e chi chiamava questa porta poteva alzare il
        budget dell'assaggio. Il sito non li manda (li toglie già lui); per una
        prova a basso costo si usano le funzioni Modal da Cloud Shell.
        """
        _controlla_porta(request)
        if not isinstance(brief, dict) or not brief:
            raise HTTPException(status_code=400, detail="Brief mancante o non valido.")
        brief = dict(brief)
        ignorati = [k for k in ("_tetto_usd", "_effort", "_anteprima") if k in brief]
        for k in ignorati:
            brief.pop(k)
        if ignorati:
            print(f"/generate: ignorati {', '.join(ignorati)} (l'assaggio usa i valori del server)",
                  file=sys.stderr)
        job_id = uuid.uuid4().hex[:12]
        # La scheda si controlla qui, non nel container: se è rotta il sito lo
        # deve sapere subito, con il perché, e non scoprirlo da un job morto.
        try:
            from schema.brief import problemi_scheda

            problemi = problemi_scheda({**brief, "brief_id": job_id})
        except Exception as exc:
            print(f"/generate: scheda non valida: {exc}", file=sys.stderr)
            raise HTTPException(status_code=400, detail=f"Scheda non valida: {exc}")
        # Le stesse regole del riepilogo (/scheda/controlla): il sito blocca già
        # lì, questa è la seconda difesa, prima di spendere.
        if problemi:
            testo = "Scheda incompleta: " + " ".join(p["messaggio"] for p in problemi)
            print(f"/generate: {testo}", file=sys.stderr)
            raise HTTPException(status_code=400, detail=testo)
        # Da questa porta esce SOLO l'assaggio, qualunque cosa venga chiesta.
        # Il libro intero (~17 $) si scrive unicamente da /completa, che richiede
        # il segreto ed è chiamato solo dal webhook del pagamento. Così la via
        # costosa è irraggiungibile per costruzione, e non dipende dal fatto che
        # il codice del sito ricordi di chiedere l'assaggio. Tetto e sforzo:
        # None, cioè quelli del secret.
        _prenota("assaggio", rif=job_id)
        genera_guida.spawn(brief, job_id, None, True, None)
        return {"job_id": job_id}

    @api.post("/jobs/{job_id}/completa")
    def completa(job_id: str, request: Request, payload: dict | None = None):
        """Completa un libro già iniziato: scrive i capitoli che mancano.

        Va chiamato SOLO dalla porta, dopo un pagamento verificato (il segreto
        lo garantisce). Riprende lo stesso job: i capitoli già consegnati non si
        rigenerano, quindi l'assaggio già scritto non si ripaga.

        Il brief è quello salvato accanto al job. L'UNICA eccezione è il campo
        opzionale `brief` nel corpo: la scheda corretta dal viaggiatore quando
        l'autore gli ha chiesto conto di un volo, di una data o di chi lascia il
        gruppo. Arriva dal sito, che l'ha già legata al job e all'email
        verificata, e passa comunque dalla porta col segreto.

        Cosa cambia e cosa no: la scheda corretta vale per i capitoli ANCORA DA
        SCRIVERE. L'outline resta congelato e i capitoli già consegnati non si
        toccano — è la promessa fatta al lettore ("le prime pagine restano come
        sono"). Una correzione non ridisegna il libro: lo scrive giusto da qui
        in avanti.
        """
        _controlla_porta(request)
        output_volume.reload()
        d = _job_dir(job_id)
        if os.path.exists(os.path.join(d, "guida.md")):
            return {"ok": True, "gia_completo": True}
        brief = _leggi_json(os.path.join(d, "brief.json"))
        if not brief:
            raise HTTPException(status_code=404, detail="Lavoro non trovato.")

        corretto = payload.get("brief") if isinstance(payload, dict) else None
        brief_aggiornato = False
        if isinstance(corretto, dict) and corretto:
            corretto = dict(corretto)
            corretto["brief_id"] = job_id
            # Validare qui e non nel container: se la scheda corretta è rotta il
            # sito deve saperlo subito con un 400, non scoprirlo mezz'ora dopo
            # da un job che muore.
            try:
                from schema.brief import Brief

                verificato = Brief.model_validate(corretto)
            except Exception as exc:
                raise HTTPException(
                    status_code=400, detail=f"Scheda corretta non valida: {exc}"
                )
            # Lo schema ha un default per quasi ogni campo: una scheda svuotata
            # per sbaglio lo supererebbe, e i capitoli restanti parlerebbero di
            # un viaggio senza luoghi. Un itinerario vuoto non è una correzione.
            if not verificato.tappe:
                raise HTTPException(
                    status_code=400,
                    detail="Scheda corretta senza tappe: il viaggio sparirebbe.",
                )
            # La scheda originale si conserva una volta sola: serve a capire, poi,
            # che cosa il viaggiatore ha corretto e perché.
            originale = os.path.join(d, "brief.originale.json")
            if not os.path.exists(originale):
                with open(originale, "w", encoding="utf-8") as f:
                    json.dump(brief, f, ensure_ascii=False)
            with open(os.path.join(d, "brief.json"), "w", encoding="utf-8") as f:
                json.dump(corretto, f, ensure_ascii=False)
            # Gli avvisi di coerenza si riferivano alla scheda vecchia: buttarli
            # fa sì che il controllo giri di nuovo sulla scheda corretta, per
            # pochi millesimi, invece di lasciare in giro allarmi già risolti.
            try:
                os.remove(os.path.join(d, "coerenza.json"))
            except FileNotFoundError:
                pass
            brief = corretto
            brief_aggiornato = True
            print(f"Job {job_id}: scheda corretta dal viaggiatore, adottata.")

        # Prenota PRIMA di toccare il lavoro: se il tetto del giorno è pieno il
        # libro non parte, il sito riceve 429 e segna l'ordine «da_riprovare».
        from src.spesa import stima_libro

        indice = _leggi_json(os.path.join(d, "outline.json"))
        _prenota("libro", stima_libro(len(indice) if isinstance(indice, list) else None), rif=job_id)

        # Segna che il completamento è stato autorizzato: da qui la fase torna
        # 'in_corso' anche se l'anteprima è già sul disco.
        with open(os.path.join(d, "completamento.json"), "w", encoding="utf-8") as f:
            json.dump({"ts": datetime.now(timezone.utc).isoformat()}, f)
        output_volume.commit()
        genera_guida.spawn(brief, job_id, None, False)
        return {
            "ok": True,
            "gia_completo": False,
            "brief_aggiornato": brief_aggiornato,
        }

    @api.post("/jobs/{job_id}/mappe")
    def aggiungi_mappe(job_id: str, request: Request, payload: dict | None = None):
        """Aggiunge le mappe a un libro già finito (dietro la porta).

        Solo per libri completi: su un libro che si sta ancora scrivendo le
        mappe le prepara il motore da sé, alla fine. Con {"rifai": true} rifà
        anche quelle che ci sono già; con {"solo": [4, "viaggio", "copertina"]} solo quelle.
        """
        import re

        _controlla_porta(request)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job_id):
            raise HTTPException(status_code=404, detail="Lavoro non trovato.")
        output_volume.reload()
        d = _job_dir(job_id)
        if not os.path.exists(os.path.join(d, "guida.md")):
            raise HTTPException(status_code=409, detail="Il libro non è ancora finito.")
        rifai = bool(isinstance(payload, dict) and payload.get("rifai"))
        solo = payload.get("solo") if isinstance(payload, dict) else None
        _prenota("mappe", rif=job_id)
        chiamata = genera_mappe.spawn(job_id, rifai, solo if isinstance(solo, list) else None)
        return {"ok": True, "chiamata": chiamata.object_id}

    @api.get("/jobs/{job_id}")
    def job_status(job_id: str):
        """Stato e avanzamento del job, letti dagli artefatti sulla Volume."""
        output_volume.reload()
        d = _job_dir(job_id)
        stato = _leggi_json(os.path.join(d, "stato.json"))
        if stato is None:
            # Nessuno stato ancora scritto: job in coda o appena partito.
            return {"job_id": job_id, "fase": "in_coda", "capitoli": [], "totali": {}}

        # Titoli veri dall'outline congelato. Senza questi il sito non ha modo
        # di sapere come si chiama un capitolo e finisce per inventarli dalle
        # tappe del brief — che sono un'altra cosa e in un altro ordine.
        outline = _leggi_json(os.path.join(d, "outline.json")) or []
        titoli = {
            int(v.get("numero")): (v.get("titolo_provvisorio"), v.get("tipo"))
            for v in outline
            if isinstance(v, dict) and v.get("numero") is not None
        }

        caps_raw = stato.get("capitoli", {})
        capitoli = []
        for n, e in sorted(caps_raw.items(), key=lambda kv: int(kv[0])):
            numero = int(n)
            titolo, tipo = titoli.get(numero, (None, None))
            capitoli.append(
                {
                    "numero": numero,
                    "titolo": titolo,
                    "tipo": tipo,
                    "stato": e.get("stato"),
                    "costo_usd": e.get("costo"),
                    "punti_revisione": len(e.get("problemi_revisione") or []),
                }
            )
        consegnati = sum(1 for c in capitoli if c["stato"] in ("approvato", "da_rivedere"))
        costo = (
            sum((c["costo_usd"] or 0.0) for c in capitoli)
            + float(stato.get("costo_outline") or 0.0)
            + float(stato.get("costo_coerenza") or 0.0)
        )

        completa = os.path.exists(os.path.join(d, "guida.md")) and libro_sbloccato(d)
        arresto = None
        arresto_path = os.path.join(d, "ARRESTO.txt")
        if os.path.exists(arresto_path):
            with open(arresto_path, encoding="utf-8") as f:
                arresto = f.read()

        # Rilevamento dei guasti: un crash lascia ERRORE.txt; un kill duro non
        # lascia nulla, ma il battito smette di aggiornarsi. In entrambi i casi
        # la fase diventa 'interrotta' con un messaggio comprensibile, così la
        # UI non resta a girare a vuoto per ore.
        errore = os.path.exists(os.path.join(d, "ERRORE.txt"))
        anteprima_pronta = os.path.exists(os.path.join(d, "anteprima.md"))
        # Completamento autorizzato dal pagamento: il libro intero è in scrittura.
        completamento = os.path.exists(os.path.join(d, "completamento.json"))

        # Lo stallo NON va calcolato su un assaggio in attesa di pagamento: lì il
        # silenzio è normale (il motore ha finito il suo compito), e senza questa
        # guardia dopo 25 minuti l'assaggio si trasformerebbe in "interrotta".
        stallo = False
        if (
            not completa
            and arresto is None
            and not errore
            and not (anteprima_pronta and not completamento)
        ):
            ultimo = None
            ts = (_leggi_json(os.path.join(d, "battito.json")) or {}).get("ts")
            if ts:
                try:
                    ultimo = datetime.fromisoformat(ts)
                except ValueError:
                    ultimo = None
            if ultimo is None:
                # Job avviati prima del battito: vale l'ultimo aggiornamento di stato.
                p_stato = os.path.join(d, "stato.json")
                if os.path.exists(p_stato):
                    ultimo = datetime.fromtimestamp(os.path.getmtime(p_stato), timezone.utc)
            if ultimo is not None:
                stallo = (datetime.now(timezone.utc) - ultimo).total_seconds() > 25 * 60

        if completa:
            fase = "completa"
        elif anteprima_pronta and not completamento and arresto is None and not errore:
            # Fermata voluta: l'assaggio è leggibile, il resto si sblocca pagando.
            fase = "anteprima"
        elif arresto is not None:
            fase = "interrotta"
        elif errore or stallo:
            fase = "interrotta"
            arresto = (
                "La scrittura si è fermata per un problema tecnico, non per "
                "qualcosa che avete fatto voi. I capitoli già pronti restano "
                "disponibili: potete riprovare più tardi."
            )
        else:
            fase = "in_corso"

        # Quanto aspettare prima di richiedere questo stato. Un capitolo si
        # scrive in dieci-venti minuti: chiedere ogni cinque secondi non mostra
        # nulla di nuovo, tiene sveglio un container e consuma il credito Modal
        # più della scrittura stessa. Zero significa: hai finito, smetti.
        attesa = {
            "in_coda": 5,
            "in_corso": 20,
            "anteprima": 0,
            "completa": 0,
            "interrotta": 0,
        }.get(fase, 20)

        risposta = {
            "job_id": job_id,
            "fase": fase,
            # Il client deve rispettare questo intervallo (secondi) prima della
            # prossima chiamata; 0 = stato finale, non richiamare più.
            "attesa_s": attesa,
            "capitoli": capitoli,
            "totali": {
                "consegnati": consegnati,
                "totale": len(capitoli),
                "da_rivedere": sum(1 for c in capitoli if c["stato"] == "da_rivedere"),
            },
            # Dimensione del libro finito e prezzo per sbloccarlo: noti già
            # dall'outline, quindi disponibili fin dall'assaggio (per il paywall).
            "libro": {
                "capitoli": len(capitoli),
                "prezzo_eur": prezzo_eur(len(capitoli)),
            },
        }
        # Avvisi sul brief (contraddizioni interne, residui di un altro viaggio).
        # Vanno mostrati sulla pagina dell'assaggio, dove si decide se pagare:
        # è lì che serve poter dire "abbiamo notato che...", non dopo.
        coerenza = _leggi_json(os.path.join(d, "coerenza.json")) or {}
        avvisi = [
            {
                "campo": a.get("campo"),
                "gravita": a.get("gravita"),
                "problema": a.get("problema"),
                "domanda": a.get("domanda"),
            }
            for a in (coerenza.get("avvisi") or [])
            if isinstance(a, dict)
        ]
        if avvisi:
            risposta["avvisi_brief"] = avvisi

        if completa:
            risposta["download"] = {
                "guida": f"/jobs/{job_id}/guida.md",
                "da_rivedere": f"/jobs/{job_id}/da_rivedere.md",
            }
        elif fase == "interrotta" and os.path.exists(os.path.join(d, "parziale.md")):
            # Interrotta ma con capitoli scritti: il lettore deve poterli leggere,
            # non trovare un pulsante che porta a un 404.
            risposta["download"] = {
                "parziale": f"/jobs/{job_id}/parziale.md",
                "da_rivedere": f"/jobs/{job_id}/da_rivedere.md",
            }
        elif anteprima_pronta:
            risposta["download"] = {"anteprima": f"/jobs/{job_id}/anteprima.md"}
        if arresto is not None:
            risposta["arresto"] = arresto
        return risposta

    def _servi_file(job_id: str, nome: str) -> PlainTextResponse:
        output_volume.reload()
        path = os.path.join(_job_dir(job_id), nome)
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail=f"{nome} non ancora disponibile.")
        with open(path, encoding="utf-8") as f:
            return PlainTextResponse(f.read(), media_type="text/markdown; charset=utf-8")

    @api.get("/jobs/{job_id}/anteprima.md")
    def scarica_anteprima(job_id: str):
        return _servi_file(job_id, "anteprima.md")

    # ------------------------------------------------------ libro stampato

    def _job_valido(job_id: str) -> None:
        import re

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", job_id or ""):
            raise HTTPException(status_code=404, detail="Lavoro non trovato.")

    def _brief_del_job(job_id: str):
        from schema.brief import Brief

        b = _leggi_json(os.path.join(_job_dir(job_id), "brief.json"))
        if not b:
            raise HTTPException(status_code=404, detail="Lavoro non trovato.")
        b = dict(b)
        b["brief_id"] = job_id
        return Brief.model_validate(b)

    @api.post("/jobs/{job_id}/stampa/preventivo")
    def preventivo_stampa(job_id: str, request: Request, payload: dict):
        """Costo e date di consegna del libro stampato, per l'indirizzo del cliente.

        Dietro la porta: lo chiama il server del sito, che ci aggiunge il suo
        prezzo e lo mostra. Per ogni modo di spedire dice la data più tarda
        prevista e se arriva prima della partenza (`in_tempo`). Solo per libri
        finiti: si stampa il libro intero, non l'assaggio.
        """
        _controlla_porta(request)
        _job_valido(job_id)
        output_volume.reload()
        d = _job_dir(job_id)
        libro_pdf = os.path.join(d, "libro.pdf")
        if not (os.path.exists(os.path.join(d, "guida.md")) and os.path.exists(libro_pdf)):
            raise HTTPException(status_code=409, detail="Il libro non è ancora finito.")
        from pathlib import Path

        from src import lulu
        from src.ordini_stampa import preventivo

        indirizzo = (payload or {}).get("indirizzo") or {}
        try:
            return preventivo(_brief_del_job(job_id), Path(libro_pdf), indirizzo,
                              ambiente=(payload or {}).get("ambiente") or "sandbox")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except lulu.ErroreLulu as exc:
            print(f"Preventivo {job_id}: {exc}", file=sys.stderr)
            raise HTTPException(status_code=502, detail="Lulu non ha risposto al preventivo.")
        except RuntimeError as exc:  # chiavi dell'ambiente mancanti: lo si dice com'è
            raise HTTPException(status_code=503, detail=str(exc))

    @api.post("/jobs/{job_id}/stampa")
    def ordina_stampa_endpoint(job_id: str, request: Request, payload: dict):
        """Manda in stampa il libro. SOLO dal webhook di Stripe, dopo il pagamento.

        Corpo: {ordine_id, indirizzo, livello, email_contatto?, ambiente?}. Lo
        stesso ordine_id due volte non stampa due copie: il webhook di Stripe può
        arrivare più di una volta. `ambiente`: 'sandbox' (il default, per i
        pagamenti di prova: nessuna copia, nessun addebito) o 'produzione' (per
        i pagamenti veri). Senza, l'ordine resta finto: meglio un ordine vero
        da rifare che una stampa vera pagata con una carta di prova.
        """
        _controlla_porta(request)
        _job_valido(job_id)
        output_volume.reload()
        if not os.path.exists(os.path.join(_job_dir(job_id), "guida.md")):
            raise HTTPException(status_code=409, detail="Il libro non è ancora finito.")
        richiesta = {k: (payload or {}).get(k)
                     for k in ("ordine_id", "indirizzo", "livello", "email_contatto", "ambiente")}
        if not richiesta["ordine_id"] or not richiesta["livello"] or not isinstance(richiesta["indirizzo"], dict):
            raise HTTPException(status_code=400, detail="Servono ordine_id, indirizzo e livello.")
        from src import lulu
        from src.ordini_stampa import leggi_ordine

        try:
            richiesta["ambiente"] = lulu.ambiente_valido(richiesta["ambiente"] or "sandbox")
            lulu.indirizzo_pulito(richiesta["indirizzo"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        # Quello che farebbe fallire l'ordine dopo, in silenzio, nel container
        # di stampa: lo si dice adesso, a chi ha premuto il pulsante.
        try:
            lulu._chiavi(richiesta["ambiente"])
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        from src import config as cfg

        if not (richiesta.get("email_contatto") or cfg.STAMPA_EMAIL or "").strip():
            raise HTTPException(status_code=503, detail=(
                "Manca l'email a cui Lulu scrive se un ordine ha un problema: "
                "GUIDE_STAMPA_EMAIL nel secret lulu-secret."))
        gia = leggi_ordine(job_id) or {}
        if gia.get("ordine_id") == richiesta["ordine_id"]:
            return {"ok": True, "gia_ordinato": True}
        if richiesta["ambiente"] == "produzione":  # la prova su sandbox non costa niente
            _prenota("stampa", rif=job_id)
        base = str(request.base_url)
        if base.startswith("http://"):
            base = "https://" + base[len("http://"):]  # dietro il proxy di Modal arriva http
        chiamata = ordina_stampa.spawn(job_id, richiesta, base)
        return {"ok": True, "gia_ordinato": False, "chiamata": chiamata.object_id}

    @api.post("/jobs/{job_id}/stampa/anteprima")
    def rifai_pdf(job_id: str, request: Request):
        """«Rifai i PDF» della pagina admin: parte in background, l'esito si legge col GET."""
        _controlla_porta(request)
        _job_valido(job_id)
        output_volume.reload()
        if not os.path.exists(os.path.join(_job_dir(job_id), "guida.md")):
            raise HTTPException(status_code=409, detail="Il libro non è ancora finito.")
        _prenota("pdf", rif=job_id)
        chiamata = anteprima_stampa.spawn(job_id)
        return {"ok": True, "chiamata": chiamata.object_id}

    @api.get("/jobs/{job_id}/stampa/anteprima")
    def leggi_pdf_rifatti(job_id: str, request: Request):
        """L'ultima anteprima: quando, pagine, dorso, controllo, e i link firmati ai due file.

        Solo per la pagina admin, dal server del sito: chiede la porta anche
        quando le letture sono aperte, perché dà i link ai file di stampa."""
        import time

        from src.ordini_stampa import leggi_anteprima

        _controlla_porta(request)
        _job_valido(job_id)
        output_volume.reload()
        dati = leggi_anteprima(job_id)
        if not dati:
            return {"anteprima": None}
        base = str(request.base_url).rstrip("/")
        if base.startswith("http://"):
            base = "https://" + base[len("http://"):]  # dietro il proxy di Modal arriva http
        scade = int(time.time()) + 24 * 3600
        dati["link"] = {
            chiave: f"{base}/stampa-file/{job_id}/{nome}?scade={scade}&firma={_firma_file(job_id, nome, scade)}"
            for chiave, nome in (dati.get("file") or {}).items()
        }
        return {"anteprima": dati}

    @api.get("/jobs/{job_id}/stampa")
    def stato_stampa(job_id: str):
        """Lo stato dell'ordine di stampa e il tracking. Niente indirizzo."""
        _job_valido(job_id)
        output_volume.reload()
        from src.ordini_stampa import leggi_ordine, ordine_pubblico

        return ordine_pubblico(leggi_ordine(job_id))

    @api.get("/stampa-file/{job_id}/{nome}")
    def file_stampa(job_id: str, nome: str, scade: int = 0, firma: str = ""):
        """Interno e copertina per Lulu, solo con un link firmato e non scaduto."""
        import hmac
        import time

        from fastapi.responses import FileResponse

        _job_valido(job_id)
        if nome not in FILE_DI_STAMPA or scade < time.time():
            raise HTTPException(status_code=404, detail="File non trovato.")
        try:
            attesa = _firma_file(job_id, nome, scade)
        except RuntimeError as exc:
            print(f"stampa-file: {exc}", file=sys.stderr)
            raise HTTPException(status_code=404, detail="File non trovato.")
        if not hmac.compare_digest(attesa, firma or ""):
            raise HTTPException(status_code=404, detail="File non trovato.")
        output_volume.reload()
        path = os.path.join(_job_dir(job_id), "stampa", nome)
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="File non trovato.")
        return FileResponse(path, media_type="application/pdf", filename=nome)

    @api.post("/lulu/webhook")
    async def webhook_lulu(request: Request):
        """Gli stati dell'ordine da Lulu, firmati: solo chi ha il nostro segreto li manda."""
        from src import lulu
        from src.ordini_stampa import aggiorna_da_lulu

        corpo = await request.body()
        if not lulu.firma_valida(corpo, request.headers.get("Lulu-HMAC-SHA256", "")):
            print("webhook Lulu: firma non valida", file=sys.stderr)
            raise HTTPException(status_code=401, detail="Firma non valida.")
        try:
            evento = json.loads(corpo)
        except ValueError:
            raise HTTPException(status_code=400, detail="Corpo non leggibile.")
        if evento.get("topic") != "PRINT_JOB_STATUS_CHANGED":
            return {"ok": True, "ignorato": evento.get("topic")}
        output_volume.reload()
        esito = aggiorna_da_lulu(evento.get("data") or {})
        if esito:
            output_volume.commit()
            job_id, ordine = esito
            nome = ordine["lulu"]["stato"]
            print(f"Stampa {job_id}: Lulu dice {nome}.")
            # Lulu scrive solo a noi, mai al cliente: «spedito» (con il link per
            # seguire il pacco) e i problemi li deve raccontare il sito. Una
            # volta sola per stato: Lulu può ripetere lo stesso aggiornamento.
            fase = {"SHIPPED": "stampa-spedita", "REJECTED": "stampa-problema",
                    "CANCELED": "stampa-problema"}.get(nome)
            volte = sum(1 for s in ordine.get("stati") or [] if s.get("nome") == nome)
            if fase and volte == 1:
                from starlette.concurrency import run_in_threadpool

                await run_in_threadpool(_avvisa_sito, job_id, fase, {
                    "ordine_id": ordine.get("ordine_id"),
                    "ambiente": ordine["lulu"].get("ambiente"),
                })
        return {"ok": True}

    @api.get("/jobs/{job_id}/libro.pdf")
    def scarica_pdf(job_id: str):
        """Il libro impaginato: A5, testatine, capolettera, box, segnalibri.

        Se il PDF non è ancora stato prodotto (libri finiti prima che esistesse,
        o impaginazione fallita in coda alla scrittura) lo si compone qui, in
        una cartella temporanea: la Volume può essere in mano a una scrittura in
        corso e scaricare un libro non deve mai disturbarla.
        """
        from fastapi.responses import FileResponse

        output_volume.reload()
        d = _job_dir(job_id)
        if not libro_sbloccato(d):
            raise HTTPException(status_code=404, detail="Il libro intero si sblocca col pagamento.")

        # Il nome del file è il titolo del libro: nella cartella Download deve
        # comparire «Il Giappone in quattro (poi in due).pdf», non il nome della
        # ditta che l'ha stampato.
        def _nome(fallback: str = "Il vostro libro.pdf") -> str:
            try:
                from src.pdf import nome_file, titolo_libro

                libro_json = _leggi_json(os.path.join(d, "libro.json"))
                if libro_json:
                    from schema.brief import Brief

                    b = dict(_leggi_json(os.path.join(d, "brief.json")) or {})
                    b["brief_id"] = job_id
                    return nome_file(titolo_libro(Brief.model_validate(b), libro_json))
            except Exception:
                pass
            return fallback

        path = os.path.join(d, "libro.pdf")
        if os.path.exists(path):
            return FileResponse(path, media_type="application/pdf", filename=_nome())

        brief_dict = _leggi_json(os.path.join(d, "brief.json"))
        stato = _leggi_json(os.path.join(d, "stato.json"))
        if not brief_dict or not stato:
            raise HTTPException(status_code=404, detail="Nessun libro da impaginare.")
        try:
            import tempfile
            from pathlib import Path

            from schema.brief import Brief
            from src.guide_runner import costruisci_libro
            from src.outline import carica_outline
            from src.pdf import scrivi_pdf

            brief_dict = dict(brief_dict)
            brief_dict["brief_id"] = job_id
            brief = Brief.model_validate(brief_dict)
            assignments = carica_outline(brief)
            if not assignments:
                raise HTTPException(status_code=404, detail="Nessun libro da impaginare.")
            libro = costruisci_libro(brief, assignments, stato)
            if not libro["capitoli"]:
                raise HTTPException(status_code=404, detail="Nessun libro da impaginare.")
            from src.pdf import nome_file, titolo_libro

            temporaneo = os.path.join(tempfile.mkdtemp(), "libro.pdf")
            scrivi_pdf(brief, libro, Path(temporaneo))
            return FileResponse(
                temporaneo,
                media_type="application/pdf",
                filename=nome_file(titolo_libro(brief, libro)),
            )
        except HTTPException:
            raise
        except Exception as exc:
            print(f"Job {job_id}: impaginazione non riuscita: {exc}", file=sys.stderr)
            raise HTTPException(status_code=404, detail="Nessun libro da impaginare.")

    @api.get("/jobs/{job_id}/libro.json")
    def scarica_libro(job_id: str):
        """Il libro con la sua struttura: capitoli, sezioni, corpo in markdown.

        Da preferire sempre a guida.md per mostrare il libro: quel file e'
        prosa, e ricavarne l'indice contando i cancelletti mescola i capitoli
        con le loro sezioni.
        """
        output_volume.reload()
        d = _job_dir(job_id)
        path = os.path.join(d, "libro.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)

        # Il file non c'è: lo si ricostruisce dai capitoli, che ci sono. Vale per
        # i libri finiti prima che questo formato esistesse — sarebbero rimasti
        # illeggibili per sempre, con la pagina che dice "il libro non è ancora
        # pronto" davanti a tredici capitoli scritti e pagati. Si costruisce in
        # memoria e non si scrive: la Volume può essere in mano a una scrittura
        # in corso, e leggere un libro non deve mai disturbarla.
        brief_dict = _leggi_json(os.path.join(d, "brief.json"))
        stato = _leggi_json(os.path.join(d, "stato.json"))
        if not brief_dict or not stato:
            raise HTTPException(status_code=404, detail="Nessun libro da leggere.")
        try:
            from schema.brief import Brief
            from src.guide_runner import costruisci_libro
            from src.outline import carica_outline

            brief_dict = dict(brief_dict)
            brief_dict["brief_id"] = job_id
            brief = Brief.model_validate(brief_dict)
            assignments = carica_outline(brief)
            if not assignments:
                raise HTTPException(status_code=404, detail="Nessun libro da leggere.")
            return costruisci_libro(brief, assignments, stato)
        except HTTPException:
            raise
        except Exception as exc:
            print(f"Job {job_id}: libro.json non ricostruibile: {exc}", file=sys.stderr)
            raise HTTPException(status_code=404, detail="Nessun libro da leggere.")

    @api.get("/jobs/{job_id}/parziale.md")
    def scarica_parziale(job_id: str):
        return _servi_file(job_id, "parziale.md")

    @api.get("/jobs/{job_id}/guida.md")
    def scarica_guida(job_id: str):
        output_volume.reload()
        if not libro_sbloccato(_job_dir(job_id)):
            raise HTTPException(status_code=404, detail="Il libro intero si sblocca col pagamento.")
        return _servi_file(job_id, "guida.md")

    @api.get("/jobs/{job_id}/da_rivedere.md")
    def scarica_da_rivedere(job_id: str):
        return _servi_file(job_id, "da_rivedere.md")

    return api
