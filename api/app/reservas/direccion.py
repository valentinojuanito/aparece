"""La dirección pública del puente: sale de una sola variable, RESERVAS_WEB_URL.

De ahí salen los links de los mails y de la agenda, la vuelta de un pago, la dirección de los datos estructurados, el
origen que se acepta por CORS y, cuando es un dominio propio, la dirección de la API: «api.» adelante. La web lee la misma
variable al compilar (web/next.config.ts) para los QR y los links de compartir.

    RESERVAS_WEB_URL=https://reservas.aparece.com.ar  →  la API está en https://api.reservas.aparece.com.ar

Con una dirección de prueba (onrender.com, la compu) no se deduce nada: la API está donde dicen MP_RESERVAS_REDIRECT_URI y
RESERVAS_MCP_HOSTS, como siempre. Los pasos para cambiarla y para volver atrás: docs/reservas/deploy.md.

No lee api/.env (lo hacen config.py y ajustes.py): scripts/chequeo_render.py importa este archivo y no tiene que ver
ninguna clave.
"""

import os
from urllib.parse import urlsplit

VARIABLE = "RESERVAS_WEB_URL"
DOMINIO = "aparece.com.ar"
VUELTA_MP = "/api/reservas/mp/oauth/vuelta"
# Google Calendar (agendas/google.py): adonde vuelve el dueño después de dar el permiso y adonde avisa Google un cambio.
VUELTA_GOOGLE = "/api/reservas/agendas/google/oauth/vuelta"
AVISOS_GOOGLE = "/api/reservas/agendas/google/avisos"


def _host(url: str | None) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def web_url() -> str | None:
    """RESERVAS_WEB_URL (por ejemplo https://reservas.aparece.com.ar), sin la barra del final, si es https. También http,
    pero solo a localhost o 127.0.0.1 (para probar en la compu). Si no, None: los mails van sin link, con el número y el
    código escritos (un link http se puede espiar en el camino, y con él se cancela el turno)."""
    url = (os.getenv(VARIABLE, "") or "").strip().rstrip("/")
    try:
        partes = urlsplit(url)
        partes.port  # un puerto que no es un número también es una dirección mal escrita
    except ValueError:
        return None
    if partes.query or partes.fragment or not partes.hostname:
        return None
    if partes.username is not None or partes.password is not None or "@" in partes.netloc:
        # «https://reservas.aparece.com.ar@otro.com» se lee como nuestro y va a otro sitio: el host es lo que sigue a la
        # arroba. Una dirección pública no lleva usuario ni clave.
        return None
    if partes.scheme == "https" or (partes.scheme == "http" and partes.hostname in ("localhost", "127.0.0.1")):
        return url
    return None


def es_de_render(url: str | None) -> bool:
    host = _host(url)
    return host == "onrender.com" or host.endswith(".onrender.com")


def es_de_prueba(url: str | None) -> bool:
    """¿Es una dirección que no se puede imprimir en un QR? Sin https, de esta máquina o de onrender.com."""
    return not (url or "").lower().startswith("https://") or "." not in _host(url) or es_de_render(url)


def es_de_aparece(url: str | None) -> bool:
    """¿Es aparece.com.ar o un subdominio suyo, con https?"""
    host = _host(url)
    return not es_de_prueba(url) and (host == DOMINIO or host.endswith("." + DOMINIO))


def origen(url: str | None) -> str | None:
    """«https://reservas.aparece.com.ar», sin ruta: así manda el navegador el Origin."""
    if not url:
        return None
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc}".lower()


def api_url(web: str | None = None) -> str | None:
    """La dirección pública de la API que le toca a esa web («api.» adelante), o None con una de prueba."""
    web = web or web_url()
    return None if es_de_prueba(web) else f"https://api.{_host(web)}"


def vuelta_de_mp(cargada: str) -> str:
    """Adonde vuelve el dueño después de autorizar en Mercado Pago; de su dominio salen también los avisos de pago.

    Con un dominio propio en RESERVAS_WEB_URL sale de ahí, aunque MP_RESERVAS_REDIRECT_URI siga con la de onrender.com: se
    cambia (y se vuelve atrás) una sola variable. Si MP_RESERVAS_REDIRECT_URI tiene otro dominio, alguien lo eligió y manda."""
    return _vuelta(cargada, VUELTA_MP)


def _vuelta(cargada: str, camino: str) -> str:
    api = api_url()
    return api + camino if api and (not cargada or es_de_render(cargada)) else cargada


def vuelta_de_google(cargada: str) -> str:
    """Adonde vuelve el dueño después de dar el permiso en Google (GOOGLE_RESERVAS_REDIRECT_URI). Como la de Mercado Pago:
    con un dominio propio en RESERVAS_WEB_URL sale de ahí."""
    return _vuelta(cargada, VUELTA_GOOGLE)


def avisos_de_google(vuelta: str) -> str:
    """Adonde manda Google los avisos de un calendario: la misma API que recibe la vuelta. Vacío si esa dirección no es
    https y de esa ruta: Google solo avisa a una dirección https."""
    partes = urlsplit(vuelta or "")
    if partes.scheme != "https" or not partes.hostname or partes.path != VUELTA_GOOGLE or partes.query or partes.fragment:
        return ""
    return f"https://{partes.netloc}{AVISOS_GOOGLE}"


def hosts_del_mcp() -> list[str]:
    """El dominio propio de la API, para sumar a RESERVAS_MCP_HOSTS: el conector anda con la dirección vieja y la nueva."""
    api = api_url()
    return [_host(api)] if api else []


def origenes_cors(cargados: list[str]) -> list[str]:
    """Los de CORS_ORIGINS y la dirección pública: la web vieja sigue andando mientras redirige a la nueva."""
    propio = origen(web_url())
    return [*cargados, *([propio] if propio and propio not in cargados else [])]
