"""Límite de intentos fallidos con la clave del panel (ADMIN_CLAVE).

- Cuenta solo las claves equivocadas. Una correcta no gasta intentos, y un pedido sin clave tampoco: no prueba nada.
- Cuenta por conexión (ver ip_cliente.py), nunca entre todas juntas: si hubiera un tope general, cualquiera podría
  gastarlo y dejar a Valentino afuera de su propio panel.
- Con el límite pasado, esa conexión recibe 429 aunque la clave sea la correcta: si la correcta entrara igual, seguir
  probando serviría. La espera no se estira por insistir.

En memoria alcanza: es un solo proceso. Si la API se reinicia, la cuenta empieza de cero.
"""

import hmac
import logging
import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import HTTPException, Request

from .ip_cliente import VECES_POR_RED, ip_del_pedido, red_de

registro = logging.getLogger(__name__)

MAXIMO = 10
MINUTOS = 15
# Va en el 429 de la clave: así una pantalla lo distingue de otro 429 (el límite de pedidos por minuto).
FRENADA = "X-Intentos-Agotados"


class ClavesEquivocadas:
    """Ventana deslizante por conexión, con tope de memoria. Una IPv6 cuenta por su /64 y también por su /48."""

    def __init__(self, maximo: int = MAXIMO, segundos: float = MINUTOS * 60, *,
                 reloj: Callable[[], float] = time.monotonic, tope_claves: int = 20_000):
        self.maximo, self.segundos = maximo, segundos
        self._reloj = reloj
        self._tope = tope_claves
        self._fallos: OrderedDict[str, deque[float]] = OrderedDict()
        self._redes: OrderedDict[str, deque[float]] = OrderedDict()
        self._candado = threading.Lock()

    def _espera(self, donde: OrderedDict[str, deque[float]], clave: str, maximo: int, ahora: float) -> float:
        fallos = donde.get(clave)
        if fallos is None:
            return 0.0
        while fallos and fallos[0] <= ahora - self.segundos:
            fallos.popleft()
        if not fallos:
            del donde[clave]
            return 0.0
        return fallos[-maximo] + self.segundos - ahora if len(fallos) >= maximo else 0.0

    def _anotar(self, donde: OrderedDict[str, deque[float]], clave: str, ahora: float) -> None:
        donde.setdefault(clave, deque()).append(ahora)
        donde.move_to_end(clave)
        while len(donde) > self._tope:
            donde.popitem(last=False)

    def probar(self, conexion: str, correcta: bool) -> float:
        """Cuántos segundos tiene que esperar esa conexión; 0 si no está frenada. Si no lo está y la clave es
        equivocada, la anota. Mirar y anotar van juntos: muchos pedidos a la vez no pasan de más."""
        ahora = self._reloj()
        red = red_de(conexion)
        with self._candado:
            espera = self._espera(self._fallos, conexion, self.maximo, ahora)
            if red is not None:
                espera = max(espera, self._espera(self._redes, red, self.maximo * VECES_POR_RED, ahora))
            if espera > 0 or correcta:
                return espera
            self._anotar(self._fallos, conexion, ahora)
            if red is not None:
                self._anotar(self._redes, red, ahora)
            if len(self._fallos[conexion]) >= self.maximo:
                registro.warning("Panel: una conexión llegó al límite de claves equivocadas y queda frenada")
            return 0.0


_actuales = ClavesEquivocadas()


def arrancar() -> None:
    """Cada arranque de la app empieza de cero (los tests la arrancan muchas veces)."""
    global _actuales
    _actuales = ClavesEquivocadas()


def controlar_clave(pedido: Request, dada: str | None, clave: str) -> None:
    """Deja pasar solo con la clave correcta: 401 sin clave o con una equivocada, 429 si esa conexión está frenada."""
    if not dada:
        raise HTTPException(401, "Clave incorrecta.")
    correcta = hmac.compare_digest(dada.encode(), clave.encode())
    espera = _actuales.probar(ip_del_pedido(pedido.scope), correcta)
    if espera > 0:
        minutos = math.ceil(espera / 60)
        raise HTTPException(
            429, "Hubo demasiados intentos con una clave equivocada. Esperá "
                 f"{minutos} {'minuto' if minutos == 1 else 'minutos'} y probá de nuevo.",
            headers={"Retry-After": str(math.ceil(espera)), FRENADA: "1"})
    if not correcta:
        raise HTTPException(401, "Clave incorrecta.")
