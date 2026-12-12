"""Tetto di spesa del giorno per tutto il motore, contato sul volume.

Perché esiste. Il motore si fida di chiunque presenti GATE_SECRET. Le quote
(10 € al giorno, limiti per email, Turnstile) vivono nel sito e valgono solo
per chi passa dal sito: con il segreto in mano si chiamano /generate,
/intervista, /completa e /stampa senza limiti. Questo registro è il freno del
motore: anche se il segreto esce, in un giorno non si spende più del tetto.

Come conta. Ogni lavoro che spende PRENOTA una stima prudente prima di partire,
e la stima resta il suo costo nel registro: il registro non aspetta la fine di
un libro di ore per sapere quanto è costato. Le stime sono più alte del costo
vero (un libro di 7 capitoli prenota 14 $ e ne costa circa 10), quindi il tetto
scatta prima, mai dopo. Se la somma delle prenotazioni del giorno (UTC) più la
nuova supera il tetto, la porta risponde 429 e il lavoro non parte.

Una voce, un file: _spesa/AAAA-MM-GG/<tipo>-<rif>-<caso>.json. File distinti
perché il volume non ha scritture atomiche condivise: due container che
riscrivono lo stesso file si cancellano a vicenda, due file diversi no.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from src import config

# Stime per chiamata, in dollari. Prudenti: meglio fermarsi un po' prima.
STIME = {
    "intervista": 0.05,  # un turno di intervista (il sito ne permette 40 al giorno per email)
    "coerenza": 0.02,    # il controllo della scheda prima di scrivere
    "assaggio": 1.5,     # l'introduzione: circa 1 $
    "mappe": 1.0,        # mappe e copertina rifatte su un libro finito
    "pdf": 1.0,          # «Rifai i PDF» della pagina admin
    "stampa": 30.0,      # una copia vera su Lulu, stampa e spedizione
}
STIMA_PER_CAPITOLO = 2.0  # un capitolo costa circa 1,2 $: il doppio, per stare larghi
STIMA_LIBRO_MIN = 10.0


class TettoSuperato(Exception):
    def __init__(self, speso: float, chiesto: float, tetto: float):
        self.speso, self.chiesto, self.tetto = speso, chiesto, tetto
        super().__init__(
            f"tetto del giorno: spesi {speso:.2f} $ + {chiesto:.2f} $ chiesti > {tetto:.2f} $"
        )


def stima_libro(capitoli: int | None) -> float:
    """Prenotazione del libro intero: 2 $ a capitolo, fra 10 $ e il tetto del libro."""
    tetto_libro = config.max_costo_guida_usd()
    if not capitoli or capitoli <= 0:
        return round(tetto_libro, 2)
    return round(min(tetto_libro, max(STIMA_LIBRO_MIN, STIMA_PER_CAPITOLO * capitoli)), 2)


def giorno(ora: datetime | None = None) -> str:
    return (ora or datetime.now(timezone.utc)).astimezone(timezone.utc).date().isoformat()


def spesa_del_giorno(radice: Path, quando: str | None = None) -> float:
    """Somma delle prenotazioni del giorno. Una voce illeggibile conta zero."""
    cartella = Path(radice) / (quando or giorno())
    if not cartella.is_dir():
        return 0.0
    totale = 0.0
    for voce in cartella.glob("*.json"):
        try:
            totale += float(json.loads(voce.read_text(encoding="utf-8")).get("usd") or 0.0)
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return round(totale, 4)


def prenota(
    radice: Path,
    tipo: str,
    usd: float,
    rif: str = "",
    ora: datetime | None = None,
    tetto: float | None = None,
) -> Path | None:
    """Prenota `usd` sul giorno di oggi, o alza TettoSuperato.

    Ritorna il file della voce, o None se il tetto è spento (0 o meno).
    """
    tetto = config.tetto_giorno_usd() if tetto is None else tetto
    if tetto <= 0:
        return None
    usd = round(max(0.0, float(usd)), 4)
    quando = giorno(ora)
    speso = spesa_del_giorno(radice, quando)
    if speso + usd > tetto:
        raise TettoSuperato(speso, usd, tetto)
    cartella = Path(radice) / quando
    cartella.mkdir(parents=True, exist_ok=True)
    pulito = "".join(c for c in str(rif) if c.isalnum() or c in "-_")[:40]
    nome = f"{tipo}-{pulito or 'x'}-{uuid.uuid4().hex[:8]}"
    voce = cartella / f"{nome}.json"
    tmp = cartella / f".{nome}.tmp"
    tmp.write_text(
        json.dumps({
            "tipo": tipo,
            "rif": pulito,
            "usd": usd,
            "ts": (ora or datetime.now(timezone.utc)).isoformat(),
        }),
        encoding="utf-8",
    )
    os.replace(tmp, voce)
    return voce
