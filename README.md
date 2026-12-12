# TravelGuide

Motore di generazione di guide di viaggio personalizzate: da un *brief* (chi
viaggia, tappe, date, mezzo, passioni) produce una guida-libro di più capitoli,
verificata con ricerca web, con critica, gate strutturale, misura dei costi,
ripresa dallo stato e lista di revisione.

## Struttura

- `engine/` — il motore Python (nessuna dipendenza da un host).
  - `schema/brief.py` — contratto dati del brief (Pydantic).
  - `src/` — pipeline: `outline` → `guide_runner` (orchestrazione) → per capitolo
    `run_chapter` (genera → critica → eventuale fixer → gate) con `chapter_runner`,
    `fix_chapter`, `costs`, `assets`, `qa_report`.
  - `prompts/` — system prompt e style guide.
  - `fixtures/` — brief di esempio (es. `grecia.json`).
- `modal_app.py` — wrapper che espone il motore come servizio su [Modal](https://modal.com).

## Uso da riga di comando (sviluppo)

```bash
cd engine
pip install -r requirements.txt
export GUIDE_ENGINE_KEY=sk-ant-...        # chiave Anthropic usata dal motore
python -m src.guide_runner fixtures/grecia.json
python -m src.qa_report   fixtures/grecia.json
```

Gli artefatti finiscono in `engine/output/{brief_id}/` (`guida.md`,
`da_rivedere.md`, `stato.json`, `costi_guida.json`). La cartella di output è
configurabile con la variabile d'ambiente `GUIDE_OUTPUT_ROOT` (usata dal deploy
Modal per puntare a una Volume durevole).

Il loop di correzione (`fixer` + secondo critico) è **acceso per default**;
si spegne senza ridiployare con `GUIDE_FIXER=0` (vedi `fixer_attivo()` in
`engine/src/config.py`). I capitoli con alert non risolti dopo la correzione
vengono comunque consegnati e marcati `da_rivedere`, e la lista dei problemi
finisce in `da_rivedere.md`.

## Deploy su Modal

Il motore è una pipeline lunga (15–20 minuti a capitolo, quindi ore per un
libro intero): gira come funzione Modal, non dentro una richiesta HTTP.
`modal_app.py` espone un'app FastAPI che avvia il job (`spawn`) e ne riporta
l'avanzamento leggendo lo stato da una Volume durevole.

Il deploy si fa da Google Cloud Shell, solo da `main` (da Claude Code il proxy
blocca Modal):

```bash
cd ~/Travelguide && git checkout main && git pull && modal deploy modal_app.py
```

I secret (`anthropic-secret`, `lulu-secret`, …) e i loro nomi sono in
**CHIAVI.md**. Dopo il deploy, `GET /health` deve dire `{"porta":"attiva"}`.

Contratto essenziale (l'elenco completo è in **STATO.md**). Tutto chiede
l'header `X-Gate-Secret`:

- `POST /generate`: body il brief (JSON conforme a `schema/brief.py`); scrive
  solo l'assaggio. Ritorna `{"job_id": "..."}`.
- `POST /jobs/{job_id}/completa`: il libro intero, dopo il pagamento.
- `GET /jobs/{job_id}`: `fase` (`in_coda` | `in_corso` | `anteprima` |
  `completa` | `interrotta`), avanzamento per capitolo, battito, totali e, a
  fine, i link di download.
- `GET /jobs/{job_id}/libro.pdf`, `/guida.md`, `/da_rivedere.md`: il libro.

Nota costi: il credito Modal copre solo il calcolo del container; il costo delle
generazioni è sulla chiave Anthropic, separato (tetto di 40 $ a libro,
`GUIDE_MAX_COSTO_USD`, e di 100 $ al giorno per tutto il motore,
`GUIDE_TETTO_GIORNO_USD`: oltre, le porte che spendono rispondono 429).
