"""Conectar el Google Calendar de un negocio: el permiso del dueño (OAuth), qué calendarios se miran, desconectar, y los
avisos de Google («avisame cuando cambie») con su renovación. Lo carga Aparecé desde el panel, con X-Clave.

Son dos pasos:
1. El dueño abre el link y le da permiso a Aparecé en su cuenta de Google. Al volver se guarda el permiso (cifrado, regla
   8) y se crea en su cuenta el calendario «Turnos de Aparecé». El negocio sigue con la agenda propia: todavía no se sabe
   qué mirar.
2. Desde el panel se elige qué calendario dice si está ocupado: uno para todos, o uno por profesional. Recién ahí el
   negocio pasa a usar Google Calendar.

Con RESERVAS_SOLO_DEMO cerrado solo conectan el negocio de demostración y los marcados «de prueba». Sin las variables de
Google nada de esto está disponible (FaltaConfigurar) y todo sigue como antes de que existiera.
"""

import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update

from app.db import sesion
from app.reservas import cifrado, disponibilidad, reservas
from app.reservas.agendas import conexion as conexiones
from app.reservas.agendas import flujo, fuentes, google_api, panel
from app.reservas.agendas.base import AgendaCaida, ErrorDeLaAgenda, FaltaConfigurar, SinPermiso
from app.reservas.agendas.google import CALENDARIO_PROPIO, NOMBRE, ZONA, ficha_del_canal
from app.reservas.ajustes import ajustes_google, faltan_para_google, nombrar_faltantes
from app.reservas.cifrado import ClaveDistinta, SinClave
from app.reservas.disponibilidad import DatoInvalido, ErrorDeConsulta, NoExiste, es_id
from app.reservas.modelos import ZONA_HORARIA, CanalDeAgenda, ConexionDeAgenda, Negocio, Recurso, Servicio, VinculoDeAgenda
from app.reservas.reservas import TransicionInvalida
from app.reservas.textos import limpiar

registro = logging.getLogger(__name__)

MINUTOS_DEL_LINK = 60
# Un canal de avisos de Google dura una semana, como mucho, y no se renueva solo: se pide otro con este margen.
RENOVAR_ANTES = timedelta(days=2)
# Si Google no dejó pedir los avisos, no se insiste en cada vuelta: igual está la conciliación.
REINTENTAR_AVISOS = timedelta(minutes=30)
LARGO_ID = 200
_FIRMA = "oauth-agenda"
_NO_EXISTE = "No existe ese negocio."
_SOLO_DEMO = ("Por ahora Google Calendar se puede conectar solo en el negocio de demostración y en los de prueba "
              "(RESERVAS_SOLO_DEMO está cerrado).")
_OTRA_AGENDA = "Ese negocio usa otra agenda externa: para conectar Google Calendar, primero volvé a la agenda propia."
_SIN_CONECTAR = "Ese negocio no tiene Google Calendar conectado: primero tiene que dar el permiso el dueño, con el link."
_CONECTAR_DE_NUEVO = ("Google ya no le da permiso a Aparecé en esa cuenta (lo quitaron o venció): el dueño tiene que "
                      "conectar de nuevo, con un link nuevo.")
_GOOGLE_NO_RESPONDE = "Google no respondió. No se cambió nada: probá de nuevo en unos minutos."

_proximo_intento: dict[str, float] = {}  # negocio → cuándo se le vuelven a pedir los avisos a Google


class GoogleNoResponde(AgendaCaida):
    """Google no contestó o dio un error pasajero (el panel responde 503)."""


@dataclass(frozen=True)
class Vuelta:
    """La página que ve el dueño al volver de Google (texto plano: la ruta lo escapa)."""
    estado_http: int
    titulo: str
    texto: str


class _Datos(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Eleccion(_Datos):
    """Qué calendario dice si el negocio está ocupado. Uno de los dos."""
    calendario: str | None = Field(None, min_length=1, max_length=LARGO_ID,
                                   description="Uno solo para todo el negocio: el id que da la lista de calendarios.")
    por_recurso: dict[str, str] | None = Field(None, max_length=200, description="Uno por profesional: id del "
                                               "profesional → id del calendario. El que no figura no se ofrece.")


class Elegido(BaseModel):
    recurso_id: str | None = Field(description="null: vale para todos los profesionales.")
    calendario: str


class EstadoDeGoogle(BaseModel):
    disponible: bool = Field(description="false si faltan las variables de Google: no se muestra nada de esto.")
    puede_conectar: bool = Field(False, description="false con RESERVAS_SOLO_DEMO cerrado, salvo demo y de prueba.")
    conectado: bool = Field(False, description="true si el dueño ya dio el permiso. El permiso no se muestra nunca.")
    en_uso: bool = Field(False, description="true si los horarios del negocio ya dependen de Google Calendar.")
    elegidos: list[Elegido] = Field(default_factory=list, description="Qué calendarios se miran.")
    sin_calendario: list[str] = Field(default_factory=list, description="Profesionales activos sin calendario elegido: "
                                                                        "no se ofrecen.")
    avisos: bool = Field(False, description="true si Google avisa los cambios al momento. Si no, se ven cada 5 minutos.")
    pausa: str | None = Field(None, description="«sin_permiso» (hay que conectar de nuevo), «sin_respuesta» o null.")


class Link(BaseModel):
    negocio_id: str
    link: str = Field(description="Para pasarle al dueño. Sirve una sola vez.")
    vence: datetime


class Calendario(BaseModel):
    id: str
    nombre: str
    principal: bool


class Profesional(BaseModel):
    id: str
    nombre: str


class Calendarios(BaseModel):
    calendarios: list[Calendario] = Field(description="Los de la cuenta del dueño, leídos de Google en este momento.")
    recursos: list[Profesional] = Field(description="Los profesionales activos del negocio.")
    elegidos: list[Elegido]


# --- Lo que hay guardado ---


def _disponible() -> None:
    faltan = faltan_para_google()
    if faltan:
        raise FaltaConfigurar("Google Calendar no está disponible. Falta configurar: " + nombrar_faltantes(faltan) + ".")


def _negocio(s, negocio_id: object, *, para_cambiar: bool = False) -> Negocio:
    consulta = select(Negocio).where(Negocio.id == negocio_id)
    negocio = s.scalars(consulta.with_for_update() if para_cambiar else consulta).first() if es_id(negocio_id) else None
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def _permiso(s, negocio: Negocio) -> dict | None:
    """El permiso de Google guardado para ese negocio, esté o no usándolo ya. None si no hay (o si lo guardado es de otra
    agenda, o no se puede descifrar)."""
    if not negocio.agenda_conexion_cifrada or negocio.fuente_agenda not in (fuentes.POR_DEFECTO, NOMBRE):
        return None
    try:
        datos = conexiones.leer(s, negocio).datos
    except (SinClave, ClaveDistinta, ValueError):
        return None
    return datos if datos.get("de") == NOMBRE and datos.get("refresh_token") and datos.get("calendario") else None


def _elegidos(s, negocio: Negocio) -> list[Elegido]:
    if negocio.fuente_agenda != NOMBRE:
        return []
    pares = dict.fromkeys((v.recurso_id, v.id_externo) for v in conexiones.vinculos(s, negocio.id))
    return [Elegido(recurso_id=recurso, calendario=calendario) for recurso, calendario in pares]


def _activos(s, negocio_id: str) -> list[Recurso]:
    return list(s.scalars(select(Recurso).where(Recurso.negocio_id == negocio_id, Recurso.activo.is_(True))
                          .order_by(Recurso.orden, Recurso.id)))


def estado(negocio_id: object, *, ahora: datetime | None = None) -> EstadoDeGoogle:
    """Para el panel. Sin las variables de Google, «disponible» en false y nada más: el botón no se muestra."""
    momento = ahora or disponibilidad._ahora()
    with reservas._transaccion(escribe=False) as s:
        negocio = _negocio(s, negocio_id)
        if faltan_para_google():
            return EstadoDeGoogle(disponible=False)
        elegidos = _elegidos(s, negocio)
        en_uso = negocio.fuente_agenda == NOMBRE
        con_calendario = {e.recurso_id for e in elegidos}
        return EstadoDeGoogle(
            disponible=True, puede_conectar=fuentes.puede_usar_externa(negocio),
            conectado=_permiso(s, negocio) is not None, en_uso=en_uso, elegidos=elegidos,
            sin_calendario=[] if not en_uso or None in con_calendario
            else [limpiar(r.nombre) for r in _activos(s, negocio.id) if r.id not in con_calendario],
            avisos=en_uso and s.scalar(select(CanalDeAgenda.id).where(
                CanalDeAgenda.negocio_id == negocio.id, CanalDeAgenda.fuente == NOMBRE,
                CanalDeAgenda.vence > momento).limit(1)) is not None,
            pausa=negocio.agenda_pausa_motivo if en_uso and negocio.agenda_pausa is not None else None)


# --- El permiso del dueño (OAuth) ---


def _firma_del_state(nonce: str, negocio_id: str, epoch: int) -> str:
    return cifrado.firmar(_FIRMA, nonce, negocio_id, str(epoch))


def _anular_links_sin_usar(s, negocio_id: str, momento: datetime) -> None:
    s.execute(update(ConexionDeAgenda).where(
        ConexionDeAgenda.negocio_id == negocio_id, ConexionDeAgenda.fuente == NOMBRE,
        ConexionDeAgenda.resultado.is_(None) | (ConexionDeAgenda.resultado == "error"))
        .values(usado=momento, resultado="reemplazada").execution_options(synchronize_session=False))


def link_de_conexion(negocio_id: object, *, ahora: datetime | None = None) -> Link:
    """Un link para que el dueño le dé permiso a Aparecé en SU cuenta de Google. Vence en una hora y sirve una sola vez.

    El state lleva un id al azar, el vencimiento y una firma que lo ata a este negocio: no se puede inventar ni usar para
    otro negocio. Pedir un link nuevo anula el anterior que no se usó. Con PKCE (S256): el code que vuelve no sirve sin
    un secreto que sale de la clave de cifrado y nunca viaja."""
    _disponible()
    momento = ahora or disponibilidad._ahora()
    nonce = uuid.uuid4().hex
    vence = (momento + timedelta(minutes=MINUTOS_DEL_LINK)).replace(microsecond=0)
    with reservas._transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        if not fuentes.puede_usar_externa(negocio):
            raise TransicionInvalida(_SOLO_DEMO)
        if negocio.fuente_agenda not in (fuentes.POR_DEFECTO, NOMBRE):
            raise TransicionInvalida(_OTRA_AGENDA)
        _anular_links_sin_usar(s, negocio.id, momento)
        s.add(ConexionDeAgenda(id=nonce, negocio_id=negocio.id, fuente=NOMBRE, creado=momento, vence=vence))
        s.commit()
        negocio_id = negocio.id
    epoch = int(vence.timestamp())
    link = google_api.url_de_autorizacion(
        state=f"{nonce}.{epoch}.{_firma_del_state(nonce, negocio_id, epoch)}",
        code_challenge=cifrado.desafio_pkce(cifrado.verificador_pkce(nonce)))
    return Link(negocio_id=negocio_id, link=link, vence=vence.astimezone(ZONA_HORARIA))


_PEDI_OTRO = "Pedile a Aparecé un link nuevo para conectar tu Google Calendar."
_NO_DISPONIBLE = Vuelta(503, "No está disponible", "Por ahora no se puede conectar Google Calendar.")
_LINK_INVALIDO = Vuelta(400, "Este link no es válido", "No pudimos reconocer este link de conexión. " + _PEDI_OTRO)
_LINK_USADO = Vuelta(400, "Este link ya se usó", "Este link de conexión ya se usó o se pidió uno más nuevo. Si tu Google "
                                                 "Calendar no quedó conectado, pedile a Aparecé un link nuevo.")
_LINK_VENCIDO = Vuelta(400, "Este link venció", f"Los links para conectar Google Calendar duran {MINUTOS_DEL_LINK} "
                                                "minutos. Pedile a Aparecé uno nuevo.")
_LINK_ANULADO = Vuelta(409, "No se conectó Google Calendar",
                       "Mientras se conectaba, Aparecé anuló este link (se desconectó o se pidió uno nuevo), así que no "
                       "se guardó nada. " + _PEDI_OTRO)
_VUELTA_SOLO_DEMO = Vuelta(409, "Todavía no se puede conectar", "Por ahora Google Calendar se conecta solo en negocios de "
                                                                "prueba. No se guardó nada.")
_SIN_CONFIRMAR = Vuelta(502, "No se pudo conectar", "Google no confirmó la conexión, así que no se guardó nada. "
                        + _PEDI_OTRO)
_NO_ACEPTO = Vuelta(200, "No se conectó Google Calendar", "No se dio el permiso en Google, así que no se conectó nada. Si "
                                                          "fue sin querer, pedile a Aparecé un link nuevo.")
_FALTO_UN_PERMISO = Vuelta(200, "Faltó un permiso", "Para conectar hacen falta los tres permisos que pide Google: ver si "
                           "estás libre u ocupado, ver la lista de tus calendarios y manejar el calendario que crea "
                           "Aparecé. Faltó alguno, así que no se conectó nada. " + _PEDI_OTRO + " Cuando Google te "
                           "pregunte, dejá los tres tildados.")
_NO_SE_GUARDO = Vuelta(503, "No se pudo conectar", "Google dio el permiso, pero no pudimos guardarlo. " + _PEDI_OTRO)


def recibir_vuelta(*, code: str | None, state: str | None, error: str | None = None,
                   ahora: datetime | None = None) -> Vuelta:
    """El dueño vuelve de Google. Valida el state (firma, vencimiento, un solo uso), canjea el code con PKCE, revisa que
    haya dado los tres permisos, crea el calendario de Aparecé en su cuenta y guarda el permiso cifrado.

    Nunca se escribe el code ni un token en un log, ni en lo que ve el dueño."""
    if faltan_para_google():
        return _NO_DISPONIBLE
    momento = ahora or disponibilidad._ahora()
    partes = (state or "").split(".")
    if (len(partes) != 3 or not re.fullmatch(r"[0-9a-f]{32}", partes[0]) or not re.fullmatch(r"[0-9]{1,12}", partes[1])
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", partes[2])):
        return _LINK_INVALIDO
    nonce, epoch, firma = partes[0], int(partes[1]), partes[2]
    try:
        with reservas._transaccion() as s:
            fila = s.get(ConexionDeAgenda, nonce)
            if fila is None or fila.fuente != NOMBRE or int(fila.vence.timestamp()) != epoch \
                    or not cifrado.firma_valida(firma, _FIRMA, nonce, fila.negocio_id, str(epoch)):
                return _LINK_INVALIDO
            if fila.usado is not None:
                return _LINK_USADO
            if fila.vence <= momento:
                return _LINK_VENCIDO
            negocio = s.get(Negocio, fila.negocio_id)
            if not fuentes.puede_usar_externa(negocio):
                # El link se pidió con el interruptor abierto. No se canjea ni se marca: vuelve a andar si se abre a tiempo.
                return _VUELTA_SOLO_DEMO
            anterior = _permiso(s, negocio)
            # Un solo uso, decidido por la base: si dos vueltas llegan a la vez, una sola marca la fila.
            marcadas = s.execute(update(ConexionDeAgenda).where(
                ConexionDeAgenda.id == nonce, ConexionDeAgenda.usado.is_(None), ConexionDeAgenda.vence > momento)
                .values(usado=momento, resultado="rechazada" if error or not code else "error")).rowcount
            s.commit()
            negocio_id = fila.negocio_id
    except ErrorDeConsulta:
        return Vuelta(503, "Probá de nuevo", "No pudimos atender el pedido. Recargá esta página en un momento.")
    if marcadas != 1:
        return _LINK_USADO
    if error or not code or len(code) > 512:
        return _NO_ACEPTO

    def descartar(permiso: object) -> None:
        # Lo que no se guarda no se puede usar: nadie más lo tiene. Si el negocio no tenía otro permiso de Google, además
        # se le pide a Google que lo anule (si ya tenía uno, anular este podría llevarse puesto el que anda).
        if anterior is None and isinstance(permiso, str) and permiso:
            google_api.revocar(permiso)

    try:
        datos = google_api.canjear_code(code, cifrado.verificador_pkce(nonce))
    except (ErrorDeLaAgenda, FaltaConfigurar, SinClave) as falla:
        registro.warning("Reservas: Google no canjeó el code del negocio %s (%s)", negocio_id, type(falla).__name__)
        return _SIN_CONFIRMAR
    refresh = datos.get("refresh_token")
    if not isinstance(refresh, str) or not refresh or not datos.get("access_token"):
        registro.warning("Reservas: Google canjeó el code del negocio %s con una respuesta incompleta", negocio_id)
        descartar(datos.get("access_token"))
        return _SIN_CONFIRMAR
    if not set(google_api.ALCANCES) <= set(str(datos.get("scope") or "").split()):
        descartar(refresh)
        _cerrar(nonce, "rechazada")
        return _FALTO_UN_PERMISO
    try:
        google_api.recordar_acceso(refresh, datos)
        with google_api.Sesion(refresh) as g:
            de_la_cuenta = g.calendarios()
            propio = _calendario_propio(g, anterior, de_la_cuenta)
            a_la_vista = {c["id"] for c in de_la_cuenta}
        cifrada = conexiones.cifrada({"refresh_token": refresh, "calendario": propio, "de": NOMBRE})
    except (ErrorDeLaAgenda, FaltaConfigurar, SinClave) as falla:
        registro.warning("Reservas: no se pudo preparar el Google Calendar del negocio %s (%s)", negocio_id,
                         type(falla).__name__)
        descartar(refresh)
        return _SIN_CONFIRMAR
    try:
        with reservas._transaccion() as s:
            negocio = _negocio(s, negocio_id, para_cambiar=True)
            # Mientras se hablaba con Google, el panel pudo desconectar o pedir un link nuevo: este ya no vale.
            if negocio.fuente_agenda not in (fuentes.POR_DEFECTO, NOMBRE) or s.execute(update(ConexionDeAgenda).where(
                    ConexionDeAgenda.id == nonce, ConexionDeAgenda.resultado == "error")
                    .values(resultado="conectada")).rowcount != 1:
                s.rollback()
                descartar(refresh)
                return _LINK_ANULADO
            vinculos = conexiones.vinculos(s, negocio.id) if negocio.fuente_agenda == NOMBRE else ()
            # Si ya usaba Google y los calendarios elegidos siguen a la vista con este permiso, sigue igual. Si no (es
            # otra cuenta, o ya no están), vuelve a la agenda propia hasta que se elija de nuevo.
            sigue = bool(vinculos) and all(v.id_externo in a_la_vista for v in vinculos)
            panel.aplicar(s, negocio, fuente=NOMBRE if sigue else fuentes.POR_DEFECTO, cifrada=cifrada, momento=momento,
                          vinculos=[(v.servicio_id, v.recurso_id, v.id_externo) for v in vinculos] if sigue else [])
            s.commit()
            nombre = limpiar(negocio.nombre)
    except TransicionInvalida:
        descartar(refresh)
        return Vuelta(409, "No se pudo conectar", "Justo se estaba anotando un turno en la agenda del negocio, así que no "
                                                  "se guardó nada. " + _PEDI_OTRO)
    except ErrorDeConsulta:
        # El code ya se canjeó y el link ya se usó: no sirve recargar la página, hace falta un link nuevo.
        registro.warning("Reservas: no se pudo guardar la conexión de Google Calendar del negocio %s", negocio_id)
        descartar(refresh)
        return _NO_SE_GUARDO
    flujo.olvidar(negocio_id)
    if sigue:
        pedir_avisos(negocio_id, ahora=momento)
        return Vuelta(200, "Google Calendar conectado",
                      f"Listo: «{nombre}» quedó conectado de nuevo a tu Google Calendar y se siguen mirando los mismos "
                      "calendarios.")
    return Vuelta(200, "Google Calendar conectado",
                  f"Listo: Aparecé ya tiene permiso para ver si estás libre u ocupado, y creó en tu cuenta el calendario "
                  f"«{CALENDARIO_PROPIO}», donde vas a ver los turnos de «{nombre}». Falta un paso, que hace Aparecé: "
                  "elegir qué calendario tuyo se mira. Avisale que ya diste el permiso.")


def _calendario_propio(g: google_api.Sesion, anterior: dict | None, de_la_cuenta: list[dict]) -> str:
    """El calendario donde se anotan los turnos. Si ya hay uno de Aparecé en esa cuenta y este permiso lo puede leer, se
    sigue con ese: los turnos ya están ahí, y el dueño no termina con dos iguales. Primero el que estaba guardado; si no
    (se había desconectado), uno de la lista con ese nombre. Uno con ese nombre que hizo el dueño a mano no se puede leer
    con este permiso, así que no se toma. Si no hay ninguno, se crea."""
    candidatos = ([anterior["calendario"]] if anterior is not None else []) + [
        c["id"] for c in de_la_cuenta if c.get("summary") == CALENDARIO_PROPIO and c.get("accessRole") == "owner"]
    for calendario in list(dict.fromkeys(candidatos))[:5]:
        if g.esta(calendario):
            return calendario
    return g.crear_calendario(CALENDARIO_PROPIO, ZONA)


def _cerrar(nonce: str, resultado: str) -> None:
    try:
        with reservas._transaccion() as s:
            s.execute(update(ConexionDeAgenda).where(ConexionDeAgenda.id == nonce, ConexionDeAgenda.resultado == "error")
                      .values(resultado=resultado))
            s.commit()
    except ErrorDeConsulta:
        pass  # el link ya está usado: el resultado es solo para saber qué pasó


# --- Qué calendarios se miran ---


def _con_permiso(negocio_id: object) -> tuple[Negocio, dict]:
    with reservas._transaccion(escribe=False) as s:
        negocio = _negocio(s, negocio_id)
        permiso = _permiso(s, negocio)
    if permiso is None:
        raise TransicionInvalida(_SIN_CONECTAR)
    return negocio, permiso


def _de_la_cuenta(permiso: dict) -> list[Calendario]:
    """Los calendarios que se pueden elegir, leídos de Google ahora. El de Aparecé no: ese es para anotar."""
    try:
        with google_api.Sesion(permiso["refresh_token"]) as g:
            crudos = g.calendarios()
    except SinPermiso:
        raise TransicionInvalida(_CONECTAR_DE_NUEVO) from None
    except ErrorDeLaAgenda as falla:
        registro.warning("Reservas: Google no dio la lista de calendarios (%s)", type(falla).__name__)
        raise GoogleNoResponde(_GOOGLE_NO_RESPONDE) from None
    calendarios = [Calendario(id=c["id"], principal=c.get("primary") is True,
                              nombre=limpiar(str(c.get("summaryOverride") or c.get("summary") or ""), 120) or "(sin nombre)")
                   for c in crudos if c["id"] != permiso["calendario"] and 0 < len(c["id"]) <= LARGO_ID]
    return sorted(calendarios, key=lambda c: (not c.principal, c.nombre.lower(), c.id))


def calendarios(negocio_id: object) -> Calendarios:
    """Los calendarios de la cuenta del dueño, para elegir. Los nombres son los que les puso el dueño: datos (regla 5)."""
    _disponible()
    negocio, permiso = _con_permiso(negocio_id)
    lista = _de_la_cuenta(permiso)
    with reservas._transaccion(escribe=False) as s:
        return Calendarios(calendarios=lista, elegidos=_elegidos(s, negocio),
                           recursos=[Profesional(id=r.id, nombre=limpiar(r.nombre)) for r in _activos(s, negocio.id)])


def elegir(negocio_id: object, datos: Eleccion, *, ahora: datetime | None = None) -> EstadoDeGoogle:
    """Deja elegido qué calendario dice si el negocio está ocupado, y lo pasa a usar Google Calendar. Los ids tienen que
    ser de la lista que da Google para esa cuenta: no se guarda uno que no se pueda leer."""
    _disponible()
    momento = ahora or disponibilidad._ahora()
    if (datos.calendario is None) == (datos.por_recurso is None) or datos.por_recurso == {}:
        raise DatoInvalido("Elegí un calendario para todo el negocio, o uno por profesional: una de las dos cosas.")
    negocio, permiso = _con_permiso(negocio_id)
    if not fuentes.puede_usar_externa(negocio):
        raise TransicionInvalida(_SOLO_DEMO)
    por_recurso = {None: datos.calendario} if datos.calendario is not None else dict(datos.por_recurso)
    de_la_cuenta = {c.id for c in _de_la_cuenta(permiso)}
    if not set(por_recurso.values()) <= de_la_cuenta:
        raise DatoInvalido("Uno de los calendarios elegidos no está en la cuenta de Google conectada.")
    with reservas._transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        if _permiso(s, negocio) != permiso:  # desconectaron o conectaron otra cuenta mientras se elegía
            raise TransicionInvalida("La conexión con Google cambió mientras se elegía: probá de nuevo.")
        servicios = s.scalars(select(Servicio.id).where(Servicio.negocio_id == negocio.id).order_by(Servicio.id)).all()
        panel.aplicar(s, negocio, fuente=NOMBRE, cifrada=None, conserva=True, momento=momento,
                      vinculos=[(servicio, recurso, calendario) for servicio in servicios
                                for recurso, calendario in por_recurso.items()])
        s.commit()
    flujo.olvidar(negocio.id)
    pedir_avisos(negocio.id, ahora=momento)
    return estado(negocio.id, ahora=momento)


def _ilegible(s, negocio: Negocio) -> bool:
    """¿Hay una conexión guardada, sin otra agenda en uso, que no se puede descifrar?"""
    if not negocio.agenda_conexion_cifrada or negocio.fuente_agenda != fuentes.POR_DEFECTO:
        return False
    try:
        conexiones.leer(s, negocio)
    except (SinClave, ClaveDistinta, ValueError):
        return True
    return False


def desconectar(negocio_id: object, *, ahora: datetime | None = None) -> EstadoDeGoogle:
    """El negocio vuelve a la agenda propia y se borra el permiso guardado. Después, a Google se le pide que corte los
    avisos y anule el permiso: si no contesta, igual quedó desconectado (sin el permiso guardado nadie puede entrar).

    Los turnos siguen en pie acá. Lo anotado en «Turnos de Aparecé» queda como está: es del dueño."""
    momento = ahora or disponibilidad._ahora()
    with reservas._transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        permiso = _permiso(s, negocio)
        canales = [(c.id, c.recurso) for c in s.scalars(select(CanalDeAgenda).where(
            CanalDeAgenda.negocio_id == negocio.id, CanalDeAgenda.fuente == NOMBRE))]
        _anular_links_sin_usar(s, negocio.id, momento)
        # Lo guardado que ya no se puede descifrar (falta la clave, o cambió) también se borra: «desconectado» tiene
        # que querer decir que no queda ningún permiso guardado, aunque esta vez no se le pueda avisar a Google.
        if permiso is not None or negocio.fuente_agenda == NOMBRE or _ilegible(s, negocio):
            panel.aplicar(s, negocio, fuente=fuentes.POR_DEFECTO, cifrada=None, vinculos=[], momento=momento)
            s.execute(delete(CanalDeAgenda).where(CanalDeAgenda.negocio_id == negocio.id))
        s.commit()
        negocio_id = negocio.id
    flujo.olvidar(negocio_id)
    _proximo_intento.pop(negocio_id, None)
    if permiso is not None:
        if not faltan_para_google():
            _cortar(permiso["refresh_token"], canales)
        # Anular el permiso no pide las variables de Google: se hace también con Google Calendar apagado.
        google_api.revocar(permiso["refresh_token"])
    return estado(negocio_id, ahora=momento)


# --- Los avisos de Google ---


def _cortar(refresh: str, canales: list[tuple[str, str]]) -> None:
    """Le pide a Google que deje de avisar por esos canales. Si no se puede, vencen solos en una semana, y un aviso de un
    canal que ya no es de nadie no hace nada."""
    if not canales:
        return
    try:
        with google_api.Sesion(refresh) as g:
            for canal, recurso in canales:
                g.parar(canal, recurso)
    except (ErrorDeLaAgenda, FaltaConfigurar) as falla:
        registro.info("Reservas: no se pudo cortar un canal de avisos de Google (%s)", type(falla).__name__)


def pedir_avisos(negocio_id: str, *, ahora: datetime | None = None) -> bool:
    """Le pide a Google que avise cuando cambie el calendario de Aparecé de ese negocio, y corta los pedidos anteriores.
    Devuelve si quedó pedido. Nunca levanta: sin avisos, los cambios se ven igual en la conciliación (cada 5 minutos).

    De los calendarios del dueño no se piden avisos: con el permiso de ver libre u ocupado Google no los da. Sus cambios
    se ven al minuto (lo que dura la caché) al mirar horarios, y siempre antes de anotar un turno."""
    momento = ahora or disponibilidad._ahora()
    try:
        direccion = ajustes_google().avisos_url
        with reservas._transaccion(escribe=False) as s:
            negocio = _negocio(s, negocio_id)
            permiso = _permiso(s, negocio)
            cifrada = negocio.agenda_conexion_cifrada
            viejos = [(c.id, c.recurso) for c in s.scalars(select(CanalDeAgenda).where(
                CanalDeAgenda.negocio_id == negocio.id, CanalDeAgenda.fuente == NOMBRE))]
        if permiso is None or negocio.fuente_agenda != NOMBRE or not fuentes.externa(negocio) or not direccion:
            return False
        canal = uuid.uuid4().hex
        with google_api.Sesion(permiso["refresh_token"]) as g:
            recurso, vence = g.vigilar(permiso["calendario"], canal=canal, token=ficha_del_canal(negocio.id, canal),
                                       direccion=direccion, segundos=google_api.SEMANA)
        with reservas._transaccion() as s:
            ahora_es = _negocio(s, negocio.id, para_cambiar=True)
            sigue = ahora_es.fuente_agenda == NOMBRE and ahora_es.agenda_conexion_cifrada == cifrada
            if sigue:
                s.execute(delete(CanalDeAgenda).where(CanalDeAgenda.negocio_id == negocio.id))
                s.add(CanalDeAgenda(id=canal, negocio_id=negocio.id, fuente=NOMBRE, calendario=permiso["calendario"][:200],
                                    recurso=recurso[:200], vence=vence, creado=momento))
            s.commit()
        # Si mientras tanto desconectaron o cambió la cuenta, el canal nuevo no es de nadie: se corta ese.
        _cortar(permiso["refresh_token"], viejos if sigue else [(canal, recurso)])
        _proximo_intento.pop(negocio.id, None)
        return sigue
    except Exception as falla:  # noqa: BLE001
        registro.warning("Reservas: no se pudieron pedir los avisos de Google Calendar del negocio %s (%s)", negocio_id,
                         type(falla).__name__)
        _proximo_intento[str(negocio_id)] = time.monotonic() + REINTENTAR_AVISOS.total_seconds()
        return False


def _completar_vinculos(s, negocio: Negocio) -> int:
    """Un servicio cargado después de elegir calendarios mira los mismos que los demás."""
    vinculos = conexiones.vinculos(s, negocio.id)
    if not vinculos:
        return 0
    modelo = [(v.recurso_id, v.id_externo) for v in vinculos if v.servicio_id == vinculos[0].servicio_id]
    con_vinculo = {v.servicio_id for v in vinculos}
    nuevos = [servicio for servicio in s.scalars(select(Servicio.id).where(Servicio.negocio_id == negocio.id)
                                                 .order_by(Servicio.id)) if servicio not in con_vinculo]
    for servicio in nuevos:
        for recurso, calendario in modelo:
            s.add(VinculoDeAgenda(negocio_id=negocio.id, servicio_id=servicio, recurso_id=recurso, id_externo=calendario))
    return len(nuevos)


def tarea_periodica(*, ahora: datetime | None = None) -> int | None:
    """La llama el ciclo de la app. En los negocios que usan Google Calendar: les da calendario a los servicios nuevos y
    pide de nuevo los avisos que están por vencer (Google no los renueva solo). Devuelve cuántos canales pidió; None sin
    las variables de Google. Nunca levanta."""
    if faltan_para_google():
        return None
    momento = ahora or disponibilidad._ahora()
    pedidos = 0
    try:
        with reservas.errores_de_la_base(), sesion() as s:
            negocios = s.scalars(select(Negocio).where(Negocio.fuente_agenda == NOMBRE).order_by(Negocio.id)).all()
            al_dia = set(s.scalars(select(CanalDeAgenda.negocio_id).where(
                CanalDeAgenda.fuente == NOMBRE, CanalDeAgenda.vence > momento + RENOVAR_ANTES)))
        for negocio in negocios:
            if not fuentes.externa(negocio):
                continue
            with reservas._transaccion() as s:
                completados = _completar_vinculos(s, _negocio(s, negocio.id, para_cambiar=True))
                s.commit()
            if completados:
                flujo.olvidar(negocio.id)
            if negocio.id not in al_dia and negocio.agenda_pausa_motivo != flujo.SIN_PERMISO \
                    and _proximo_intento.get(negocio.id, 0) <= time.monotonic():
                pedidos += pedir_avisos(negocio.id, ahora=momento)
    except Exception as falla:  # noqa: BLE001
        registro.warning("Reservas: falló la tarea de Google Calendar (%s)", type(falla).__name__)
    return pedidos
