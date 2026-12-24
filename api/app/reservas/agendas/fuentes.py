"""Qué agendas hay y cuál usa cada negocio (res_negocios.fuente_agenda)."""

from app.reservas.agendas.base import Agenda
from app.reservas.agendas.google import Google
from app.reservas.agendas.propia import Propia
from app.reservas.ajustes import solo_demo
from app.reservas.modelos import Negocio

POR_DEFECTO = "propia"

# Una agenda nueva se suma acá (docs/reservas/agendas.md). La simulada de los tests no está: vive en tests/reservas/.
FUENTES: dict[str, Agenda] = {POR_DEFECTO: Propia(), Google.nombre: Google()}


def disponibles() -> list[str]:
    """Las que se pueden elegir hoy. Google Calendar está en el código pero no se ofrece sin sus variables: sin ellas todo
    sigue como antes de que existiera."""
    return [nombre for nombre, agenda in FUENTES.items() if agenda.disponible()]


class FuenteDesconocida(RuntimeError):
    """El negocio tiene cargada una agenda que no está en FUENTES."""


def la(nombre: str) -> Agenda:
    if nombre not in FUENTES:
        raise FuenteDesconocida(f"No hay ninguna agenda «{nombre}». Las que hay: {', '.join(FUENTES)}.")
    return FUENTES[nombre]


def externa(negocio: Negocio) -> bool:
    """¿Los horarios de este negocio dependen además de una agenda de afuera?

    Con RESERVAS_SOLO_DEMO cerrado, solo pueden ser el de demostración y los marcados «de prueba»: un negocio real que
    ya la tenga cargada sigue con la propia, como si no la tuviera.

    Si la agenda cargada dejó de estar disponible (le sacaron las variables), sigue siendo externa: no se ofrece ningún
    horario hasta que vuelva o el negocio pase a la propia. Nunca se ofrece sin haber podido mirar."""
    return negocio.fuente_agenda != POR_DEFECTO and puede_usar_externa(negocio)


def puede_usar_externa(negocio: Negocio) -> bool:
    return bool(negocio.demo or negocio.prueba or not solo_demo())
