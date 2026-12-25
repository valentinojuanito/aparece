"""Cliente mínimo de Google para la agenda de un negocio: OAuth y la API de Calendar v3, por HTTP con httpx. No toca la
base y no sabe nada de reservas.

Solo la API oficial, con el permiso que dio el dueño del negocio. Los permisos que se piden son los más chicos que
alcanzan (ALCANCES): ver libre u ocupado, ver la lista de calendarios y manejar solo los calendarios que crea Aparecé.
Con eso no se puede leer ni tocar ningún evento del dueño.

Nunca se escribe en un error ni en un log un token, un code ni el cuerpo de una respuesta (regla 8): un error lleva solo
el código HTTP y el motivo que da Google.

De dónde sale cada cosa: los métodos, sus parámetros y qué permiso acepta cada uno se confirmaron el 24/12/2026 con el
documento de descubrimiento de la API (revisión 20261216, www.googleapis.com/discovery/v1/apis/calendar/v3/rest). Las
guías de Google no se pudieron abrir desde donde se programó: quedan acá como referencia, y lo que depende de ellas y no
se pudo confirmar está en docs/reservas/ensayo-google.md, para mirar con un calendario de verdad.
- OAuth para aplicaciones web de servidor: developers.google.com/identity/protocols/oauth2/web-server
- Permisos de Calendar: developers.google.com/workspace/calendar/api/auth
- freeBusy.query, events.*, calendarList.list, calendars.insert, channels.stop: la referencia de la API v3
- Avisos (push): developers.google.com/workspace/calendar/api/guides/push
- Límites: developers.google.com/workspace/calendar/api/guides/quota
"""

import hashlib
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx

from app.reservas.agendas.base import SEGUNDOS_MAXIMOS, ErrorDeLaAgenda, FaltaConfigurar, SinPermiso
from app.reservas.ajustes import ajustes_google, faltan_para_google, nombrar_faltantes

AUTORIZACION = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOCAR = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/calendar/v3"

# Ver si un calendario está libre u ocupado, sin ver qué hay anotado (freeBusy.query).
ALCANCE_LIBRE_U_OCUPADO = "https://www.googleapis.com/auth/calendar.freebusy"
# Ver la lista de calendarios de la cuenta, para elegir cuál se mira (calendarList.list).
ALCANCE_LISTA = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
# Crear calendarios propios de la aplicación y manejar los eventos de esos calendarios, y de ningún otro.
ALCANCE_CALENDARIO_PROPIO = "https://www.googleapis.com/auth/calendar.app.created"
ALCANCES = (ALCANCE_LIBRE_U_OCUPADO, ALCANCE_LISTA, ALCANCE_CALENDARIO_PROPIO)

# Los tests reemplazan esto por un httpx.MockTransport: nunca se llama a Google de verdad en las pruebas.
transporte: httpx.BaseTransport | None = None
# Cuánto se espera un pedido, como mucho. Todos los de una operación juntos tienen su tope aparte (Sesion).
SEGUNDOS_POR_PEDIDO = 6.0
# Google corta por proyecto y por usuario, por minuto. Cuando avisa que se pasó, se deja de pedirle un rato por ese negocio.
SEGUNDOS_DE_FRENO = 30.0
PEDIDOS_POR_MINUTO = 600  # por usuario; el proyecto entero tiene 10.000
_LIMITES = ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded", "RESOURCE_EXHAUSTED")
# Un 403 que habla del proyecto de Aparecé en Google (la API apagada, la facturación), no del permiso que dio el dueño:
# conectar de nuevo no lo arregla, así que no es un permiso perdido.
_DEL_PROYECTO = ("accessNotConfigured", "SERVICE_DISABLED", "billingNotEnabled", "BILLING_DISABLED")
_MOTIVO = re.compile(r"[A-Za-z0-9_.-]{1,40}")
# De un evento se pide solo esto: nunca el título, las notas ni los invitados.
CAMPOS_DE_EVENTO = "id,status,start,end,transparency,extendedProperties/private"

_dormir = time.sleep
_candado = threading.Lock()
_accesos: dict[str, tuple[str, float]] = {}  # huella del permiso → (access token, hasta cuándo sirve)
_frenos: dict[str, float] = {}  # huella del permiso → hasta cuándo no se le pide nada a Google


class ErrorGoogle(ErrorDeLaAgenda):
    """Google no respondió o respondió con error. Solo el código HTTP y el motivo, nunca el cuerpo."""

    def __init__(self, estado: int | None, motivo: str = "") -> None:
        self.estado = estado  # None: no hubo respuesta (red, tiempo agotado, freno)
        self.motivo = motivo
        texto = f"Google respondió {estado}" if estado else "No se pudo hablar con Google"
        super().__init__(f"{texto} ({motivo})" if motivo else texto)


class PermisoPerdido(ErrorGoogle, SinPermiso):
    """Google ya no deja entrar con ese permiso (venció, lo quitaron) o lo elegido ya no está. Hay que conectar de nuevo."""


class SyncVencido(Exception):
    """Google ya no acepta ese syncToken (410): hay que leer todo de nuevo."""


def olvidar() -> None:
    """Para los tests: sin tokens en memoria ni frenos."""
    with _candado:
        _accesos.clear()
        _frenos.clear()


def _motivo(respuesta: httpx.Response) -> str:
    """El motivo que da Google, si tiene forma de código. Nunca el mensaje, que puede repetir lo que se mandó."""
    try:
        error = respuesta.json().get("error")
    except (ValueError, AttributeError):
        return ""
    if isinstance(error, dict):
        errores = error.get("errors")
        error = (errores[0].get("reason") if isinstance(errores, list) and errores and isinstance(errores[0], dict)
                 else None) or error.get("status")
    return error if isinstance(error, str) and _MOTIVO.fullmatch(error) else ""


def _json(respuesta: httpx.Response) -> dict:
    if not respuesta.content:
        return {}
    try:
        datos = respuesta.json()
    except ValueError:
        raise ErrorGoogle(respuesta.status_code, "respuesta_ilegible") from None
    if not isinstance(datos, dict):
        raise ErrorGoogle(respuesta.status_code, "respuesta_ilegible")
    return datos


def z(momento: datetime) -> str:
    """Un instante como lo pide Google (RFC 3339), en UTC."""
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def instante(texto: object) -> datetime | None:
    """Un instante de Google (con «Z» o con su diferencia horaria), en UTC. None si no lo es."""
    try:
        momento = datetime.fromisoformat(str(texto))
    except ValueError:
        return None
    return momento.astimezone(timezone.utc) if momento.tzinfo is not None else None


# --- OAuth ---


def _configurado() -> None:
    faltan = faltan_para_google()
    if faltan:
        raise FaltaConfigurar("Para usar Google Calendar falta configurar: " + nombrar_faltantes(faltan) + ".")


def url_de_autorizacion(*, state: str, code_challenge: str) -> str:
    """Adonde va el dueño a dar el permiso. access_type=offline y prompt=consent: así Google entrega un permiso que se
    puede renovar sin que el dueño vuelva a entrar."""
    _configurado()
    a = ajustes_google()
    return AUTORIZACION + "?" + urlencode({
        "client_id": a.client_id, "redirect_uri": a.redirect_uri, "response_type": "code", "scope": " ".join(ALCANCES),
        "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": code_challenge,
        "code_challenge_method": "S256"})


def _oauth(cliente: httpx.Client, url: str, datos: dict, espera: float) -> dict:
    try:
        respuesta = cliente.post(url, data=datos, timeout=espera)
    except httpx.HTTPError:
        raise ErrorGoogle(None, "sin_respuesta") from None
    if respuesta.status_code >= 300:
        motivo = _motivo(respuesta)
        if respuesta.status_code == 400 and motivo == "invalid_grant":
            raise PermisoPerdido(400, motivo)
        raise ErrorGoogle(respuesta.status_code, motivo)
    return _json(respuesta)


def canjear_code(code: str, code_verifier: str) -> dict:
    """El code de la vuelta, por los tokens. Devuelve la respuesta de Google (access_token, refresh_token, scope…)."""
    _configurado()
    a = ajustes_google()
    with httpx.Client(transport=transporte) as cliente:
        return _oauth(cliente, TOKEN, {"client_id": a.client_id, "client_secret": a.client_secret, "code": code,
                                       "code_verifier": code_verifier, "grant_type": "authorization_code",
                                       "redirect_uri": a.redirect_uri}, SEGUNDOS_POR_PEDIDO)


def revocar(token: str) -> bool:
    """Le saca a Aparecé el permiso de esa cuenta. Devuelve si Google lo confirmó. Nunca levanta: desconectar no depende
    de que Google conteste."""
    try:
        with httpx.Client(transport=transporte) as cliente:
            return cliente.post(REVOCAR, data={"token": token}, timeout=SEGUNDOS_POR_PEDIDO).status_code == 200
    except httpx.HTTPError:
        return False


def recordar_acceso(refresh_token: str, datos: dict) -> None:
    """El access token que vino al canjear el code sirve un rato: no hace falta pedir otro enseguida."""
    _guardar_acceso(_huella(refresh_token), datos)


def _huella(refresh_token: str) -> str:
    return hashlib.sha256(refresh_token.encode()).hexdigest()[:24]


def _guardar_acceso(clave: str, datos: dict) -> str:
    acceso, dura = datos.get("access_token"), datos.get("expires_in")
    if not isinstance(acceso, str) or not acceso:
        raise ErrorGoogle(200, "sin_access_token")
    segundos = dura if isinstance(dura, int) and not isinstance(dura, bool) and dura > 0 else 300
    with _candado:
        _accesos[clave] = (acceso, time.monotonic() + max(segundos - 120, 30))  # se renueva un par de minutos antes
    return acceso


# --- La API de Calendar ---


class Sesion:
    """Los pedidos de una operación, con el permiso de un negocio y un tope de tiempo para todos juntos (menos que
    base.SEGUNDOS_MAXIMOS). El access token queda en memoria, nunca en la base: se pide con el permiso guardado.

        with Sesion(permiso) as g:
            g.ocupado(...)
    """

    def __init__(self, refresh_token: str, *, segundos: float = SEGUNDOS_MAXIMOS - 2) -> None:
        _configurado()
        if not refresh_token:
            raise PermisoPerdido(None, "sin_conexion")
        self._refresh = refresh_token
        self._clave = _huella(refresh_token)
        self._hasta = time.monotonic() + segundos
        self._cliente = httpx.Client(transport=transporte)

    def __enter__(self) -> "Sesion":
        return self

    def __exit__(self, *_error) -> None:
        self._cliente.close()

    def _espera(self) -> float:
        queda = self._hasta - time.monotonic()
        if queda <= 0.2:
            raise ErrorGoogle(None, "sin_tiempo")
        return min(SEGUNDOS_POR_PEDIDO, queda)

    def _acceso(self, *, nuevo: bool = False) -> str:
        with _candado:
            guardado = _accesos.get(self._clave)
        if guardado is not None and not nuevo and guardado[1] > time.monotonic():
            return guardado[0]
        a = ajustes_google()
        datos = _oauth(self._cliente, TOKEN, {"client_id": a.client_id, "client_secret": a.client_secret,
                                              "grant_type": "refresh_token", "refresh_token": self._refresh},
                       self._espera())
        return _guardar_acceso(self._clave, datos)

    def pedir(self, metodo: str, ruta: str, *, query: dict | None = None, cuerpo: dict | None = None,
              tambien: tuple[int, ...] = (), reintentar: bool = True) -> tuple[int, dict]:
        """Un pedido a la API. Devuelve (código, cuerpo). «tambien»: códigos que para quien llama no son un error.

        Sin respuesta o con un 5xx se prueba una vez más (salvo «reintentar» en false, para lo que crearía dos cosas). Con
        el aviso de que se pasó el límite se espera un segundo y se prueba una vez más; si sigue, se frena un rato. Con
        401 se pide un access token nuevo, una vez."""
        with _candado:
            if _frenos.get(self._clave, 0) > time.monotonic():
                raise ErrorGoogle(None, "frenado")
        intentos, renovado = 0, False
        while True:
            intentos += 1
            ultimo = intentos >= 2 or not reintentar
            try:
                respuesta = self._cliente.request(
                    metodo, API + ruta, params=query, json=cuerpo, timeout=self._espera(),
                    headers={"Authorization": f"Bearer {self._acceso(nuevo=renovado and intentos == 1)}"})
            except httpx.HTTPError:
                if ultimo:
                    raise ErrorGoogle(None, "sin_respuesta") from None
                _dormir(0.3)
                continue
            estado = respuesta.status_code
            if estado < 300 or estado in tambien:
                return estado, _json(respuesta)
            motivo = _motivo(respuesta)
            if estado == 401:
                if renovado:
                    raise PermisoPerdido(401, motivo)
                renovado, intentos = True, 0  # el access token pudo vencer antes de lo que dijo: uno nuevo, y de vuelta
                continue
            if estado == 429 or (estado == 403 and motivo in _LIMITES):
                if ultimo:
                    with _candado:
                        _frenos[self._clave] = time.monotonic() + SEGUNDOS_DE_FRENO
                    raise ErrorGoogle(estado, motivo or "limite")
                _dormir(1.0)
                continue
            if estado == 403 and motivo not in _DEL_PROYECTO:
                raise PermisoPerdido(403, motivo)
            if estado >= 500 and not ultimo:
                _dormir(0.3)
                continue
            raise ErrorGoogle(estado, motivo)

    # --- Calendarios ---

    def calendarios(self) -> list[dict]:
        """Los calendarios de la cuenta: id, nombre, si es el principal y con qué permiso. Solo eso."""
        calendarios, pagina = [], None
        for _ in range(20):
            _, datos = self.pedir("GET", "/users/me/calendarList", query={
                "maxResults": "250", "minAccessRole": "freeBusyReader",
                "fields": "items(id,summary,summaryOverride,primary,accessRole),nextPageToken"}
                | ({"pageToken": pagina} if pagina else {}))
            calendarios += [c for c in datos.get("items") or [] if isinstance(c, dict) and isinstance(c.get("id"), str)]
            pagina = datos.get("nextPageToken")
            if not pagina:
                break
        return calendarios

    def crear_calendario(self, nombre: str, zona: str) -> str:
        _, datos = self.pedir("POST", "/calendars", cuerpo={"summary": nombre, "timeZone": zona}, reintentar=False)
        if not isinstance(datos.get("id"), str) or not datos["id"]:
            raise ErrorGoogle(200, "sin_id")
        return datos["id"]

    def esta(self, calendario: str) -> bool:
        """¿Ese calendario propio sigue ahí y se puede leer con este permiso?"""
        try:
            estado, _ = self.pedir("GET", _eventos(calendario), query={"maxResults": "1", "fields": "nextPageToken"},
                                   tambien=(404,))
        except PermisoPerdido as error:
            if error.estado != 403:
                raise
            return False
        return estado != 404

    def ocupado(self, calendarios: list[str], desde: datetime, hasta: datetime) -> dict[str, list[tuple[datetime, datetime]]]:
        """Los tramos ocupados de cada calendario entre dos instantes: solo cuándo, nunca qué. Si uno no se pudo leer,
        error: nunca una respuesta a medias."""
        ocupado: dict[str, list[tuple[datetime, datetime]]] = {}
        unicos = list(dict.fromkeys(calendarios))
        for n in range(0, len(unicos), 50):  # calendarExpansionMax
            tanda = unicos[n:n + 50]
            _, datos = self.pedir("POST", "/freeBusy", cuerpo={"timeMin": z(desde), "timeMax": z(hasta), "timeZone": "UTC",
                                                               "items": [{"id": c} for c in tanda]})
            leidos = datos.get("calendars") if isinstance(datos.get("calendars"), dict) else {}
            for calendario in tanda:
                suyo = leidos.get(calendario)
                if not isinstance(suyo, dict):
                    raise ErrorGoogle(200, "calendario_sin_respuesta")
                if suyo.get("errors"):
                    motivo = suyo["errors"][0].get("reason") if isinstance(suyo["errors"][0], dict) else ""
                    motivo = motivo if isinstance(motivo, str) and _MOTIVO.fullmatch(motivo) else "error"
                    if motivo == "notFound":  # lo borraron, o esa cuenta ya no lo ve
                        raise PermisoPerdido(404, motivo)
                    raise ErrorGoogle(200, motivo)
                tramos = []
                if not isinstance(suyo.get("busy"), list):
                    raise ErrorGoogle(200, "calendario_sin_ocupado")  # sin la lista no se sabe: no es «todo libre»
                for tramo in suyo["busy"]:
                    a, b = instante(tramo.get("start")), instante(tramo.get("end"))
                    if a is None or b is None:
                        raise ErrorGoogle(200, "tramo_ilegible")
                    if a < hasta and desde < b:
                        tramos.append((a, b))
                ocupado[calendario] = tramos
        return ocupado

    # --- Eventos del calendario propio ---

    def eventos(self, calendario: str, **query: str) -> tuple[list[dict], str | None]:
        """Los eventos del calendario propio, con todas sus páginas, y el syncToken para seguir desde ahí. SyncVencido si
        Google ya no acepta el que se mandó. Si el calendario no está, PermisoPerdido."""
        eventos, pagina = [], None
        for _ in range(40):
            estado, datos = self.pedir("GET", _eventos(calendario), tambien=(404, 410), query={
                "maxResults": "2500", "fields": f"items({CAMPOS_DE_EVENTO}),nextPageToken,nextSyncToken"}
                | query | ({"pageToken": pagina} if pagina else {}))
            if estado == 410:
                raise SyncVencido()
            if estado == 404:
                raise PermisoPerdido(404, "notFound")
            eventos += [e for e in datos.get("items") or [] if isinstance(e, dict) and isinstance(e.get("id"), str)]
            pagina = datos.get("nextPageToken")
            if not pagina:
                sync = datos.get("nextSyncToken")
                return eventos, sync if isinstance(sync, str) and sync else None
        raise ErrorGoogle(200, "demasiadas_paginas")

    def insertar(self, calendario: str, cuerpo: dict, *, reintentar: bool = True) -> bool:
        """Crea el evento con el id que trae. False si ese id ya existe (vivo o borrado). Sin avisarle a nadie.

        «reintentar» en false para un id que no se va a poder reconocer después (uno al azar): si la respuesta se corta,
        probar de nuevo daría «ya existe» sin saber que lo creó este mismo pedido."""
        estado, _ = self.pedir("POST", _eventos(calendario), query={"sendUpdates": "none"}, cuerpo=cuerpo,
                               tambien=(404, 409), reintentar=reintentar)
        if estado == 404:
            raise PermisoPerdido(404, "notFound")
        return estado != 409

    def leer(self, calendario: str, evento: str) -> dict | None:
        estado, datos = self.pedir("GET", _eventos(calendario, evento), query={"fields": CAMPOS_DE_EVENTO},
                                   tambien=(404,))
        return None if estado == 404 else datos

    def cambiar(self, calendario: str, evento: str, cuerpo: dict) -> bool:
        """Cambia lo que trae el cuerpo. False si el evento ya no está."""
        estado, _ = self.pedir("PATCH", _eventos(calendario, evento), query={"sendUpdates": "none"}, cuerpo=cuerpo,
                               tambien=(404, 410))
        return estado not in (404, 410)

    def borrar(self, calendario: str, evento: str) -> None:
        """Si ya no está (404 o 410), no es un error."""
        self.pedir("DELETE", _eventos(calendario, evento), query={"sendUpdates": "none"}, tambien=(404, 410))

    # --- Avisos ---

    def vigilar(self, calendario: str, *, canal: str, token: str, direccion: str, segundos: int) -> tuple[str, datetime]:
        """Le pide a Google que avise a «direccion» cuando cambie ese calendario. Devuelve el id del recurso (hace falta
        para cortar el aviso) y cuándo vence, según Google."""
        _, datos = self.pedir("POST", _eventos(calendario, "watch"), reintentar=False, cuerpo={
            "id": canal, "type": "web_hook", "address": direccion, "token": token, "params": {"ttl": str(segundos)}})
        recurso, vence = datos.get("resourceId"), datos.get("expiration")
        if not isinstance(recurso, str) or not recurso or not str(vence).isdigit():
            raise ErrorGoogle(200, "canal_ilegible")
        return recurso, datetime.fromtimestamp(int(vence) / 1000, timezone.utc)

    def parar(self, canal: str, recurso: str) -> None:
        """Corta un aviso. Si ya no existe, no es un error."""
        self.pedir("POST", "/channels/stop", cuerpo={"id": canal, "resourceId": recurso}, tambien=(404,))


def _eventos(calendario: str, *mas: str) -> str:
    return "/calendars/" + quote(calendario, safe="") + "/events" + "".join("/" + quote(parte, safe="") for parte in mas)


SEMANA = int(timedelta(days=7).total_seconds())
