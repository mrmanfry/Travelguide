"""L'app web del motore (modal_app.web), fuori da Modal: Volume, spawn e Lulu finti.

Si salta da sola se modal o fastapi non sono installati.
"""

import hashlib
import hmac
import json
import time
import types
from urllib.parse import parse_qs

import pytest

pytest.importorskip("modal")
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from tests.conftest import brief_dict  # noqa: E402

GATE = "segreto-della-porta"
PORTA = {"X-Gate-Secret": GATE}
JOB = "abc123def456"
INDIRIZZO = {"name": "Mario Rossi", "street1": "Via Nazionale 1", "city": "Roma", "postcode": "00184",
             "state_code": "RM", "country_code": "IT", "phone_number": "+39 06 1234567"}


@pytest.fixture
def motore(tmp_path, monkeypatch, uscita):
    """Costruisce l'app con le variabili date: torna (client, modulo, cartella del lavoro, spawn)."""
    import modal_app as m

    def fai(letture_chiuse=False):
        monkeypatch.setenv("GATE_SECRET", GATE)
        monkeypatch.setenv("LULU_CLIENT_KEY", "k")
        monkeypatch.setenv("LULU_CLIENT_SECRET", "segreto-lulu")
        monkeypatch.delenv("LULU_PRODUZIONE_CLIENT_KEY", raising=False)
        monkeypatch.delenv("LULU_PRODUZIONE_CLIENT_SECRET", raising=False)
        from src import config as cfg
        monkeypatch.setattr(cfg, "STAMPA_EMAIL", "stampa@example.com")
        if letture_chiuse:
            monkeypatch.setenv("GATE_LETTURE", "1")
        else:
            monkeypatch.delenv("GATE_LETTURE", raising=False)
        monkeypatch.setattr(m, "OUTPUT_ROOT", str(uscita))
        monkeypatch.setattr(m, "_prepara_ambiente", lambda: None)
        monkeypatch.setattr(m, "output_volume", types.SimpleNamespace(reload=lambda: None, commit=lambda: None))
        spawn = []
        monkeypatch.setattr(m, "ordina_stampa", types.SimpleNamespace(
            spawn=lambda *a: (spawn.append(a), types.SimpleNamespace(object_id="fc-prova"))[1]))
        from src import lulu
        monkeypatch.setattr(lulu, "spedizioni", lambda ind, p: [
            {"level": "MAIL", "min_delivery_date": "2026-09-01", "max_delivery_date": "2026-09-08"}])
        monkeypatch.setattr(lulu, "costo", lambda ind, p, liv: {"total_cost_incl_tax": "11.04"})
        d = uscita / JOB
        d.mkdir(exist_ok=True)
        (d / "brief.json").write_text(json.dumps(brief_dict(JOB)), encoding="utf-8")
        raw = getattr(m.web, "_raw_f_", None) or m.web.info.raw_f
        return TestClient(raw()), m, d, spawn

    return fai


def test_health_dice_lo_stato_della_porta(motore):
    c, *_ = motore(letture_chiuse=True)
    assert c.get("/health").json() == {"ok": True, "porta": "attiva", "letture": "chiuse"}


@pytest.mark.parametrize("percorso", ["/generate", "/intervista", "/coerenza", f"/jobs/{JOB}/completa", f"/jobs/{JOB}/mappe"])
def test_chiamate_che_spendono_chiedono_la_porta(motore, percorso):
    c, *_ = motore()
    assert c.post(percorso, json={}).status_code == 403
    assert c.post(percorso, json={}, headers={"X-Gate-Secret": "sbagliato"}).status_code == 403


LETTURE = [f"/jobs/{JOB}", f"/jobs/{JOB}/libro.pdf", f"/jobs/{JOB}/libro.json", f"/jobs/{JOB}/guida.md",
           f"/jobs/{JOB}/stampa"]


@pytest.mark.parametrize("percorso", LETTURE)
def test_letture_chiuse(motore, percorso):
    c, *_ = motore(letture_chiuse=True)
    assert c.get(percorso).status_code == 403
    assert c.get(percorso, headers=PORTA).status_code != 403


def test_ogni_lettura_di_un_lavoro_passa_dalla_porta(motore):
    """Ogni GET sotto /jobs/{id}, a qualunque profondità, passa dalla porta: anche le rotte future."""
    c, *_ = motore(letture_chiuse=True)
    rotte = [r.path for r in c.app.routes if "GET" in getattr(r, "methods", set()) and r.path.startswith("/jobs/")]
    assert f"/jobs/{{job_id}}/stampa/anteprima" in rotte
    for r in rotte:
        percorso = r.replace("{job_id}", JOB)
        assert c.get(percorso).status_code == 403, percorso


def test_anteprima_di_stampa_sempre_dietro_la_porta(motore):
    """I link ai PDF di stampa non si danno senza segreto, nemmeno con le letture aperte."""
    c, _, d, _ = motore(letture_chiuse=False)
    assert c.get(f"/jobs/{JOB}/stampa/anteprima").status_code == 403
    assert c.get("/jobs/prova-accesso-000/stampa/anteprima").status_code == 403
    assert c.get(f"/jobs/{JOB}/stampa/anteprima", headers=PORTA).status_code == 200


def test_letture_aperte_finche_non_si_chiude(motore):
    c, *_ = motore(letture_chiuse=False)
    assert all(c.get(p).status_code != 403 for p in LETTURE)


def test_link_firmato(motore):
    c, *_ = motore(letture_chiuse=True)
    assert c.post(f"/jobs/{JOB}/link").status_code == 403
    link = c.post(f"/jobs/{JOB}/link", headers=PORTA, json={"minuti": 5}).json()
    assert link["pdf"].startswith("https://") and f"/jobs/{JOB}/libro.pdf?" in link["pdf"]
    q = link["query"]
    assert c.get(f"/jobs/{JOB}?{q}").status_code != 403
    assert c.get(f"/jobs/altro0000000?{q}").status_code == 403  # vale solo per quel libro
    scaduto = int(time.time()) - 5
    firma = parse_qs(q)["firma"][0]
    assert c.get(f"/jobs/{JOB}?scade={scaduto}&firma={firma}").status_code == 403
    # Un 403 della porta porta comunque le intestazioni CORS: il browser mostra il 403.
    r = c.get(f"/jobs/{JOB}/libro.pdf", headers={"Origin": "https://sito.example"})
    assert r.status_code == 403 and r.headers.get("access-control-allow-origin") == "*"


def test_stampa_preventivo_ordine_file_e_webhook(motore, libro, monkeypatch):
    c, m, d, spawn = motore()
    assert c.post(f"/jobs/{JOB}/stampa/preventivo", json={"indirizzo": INDIRIZZO}).status_code == 403
    assert c.post(f"/jobs/{JOB}/stampa/preventivo", json={"indirizzo": INDIRIZZO}, headers=PORTA).status_code == 409
    # Un libro finito: guida e PDF ci sono.
    (d / "guida.md").write_text("x", encoding="utf-8")
    from schema.brief import Brief
    from src.pdf import scrivi_pdf
    from src import ordini_stampa as o
    scrivi_pdf(Brief.model_validate(brief_dict(JOB)), libro, d / "libro.pdf")
    monkeypatch.setattr(o, "conta_pagine", lambda pdf: 40)  # il libro finto è corto: si finge un libro vero
    r = c.post(f"/jobs/{JOB}/stampa/preventivo", json={"indirizzo": INDIRIZZO}, headers=PORTA)
    assert r.status_code == 200 and r.json()["pagine"] == 40
    assert c.post(f"/jobs/{JOB}/stampa/preventivo", json={"indirizzo": {"name": "x"}}, headers=PORTA).status_code == 400

    r = c.post(f"/jobs/{JOB}/stampa", json={"ordine_id": "cs_1", "indirizzo": INDIRIZZO, "livello": "MAIL"}, headers=PORTA)
    assert r.status_code == 200 and spawn[0][0] == JOB and spawn[0][2].startswith("https://")
    # Senza ambiente l'ordine resta finto: una stampa vera la chiede solo un pagamento vero.
    assert spawn[0][1]["ambiente"] == "sandbox" and r.json()["gia_ordinato"] is False
    assert c.post(f"/jobs/{JOB}/stampa", json={"ordine_id": "cs_9", "indirizzo": INDIRIZZO, "livello": "MAIL",
                                               "ambiente": "live"}, headers=PORTA).status_code == 400
    # Una copia vera senza le chiavi vere si ferma qui, con il perché, non dopo nel container.
    corpo_vero = {"ordine_id": "cs_2", "indirizzo": INDIRIZZO, "livello": "MAIL", "ambiente": "produzione"}
    r = c.post(f"/jobs/{JOB}/stampa", json=corpo_vero, headers=PORTA)
    assert r.status_code == 503 and "LULU_PRODUZIONE_CLIENT_KEY" in r.json()["detail"] and len(spawn) == 1
    monkeypatch.setenv("LULU_PRODUZIONE_CLIENT_KEY", "k-vera")
    monkeypatch.setenv("LULU_PRODUZIONE_CLIENT_SECRET", "s-vera")
    r = c.post(f"/jobs/{JOB}/stampa", json=corpo_vero, headers=PORTA)
    assert r.status_code == 200 and spawn[1][1]["ambiente"] == "produzione"
    from src import config as cfg
    monkeypatch.setattr(cfg, "STAMPA_EMAIL", "")
    r = c.post(f"/jobs/{JOB}/stampa", json={**corpo_vero, "ordine_id": "cs_3"}, headers=PORTA)
    assert r.status_code == 503 and "GUIDE_STAMPA_EMAIL" in r.json()["detail"]
    monkeypatch.setattr(cfg, "STAMPA_EMAIL", "stampa@example.com")
    r = c.post(f"/jobs/{JOB}/stampa/preventivo", json={"indirizzo": INDIRIZZO, "ambiente": "produzione"}, headers=PORTA)
    assert r.status_code == 200 and r.json()["ambiente"] == "produzione"
    assert c.post(f"/jobs/{JOB}/stampa", json={"ordine_id": "cs_1", "livello": "MAIL"}, headers=PORTA).status_code == 400
    assert c.post(f"/jobs/{JOB}/stampa", json={"ordine_id": "cs_1", "indirizzo": INDIRIZZO, "livello": "MAIL"}).status_code == 403

    # I file per Lulu: solo con una firma giusta, non scaduta, e solo i file di stampa.
    (d / "stampa").mkdir()
    (d / "stampa" / "interno.pdf").write_bytes(b"%PDF-finto")
    scade = int(time.time()) + 3600
    firma = m._firma_file(JOB, "interno.pdf", scade)
    assert c.get(f"/stampa-file/{JOB}/interno.pdf?scade={scade}&firma={firma}").content == b"%PDF-finto"
    assert c.get(f"/stampa-file/{JOB}/interno.pdf?scade={scade}&firma={'0' * 64}").status_code == 404
    assert c.get(f"/stampa-file/{JOB}/interno.pdf?scade={scade + 1}&firma={firma}").status_code == 404
    vecchio = int(time.time()) - 10
    assert c.get(f"/stampa-file/{JOB}/interno.pdf?scade={vecchio}&firma={m._firma_file(JOB, 'interno.pdf', vecchio)}").status_code == 404
    assert c.get(f"/stampa-file/{JOB}/brief.json?scade={scade}&firma={m._firma_file(JOB, 'brief.json', scade)}").status_code == 404

    # Il webhook di Lulu: firmato, aggiorna lo stato che il sito legge.
    (d / "stampa" / "ordine.json").write_text(json.dumps(
        {"ordine_id": "cs_1", "livello": "MAIL", "lulu": {"id": 7, "stato": "CREATED"}}), encoding="utf-8")
    evento = json.dumps({"topic": "PRINT_JOB_STATUS_CHANGED", "data": {
        "external_id": f"{JOB}.cs_1", "status": {"name": "IN_PRODUCTION", "changed": "2026-09-01T10:00:00Z"}}}).encode()
    assert c.post("/lulu/webhook", content=evento, headers={"Lulu-HMAC-SHA256": "00"}).status_code == 401
    fw = hmac.new(b"segreto-lulu", evento, hashlib.sha256).hexdigest()
    assert c.post("/lulu/webhook", content=evento, headers={"Lulu-HMAC-SHA256": fw}).status_code == 200
    assert c.get(f"/jobs/{JOB}/stampa").json()["ordine"]["stato"] == "IN_PRODUCTION"
    r = c.post(f"/jobs/{JOB}/stampa", json={"ordine_id": "cs_1", "indirizzo": INDIRIZZO, "livello": "MAIL"}, headers=PORTA).json()
    assert r["gia_ordinato"] is True and len(spawn) == 2  # cs_1 e cs_2, non un terzo


def test_tetto_e_sforzo_valgono_solo_per_il_loro_run(monkeypatch):
    # Un container caldo serve più run di fila: la prova a 2 $ non deve
    # lasciare il tetto al libro pagato che parte dopo.
    import os

    import modal_app as m

    monkeypatch.setattr(m, "_VALORI_DEL_SECRET", {})
    monkeypatch.setenv("GUIDE_EFFORT_GENERAZIONE", "medium")  # come nel secret
    monkeypatch.delenv("GUIDE_MAX_COSTO_USD", raising=False)

    m._per_questo_run("GUIDE_MAX_COSTO_USD", "2.0")  # la prova
    m._per_questo_run("GUIDE_EFFORT_GENERAZIONE", "high")
    assert os.environ["GUIDE_MAX_COSTO_USD"] == "2.0" and os.environ["GUIDE_EFFORT_GENERAZIONE"] == "high"

    m._per_questo_run("GUIDE_MAX_COSTO_USD", None)  # il run dopo, senza richieste
    m._per_questo_run("GUIDE_EFFORT_GENERAZIONE", None)
    assert "GUIDE_MAX_COSTO_USD" not in os.environ
    assert os.environ["GUIDE_EFFORT_GENERAZIONE"] == "medium"


def test_assaggio_ignora_tetto_e_sforzo_mandati_dal_chiamante(motore, monkeypatch):
    # /generate fa solo l'assaggio: chi la chiama non deve poterne alzare il
    # budget. Il run parte davvero (con l'orchestrazione finta) e si guarda il
    # tetto e lo sforzo che il motore vede in quel momento.
    import os

    from src import config as cfg
    from src import guide_runner

    c, m, _d, _ = motore()
    monkeypatch.setattr(m, "_VALORI_DEL_SECRET", {})
    monkeypatch.setenv("GUIDE_MAX_COSTO_USD", "40")          # come nel secret
    monkeypatch.setenv("GUIDE_EFFORT_GENERAZIONE", "medium")
    monkeypatch.setattr(m, "_avvisa_sito", lambda *a, **k: None)

    visti = {}

    def orchestrazione_finta(brief, on_progress=None, anteprima=False):
        visti.update(tetto=cfg.max_costo_guida_usd(), sforzo=os.environ.get("GUIDE_EFFORT_GENERAZIONE"),
                     anteprima=anteprima, campi=[k for k in brief.model_dump() if k.startswith("_")])
        return 2

    monkeypatch.setattr(guide_runner, "orchestrazione", orchestrazione_finta)
    raw = getattr(m.genera_guida, "_raw_f_", None) or m.genera_guida.info.raw_f
    partiti = []
    monkeypatch.setattr(m, "genera_guida", types.SimpleNamespace(
        spawn=lambda *a: (partiti.append(a), raw(*a))))

    corpo = {**brief_dict("x"), "_tetto_usd": 1000, "_effort": "max", "_anteprima": False}
    r = c.post("/generate", json=corpo, headers=PORTA)
    assert r.status_code == 200

    _brief, _job, tetto, anteprima, sforzo = partiti[0]
    assert (tetto, anteprima, sforzo) == (None, True, None)
    assert not any(k.startswith("_") for k in _brief)
    assert visti == {"tetto": 40.0, "sforzo": "medium", "anteprima": True, "campi": []}


def test_avviso_al_sito_spostato(monkeypatch, capsys):
    # Il sito è passato al dominio vero: il vecchio risponde 307 a tutto. Il log
    # deve dire dove si è spostato, non che «la porta non esiste».
    import email.message
    import urllib.error
    import urllib.request

    import modal_app as m

    monkeypatch.setenv("SITO_BASE_URL", "https://vecchio.example")
    monkeypatch.delenv("SITO_EVENTO_URL", raising=False)
    monkeypatch.setenv("GATE_SECRET", GATE)
    intestazioni = email.message.Message()
    intestazioni["location"] = "https://nuovo.example/api/public/motore-evento"
    chiamate = []

    def urlopen(richiesta, timeout=None):
        chiamate.append(richiesta.full_url)
        raise urllib.error.HTTPError(richiesta.full_url, 307, "Temporary Redirect", intestazioni, None)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    m._avvisa_sito(JOB, "anteprima")
    err = capsys.readouterr().err
    assert "https://nuovo.example/api/public/motore-evento" in err and "SPOSTATO" in err
    assert chiamate == ["https://vecchio.example/api/public/motore-evento"]  # niente controprova, niente seguito


def test_spedito_avvisa_il_sito_una_volta(motore, monkeypatch):
    # Lulu scrive solo a noi: lo «spedito» lo racconta il sito al cliente.
    c, m, d, _ = motore()
    avvisi = []
    monkeypatch.setattr(m, "_avvisa_sito", lambda job, fase, extra=None: avvisi.append((job, fase, extra)))
    (d / "stampa").mkdir(exist_ok=True)
    (d / "stampa" / "ordine.json").write_text(json.dumps(
        {"ordine_id": "cs_7", "livello": "MAIL", "lulu": {"id": 70, "stato": "IN_PRODUCTION", "ambiente": "produzione"}}),
        encoding="utf-8")

    def manda(nome):
        evento = json.dumps({"topic": "PRINT_JOB_STATUS_CHANGED", "data": {
            "id": 70, "external_id": f"{JOB}.cs_7", "status": {"name": nome}}}).encode()
        firma = hmac.new(b"segreto-lulu", evento, hashlib.sha256).hexdigest()
        assert c.post("/lulu/webhook", content=evento, headers={"Lulu-HMAC-SHA256": firma}).status_code == 200

    manda("IN_PRODUCTION")
    assert avvisi == []
    manda("SHIPPED")
    manda("SHIPPED")  # Lulu ripete: niente seconda email
    assert avvisi == [(JOB, "stampa-spedita", {"ordine_id": "cs_7", "ambiente": "produzione"})]
    manda("CANCELED")
    assert avvisi[-1][1] == "stampa-problema"


def test_rifai_i_pdf_dalla_pagina_admin(motore, monkeypatch):
    c, m, d, _ = motore()
    partiti = []
    monkeypatch.setattr(m, "anteprima_stampa", types.SimpleNamespace(
        spawn=lambda job: (partiti.append(job), types.SimpleNamespace(object_id="fc-anteprima"))[1]))
    assert c.post(f"/jobs/{JOB}/stampa/anteprima").status_code == 403
    assert c.post(f"/jobs/{JOB}/stampa/anteprima", headers=PORTA).status_code == 409  # libro non finito
    (d / "guida.md").write_text("x", encoding="utf-8")
    assert c.post(f"/jobs/{JOB}/stampa/anteprima", headers=PORTA).json()["ok"] and partiti == [JOB]
    assert c.get(f"/jobs/{JOB}/stampa/anteprima", headers=PORTA).json() == {"anteprima": None}
    (d / "stampa").mkdir(exist_ok=True)
    (d / "stampa" / "anteprima-interno.pdf").write_bytes(b"%PDF-anteprima")
    (d / "stampa" / "anteprima.json").write_text(json.dumps({"pagine": 56, "file": {
        "interno": "anteprima-interno.pdf", "copertina": "anteprima-copertina.pdf"}}), encoding="utf-8")
    a = c.get(f"/jobs/{JOB}/stampa/anteprima", headers=PORTA).json()["anteprima"]
    assert a["pagine"] == 56 and a["link"]["interno"].startswith("https://")
    percorso = a["link"]["interno"].split("://", 1)[1].split("/", 1)[1]
    assert c.get("/" + percorso).content == b"%PDF-anteprima"
    assert c.get(f"/stampa-file/{JOB}/anteprima-interno.pdf?scade=9999999999&firma=00").status_code == 404


def test_assaggio_con_libro_intero_senza_pagamento_resta_chiuso(motore):
    # Seconda serratura: se un assaggio lasciasse per errore il libro intero sul
    # disco, senza il segno del pagamento il motore non lo dichiara completo e
    # non ne serve né il testo né il PDF.
    c, _m, d, _ = motore()
    (d / "stato.json").write_text(json.dumps({"capitoli": {"1": {"stato": "approvato", "costo": 0.5}}}),
                                  encoding="utf-8")
    (d / "anteprima.md").write_text("# Introduzione\n\nAssaggio.\n", encoding="utf-8")
    (d / "guida.md").write_text("# Il libro intero\n\nTutto.\n", encoding="utf-8")
    (d / "libro.pdf").write_bytes(b"%PDF-1.7 finto")

    assert c.get(f"/jobs/{JOB}", headers=PORTA).json()["fase"] != "completa"
    assert c.get(f"/jobs/{JOB}/guida.md", headers=PORTA).status_code == 404
    assert c.get(f"/jobs/{JOB}/libro.pdf", headers=PORTA).status_code == 404
    assert c.get(f"/jobs/{JOB}/anteprima.md", headers=PORTA).status_code == 200

    # Dopo il pagamento (/completa scrive completamento.json) il libro si apre.
    (d / "completamento.json").write_text("{}", encoding="utf-8")
    assert c.get(f"/jobs/{JOB}", headers=PORTA).json()["fase"] == "completa"
    assert c.get(f"/jobs/{JOB}/guida.md", headers=PORTA).status_code == 200
    assert c.get(f"/jobs/{JOB}/libro.pdf", headers=PORTA).status_code == 200


def test_libro_senza_assaggio_resta_libero(motore):
    # I libri scritti per intero da Cloud Shell non hanno assaggio: si leggono.
    c, _m, d, _ = motore()
    (d / "stato.json").write_text(json.dumps({"capitoli": {"1": {"stato": "approvato", "costo": 0.5}}}),
                                  encoding="utf-8")
    (d / "guida.md").write_text("# Il libro intero\n\nTutto.\n", encoding="utf-8")
    assert c.get(f"/jobs/{JOB}", headers=PORTA).json()["fase"] == "completa"
    assert c.get(f"/jobs/{JOB}/guida.md", headers=PORTA).status_code == 200


def test_un_assaggio_non_avvisa_mai_completa(motore, monkeypatch):
    # Se l'orchestrazione di un assaggio tornasse «libro completo», al sito va
    # «anteprima»: «completa» è il segnale del libro pronto.
    from src import guide_runner

    _c, m, _d, _ = motore()
    avvisi = []
    monkeypatch.setattr(m, "_avvisa_sito", lambda job, fase, *a, **k: avvisi.append(fase))
    monkeypatch.setattr(guide_runner, "orchestrazione", lambda brief, on_progress=None, anteprima=False: 0)
    raw = getattr(m.genera_guida, "_raw_f_", None) or m.genera_guida.info.raw_f
    raw(brief_dict(JOB), JOB, None, True, None)
    assert avvisi[-1] == "anteprima"
    raw(brief_dict(JOB), JOB, None, False, None)
    assert avvisi[-1] == "completa"


@pytest.mark.parametrize("letture_chiuse", [False, True])
def test_id_fuori_formato_non_scavalcano_la_porta(motore, uscita, letture_chiuse):
    # Il filtro della porta e le rotte vedono gli stessi ID: un ID scritto a
    # mano con un punto non diventa una lettura senza porta, e %00 non fa 500.
    c, *_ = motore(letture_chiuse=letture_chiuse)
    fuori = uscita / "a.b"
    fuori.mkdir()
    (fuori / "guida.md").write_text("# Segreto\n", encoding="utf-8")
    for percorso in ("/jobs/a.b/guida.md", "/jobs/a.b", "/jobs/abc%00def", "/jobs/abc%00def/libro.json",
                     "/jobs/%2E%2E/guida.md"):
        assert c.get(percorso).status_code == 404, percorso
        assert c.get(percorso, headers=PORTA).status_code == 404, percorso
    assert c.post("/jobs/abc%00def/completa", json={}, headers=PORTA).status_code == 404


def test_firma_dei_file_di_stampa_senza_chiave(motore, monkeypatch):
    c, m, _d, _ = motore()
    monkeypatch.delenv("LULU_CLIENT_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        m._firma_file(JOB, "interno.pdf", int(time.time()) + 60)
    # Una firma fatta con la chiave vuota non apre niente.
    import hashlib as _h
    import hmac as _hm
    scade = int(time.time()) + 60
    vuota = _hm.new(b"", f"stampa-file|{JOB}|interno.pdf|{scade}".encode(), _h.sha256).hexdigest()
    assert c.get(f"/stampa-file/{JOB}/interno.pdf?scade={scade}&firma={vuota}").status_code == 404


@pytest.mark.parametrize("percorso", ["/docs", "/redoc", "/openapi.json"])
def test_niente_documentazione_pubblica_dell_api(motore, percorso):
    c, *_ = motore()
    assert c.get(percorso).status_code == 404
