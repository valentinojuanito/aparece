"""La seña con el Mercado Pago DEL NEGOCIO: conexión por OAuth, link de pago y avisos de pago.

Regla 1: la plata nunca pasa por Aparecé. La preferencia se crea con el token del negocio (mp_api.TokenDelNegocio),
con marketplace_fee 0, así que el pago entra directo a su cuenta. Aparecé no guarda saldos, no paga ni devuelve nada:
si un pago llega cuando ya no hay turno, o llega dos veces, se anota y se le avisa al negocio para que lo devuelva.

Regla 8: los tokens se guardan cifrados (cifrado.py) y nunca salen en logs, errores ni respuestas.

Partes:
- Conexión: link_de_conexion (panel) → el dueño autoriza en Mercado Pago → recibir_vuelta guarda sus tokens.
  token_para_cobrar los renueva antes de que venzan; si no se puede, el negocio queda «sin cobro» (SinCobro).
- Seña: reservar retiene el horario y devuelve el link de pago del negocio (o un error claro si no toma señas).
- Avisos: recibir_aviso valida la firma y guarda el aviso; procesar_evento consulta el pago con el token del negocio
  y recién ahí confirma (reservas.registrar_pago). tarea_periodica renueva tokens, reintenta avisos y busca pagos
  cuyo aviso no llegó.
"""

import json
import logging
import re
import threading
import uuid
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from ..db import sesion
from . import avisos, cifrado, mp_api, reservas
from .ajustes import ajustes_mp, faltan_para_cobrar
from .catalogo import cobra_de_verdad, mp_conectado
from .cifrado import ClaveDistinta, SinClave
from .disponibilidad import ErrorDeConsulta, HorarioInvalido, NoExiste, es_id, leer_horario_id
from .modelos import ZONA_HORARIA, ConexionMP, EventoMP, Negocio, Pago, Reserva, Servicio
from .mp_api import ErrorMercadoPago, TokenDelNegocio
from .reservas import MARGEN_DEL_LINK, ReservaPublica
from .textos import limpiar

registro = logging.getLogger(__name__)

# Cuánto vale el link para conectar Mercado Pago (lo abre el dueño del negocio).
MINUTOS_LINK_DE_CONEXION = 60
# El access token dura 180 días; se renueva cuando le quedan menos de estos.
RENOVAR_ANTES = timedelta(days=30)
# Cuántos días hacia atrás se reintentan los avisos sin procesar y se buscan pagos de reservas sin confirmar.
DIAS_PARA_REINTENTAR = 3

SIN_COBRO = ("Este negocio todavía no toma reservas con seña: no tiene Mercado Pago conectado, así que no se reservó "
             "nada. Los servicios sin seña se pueden reservar igual.")
_SIN_LINK = ("No pudimos generar el link de pago de Mercado Pago, así que no se reservó el horario. Probá de nuevo en "
             "unos minutos.")
_SIN_LINK_TODAVIA = ("No pudimos generar el link de pago de Mercado Pago. La reserva sigue retenida hasta que vence: "
                     "probá de nuevo en unos minutos con los mismos datos y te llega el link.")


class SinCobro(ErrorDeConsulta):
    """El negocio no toma reservas con seña: no conectó Mercado Pago, se desconectó o el permiso no se pudo renovar."""


class ErrorDePago(ErrorDeConsulta):
    """Mercado Pago no pudo crear el link de la seña. Se puede reintentar."""


class FaltaConfigurar(Exception):
    """Falta una variable de entorno (el texto dice cuál, nunca su valor)."""


class _Reintentar(Exception):
    """Mercado Pago no respondió: el aviso queda sin procesar y se reintenta más tarde."""


def _ahora() -> datetime:
    return reservas._ahora()


def _es_postgres(s) -> bool:
    return s.get_bind().dialect.name == "postgresql"


# --- Tokens del negocio ---


_candados: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


@contextmanager
def _candado_del_negocio(negocio_id: str):
    """De a uno por negocio al tocar sus tokens: el refresh token es de un solo uso, y dos renovaciones a la vez harían
    que la segunda falle y lo deje sin cobro. En el proceso, un Lock; entre procesos (Postgres), la fila del negocio
    tomada hasta el commit (FOR NO KEY UPDATE: no frena a quien guarda reservas de ese negocio)."""
    with _candados[negocio_id], sesion() as s:
        if _es_postgres(s):
            s.execute(text("SET LOCAL lock_timeout = '10s'"))
            s.execute(select(Negocio.id).where(Negocio.id == negocio_id).with_for_update(key_share=True))
        yield s


def _token(negocio: Negocio) -> TokenDelNegocio:
    """El access token descifrado. SinCobro si no hay o no se puede descifrar."""
    if not mp_conectado(negocio):
        raise SinCobro(SIN_COBRO)
    try:
        valor = cifrado.descifrar(negocio.mp_access_token_cifrado)
    except (SinClave, ClaveDistinta) as error:
        registro.warning("Reservas: no se pudo leer el token de Mercado Pago del negocio %s: %s", negocio.id, error)
        raise SinCobro(SIN_COBRO) from None
    return TokenDelNegocio(negocio_id=negocio.id, mp_user_id=negocio.mp_user_id, valor=valor)


def _sin_permiso(s, negocio: Negocio) -> None:
    """Borra los tokens (el negocio queda sin cobro) y avisa. Deja mp_user_id para reconocer sus avisos."""
    negocio.mp_access_token_cifrado = negocio.mp_refresh_token_cifrado = negocio.mp_token_vence = None
    avisos.anotar(s, negocio.id, "mp_sin_cobro")


def renovar_token(negocio_id: str, *, forzar: bool = False, ahora: datetime | None = None) -> bool:
    """Renueva el access token si vence en menos de RENOVAR_ANTES (o siempre, con forzar). Devuelve si quedó un token.

    - El permiso ya no vale (invalid_grant, expired_grant): borra los tokens y avisa. Sin cobro hasta reconectar.
    - Mercado Pago no respondió, o rechazó nuestras credenciales (es un error de configuración, no del negocio): no
      borra nada y levanta ErrorMercadoPago; quien llama sigue con el token actual si todavía vale.
    """
    momento = ahora or _ahora()
    a = ajustes_mp()
    with _candado_del_negocio(negocio_id) as s:
        negocio = s.scalars(select(Negocio).where(Negocio.id == negocio_id)
                            .execution_options(populate_existing=True)).first()
        if negocio is None or not mp_conectado(negocio):
            return False
        vence = negocio.mp_token_vence
        if not forzar and vence is not None and vence - momento > RENOVAR_ANTES:
            return True  # otro ya lo renovó (o no hacía falta)
        try:
            refresh = cifrado.descifrar(negocio.mp_refresh_token_cifrado)
        except (SinClave, ClaveDistinta):
            return False
        if not (a.client_id and a.client_secret):
            raise ErrorMercadoPago(None, "falta_configurar")
        try:
            datos = mp_api.renovar(client_id=a.client_id, client_secret=a.client_secret, refresh_token=refresh)
        except ErrorMercadoPago as error:
            if error.permiso_vencido:
                registro.warning("Reservas: Mercado Pago no renovó el permiso del negocio %s (%s): queda sin cobro",
                                 negocio_id, error)
                _sin_permiso(s, negocio)
                s.commit()
                return False
            registro.warning("Reservas: no se pudo renovar el token del negocio %s (%s)", negocio_id, error)
            raise
        tokens = _tokens_de(datos)
        if tokens is None:
            registro.warning("Reservas: Mercado Pago renovó el token del negocio %s con una respuesta incompleta",
                             negocio_id)
            raise ErrorMercadoPago(200, "respuesta_invalida")
        access, nuevo_refresh, _user_id, expira, _scope = tokens
        # El refresh token viejo ya se gastó: el par nuevo se guarda enseguida.
        negocio.mp_access_token_cifrado = cifrado.cifrar(access)
        negocio.mp_refresh_token_cifrado = cifrado.cifrar(nuevo_refresh)
        negocio.mp_token_vence = momento + expira
        s.commit()
    return True


def token_para_cobrar(negocio_id: str, *, ahora: datetime | None = None) -> TokenDelNegocio:
    """El token del negocio para cobrar o consultar un pago, renovado si le falta poco para vencer.

    SinCobro si no hay o si venció y no se pudo renovar: el negocio queda «sin cobro» y no se ofrecen reservas con
    seña, en vez de romper.
    """
    momento = ahora or _ahora()
    with reservas.errores_de_la_base(), sesion() as s:
        negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
    if negocio is None:
        raise SinCobro(SIN_COBRO)
    token = _token(negocio)
    if negocio.mp_token_vence is None or negocio.mp_token_vence - momento <= RENOVAR_ANTES:
        try:
            if not renovar_token(negocio.id, ahora=momento):
                raise SinCobro(SIN_COBRO)
        except ErrorMercadoPago:
            if negocio.mp_token_vence is None or negocio.mp_token_vence <= momento:
                raise SinCobro(SIN_COBRO) from None
            return token  # no se pudo renovar, pero el que hay todavía vale
        with reservas.errores_de_la_base(), sesion() as s:
            negocio = s.get(Negocio, negocio.id)
        token = _token(negocio)
    return token


def _con_token(token: TokenDelNegocio, pedir, *, ahora: datetime | None = None):
    """Hace el pedido; si Mercado Pago rechaza el token (401), lo renueva una vez y reintenta.

    Si el token guardado del negocio resulta ser una credencial de Aparecé (alguien la cargó mal), no se pide nada a
    Mercado Pago y el negocio queda sin cobro (regla 1).
    """
    try:
        try:
            return pedir(token)
        except ErrorMercadoPago as error:
            if error.estado != 401:
                raise
        try:
            renovado = renovar_token(token.negocio_id, forzar=True, ahora=ahora)
        except ErrorMercadoPago:
            raise SinCobro(SIN_COBRO) from None
        if not renovado:
            raise SinCobro(SIN_COBRO)
        return pedir(token_para_cobrar(token.negocio_id, ahora=ahora))
    except mp_api.CredencialDeAparece:
        registro.error("Reservas: el token guardado del negocio %s es una credencial de Aparecé: no se usa",
                       token.negocio_id)
        raise SinCobro(SIN_COBRO) from None


def _tokens_de(datos: dict) -> tuple[str, str, str, timedelta, str] | None:
    """access, refresh, user_id, cuánto dura y scope de una respuesta de /oauth/token. None si falta algo."""
    access, refresh = datos.get("access_token"), datos.get("refresh_token")
    user_id, expira = datos.get("user_id"), datos.get("expires_in")
    if not (isinstance(access, str) and access and isinstance(refresh, str) and refresh):
        return None
    if isinstance(user_id, bool) or not re.fullmatch(r"[0-9]{1,20}", str(user_id or "")):
        return None
    if isinstance(expira, bool) or not isinstance(expira, int) or expira <= 0:
        return None
    return access, refresh, str(int(str(user_id))), timedelta(seconds=min(expira, 400 * 24 * 3600)), \
        str(datos.get("scope") or "")


# --- Conexión del negocio (OAuth) ---


class LinkDeConexion(BaseModel):
    negocio_id: str
    link: str = Field(description="Para mandarle al dueño del negocio: lo abre, entra a SU Mercado Pago y acepta.")
    vence: datetime = Field(description="En hora de Argentina. Se usa una sola vez; pedir otro anula este.")


class EstadoDeCobro(BaseModel):
    negocio_id: str
    conectado: bool = Field(description="true si hay un permiso de Mercado Pago guardado.")
    toma_senas: bool = Field(description="true si hoy se reservan con seña servicios de este negocio.")
    mp_user_id: str | None = Field(description="La cuenta de Mercado Pago conectada (la que cobra).")
    token_vence: datetime | None = Field(description="En hora de Argentina. Se renueva solo antes de vencer.")
    faltan_variables: list[str] = Field(description="Variables de entorno que faltan para tomar señas.")
    aviso: str


def _faltan_para_conectar() -> list[str]:
    a = ajustes_mp()
    faltan = [nombre for nombre, valor in (("MP_RESERVAS_CLIENT_ID", a.client_id),
                                           ("MP_RESERVAS_CLIENT_SECRET", a.client_secret)) if not valor]
    if not a.redirect_uri.startswith("https://"):
        faltan.append("MP_RESERVAS_REDIRECT_URI")
    return faltan + ([] if cifrado.hay_clave() else ["RESERVAS_CLAVE_CIFRADO"])


def _firma_del_state(nonce: str, negocio_id: str, vence: int) -> str:
    return cifrado.firmar("oauth", nonce, negocio_id, str(vence))


def link_de_conexion(negocio_id: object, *, ahora: datetime | None = None) -> LinkDeConexion:
    """Un link para que el dueño del negocio conecte SU Mercado Pago. Vence en una hora y sirve una sola vez.

    El state lleva un id al azar, el vencimiento y una firma que lo ata a este negocio: no se puede usar para conectar
    una cuenta a otro negocio ni inventarlo. Pedir un link nuevo anula el anterior que no se usó.
    """
    faltan = _faltan_para_conectar()
    if faltan:
        raise FaltaConfigurar("Para conectar Mercado Pago falta configurar: " + ", ".join(faltan) + ".")
    momento = ahora or _ahora()
    nonce = uuid.uuid4().hex
    vence = (momento + timedelta(minutes=MINUTOS_LINK_DE_CONEXION)).replace(microsecond=0)
    with reservas._transaccion() as s:
        negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
        if negocio is None:
            raise NoExiste("No existe ese negocio.")
        s.execute(update(ConexionMP).where(ConexionMP.negocio_id == negocio.id, ConexionMP.usado.is_(None))
                  .values(usado=momento, resultado="reemplazada"))
        s.add(ConexionMP(id=nonce, negocio_id=negocio.id, creado=momento, vence=vence))
        s.commit()
        negocio_id = negocio.id
    a = ajustes_mp()
    epoch = int(vence.timestamp())
    state = f"{nonce}.{epoch}.{_firma_del_state(nonce, negocio_id, epoch)}"
    desafio = cifrado.desafio_pkce(cifrado.verificador_pkce(nonce)) if a.pkce else None
    link = mp_api.url_de_autorizacion(client_id=a.client_id, redirect_uri=a.redirect_uri, state=state,
                                      code_challenge=desafio, base=a.autorizacion or mp_api.AUTORIZACION)
    return LinkDeConexion(negocio_id=negocio_id, link=link, vence=vence.astimezone(ZONA_HORARIA))


@dataclass(frozen=True)
class Vuelta:
    """La página que ve el dueño del negocio al volver de Mercado Pago (texto plano: la ruta lo escapa)."""
    estado_http: int
    titulo: str
    texto: str


_LINK_INVALIDO = Vuelta(400, "Este link no es válido", "No pudimos reconocer este link de conexión. Pedile a Aparecé "
                                                       "un link nuevo para conectar tu Mercado Pago.")
_LINK_USADO = Vuelta(400, "Este link ya se usó", "Este link de conexión ya se usó o se pidió uno más nuevo. Si tu "
                                                 "Mercado Pago no quedó conectado, pedile a Aparecé un link nuevo.")
_LINK_VENCIDO = Vuelta(400, "Este link venció", "Los links para conectar Mercado Pago duran "
                                                f"{MINUTOS_LINK_DE_CONEXION} minutos. Pedile a Aparecé uno nuevo.")


def recibir_vuelta(*, code: str | None, state: str | None, error: str | None = None,
                   ahora: datetime | None = None) -> Vuelta:
    """El dueño del negocio vuelve de Mercado Pago. Valida el state (firma, vencimiento, un solo uso), canjea el code
    con PKCE y guarda los tokens cifrados y el user_id de su cuenta."""
    momento = ahora or _ahora()
    partes = (state or "").split(".")
    if (len(partes) != 3 or not re.fullmatch(r"[0-9a-f]{32}", partes[0]) or not re.fullmatch(r"[0-9]{1,12}", partes[1])
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", partes[2])):
        return _LINK_INVALIDO
    nonce, epoch, firma = partes[0], int(partes[1]), partes[2]

    with reservas._transaccion() as s:
        conexion = s.get(ConexionMP, nonce)
        if conexion is None or int(conexion.vence.timestamp()) != epoch or not cifrado.firma_valida(
                firma, "oauth", nonce, conexion.negocio_id, str(epoch)):
            return _LINK_INVALIDO
        if conexion.usado is not None:
            return _LINK_USADO
        if conexion.vence <= momento:
            return _LINK_VENCIDO
        # Un solo uso, decidido por la base: si dos vueltas llegan a la vez, una sola marca la fila.
        resultado = "rechazada" if error or not code else "error"
        marcadas = s.execute(update(ConexionMP).where(ConexionMP.id == nonce, ConexionMP.usado.is_(None),
                                                      ConexionMP.vence > momento)
                             .values(usado=momento, resultado=resultado)).rowcount
        s.commit()
        negocio_id = conexion.negocio_id
    if marcadas != 1:
        return _LINK_USADO
    if error or not code or len(code) > 512:
        return Vuelta(200, "No se conectó Mercado Pago", "No se dio el permiso en Mercado Pago, así que no se conectó "
                                                         "nada. Si fue sin querer, pedile a Aparecé un link nuevo.")

    a = ajustes_mp()
    try:
        datos = mp_api.canjear_code(client_id=a.client_id, client_secret=a.client_secret, code=code,
                                    redirect_uri=a.redirect_uri, de_prueba=a.tokens_de_prueba,
                                    code_verifier=cifrado.verificador_pkce(nonce) if a.pkce else None)
    except (ErrorMercadoPago, SinClave) as falla:
        registro.warning("Reservas: Mercado Pago no canjeó el code del negocio %s (%s)", negocio_id, falla)
        return Vuelta(502, "No se pudo conectar", "Mercado Pago no confirmó la conexión. Pedile a Aparecé un link "
                                                  "nuevo y probá otra vez.")
    tokens = _tokens_de(datos)
    if tokens is None:
        registro.warning("Reservas: Mercado Pago canjeó el code del negocio %s con una respuesta incompleta", negocio_id)
        return Vuelta(502, "No se pudo conectar", "Mercado Pago no confirmó la conexión. Pedile a Aparecé un link "
                                                  "nuevo y probá otra vez.")
    access, refresh, user_id, expira, scope = tokens
    with _candado_del_negocio(negocio_id) as s:
        negocio = s.scalars(select(Negocio).where(Negocio.id == negocio_id)
                            .execution_options(populate_existing=True)).one()
        negocio.mp_access_token_cifrado = cifrado.cifrar(access)
        negocio.mp_refresh_token_cifrado = cifrado.cifrar(refresh)
        negocio.mp_user_id = user_id
        negocio.mp_token_vence = momento + expira
        s.execute(update(ConexionMP).where(ConexionMP.id == nonce).values(resultado="conectada"))
        avisos.anotar(s, negocio.id, "mp_conectado")
        s.commit()
        nombre = limpiar(negocio.nombre)
    sin_renovar = "" if "offline_access" in scope.split() else (
        " Ojo: no se dio el permiso para renovar el acceso (offline_access), así que en unos meses vas a tener que "
        "volver a conectar.")
    return Vuelta(200, "Mercado Pago conectado",
                  f"Listo: la cuenta de Mercado Pago {user_id} quedó conectada a «{nombre}». Las señas de las reservas "
                  "se cobran en tu cuenta: la plata va directo a vos, sin pasar por Aparecé." + sin_renovar)


def estado_de_cobro(negocio_id: object) -> EstadoDeCobro:
    with reservas.errores_de_la_base(), sesion() as s:
        negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
    if negocio is None:
        raise NoExiste("No existe ese negocio.")
    faltan = faltan_para_cobrar()
    conectado = mp_conectado(negocio)
    if negocio.demo and not ajustes_mp().demo_cobra:
        aviso = "Negocio de demostración: su seña es simulada (para cobrar de verdad, RESERVAS_DEMO_COBRA=1)."
    elif faltan:
        aviso = "No toma señas: falta configurar " + ", ".join(faltan) + "."
    elif not conectado:
        aviso = "No toma señas: el negocio todavía no conectó su Mercado Pago."
    else:
        aviso = "Toma señas con su Mercado Pago."
    return EstadoDeCobro(
        negocio_id=negocio.id, conectado=conectado, toma_senas=cobra_de_verdad(negocio) or negocio.demo,
        mp_user_id=negocio.mp_user_id,
        token_vence=negocio.mp_token_vence.astimezone(ZONA_HORARIA) if negocio.mp_token_vence else None,
        faltan_variables=faltan, aviso=aviso)


def desconectar(negocio_id: object) -> EstadoDeCobro:
    """Borra los tokens del negocio: deja de tomar señas. Mercado Pago no tiene cómo revocar el permiso desde acá: el
    dueño lo quita desde su cuenta (Seguridad → Aplicaciones conectadas)."""
    momento = _ahora()
    if not es_id(negocio_id):
        raise NoExiste("No existe ese negocio.")
    with reservas.errores_de_la_base(), _candado_del_negocio(str(negocio_id)) as s:
        negocio = s.scalars(select(Negocio).where(Negocio.id == negocio_id)
                            .execution_options(populate_existing=True)).first()
        if negocio is None:
            raise NoExiste("No existe ese negocio.")
        negocio.mp_access_token_cifrado = negocio.mp_refresh_token_cifrado = negocio.mp_token_vence = None
        s.execute(update(ConexionMP).where(ConexionMP.negocio_id == negocio.id, ConexionMP.usado.is_(None))
                  .values(usado=momento, resultado="reemplazada"))
        s.commit()
    return estado_de_cobro(negocio_id)


# --- Seña ---


def _servicio_del_horario(horario_id: object) -> tuple[Servicio, Negocio] | None:
    try:
        servicio_id, _recurso, _inicio = leer_horario_id(horario_id)
    except HorarioInvalido:
        return None  # reservas.retener da el error de siempre
    with reservas.errores_de_la_base(), sesion() as s:
        servicio = s.get(Servicio, servicio_id)
        negocio = s.get(Negocio, servicio.negocio_id) if servicio else None
    return (servicio, negocio) if servicio and negocio else None


def reservar(horario_id: object, nombre: object, telefono: object, email: object = None, *, canal: str,
             ahora: datetime | None = None) -> ReservaPublica:
    """Lo que hacen la tool reservar y POST /api/reservas/reservas.

    Sin seña: la reserva queda confirmada, como siempre. Con seña:
    - Si el negocio no toma señas: SinCobro y no se retiene el horario.
    - Si no: retiene el horario y devuelve el link de pago de la cuenta del negocio. El mismo pedido repetido devuelve
      la misma reserva con el mismo link (no crea otra preferencia).
    - Si Mercado Pago no puede crear el link: ErrorDePago y se suelta el horario.
    - El demo, si no cobra de verdad, retiene sin link (seña simulada).
    """
    momento = ahora or _ahora()
    token = None
    pedido = _servicio_del_horario(horario_id)
    if pedido is not None:
        servicio, negocio = pedido
        if servicio.sena > 0 and servicio.activo and negocio.activo:
            if cobra_de_verdad(negocio):
                token = token_para_cobrar(negocio.id, ahora=momento)
            elif not negocio.demo:
                faltan = faltan_para_cobrar()
                if faltan and mp_conectado(negocio):
                    registro.warning("Reservas: el negocio %s no puede cobrar señas: falta %s", negocio.id,
                                     ", ".join(faltan))
                raise SinCobro(SIN_COBRO)
    publica = reservas.retener(horario_id, nombre, telefono, email, canal=canal, ahora=momento)
    if token is None or publica.estado != "retenida":
        return publica
    return _con_link(publica, token, momento)


def _cuerpo_de_preferencia(reserva: Reserva, servicio: Servicio, negocio: Negocio, momento: datetime) -> dict:
    hasta = (reserva.vence - MARGEN_DEL_LINK).astimezone(ZONA_HORARIA)
    desde = (momento - timedelta(minutes=5)).astimezone(ZONA_HORARIA)
    titulo = limpiar(f"Seña: {limpiar(servicio.nombre)} en {limpiar(negocio.nombre)}", 250)
    return {
        # Sin datos del cliente: ni en el título ni en la referencia.
        "items": [{"id": servicio.id, "title": titulo, "quantity": 1, "unit_price": reserva.sena,
                   "currency_id": "ARS"}],
        "external_reference": reserva.id,
        "marketplace_fee": 0,  # regla 1: Aparecé no se queda con nada
        "notification_url": ajustes_mp().avisos_url,
        "expires": True,
        "expiration_date_from": _fecha_mp(desde),
        "expiration_date_to": _fecha_mp(hasta),
        # Aprobado o rechazado en el momento: un pago «pendiente» (efectivo, en revisión) no sirve para una retención
        # de 15 minutos. Sin efectivo (ticket: Rapipago, Pago Fácil), el único tipo offline que la doc lista.
        "binary_mode": True,
        "payment_methods": {"excluded_payment_types": [{"id": "ticket"}]},
    }


def _fecha_mp(momento: datetime) -> str:
    """2026-12-17T18:30:00.000-03:00 (el formato de los ejemplos de la doc)."""
    return momento.strftime("%Y-%m-%dT%H:%M:%S.") + f"{momento.microsecond // 1000:03d}" + \
        momento.strftime("%z")[:3] + ":" + momento.strftime("%z")[3:]


def _link_valido(preferencia: dict, token: TokenDelNegocio) -> tuple[str, str] | None:
    """(id, init_point) si la preferencia es de la cuenta del negocio y el link es de Mercado Pago. Si no, None."""
    pref_id, link = preferencia.get("id"), preferencia.get("init_point")
    if not (isinstance(pref_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", pref_id)):
        return None
    if not (isinstance(link, str) and len(link) <= 2000
            and re.fullmatch(r"https://(?:[a-z0-9-]+\.)*mercadopago\.com(?:\.ar)?/[^\s]*", link)):
        return None
    cobrador = preferencia.get("collector_id")
    if cobrador is not None and not _mismo_usuario(cobrador, token.mp_user_id):
        # La plata iría a otra cuenta: nunca se entrega ese link (regla 1).
        registro.error("Reservas: la preferencia de una seña del negocio %s volvió con otro cobrador", token.negocio_id)
        return None
    return pref_id, link


def _crear_preferencia(token: TokenDelNegocio, cuerpo: dict, momento: datetime) -> dict:
    """Crea la preferencia con el token del negocio. La doc dice que marketplace_fee «solo se puede enviar si también se
    ha definido un marketplace válido» y no aclara si con el token de un vendedor alcanza. Si Mercado Pago lo rechaza
    por eso, se crea sin el campo: su valor por defecto es 0, así que Aparecé tampoco se queda con nada (regla 1)."""
    try:
        return _con_token(token, lambda t: mp_api.crear_preferencia(t, cuerpo), ahora=momento)
    except ErrorMercadoPago as error:
        if error.estado != 400 or "marketplace" not in error.codigo or cuerpo.get("marketplace_fee") != 0:
            raise
    registro.warning("Reservas: Mercado Pago rechazó marketplace_fee 0 para el negocio %s; se crea sin el campo (vale "
                     "0 por defecto)", token.negocio_id)
    sin_campo = {clave: valor for clave, valor in cuerpo.items() if clave != "marketplace_fee"}
    return _con_token(token, lambda t: mp_api.crear_preferencia(t, sin_campo), ahora=momento)


def _mismo_usuario(valor: object, mp_user_id: str | None) -> bool:
    """¿Es esa cuenta de Mercado Pago? La doc da collector_id como número o como texto: se comparan los números."""
    if isinstance(valor, bool) or not mp_user_id or not isinstance(valor, (int, str)):
        return False
    texto = str(valor).strip()
    return texto.isascii() and texto.isdigit() and int(texto) == int(mp_user_id)


def _con_link(publica: ReservaPublica, token: TokenDelNegocio, momento: datetime) -> ReservaPublica:
    reserva_id = publica.reserva_id
    if reservas.link_guardado(reserva_id):
        return reservas.publicar_por_id(reserva_id, ahora=momento, ya_existia=publica.ya_existia)
    with reservas.errores_de_la_base(), sesion() as s:
        reserva = s.get(Reserva, reserva_id)
        servicio, negocio = s.get(Servicio, reserva.servicio_id), s.get(Negocio, reserva.negocio_id)
    try:
        cuerpo = _cuerpo_de_preferencia(reserva, servicio, negocio, momento)
        preferencia = _crear_preferencia(token, cuerpo, momento)
        creada = _link_valido(preferencia, token)
        if creada is None:
            raise ErrorMercadoPago(200, "preferencia_invalida")
    except (ErrorMercadoPago, SinCobro) as error:
        registro.warning("Reservas: no se creó la preferencia de la reserva %s (%s)", reserva_id, error)
        # Se suelta el horario solo si esta llamada lo retuvo y nadie guardó un link mientras tanto. Si es un reintento,
        # el primer pedido puede estar creando su link ahora mismo: la reserva queda y vence sola.
        soltada = not publica.ya_existia and reservas.cancelar_sin_link(reserva_id, ahora=momento)
        if isinstance(error, SinCobro) and soltada:
            raise SinCobro(SIN_COBRO) from None
        raise ErrorDePago(_SIN_LINK if soltada else _SIN_LINK_TODAVIA) from None
    reservas.guardar_link(reserva_id, preference_id=creada[0], link=creada[1])
    return reservas.publicar_por_id(reserva_id, ahora=momento, ya_existia=publica.ya_existia)


# --- Avisos de Mercado Pago ---


_LARGO_MAXIMO_AVISO = 64 * 1024


def _codigo(valor: object, largo: int, patron: str = r"[A-Za-z0-9_.:-]+") -> str | None:
    """Un id o un código que vino de afuera, solo si tiene forma de id/código (nunca texto libre)."""
    if isinstance(valor, bool) or valor is None:
        return None
    texto = str(valor).strip()
    return texto if 0 < len(texto) <= largo and re.fullmatch(patron, texto) else None


def recibir_aviso(*, query: dict, encabezados: dict, cuerpo: bytes, ahora: datetime | None = None
                  ) -> tuple[int, str | None]:
    """Valida y guarda un aviso de Mercado Pago. Devuelve (código HTTP, id del aviso guardado para procesar o None).

    - Sin MP_RESERVAS_WEBHOOK_SECRET: 503 (Mercado Pago reintenta cuando esté configurada).
    - Formato IPN (?topic=…&id=…, sin data.id): 200 y nada (no se puede validar su firma; no se usa).
    - Firma mala o ts fuera de la ventana: 401 y no se guarda nada.
    - Repetido (mismo id de aviso): 200 y nada más.
    No se habla con Mercado Pago acá: la ruta responde enseguida y el aviso se procesa después.
    """
    a = ajustes_mp()
    momento = ahora or _ahora()
    if not a.webhook_secret:
        registro.warning("Reservas: llegó un aviso de Mercado Pago y falta MP_RESERVAS_WEBHOOK_SECRET")
        return 503, None
    data_id = query.get("data.id")
    if data_id is None and "topic" in query:
        return 200, None
    request_id = encabezados.get("x-request-id")
    firma = mp_api.leer_firma(encabezados.get("x-signature"))
    if firma is None or not any(mp_api.firma_valida(secreto, firma, data_id=data_id, request_id=request_id)
                                for secreto in (a.webhook_secret, a.webhook_secret_anterior) if secreto):
        registro.warning("Reservas: aviso de Mercado Pago con firma inválida (rechazado)")
        return 401, None
    if abs(momento.timestamp() - mp_api.ts_en_segundos(firma.ts)) > a.segundos_aviso:
        registro.warning("Reservas: aviso de Mercado Pago con ts fuera de la ventana de %s segundos (rechazado)",
                         a.segundos_aviso)
        return 401, None

    try:
        datos = json.loads(cuerpo) if cuerpo else {}
    except ValueError:
        datos = {}
    datos = datos if isinstance(datos, dict) else {}
    # Del cuerpo (que no está firmado) solo se toman pistas con forma de id: el pago se consulta después.
    tipo = _codigo(query.get("type") or datos.get("type"), 40, r"[a-z_.-]+") or ""
    id_aviso = _codigo(datos.get("id"), 80)
    pedido = _codigo(request_id, 80)
    evento_id = (f"{tipo}:{id_aviso}" if id_aviso else f"pedido:{pedido}" if pedido else f"firma:{firma.v1}")[:120]
    evento = EventoMP(evento_id=evento_id, recibido=momento, tipo=tipo,
                      accion=_codigo(datos.get("action"), 60, r"[a-z_.-]+"),
                      recurso_mp_id=_codigo(data_id, 60), mp_user_id=_codigo(datos.get("user_id"), 40, r"[0-9]+"))
    with reservas.errores_de_la_base(), sesion() as s:
        s.add(evento)
        try:
            s.commit()
        except IntegrityError:
            # Ya había llegado (el UNIQUE de evento_id lo decide la base, también si llegan dos a la vez): nada más.
            s.rollback()
            return 200, None
    return 200, evento.id


def procesar_evento(evento_id: str, *, ahora: datetime | None = None) -> str | None:
    """Procesa un aviso guardado. Devuelve el resultado (o None si queda para reintentar). Procesarlo de nuevo no
    cambia nada: registrar_pago reconoce un pago ya anotado."""
    momento = ahora or _ahora()
    try:
        with reservas.errores_de_la_base(), sesion() as s:
            evento = s.get(EventoMP, evento_id)
        if evento is None or evento.procesado is not None:
            return None
        if evento.tipo != "payment":
            resultado = "tipo_ignorado"
        else:
            try:
                resultado = procesar_pago(evento.recurso_mp_id, evento.mp_user_id, ahora=momento)
            except _Reintentar:
                return None
        with reservas.errores_de_la_base(), sesion() as s:
            s.execute(update(EventoMP).where(EventoMP.id == evento_id, EventoMP.procesado.is_(None))
                      .values(procesado=momento, resultado=resultado[:40]))
            s.commit()
        return resultado
    except ErrorDeConsulta as error:
        # La base no respondió: queda sin procesar y lo toma la tarea periódica.
        registro.warning("Reservas: no se pudo procesar el aviso %s (%s)", evento_id, type(error).__name__)
        return None


def _ver_pago(token: TokenDelNegocio, pago_id: str, momento: datetime) -> dict | None:
    """El pago consultado con el token del negocio. None si Mercado Pago no lo encuentra con ese token."""
    try:
        return _con_token(token, lambda t: mp_api.ver_pago(t, pago_id), ahora=momento)
    except ErrorMercadoPago as error:
        if error.pasajero:
            raise _Reintentar() from None
        return None


def procesar_pago(pago_id: str | None, mp_user_id: str | None, *, ahora: datetime | None = None) -> str:
    """Consulta el pago en Mercado Pago (nunca se confía en el aviso) y confirma la reserva solo si todo coincide.

    Con el token de un negocio de la cuenta que dice el aviso se lee la referencia (la reserva); si la reserva es de
    otro negocio, se vuelve a consultar con el token del negocio dueño. Confirma solo si el pago está aprobado, es de
    esa reserva, el monto y la moneda son los de la seña y el cobrador es la cuenta de ese negocio.
    """
    momento = ahora or _ahora()
    if not pago_id or not re.fullmatch(r"[0-9]{1,20}", pago_id):
        return "pago_invalido"
    if not mp_user_id:
        return "negocio_desconocido"
    with reservas.errores_de_la_base(), sesion() as s:
        candidatos = s.scalars(select(Negocio).where(Negocio.mp_user_id == mp_user_id).order_by(Negocio.id)).all()
    token = None
    for negocio in candidatos:
        try:
            token = token_para_cobrar(negocio.id, ahora=momento)
            break
        except SinCobro:
            continue
    if token is None:
        return "negocio_desconocido" if not candidatos else "sin_token"
    pago = _ver_pago(token, pago_id, momento)
    if pago is None:
        return "pago_no_encontrado"
    return _aplicar_pago(pago_id, pago, token, momento)


def _aplicar_pago(pago_id: str, pago: dict, token: TokenDelNegocio, momento: datetime) -> str:
    referencia = pago.get("external_reference")
    with reservas.errores_de_la_base(), sesion() as s:
        reserva = s.get(Reserva, referencia) if isinstance(referencia, str) and es_id(referencia) else None
    if reserva is None:
        return "referencia_desconocida"
    if reserva.negocio_id != token.negocio_id:
        # El token tiene que ser el del negocio dueño de la reserva: se vuelve a consultar con el suyo.
        try:
            token = token_para_cobrar(reserva.negocio_id, ahora=momento)
        except SinCobro:
            return "sin_token"
        pago = _ver_pago(token, pago_id, momento)
        if pago is None:
            return "pago_no_encontrado"
        if pago.get("external_reference") != reserva.id:
            return "referencia_distinta"
    with reservas.errores_de_la_base(), sesion() as s:
        duenio = s.get(Negocio, reserva.negocio_id)
    estado = pago.get("status")
    if estado != "approved":
        return f"no_aprobado:{_codigo(estado, 25, r'[a-z_]+') or '?'}"
    if str(pago.get("id")) != pago_id:
        return "pago_distinto"
    cobrador = pago.get("collector_id")
    if cobrador is None and isinstance(pago.get("collector"), dict):
        cobrador = pago["collector"].get("id")
    if not _mismo_usuario(cobrador, duenio.mp_user_id):
        return "cobrador_distinto"  # la plata no está en la cuenta del negocio: no se confirma ni se le avisa
    if pago.get("live_mode") is False and not ajustes_mp().tokens_de_prueba:
        return "pago_de_prueba"  # plata de mentira (cuentas de prueba): en producción no confirma un turno real
    if pago.get("currency_id") != "ARS":
        _avisar_una_vez(reserva, "pago_no_coincide", pago_id)
        return "moneda_distinta"
    if not _mismo_monto(pago.get("transaction_amount"), reserva.sena):
        _avisar_una_vez(reserva, "pago_no_coincide", pago_id)
        return "monto_distinto"
    return reservas.registrar_pago(reserva.id, pago_id, monto=reserva.sena, pagado=_fecha(pago.get("date_approved"))
                                   or momento, ahora=momento)


def _mismo_monto(monto: object, sena: int) -> bool:
    if isinstance(monto, bool) or not isinstance(monto, (int, float, str)):
        return False
    try:
        return Decimal(str(monto)) == Decimal(sena)
    except InvalidOperation:
        return False


def _fecha(valor: object) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        fecha = datetime.fromisoformat(valor)
    except ValueError:
        return None
    return fecha if fecha.tzinfo else None


def _avisar_una_vez(reserva: Reserva, tipo: str, pago_id: str) -> None:
    from .modelos import Aviso

    with reservas._transaccion() as s:
        if s.scalar(select(Aviso.id).where(Aviso.tipo == tipo, Aviso.mp_payment_id == pago_id)) is None:
            avisos.anotar(s, reserva.negocio_id, tipo, reserva_id=reserva.id, mp_payment_id=pago_id)
            s.commit()


# --- Tarea periódica ---


def tarea_periodica(*, ahora: datetime | None = None) -> dict[str, int]:
    """Cada tanto (la arranca el ciclo de la app): renueva los tokens que vencen pronto, reintenta los avisos que
    quedaron sin procesar y busca en Mercado Pago los pagos de reservas retenidas cuyo aviso no llegó."""
    momento = ahora or _ahora()
    return {"renovados": _renovar_los_que_vencen(momento), "avisos": _reintentar_avisos(momento),
            "conciliados": _conciliar(momento)}


def _renovar_los_que_vencen(momento: datetime) -> int:
    with reservas.errores_de_la_base(), sesion() as s:
        ids = s.scalars(select(Negocio.id).where(Negocio.mp_refresh_token_cifrado.is_not(None),
                                                 Negocio.mp_token_vence < momento + RENOVAR_ANTES)).all()
    renovados = 0
    for negocio_id in ids:
        try:
            renovados += renovar_token(negocio_id, ahora=momento)
        except (ErrorMercadoPago, ErrorDeConsulta):
            continue
    return renovados


def _reintentar_avisos(momento: datetime) -> int:
    with reservas.errores_de_la_base(), sesion() as s:
        ids = s.scalars(select(EventoMP.id).where(
            EventoMP.procesado.is_(None), EventoMP.recibido > momento - timedelta(days=DIAS_PARA_REINTENTAR))
            .order_by(EventoMP.recibido).limit(100)).all()
    return sum(1 for evento_id in ids if procesar_evento(evento_id, ahora=momento) is not None)


def _conciliar(momento: datetime) -> int:
    """Pagos aprobados de reservas que siguen esperando su seña (el aviso no llegó o no se pudo validar)."""
    with reservas.errores_de_la_base(), sesion() as s:
        pendientes = s.execute(
            select(Reserva.id, Reserva.negocio_id).join(Pago, Pago.reserva_id == Reserva.id)
            .where(Pago.estado == "pendiente", Pago.mp_payment_id.is_(None), Reserva.estado.in_(("retenida", "vencida")),
                   Reserva.creado > momento - timedelta(days=DIAS_PARA_REINTENTAR))
            .order_by(Reserva.creado).limit(50)).all()
    hechos = 0
    for reserva_id, negocio_id in pendientes:
        try:
            token = token_para_cobrar(negocio_id, ahora=momento)
            encontrados = _con_token(token, lambda t: mp_api.buscar_pagos(t, reserva_id), ahora=momento)
        except (ErrorMercadoPago, SinCobro, ErrorDeConsulta):
            continue
        for encontrado in encontrados:
            pago_id = _codigo(encontrado.get("id"), 20, r"[0-9]+")
            if pago_id is None or encontrado.get("status") != "approved":
                continue
            try:
                pago = _ver_pago(token, pago_id, momento)
                if pago is not None and _aplicar_pago(pago_id, pago, token, momento) in ("confirmada", "pago_sin_turno",
                                                                                       "pago_doble"):
                    hechos += 1
            except (_Reintentar, ErrorDeConsulta):
                continue
    return hechos

