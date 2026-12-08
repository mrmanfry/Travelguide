"""La copertina «manifesto»: libreria delle icone, validazione, titolo, PDF, scelta e disegno al volo."""

import json
import types

import pypdf
import pytest

from schema.brief import Brief
from src import config
from src import copertina_pop as cp
from src import disegno_copertina as dc
from src import icona_copertina as ic
from src import scelta_copertina as sc
from tests.conftest import brief_dict, controlla_messages, controlla_stream_beta, risposta


def _brief(luogo, bid, nomi=("Elena",)):
    return Brief.model_validate({**brief_dict(bid), "tappe": [{"ordine": 1, "luogo": luogo, "notti": 3}],
                                 "viaggiatori": {"nomi": list(nomi)}})


def _progetto(chiave="taxi_new_york", titolo="New York"):
    return ic.componi(ic.carica_icone()[chiave], titolo)


@pytest.mark.parametrize("chiave", sorted(ic.carica_icone()))
def test_ogni_icona_della_libreria_valida(chiave):
    assert not cp.valida_pop(_progetto(chiave, "Prova"))


def test_validazione_colori_forme_e_scritte():
    base = _progetto()
    assert cp.valida_pop({**base, "fondo": "#00FF00"})                          # fuori dalla tavolozza
    assert cp.valida_pop({**base, "colore_titolo": "#2A7C86"})                  # quasi il fondo
    assert cp.valida_pop({**base, "forme": [{"tipo": "tracciato", "colore": "#111111", "d": "M10,10 l50,50 Z"}]})
    assert cp.valida_pop({**base, "forme": [{"tipo": "tracciato", "colore": "#111111",
                                             "d": 'M10,10 L50,50 Z"/><image href="file:///etc/passwd'}]})
    assert cp.valida_pop({**base, "forme": [{"tipo": "cerchio", "colore": "#111111", "n": [250, 100, 20]}]})
    assert cp.valida_pop({**base, "forme": [{"tipo": "testo", "colore": "#111111", "n": [100, 50, 10],
                                             "testo": "NEW YORK"}]})                # il nome del luogo, no
    assert cp.valida_pop({**base, "forme": [{"tipo": "testo", "colore": "#111111", "n": [100, 50, 10],
                                             "testo": "<b>"}]})
    assert cp.valida_pop({**base, "forme": base["forme"] * 4})                  # troppe forme
    assert not cp.valida_pop({**base, "forme": [{"tipo": "rettangolo", "colore": "#111111", "n": [10, 10, 50, 50]}]})


def test_colore_delle_scritte_piccole_si_legge():
    for chiave in ic.carica_icone():
        p = _progetto(chiave)
        assert cp.contrasto(cp.colore_testo(p), p["fondo"]) >= 4.5


@pytest.mark.parametrize("titolo, righe", [("New York", 1), ("Giappone", 1), ("Monaco di Baviera", 2),
                                           ("Costa Amalfitana e Cilento", 3), ("Llanfairpwllgwyngyll", 1)])
def test_il_titolo_sta_nella_riga(titolo, righe):
    r, corpo = cp.impagina_titolo(titolo)
    assert len(r) == righe and " ".join(r) == titolo.upper()
    assert all(cp.larghezza_em(x) * corpo * cp.PT <= cp.LARGHEZZA_TITOLO + 0.01 for x in r)
    assert corpo <= cp.CORPO_MAX[righe]


def test_fronte_in_pdf_a5_con_i_font_dentro(tmp_path):
    b = _brief("New York", "ny")
    f = cp.scrivi_copertina(b, {"capitoli": []}, 0, _progetto(), tmp_path / "fronte.pdf", solo_fronte=True)
    pag = pypdf.PdfReader(str(f)).pages
    assert len(pag) == 1
    assert [round(float(v) / 72 * 25.4) for v in pag[0].mediabox[2:]] == [148, 210]
    testo = pag[0].extract_text().replace(" ", "").upper()
    assert "NEWYORK" in testo and "PERELENA" in testo and str(b.date.inizio.year) in testo
    font = {str(v.get_object()["/BaseFont"]) for v in pag[0]["/Resources"]["/Font"].values()}
    assert any("Archivo-pesante-Heavy" in x for x in font)   # il titolo è in Archivo Black, dentro il PDF


def test_coperta_il_titolo_non_si_vede(tmp_path):
    b = _brief("New York", "ny")
    f = cp.scrivi_copertina(b, {"capitoli": []}, 0, _progetto(), tmp_path / "c.pdf", solo_fronte=True, coperto=True)
    assert "NEWYORK" not in pypdf.PdfReader(str(f)).pages[0].extract_text().replace(" ", "").upper()


@pytest.mark.parametrize("dorso, sul_dorso", [(4.0, False), (9.0, True)])
def test_copertina_distesa_e_dorso(tmp_path, dorso, sul_dorso):
    from src.copertina_illustrata import scrivi_copertina

    b = _brief("New York", "ny")
    f = scrivi_copertina(b, {"capitoli": []}, dorso, _progetto(), tmp_path / "copertina.pdf")  # passa dalla porta comune
    pag = pypdf.PdfReader(str(f)).pages[0]
    larga, alta = (float(v) / 72 * 25.4 for v in pag.mediabox[2:])
    assert abs(larga - (2 * 148 + dorso + 2 * 3.175)) < 0.05 and abs(alta - (210 + 2 * 3.175)) < 0.05
    assert "non esiste in nessun'altra copia" in pag.extract_text().replace("\n", " ")
    # Sul dorso si scrive solo se è abbastanza largo da non finire storto sulla piega.
    import pypdfium2 as pdfium

    documento = pdfium.PdfDocument(str(f))
    try:
        pt = 72 / 25.4
        sx = (3.175 + 148) * pt
        dorso_testo = documento[0].get_textpage().get_text_bounded(sx, 0, sx + dorso * pt, alta * pt)
    finally:
        documento.close()
    assert bool(dorso_testo.strip()) == sul_dorso


class ClientFinto:
    """Risponde alle scelte (messages.create, una per chiamata) e al disegno (beta.messages.stream)."""

    def __init__(self, scelte, disegno=()):
        self.scelte, self.coda, self.flussi, self.domande = list(scelte), list(disegno), [], []
        self.messages = types.SimpleNamespace(create=self._create)
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=self._stream))

    def _create(self, **kw):
        controlla_messages(kw)
        self.domande.append(kw)
        return risposta(self.scelte.pop(0), model=kw["model"])

    def _stream(self, **kw):
        controlla_stream_beta(kw)
        self.flussi.append(kw)
        dati = self.coda.pop(0)

        class Flusso:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def get_final_message(s):
                return risposta(json.dumps(dati))

        return Flusso()


def test_scelta_dalla_libreria(uscita):
    b = _brief("Tokyo", "tokyo")
    client = ClientFinto(['{"icona": "fuji", "titolo": "Giappone"}'])
    p = sc.prepara_copertina(b, {"capitoli": []}, client=client)
    assert p["stile"] == "pop" and p["titolo"] == "Giappone" and p["nome"].startswith("Il monte Fuji")
    d = json.loads(sc.file_copertina("tokyo").read_text())
    assert d["stile"] == "pop" and d["scelto_da"] == ic.MODELLO and not client.flussi
    assert sc.progetto_copertina("tokyo") == p
    # Il modello sceglie un'icona che non c'è: decide il motore.
    sc.prepara_copertina(b, {"capitoli": []}, rifai=True, client=ClientFinto(['{"icona": "colosseo", "titolo": "Roma"}']))
    d = json.loads(sc.file_copertina("tokyo").read_text())
    assert d["scelta"] == {"icona": "fuji", "titolo": "Tokyo"} and d["scelto_da"] == "motore"


def _forma(tipo, colore, n=(), d="", testo=""):
    return {"tipo": tipo, "colore": colore, "n": list(n), "d": d, "testo": testo}


GONDOLA = {"nessuno": False, "nome": "La gondola", "luoghi": ["Venezia", "Veneto"], "tratti": "lo scafo nero ricurvo",
           "titolo": "Venezia", "fondo": "rosso", "colore_titolo": "#FFF8EE", "colore_anno": "#1F2A44",
           "forme": [_forma("tracciato", "#1E1A16", d="M20,140 Q100,175 185,120 L180,135 Q100,190 25,150 Z"),
                     _forma("rettangolo", "#C8372D", (90, 120, 30, 16, 4)),
                     _forma("linea", "#1E1A16", (150, 60, 120, 150, 4)),
                     _forma("cerchio", "#F2C230", (40, 40, 14))]}


def test_icona_disegnata_al_volo(uscita):
    rotta = {**GONDOLA, "forme": [_forma("tracciato", "#1E1A16", d="M20,140 l50,10 Z")]}
    client = ClientFinto(['{"icona": null, "titolo": "Venezia"}'], [
        rotta,                                                   # giro 1: non passa la validazione
        GONDOLA, {"cosa": "una banana", "sicurezza": 2},       # giro 2: il lettore non la riconosce
        {"sembra": "una banana", "riconoscibile": False, "voto": 5, "problemi": ["la prua è troppo corta"]},
        GONDOLA, {"cosa": "una gondola", "sicurezza": 9},
        {"sembra": "una gondola", "riconoscibile": True, "voto": 9, "problemi": []},
    ])
    ven = _brief("Venezia", "ven")
    p = sc.prepara_copertina(ven, {"capitoli": []}, client=client)
    assert p and p["stile"] == "pop" and p["titolo"] == "Venezia" and p["fondo"] == cp.FONDI["rosso"]
    d = json.loads(sc.file_copertina("ven").read_text())
    assert d["scelta"]["icona"] == "la_gondola" and len(d["disegno"]["giri"]) == 3
    assert (uscita / "_copertine" / "icona_la_gondola.png").exists()
    assert sorted(f.name for f in (uscita / "ven" / "copertina_giri").iterdir()) == ["icona_giro_2.png", "icona_giro_3.png"]
    # Il lettore alla cieca: conversazione nuova, sforzo basso, e non sa cosa doveva essere.
    ciechi = [k for k in client.flussi if k["output_config"]["format"]["schema"] is ic.SCHEMA_SOGGETTO]
    assert len(ciechi) == 2 and all(len(k["messages"]) == 1 and k["output_config"]["effort"] == "low" for k in ciechi)
    assert "gondola" not in json.dumps(ciechi[0]["messages"][0]["content"][1]).lower()
    # Il disegnatore, al terzo giro, ha visto l'immagine del secondo.
    disegni = [k for k in client.flussi if k["output_config"]["format"]["schema"] is ic.SCHEMA_ICONA]
    assert any(m["role"] == "user" and isinstance(m["content"], list) and m["content"][0]["type"] == "image"
               for m in disegni[-1]["messages"])
    # Il libro dopo, nello stesso posto, la riusa senza ridisegnare.
    assert ic.scelta_del_motore(ven, ic.icone_complete())["icona"] == "la_gondola"


def test_senza_icona_torna_la_sagoma_senza_un_secondo_disegno(uscita):
    m = _brief("Monaco di Baviera", "monaco")
    client = ClientFinto(['{"icona": null, "titolo": "Monaco di Baviera"}',
                          '{"soggetto": "frauenkirche", "atmosfera": "sera", "titolo": "Monaco di Baviera"}'],
                         [{**GONDOLA, "nessuno": True}])
    p = sc.prepara_copertina(m, {"capitoli": []}, client=client)
    assert p and p.get("stile") is None and p["titolo"] == "Monaco di Baviera"   # la copertina illustrata
    assert len(client.flussi) == 1                                                # solo il disegno dell'icona
    d = json.loads(sc.file_copertina("monaco").read_text())
    assert d["scelta"]["soggetto"] == "frauenkirche" and d["icona"]["scelta"]["icona"] is None


def test_stile_illustrato_dalla_configurazione(uscita, monkeypatch):
    monkeypatch.setattr(config, "COPERTINA_STILE", "illustrata")
    p = sc.prepara_copertina(_brief("Lisbona", "lis"), {"capitoli": []})
    assert p and p.get("stile") is None and p["sagome"]


def test_ogni_fondo_ha_un_titolo_che_si_legge():
    for fondo, inchiostri in cp.abbinamenti().items():
        assert inchiostri, fondo
        p = {"fondo": cp.FONDI[fondo], "colore_titolo": cp.INCHIOSTRI[inchiostri[0]],
             "colore_anno": cp.INCHIOSTRI[inchiostri[-1]]}
        assert cp.contrasto(cp.colore_testo(p), p["fondo"]) >= 4.0, fondo   # 4,5 dove si può; il rosso pieno arriva a 4,1


def test_icone_con_un_fondo_che_non_ce_piu_si_ridisegnano(uscita):
    vecchia = {**ic.carica_icone()["fuji"], "nome": "La Tour Eiffel", "luoghi": ["Parigi"], "fondo": "#9FCFEA"}
    ic._registra("la_tour_eiffel", vecchia, None)
    assert "la_tour_eiffel" in ic.carica_disegnate() and "la_tour_eiffel" not in ic.icone_complete()


def test_il_riquadro_e_quello_del_disegno_non_dei_punti_di_controllo():
    arco = [{"tipo": "tracciato", "colore": "#111111", "d": "M10,100 Q100,0 190,100 Z"}]
    x0, y0, x1, y1 = cp.riquadro_icona(arco)
    assert (x0, x1, y1) == (10, 190, 100) and 49 <= y0 <= 51     # la curva arriva a 50, il controllo è a 0
    assert cp.riquadro_icona([{"tipo": "cerchio", "colore": "#111111", "n": [100, 150, 20]}]) == (80, 130, 120, 170)
    fuji = cp.riquadro_icona(ic.carica_icone()["fuji"]["forme"])
    assert fuji[0] == 14 and fuji[2] == 186 and fuji[1] == 36 and fuji[3] == 170


def _giudizio(voto, problemi=()):
    return {"sembra": "una gondola", "riconoscibile": voto >= 6, "voto": voto, "problemi": list(problemi)}


@pytest.mark.parametrize("voto_rifinitura, tenuta", [(9, 2), (8, 2), (7, 1)])
def test_passa_con_difetti_un_giro_di_rifinitura(uscita, monkeypatch, voto_rifinitura, tenuta):
    monkeypatch.setattr(config, "COPERTINA_RIFINITURE", 1)     # spenta di solito: qui si prova che funziona
    seconda = {**GONDOLA, "fondo": "cobalto", "colore_titolo": "#FFCB05", "colore_anno": "#FFF8EE"}
    client = ClientFinto(['{"icona": null, "titolo": "Venezia"}'], [
        GONDOLA, {"cosa": "una gondola", "sicurezza": 9}, _giudizio(8, ["la prua è corta"]),   # passa, con difetti
        seconda, {"cosa": "una gondola", "sicurezza": 9},                                     # la rifinitura:
        _giudizio(voto_rifinitura, ["l'arco è un po' vuoto"]),     # altri ritocchi, ma una rifinitura basta
    ])
    p = sc.prepara_copertina(_brief("Venezia", "ven"), {"capitoli": []}, client=client)
    assert len(client.flussi) == 6 and not client.coda          # due giri, poi basta
    assert p["fondo"] == (cp.FONDI["cobalto"] if tenuta == 2 else cp.FONDI["rosso"])
    disegni = [k for k in client.flussi if k["output_config"]["format"]["schema"] is ic.SCHEMA_ICONA]
    testi = [x.get("text", "") for m in disegni[1]["messages"] if m["role"] == "user" and isinstance(m["content"], list)
             for x in m["content"] if isinstance(x, dict)]
    assert any("Rifinisci" in t for t in testi)


def test_passa_senza_difetti_si_ferma(uscita):
    client = ClientFinto(['{"icona": null, "titolo": "Venezia"}'], [
        GONDOLA, {"cosa": "una gondola", "sicurezza": 9}, _giudizio(8)])
    assert sc.prepara_copertina(_brief("Venezia", "ven"), {"capitoli": []}, client=client)
    assert len(client.flussi) == 3


def test_ridisegna_anche_se_c_e_gia(uscita):
    ic._registra("la_gondola", {**ic._voce(GONDOLA), "fondo": cp.FONDI["verde"], "colore_titolo": "#FFF8EE"}, None)
    client = ClientFinto([], [GONDOLA, {"cosa": "una gondola", "sicurezza": 9}, _giudizio(9)])
    p = sc.prepara_copertina(_brief("Venezia", "ven"), {"capitoli": []}, client=client, ridisegna=True)
    assert p["fondo"] == cp.FONDI["rosso"] and not client.domande            # nessuna scelta: dritto al disegno
    assert list(ic.carica_disegnate()) == ["la_gondola"]                     # ha preso il posto della vecchia
    assert ic.carica_disegnate()["la_gondola"]["fondo"] == cp.FONDI["rosso"]


def test_di_solito_niente_rifinitura(uscita):
    client = ClientFinto(['{"icona": null, "titolo": "Venezia"}'], [
        GONDOLA, {"cosa": "una gondola", "sicurezza": 9}, _giudizio(8, ["la prua è corta"])])
    assert sc.prepara_copertina(_brief("Venezia", "ven"), {"capitoli": []}, client=client)
    assert len(client.flussi) == 3                              # passa al primo giro, e resta quella


def test_vince_la_libreria_sulle_icone_disegnate(uscita):
    disegnata = {**ic._voce(GONDOLA), "nome": "La Tour Eiffel", "luoghi": ["Parigi"], "fondo": cp.FONDI["cobalto"],
                 "colore_titolo": "#FFCB05", "colore_anno": "#FFF8EE"}
    ic._registra("la_tour_eiffel", disegnata, None)
    icone = ic.icone_complete()
    assert "tour_eiffel" in icone and "la_tour_eiffel" not in icone
    assert ic.scelta_del_motore(_brief("Parigi", "par"), icone)["icona"] == "tour_eiffel"



def test_il_critico_sa_dove_va_il_libro():
    """Il lettore alla cieca dice cosa vede, non dove; il critico sa la meta e non chiede bandiere."""
    assert "luogo" not in ic.CIECO and "Cosa raffigura" in ic.CIECO
    g = ic._giudizio_istruzioni("Il cammello", "Marocco", {"cosa": "un cammello", "sicurezza": 9})
    assert "sa già che è una guida di Marocco" in g and "Dubai" in g and "bandiere" in g
    assert "un cammello" in g
    assert "Niente bandiere" in ic.REGOLE
    assert ic._visto({"luogo": "Venezia"}) == "Venezia"          # i giri salvati prima


def test_confronto_dei_luoghi_a_parole_intere():
    from tests.conftest import brief_dict

    def viaggio(*tappe):
        return Brief.model_validate({**brief_dict("v"), "tappe": [
            {"ordine": i + 1, "luogo": t, "notti": 2} for i, t in enumerate(tappe)]})

    lofoten = {"dove": ["Reine", "Å", "Svolvær"], "luoghi": ["Norvegia"]}
    assert not ic.pertinente(lofoten, viaggio("Barcellona"))            # «Å» non è «a» dentro ogni nome
    assert ic.pertinente(lofoten, viaggio("Oslo", "Svolvaer"))
    assert ic.pertinente({"dove": ["Cordova", "Córdoba"]}, viaggio("Siviglia", "Cordoba"))
    assert not ic.pertinente({"dove": ["Roma"]}, viaggio("Romania"))


def test_meta_fuori_libreria_stesse_regole(uscita):
    """Un cliente va a Cracovia: niente in libreria, l'icona si disegna con le stesse regole delle varianti."""
    from tests.conftest import brief_dict

    cracovia = Brief.model_validate({**brief_dict("crac"), "tappe": [
        {"ordine": 1, "luogo": "Cracovia", "notti": 4}, {"ordine": 2, "luogo": "Wieliczka", "notti": 0}]})
    drago = {**GONDOLA, "nome": "Il drago del Wawel", "luoghi": ["Polonia", "Cracovia"],
             "dove": ["Cracovia", "Polonia"], "titolo": "Cracovia"}
    client = ClientFinto(['{"icona": null, "titolo": "Cracovia"}'],
                         [drago, {"cosa": "un drago", "sicurezza": 8}, _giudizio(8)])
    p = sc.prepara_copertina(cracovia, {"capitoli": []}, client=client)
    assert p and p["titolo"] == "Cracovia"
    disegno = client.flussi[0]["messages"][0]["content"]
    for regola in ("mai una scena", "TUK TUK sul tuk-tuk", "niente rosa a Marrakech", "Mezquita solo se si passa da Cordova",
                   "Madrid con Toledo e Segovia è «Madrid»", "Cracovia (4 notti)", "Niente bandiere"):
        assert regola in disegno, regola
    critico = next(k for k in client.flussi if k["output_config"]["format"]["schema"] is not ic.SCHEMA_ICONA
                   and k["output_config"]["format"]["schema"] is not ic.SCHEMA_SOGGETTO)
    assert "Le tappe del viaggio: Cracovia (4 notti)" in critico["messages"][0]["content"][1]["text"]
    # «Polonia» e «Cracovia» erano anche tra i luoghi: il drago resta legato a Cracovia (non si svuota).
    salvata = ic.carica_disegnate()["il_drago_del_wawel"]
    assert salvata["dove"] == ["Cracovia", "Polonia"] or salvata["dove"] == ["Cracovia"]


def test_il_soggetto_e_il_motivo_del_viaggio():
    prompt = ic._istruzioni(_brief("Reykjavík", "isl"), {"capitoli": []}, ic.carica_icone())
    assert "il motivo per cui si va in quel posto" in prompt
