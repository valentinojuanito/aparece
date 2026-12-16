"""Límites en memoria: pedidos por minuto por IP y teléfonos equivocados por reserva.

En memoria alcanza por ahora: un solo proceso (Render, plan gratis). Con más de un proceso, cada uno cuenta lo suyo.
Todo tiene tope de claves, así que nadie puede llenar la memoria inventando IPs.
"""

import ipaddress
import os
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from .ajustes import ajustes

# --- La IP de quien llama ---

# Rangos de Cloudflare (los publica en https://www.cloudflare.com/ips). Render pone Cloudflare delante de los servicios:
# el borde de Cloudflare queda anotado en X-Forwarded-For entre el cliente y los proxies internos de Render.
_CLOUDFLARE = [ipaddress.ip_network(red) for red in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
    "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
)]
_INTERNAS = [ipaddress.ip_network(red) for red in ("100.64.0.0/10",)]  # además de privadas y loopback


def _ip(texto: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Una IP escrita como texto, sin puerto. Las IPv6 que llevan una IPv4 adentro (::ffff:1.2.3.4) pasan a IPv4."""
    if not isinstance(texto, str):
        return None
    texto = texto.strip()
    if texto.startswith("[") and "]" in texto:  # [2001:db8::1]:443
        texto = texto[1:texto.index("]")]
    elif texto.count(":") == 1:  # 1.2.3.4:443
        texto = texto.split(":")[0]
    try:
        ip = ipaddress.ip_address(texto)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return ip.ipv4_mapped
    return ip


def _es_interna(ip) -> bool:
    return ip.is_private or ip.is_loopback or ip.is_link_local or any(
        ip.version == red.version and ip in red for red in _INTERNAS)


def _es_de_cloudflare(ip) -> bool:
    return any(ip.version == red.version and ip in red for red in _CLOUDFLARE)


def _clave(ip) -> str:
    """La clave del balde: la IPv4 entera o el /64 de una IPv6 (un cliente común tiene un /64 entero para él)."""
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def en_render() -> bool:
    """Render define RENDER=true en todos sus servicios."""
    return os.environ.get("RENDER", "").lower() == "true"


def ip_del_pedido(scope) -> str:
    """La IP (o el /64) de quien hizo el pedido, para contarle los pedidos.

    - Fuera de Render: la de la conexión.
    - En Render, si la conexión viene de adentro (IP privada o loopback: el proxy de Render), X-Forwarded-For. Se lee
      de derecha a izquierda, que es lo que agregó cada proxy: primero se saltean las IP internas de Render, después
      una del borde de Cloudflare, y la siguiente es la que vio Cloudflare. Nunca se toma la primera de la lista: esa
      la puede escribir el cliente. Si la lista no tiene esa forma, la IP pública más a la derecha.
    - Lo que no es una IP nunca se usa como clave: queda la de la conexión.
    """
    cliente = scope.get("client")
    conexion = _ip(cliente[0]) if cliente else None
    if conexion is not None and en_render() and _es_interna(conexion):
        entradas = []
        for nombre, valor in scope.get("headers") or []:
            if nombre.lower() == b"x-forwarded-for":
                entradas += valor.decode("latin-1").split(",")
        ips = [_ip(e) for e in entradas]
        while ips and ips[-1] is not None and _es_interna(ips[-1]):
            ips.pop()
        if len(ips) >= 2 and ips[-1] is not None and _es_de_cloudflare(ips[-1]) and ips[-2] is not None:
            return _clave(ips[-2])
        if ips and ips[-1] is not None:
            return _clave(ips[-1])
    if conexion is not None:
        return _clave(conexion)
    return f"sin-ip:{cliente[0] if cliente else ''}"[:60]  # «testclient» y otros que no son IP


# --- Pedidos por minuto ---


class PorMinuto:
    """Ventana deslizante de 60 segundos por clave. Seguro entre hilos; con tope de claves (se olvidan las más viejas)."""

    def __init__(self, por_minuto: int, *, reloj: Callable[[], float] = time.monotonic, tope_claves: int = 20_000):
        self.por_minuto = por_minuto
        self._reloj = reloj
        self._tope = tope_claves
        self._ventanas: OrderedDict[str, deque[float]] = OrderedDict()
        self._candado = threading.Lock()

    def pasar(self, clave: str) -> float:
        """Anota el pedido y devuelve 0 si entra; si no entra, cuántos segundos faltan para que entre uno."""
        ahora = self._reloj()
        with self._candado:
            ventana = self._ventanas.get(clave)
            if ventana is None:
                ventana = self._ventanas[clave] = deque()
                while len(self._ventanas) > self._tope:
                    self._ventanas.popitem(last=False)
            else:
                self._ventanas.move_to_end(clave)
            while ventana and ventana[0] <= ahora - 60:
                ventana.popleft()
            if len(ventana) >= self.por_minuto:
                return max(ventana[0] + 60 - ahora, 0.001)
            ventana.append(ahora)
            return 0.0


# --- Teléfonos equivocados por reserva ---


class IntentosFallidos:
    """Teléfonos equivocados para una reserva: con 5 desde una misma conexión, esa conexión no la consulta ni la cancela
    por una hora. Con 50 entre todas, nadie, también por una hora.

    Sin esto, con un reserva_id que circuló (una captura, un chat compartido) y la máscara «+549******5678», faltan
    pocos dígitos para adivinar el teléfono. Quien llama recibe siempre el mismo «no existe», así no se distingue.
    Se cuenta por conexión para que quien tiene el código ajeno se cierre a sí mismo y no le trabe la reserva a la
    dueña, que llama desde otra. El tope por reserva frena a quien prueba desde muchas conexiones a la vez.
    """

    def __init__(self, maximo: int = 5, segundos: float = 3600, *, maximo_por_reserva: int = 50,
                 reloj: Callable[[], float] = time.monotonic, tope_claves: int = 20_000):
        self.maximo, self.maximo_por_reserva, self.segundos = maximo, maximo_por_reserva, segundos
        self._reloj = reloj
        self._tope = tope_claves
        self._por_quien: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._por_reserva: OrderedDict[str, deque[float]] = OrderedDict()
        self._candado = threading.Lock()

    def _vigentes(self, tabla: OrderedDict, clave, ahora: float) -> deque[float]:
        fallos = tabla.get(clave) or deque()
        while fallos and fallos[0] <= ahora - self.segundos:
            fallos.popleft()
        return fallos

    def bloqueada(self, reserva_id: str, quien: str) -> bool:
        ahora = self._reloj()
        with self._candado:
            return (len(self._vigentes(self._por_quien, (reserva_id, quien), ahora)) >= self.maximo
                    or len(self._vigentes(self._por_reserva, reserva_id, ahora)) >= self.maximo_por_reserva)

    def fallo(self, reserva_id: str, quien: str) -> None:
        ahora = self._reloj()
        with self._candado:
            for tabla, clave in ((self._por_quien, (reserva_id, quien)), (self._por_reserva, reserva_id)):
                fallos = self._vigentes(tabla, clave, ahora)
                fallos.append(ahora)
                tabla[clave] = fallos
                tabla.move_to_end(clave)
                while len(tabla) > self._tope:
                    tabla.popitem(last=False)


# --- Los de esta corrida de la app ---


class Limites:
    def __init__(self, *, reloj: Callable[[], float] = time.monotonic) -> None:
        por_minuto = ajustes().mcp_llamadas_por_minuto
        # Las llamadas a tools de /mcp. initialize, tools/list y los avisos no cuentan: si se cortaran, el agente
        # perdería la conexión en medio de una reserva y no le llegaría ningún texto que explique qué pasó.
        self.mcp = PorMinuto(por_minuto, reloj=reloj)
        self.rest = PorMinuto(por_minuto, reloj=reloj)  # los POST de /api/reservas (reservar, consultar, cancelar)


_actuales: Limites | None = None
_candado = threading.Lock()
# Uno para todo el proceso: el reserva_id no se repite, así que no hace falta empezar de cero en cada arranque.
intentos_fallidos = IntentosFallidos()


def arrancar() -> None:
    """Cada arranque de la app empieza con las ventanas vacías (los tests arrancan la app muchas veces)."""
    global _actuales
    with _candado:
        _actuales = Limites()


def actuales() -> Limites:
    global _actuales
    with _candado:
        if _actuales is None:
            _actuales = Limites()
        return _actuales
