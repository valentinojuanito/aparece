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

# Qué barrios se tocan. Lo usa el buscador solo para sugerir («hay turnos en barrios vecinos: …») cuando en el barrio
# pedido no hay: nunca para ofrecer un turno de otro barrio como si fuera del pedido. Escrita a mano, de a pares (así
# queda pareja: si A toca a B, B toca a A); si falta o sobra un par, se corrige acá.
_PARES_DE_VECINOS = {
    "caba": """
        agronomia:villa-pueyrredon agronomia:parque-chas agronomia:villa-ortuzar agronomia:la-paternal
        agronomia:villa-del-parque agronomia:villa-devoto almagro:villa-crespo almagro:palermo almagro:recoleta
        almagro:balvanera almagro:boedo almagro:caballito balvanera:recoleta balvanera:san-cristobal
        balvanera:monserrat balvanera:san-nicolas barracas:la-boca barracas:san-telmo barracas:constitucion
        barracas:parque-patricios barracas:nueva-pompeya belgrano:nunez belgrano:coghlan belgrano:villa-urquiza
        belgrano:villa-ortuzar belgrano:colegiales belgrano:palermo boedo:caballito boedo:parque-chacabuco
        boedo:nueva-pompeya boedo:parque-patricios boedo:san-cristobal caballito:villa-crespo
        caballito:parque-chacabuco caballito:flores caballito:villa-general-mitre caballito:la-paternal
        chacarita:villa-ortuzar chacarita:colegiales chacarita:palermo chacarita:villa-crespo chacarita:la-paternal
        coghlan:saavedra coghlan:nunez coghlan:villa-urquiza colegiales:palermo colegiales:villa-ortuzar
        constitucion:monserrat constitucion:san-telmo constitucion:parque-patricios constitucion:san-cristobal
        flores:parque-chacabuco flores:nueva-pompeya flores:villa-soldati flores:parque-avellaneda flores:floresta
        flores:villa-santa-rita flores:villa-general-mitre floresta:parque-avellaneda floresta:velez-sarsfield
        floresta:monte-castro floresta:villa-santa-rita la-boca:san-telmo la-boca:puerto-madero
        la-paternal:villa-ortuzar la-paternal:villa-crespo la-paternal:villa-general-mitre
        la-paternal:villa-del-parque liniers:mataderos liniers:villa-luro liniers:versalles mataderos:villa-luro
        mataderos:parque-avellaneda mataderos:villa-lugano monte-castro:villa-devoto monte-castro:villa-santa-rita
        monte-castro:velez-sarsfield monte-castro:versalles monte-castro:villa-real monserrat:san-nicolas
        monserrat:puerto-madero monserrat:san-telmo nueva-pompeya:parque-patricios nueva-pompeya:villa-soldati
        nueva-pompeya:parque-chacabuco nunez:saavedra palermo:villa-crespo palermo:recoleta
        parque-avellaneda:villa-soldati parque-avellaneda:villa-lugano parque-avellaneda:villa-luro
        parque-avellaneda:velez-sarsfield parque-chas:villa-urquiza parque-chas:villa-ortuzar
        parque-chas:villa-pueyrredon parque-patricios:san-cristobal puerto-madero:retiro puerto-madero:san-nicolas
        puerto-madero:san-telmo recoleta:retiro recoleta:san-nicolas retiro:san-nicolas saavedra:villa-urquiza
        velez-sarsfield:villa-luro versalles:villa-real versalles:villa-luro villa-del-parque:villa-devoto
        villa-del-parque:villa-general-mitre villa-del-parque:villa-santa-rita villa-devoto:villa-pueyrredon
        villa-devoto:villa-real villa-general-mitre:villa-santa-rita villa-lugano:villa-soldati
        villa-lugano:villa-riachuelo villa-ortuzar:villa-urquiza villa-pueyrredon:villa-urquiza
        villa-riachuelo:villa-soldati
    """,
    "la-plata": """
        centro:la-loma centro:barrio-norte centro:meridiano-v centro:el-mondongo barrio-norte:tolosa
        barrio-norte:hipodromo el-mondongo:hipodromo tolosa:ringuelet ringuelet:gonnet gonnet:city-bell
        gonnet:gorina gorina:hernandez city-bell:villa-elisa villa-elisa:arturo-segui la-loma:san-carlos
        san-carlos:los-hornos los-hornos:lisandro-olmos lisandro-olmos:etcheverry meridiano-v:altos-de-san-lorenzo
        altos-de-san-lorenzo:villa-elvira el-mondongo:villa-elvira melchor-romero:abasto san-carlos:melchor-romero
    """,
}


def _vecinos() -> dict[str, dict[str, tuple[str, ...]]]:
    todos: dict[str, dict[str, set[str]]] = {localidad: {} for localidad in _PARES_DE_VECINOS}
    for localidad, pares in _PARES_DE_VECINOS.items():
        for par in pares.split():
            uno, otro = par.split(":")
            todos[localidad].setdefault(uno, set()).add(otro)
            todos[localidad].setdefault(otro, set()).add(uno)
    return {localidad: {barrio: tuple(sorted(suyos)) for barrio, suyos in barrios.items()}
            for localidad, barrios in todos.items()}


VECINOS = _vecinos()


def vecinos(localidad: str | None, barrio: str | None) -> tuple[str, ...]:
    """Los ids de los barrios que tocan a ese, en orden alfabético. Vacío si no está en la lista."""
    return VECINOS.get(localidad or "", {}).get(barrio or "", ())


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
