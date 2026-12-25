"""De qué conexión llega un pedido, también detrás de Render: para contarle los intentos a quien los hace.

Es el mismo código que usa el puente de reservas (rama «puente»), donde se probó contra Render."""

import ipaddress
import os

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
