"""Il battito batte da solo per tutta la scrittura, e si ferma quando il motore si ferma."""

import json
import threading
import time

from src.battito import BATTITO_OGNI_S, Battito


def _aspetta(condizione, entro_s: float = 2.0) -> bool:
    fine = time.monotonic() + entro_s
    while time.monotonic() < fine:
        if condizione():
            return True
        time.sleep(0.005)
    return condizione()


def test_batte_da_solo_mentre_il_motore_lavora():
    scritti, pubblicati = [], []
    with Battito(lambda: scritti.append(1), lambda: pubblicati.append(1), ogni_s=0.01):
        # Il codice principale è fermo in una chiamata lunga: batte lo stesso.
        assert _aspetta(lambda: len(pubblicati) >= 3)
    assert len(scritti) >= 3


def test_si_ferma_quando_finisce_la_scrittura():
    pubblicati = []
    with Battito(lambda: None, lambda: pubblicati.append(1), ogni_s=0.01):
        assert _aspetta(lambda: len(pubblicati) >= 1)
    fermi = len(pubblicati)
    time.sleep(0.08)
    assert len(pubblicati) == fermi


def test_un_salvataggio_fallito_non_ferma_il_battito():
    tentativi = []

    def pubblica():
        tentativi.append(1)
        if len(tentativi) == 1:
            raise RuntimeError("volume occupato")

    with Battito(lambda: None, pubblica, ogni_s=0.01):
        assert _aspetta(lambda: len(tentativi) >= 3)


def test_due_salvataggi_non_si_accavallano():
    dentro, massimo = [0], [0]
    guardia = threading.Lock()

    def pubblica():
        with guardia:
            dentro[0] += 1
            massimo[0] = max(massimo[0], dentro[0])
        time.sleep(0.003)
        with guardia:
            dentro[0] -= 1

    battito = Battito(lambda: None, pubblica, ogni_s=0.001)
    with battito:
        for _ in range(40):
            battito.ora()  # il codice principale salva mentre il filo batte
    assert massimo[0] == 1


def test_ora_senza_scrivere_salva_soltanto():
    scritti, pubblicati = [], []
    battito = Battito(lambda: scritti.append(1), lambda: pubblicati.append(1))
    battito.ora(scrivi=False)
    assert scritti == [] and pubblicati == [1]


def test_cadenza_lascia_margine_alla_soglia_di_25_minuti():
    assert BATTITO_OGNI_S * 4 < 25 * 60


def test_stato_scritto_in_un_colpo(uscita, brief):
    from src.guide_runner import salva_stato

    salva_stato(brief, {"capitoli": {"1": "fatto"}})
    cartella = uscita / brief.brief_id
    assert json.loads((cartella / "stato.json").read_text(encoding="utf-8")) == {
        "capitoli": {"1": "fatto"}
    }
    assert not (cartella / ".stato.json.tmp").exists()
