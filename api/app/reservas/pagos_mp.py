"""El nombre de antes de la puerta de pagos. El código está en pagos/: flujo.py (reservar con seña, avisos, búsqueda de
pagos) y mercadopago.py (el adaptador: tokens, OAuth, preferencias, firma).

Queda para que lo que ya decía pagos_mp.algo (los tests y los scripts) ande igual: cada nombre se lee de allá, y
cambiarlo (monkeypatch) lo cambia allá, en cada módulo que lo tenga. El código nuevo usa pagos/ directo.
"""

import sys
from types import ModuleType

from .pagos import flujo, mercadopago


class _Fachada(ModuleType):
    """Un módulo en el que cada nombre es una propiedad que lee y escribe el de su dueño."""


def _reflejo(nombre: str, duenios: list[ModuleType]) -> property:
    def cambiar(_fachada, valor: object) -> None:
        for modulo in duenios:
            setattr(modulo, nombre, valor)

    return property(lambda _fachada: getattr(duenios[0], nombre), cambiar)


for _nombre in {*vars(flujo), *vars(mercadopago)}:
    if not _nombre.startswith("__"):
        setattr(_Fachada, _nombre, _reflejo(_nombre, [m for m in (flujo, mercadopago) if _nombre in vars(m)]))

sys.modules[__name__].__class__ = _Fachada
