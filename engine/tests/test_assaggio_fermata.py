"""L'assaggio si ferma sempre, anche quando l'indice non ha capitoli di tappa.

Il caso da cui nascono queste prove: un viaggio di sole tappe da una notte.
L'outline manda quelle tappe nei collegamenti, nessun capitolo è di tipo
"tappa" e, con l'assaggio «fino alla prima tappa», la fermata non scattava mai:
l'assaggio gratuito diventava il libro intero.
"""

import pytest

from schema.brief import ChapterAssignment
from src import config
from src import guide_runner as gr

SOLO_UNA_NOTTE = ("introduzione", "contesto", "collegamento", "collegamento", "collegamento", "congedo")


def _indice(*tipi):
    return [
        ChapterAssignment(numero=i + 1, titolo_provvisorio=f"Capitolo {i + 1}", tipo=t, budget_parole=1000)
        for i, t in enumerate(tipi)
    ]


@pytest.mark.parametrize("fino_a_tappa", [False, True])
def test_senza_capitoli_di_tappa_si_ferma_al_primo(monkeypatch, fino_a_tappa):
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", fino_a_tappa)
    assert gr.capitolo_di_fermata(_indice(*SOLO_UNA_NOTTE)) == 1


def test_con_capitoli_di_tappa(monkeypatch):
    indice = _indice("introduzione", "contesto", "tappa", "collegamento", "tappa")
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", True)
    assert gr.capitolo_di_fermata(indice) == 3
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", False)
    assert gr.capitolo_di_fermata(indice) == 1


def test_indice_vuoto():
    assert gr.capitolo_di_fermata([]) is None


@pytest.fixture
def run_finto(uscita, brief, monkeypatch):
    """Orchestrazione vera con outline, capitoli e coerenza finti: torna i capitoli scritti."""
    from src.chapter_runner import chapter_paths

    scritti = []

    def esegui(b, a):
        scritti.append(a.numero)
        cap_path, _ = chapter_paths(b, a)
        cap_path.parent.mkdir(parents=True, exist_ok=True)
        cap_path.write_text(f"# {a.titolo_provvisorio}\n\nTesto del capitolo {a.numero}.\n", encoding="utf-8")
        return {"cap_path": str(cap_path), "riassunto": f"Riassunto {a.numero}", "costo_usd": 0.1,
                "verdetto": "ok", "consegnabile": True, "da_rivedere": False, "problemi": []}

    def libro_intero(*a, **k):
        raise AssertionError("l'assaggio ha assemblato il libro intero")

    monkeypatch.setattr(gr, "verifica_coerenza", lambda b: {"avvisi": [], "costo_usd": 0.0})
    monkeypatch.setattr(gr, "scrivi_coerenza", lambda b, e: None)
    monkeypatch.setattr(gr, "carica_o_genera_outline", lambda b: (_indice(*SOLO_UNA_NOTTE), True, 0.0))
    monkeypatch.setattr(gr, "esegui_capitolo", esegui)
    monkeypatch.setattr(gr, "valida_riassunto", lambda r: None)
    monkeypatch.setattr(gr, "assembla_guida", libro_intero)
    return scritti


@pytest.mark.parametrize("fino_a_tappa", [False, True])
def test_assaggio_di_sole_tappe_da_una_notte(run_finto, uscita, brief, monkeypatch, fino_a_tappa):
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", fino_a_tappa)
    assert gr.orchestrazione(brief, anteprima=True) == 2
    assert run_finto == [1]
    d = uscita / brief.brief_id
    assert (d / "anteprima.md").exists()
    assert not (d / "guida.md").exists()


def test_un_assaggio_non_arriva_mai_al_libro_intero(run_finto, uscita, brief, monkeypatch):
    # Seconda serratura: anche se la fermata non scattasse, a fine indice
    # l'assaggio si consegna come assaggio, senza guida.md né PDF.
    monkeypatch.setattr(gr, "capitolo_di_fermata", lambda indice: None)
    assert gr.orchestrazione(brief, anteprima=True) == 2
    assert run_finto == [1, 2, 3, 4, 5, 6]
    d = uscita / brief.brief_id
    assert (d / "anteprima.md").exists()
    assert not (d / "guida.md").exists()


def test_la_prima_tappa_in_fondo_non_allunga_l_assaggio(monkeypatch):
    # Il tipo dei capitoli lo decide il modello: il tetto lo conta il server.
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", True)
    monkeypatch.setattr(config, "ANTEPRIMA_MAX_CAPITOLI", 3)
    indice = _indice("introduzione", "contesto", "collegamento", "collegamento", "collegamento", "tappa")
    assert gr.capitolo_di_fermata(indice) == 3


def test_tetto_anche_su_indici_corti(monkeypatch):
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", True)
    monkeypatch.setattr(config, "ANTEPRIMA_MAX_CAPITOLI", 3)
    assert gr.capitolo_di_fermata(_indice("introduzione", "tappa")) == 2
    assert gr.capitolo_di_fermata(_indice("introduzione")) == 1


def test_assaggio_con_la_prima_tappa_in_fondo(run_finto, uscita, brief, monkeypatch):
    monkeypatch.setattr(config, "ANTEPRIMA_FINO_A_TAPPA", True)
    monkeypatch.setattr(config, "ANTEPRIMA_MAX_CAPITOLI", 3)
    monkeypatch.setattr(gr, "carica_o_genera_outline", lambda b: (
        _indice("introduzione", "contesto", "collegamento", "collegamento", "collegamento", "tappa"), True, 0.0))
    assert gr.orchestrazione(brief, anteprima=True) == 2
    assert run_finto == [1, 2, 3]
    assert not (uscita / brief.brief_id / "guida.md").exists()
