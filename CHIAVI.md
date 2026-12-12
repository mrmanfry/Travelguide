# Mappa delle chiavi e dei segreti

Dove vive ogni valore, chi lo legge, e cosa non deve mai succedere.

## Regola d'oro
**`GATE_SECRET` su Modal e `GATE_SECRET` su Lovable devono essere lo stesso
identico valore.** È la causa numero uno dei guasti: se divergono, Modal risponde
403 e l'app dice "L'atelier è occupato".
Scrivi il segreto **una volta** in un posto tuo e copialo da lì in entrambi i
pannelli: non digitarlo due volte.

---

## 1. Anthropic
| Cosa | Valore | Dove va |
|---|---|---|
| API key (tua, con credito) | `sk-ant-...` | **Solo** nel secret Modal `anthropic-secret`, chiave `ANTHROPIC_API_KEY` |

Il motore legge `GUIDE_ENGINE_KEY`, ma `modal_app.py` fa da ponte e accetta anche
`ANTHROPIC_API_KEY`. Non deve stare **mai** nel frontend né su Lovable: è la
chiave che paga le generazioni.

### Rinnovare la chiave (scaduta, revocata, credito finito)
1. **Prima capire cosa è successo**, con la chiave in una variabile che non
   compare a schermo né nella cronologia:
   ```
   read -s -p "Chiave Anthropic: " CHIAVE; echo
   curl -s https://api.anthropic.com/v1/messages -H "x-api-key: $CHIAVE" \
     -H "anthropic-version: 2023-06-01" -H "content-type: application/json" \
     -d '{"model":"claude-haiku-4-5","max_tokens":10,"messages":[{"role":"user","content":"ciao"}]}' | head -c 300; echo
   unset CHIAVE
   ```
   `"type":"message"` = la chiave funziona · `credit balance is too low` = è il
   credito, la chiave va bene e non si cambia niente · `authentication_error` =
   chiave morta, se ne crea una nuova.
2. Nella dashboard Modal, secret `anthropic-secret`, si cambia **solo**
   `ANTHROPIC_API_KEY`.
   - ⚠️ **Non** usare `modal secret create anthropic-secret ... --force`: riscrive
     il secret intero e cancella `GATE_SECRET` e `SITO_BASE_URL`. La porta si
     spegne (endpoint costosi aperti a chiunque) e le email smettono di partire.
   - ⚠️ Se nel secret c'è **anche** `GUIDE_ENGINE_KEY`, vince lei: il ponte la legge
     per prima. Va aggiornata o tolta, altrimenti si cambia la chiave e il motore
     continua a usare quella vecchia.
3. `modal deploy modal_app.py` — i container caldi tengono il valore vecchio.
4. Verifica con `/health` (deve dire `attiva`) e con un turno di `/intervista`.
   **Non** con `/coerenza`: quel controllo è fatto per non far mai cadere la
   guida, ingoia gli errori e risponde `{"avvisi": []}` anche con la chiave
   morta. Sembra un successo e non lo è.
5. Revocare la chiave vecchia nella console Anthropic.

## 2. Modal
| Cosa | Dove | Note |
|---|---|---|
| Token CLI (Token ID + Token Secret) | solo sulla macchina da cui si fa il deploy (Cloud Shell) | serve a `modal token set`, non all'app |
| Secret `anthropic-secret` → `ANTHROPIC_API_KEY` | dashboard Modal | la chiave Anthropic |
| Secret `anthropic-secret` → `GATE_SECRET` | dashboard Modal | il segreto della porta |
| Secret `anthropic-secret` → `SITO_BASE_URL` | dashboard Modal | dove il motore bussa a ogni cambio di fase (per le email). Senza, le notifiche restano spente |
| Secret `anthropic-secret` → `GATE_LETTURE=1` | dashboard Modal | chiude anche le letture di un lavoro (`/jobs/{id}/...`) a chi non ha il segreto o un link firmato |
| `SITO_EVENTO_URL`, `SITO_EVENTO_APIKEY` | dashboard Modal, facoltativi | indirizzo degli avvisi diverso da `SITO_BASE_URL/api/public/motore-evento`, e chiave per un gateway davanti (es. Supabase) |
| `GUIDE_MAX_COSTO_USD`, `GUIDE_TETTO_GIORNO_USD`, `GUIDE_FIXER`, `GUIDE_MAPPE`, `GUIDE_COPERTINA_STILE`, `GUIDE_STAMPA_RICARICO_EUR`, `GUIDE_STAMPA_EMAIL`, `GUIDE_LULU_PRODOTTO` | dashboard Modal, facoltativi | interruttori, non segreti: i valori predefiniti sono nel codice (vedi la pagina «06 · Motore» su Notion) |

⚠️ **Modificare un secret non basta**: i container caldi tengono il vecchio
valore. Dopo ogni modifica serve `modal deploy modal_app.py`.

### Com'è fatto `GATE_SECRET`, e come si cambia
Apre tutto: chi lo ha chiama `/completa` per qualunque lavoro, firma i link ai
libri e ordina stampe su Lulu. Deve essere una stringa **generata**, mai una
password scelta a mano: i link firmati del motore sono un HMAC con questa
chiave, quindi una password debole si indovina offline, senza bussare.
Se all'avvio i log di Modal dicono `GATE_SECRET di soli N caratteri`, va cambiato.

Per cambiarlo, in un momento in cui nessun libro si sta scrivendo:
1. In Cloud Shell: `openssl rand -hex 32` (64 caratteri). Copialo **una volta**
   in un posto tuo; non incollarlo in chat.
2. Dashboard Modal → Secrets → `anthropic-secret` → modifica solo `GATE_SECRET`.
3. Lovable → progetto StradaLeggendo → Cloud → Secrets → `GATE_SECRET`, stesso valore.
4. `modal deploy modal_app.py`.
5. Verifica: un turno di intervista sul sito. Se risponde «L'atelier è occupato»,
   i due valori non coincidono.

I link firmati usciti col segreto vecchio smettono di funzionare: il sito li
rifirma da solo alla prossima apertura.

### Tetto di spesa del giorno (`GUIDE_TETTO_GIORNO_USD`)
Il motore non spende più di **100 $ al giorno** (UTC), libri pagati inclusi, chiunque
lo chiami: è il freno se `GATE_SECRET` esce. Ogni lavoro prenota una stima
prudente prima di partire (intervista 0,05 $, assaggio 1,5 $, libro 2 $ a capitolo
fra 10 e 40 $, copia stampata vera 30 $); oltre il tetto la porta risponde 429.
Un libro pagato che trova il tetto pieno non parte: il sito segna l'ordine
`da_riprovare` e va rilanciato a mano. Il registro è sul volume, in `_spesa/AAAA-MM-GG/`.
Per cambiarlo: `GUIDE_TETTO_GIORNO_USD` in `anthropic-secret` (0 lo spegne), poi deploy.
✅ **Verifica**: `curl .../health` deve rispondere `{"porta":"attiva"}`. Se dice
`DISATTIVATA`, `GATE_SECRET` non è arrivato e gli endpoint costosi sono aperti.

## 3. Cloudflare Turnstile
| Cosa | Dove va | Pubblico? |
|---|---|---|
| **Site key** (`0x4AAAAAAEmGQ5T6hgCmT_Ia`) | nel frontend Lovable | sì, può stare nel codice |
| **Secret key** | variabile server Lovable `TURNSTILE_SECRET_KEY` | no, mai nel frontend |

## 4. Lovable (variabili d'ambiente lato server)
La porta gira come *server function* dell'app (`src/lib/gate.functions.ts`),
quindi questi valori stanno nei segreti del **progetto Lovable**.

| Nome | Valore | Obbligatorio |
|---|---|---|
| `MOTORE_BASE_URL` | `https://filippomanfroni--travelguide-web.modal.run` | sì |
| `GATE_SECRET` | uguale a `GATE_SECRET` su Modal | sì |
| `TURNSTILE_SECRET_KEY` | Secret key di Cloudflare | sì |
| `SITO_BASE_URL` | indirizzo pubblico per i link nelle email e nel pagamento; se manca (o è un indirizzo d'anteprima) le email usano `https://stradaleggendo.com` | no |
| `STAMPA_PER_TUTTI` | `1` apre la copia stampata a tutti; spenta, è solo per la redazione | no |
| `EMAIL_AMMINISTRATORE` | dove arrivano gli avvisi interni (libro interrotto, stampa) | no |
| `PROMEMORIA_CRON_SECRET` | segreto del cron che manda i promemoria sugli assaggi | sì, per i promemoria |

I limiti contro gli abusi (10 € al giorno in tutto, 40 turni d'intervista e 2
assaggi per email al giorno, Turnstile) sono nel codice del sito
(`src/lib/gate.functions.ts`), non in variabili. Non c'è più una lista di email
esenti: `EMAIL_ILLIMITATE` non si legge più.

⚠️ Vanno impostate **sia per l'ambiente di sviluppo sia per quello pubblicato**:
se mancano solo in uno dei due, il sintomo è "Il servizio non è ancora
configurato del tutto" in quell'ambiente.
✅ **Diagnosi**: quando manca qualcosa, nei log del server compare
`configurazione mancante: NOME`.

## 5. Supabase
Gestito da Lovable (auth + database). URL e chiave anon stanno nel frontend
(sono pubbliche per progetto); la service role resta lato server. Non serve
toccarle a mano.

## 6. Stripe
Collegato tramite l'integrazione pagamenti di Lovable: le chiamate passano dal
gateway di Lovable e le chiavi le gestisce Lovable, non si toccano a mano.

| Nome (variabile server Lovable) | Cosa |
|---|---|
| `STRIPE_SANDBOX_API_KEY`, `STRIPE_LIVE_API_KEY` | chiavi di connessione, prova e vera |
| `PAYMENTS_SANDBOX_WEBHOOK_SECRET`, `PAYMENTS_LIVE_WEBHOOK_SECRET` | firma dei webhook, verificata in `src/lib/stripe.server.ts` |
| `LOVABLE_API_KEY` | chiave del gateway Lovable (anche email e AI) |

Il libro intero parte **solo** dal webhook Stripe con firma verificata, che
chiama `/jobs/{id}/completa` col segreto della porta. Un pagamento di prova
(sandbox) fa partire lavoro vero solo per un amministratore. I pagamenti veri
restano spenti finché non c'è la partita IVA.

## 7. Lulu (copia stampata)
Un secret Modal **a parte**, `lulu-secret`, letto solo dalle funzioni di
stampa (`anteprima_stampa`, `ordina_stampa`, `collega_lulu`) e dalla porta web. Non sta in
`anthropic-secret` per non doverlo riscrivere intero (vedi il ⚠️ su `--force`).

| Chiave (in `lulu-secret`) | Ambiente | Da dove |
|---|---|---|
| `LULU_CLIENT_KEY`, `LULU_CLIENT_SECRET` | sandbox: ordini finti, niente stampa né addebito | developers.sandbox.lulu.com |
| `LULU_PRODUZIONE_CLIENT_KEY`, `LULU_PRODUZIONE_CLIENT_SECRET` | produzione: copia vera, addebitata sulla carta del conto Lulu | developers.lulu.com |

- L'ambiente lo sceglie l'ordine, non un interruttore: un pagamento di prova va
  in sandbox, uno vero in produzione. `LULU_AMBIENTE` non si legge più.
- `LULU_CLIENT_SECRET` serve anche quando si stampa solo in produzione: firma i
  link ai PDF di stampa (`/stampa-file/…`) che Lulu scarica. Se manca, il motore
  non firma niente e quei link rispondono 404 (dal 12 dicembre 2026; prima
  firmava con la chiave vuota).
- **Dopo aver creato o cambiato le chiavi** di un ambiente, da Cloud Shell:
  `modal run modal_app.py::collega_lulu --ambiente sandbox` (o `produzione`).
  Prova le chiavi e iscrive il webhook degli ordini su
  `/lulu/webhook`. Senza, gli aggiornamenti di stato (in stampa, spedito) non
  arrivano.
- La firma dei webhook Lulu è un HMAC col `CLIENT_SECRET` dell'ambiente: il
  motore accetta un webhook se torna con uno dei due segreti configurati.
- I file di stampa che Lulu scarica (`/stampa-file/...`) hanno una firma a
  scadenza: non serve nessuna chiave in più.
- Le chiavi Lulu **non** vanno mai sul sito né nel frontend.

---

## Cosa non deve mai finire nel frontend
La chiave Anthropic, `GATE_SECRET`, la Secret key di
Turnstile, le chiavi Stripe e le firme dei webhook, le chiavi Lulu, la service
role di Supabase.
