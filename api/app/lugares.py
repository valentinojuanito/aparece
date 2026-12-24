"""Lugares que un asistente puede nombrar junto a un negocio, para saber si habla de otra sucursal u otra ciudad.

No es un mapa: alcanza para las zonas donde trabaja Aparecé (La Plata, CABA y la costa) y las ciudades grandes.
Un lugar que no está acá no se usa para descartar nada.
"""

import re

from .nombres import normalizar

# ciudad -> barrios y localidades que quedan adentro. Los nombres repetidos en dos ciudades no van.
_BARRIOS = {
    "la plata": {
        "tolosa", "city bell", "gonnet", "villa elisa", "los hornos", "ringuelet", "villa elvira", "la loma",
        "melchor romero", "lisandro olmos", "el mondongo", "meridiano v", "altos de san lorenzo", "arturo segui",
    },
    "buenos aires": {
        "palermo", "palermo soho", "palermo hollywood", "palermo chico", "las canitas", "recoleta", "belgrano",
        "caballito", "almagro", "villa crespo", "nunez", "colegiales", "san telmo", "villa urquiza", "villa devoto",
        "flores", "boedo", "barracas", "retiro", "puerto madero", "chacarita", "villa del parque", "balvanera",
        "monserrat", "microcentro", "parque patricios", "liniers", "mataderos", "coghlan", "villa pueyrredon",
        "parque chacabuco", "la boca", "villa luro", "villa ortuzar", "paternal",
    },
}
_CIUDADES = {
    "la plata", "buenos aires", "pinamar", "carilo", "valeria del mar", "ostende", "villa gesell",
    "mar de las pampas", "mar azul", "mar del plata", "tandil", "bahia blanca", "rosario", "cordoba", "mendoza",
    "quilmes", "berisso", "ensenada", "lomas de zamora", "lanus", "avellaneda", "san isidro", "vicente lopez",
    "olivos", "tigre", "pilar", "moron", "ramos mejia", "necochea", "miramar", "san bernardo", "santa teresita",
    "mar de ajo", "san clemente", "bariloche", "salta", "tucuman", "neuquen", "santa fe", "parana", "montevideo",
    "punta del este", "madrid", "barcelona", "guadalajara", "ciudad de mexico", "monterrey", "santiago de chile",
    "bogota", "medellin", "asuncion", "miami", "sevilla", "valparaiso", "chascomus", "brandsen", "magdalena", "junin", "olavarria", "azul",
}
_ALIAS = {"caba": "buenos aires", "capital federal": "buenos aires", "ciudad de buenos aires": "buenos aires"}
_CIUDAD_DE = {barrio: ciudad for ciudad, barrios in _BARRIOS.items() for barrio in barrios}

LUGARES = _CIUDADES | set(_CIUDAD_DE) | set(_ALIAS)
# Las calles y plazas se llaman como ciudades («avenida Córdoba», «parque Saavedra»): eso no es un lugar.
VIAS = {
    "av", "avenida", "avda", "calle", "plaza", "plazoleta", "parque", "diagonal", "pasaje", "paseo", "bulevar",
    "boulevard", "ruta", "estacion", "peatonal", "costanera", "shopping", "galeria", "rambla", "camino", "autopista",
}
_LUGAR = re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorted(map(re.escape, LUGARES), key=len, reverse=True)) + r")(?![a-z0-9])")


def es_lugar(texto: str) -> bool:
    """«Palermo», «La Plata» o «Palermo Soho»: un lugar, no un negocio."""
    return normalizar(texto) in LUGARES


def _ubicar(lugar: str) -> tuple[str | None, str | None]:
    """(ciudad, barrio) de un lugar conocido."""
    lugar = _ALIAS.get(lugar, lugar)
    if lugar in _CIUDAD_DE:
        return _CIUDAD_DE[lugar], lugar
    return (lugar, None) if lugar in _CIUDADES else (None, None)


def de_la_zona(zona: str) -> tuple[str | None, str | None]:
    """(ciudad, barrio) de la zona del local: «el centro de La Plata» -> («la plata», «centro»)."""
    plano = normalizar(zona)
    ciudad = barrio = None
    for m in _LUGAR.finditer(plano):
        c, b = _ubicar(m.group())
        ciudad = ciudad or c
        barrio = barrio or b
    if ciudad and not barrio and re.search(r"\bcentro\b", plano):
        barrio = "centro"
    return ciudad, barrio


def lugares_en(plano: str) -> list[tuple[str, int, int]]:
    """Lugares conocidos en un texto ya pasado a minúsculas y sin tildes, con dónde están."""
    hallados = []
    for m in _LUGAR.finditer(plano):
        antes = plano[:m.start()].split()
        if antes and antes[-1].strip(".,(") in VIAS:
            continue
        if re.match(r"\s+(?:n[ro.º°]*\s*)?\d", plano[m.end():]):  # «Córdoba 1500» es una dirección
            continue
        hallados.append((m.group(), m.start(), m.end()))
    return hallados


def queda_afuera(lugar: str, zona: str) -> bool:
    """El lugar nombrado es otra ciudad u otro barrio que la zona del local. Si no se sabe, no."""
    ciudad_z, barrio_z = de_la_zona(zona)
    ciudad, barrio = _ubicar(lugar)
    if not ciudad_z or not ciudad:
        return False
    if ciudad != ciudad_z:
        return True
    return bool(barrio and barrio_z and barrio != barrio_z)
