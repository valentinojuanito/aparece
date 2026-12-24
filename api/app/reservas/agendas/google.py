"""Google Calendar como agenda de un negocio, detrás de la interfaz de agendas (base.py).

Cómo se reparte:
- De los calendarios que el dueño eligió (uno para todo, o uno por profesional) se lee solo si están libres u ocupados
  (freeBusy). Nunca un evento: ni el título, ni las notas, ni con quién es.
- Los turnos del puente se anotan en un calendario aparte, que crea Aparecé en la cuenta del dueño («Turnos de Aparecé»).
  Es el único que Aparecé puede leer y cambiar. El dueño lo ve junto a los suyos.
- En cada evento van el servicio y el número de reserva. Nunca el nombre, el teléfono, el mail ni nada de la persona
  (regla 3): quién es se ve en la agenda del puente.

Un horario se ofrece si lo da el motor del puente, el calendario elegido para ese profesional está libre y en el calendario
propio no hay otro turno de ese profesional. Si algo no se pudo leer, error: nunca una lista a medias.

No guarda nada: la conexión (el permiso para renovar y el id del calendario propio) llega cifrada desde conexion.py, y los
avisos de Google los maneja google_conexion.py.
"""

import base64
import hashlib
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.db import sesion
from app.reservas import cifrado, disponibilidad, reservas
from app.reservas.agendas import google_api
from app.reservas.agendas.base import (
    Agenda, AvisoDeAgenda, Cambios, Capacidades, Conexion, CursorVencido, ErrorDeLaAgenda, FirmaInvalida, HorarioTomado,
    Limites, NoSoportado, QuePaso, TurnoAfuera, TurnoDelPuente,
)
from app.reservas.ajustes import ajustes, faltan_para_google
from app.reservas.disponibilidad import Horario, es_id
from app.reservas.modelos import ZONA_HORARIA, Negocio, Servicio
from app.reservas.textos import limpiar

NOMBRE = "google"
CALENDARIO_PROPIO = "Turnos de Aparecé"
ZONA = "America/Argentina/Buenos_Aires"
ESPERANDO_SENA = "Turno (esperando seña)"
# Cuántos días se le piden a Google de una vez. La referencia no dice el tope de freeBusy: un mes es conservador.
DIAS_POR_CONSULTA = 31
# El cursor se guarda en res_negocios.agenda_cursor, que tiene este largo.
LARGO_DEL_CURSOR = 500
_FIRMA = "agenda-google"


@dataclass(frozen=True)
class _Evento:
    """Lo único que se mira de un evento del calendario propio."""
    id: str
    inicio: datetime
    hasta: datetime  # el fin más el rato libre que pide el servicio
    reserva: str | None  # el número de reserva, si lo anotó el puente
    recurso: str | None  # de qué profesional es. None: lo anotó el dueño a mano, y ocupa a todos
    firme: bool


def _momento(dato: object) -> datetime | None:
    """El inicio o el fin de un evento: con hora, o de día entero (la medianoche de Buenos Aires)."""
    if not isinstance(dato, dict):
        return None
    if dato.get("dateTime"):
        return google_api.instante(dato["dateTime"])
    try:
        return disponibilidad._instante(date.fromisoformat(str(dato.get("date"))), 0)
    except ValueError:
        return None


def _evento(crudo: dict) -> _Evento | None:
    """None si está borrado, si el dueño lo marcó como «disponible» o si no se entiende cuándo es."""
    if crudo.get("status") == "cancelled" or crudo.get("transparency") == "transparent":
        return None
    inicio, fin = _momento(crudo.get("start")), _momento(crudo.get("end"))
    if inicio is None or fin is None or fin <= inicio:
        return None
    propias = (crudo.get("extendedProperties") or {}).get("private") or {}
    libre = str(propias.get("libre", ""))
    reserva, recurso = propias.get("reserva"), propias.get("recurso")
    return _Evento(id=crudo["id"], inicio=inicio, hasta=fin + timedelta(minutes=int(libre) if libre.isdigit() else 0),
                   reserva=reserva if es_id(reserva) else None, recurso=recurso if es_id(recurso) else None,
                   firme=propias.get("estado") == "firme")


def id_del_evento(reserva_id: str) -> str:
    """El id del evento de una reserva: siempre el mismo, así dos pedidos iguales no crean dos eventos. Google acepta
    letras de la «a» a la «v» y números (base32hex)."""
    return "ap" + base64.b32hexencode(reserva_id.encode()).decode().rstrip("=").lower()


def ficha_del_canal(negocio_id: str, canal: str) -> str:
    """Lo que Google repite en cada aviso de ese canal (X-Goog-Channel-Token): de qué negocio es, con una firma que
    solo puede armar Aparecé. Así un aviso se valida sin mirar la base."""
    return f"{negocio_id}.{cifrado.firmar(_FIRMA, negocio_id, canal)}"


def _permiso(conexion: Conexion) -> str:
    return conexion.datos.get("refresh_token", "")


def _propio(conexion: Conexion) -> str:
    calendario = conexion.datos.get("calendario", "")
    if not calendario:
        raise google_api.PermisoPerdido(None, "sin_calendario_propio")
    return calendario


def _pisa(tramos, desde: datetime, hasta: datetime) -> bool:
    return any(a < hasta and desde < b for a, b in tramos)


class Google(Agenda):
    nombre = NOMBRE
    marca = "Google Calendar"
    se_conecta_aparte = True

    def disponible(self) -> bool:
        return not faltan_para_google()

    def capacidades(self) -> Capacidades:
        # profesionales=False: Google no sabe de profesionales; cada uno se vincula con un calendario.
        return Capacidades(provisionales=True, avisos=True, profesionales=False,
                           limites=Limites(dias_por_consulta=DIAS_POR_CONSULTA,
                                           pedidos_por_minuto=google_api.PEDIDOS_POR_MINUTO))

    # --- Qué está libre ---

    def horarios_libres(self, negocio: Negocio, servicio: Servicio, desde: date, hasta: date, *, conexion: Conexion,
                        ahora: datetime) -> list[Horario]:
        with reservas.errores_de_la_base(), sesion() as s:
            del_puente = disponibilidad.horarios_libres(s, servicio, desde, hasta, ahora=ahora)
        # Un profesional sin calendario elegido no se ofrece: no hay dónde mirar si está libre.
        elegidos = {h.recurso_id: conexion.externo_de(servicio.id, h.recurso_id) for h in del_puente}
        candidatos = [h for h in del_puente if elegidos[h.recurso_id]]
        if not candidatos:
            return []
        primero = disponibilidad._instante(desde, 0)
        ultimo = disponibilidad._instante(hasta + timedelta(days=1), 0)
        libre = timedelta(minutes=servicio.buffer_minutos or 0)
        with google_api.Sesion(_permiso(conexion)) as g:
            ocupado = g.ocupado(sorted({elegidos[h.recurso_id] for h in candidatos}), primero, ultimo)
            propios = self._eventos(g, _propio(conexion), timeMin=google_api.z(primero), timeMax=google_api.z(ultimo),
                                    singleEvents="true")
        return [h for h in candidatos
                if not _pisa(ocupado[elegidos[h.recurso_id]], h.inicio, h.fin + libre)
                and not _pisa([(e.inicio, e.hasta) for e in propios if e.recurso in (None, h.recurso_id)],
                              h.inicio, h.fin + libre)]

    @staticmethod
    def _eventos(g: google_api.Sesion, propio: str, **query: str) -> list[_Evento]:
        crudos, _ = g.eventos(propio, **query)
        return [e for e in map(_evento, crudos) if e is not None]

    # --- Anotar ---

    def apartar(self, reserva: TurnoDelPuente, *, conexion: Conexion) -> str:
        return self._anotar(None, reserva, conexion, firme=False)

    def confirmar(self, id_externo: str | None, reserva: TurnoDelPuente, *, conexion: Conexion) -> str:
        return self._anotar(id_externo, reserva, conexion, firme=True)

    def _anotar(self, id_externo: str | None, turno: TurnoDelPuente, conexion: Conexion, *, firme: bool) -> str:
        elegido, propio = conexion.externo_de(turno.servicio_id, turno.recurso_id), _propio(conexion)
        if not elegido:
            raise ErrorDeLaAgenda("google: ese profesional no tiene un calendario elegido")
        with reservas.errores_de_la_base(), sesion() as s:
            servicio = s.get(Servicio, turno.servicio_id)
            nombre = limpiar(servicio.nombre, 80) if servicio is not None else ""
        with google_api.Sesion(_permiso(conexion)) as g:
            # Lo que ya esté anotado con el número de esta reserva es de ella, esté donde esté.
            suyos = self._eventos(g, propio, privateExtendedProperty=f"reserva={turno.reserva_id}")
            suyo = next((e for e in suyos if e.id == id_externo), suyos[0] if suyos else None)
            if suyo is not None and suyo.inicio == turno.inicio and (suyo.firme or not firme):
                return suyo.id  # el mismo pedido otra vez: no hay nada que hacer
            # Nuevo, corrido de lugar, o apartado que pasa a firme: se vuelve a mirar el horario. Si el dueño anotó algo
            # suyo encima de un turno que esperaba la seña, el horario es de eso otro.
            if self._tomado(g, elegido, propio, turno):
                raise HorarioTomado()
            cuerpo = _cuerpo(turno, nombre, firme=firme or (suyo is not None and suyo.firme))
            if suyo is not None and g.cambiar(propio, suyo.id, cuerpo):
                return suyo.id
            nuevo = self._crear(g, propio, turno, cuerpo)
            if self._ocupado_afuera(g, elegido, turno):  # alguien anotó algo ahí mientras se creaba
                g.borrar(propio, nuevo)
                raise HorarioTomado()
            return nuevo

    @staticmethod
    def _crear(g: google_api.Sesion, propio: str, turno: TurnoDelPuente, cuerpo: dict) -> str:
        fijo = id_del_evento(turno.reserva_id)
        if g.insertar(propio, cuerpo | {"id": fijo}):
            return fijo
        anterior = g.leer(propio, fijo)
        if anterior is not None and anterior.get("status") != "cancelled":
            # Lo creó recién un pedido igual a este, o se cortó la respuesta la vez anterior: es el mismo turno.
            g.cambiar(propio, fijo, cuerpo)
            return fijo
        # Ese id ya se usó y el evento se borró (venció la seña y después se pagó): Google no deja usarlo de nuevo. Con
        # uno al azar no se reintenta: si la respuesta se corta, el evento se reconoce después por el número de reserva.
        for _ in range(2):
            otro = fijo + secrets.token_hex(4)
            if g.insertar(propio, cuerpo | {"id": otro}, reintentar=False):
                return otro
        raise ErrorDeLaAgenda("google: no se pudo crear el evento")

    @staticmethod
    def _ocupado_afuera(g: google_api.Sesion, elegido: str, turno: TurnoDelPuente) -> bool:
        return bool(g.ocupado([elegido], turno.inicio, turno.ocupa_hasta)[elegido])

    def _tomado(self, g: google_api.Sesion, elegido: str, propio: str, turno: TurnoDelPuente) -> bool:
        """¿Ese horario es de otro? De algo del dueño en el calendario elegido, o de otro turno de ese profesional en el
        calendario propio. Lo que tenga el número de esta reserva no cuenta: es de ella."""
        if self._ocupado_afuera(g, elegido, turno):
            return True
        vecinos = self._eventos(g, propio, timeMin=google_api.z(turno.inicio), timeMax=google_api.z(turno.ocupa_hasta),
                                singleEvents="true")
        return any(e.reserva != turno.reserva_id and e.recurso in (None, turno.recurso_id)
                   and e.inicio < turno.ocupa_hasta and turno.inicio < e.hasta for e in vecinos)

    def liberar(self, id_externo: str, *, conexion: Conexion) -> None:
        with google_api.Sesion(_permiso(conexion)) as g:
            g.borrar(_propio(conexion), id_externo)

    # --- Qué cambió ---

    def cambios_desde(self, cursor: str | None, *, conexion: Conexion) -> Cambios:
        """Los turnos del calendario propio que cambiaron, y si cambió lo ocupado en los calendarios elegidos (de esos no
        hay turnos que contar: solo se sabe que los horarios libres pueden ser otros).

        El cursor es una huella de lo ocupado y el syncToken de Google."""
        propio, ahora = _propio(conexion), disponibilidad._ahora()
        huella_anterior, _, sync = (cursor or "").partition(".")
        with google_api.Sesion(_permiso(conexion)) as g:
            if not sync:
                crudos, sync_nuevo = g.eventos(propio, timeMin=google_api.z(ahora))
                turnos = [TurnoAfuera(e.id, QuePaso.CREADO, e.inicio, e.reserva)
                          for e in map(_evento, crudos) if e is not None]
            else:
                try:
                    crudos, sync_nuevo = g.eventos(propio, syncToken=sync)
                except google_api.SyncVencido:
                    raise CursorVencido() from None
                turnos = []
                for crudo in crudos:
                    e = _evento(crudo)
                    turnos.append(TurnoAfuera(crudo["id"], QuePaso.BORRADO) if e is None
                                  else TurnoAfuera(e.id, QuePaso.MOVIDO, e.inicio, e.reserva))
            huella = self._huella(g, conexion, ahora)
        nuevo = f"{huella}.{sync_nuevo}" if sync_nuevo else None
        if nuevo is not None and len(nuevo) > LARGO_DEL_CURSOR:
            nuevo = None  # no entra donde se guarda: la próxima se lee todo de nuevo
        return Cambios(tuple(turnos), nuevo, completo=not sync, otros=bool(sync) and huella != huella_anterior)

    @staticmethod
    def _huella(g: google_api.Sesion, conexion: Conexion, ahora: datetime) -> str:
        """Un resumen de lo ocupado en los calendarios elegidos, de hoy hasta donde se puede reservar. Si cambia, cambió
        algo. De paso se sabe si siguen ahí: si falta uno, PermisoPerdido."""
        elegidos = sorted({v.id_externo for v in conexion.vinculos})
        hoy = ahora.astimezone(ZONA_HORARIA).date()
        resumen = hashlib.sha256()
        desde, ultimo = hoy, hoy + timedelta(days=ajustes().dias_adelante + 1)
        while elegidos and desde < ultimo:
            hasta = min(ultimo, desde + timedelta(days=DIAS_POR_CONSULTA))
            ocupado = g.ocupado(elegidos, disponibilidad._instante(desde, 0), disponibilidad._instante(hasta, 0))
            for calendario in elegidos:
                for a, b in sorted(ocupado[calendario]):
                    resumen.update(f"{calendario}|{a.isoformat()}|{b.isoformat()}\n".encode())
            desde = hasta
        return resumen.hexdigest()[:16]

    # --- Avisos ---

    def leer_aviso(self, encabezados: Mapping[str, str], cuerpo: bytes, *, query: Mapping[str, str],
                   ahora: datetime) -> AvisoDeAgenda | None:
        """Un aviso de Google no dice qué cambió: trae el id del canal y la ficha que se le dio al crearlo. Si la ficha
        tiene la firma de Aparecé para ese canal, es de ese negocio. El primero de cada canal («sync») no avisa nada."""
        if not self.disponible():
            raise NoSoportado("Google Calendar no está configurado.")
        canal = encabezados.get("x-goog-channel-id", "")
        negocio_id, _, firma = encabezados.get("x-goog-channel-token", "").partition(".")
        if not es_id(negocio_id) or not 0 < len(canal) <= 64 \
                or not cifrado.firma_valida(firma, _FIRMA, negocio_id, canal):
            raise FirmaInvalida()
        if encabezados.get("x-goog-resource-state") == "sync":
            return None
        return AvisoDeAgenda(negocio_id=negocio_id)


def _cuerpo(turno: TurnoDelPuente, servicio: str, *, firme: bool) -> dict:
    """El evento de un turno. Sin invitados y sin recordatorios: Google no le escribe a nadie. De la persona, nada."""
    libre = int((turno.ocupa_hasta - turno.fin).total_seconds() // 60)
    return {
        "summary": (f"Turno: {servicio}" if servicio else "Turno") if firme else ESPERANDO_SENA,
        "description": f"Reserva {turno.reserva_id} de Aparecé. Quién es y cómo avisarle, en tu agenda de Aparecé.",
        "start": {"dateTime": google_api.z(turno.inicio), "timeZone": ZONA},
        "end": {"dateTime": google_api.z(turno.fin), "timeZone": ZONA},
        "status": "confirmed" if firme else "tentative",
        "transparency": "opaque",
        "reminders": {"useDefault": False},
        "extendedProperties": {"private": {"reserva": turno.reserva_id, "recurso": turno.recurso_id,
                                           "libre": str(max(libre, 0)), "estado": "firme" if firme else "apartado"}},
    }
