"""Tetto di spesa del giorno (src/spesa.py) e il suo uso nelle porte del motore."""

import json
import types
from datetime import datetime, timezone

import pytest

from src import config, spesa
from tests.conftest import brief_dict

ORA = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def test_prenota_somma_le_voci_del_giorno(tmp_path):
    spesa.prenota(tmp_path, "assaggio", 1.5, "abc", ora=ORA, tetto=100)
    spesa.prenota(tmp_path, "intervista", 0.05, ora=ORA, tetto=100)
    assert spesa.spesa_del_giorno(tmp_path, "2026-12-12") == pytest.approx(1.55)
    # Una voce per file, anche con lo stesso riferimento: niente sovrascritture.
    spesa.prenota(tmp_path, "assaggio", 1.5, "abc", ora=ORA, tetto=100)
    assert len(list((tmp_path / "2026-12-12").glob("*.json"))) == 3


def test_oltre_il_tetto_non_si_prenota(tmp_path):
    spesa.prenota(tmp_path, "libro", 90, ora=ORA, tetto=100)
    with pytest.raises(spesa.TettoSuperato):
        spesa.prenota(tmp_path, "libro", 14, ora=ORA, tetto=100)
    # La prenotazione rifiutata non resta nel registro.
    assert spesa.spesa_del_giorno(tmp_path, "2026-12-12") == 90
    spesa.prenota(tmp_path, "intervista", 0.05, ora=ORA, tetto=100)


def test_il_giorno_dopo_si_riparte(tmp_path):
    spesa.prenota(tmp_path, "libro", 99, ora=ORA, tetto=100)
    domani = datetime(2026, 12, 13, 0, 1, tzinfo=timezone.utc)
    spesa.prenota(tmp_path, "libro", 40, ora=domani, tetto=100)
    assert spesa.spesa_del_giorno(tmp_path, "2026-12-13") == 40


def test_tetto_zero_lo_spegne(tmp_path):
    assert spesa.prenota(tmp_path, "libro", 1000, ora=ORA, tetto=0) is None
    assert spesa.spesa_del_giorno(tmp_path, "2026-12-12") == 0


def test_voce_rotta_conta_zero(tmp_path):
    spesa.prenota(tmp_path, "assaggio", 1.5, ora=ORA, tetto=100)
    (tmp_path / "2026-12-12" / "rotta.json").write_text("{non json", encoding="utf-8")
    assert spesa.spesa_del_giorno(tmp_path, "2026-12-12") == 1.5


def test_stima_del_libro(monkeypatch):
    monkeypatch.delenv("GUIDE_MAX_COSTO_USD", raising=False)
    assert spesa.stima_libro(7) == 14
    assert spesa.stima_libro(3) == 10      # mai sotto 10 $
    assert spesa.stima_libro(30) == 40     # mai sopra il tetto del libro
    assert spesa.stima_libro(None) == 40   # indice sconosciuto: il caso peggiore


def test_tetto_dal_secret(monkeypatch):
    monkeypatch.delenv("GUIDE_TETTO_GIORNO_USD", raising=False)
    assert config.tetto_giorno_usd() == 100
    monkeypatch.setenv("GUIDE_TETTO_GIORNO_USD", "250")
    assert config.tetto_giorno_usd() == 250


# ---------------------------------------------------------------- le porte

pytest.importorskip("modal")
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

GATE = "segreto-della-porta-abbastanza-lungo"
PORTA = {"X-Gate-Secret": GATE}
JOB = "abc123def456"


@pytest.fixture
def porta(uscita, monkeypatch):
    import modal_app as m

    monkeypatch.setenv("GATE_SECRET", GATE)
    monkeypatch.delenv("GUIDE_TETTO_GIORNO_USD", raising=False)
    monkeypatch.delenv("GUIDE_MAX_COSTO_USD", raising=False)
    monkeypatch.setattr(m, "OUTPUT_ROOT", str(uscita))
    monkeypatch.setattr(m, "_prepara_ambiente", lambda: None)
    monkeypatch.setattr(m, "output_volume", types.SimpleNamespace(reload=lambda: None, commit=lambda: None))
    partiti = []
    monkeypatch.setattr(m, "genera_guida", types.SimpleNamespace(spawn=lambda *a: partiti.append(a)))
    d = uscita / JOB
    d.mkdir(exist_ok=True)
    (d / "brief.json").write_text(json.dumps(brief_dict(JOB)), encoding="utf-8")
    (d / "outline.json").write_text(json.dumps([{"numero": n} for n in range(1, 8)]), encoding="utf-8")
    raw = getattr(m.web, "_raw_f_", None) or m.web.info.raw_f
    return TestClient(raw()), uscita / "_spesa", partiti


def _riempi(registro, usd):
    spesa.prenota(registro, "libro", usd, "altro", tetto=1000)


def test_completa_prenota_la_stima_del_libro(porta):
    c, registro, partiti = porta
    assert c.post(f"/jobs/{JOB}/completa", headers=PORTA).status_code == 200
    assert len(partiti) == 1
    assert spesa.spesa_del_giorno(registro) == 14  # 7 capitoli × 2 $


def test_completa_oltre_il_tetto_non_parte(porta):
    c, registro, partiti = porta
    _riempi(registro, 90)
    r = c.post(f"/jobs/{JOB}/completa", headers=PORTA)
    assert r.status_code == 429
    assert partiti == []
    # Il lavoro non risulta autorizzato: niente completamento.json.
    assert not (registro.parent / JOB / "completamento.json").exists()


def test_generate_oltre_il_tetto_non_parte(porta):
    c, registro, partiti = porta
    _riempi(registro, 99.9)
    r = c.post("/generate", json=brief_dict("x"), headers=PORTA)
    assert r.status_code == 429
    assert partiti == []


def test_intervista_oltre_il_tetto_non_chiama_claude(porta, monkeypatch):
    c, registro, _ = porta
    import src.intervista as intervista

    chiamate = []
    monkeypatch.setattr(intervista, "passo_intervista", lambda *a: chiamate.append(a) or {"azione": "fine"})
    _riempi(registro, 99.99)
    r = c.post("/intervista", json={"brief": brief_dict("x"), "messaggi": []}, headers=PORTA)
    assert r.status_code == 429
    assert chiamate == []


def test_senza_segreto_non_si_tocca_il_registro(porta):
    c, registro, _ = porta
    assert c.post(f"/jobs/{JOB}/completa").status_code == 403
    assert spesa.spesa_del_giorno(registro) == 0


def test_generate_senza_date_si_ferma_prima_di_spendere(porta):
    # Il PDF di Vienna aveva svuotato le date: l'assaggio non parte, non si
    # prenota niente, e il motivo è scritto per il sito.
    c, registro, partiti = porta
    senza = {**brief_dict("x"), "date": {"inizio": "", "fine": "", "flessibili": False}}
    r = c.post("/generate", json=senza, headers=PORTA)
    assert r.status_code == 400 and "Mancano le date" in r.json()["detail"]
    assert partiti == [] and spesa.spesa_del_giorno(registro) == 0
    # «Non lo sappiamo ancora»: parte.
    flessibili = {**brief_dict("y"), "date": {"inizio": "", "fine": "", "flessibili": True}}
    assert c.post("/generate", json=flessibili, headers=PORTA).status_code == 200
    assert len(partiti) == 1


def test_controlla_scheda_dice_cosa_manca_senza_spendere(porta):
    c, registro, partiti = porta
    vuota = {**brief_dict("x"), "viaggiatori": {"adulti": 2, "nomi": []}, "mezzo": ""}
    assert c.post("/scheda/controlla", json={"brief": vuota}).status_code == 403
    r = c.post("/scheda/controlla", json={"brief": vuota}, headers=PORTA)
    assert r.status_code == 200
    assert [p["campo"] for p in r.json()["problemi"]] == ["nomi", "mezzo"]
    assert c.post("/scheda/controlla", json={"brief": brief_dict("x")}, headers=PORTA).json() == {"problemi": []}
    # /generate applica le stesse regole, prima di prenotare spesa.
    r = c.post("/generate", json=vuota, headers=PORTA)
    assert r.status_code == 400 and r.json()["detail"].startswith("Scheda incompleta: Mancano i nomi")
    assert partiti == [] and spesa.spesa_del_giorno(registro) == 0
