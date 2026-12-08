"""Le varianti delle icone per la libreria curata: bozze, foglio, scelte."""

import json

import pypdf
import pytest

from src import icona_copertina as ic
from src import varianti_icone as vi
from tests.test_copertina_pop import GONDOLA, ClientFinto, _giudizio

ISLANDA = {**GONDOLA, "nome": "La pulcinella di mare", "luoghi": ["Islanda"], "titolo": "Islanda"}


def test_ogni_meta_ha_un_brief_valido():
    for chiave in vi.DESTINAZIONI:
        b = vi.brief_di(chiave)
        assert b.tappe and b.brief_id.endswith(chiave)
    assert len(vi.INDICAZIONI) == len(vi.LETTERE) == 4


def test_una_variante_porta_la_sua_indicazione(uscita):
    client = ClientFinto([], [ISLANDA, {"cosa": "una pulcinella di mare", "sicurezza": 9}, _giudizio(8)])
    v = vi.disegna_variante(client, "islanda", 1)
    assert v["passata"] and v["lettera"] == "B" and v["png"] and v["voce"]["nome"] == "La pulcinella di mare"
    prompt = client.flussi[0]["messages"][0]["content"]
    assert vi.INDICAZIONI[1][1] in prompt and "Reykjavík" in prompt
    assert not (uscita / "_copertine" / "icone.json").exists()        # la bozza non entra da sola tra le icone


def test_bozza_non_riconosciuta_si_vede_lo_stesso(uscita, monkeypatch):
    from src import config

    monkeypatch.setattr(config, "COPERTINA_GIRI", 1)
    client = ClientFinto([], [ISLANDA, {"cosa": "un pinguino", "sicurezza": 3}, _giudizio(5, ["sembra un pinguino"])])
    v = vi.disegna_variante(client, "islanda", 0)
    assert not v["passata"] and v["voce"] and v["png"]


def _variante(chiave, i, passata=True):
    return {"chiave": chiave, "indice": i, "lettera": vi.LETTERE[i], "passata": passata, "voce": ic._voce(ISLANDA),
            "titolo": "Islanda", "png": None, "costo_usd": 0.1,
            "giri": [{"giro": 1, "voto": 8, "alla_cieca": {"luogo": "Islanda", "sicurezza": 9}}]}


def test_foglio_una_pagina_per_meta(uscita):
    from src.copertina_pop import png_fronte

    png = png_fronte(vi.brief_di("islanda"), {"capitoli": []}, ic.componi(ic._voce(ISLANDA), "Islanda"), scala=0.5)
    for chiave in ("islanda", "grecia"):
        for i in range(4):
            v = _variante(chiave, i, passata=i != 2)
            vi.salva_variante({**v, "png": png} if i != 3 else {**v, "voce": None, "png": None})
    pdf = vi.foglio(["islanda", "grecia"])
    pagine = pypdf.PdfReader(str(pdf)).pages
    assert len(pagine) == 2
    testo = pagine[0].extract_text()
    assert "Islanda" in testo and "bocciata dal critico" in testo and "non riuscita" in testo.replace("\n", " ")


def test_scelte_e_approvazione(uscita):
    assert vi.leggi_scelte("islanda=b, grecia=A") == {"islanda": "B", "grecia": "A"}
    for sbagliata in ("islanda=E", "atlantide=A", "islanda"):
        with pytest.raises(ValueError):
            vi.leggi_scelte(sbagliata)
    vi.salva_variante(_variante("islanda", 1))
    fatte = vi.approva({"islanda": "B"})
    assert fatte == [{"chiave": "islanda", "lettera": "B", "nome": "La pulcinella di mare"}]
    voce = ic.carica_disegnate()["islanda"]
    assert voce["approvata"] and "Reykjavík" in voce["luoghi"] and voce["variante"] == "B"
    assert json.loads((uscita / "_icone_varianti" / "approvate.json").read_text())["islanda"]["nome"]
    # Viene prima delle disegnate al volo, e il motore la sceglie per un viaggio lì.
    ic._registra("un_geyser", {**ic._voce(ISLANDA), "nome": "Un geyser", "luoghi": ["Islanda"]}, None)
    icone = ic.icone_complete()
    assert list(icone).index("islanda") < list(icone).index("un_geyser")
    assert ic.scelta_del_motore(vi.brief_di("islanda"), icone)["icona"] == "islanda"
    with pytest.raises(ValueError):
        vi.salva_variante({**_variante("grecia", 0), "voce": None})
        vi.approva({"grecia": "A"})                                       # non riuscita: non si approva


def test_ripresa_e_mete_presenti(uscita):
    assert vi.mete_presenti() == [] and not vi.gia_fatta("islanda", "A")
    vi.salva_variante(_variante("islanda", 0))
    vi.salva_variante({**_variante("londra", 1), "voce": None})          # non riuscita: da rifare
    assert vi.gia_fatta("islanda", "A") and not vi.gia_fatta("londra", "B")
    assert vi.mete_presenti() == ["islanda"]
