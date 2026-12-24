"""Modelli del modulo Pattuglie e Consiglio di Zona (D-72)."""

from .avvisi import AvvisoEmail, StatoAvviso, TipoAvviso
from .calendario import TokenCalendario
from .organi import (
    ComponenteOrgano,
    Organo,
    OrigineComponente,
    Qualifica,
    SegretarioOrgano,
    SpostamentoManuale,
    TipoOrgano,
    VersoSpostamento,
)
from .organigramma import (
    RUOLI_PER_AREA,
    AreaIncarico,
    IncaricoZona,
    NominaQuerySet,
    NominaZona,
    Partecipazione,
    PattugliaIncarico,
    Posto,
    RuoloInZona,
)
from .riunioni import (
    PROMEMORIA_GIORNI,
    Appuntamento,
    EsitoPresenza,
    Presenza,
    PuntoOdG,
    PuntoPredefinito,
    StatoAppuntamento,
    TipoAppuntamento,
)
from .verbali import (
    AllegatoVerbale,
    ModelloDocumento,
    StatoVerbale,
    TipoDocumento,
    Verbale,
)

__all__ = [
    "AvvisoEmail",
    "StatoAvviso",
    "TipoAvviso",
    "TokenCalendario",
    "AllegatoVerbale",
    "ModelloDocumento",
    "StatoVerbale",
    "TipoDocumento",
    "Verbale",
    "PROMEMORIA_GIORNI",
    "Appuntamento",
    "EsitoPresenza",
    "Presenza",
    "PuntoOdG",
    "PuntoPredefinito",
    "StatoAppuntamento",
    "TipoAppuntamento",
    "RUOLI_PER_AREA",
    "AreaIncarico",
    "ComponenteOrgano",
    "IncaricoZona",
    "NominaQuerySet",
    "NominaZona",
    "Organo",
    "OrigineComponente",
    "Partecipazione",
    "PattugliaIncarico",
    "Posto",
    "Qualifica",
    "RuoloInZona",
    "SegretarioOrgano",
    "SpostamentoManuale",
    "TipoOrgano",
    "VersoSpostamento",
]
