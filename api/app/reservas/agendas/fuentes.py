"""Qué agendas hay y cuál usa cada negocio (res_negocios.fuente_agenda)."""

from app.reservas.agendas.base import Agenda
from app.reservas.agendas.propia import Propia
from app.reservas.ajustes import solo_demo
from app.reservas.modelos import Negocio

POR_DEFECTO = "propia"

# Una agenda nueva se suma acá (docs/reservas/agendas.md). La simulada de los tests no está: vive en tests/reservas/.
FUENTES: dict[str, Agenda] = {POR_DEFECTO: Propia()}


class FuenteDesconocida(RuntimeError):
    """El negocio tiene cargada una agenda que no está en FUENTES."""


def la(nombre: str) -> Agenda:
    if nombre not in FUENTES:
        raise FuenteDesconocida(f"No hay ninguna agenda «{nombre}». Las que hay: {', '.join(FUENTES)}.")
    return FUENTES[nombre]


def externa(negocio: Negocio) -> bool:
    """¿Los horarios de este negocio dependen además de una agenda de afuera?

    Con RESERVAS_SOLO_DEMO cerrado, solo puede ser el de demostración: un negocio real que ya la tenga cargada sigue con
    la propia, como si no la tuviera."""
    return negocio.fuente_agenda != POR_DEFECTO and (negocio.demo or not solo_demo())
