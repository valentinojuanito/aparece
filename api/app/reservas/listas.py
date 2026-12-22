"""Listas fijas de la ficha de un negocio: localidades, barrios y coberturas (obras sociales y prepagas).

El negocio elige de estas listas, no escribe. Así lo que sale hacia un agente o hacia la página es un texto de este
código, nunca uno del negocio (regla 5). Se empieza con los barrios de CABA y de La Plata: sumar una localidad, un barrio
o una cobertura es agregar un renglón acá. Sacar o renombrar uno no rompe nada: un negocio que lo tenía guardado deja de
mostrarlo (se guarda el id, y un id que ya no está en la lista no se publica).
"""

import re

from pydantic import BaseModel

from .clientes import _sin_tildes


def _id(nombre: str) -> str:
    """«Villa Pueyrredón» → «villa-pueyrredon»: el id que se guarda."""
    return re.sub(r"[^a-z0-9]+", "-", _sin_tildes(nombre).casefold()).strip("-")


def _lista(*nombres: str) -> dict[str, str]:
    return {_id(nombre): nombre for nombre in nombres}


LOCALIDADES = {"caba": "Ciudad de Buenos Aires", "la-plata": "La Plata"}

BARRIOS = {
    "caba": _lista(
        "Agronomía", "Almagro", "Balvanera", "Barracas", "Belgrano", "Boedo", "Caballito", "Chacarita", "Coghlan",
        "Colegiales", "Constitución", "Flores", "Floresta", "La Boca", "La Paternal", "Liniers", "Mataderos",
        "Monte Castro", "Monserrat", "Nueva Pompeya", "Núñez", "Palermo", "Parque Avellaneda", "Parque Chacabuco",
        "Parque Chas", "Parque Patricios", "Puerto Madero", "Recoleta", "Retiro", "Saavedra", "San Cristóbal",
        "San Nicolás", "San Telmo", "Vélez Sarsfield", "Versalles", "Villa Crespo", "Villa del Parque", "Villa Devoto",
        "Villa General Mitre", "Villa Lugano", "Villa Luro", "Villa Ortúzar", "Villa Pueyrredón", "Villa Real",
        "Villa Riachuelo", "Villa Santa Rita", "Villa Soldati", "Villa Urquiza"),
    "la-plata": _lista(
        "Centro", "La Loma", "Barrio Norte", "Meridiano V", "El Mondongo", "Hipódromo", "Tolosa", "Ringuelet", "Gonnet",
        "City Bell", "Villa Elisa", "Arturo Seguí", "Gorina", "Hernández", "Los Hornos", "San Carlos", "Villa Elvira",
        "Altos de San Lorenzo", "Melchor Romero", "Abasto", "Lisandro Olmos", "Etcheverry", "El Peligro", "Arana"),
}

# «Particular» va primero: es quien paga la consulta de su bolsillo. Las demás, por orden alfabético.
COBERTURAS = _lista(
    "Particular", "Accord Salud", "Avalian", "Federada Salud", "Galeno", "Hospital Italiano", "IOMA",
    "Jerárquicos Salud", "Luis Pasteur", "Medicus", "Medifé", "OMINT", "OSDE", "OSDEPYM", "OSECAC", "PAMI",
    "Prevención Salud", "Sancor Salud", "Swiss Medical", "Unión Personal")


def nombre_de_la_localidad(localidad: str | None) -> str | None:
    return LOCALIDADES.get(localidad or "")


def nombre_del_barrio(localidad: str | None, barrio: str | None) -> str | None:
    return BARRIOS.get(localidad or "", {}).get(barrio or "")


def ids_de_coberturas(guardado: str | None) -> list[str]:
    """Las coberturas guardadas («particular,osde») que siguen en la lista, en el orden de la lista."""
    elegidas = set((guardado or "").split(","))
    return [cobertura for cobertura in COBERTURAS if cobertura in elegidas]


def nombres_de_coberturas(guardado: str | None) -> list[str]:
    return [COBERTURAS[cobertura] for cobertura in ids_de_coberturas(guardado)]


# --- Para el panel: las listas, para armar los desplegables sin copiarlas en la web ---


class Opcion(BaseModel):
    id: str
    nombre: str


class Localidad(Opcion):
    barrios: list[Opcion]


class Listas(BaseModel):
    localidades: list[Localidad]
    coberturas: list[Opcion]


def para_el_panel() -> Listas:
    return Listas(
        localidades=[Localidad(id=localidad, nombre=nombre,
                               barrios=[Opcion(id=b, nombre=n) for b, n in BARRIOS[localidad].items()])
                     for localidad, nombre in LOCALIDADES.items()],
        coberturas=[Opcion(id=cobertura, nombre=nombre) for cobertura, nombre in COBERTURAS.items()])
