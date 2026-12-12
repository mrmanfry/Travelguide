"""Contratto dati del sistema: modelli Pydantic v2 per brief e assignment."""

import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

ORARIO_RE = re.compile(r"(\d{1,2})\s*[:.h]\s*(\d{2})")


def orario(v) -> Optional[str]:
    """«18:40», «18.40», «ore 8:05», «8h05» -> «18:40», «08:05». Altro -> None.

    Un orario che non si legge si lascia cadere invece di rifiutare la scheda:
    fermare il libro per un orario scritto male sarebbe peggio che non averlo.
    """
    if v is None:
        return None
    m = ORARIO_RE.search(str(v))
    if not m:
        return None
    ore, minuti = int(m.group(1)), int(m.group(2))
    if ore > 23 or minuti > 59:
        return None
    return f"{ore:02d}:{minuti:02d}"


class Tappa(BaseModel):
    ordine: int
    luogo: str
    place_id: Optional[str] = None
    notti: int
    hotel: Optional[str] = None
    note_logistica: Optional[str] = None
    # Soggiorno (ci si dorme, ci si vive) o transito (ci si passa: una sosta sulla
    # strada, un cambio di treno). Senza, decide il numero di notti.
    tipo: Optional[Literal["soggiorno", "transito"]] = None
    # Orari «HH:MM»: quando si arriva alla tappa e quando se ne riparte. Sulla
    # prima tappa l'arrivo è l'arrivo del viaggio, sull'ultima la partenza è il
    # ritorno: dicono quanto valgono il primo e l'ultimo giorno.
    arrivo: Optional[str] = None
    partenza: Optional[str] = None

    @field_validator("arrivo", "partenza", mode="before")
    @classmethod
    def _orario(cls, v):
        return orario(v)


class DateViaggio(BaseModel):
    inizio: Optional[date] = None
    fine: Optional[date] = None
    flessibili: bool = False
    mese: Optional[str] = None

    @field_validator("inizio", "fine", mode="before")
    @classmethod
    def _data(cls, v):
        # Il sito manda "" quando una data non c'è (succede dopo la lettura di un
        # documento). Una data vuota o illeggibile (anche senza anno, «6 gennaio»)
        # vale come assente: Pydantic non deve rompersi con un errore tecnico.
        # Se l'assaggio può partire senza date lo decide problema_date, sotto.
        if v is None or isinstance(v, date):
            return v
        testo = str(v).strip()
        if not testo:
            return None
        try:
            return date.fromisoformat(testo[:10])
        except ValueError:
            return None


def problema_date(date_viaggio: DateViaggio) -> Optional[str]:
    """Perché queste date fermano l'assaggio, o None se vanno bene.

    Servono inizio e fine, con l'anno. L'unica eccezione è chi ha detto «Non lo
    sappiamo ancora» (date flessibili): il libro esce senza calendario. Il 12
    dicembre 2026 la lettura di un PDF aveva svuotato le date senza che il
    cliente lo sapesse: deciso che in quel caso l'assaggio si ferma.
    """
    d = date_viaggio
    if d.inizio and d.fine:
        if d.fine < d.inizio:
            return "La data di fine del viaggio viene prima di quella di inizio."
        return None
    if d.flessibili:
        return None
    return ("Mancano le date del viaggio: servono giorno, mese e anno di inizio "
            "e di fine (oppure «Non lo sappiamo ancora»).")


class Viaggiatori(BaseModel):
    adulti: int = 2
    bambini_eta: list[int] = Field(default_factory=list)
    # I nomi di chi viaggia. Il sito li chiede promettendo che «il libro parlerà
    # di voi, non di due generici viaggiatori»; senza questo campo Pydantic li
    # scartava in silenzio e chi scriveva non li vedeva mai.
    nomi: list[str] = Field(default_factory=list)
    occasione: Literal[
        "luna_di_miele",
        "coppia",
        "anniversario",
        "famiglia",
        "amici",
        "solo",
        "altro",
    ] = "altro"


class Stile(BaseModel):
    avventura_relax: int = Field(3, ge=1, le=5)
    ritmo: int = Field(3, ge=1, le=5)
    budget_fascia: Literal["contenuto", "medio", "medio_alto", "alto"] = "medio"


class Passione(BaseModel):
    tema: str
    dettaglio: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _da_testo(cls, dati):
        # Il sito a volte manda le passioni come parole semplici
        # («birra e birrerie storiche») invece che {tema, dettaglio}. È la
        # stessa informazione: rifiutarla fermava il libro prima di cominciare.
        if isinstance(dati, str):
            return {"tema": dati}
        return dati


class Oro(BaseModel):
    da_non_perdere: list[str] = Field(default_factory=list)
    da_evitare: list[str] = Field(default_factory=list)
    contesto_emotivo: Optional[str] = None
    note_libere: Optional[str] = None

    @field_validator("da_non_perdere", "da_evitare", mode="before")
    @classmethod
    def _lista(cls, v):
        # Un solo testo invece di un elenco: è un elenco di uno.
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return v


class GiornoProgramma(BaseModel):
    numero: Optional[int] = None
    titolo: Optional[str] = None
    racconto: Optional[str] = None


class Programma(BaseModel):
    """Il documento che i viaggiatori hanno già in mano, letto dal sito.

    Programma dell'agenzia, conferme di prenotazione, il foglio che si sono
    preparati. Non è una preferenza: è la fonte più precisa che abbiamo sulla
    loro logistica. Per questo sta fuori da `oro` — che l'intervista affina e
    l'utente riscrive — e nessuno lo tocca dopo la lettura.

    Il file originale non arriva mai qui: il sito lo legge, ne ricava questo
    estratto senza codici di prenotazione, documenti, telefoni e prezzi, e lo
    butta. Al motore serve cosa c'è scritto, non la carta.
    """

    titolo: Optional[str] = None
    giorni: list[GiornoProgramma] = Field(default_factory=list)
    # Tutto quello che non sta nei giorni: alberghi e quartieri, orari di
    # arrivo e partenza, inclusi ed esclusi, note pratiche.
    testo: Optional[str] = None
    # I nomi dei file letti: servono a noi per capire da dove viene cosa.
    fonti: list[str] = Field(default_factory=list)


class Brief(BaseModel):
    brief_id: str
    lingua_guida: str = "it"
    tappe: list[Tappa] = Field(default_factory=list)
    date: DateViaggio = Field(default_factory=DateViaggio)
    viaggiatori: Viaggiatori = Field(default_factory=Viaggiatori)
    stile: Stile = Field(default_factory=Stile)
    passioni: list[Passione] = Field(default_factory=list)
    oro: Oro = Field(default_factory=Oro)
    # Il mezzo di trasporto è un vincolo strutturale (bagaglio, spostamenti,
    # parcheggi, traghetti, tipo di strada), non un dettaglio.
    mezzo: Literal[
        "auto",
        "moto",
        "treno",
        "aereo_e_locale",
        "aereo_e_auto",
        "camper",
        "misto",
    ] = "misto"
    note_mezzo: Optional[str] = None
    # Da dove si parte (e si torna): la città di casa o l'aeroporto. Dice quanto
    # pesano il viaggio d'andata e quello di ritorno sul primo e sull'ultimo giorno.
    origine: Optional[str] = None
    programma: Optional[Programma] = None

    @field_validator("mezzo", mode="before")
    @classmethod
    def _mezzo(cls, v):
        # Mezzo non scelto ("" o assente): vale il predefinito, non un rifiuto.
        return v if isinstance(v, str) and v.strip() else "misto"

    @field_validator("origine", mode="before")
    @classmethod
    def _origine(cls, v):
        testo = str(v or "").strip()
        return testo or None

    @property
    def giorni(self) -> int:
        """Durata del viaggio in giorni: dalle date se presenti, altrimenti notti + 1."""
        if self.date.inizio and self.date.fine:
            return (self.date.fine - self.date.inizio).days + 1
        return sum(t.notti for t in self.tappe) + 1


class ChapterAssignment(BaseModel):
    numero: int
    titolo_provvisorio: str
    tappa: Optional[Tappa] = None
    tipo: Literal[
        "introduzione",
        "contesto",
        "tappa",
        "collegamento",
        "congedo",
        "apparati",
    ] = "tappa"
    budget_parole: int
    # Confine tematico: cosa il capitolo tratta e cosa lascia agli altri, deciso
    # una volta nell'outline per evitare sovrapposizioni tra capitoli.
    confine_tematico: Optional[str] = None
    outline_guida: list[str] = Field(default_factory=list)
    riassunti_precedenti: list[str] = Field(default_factory=list)


def _notti(n: int) -> str:
    return "una notte" if n == 1 else f"{n} notti"


def problemi_scheda(dati: dict) -> list[dict]:
    """Cosa manca o non torna nella scheda prima di scrivere: [{campo, messaggio}].

    Le stesse regole per ogni strada con cui si arriva al riepilogo (modulo,
    conversazione, documento caricato): il sito le mostra lì, con i campi per
    correggere, e /generate le fa rispettare. Prima decideva solo un giudizio
    dell'AI che non bloccava mai, e il 12 dicembre 2026 un PDF senza date e
    senza nomi è arrivato al motore. Regole decise quel giorno:

    - date: inizio e fine con l'anno, oppure «Non lo sappiamo ancora»;
    - nomi: uno per ogni adulto (i bambini sono facoltativi);
    - tappe: almeno una, e con le date note le notti devono tornare;
    - spostamenti: il mezzo va detto; se è «misto», una riga su come ci si muove.

    `dati` è la scheda come arriva dal sito, prima della validazione: serve a
    distinguere un mezzo scelto da uno mai indicato (che Pydantic fa «misto»).
    Una scheda che non si valida solleva l'errore di Pydantic.
    """
    scheda = Brief.model_validate({**dati, "brief_id": str(dati.get("brief_id") or "controllo")})
    problemi: list[dict] = []

    problema = problema_date(scheda.date)
    if problema:
        problemi.append({"campo": "date", "messaggio": problema})

    adulti = scheda.viaggiatori.adulti
    nomi = [n for n in scheda.viaggiatori.nomi if n and n.strip()]
    if adulti < 1:
        problemi.append({"campo": "viaggiatori", "messaggio": "Quanti adulti siete?"})
    elif not nomi:
        problemi.append({"campo": "nomi", "messaggio": (
            "Mancano i nomi di chi viaggia: il libro vi chiama per nome, "
            "ne serve uno per ogni adulto.")})
    elif len(nomi) < adulti:
        manca = adulti - len(nomi)
        problemi.append({"campo": "nomi", "messaggio": (
            f"Siete {adulti} adulti ma abbiamo {len(nomi)} "
            f"{'nome' if len(nomi) == 1 else 'nomi'}: "
            f"{'manca un nome' if manca == 1 else f'mancano {manca} nomi'} "
            "(oppure correggete quanti siete).")})

    tappe = [t for t in scheda.tappe if t.luogo and t.luogo.strip()]
    if not tappe:
        problemi.append({"campo": "tappe", "messaggio": "Manca almeno una tappa: dove andate?"})
    elif scheda.date.inizio and scheda.date.fine and not problema:
        notti_date = (scheda.date.fine - scheda.date.inizio).days
        notti_tappe = sum(max(t.notti, 0) for t in tappe)
        if notti_tappe != notti_date:
            problemi.append({"campo": "tappe", "messaggio": (
                f"Le date fanno {_notti(notti_date)}, le tappe {_notti(notti_tappe)}: "
                "correggete le notti delle tappe o le date.")})

    if not str(dati.get("mezzo") or "").strip():
        problemi.append({"campo": "mezzo", "messaggio": (
            "Come vi spostate? Diteci il mezzo: auto, treno, aereo e auto a "
            "noleggio, aereo e mezzi locali…")})
    elif scheda.mezzo == "misto" and not (scheda.note_mezzo or "").strip():
        problemi.append({"campo": "mezzo", "messaggio": (
            "Avete indicato mezzi diversi: scrivete in una riga come vi spostate "
            "(per esempio: aereo fino a Lisbona, poi treno per Porto).")})

    return problemi
