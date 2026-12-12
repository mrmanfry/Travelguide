# Stato del progetto — handoff

Aggiornato all'11 dicembre 2026. Leggilo per riprendere il lavoro in una
sessione nuova. La documentazione completa sta su Notion, nella pagina
«StradaLeggendo — Documentazione» (dieci sezioni, più i database «Nodi aperti»
e «Decisioni»). Qui c'è il riassunto per partire.

## Cos'è
**Strada Leggendo** (stradaleggendo.com) fa libri di viaggio personalizzati.
Il cliente racconta il viaggio in un'intervista, riceve gratis un assaggio,
paga e riceve il libro intero in PDF. Può anche ordinare la copia stampata,
che stampa e spedisce Lulu.

## Dove sta il codice
- **`main` è il codice vivo** e i deploy partono solo da lì. Si lavora su un
  branch e si fonde in `main` con una PR (PR #1–#5 fuse).
- `engine/`: il motore in Python, indipendente dall'host (vedi `README.md`).
  `engine/stampa/` impagina il PDF con WeasyPrint e fa copertine e icone.
- `modal_app.py`: il motore esposto come servizio su Modal.
- `design/`: bozze HTML delle schermate. `marketing/`: materiali.
- **Il sito non è in questo repo.** Sta su Lovable, progetto
  `4a6b4fed-5e13-4cf0-ab64-4fddcd1d32a2`. La libreria grafica (design system
  «StradaLeggendo») è il progetto Lovable `eb835540-287e-445d-b51a-67a324015071`.

## Architettura in breve
| Pezzo | Dove | Cosa fa |
|---|---|---|
| Sito | Lovable (TanStack Start + Supabase) | Accesso con codice via email, intervista, lettura dei documenti caricati (Gemini 3.8 Flash via Lovable AI), Turnstile, limiti anti-abuso, pagamento Stripe, email, pagine del libro, admin |
| Motore | Modal, app `travelguide`, volume `travelguide-output` | Intervista, assaggio, libro intero, PDF, mappe, copertine, stampa Lulu |
| Modelli | API Anthropic | Scrittura, critico, correttore, intervista, coerenza. La chiave sta solo nel secret Modal |
| Stampa | Lulu | Preventivo, stampa, spedizione. Le chiavi stanno solo nel secret Modal `lulu-secret` |
| Mappe | OpenStreetMap | Le mappe delle tappe nel libro |

Indirizzo del motore: `https://filippomanfroni--travelguide-web.modal.run`.

**Endpoint del motore**
- `GET /health`.
- `POST /intervista`, `POST /coerenza`: i turni dell'intervista e il controllo
  del brief.
- `POST /generate`: solo l'assaggio. Ignora i campi `_tetto_usd`, `_effort` e
  `_anteprima` del body e usa sempre i valori del secret.
- `POST /jobs/{id}/completa`: il libro intero. Il sito lo chiama solo dopo il
  webhook Stripe con firma verificata.
- `GET /jobs/{id}`: fase, avanzamento per capitolo, battito, prezzo.
- `POST /jobs/{id}/link`, `GET /jobs/{id}/libro.pdf`, `libro.json`,
  `anteprima.md`, `guida.md`, `parziale.md`, `da_rivedere.md`: i file del libro.
- `POST /jobs/{id}/mappe`.
- `POST /jobs/{id}/stampa/preventivo`, `POST /jobs/{id}/stampa`,
  `/jobs/{id}/stampa/anteprima`, `GET /jobs/{id}/stampa`: la stampa Lulu.
- `POST /prova-avviso`: prova degli avvisi al sito.

**La porta.** Tutto chiede l'header `X-Gate-Secret`, che ha solo il sito.
Le letture sotto `/jobs/{id}`, a qualunque profondità, sono chiuse da
`GATE_LETTURE=1`; l'anteprima di stampa chiede il segreto sempre. Fanno
eccezione `/health`, i file di stampa per Lulu (`/stampa-file/…`, solo con link
firmato e non scaduto) e `POST /lulu/webhook` (solo con la firma HMAC di Lulu).
Un ID di lavoro fuori formato (`[A-Za-z0-9_-]`, fino a 80 caratteri) riceve 404
prima di arrivare alle rotte. `/docs`, `/redoc` e `/openapi.json` sono spenti.

## Cosa funziona (provato con libri veri)
- **Il percorso intero:** intervista → assaggio → paywall → Stripe → libro
  intero → email «libro pronto» → PDF scaricabile.
- **Tempi reali:** 15–20 minuti a capitolo. Un libro di 5 capitoli ha richiesto
  1 h 36 min, uno di 6 capitoli 34 min. Il sito ora promette «fra X e Y ore» in
  base ai capitoli (`stimaScrittura`, da pubblicare).
- **Il battito:** durante la scrittura il motore aggiorna `battito.json` ogni
  5 minuti. Il sito segna «interrotta» dopo 25 minuti di silenzio.
- **PDF:** WeasyPrint, testo in Garamond 11,5 con interlinea 1,5, tre colori
  d'accento (terracotta, blu-ardesia, bronzo).
- **Copertina pop:** titolo in Archivo Black, fondo da una tavolozza chiusa,
  un'icona del viaggio. Se l'icona non c'è, la disegna il modello al volo.
- **Mappe** delle tappe da OpenStreetMap.
- **Stampa Lulu:** preventivo, ordine e stato dell'ordine via webhook. Per ora
  solo per l'admin (`STAMPA_PER_TUTTI` spento). Il primo ordine vero,
  n. 3260693, è in arrivo.

## Decisioni prese
- **Prezzo per capitoli:** 19 € fino a 7, 29 € fino a 12, 39 € fino a 18, 49 €
  oltre (`prezzo_eur` in `modal_app.py`, uguale nel sito e in Stripe).
- **Correttore acceso** per default (`GUIDE_FIXER=0` lo spegne): ogni capitolo
  passa da critico e correttore prima del successivo. Quello che resta si
  consegna comunque e va in `da_rivedere.md`. **Nessuna revisione umana** prima
  della consegna.
- **Assaggio = sola introduzione** (`ANTEPRIMA_FINO_A_TAPPA=False`, circa
  0,5 $). Fino al primo capitolo-tappa costerebbe circa 4 $: da valutare quando
  gli incassi lo reggono. La fermata la conta il server, per posizione
  nell'indice, con un tetto di `ANTEPRIMA_MAX_CAPITOLI=3`: non dipende dal tipo
  di capitolo che decide il modello. Un assaggio non scrive mai `guida.md` né il
  PDF, e il motore serve il libro intero di un lavoro nato come assaggio solo
  dopo il pagamento (`completamento.json`).
- **Tetti del motore:** 40 $ per libro (`GUIDE_MAX_COSTO_USD`), 6 ore per libro
  (timeout di `genera_guida`) e **100 $ al giorno** per tutto il motore, libri
  pagati inclusi (`GUIDE_TETTO_GIORNO_USD`, dal 12 dicembre 2026). Il tetto del
  giorno conta stime prudenti prenotate prima di partire, in `_spesa/` sul
  volume; oltre, la porta risponde 429 e un libro pagato resta `da_riprovare`
  sul sito, da rilanciare a mano.
- **Limiti anti-abuso nel sito:** 10 €/giorno, 40 turni di intervista e
  2 assaggi per email, Turnstile (`gate.functions.ts`). Il motore si fida di chi
  ha il segreto; se il segreto esce, il freno è il tetto del giorno.
- **`GATE_SECRET` generato** con `openssl rand -hex 32`, mai scelto a mano:
  procedura di cambio in `CHIAVI.md`.
- **Lettura dei documenti con Gemini sul sito.** La chiave Anthropic resta solo
  su Modal.
- **Icone di copertina:**
  - il lettore alla cieca dice solo cosa vede; il critico sa qual è la meta;
  - niente bandiere né scritte aggiunte per far capire il paese;
  - nessun giro di rifinitura: si tiene la prima bozza che passa;
  - un monumento va in copertina solo se il luogo è una tappa del viaggio;
  - per le mete più richieste c'è una libreria curata, scelta a mano tra
    quattro varianti.

## Prossimi passi
1. **Partita IVA**, poi pagamenti veri su Stripe, prezzi IVA inclusa, ricevute,
   privacy policy e infine `STAMPA_PER_TUTTI=1`.
2. **Ricarica automatica del credito Anthropic** con un tetto mensile: l'8
   dicembre il credito è finito.
3. **Virata pop del sito:** il prompt 3 è lanciato. Poi si ripubblica il sito,
   e con lui vanno online la correzione del pagamento della stampa e la stima
   dei tempi. Va anche tolta la frase «N capitoli sono in rilettura».
4. **Campi della scheda nel sito** (origine, tipo di tappa, orari di arrivo e
   partenza): il motore è già pronto.
5. **Motore:** passare al sito colori e immagine della copertina, per le pagine
   del libro nel suo colore.
6. **Icone approvate nel repo:** quelle scelte con `approva_icone` stanno solo
   sul volume Modal; nel repo ci sono le prime quattro (taxi, Fuji, pastel de
   nata, Tour Eiffel).
7. **Foto vere del libro stampato** e controllo della copia Lulu 3260693.
8. **Misurare** revisioni e costo sul prossimo libro vero.

I nodi minori (CORS aperto, fascia di budget, pagina `/guida/$jobId`, nomi dei
progetti Lovable…) sono nel database «Nodi aperti» su Notion.

## Note operative
- **Deploy solo da Google Cloud Shell, solo da `main`.** Da Claude Code non si
  può: il proxy blocca `*.modal.com` e `*.modal.run`.
  ```
  cd ~/Travelguide && git checkout main && git pull && modal deploy modal_app.py
  ```
- **Dopo ogni deploy:** `curl .../health` deve dire `{"porta":"attiva"}`. Se dice
  `DISATTIVATA` manca `GATE_SECRET` e gli endpoint costosi sono aperti.
- **Cambiare un secret su Modal non basta:** i container caldi tengono il
  vecchio valore, serve un nuovo `modal deploy`.
- Il secret Anthropic su Modal si chiama `anthropic-secret` ed espone
  `ANTHROPIC_API_KEY`; il motore legge `GUIDE_ENGINE_KEY`, c'è un ponte.
- **Prove economiche:** `/generate` scrive solo l'assaggio (circa 0,5 $). Per un
  capitolo solo, senza toccare il libro:
  `modal run modal_app.py::prova_capitolo --job-id <id> --numero <n>`.
- **Prove del codice:** `cd engine && python3 -m pytest -q`. Girano anche su
  GitHub a ogni push (`.github/workflows/prove.yml`), senza segreti né rete.
- **Comandi utili** (`modal run modal_app.py::<nome>`):
  - `rifai_copertina --job-id <id>`: rifà la copertina e il PDF del cliente;
  - `prova_copertina --luogo "<meta>"`: prova una copertina;
  - `varianti_icone --mete a,b`, `foglio_varianti`, `approva_icone`: la
    libreria curata delle icone;
  - `collega_lulu`: prova le chiavi Lulu e registra il webhook.
- **Scaricare un file dal volume:**
  ```
  modal volume get --force travelguide-output /output/<percorso> ~/<file>
  cloudshell download ~/<file>
  ```

## Chiavi e segreti
Vedi **CHIAVI.md**: dove vive ogni valore (Anthropic, Modal, Lulu, Cloudflare,
Lovable, Stripe, Supabase) e gli errori tipici quando divergono. In chat non si
incolla mai nessuna chiave.
