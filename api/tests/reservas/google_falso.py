"""Un Google de mentira para los tests (regla 7: nunca se llama al de verdad).

Se enchufa en agendas/google_api.transporte con httpx.MockTransport y hace lo que la documentación de Google dice que
hacen OAuth y la API de Calendar v3 (el documento de descubrimiento, revisión 20261216): el permiso con PKCE y refresh
token, la lista de calendarios, libre/ocupado, los eventos con su syncToken y los canales de avisos.

Como el de verdad con los permisos que pide Aparecé (google_api.ALCANCES):
- libre/ocupado se puede pedir de cualquier calendario de la cuenta;
- los eventos se leen y se escriben solo en un calendario que creó la aplicación (calendar.app.created). En los demás, 403:
  si el adaptador intentara leer un evento del dueño, el test falla.

Anota cada pedido para que los tests miren qué se mandó. Los eventos del dueño llevan título y notas con datos de una
persona, para probar que nunca se leen.
"""

import base64
import hashlib
import itertools
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

import httpx

CONFIG = {
    "GOOGLE_RESERVAS_CLIENT_ID": "1234567890-aparece.apps.googleusercontent.com",
    "GOOGLE_RESERVAS_CLIENT_SECRET": "secreto-del-cliente-de-google-0001",
    "GOOGLE_RESERVAS_REDIRECT_URI": "https://reservas.aparece.test/api/reservas/agendas/google/oauth/vuelta",
    "RESERVAS_CLAVE_CIFRADO": "una-clave-larga-de-prueba-para-cifrar-tokens-0123456789",
    "ADMIN_CLAVE": "clave-larga-del-panel-de-reservas-0001",
}
AVISOS_URL = "https://reservas.aparece.test/api/reservas/agendas/google/avisos"
PRINCIPAL = "dra.ana@gmail.com"
BSAS = "America/Argentina/Buenos_Aires"
# Lo que tiene un evento del dueño y nunca tiene que llegar a Aparecé.
TITULO_AJENO = "Paciente Juan Pérez - conducto"
NOTAS_AJENAS = "Llamar al 221 555-9999. Alérgico a la penicilina."

_ID_DE_EVENTO = re.compile(r"[a-v0-9]{5,1024}")


def _json(cuerpo: dict, estado: int = 200) -> httpx.Response:
    return httpx.Response(estado, json=cuerpo)


def _error(estado: int, motivo: str) -> httpx.Response:
    return httpx.Response(estado, json={"error": {"code": estado, "message": "error de prueba",
                                                  "errors": [{"domain": "global", "reason": motivo,
                                                              "message": "error de prueba"}]}})


def _instante(texto: str) -> datetime:
    momento = datetime.fromisoformat(texto)
    assert momento.tzinfo is not None, f"Google pide la hora con su zona: {texto}"
    return momento.astimezone(timezone.utc)


def _z(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Pedido:
    operacion: str
    metodo: str
    ruta: str
    query: dict
    cuerpo: dict
    token: str | None


@dataclass
class Calendario:
    id: str
    summary: str
    timeZone: str = BSAS
    primary: bool = False
    accessRole: str = "owner"
    de_la_app: bool = False
    eventos: dict[str, dict] = field(default_factory=dict)


class GoogleFalso:
    def __init__(self) -> None:
        self.pedidos: list[Pedido] = []
        self.calendarios: dict[str, Calendario] = {
            PRINCIPAL: Calendario(PRINCIPAL, "Dra. Ana", primary=True),
            "consultorio@group.calendar.google.com": Calendario("consultorio@group.calendar.google.com", "Consultorio"),
            "feriados@group.v.calendar.google.com": Calendario("feriados@group.v.calendar.google.com", "Feriados",
                                                               accessRole="reader"),
        }
        # Los permisos que tilda el dueño en la pantalla de Google. None: todos los que se piden.
        self.concede: list[str] | None = None
        self.expires_in = 3599
        self.fallas: dict[str, list] = {}  # operación → [respuesta forzada, cuántas veces (None: siempre)]
        self.cortadas: set[str] = set()  # se hace lo pedido, pero la respuesta se pierde
        self.despues: dict[str, object] = {}  # operación → algo que pasa en Google justo después de atenderla (una vez)
        self.canales: dict[str, dict] = {}
        self.parados: list[str] = []
        self.revocados: list[str] = []
        self.emitidos: list[str] = []  # todo code y token que se entregó, para buscarlos en logs y respuestas
        self.sync_minimo = 0  # los syncToken de antes ya no valen (410)
        self.ahora: datetime | None = None  # la hora de Google, para saber cuándo vence un canal
        self._codes: dict[str, dict] = {}
        self._refresh: dict[str, list[str]] = {}  # refresh token vivo → permisos
        self._access: dict[str, list[str]] = {}
        self._seq = 0
        self._cambios: list[tuple[int, str, str]] = []  # (número, calendario, evento)
        self._numero = itertools.count(1)

    # --- Lo que hace el dueño en Google ---

    def autorizar(self, link: str) -> tuple[str, str]:
        """El dueño abre el link y acepta: Google lo manda de vuelta con code y state."""
        parametros = {k: v[0] for k, v in parse_qs(urlparse(link).query).items()}
        assert urlparse(link).netloc == "accounts.google.com"
        code = "code-" + secrets.token_urlsafe(24)
        self._codes[code] = parametros | {"concede": self.concede or parametros["scope"].split()}
        self.emitidos.append(code)
        return code, parametros["state"]

    def revocar_permiso(self) -> None:
        """El dueño le saca el acceso a Aparecé desde su cuenta de Google (o el permiso venció)."""
        self._refresh.clear()
        self._access.clear()

    def vencer_access(self) -> None:
        self._access.clear()

    def ocupar(self, inicio: datetime, minutos: int = 30, calendario: str = PRINCIPAL, **campos) -> str:
        """El dueño anota algo suyo. Con título y notas de una persona: eso no se tiene que leer nunca."""
        fin = inicio + timedelta(minutes=minutos)
        return self._guardar(calendario, {
            "summary": TITULO_AJENO, "description": NOTAS_AJENAS, "status": "confirmed",
            "start": {"dateTime": inicio.isoformat()}, "end": {"dateTime": fin.isoformat()}} | campos)

    def todo_el_dia(self, dia: date, calendario: str = PRINCIPAL, *, libre: bool = False) -> str:
        """Un evento de día entero. En Google nacen como «disponible» (transparent) salvo que se los marque ocupados."""
        return self._guardar(calendario, {
            "summary": TITULO_AJENO, "status": "confirmed", "start": {"date": dia.isoformat()},
            "end": {"date": (dia + timedelta(days=1)).isoformat()}} | ({"transparency": "transparent"} if libre else {}))

    def mover(self, id_evento: str, inicio: datetime, calendario: str | None = None) -> None:
        cal = self._calendario_de(id_evento, calendario)
        evento = cal.eventos[id_evento]
        dura = _instante(evento["end"]["dateTime"]) - _instante(evento["start"]["dateTime"])
        evento["start"], evento["end"] = {"dateTime": inicio.isoformat()}, {"dateTime": (inicio + dura).isoformat()}
        self._cambio(cal.id, id_evento)

    def borrar(self, id_evento: str, calendario: str | None = None) -> None:
        cal = self._calendario_de(id_evento, calendario)
        cal.eventos[id_evento]["status"] = "cancelled"
        self._cambio(cal.id, id_evento)

    def borrar_calendario(self, calendario: str) -> None:
        del self.calendarios[calendario]

    def propio(self) -> Calendario | None:
        return next((c for c in self.calendarios.values() if c.de_la_app), None)

    def eventos_propios(self, *, con_borrados: bool = False) -> list[dict]:
        cal = self.propio()
        return [] if cal is None else [e for e in cal.eventos.values() if con_borrados or e["status"] != "cancelled"]

    def del_turno(self, reserva_id: str) -> list[dict]:
        return [e for e in self.eventos_propios()
                if e.get("extendedProperties", {}).get("private", {}).get("reserva") == reserva_id]

    def aviso(self, canal_id: str | None = None, estado: str = "exists") -> dict:
        """Los encabezados del aviso que Google manda por ese canal (el último, si no se dice cuál)."""
        canal = self.canales[canal_id or list(self.canales)[-1]]
        return {"x-goog-channel-id": canal["id"], "x-goog-channel-token": canal.get("token", ""),
                "x-goog-resource-id": canal["resourceId"], "x-goog-resource-state": estado,
                "x-goog-message-number": "1"}

    # --- Para hacerlo fallar ---

    def fallar(self, operacion: str, como: object = "red", veces: int | None = None) -> None:
        """«como»: «red» (no contesta), un código HTTP, o (código, motivo). «todo» vale para cualquier operación."""
        self.fallas[operacion] = [como, veces]

    def volver(self) -> None:
        self.fallas.clear()
        self.cortadas.clear()

    def cuantas(self, *operaciones: str) -> int:
        return sum(p.operacion in operaciones for p in self.pedidos) if operaciones else len(self.pedidos)

    # --- El transporte ---

    def atender(self, pedido: httpx.Request) -> httpx.Response:
        operacion, hacer = self._ruta(pedido)
        url = urlparse(str(pedido.url))
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        crudo = pedido.content.decode() if pedido.content else ""
        if pedido.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
            cuerpo = {k: v[0] for k, v in parse_qs(crudo).items()}
        else:
            cuerpo = json.loads(crudo) if crudo else {}
        token = (pedido.headers.get("authorization") or "").removeprefix("Bearer ") or None
        self.pedidos.append(Pedido(operacion, pedido.method, unquote(url.path), query, cuerpo, token))
        for clave in (operacion, "todo"):
            if clave in self.fallas:
                como, veces = self.fallas[clave]
                if veces is not None:
                    self.fallas[clave][1] = veces - 1
                    if veces <= 1:
                        del self.fallas[clave]
                if como == "red":
                    raise httpx.ConnectError("Google no contesta (de prueba)", request=pedido)
                estado, motivo = como if isinstance(como, tuple) else (como, "backendError")
                return _error(estado, motivo)
        if operacion not in ("token", "revocar") and token not in self._access:
            return _error(401, "authError")
        respuesta = hacer(query, cuerpo)
        if operacion in self.despues:
            self.despues.pop(operacion)()
        if operacion in self.cortadas:
            self.cortadas.discard(operacion)
            raise httpx.ReadTimeout("se cortó la respuesta (de prueba)", request=pedido)
        return respuesta

    def _ruta(self, pedido: httpx.Request):
        url = urlparse(str(pedido.url))
        ruta, metodo = unquote(url.path), pedido.method
        if url.netloc == "oauth2.googleapis.com":
            return {"/token": ("token", self._token), "/revoke": ("revocar", self._revocar)}[ruta]
        assert url.netloc == "www.googleapis.com" and ruta.startswith("/calendar/v3/"), f"dirección inesperada: {url}"
        partes = ruta.removeprefix("/calendar/v3/").split("/")
        if partes == ["users", "me", "calendarList"] and metodo == "GET":
            return "calendarios", self._lista_de_calendarios
        if partes == ["calendars"] and metodo == "POST":
            return "crear_calendario", self._crear_calendario
        if partes == ["freeBusy"] and metodo == "POST":
            return "freebusy", self._libre_ocupado
        if partes == ["channels", "stop"] and metodo == "POST":
            return "parar", self._parar
        assert partes[0] == "calendars" and partes[2] == "events", f"ruta inesperada: {metodo} {ruta}"
        cal = partes[1]
        if len(partes) == 3:
            return {"POST": ("insertar", lambda q, c: self._insertar(cal, c)),
                    "GET": ("listar", lambda q, c: self._listar(cal, q))}[metodo]
        if partes[3] == "watch" and metodo == "POST":
            return "vigilar", lambda q, c: self._vigilar(cal, c)
        evento = partes[3]
        return {"GET": ("leer", lambda q, c: self._leer(cal, evento)),
                "PATCH": ("cambiar", lambda q, c: self._cambiar(cal, evento, c)),
                "DELETE": ("borrar", lambda q, c: self._borrar(cal, evento))}[metodo]

    # --- OAuth ---

    def _token(self, _query: dict, datos: dict) -> httpx.Response:
        if datos.get("client_id") != CONFIG["GOOGLE_RESERVAS_CLIENT_ID"] \
                or datos.get("client_secret") != CONFIG["GOOGLE_RESERVAS_CLIENT_SECRET"]:
            return _json({"error": "invalid_client"}, 401)
        if datos.get("grant_type") == "authorization_code":
            pedido = self._codes.pop(datos.get("code", ""), None)  # un code sirve una sola vez
            if pedido is None or datos.get("redirect_uri") != pedido["redirect_uri"]:
                return _json({"error": "invalid_grant", "error_description": "Bad Request"}, 400)
            desafio = base64.urlsafe_b64encode(hashlib.sha256(datos.get("code_verifier", "").encode()).digest())
            if pedido.get("code_challenge_method") != "S256" or desafio.decode().rstrip("=") != pedido["code_challenge"]:
                return _json({"error": "invalid_grant", "error_description": "Invalid code verifier."}, 400)
            permisos = pedido["concede"]
            refresh = "1//refresh-" + secrets.token_urlsafe(24)
            self._refresh[refresh] = permisos
            self.emitidos.append(refresh)
            return _json(self._access_nuevo(permisos) | ({"refresh_token": refresh}
                                                        if pedido.get("access_type") == "offline" else {}))
        if datos.get("grant_type") == "refresh_token":
            permisos = self._refresh.get(datos.get("refresh_token", ""))
            if permisos is None:
                return _json({"error": "invalid_grant", "error_description": "Token has been expired or revoked."}, 400)
            return _json(self._access_nuevo(permisos))
        return _json({"error": "unsupported_grant_type"}, 400)

    def _access_nuevo(self, permisos: list[str]) -> dict:
        access = "ya29.access-" + secrets.token_urlsafe(24)
        self._access[access] = permisos
        self.emitidos.append(access)
        return {"access_token": access, "expires_in": self.expires_in, "scope": " ".join(permisos),
                "token_type": "Bearer"}

    def _revocar(self, _query: dict, datos: dict) -> httpx.Response:
        token = datos.get("token", "")
        self.revocados.append(token)
        if token not in self._refresh and token not in self._access:
            return _json({"error": "invalid_token"}, 400)
        self._refresh.pop(token, None)
        self._access.clear()
        return _json({})

    # --- Calendarios ---

    def _lista_de_calendarios(self, query: dict, _cuerpo: dict) -> httpx.Response:
        return _json({"kind": "calendar#calendarList", "items": [
            {"id": c.id, "summary": c.summary, "timeZone": c.timeZone, "accessRole": c.accessRole}
            | ({"primary": True} if c.primary else {}) for c in self.calendarios.values()]})

    def _crear_calendario(self, _query: dict, cuerpo: dict) -> httpx.Response:
        nuevo = f"aparece{next(self._numero)}@group.calendar.google.com"
        self.calendarios[nuevo] = Calendario(nuevo, cuerpo["summary"], cuerpo.get("timeZone", "UTC"), de_la_app=True)
        return _json({"kind": "calendar#calendar", "id": nuevo, "summary": cuerpo["summary"]})

    def _libre_ocupado(self, _query: dict, cuerpo: dict) -> httpx.Response:
        desde, hasta = _instante(cuerpo["timeMin"]), _instante(cuerpo["timeMax"])
        assert desde < hasta and len(cuerpo["items"]) <= 50
        calendarios = {}
        for item in cuerpo["items"]:
            cal = self.calendarios.get(item["id"])
            if cal is None:
                calendarios[item["id"]] = {"errors": [{"domain": "global", "reason": "notFound"}], "busy": []}
                continue
            tramos = sorted((max(a, desde), min(b, hasta)) for evento in cal.eventos.values()
                            for a, b in self._veces(evento, cal) if evento["status"] != "cancelled"
                            and evento.get("transparency") != "transparent" and a < hasta and desde < b)
            unidos: list[list[datetime]] = []
            for a, b in tramos:
                if unidos and a <= unidos[-1][1]:
                    unidos[-1][1] = max(unidos[-1][1], b)
                else:
                    unidos.append([a, b])
            calendarios[item["id"]] = {"busy": [{"start": _z(a), "end": _z(b)} for a, b in unidos]}
        return _json({"kind": "calendar#freeBusy", "timeMin": _z(desde), "timeMax": _z(hasta), "calendars": calendarios})

    def _veces(self, evento: dict, cal: Calendario) -> list[tuple[datetime, datetime]]:
        """Cuándo ocupa: una vez o, si se repite (RRULE con FREQ, COUNT e INTERVAL), todas, en su zona horaria."""
        inicio, fin = evento["start"], evento["end"]
        if "date" in inicio:  # día entero: de medianoche a medianoche, en la zona del calendario
            zona = ZoneInfo(cal.timeZone)
            a = datetime.combine(date.fromisoformat(inicio["date"]), datetime.min.time(), zona)
            b = datetime.combine(date.fromisoformat(fin["date"]), datetime.min.time(), zona)
        else:
            a, b = datetime.fromisoformat(inicio["dateTime"]), datetime.fromisoformat(fin["dateTime"])
        regla = next((r for r in evento.get("recurrence", []) if r.startswith("RRULE:")), None)
        if regla is None:
            return [(a.astimezone(timezone.utc), b.astimezone(timezone.utc))]
        partes = dict(p.split("=") for p in regla.removeprefix("RRULE:").split(";"))
        paso = timedelta(days={"DAILY": 1, "WEEKLY": 7}[partes["FREQ"]] * int(partes.get("INTERVAL", 1)))
        zona = ZoneInfo(inicio.get("timeZone") or cal.timeZone)
        local, dura = a.astimezone(zona).replace(tzinfo=None), b - a
        veces = []
        for n in range(int(partes.get("COUNT", 60))):
            empieza = (local + n * paso).replace(tzinfo=zona)  # a la misma hora de reloj, cambie o no el horario
            veces.append((empieza.astimezone(timezone.utc), (empieza + dura).astimezone(timezone.utc)))
        return veces

    # --- Eventos (solo en un calendario que creó la aplicación) ---

    def _de_la_app(self, cal: str) -> Calendario | httpx.Response:
        calendario = self.calendarios.get(cal)
        if calendario is None:
            return _error(404, "notFound")
        if not calendario.de_la_app:
            return _error(403, "insufficientPermissions")  # con calendar.app.created no se tocan los del dueño
        return calendario

    def _insertar(self, cal: str, cuerpo: dict) -> httpx.Response:
        calendario = self._de_la_app(cal)
        if isinstance(calendario, httpx.Response):
            return calendario
        id_evento = cuerpo.get("id") or f"evento{next(self._numero):05d}"
        if not _ID_DE_EVENTO.fullmatch(id_evento):
            return _error(400, "invalid")
        if id_evento in calendario.eventos:  # también si está borrado: Google no deja reusar el id
            return _error(409, "duplicate")
        self._guardar(cal, {"status": "confirmed"} | cuerpo | {"id": id_evento})
        return _json(calendario.eventos[id_evento])

    def _leer(self, cal: str, id_evento: str) -> httpx.Response:
        calendario = self._de_la_app(cal)
        if isinstance(calendario, httpx.Response):
            return calendario
        evento = calendario.eventos.get(id_evento)
        return _error(404, "notFound") if evento is None else _json(evento)

    def _cambiar(self, cal: str, id_evento: str, cuerpo: dict) -> httpx.Response:
        calendario = self._de_la_app(cal)
        if isinstance(calendario, httpx.Response):
            return calendario
        evento = calendario.eventos.get(id_evento)
        if evento is None or evento["status"] == "cancelled":
            return _error(404, "notFound")
        evento.update(cuerpo)
        self._cambio(cal, id_evento)
        return _json(evento)

    def _borrar(self, cal: str, id_evento: str) -> httpx.Response:
        calendario = self._de_la_app(cal)
        if isinstance(calendario, httpx.Response):
            return calendario
        evento = calendario.eventos.get(id_evento)
        if evento is None:
            return _error(404, "notFound")
        if evento["status"] == "cancelled":
            return _error(410, "deleted")
        evento["status"] = "cancelled"
        self._cambio(cal, id_evento)
        return httpx.Response(204)

    def _listar(self, cal: str, query: dict) -> httpx.Response:
        calendario = self._de_la_app(cal)
        if isinstance(calendario, httpx.Response):
            return calendario
        hasta_aca = self._seq
        if "syncToken" in query:
            if set(query) & {"timeMin", "timeMax", "q", "orderBy", "privateExtendedProperty", "updatedMin"} \
                    or query.get("showDeleted") == "false":
                return _error(400, "badRequest")
            desde = int(query["syncToken"].removeprefix("sync-"))
            if desde < self.sync_minimo:
                return _error(410, "fullSyncRequired")
            cambiados = dict.fromkeys(e for n, c, e in self._cambios if n > desde and c == cal)
            eventos = [calendario.eventos[e] if calendario.eventos[e]["status"] != "cancelled"
                       else {"id": e, "status": "cancelled"} for e in cambiados]
        else:
            desde = _instante(query["timeMin"]) if "timeMin" in query else None
            hasta = _instante(query["timeMax"]) if "timeMax" in query else None
            eventos = []
            propiedad = query.get("privateExtendedProperty")
            for evento in calendario.eventos.values():
                if evento["status"] == "cancelled" and query.get("showDeleted") != "true":
                    continue
                privadas = evento.get("extendedProperties", {}).get("private", {})
                if propiedad and privadas.get(propiedad.partition("=")[0]) != propiedad.partition("=")[2]:
                    continue
                veces = self._veces(evento, calendario)
                if query.get("singleEvents") != "true" or len(veces) == 1:
                    veces, sueltas = veces[:1], False
                else:
                    sueltas = True
                for n, (a, b) in enumerate(veces):
                    if (desde is None or b > desde) and (hasta is None or a < hasta):
                        eventos.append(evento if not sueltas else {
                            k: v for k, v in evento.items() if k != "recurrence"} | {
                            "id": f"{evento['id']}_{n}", "start": {"dateTime": _z(a)}, "end": {"dateTime": _z(b)}})
        pagina, tanda = int(query.get("pageToken", 0)), int(query.get("maxResults", 250))
        campos = self._campos(query.get("fields"))
        respuesta: dict = {"kind": "calendar#events", "items": [
            {k: v for k, v in e.items() if campos is None or k in campos} for e in eventos[pagina:pagina + tanda]]}
        if pagina + tanda < len(eventos):
            respuesta["nextPageToken"] = str(pagina + tanda)
        else:
            respuesta["nextSyncToken"] = f"sync-{hasta_aca}"
        return _json(respuesta)

    @staticmethod
    def _campos(fields: str | None) -> set[str] | None:
        """De «items(id,status,start/dateTime),nextPageToken», los campos de cada evento que se pidieron."""
        encontrado = re.search(r"items\(([^)]*)\)", fields or "")
        return {c.split("/")[0] for c in encontrado.group(1).split(",")} if encontrado else None

    # --- Avisos ---

    def _vigilar(self, cal: str, cuerpo: dict) -> httpx.Response:
        calendario = self._de_la_app(cal)
        if isinstance(calendario, httpx.Response):
            return calendario
        if cuerpo.get("type") != "web_hook" or not cuerpo.get("address", "").startswith("https://"):
            return _error(400, "push.webhookUrlNotHttps")
        if cuerpo["id"] in self.canales:
            return _error(400, "channelIdNotUnique")
        vence = (self.ahora or datetime.now(timezone.utc)) + timedelta(
            seconds=min(int(cuerpo.get("params", {}).get("ttl", 604800)), 604800))
        canal = {"kind": "api#channel", "id": cuerpo["id"], "resourceId": "recurso-" + hashlib.sha256(
            cal.encode()).hexdigest()[:16], "expiration": str(int(vence.timestamp() * 1000)),
            "token": cuerpo.get("token", ""), "address": cuerpo["address"], "calendario": cal}
        self.canales[cuerpo["id"]] = canal
        return _json({k: canal[k] for k in ("kind", "id", "resourceId", "expiration")})

    def _parar(self, _query: dict, cuerpo: dict) -> httpx.Response:
        canal = self.canales.get(cuerpo.get("id", ""))
        if canal is None or canal["resourceId"] != cuerpo.get("resourceId"):
            return _error(404, "notFound")
        self.parados.append(cuerpo["id"])
        return httpx.Response(204)

    # --- Por dentro ---

    def _calendario_de(self, id_evento: str, calendario: str | None) -> Calendario:
        if calendario is not None:
            return self.calendarios[calendario]
        return next(c for c in self.calendarios.values() if id_evento in c.eventos)

    def _guardar(self, cal: str, evento: dict) -> str:
        id_evento = evento.get("id") or f"evento{next(self._numero):05d}"
        self.calendarios[cal].eventos[id_evento] = evento | {"id": id_evento}
        self._cambio(cal, id_evento)
        return id_evento

    def _cambio(self, cal: str, id_evento: str) -> None:
        self._seq += 1
        self._cambios.append((self._seq, cal, id_evento))


def dar_permiso(falso: GoogleFalso) -> dict:
    """Un dueño da el permiso y Aparecé le crea su calendario: los datos de la conexión, como se guardan cifrados."""
    from app.reservas import cifrado
    from app.reservas.agendas import google, google_api

    verificador = cifrado.verificador_pkce("0" * 32)
    code, _ = falso.autorizar(google_api.url_de_autorizacion(state="de-prueba",
                                                             code_challenge=cifrado.desafio_pkce(verificador)))
    datos = google_api.canjear_code(code, verificador)
    with google_api.Sesion(datos["refresh_token"]) as g:
        propio = g.crear_calendario(google.CALENDARIO_PROPIO, BSAS)
    return {"refresh_token": datos["refresh_token"], "calendario": propio, "de": "google"}
