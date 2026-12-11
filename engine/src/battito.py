"""Il battito di un libro in scrittura.

Il sito decide che la scrittura si è fermata quando il battito tace da più di
25 minuti. Prima il battito si aggiornava solo quando cambiava lo stato, cioè
all'inizio e alla fine di un capitolo: un capitolo lungo (ricerche, critico,
correttore) poteva superare i 25 minuti, e il sito mostrava «interrotta» mentre
il motore stava ancora scrivendo.

`Battito` fa battere il cuore da un filo separato ogni `ogni_s` secondi, per
tutto il tempo in cui il motore lavora. Se il processo muore, il filo muore con
lui e il battito tace: la soglia scatta solo quando il motore si è fermato
davvero.

`pubblica` (il commit del volume) passa sempre da un lucchetto, sia dal filo
sia dal codice principale (`ora()`), così due salvataggi non si accavallano.
"""

from __future__ import annotations

import threading
from typing import Callable

# Ogni quanto batte il cuore. La soglia di stallo è 25 minuti: con 5 minuti
# possono saltare quattro battiti di fila prima che il sito si allarmi.
BATTITO_OGNI_S = 5 * 60


class Battito:
    def __init__(
        self,
        scrivi: Callable[[], None],
        pubblica: Callable[[], None],
        ogni_s: float = BATTITO_OGNI_S,
    ) -> None:
        self._scrivi = scrivi
        self._pubblica = pubblica
        self._ogni_s = ogni_s
        self._lucchetto = threading.Lock()
        self._basta = threading.Event()
        self._filo: threading.Thread | None = None

    def ora(self, scrivi: bool = True) -> None:
        """Battito e salvataggio subito, dal codice principale."""
        with self._lucchetto:
            if scrivi:
                self._scrivi()
            self._pubblica()

    def _gira(self) -> None:
        while not self._basta.wait(self._ogni_s):
            try:
                self.ora()
            except Exception as exc:  # un battito perso non deve fermare il libro
                print(f"Battito non salvato: {type(exc).__name__}: {exc}", flush=True)

    def __enter__(self) -> "Battito":
        self._basta.clear()
        self._filo = threading.Thread(target=self._gira, name="battito", daemon=True)
        self._filo.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._basta.set()
        if self._filo is not None:
            # Aspetta un eventuale salvataggio in corso, così il salvataggio
            # finale del codice principale non gli si sovrappone.
            self._filo.join(timeout=120)
            self._filo = None
