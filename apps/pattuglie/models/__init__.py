"""Modelli del modulo Pattuglie e Consiglio di Zona (D-72)."""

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

__all__ = [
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
