"""I campi della scheda che prima si perdevano: tipo di tappa, punto di partenza, orari."""

import json

import pytest

from schema.brief import Brief, orario
from src.chapter_runner import build_calendar_block, build_system_blocks
from tests.conftest import brief_dict


@pytest.mark.parametrize("scritto, letto", [
    ("18:40", "18:40"), ("18.40", "18:40"), ("ore 8:05", "08:05"), ("8h05", "08:05"),
    ("25:00", None), ("domani", None), ("", None), (None, None),
])
def test_orari(scritto, letto):
    assert orario(scritto) == letto


def _viaggio(**cambi):
    dati = {**brief_dict("scheda"), "date": {"inizio": "2027-05-10", "fine": "2027-05-15"},
            "tappe": [
                {"ordine": 1, "luogo": "Lisbona", "notti": 3, "arrivo": "ore 18.40"},
                {"ordine": 2, "luogo": "Coimbra", "notti": 0, "tipo": "transito", "arrivo": "11:00",
                 "partenza": "15:30"},
                {"ordine": 3, "luogo": "Porto", "notti": 2, "partenza": "10:15"},
            ], **cambi}
    return Brief.model_validate(dati)


def test_i_campi_nuovi_arrivano_al_motore():
    b = _viaggio(origine="  Milano Malpensa ")
    assert b.origine == "Milano Malpensa"
    assert [t.arrivo for t in b.tappe] == ["18:40", "11:00", None]
    assert b.tappe[1].tipo == "transito" and b.tappe[2].partenza == "10:15"
    # Un orario scritto male si perde, ma la scheda passa: il libro non si ferma.
    assert Brief.model_validate({**brief_dict("x"), "tappe": [
        {"ordine": 1, "luogo": "Lisbona", "notti": 3, "arrivo": "di sera"}]}).tappe[0].arrivo is None
    # Chi scrive li vede: stanno nel brief che va nel contesto.
    contesto = build_system_blocks(b)[1]["text"]
    assert '"origine": "Milano Malpensa"' in contesto and '"tipo": "transito"' in contesto


def test_il_calendario_dice_arrivi_partenze_e_soste():
    righe = build_calendar_block(_viaggio(origine="Milano")).splitlines()
    assert righe[0].startswith("# CALENDARIO") and righe[1].startswith("Si parte da Milano")
    giorni = righe[2:]
    assert len(giorni) == 6
    assert giorni[0].startswith("2027-05-10") and giorni[0].endswith("— Lisbona — arrivo a Lisbona alle 18:40")
    # Giorno 4: si lascia Lisbona e ci si ferma a Coimbra di passaggio, senza dormirci.
    assert giorni[3].startswith("2027-05-13")
    assert "sosta di passaggio a Coimbra (arrivo 11:00, ripartenza 15:30)" in giorni[3]
    assert giorni[5].startswith("2027-05-15") and giorni[5].endswith("partenza da Porto alle 10:15")


def test_senza_i_campi_nuovi_il_calendario_non_cambia():
    """Le schede di prima producono lo stesso calendario di prima, byte per byte (la cache)."""
    testo = build_calendar_block(Brief.model_validate(brief_dict("vecchia")))
    for parola in ("arrivo", "partenza", "sosta", "Si parte"):
        assert parola not in testo
    assert json.loads(json.dumps(brief_dict("vecchia")))   # la scheda di prova resta valida


def test_date_vuote_e_mezzo_non_scelto_si_leggono_senza_errore():
    # Il 12 dicembre 2026 il sito ha mandato date "" dopo la lettura di un
    # documento: Pydantic si rompeva con un errore tecnico. Ora si leggono come
    # assenti, e a fermare l'assaggio è problema_date, con un messaggio chiaro.
    from schema.brief import Brief

    b = Brief.model_validate({
        "brief_id": "x",
        "date": {"inizio": "", "fine": " ", "flessibili": False},
        "mezzo": "",
        "tappe": [{"ordine": 1, "luogo": "Vienna", "notti": 4}],
    })
    assert b.date.inizio is None and b.date.fine is None
    assert b.mezzo == "misto"
    assert b.giorni == 5
    b = Brief.model_validate({"brief_id": "x", "date": {"inizio": "2027-01-02", "fine": "6 gennaio"}})
    assert str(b.date.inizio) == "2027-01-02" and b.date.fine is None


def test_problema_date():
    from schema.brief import DateViaggio, problema_date

    # Date vuote senza «Non lo sappiamo ancora»: l'assaggio si ferma.
    assert "Mancano le date" in problema_date(DateViaggio.model_validate({"inizio": "", "fine": ""}))
    # Una sola data, o una data senza anno: si ferma lo stesso.
    assert problema_date(DateViaggio.model_validate({"inizio": "2027-01-02", "fine": ""}))
    assert problema_date(DateViaggio.model_validate({"inizio": "2027-01-02", "fine": "6 gennaio"}))
    # «Non lo sappiamo ancora» (flessibili, senza date): va bene.
    assert problema_date(DateViaggio.model_validate({"inizio": "", "fine": "", "flessibili": True})) is None
    # Date complete: va bene; fine prima dell'inizio: no.
    assert problema_date(DateViaggio.model_validate({"inizio": "2027-01-02", "fine": "2027-01-06"})) is None
    assert "prima" in problema_date(DateViaggio.model_validate({"inizio": "2027-01-06", "fine": "2027-01-02"}))


def test_problemi_scheda_stesse_regole_per_ogni_strada():

    from schema.brief import problemi_scheda

    def campi(**cambi):
        return [p["campo"] for p in problemi_scheda(brief_dict("x", **cambi))]

    # La scheda completa si può scrivere.
    assert campi() == []
    # Il PDF di Vienna: senza date, senza nomi, senza mezzo.
    vienna = problemi_scheda({
        **brief_dict("x"), "date": {"inizio": "", "fine": "", "flessibili": False},
        "viaggiatori": {"adulti": 2, "nomi": []}, "mezzo": "",
    })
    assert [p["campo"] for p in vienna] == ["date", "nomi", "mezzo"]
    # Un nome per ogni adulto; i bambini non contano.
    msg = problemi_scheda(brief_dict("x", viaggiatori={"adulti": 2, "nomi": ["Anna"], "bambini_eta": [6]}))
    assert msg[0]["campo"] == "nomi" and "manca un nome" in msg[0]["messaggio"]
    assert campi(viaggiatori={"adulti": 1, "nomi": ["Anna"], "bambini_eta": [6]}) == []
    # Le notti delle tappe devono tornare con le date (18 → 21 settembre: 3 notti).
    msg = problemi_scheda(brief_dict("x", tappe=[{"ordine": 1, "luogo": "Lisbona", "notti": 4}]))
    assert msg == [{"campo": "tappe", "messaggio":
                    "Le date fanno 3 notti, le tappe 4 notti: correggete le notti delle tappe o le date."}]
    assert campi(tappe=[]) == ["tappe"]
    # Con «Non lo sappiamo ancora» non si contano le notti.
    assert campi(date={"inizio": "", "fine": "", "flessibili": True},
                 tappe=[{"ordine": 1, "luogo": "Lisbona", "notti": 9}]) == []
    # Mezzo: va detto; «misto» chiede una riga su come ci si muove.
    assert campi(mezzo="misto") == ["mezzo"]
    assert campi(mezzo="misto", note_mezzo="Aereo fino a Lisbona, poi treno") == []
    assert campi(mezzo="aereo_e_auto") == []
