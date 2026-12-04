"""Il controllo di coerenza della scheda: chiamata valida, poche domande, nessun nome di sistema."""

import json

from schema.brief import Brief
from src import coerenza
from tests.conftest import brief_dict, controlla_messages, risposta


class _Client:
    def __init__(self, testo):
        self.testo, self.chiamate = testo, []
        self.messages = self

    def create(self, **kw):
        controlla_messages(kw)
        self.chiamate.append(kw)
        return risposta(self.testo, model=kw["model"])


def test_chiamata_e_risposta(monkeypatch):
    avvisi = [{"campo": "date", "gravita": "attenzione", "problema": f"p{i}", "domanda": f"d{i}",
               "proposta": "In Giappone dall'8 al 14 dicembre." if i == 0 else None} for i in range(5)]
    client = _Client(json.dumps({"avvisi": avvisi}))
    monkeypatch.setattr(coerenza, "make_client", lambda: client)
    esito = coerenza.verifica_coerenza(Brief.model_validate(brief_dict()))
    assert len(esito["avvisi"]) == 3  # al massimo tre domande, anche se il modello ne fa di più
    assert esito["avvisi"][0]["proposta"].startswith("In Giappone")
    kw = client.chiamate[0]
    assert kw["model"] == coerenza.config.MODEL_COERENZA and kw["output_config"] == {"effort": "low"}


def test_le_regole_che_contano_sono_nel_prompt():
    s = coerenza._SYSTEM
    assert "Un problema, una domanda" in s and "proposta" in s
    assert "I voli notturni di andata e di" in s  # le date vanno dall'arrivo alla ripartenza
    assert "«campo», «testo», «oro»" in s  # i nomi del sistema non arrivano al cliente
    # Nel test del Giappone ha chiesto «Premium King o King?» e «taxi alle 04:30
    # o alle 05:05?»: al libro non serve, e sveglia e taxi non si contraddicono.
    assert "cambia qualcosa in quello che" in s
    assert "SOLO della struttura del viaggio" in s and "alle 05:05 sono la stessa mattina" in s


def test_secondo_giro_al_massimo_una_domanda(monkeypatch):
    avvisi = [{"campo": "date", "gravita": "attenzione", "problema": f"p{i}", "domanda": f"d{i}"}
              for i in range(3)]
    client = _Client(json.dumps({"avvisi": avvisi}))
    monkeypatch.setattr(coerenza, "make_client", lambda: client)
    fatte = [{"domanda": "Dall'8 al 14 dicembre?", "risposta": "Sì"},
             {"domanda": "x" * 5000, "risposta": None}, "non un oggetto", {"risposta": "senza domanda"}]
    esito = coerenza.verifica_coerenza(Brief.model_validate(brief_dict()), gia_chiesto=fatte)
    assert len(esito["avvisi"]) == 1  # il giro non ricomincia da capo
    testo = client.chiamate[0]["messages"][0]["content"]
    assert "DOMANDE GIÀ FATTE" in testo and "Dall'8 al 14 dicembre?" in testo
    assert "x" * 401 not in testo and "(nessuna risposta)" in testo and "senza domanda" not in testo


def test_se_fallisce_non_ferma_niente(monkeypatch):
    def rotto():
        raise RuntimeError("rete giù")
    monkeypatch.setattr(coerenza, "make_client", rotto)
    assert coerenza.verifica_coerenza(Brief.model_validate(brief_dict())) == {"avvisi": [], "costo_usd": 0.0}
