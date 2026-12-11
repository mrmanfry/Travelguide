"""Un capitolo troncato non arriva in stampa a metà parola.

Nel libro del Giappone due capitoli sono usciti tagliati: «Il santuario (jinja)
è sh» e GLI IMMOBILI fermo su «cena da … alle». Il tetto d'uscita era troppo
basso e il META ricostruito faceva sembrare intero un capitolo che non lo era.
"""

import types

from schema.brief import ChapterAssignment
from src import chapter_runner
from src.chapter_runner import togli_coda_troncata
from src.run_chapter import intestazione_tipo
from tests.conftest import controlla_stream, risposta


def test_toglie_il_paragrafo_a_meta():
    testo = "## V. Galateo\n\nUna frase intera.\n\nNei luoghi sacri basta capire una distinzione. Il santuario (jinja) è sh"
    assert togli_coda_troncata(testo) == "## V. Galateo\n\nUna frase intera.\n"


def test_toglie_il_box_rimasto_senza_voci():
    testo = ("Prosa finita.\n\n> **GLI IMMOBILI — Tokyo**\n>\n> *Tokyo da Azabudai Hills*\n>\n"
             "> - **Venerdì 11 dicembre**: teamLab dalle 17:30; cena da Suikouan alle")
    assert togli_coda_troncata(testo) == "Prosa finita.\n"


def test_tiene_le_voci_intere_del_box():
    testo = ("> **GLI IMMOBILI — Tokyo**\n>\n> - **Lunedì 7**: musei chiusi.\n"
             "> - **Venerdì 11**: cena alle")
    assert togli_coda_troncata(testo) == "> **GLI IMMOBILI — Tokyo**\n>\n> - **Lunedì 7**: musei chiusi.\n"


def test_toglie_un_meta_rimasto_aperto():
    testo = "Ultima frase intera.\n\nAltra frase intera.\n\n<!--META\n{\"riassunto\": \"tre fra"
    assert togli_coda_troncata(testo) == "Ultima frase intera.\n"


class _Flusso:
    def __init__(self, r):
        self.r = r

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.r


def test_la_scrittura_va_in_streaming_con_spazio():
    risposte = [risposta("", stop_reason="pause_turn"), risposta("# Lisbona\n\ntesto")]
    chiamate = []

    def stream(**kw):
        controlla_stream(kw)  # un parametro che lo stream dell'SDK rifiuta fa fallire la prova
        chiamate.append(kw)
        return _Flusso(risposte[len(chiamate) - 1])

    client = types.SimpleNamespace(messages=types.SimpleNamespace(stream=stream))
    response, usage = chapter_runner.run_one_generation(client, [], [], "scrivi")
    assert response.stop_reason == "end_turn" and len(usage) == 2
    assert chiamate[0]["max_tokens"] == 64000
    # la pausa della ricerca si accoda, non si ricostruisce
    assert len(chiamate[1]["messages"]) == 2 and chiamate[1]["messages"][1]["role"] == "assistant"


def test_il_critico_sa_che_capitolo_legge():
    def a(tipo):
        return ChapterAssignment(numero=2, titolo_provvisorio="x", tipo=tipo, tappa_ordine=None,
                                 budget_parole=2000, confine_tematico="x")
    assert "la loro assenza è corretta" in intestazione_tipo(a("contesto"))
    assert "obbligatori" in intestazione_tipo(a("tappa"))


def test_il_ciclo_riscrive_un_capitolo_troncato(uscita, brief, monkeypatch):
    # Il caso del Giappone: prima risposta troncata, senza META. Prima il META
    # ricostruito la faceva passare; ora si riscrive e si tiene la seconda.
    prosa = " ".join(["Una frase intera per riempire il capitolo."] * 9)
    troncata = f"# Il primo inverno da sposi\n\n## Sottotitolo\n\n{prosa}\n\nIl santuario (jinja) è sh"
    intera = (f"# Il primo inverno da sposi\n\n## Sottotitolo\n\n{prosa}\n\nIl santuario è shintoista.\n\n"
              '<!--META\n{"riassunto": "r", "fatti_verificati": [], "claims_da_verificare": [], "assets": []}\nMETA-->')
    risposte = [risposta(troncata, stop_reason="max_tokens"), risposta(intera)]
    chiamate = []

    def genera(client, system, tools, user_content, **kw):
        chiamate.append(user_content)
        r = risposte[len(chiamate) - 1]
        return r, [r.usage.model_dump()]

    monkeypatch.setattr(chapter_runner, "make_client", lambda: None)
    monkeypatch.setattr(chapter_runner, "run_one_generation", genera)
    monkeypatch.setattr(chapter_runner, "salvage_meta",
                        lambda *a, **k: {"riassunto": "r", "fatti_verificati": [],
                                         "claims_da_verificare": [], "assets": []})
    a = ChapterAssignment(numero=1, titolo_provvisorio="Il primo inverno da sposi", tipo="introduzione",
                          tappa_ordine=None, budget_parole=75, confine_tematico="x")
    percorso, avvisi, _ = chapter_runner.generate_chapter(brief, a)
    assert len(chiamate) == 2 and "RISPOSTA TRONCATA" in chiamate[1]
    testo = percorso.read_text(encoding="utf-8")
    assert "è sh\n" not in testo and "Il santuario è shintoista." in testo
