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

# Rangos de Cloudflare (los publica en https://www.cloudflare.com/ips). Render pone Cloudflare delante de los servicios.
# Se usan solo para leer X-Forwarded-For cuando falta CF-Connecting-IP (ver ip_del_pedido).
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


# Una IPv6 cuenta dos veces: por su /64 (el límite de siempre) y por su /48, con este múltiplo del límite. Un mismo
# cliente puede tener un /48 entero, que trae 65.536 redes /64: el balde por /64, solo, no alcanza. Es 4 y no 1 porque
# detrás de un /48 puede haber muchas casas o muchos celulares de una misma empresa; una IPv4 compartida ya vive con 1.
VECES_POR_RED = 4
_PREFIJO_DE_RED = 48


def red_de(clave: str) -> str | None:
    """El /48 de una clave que es un /64 de IPv6 (lo que devuelve ip_del_pedido); None para una IPv4 o lo que no es IP."""
    if not clave.endswith("/64"):
        return None
    try:
        return str(ipaddress.ip_network(clave).supernet(new_prefix=_PREFIJO_DE_RED))
    except ValueError:
        return None


def en_render() -> bool:
    """Render define RENDER=true en todos sus servicios."""
    return os.environ.get("RENDER", "").lower() == "true"


def _la_que_anoto_cloudflare(scope):
    """La IP de CF-Connecting-IP, si la cabecera vino una sola vez y trae una IP pública; si no, None."""
    valores = [valor for nombre, valor in scope.get("headers") or [] if nombre.lower() == b"cf-connecting-ip"]
    if len(valores) != 1:
        return None
    ip = _ip(valores[0].decode("latin-1"))
    return None if ip is None or _es_interna(ip) else ip


def ip_del_pedido(scope) -> str:
    """La IP (o el /64) de quien hizo el pedido, para contarle los pedidos.

    - Fuera de Render: la de la conexión.
    - En Render, la de CF-Connecting-IP. La anota Cloudflare, que Render pone delante de todos sus servicios, con la
      IP que se le conectó; a quien la manda escrita, Cloudflare le responde 403. Tiene que venir una sola vez y ser
      una IP pública.
    - En Render y sin esa cabecera (el chequeo de salud de Render, otro servicio de la misma cuenta), si la conexión
      viene de adentro (IP privada o loopback), X-Forwarded-For de derecha a izquierda: se saltean las IP internas,
      después una del borde de Cloudflare, y la siguiente es la que vale. Si la lista no tiene esa forma, la IP pública
      más a la derecha.
    - Lo que no es una IP nunca se usa como clave: queda la de la conexión.

    Por qué no X-Forwarded-For para lo que llega de afuera (ensayo en Render, 19/12/2026): a la app, Render le deja en
    esa cabecera lo primero que escribió el cliente, y uvicorn (que confía en 127.0.0.1, de donde llega la conexión en
    Render) pone ese valor como IP de la conexión. Con eso, un X-Forwarded-For inventado daba un balde nuevo en cada
    pedido, o gastaba el de otra IP.
    """
    cliente = scope.get("client")
    conexion = _ip(cliente[0]) if cliente else None
    if en_render():
        anotada = _la_que_anoto_cloudflare(scope)
        if anotada is not None:
            return _clave(anotada)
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
    """Ventana deslizante de 60 segundos por clave. Seguro entre hilos; con tope de claves (se olvidan las más viejas).

    Una clave de IPv6 (un /64) gasta además de la ventana de su /48, que deja pasar VECES_POR_RED veces el límite: ver
    VECES_POR_RED. Las redes se guardan aparte, con su propio tope: llenar la memoria de /64 no hace olvidar un /48."""

    def __init__(self, por_minuto: int, *, reloj: Callable[[], float] = time.monotonic, tope_claves: int = 20_000):
        self.por_minuto = por_minuto
        self._reloj = reloj
        self._tope = tope_claves
        self._ventanas: OrderedDict[str, deque[float]] = OrderedDict()
        self._redes: OrderedDict[str, deque[float]] = OrderedDict()
        self._candado = threading.Lock()

    def _ventana(self, donde: OrderedDict[str, deque[float]], clave: str, ahora: float) -> deque[float]:
        ventana = donde.get(clave)
        if ventana is None:
            ventana = donde[clave] = deque()
            while len(donde) > self._tope:
                donde.popitem(last=False)
        else:
            donde.move_to_end(clave)
        while ventana and ventana[0] <= ahora - 60:
            ventana.popleft()
        return ventana

    def pasar(self, clave: str, cuantos: int = 1) -> float:
        """Anota el pedido y devuelve 0 si entra; si no entra, cuántos segundos faltan para que entre.

        «cuantos»: un pedido que pesa como varios (una carga de muchas filas). Entran todos o ninguno: uno que no entra
        no gasta lugares, y la espera que devuelve es la de todos. Nunca pesa más que el límite entero."""
        ahora = self._reloj()
        red = red_de(clave)
        cuantos = max(1, min(cuantos, self.por_minuto))
        with self._candado:
            ventana = self._ventana(self._ventanas, clave, ahora)
            if len(ventana) + cuantos > self.por_minuto:
                return max(ventana[len(ventana) + cuantos - self.por_minuto - 1] + 60 - ahora, 0.001)
            if red is not None:
                de_la_red, tope = self._ventana(self._redes, red, ahora), self.por_minuto * VECES_POR_RED
                if len(de_la_red) + cuantos > tope:
                    return max(de_la_red[len(de_la_red) + cuantos - tope - 1] + 60 - ahora, 0.001)
                de_la_red.extend([ahora] * cuantos)
            ventana.extend([ahora] * cuantos)
            return 0.0


# --- Teléfonos equivocados por reserva ---


class IntentosFallidos:
    """Con 5 teléfonos equivocados para una misma reserva en 24 horas, esa reserva ya no se ve con el teléfono (ni la
    devuelve un reservar repetido) hasta que el más viejo de esos 5 cumpla 24 horas. Cuenta todas las conexiones
    juntas. Con el código para ver y cancelar se sigue viendo y cancelando.

    Sin esto, con un reserva_id que circuló (una captura, un chat compartido) y la máscara «+549******5678», faltan
    pocos dígitos para adivinar el teléfono: con característica 11 quedan unos 9.000 números posibles, con 221 unos 500
    y con una de 4 cifras (2254, Pinamar) unos 30. Por eso el tope es por reserva y no por conexión: contado por
    conexión, quien cambia de IP (un /56 de IPv6 trae 256 redes /64) prueba muchos más. Quien llama recibe siempre el
    mismo «no existe», así no se distingue. El costo: con el número de reserva, cualquiera le puede trabar a la dueña
    ver su reserva con el teléfono (está en «Límites conocidos» de decisiones.md).

    La memoria tiene tope, pero llenar la fila común no le devuelve intentos a nadie: la reserva que ya no entra queda
    trabada hasta que venzan sus fallos, no olvidada. Recién se olvida si también se llena la lista de las apartadas.
    """

    def __init__(self, maximo: int = 5, segundos: float = 24 * 3600, *, reloj: Callable[[], float] = time.monotonic,
                 tope_claves: int = 20_000, tope_trabadas: int = 200_000):
        self.maximo, self.segundos = maximo, segundos
        self._reloj = reloj
        self._tope, self._tope_trabadas = tope_claves, tope_trabadas
        # Las que todavía no llegaron al máximo, con tope.
        self._fallos: OrderedDict[str, deque[float]] = OrderedDict()
        # Las trabadas, aparte: si compartieran el tope, equivocarse en miles de reservas propias destrabaría una
        # ajena. Su tope es más alto y solo para que la memoria no crezca sin fin (cada una es una reserva de verdad
        # que recibió 5 teléfonos equivocados).
        self._trabadas: OrderedDict[str, deque[float]] = OrderedDict()
        # Las que el tope sacó de la fila común con menos fallos que el máximo. No se olvidan: si se olvidaran, con un
        # teléfono equivocado en cada una de miles de reservas propias alguien le devolvería los intentos a una ajena
        # que ya llevaba 4. Fallan hacia cerrado: quedan trabadas hasta que venzan sus fallos (la dueña sigue entrando
        # con el código). Van aparte de las trabadas para no empujarlas, con el mismo tope de memoria.
        self._sin_lugar: OrderedDict[str, deque[float]] = OrderedDict()
        self._candado = threading.Lock()

    def _vigentes(self, fallos: deque[float], ahora: float) -> deque[float]:
        while fallos and fallos[0] <= ahora - self.segundos:
            fallos.popleft()
        return fallos

    def _apartar(self, lista: OrderedDict[str, deque[float]], reserva_id: str, fallos: deque[float]) -> None:
        lista[reserva_id] = fallos
        while len(lista) > self._tope_trabadas:
            lista.popitem(last=False)

    def _guardar(self, reserva_id: str, fallos: deque[float], ahora: float, *, sin_lugar: bool = False) -> None:
        if len(fallos) >= self.maximo:
            self._apartar(self._trabadas, reserva_id, fallos)
        elif fallos and sin_lugar:  # ya no tenía lugar en la fila común: no vuelve a entrar por sumar otro fallo
            self._apartar(self._sin_lugar, reserva_id, fallos)
        elif fallos:
            self._fallos[reserva_id] = fallos
            if len(self._fallos) > self._tope:
                # Primero se van las que ya no tienen fallos vigentes; recién si igual no entra, la más vieja queda
                # apartada. Se recorre todo solo al pasar el tope.
                for vencida in [clave for clave, suyos in self._fallos.items() if not self._vigentes(suyos, ahora)]:
                    del self._fallos[vencida]
            while len(self._fallos) > self._tope:
                self._apartar(self._sin_lugar, *self._fallos.popitem(last=False))

    def bloqueada(self, reserva_id: str) -> bool:
        ahora = self._reloj()
        with self._candado:
            fallos = self._trabadas.get(reserva_id)
            if fallos is not None:
                if len(self._vigentes(fallos, ahora)) >= self.maximo:
                    return True
                del self._trabadas[reserva_id]  # pasó la ventana: vuelve a la fila común con los que le quedan
                self._guardar(reserva_id, fallos, ahora)
                return False
            fallos = self._sin_lugar.get(reserva_id)
            if fallos is None:
                return False
            if self._vigentes(fallos, ahora):
                return True
            del self._sin_lugar[reserva_id]  # vencieron todos sus fallos: arranca de cero
            return False

    def fallo(self, reserva_id: str) -> None:
        ahora = self._reloj()
        with self._candado:
            apartada = self._sin_lugar.pop(reserva_id, None)
            fallos = self._trabadas.pop(reserva_id, None) or apartada or self._fallos.pop(reserva_id, None) or deque()
            # La apartada sigue apartada mientras le queden fallos sin vencer; si ya vencieron todos, arranca de cero.
            sin_lugar = apartada is not None and bool(self._vigentes(apartada, ahora))
            self._vigentes(fallos, ahora).append(ahora)
            self._guardar(reserva_id, fallos, ahora, sin_lugar=sin_lugar)


# --- Los de esta corrida de la app ---


class Limites:
    def __init__(self) -> None:
        por_minuto = ajustes().mcp_llamadas_por_minuto
        # Las llamadas a las tools de /mcp que escriben (reservar, cancelar_reserva). initialize, tools/list y los
        # avisos no cuentan: si se cortaran, el agente perdería la conexión en medio de una reserva y no le llegaría
        # ningún texto que explique qué pasó.
        self.mcp = PorMinuto(por_minuto)
        # Las tools de /mcp que solo leen (buscar_negocios, ver_servicios, ver_horarios, ver_reserva), en otro balde y
        # con su propio número: así las consultas de una persona no le gastan el reservar a otra que llega por la
        # misma IP (la nube de un proveedor de agentes).
        self.mcp_lectura = PorMinuto(ajustes().mcp_lecturas_por_minuto)
        self.rest = PorMinuto(por_minuto)  # lo que escribe en /api/reservas: reservar y cancelar
        # Lo que solo lee en /api/reservas: buscar negocios, servicios y horarios, y ver una reserva. Con el número de
        # las tools que leen y no con el de escribir: la pantalla de vuelta de Mercado Pago consulta la reserva unas
        # 10 veces por minuto mientras espera el pago, y con 30 lecturas tres personas en la misma IP (el wifi de una
        # sala de espera) le cerraban la página a la cuarta.
        self.lectura = PorMinuto(ajustes().mcp_lecturas_por_minuto)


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
