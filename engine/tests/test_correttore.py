"""Il correttore riacceso (dicembre 2026): corregge quando serve e non ferma mai il libro."""

from pathlib import Path

from schema.brief import ChapterAssignment
from src import config
from src import run_chapter as rc


def _alert(gravita, tipo="fatto"):
    return {"gravita": gravita, "tipo": tipo, "posizione": "I", "problema": "p", "correzione_proposta": "c"}


def test_quando_si_corregge():
    assert rc.da_correggere("da_rifare", [])
    assert rc.da_correggere("correzioni_minori", [_alert("media", "stile")])
    # Il cambio di metro a Ueno era «basso», ma è un errore pratico: si corregge.
    assert rc.da_correggere("correzioni_minori", [_alert("bassa", "logistica")])
    assert not rc.da_correggere("correzioni_minori", [_alert("bassa", "stile")])
    assert not rc.da_correggere("ok", [])


def test_interruttore(monkeypatch):
    monkeypatch.delenv("GUIDE_FIXER", raising=False)
    assert config.fixer_attivo()
    monkeypatch.setenv("GUIDE_FIXER", "0")
    assert not config.fixer_attivo()


def test_corregge_e_consegna_anche_se_resta_un_bloccante(uscita, brief, monkeypatch):
    # Prima, con il correttore acceso, un bloccante rimasto dopo la correzione
    # fermava il libro. Ora il capitolo si consegna e il punto va in revisione.
    monkeypatch.delenv("GUIDE_FIXER", raising=False)
    a = ChapterAssignment(numero=2, titolo_provvisorio="Lisbona", tipo="tappa", tappa_ordine=1,
                          budget_parole=2000, confine_tematico="x")
    cap = uscita / brief.brief_id / "cap_02.md"
    cap.parent.mkdir(parents=True, exist_ok=True)
    cap.write_text('# Lisbona\n\ntesto\n\n<!--META\n{"riassunto": "r"}\nMETA-->\n', encoding="utf-8")
    critiche, corrette = [], []

    def critico(brief_, assignment, capitolo, suffix="critic", **kw):
        critiche.append(suffix)
        alert = [_alert("media")] if suffix == "critic" else [_alert("bloccante")]
        return Path("x"), {"verdetto": {"verdetto": "correzioni_minori", "alerts": alert}}

    def correttore(brief_, assignment, cap_path, verdetto):
        corrette.append(verdetto)
        return cap_path, 2000, {"promoted": True}

    monkeypatch.setattr(rc, "generate_chapter", lambda b, x: (cap, [], {"consegnabile": True}))
    monkeypatch.setattr(rc, "run_critic", critico)
    monkeypatch.setattr(rc, "apply_corrections", correttore)
    monkeypatch.setattr(rc, "costruisci_costi", lambda b, x: {"totale": {"costo_usd": 0.0}})
    esito = rc.esegui_capitolo(brief, a)
    assert critiche == ["critic", "critic2"] and len(corrette) == 1
    assert esito["consegnabile"] and esito["corretto"] and esito["da_rivedere"]

    # Con il correttore spento: nessuna correzione, il capitolo si consegna lo stesso.
    monkeypatch.setenv("GUIDE_FIXER", "0")
    critiche.clear(); corrette.clear()
    esito = rc.esegui_capitolo(brief, a)
    assert critiche == ["critic"] and corrette == [] and esito["consegnabile"] and not esito["corretto"]
