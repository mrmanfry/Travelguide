# Impaginazione del libro

Qui vive la grafica del PDF, separata dal codice che lo compone: si cambia il
foglio di stile e cambia il libro, senza toccare Python.

* `libro.css` — tutto: formato, margini, caratteri, colori, box, testatine.
* `fonts/` — EB Garamond e Archivo (licenza SIL OFL, incorporabili nel PDF).
  Archivo ExtraBold e Black servono solo al titolo della copertina «manifesto»:
  sono istanze statiche (peso 800 e 900) del font variabile di Google Fonts,
  con tutte le lettere accentate dell'Europa centrale e dell'Est.
* `icone/libreria.json` — le icone della copertina «manifesto», riviste a mano.
* `sagome/` — le sagome della copertina illustrata di prima (cielo e controluce).

## La copertina «manifesto»

Un colore pieno su tutto il libro, il luogo in grande (Archivo Black, maiuscolo),
l'anno, e un'icona piatta al centro: il taxi per New York, il Fuji per il
Giappone, il pastel de nata per Lisbona. In basso «per …» e il marchio; sul
retro l'attacco dell'introduzione, la dedica e le date.

* **Il titolo riempie la riga.** Il corpo si calcola misurando le lettere sul
  font, fino a 62 punti; se il nome è lungo va a capo tra le parole, nel punto
  che lascia le righe più equilibrate.
* **I fondi sono una tavolozza chiusa** (`FONDI` in `src/copertina_pop.py`):
  dodici colori da manifesto, accesi ma dentro quello che la quadricromia sa
  stampare. Niente celeste: il disegnatore lo sceglieva pensando al cielo
  dietro il soggetto, e le copertine venivano tutte uguali. Al disegnatore si
  dicono anche gli inchiostri che si leggono su ogni fondo.
* **L'icona si ritaglia sul disegno vero** (le curve comprese, non i loro punti
  di controllo) e si centra nello spazio tra l'anno e le scritte in basso:
  conta quello che è disegnato, non il riquadro 200×200.
* **L'anno chiude il titolo**: è allineato alla fine della riga più lunga. Un
  nome corto («PARIGI», «ROMA») cresce fino a 84 punti.
* **Il contrasto si controlla.** Titolo e anno almeno 3:1 sul fondo; le scritte
  piccole prendono un colore che arriva a 4,5:1.
* **L'icona è fatta di forme, non di SVG libero**: tracciati, cerchi, ellissi,
  rettangoli, linee e scritte brevi, coi loro numeri validati. Nel PDF finisce
  solo quello che il motore costruisce.
* **Se il viaggio non ha un'icona in libreria**, Opus la disegna; un lettore la
  guarda col titolo coperto e un critico la vota, fino a tre giri
  (`src/icona_copertina.py`). Le icone riuscite si riusano per il libro dopo.
  Se nessuna passa, resta la copertina illustrata o quella con la mappa.

Lo stile dei libri nuovi lo decide `GUIDE_COPERTINA_STILE` (`pop` o
`illustrata`); i libri già fatti tengono il loro. Per rifare la copertina di un
libro finito: `modal run modal_app.py::rifai_copertina --job-id <id>`.

## Le scelte, e perché

**Formato A5 (148×210).** È esattamente metà di un A4: chi stampa in casa ne
mette due per foglio senza tagliare niente. Su un tablet riempie lo schermo. E
la giustezza che ne esce sta sui sessantasei caratteri, la misura in cui
l'occhio non si perde tornando a capo. Un A4 di prosa non è un libro, è una
relazione.

**Margini speculari.** L'interno (17mm) è più largo dell'esterno (14mm), perché
è lì che si perde carta se il libro viene rilegato o pinzato. A schermo non si
nota; stampato sì.

**EB Garamond 10.5/15.2, giustificato, con sillabazione italiana.** Il
giustificato senza sillabazione produce i "fiumi" bianchi tipici dei documenti
mal fatti; con la sillabazione diventa una pagina di libro.

**Un solo accento, il terracotta.** Sei box con sei colori diversi farebbero
volantino. L'identità del box la porta l'etichetta in Archivo maiuscoletto, non
il colore. Due sole eccezioni, che hanno una ragione:

* `ATTENZIONE` — etichetta rovesciata, bianca su terracotta: è l'unico box che
  dice «fermati», e si deve vedere sfogliando.
* `GLI IMMOBILI` — non è un box tematico, è il registro di ciò che le date
  decidono al posto del lettore. Perciò niente filetto laterale: cornice intera,
  come una tabella, in fondo al capitolo.

**Testatine correnti.** A sinistra il titolo del libro, a destra il capitolo che
si sta leggendo: serve a sapere dove si è senza tornare all'indice.

**Capolettera di tre righe** in apertura di capitolo, e indice con i numeri di
pagina veri (calcolati in impaginazione, non stimati).

## Perché WeasyPrint e non il browser

Un PDF ottenuto stampando una pagina web non ha numeri di pagina, non ha
testatine che cambiano col capitolo, spezza i box a metà fra due pagine e lascia
righe orfane in fondo. WeasyPrint implementa davvero le CSS delle pagine
(`@page`, `string-set`, `break-inside`, `orphans`/`widows`, `bookmark-level`),
che è tutto ciò che distingue un libro da una stampata.
