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
    assert vi.leggi_scelte("islanda=b, andalusia=A+C") == {"islanda": "B", "andalusia": "AC"}
    for sbagliata in ("islanda=E", "atlantide=A", "islanda"):
        with pytest.raises(ValueError):
            vi.leggi_scelte(sbagliata)
    vi.salva_variante(_variante("islanda", 1))
    fatte = vi.approva({"islanda": "B"})
    assert fatte == [{"chiave": "islanda_b", "lettera": "B", "nome": "La pulcinella di mare", "dove": []}]
    voce = ic.carica_disegnate()["islanda_b"]
    assert voce["approvata"] and "Reykjavík" in voce["luoghi"] and voce["variante"] == "B" and voce["meta"] == "islanda"
    assert json.loads((uscita / "_icone_varianti" / "approvate.json").read_text())["islanda_b"]["nome"]
    # Viene prima delle disegnate al volo, e il motore la sceglie per un viaggio lì.
    ic._registra("un_geyser", {**ic._voce(ISLANDA), "nome": "Un geyser", "luoghi": ["Islanda"]}, None)
    icone = ic.icone_complete()
    assert list(icone).index("islanda_b") < list(icone).index("un_geyser")
    assert ic.scelta_del_motore(vi.brief_di("islanda"), icone)["icona"] == "islanda_b"
    # Una nuova scelta per la stessa meta prende il posto di quella di prima.
    vi.salva_variante(_variante("islanda", 2))
    vi.approva({"islanda": "C"})
    assert "islanda_b" not in ic.carica_disegnate() and "islanda_c" in ic.carica_disegnate()
    with pytest.raises(ValueError):
        vi.salva_variante({**_variante("grecia", 0), "voce": None})
        vi.approva({"grecia": "A"})                                       # non riuscita: non si approva


MEZQUITA = {**ISLANDA, "nome": "L'arco della Mezquita", "luoghi": ["Andalusia", "Spagna"], "titolo": "Andalusia"}


def test_piu_icone_per_meta_e_il_luogo_preciso(uscita):
    """La Mezquita solo per i viaggi che passano da Cordova: anche quando la sceglie Sonnet."""
    from schema.brief import Brief
    from tests.conftest import brief_dict

    for i, voce in ((0, MEZQUITA), (1, {**ISLANDA, "nome": "Il ventaglio", "luoghi": ["Andalusia"]})):
        senza_dove = {k: x for k, x in ic._voce(voce).items() if k != "dove"}    # bozze di prima di «dove»
        vi.salva_variante({**_variante("andalusia", i), "voce": senza_dove})
    client = ClientFinto(['{"dove": ["Cordova", "Córdoba"]}', '{"dove": []}'])     # le bozze di prima, senza «dove»
    fatte = vi.approva({"andalusia": "AB"}, client=client)
    assert [f["dove"] for f in fatte] == [["Cordova", "Córdoba"], []]

    def viaggio(*tappe):
        return Brief.model_validate({**brief_dict("and"), "tappe": [
            {"ordine": i + 1, "luogo": t, "notti": 2} for i, t in enumerate(tappe)]})

    icone = ic.icone_complete()
    assert ic.pertinente(icone["andalusia_a"], viaggio("Siviglia", "Córdoba"))
    assert not ic.pertinente(icone["andalusia_a"], viaggio("Siviglia", "Granada"))
    assert ic.pertinente(icone["andalusia_b"], viaggio("Siviglia", "Granada"))
    # Sonnet sceglie la Mezquita per un viaggio senza Cordova: il motore non la usa.
    scelta = ClientFinto(['{"icona": "andalusia_a", "titolo": "Andalusia"}'])
    esito = ic.prepara_pop(viaggio("Siviglia", "Granada"), {"capitoli": []}, scelta)
    assert esito["scelta"]["icona"] == "andalusia_b"
    assert "luogo preciso, si trova a: Cordova" in scelta.domande[0]["messages"][0]["content"]


def test_le_varianti_di_una_meta_si_parlano(uscita):
    """La seconda bozza sa cosa ha fatto la prima: fondo diverso, soggetto diverso."""
    seconda = {**ISLANDA, "nome": "Il maglione islandese", "fondo": "notte", "colore_anno": "#FFCB05"}
    client = ClientFinto([], [ISLANDA, {"cosa": "una pulcinella", "sicurezza": 9}, _giudizio(8),
                              seconda, {"cosa": "un maglione", "sicurezza": 9}, _giudizio(8)])
    fatte = vi.disegna_meta(client, "islanda", [0, 1])
    assert [f["voce"]["nome"] for f in fatte] == ["La pulcinella di mare", "Il maglione islandese"]
    disegni = [k for k in client.flussi if k["output_config"]["format"]["schema"] is ic.SCHEMA_ICONA]
    secondo = disegni[1]["messages"][0]["content"]
    assert "A: La pulcinella di mare su fondo rosso" in secondo and "fondo diverso" in secondo
    assert "«Islanda»" in secondo and "Reykjavík (2 notti)" in secondo


def test_regole_del_disegno():
    for frase in ("mai una scena", "TUK TUK", "niente rosa a Marrakech", "Mezquita solo se si passa da Cordova",
                  "Da 3 a 25 forme"):
        assert frase in ic.REGOLE + ic.REGOLA_LUOGO, frase
    assert "Madrid con Toledo e Segovia è «Madrid»" in ic.REGOLA_TITOLO
    assert "dove" in ic.SCHEMA_ICONA["required"]
    g = ic._giudizio_istruzioni("L'arco", "Andalusia", {"cosa": "un arco"}, "Siviglia (3 notti), Granada (2 notti)")
    assert "Le tappe del viaggio: Siviglia (3 notti)" in g


def test_titolo_del_motore_la_base_del_viaggio():
    b = vi.brief_di("madrid")
    assert ic._titolo_del_motore(b, {"luoghi": ["Spagna"]}) == "Madrid"
    assert ic._titolo_del_motore(vi.brief_di("thailandia"), {"luoghi": ["Thailandia"]}) == "Thailandia"


def test_ripresa_e_mete_presenti(uscita):
    assert vi.mete_presenti() == [] and not vi.gia_fatta("islanda", "A")
    vi.salva_variante(_variante("islanda", 0))
    vi.salva_variante({**_variante("londra", 1), "voce": None})          # non riuscita: da rifare
    assert vi.gia_fatta("islanda", "A") and not vi.gia_fatta("londra", "B")
    assert vi.mete_presenti() == ["islanda"]


def test_indicazione_di_chi_sceglie(uscita):
    client = ClientFinto([], [ISLANDA, {"cosa": "una paella", "sicurezza": 9}, _giudizio(8)])
    vi.disegna_variante(client, "barcellona", 1, extra="la paella, senza bandiera")
    prompt = client.flussi[0]["messages"][0]["content"]
    assert "chi sceglie le copertine chiede: la paella, senza bandiera" in prompt
    assert "TUK TUK sul tuk-tuk" in ic.REGOLE and "BANK" in ic.REGOLE


def test_dove_anche_se_sonnet_scrive_altro_dopo_il_json():
    client = ClientFinto(['{"dove": ["Cordova", "Córdoba"]}\n\nNota: {la Mezquita} è a Cordova.'])
    assert vi.dove_di(client, {"nome": "La Mezquita"}) == ["Cordova", "Córdoba"]
    assert client.domande[0]["output_config"]["format"]["schema"] is vi.SCHEMA_DOVE
    with pytest.raises(ValueError):
        vi.dove_di(ClientFinto(["non lo so", "boh"]), {"nome": "?"})
    assert ic.primo_json('{"icona": "fuji", "titolo": "Giappone"} e poi {altro}') == {"icona": "fuji", "titolo": "Giappone"}


def test_dove_deciso_a_mano_e_ripulito(uscita):
    assert vi.leggi_dove("grecia_a=Santorini|Mykonos; marocco_c=") == {"grecia_a": ["Santorini", "Mykonos"],
                                                                      "marocco_c": []}
    with pytest.raises(ValueError):
        vi.leggi_dove("grecia_a")
    piramide = {**ISLANDA, "nome": "La piramide di Kukulcán", "luoghi": ["Yucatán"]}
    cammello = {**ISLANDA, "nome": "Il dromedario", "luoghi": ["Marocco"]}
    vi.salva_variante({**_variante("messico", 0), "voce": {k: x for k, x in ic._voce(piramide).items() if k != "dove"}})
    vi.salva_variante({**_variante("marocco", 2), "voce": {k: x for k, x in ic._voce(cammello).items() if k != "dove"}})
    client = ClientFinto(['{"dove": ["Chichén Itzá", "Messico"]}'])           # «Messico»: un paese, via
    fatte = vi.approva({"messico": "A", "marocco": "C"}, client=client, dove={"marocco_c": []})
    assert {f["chiave"]: f["dove"] for f in fatte} == {"messico_a": ["Chichén Itzá"], "marocco_c": []}
    assert len(client.domande) == 1                                           # per il dromedario decide chi sceglie
    with pytest.raises(ValueError):
        vi.approva({"messico": "A"}, dove={"messico_b": []})                  # non è tra quelle approvate
