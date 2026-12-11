"""Il libro in PDF e il libro stampato: copertina, pagine, preventivo, ordine, stato."""

import hashlib
import hmac
import json
from pathlib import Path

import pypdf
import pytest

from src import lulu
from src import ordini_stampa as o
from src import scelta_copertina as sc
from schema.brief import Brief
from src.pdf import STAMPA_DIR, scrivi_pdf
from tests.conftest import brief_dict

INDIRIZZO = {"name": "Mario Rossi", "street1": "Via Nazionale 1", "city": "Roma", "postcode": "00184",
             "state_code": "RM", "country_code": "it", "phone_number": "+39 06 1234567", "email": "x@y"}


def mm(pagina):
    return [round(float(v) / 72 * 25.4, 1) for v in pagina.mediabox[2:]]


@pytest.fixture
def con_copertina(uscita, brief):
    p = sc.prepara_copertina(brief, {"capitoli": []})  # Lisbona → il pastel de nata, scelta del motore
    assert p and p["stile"] == "pop"
    return brief


def test_pdf_comincia_con_la_copertina(con_copertina, libro, tmp_path):
    r = pypdf.PdfReader(str(scrivi_pdf(con_copertina, libro, tmp_path / "libro.pdf")))
    assert [round(x) for x in mm(r.pages[0])] == [148, 210]
    assert "LISBONA" in r.pages[0].extract_text().replace(" ", "").upper()
    assert len(r.outline) >= 3  # i segnalibri sopravvivono all'aggiunta della copertina


@pytest.mark.parametrize("costo, prezzo", [(17.28, 23.90), (17.90, 23.90), (18.95, 25.90), (0.0, 6.90)])
def test_prezzo_pulito(costo, prezzo):
    assert o.prezzo_pulito(costo, ricarico=6) == prezzo


def test_firma_dei_webhook_lulu(monkeypatch):
    monkeypatch.setenv("LULU_CLIENT_KEY", "chiave-di-prova")
    monkeypatch.setenv("LULU_CLIENT_SECRET", "segreto-di-prova")
    corpo = b'{"topic":"PRINT_JOB_STATUS_CHANGED","data":{}}'
    f = hmac.new(b"segreto-di-prova", corpo, hashlib.sha256).hexdigest()
    assert lulu.firma_valida(corpo, f)
    assert not lulu.firma_valida(corpo, "00" * 32) and not lulu.firma_valida(corpo, "")
    assert not lulu.firma_valida(corpo + b" ", f)


def test_indirizzo_pulito():
    pulito = lulu.indirizzo_pulito(INDIRIZZO)
    assert pulito["country_code"] == "IT" and "email" not in pulito
    with pytest.raises(ValueError):
        lulu.indirizzo_pulito({"name": "x"})


def _lulu_finto(monkeypatch, creati):
    monkeypatch.setattr(lulu, "spedizioni", lambda ind, p: [
        {"level": "MAIL", "min_delivery_date": "2026-09-25", "max_delivery_date": "2026-10-02", "traceable": False},
        {"level": "EXPRESS", "min_delivery_date": "2026-09-08", "max_delivery_date": "2026-09-10", "traceable": True}])
    monkeypatch.setattr(lulu, "costo", lambda ind, p, liv: {"total_cost_incl_tax": {"MAIL": "11.04", "EXPRESS": "31.50"}[liv]})
    monkeypatch.setattr(lulu, "dorso_mm", lambda p: 5.4)
    monkeypatch.setattr(lulu, "crea_ordine", lambda **k: (creati.append(k), {"id": 4242, "status": {"name": "CREATED"}})[1])


def test_preventivo_date_e_pagine(con_copertina, monkeypatch, tmp_path):
    _lulu_finto(monkeypatch, [])
    monkeypatch.setattr(o, "conta_pagine", lambda pdf: 85)  # 84 pagine di libro + la copertina
    prev = o.preventivo(con_copertina, tmp_path / "libro.pdf", INDIRIZZO)
    assert prev["pagine"] == 84  # la copertina del PDF non si stampa come pagina interna
    # Partenza il 18 settembre: arriva in tempo solo l'EXPRESS.
    assert {x["livello"]: x["in_tempo"] for x in prev["opzioni"]} == {"MAIL": False, "EXPRESS": True}
    assert all(str(x["prezzo_eur"]).endswith(".9") for x in prev["opzioni"])


def test_preventivo_libro_troppo_corto(con_copertina, monkeypatch, tmp_path):
    _lulu_finto(monkeypatch, [])
    monkeypatch.setattr(o, "conta_pagine", lambda pdf: 20)
    with pytest.raises(ValueError):
        o.preventivo(con_copertina, tmp_path / "libro.pdf", INDIRIZZO)


def test_ordine_file_idempotenza_e_stato(con_copertina, libro, monkeypatch):
    creati, pubblicato = [], []
    _lulu_finto(monkeypatch, creati)
    b = con_copertina
    ric = {"ordine_id": "cs_test_1", "indirizzo": INDIRIZZO, "livello": "EXPRESS", "email_contatto": "noi@esempio.it"}
    d = o.ordina(b, libro, ric, lambda nome: f"https://motore/stampa-file/{b.brief_id}/{nome}?firma=x",
                 lambda: pubblicato.append(1))
    assert pubblicato == [1] and len(creati) == 1 and creati[0]["riferimento"] == f"{b.brief_id}.cs_test_1"
    assert Path(d["file"]["interno"]).exists() and Path(d["file"]["copertina"]).exists()
    assert d["file"]["pagine"] % 2 == 0
    # La copertina di stampa è distesa (retro, dorso, fronte) con l'abbondanza.
    w, h = mm(pypdf.PdfReader(d["file"]["copertina"]).pages[0])
    assert abs(w - (2 * 148 + 5.4 + 2 * 3.175)) < 0.6 and abs(h - (210 + 2 * 3.175)) < 0.6
    # Lo stesso ordine due volte non si stampa due volte.
    o.ordina(b, libro, ric, lambda n: "u", lambda: None)
    assert len(creati) == 1
    # Lo stato arriva da Lulu e il sito vede solo quello che può mostrare.
    job, ordine = o.aggiorna_da_lulu({
        "external_id": f"{b.brief_id}.cs_test_1",
        "status": {"name": "SHIPPED", "changed": "2026-09-10T10:00:00Z", "line_item_statuses": [
            {"messages": {"tracking_urls": ["https://track/1"], "carrier_name": "DHL", "tracking_id": "T1"}}]},
        "estimated_shipping_dates": {"arrival_min": "2026-09-12", "arrival_max": "2026-09-14"}})
    pub = o.ordine_pubblico(ordine)
    assert job == b.brief_id and pub["ordine"]["stato"] == "SHIPPED" and pub["ordine"]["tracking"][0]["corriere"] == "DHL"
    assert "Mario" not in json.dumps(pub)
    assert o.aggiorna_da_lulu({"external_id": "../etc.x"}) is None


def test_ordine_senza_email_valida(con_copertina, libro, monkeypatch):
    _lulu_finto(monkeypatch, [])
    monkeypatch.setattr(o.config, "STAMPA_EMAIL", "")
    with pytest.raises(ValueError):
        o.ordina(con_copertina, libro, {"ordine_id": "x", "indirizzo": INDIRIZZO, "livello": "MAIL",
                                         "email_contatto": "non-una-email"}, lambda n: "u")


def test_il_titolo_del_libro_ha_le_sue_regole():
    # Il titolo del libro è quello dell'introduzione. Senza regole il modello
    # tornava sempre a «senza fretta» (Monaco, poi la luna di miele in Giappone).
    from tests.conftest import ENGINE

    outline = (ENGINE / "prompts" / "outline_system.md").read_text(encoding="utf-8")
    capitolo = (ENGINE / "prompts" / "chapter_system.md").read_text(encoding="utf-8")
    assert "TITOLO DEL LIBRO" in outline and "«senza fretta»" in outline
    assert "Niente nomi dei viaggiatori" in outline
    assert "TITOLO DEL LIBRO" in capitolo and "«senza fretta»" in capitolo


def test_lulu_sceglie_ambiente_e_chiavi_ordine_per_ordine(monkeypatch):
    # Un pagamento di prova va in sandbox, uno vero in produzione: mai un
    # interruttore unico per tutto il motore.
    monkeypatch.setenv("LULU_CLIENT_KEY", "k-sandbox")
    monkeypatch.setenv("LULU_CLIENT_SECRET", "s-sandbox")
    monkeypatch.setenv("LULU_PRODUZIONE_CLIENT_KEY", "k-vera")
    monkeypatch.setenv("LULU_PRODUZIONE_CLIENT_SECRET", "s-vera")
    monkeypatch.setenv("LULU_AMBIENTE", "produzione")  # il vecchio interruttore non conta più
    assert lulu.ambiente() == "sandbox" and lulu._base() == "https://api.sandbox.lulu.com"
    assert lulu._chiavi() == ("k-sandbox", "s-sandbox")
    with lulu.con_ambiente("produzione"):
        assert lulu._base() == "https://api.lulu.com" and lulu._chiavi() == ("k-vera", "s-vera")
    assert lulu.ambiente() == "sandbox"
    for sbagliato in ("live", "test", "", None):
        with pytest.raises(ValueError):
            lulu.ambiente_valido(sbagliato)
    # Il webhook arriva firmato col segreto dell'ambiente in cui è iscritto.
    corpo = b'{"topic":"PRINT_JOB_STATUS_CHANGED"}'
    for segreto in (b"s-sandbox", b"s-vera"):
        assert lulu.firma_valida(corpo, hmac.new(segreto, corpo, hashlib.sha256).hexdigest())
    assert not lulu.firma_valida(corpo, hmac.new(b"altro", corpo, hashlib.sha256).hexdigest())


def test_ordine_in_produzione_senza_chiavi_vere_si_ferma(monkeypatch):
    monkeypatch.setenv("LULU_CLIENT_KEY", "k-sandbox")
    monkeypatch.setenv("LULU_CLIENT_SECRET", "s-sandbox")
    monkeypatch.delenv("LULU_PRODUZIONE_CLIENT_KEY", raising=False)
    monkeypatch.delenv("LULU_PRODUZIONE_CLIENT_SECRET", raising=False)
    with lulu.con_ambiente("produzione"), pytest.raises(RuntimeError, match="LULU_PRODUZIONE_CLIENT_KEY"):
        lulu._chiavi()


def test_aggiornamenti_di_un_ordine_precedente_ignorati(uscita, brief):
    # La prova in sandbox continua a mandare aggiornamenti dopo che è partita la
    # copia vera: non devono scrivere il loro stato su quello dell'ordine vero.
    o._scrivi_ordine(brief.brief_id, {"ordine_id": "admin-2", "stati": [],
                                      "lulu": {"id": 900, "stato": "PRODUCTION_DELAYED", "ambiente": "produzione"}})
    vecchio = {"id": 375126, "external_id": f"{brief.brief_id}.admin-1", "status": {"name": "CANCELED"}}
    assert o.aggiorna_da_lulu(vecchio) is None
    assert o.aggiorna_da_lulu({**vecchio, "external_id": f"{brief.brief_id}.admin-2"}) is None  # altro ordine Lulu
    assert o.leggi_ordine(brief.brief_id)["lulu"]["stato"] == "PRODUCTION_DELAYED"
    _, ordine = o.aggiorna_da_lulu({"id": 900, "external_id": f"{brief.brief_id}.admin-2",
                                    "status": {"name": "IN_PRODUCTION"}})
    assert ordine["lulu"]["stato"] == "IN_PRODUCTION"


def test_interno_di_stampa_niente_testo_nella_zona_del_taglio(brief, libro, tmp_path):
    # Il controllo fatto a mano sul libro di Elena, reso automatico: formato con
    # l'abbondanza, corpo a 14/17 mm speculari, e nessun carattere a meno di
    # 4 mm dal taglio (i numeri delle linguette stavano a 2,5 mm).
    import pypdfium2 as pdfium

    from src.pdf import scrivi_pdf_stampa

    percorso, pagine = scrivi_pdf_stampa(brief, libro, tmp_path / "interno.pdf")
    assert pagine % 2 == 0
    doc = pdfium.PdfDocument(str(percorso))
    linguette = 0
    for i in range(len(doc)):
        p = doc[i]
        assert [round(v * 25.4 / 72, 2) for v in p.get_size()] == [154.35, 216.35]
        tp = p.get_textpage()
        for c in range(tp.count_chars()):
            if not tp.get_text_range(c, 1).strip():
                continue
            l, b, r, t = (v * 25.4 / 72 for v in tp.get_charbox(c))  # origine sul taglio
            vicino = min(l, 148 - r, b, 210 - t)
            assert vicino >= 4.0, f"pagina {i + 1}: carattere a {vicino:.1f} mm dal taglio"
            linguette += min(l, 148 - r) < 8
    assert linguette  # le linguette ci sono, e stanno dentro


def test_diario_un_giorno_per_pagina_con_il_luogo_giusto(brief):
    from src.pdf import DIARIO_MAX_GIORNI, giorni_del_diario

    # Lisbona, dal 18 al 21 settembre 2026: tre notti, quattro giorni.
    assert giorni_del_diario(brief) == [
        ("Venerdì 18 settembre", "Lisbona"), ("Sabato 19 settembre", "Lisbona"),
        ("Domenica 20 settembre", "Lisbona"), ("Lunedì 21 settembre", "Il ritorno")]
    # Senza date: le notti più il giorno del ritorno.
    senza = Brief.model_validate(brief_dict(date={"inizio": None, "fine": None}))
    assert [g for g, _ in giorni_del_diario(senza)] == ["Giorno 1", "Giorno 2", "Giorno 3", "Giorno 4"]
    # Date e notti che non tornano: niente luogo, piuttosto che un luogo sbagliato.
    storto = Brief.model_validate(brief_dict(date={"inizio": "2026-09-18", "fine": "2026-09-24"}))
    assert len(giorni_del_diario(storto)) == 7 and all(dove == "" for _, dove in giorni_del_diario(storto))
    lungo = Brief.model_validate(brief_dict(date={"inizio": "2026-09-01", "fine": "2026-10-30"}))
    assert len(giorni_del_diario(lungo)) == DIARIO_MAX_GIORNI


def test_libro_con_le_vostre_pagine_e_testo_piu_grande(brief, libro):
    from src.pdf import costruisci_html

    h = costruisci_html(brief, libro)
    assert h.count('class="diario-giorno"') == 4 and h.count('class="diario-ricordi"') == 2
    assert 'href="#diario"' in h and h.index('id="diario"') < h.index('class="colophon"')
    css = (STAMPA_DIR / "libro.css").read_text(encoding="utf-8")
    assert "font-size: 11.5pt;" in css and "line-height: 1.5;" in css


def test_anteprima_di_stampa_senza_ordine(con_copertina, libro, monkeypatch):
    # «Rifai i PDF»: i file di stampa rifatti accanto a quelli degli ordini, con
    # il controllo automatico, e nessun ordine a Lulu.
    creati = []
    _lulu_finto(monkeypatch, creati)
    dati = o.prepara_anteprima(con_copertina, libro)
    d = o.cartella(con_copertina.brief_id)
    assert (d / "anteprima-interno.pdf").exists() and (d / "anteprima-copertina.pdf").exists()
    assert not (d / "interno.pdf").exists() and creati == []
    # Il libro finto ha 20 pagine: l'unica cosa che il controllo deve segnalare
    # è che per la brossura ne servono almeno 32.
    falliti = [c["nome"] for c in dati["controllo"]["controlli"] if not c["ok"]]
    assert falliti == ["Numero di pagine"], dati["controllo"]
    assert o.leggi_anteprima(con_copertina.brief_id)["pagine"] == dati["pagine"]


def test_il_controllo_trova_il_testo_sul_taglio(tmp_path):
    # Un interno con un numero a 2 mm dal bordo: il controllo deve dirlo.
    from weasyprint import HTML

    from src.controllo_stampa import controlla

    css = ("@page{size:148mm 210mm;margin:20mm;bleed:3.175mm}"
           ".n{position:absolute;left:-18mm;top:80mm;font-size:6pt}")
    HTML(string=f"<style>{css}</style>" + "<p>testo</p><p class='n'>IV</p>" + "<p style='break-before:page'>x</p>" * 33
         ).write_pdf(tmp_path / "i.pdf")
    HTML(string="<style>@page{size:306.21mm 216.35mm;margin:0}</style><p style='margin:30mm'>Titolo</p>"
         ).write_pdf(tmp_path / "c.pdf")
    esito = controlla(tmp_path / "i.pdf", tmp_path / "c.pdf", 3.86)
    taglio = next(c for c in esito["controlli"] if c["nome"] == "Testo lontano dal taglio (interno)")
    assert esito["esito"] == "da_guardare" and not taglio["ok"] and "IV"[0] in taglio["dettaglio"]
