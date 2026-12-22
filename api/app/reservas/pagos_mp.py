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

import ipaddress
import itertools
import json
import logging
import random
import re
import threading
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from sqlalchemy import and_, case, exists, func, or_, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from ..db import sesion
from . import accesos, avisos, cifrado, mensajes, mp_api, reservas
from .ajustes import ajustes_mp, faltan_para_cobrar, nombrar_faltantes, solo_demo
from .catalogo import (
    MARGEN_PARA_CONSULTAR, alcanza_para_una_sena, cobra_con_demo_cobra, cobra_de_verdad, corte_sin_renovacion, mp_conectado, permiso_legible,
    permiso_vencido, puede_consultar_pagos, toma_senas,
)
from .cifrado import ClaveDistinta, SinClave
from .disponibilidad import ErrorDeConsulta, HorarioInvalido, NoExiste, es_id, leer_horario_id
from .modelos import ZONA_HORARIA, Aviso, ConexionMP, EventoMP, Negocio, Pago, Reserva, Servicio
from .mp_api import ErrorMercadoPago, TokenDelNegocio
from .reservas import MARGEN_DEL_LINK, PoolAgotado, ReservaPublica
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
_NO_EXISTE_NEGOCIO = "No existe ese negocio."
_SIN_LINK = ("No pudimos generar el link de pago de Mercado Pago, así que no se reservó el horario. Probá de nuevo en "
             "unos minutos.")
_SIN_LINK_TODAVIA = ("No pudimos generar el link de pago de Mercado Pago. La reserva sigue retenida hasta que vence: "
                     "probá de nuevo en unos minutos con los mismos datos y te llega el link.")


class SinCobro(ErrorDeConsulta):
    """El negocio no toma reservas con seña: no conectó Mercado Pago, se desconectó o el permiso no se pudo renovar."""


class ErrorDePago(ErrorDeConsulta):
    """Mercado Pago no pudo crear el link de la seña. Se puede reintentar."""


class SoloDemo(SinCobro):
    """RESERVAS_SOLO_DEMO está cerrado: un negocio que no es demo no conecta Mercado Pago (el panel responde 409)."""


SOLO_DEMO = ("RESERVAS_SOLO_DEMO está activo: hasta la prueba real, solo el negocio de demostración conecta Mercado "
             "Pago, cobra seña y manda mails. Para abrirlo, RESERVAS_SOLO_DEMO=0.")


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
    tomada hasta el commit (FOR NO KEY UPDATE: no frena a quien guarda reservas de ese negocio).

    Un error de la base sale como BaseOcupada o ErrorInterno, sin el error original: su texto traería el UPDATE con
    los tokens cifrados y terminaría en el log."""
    with _candados[negocio_id], sesion() as s:
        try:
            if _es_postgres(s):
                s.execute(text("SET LOCAL lock_timeout = '10s'"))
                s.execute(select(Negocio.id).where(Negocio.id == negocio_id).with_for_update(key_share=True))
            yield s
        except (PoolAgotado, DBAPIError) as error:
            if isinstance(error, DBAPIError):
                with suppress(DBAPIError):
                    s.rollback()
            raise reservas._traducido(error) from None


def _negocio_al_dia(s, negocio_id: str) -> Negocio | None:
    """El negocio leído con el candado ya tomado. populate_existing: si la sesión ya lo tenía cargado, se leen los
    datos de ahora y no los de antes (los tokens los pudo cambiar quien tuvo el candado recién)."""
    return s.scalars(select(Negocio).where(Negocio.id == negocio_id)
                     .execution_options(populate_existing=True)).first()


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


def _dejar_sin_permiso(s, negocio: Negocio) -> None:
    """Borra los tokens (el negocio queda sin cobro) y avisa. Deja mp_user_id para reconocer sus avisos."""
    negocio.mp_access_token_cifrado = negocio.mp_refresh_token_cifrado = negocio.mp_token_vence = None
    avisos.anotar(s, negocio.id, "mp_sin_cobro")


def _dejar_sin_renovacion(s, negocio: Negocio) -> None:
    """Mercado Pago no deja renovar, pero el access token todavía vale (por ejemplo, la respuesta de una renovación
    se perdió después de que Mercado Pago gastó el refresh token). Se sigue cobrando con el token de ahora hasta que
    vence, sin el refresh, y se avisa al negocio que vuelva a conectar antes de esa fecha."""
    negocio.mp_refresh_token_cifrado = None
    avisos.anotar(s, negocio.id, "mp_reconectar")


# Si la base falla al guardar un par de tokens recién renovado, se reintenta: el refresh token viejo ya se gastó, y
# perder el par nuevo obliga al negocio a volver a conectar.
_INTENTOS_DE_GUARDAR = 3


def _guardar_renovacion(negocio_id: str, access: str, refresh: str, vence: datetime, *, user_id: str,
                        refresh_gastado: str) -> bool:
    """Guarda el par nuevo en una sesión nueva (la del candado ya falló). Devuelve si lo guardó. Si no se puede,
    ErrorInterno o BaseOcupada, y queda en el log que se perdió (sin los tokens).

    Al fallar el commit se soltó la fila del negocio: entretanto, otro proceso pudo desconectar Mercado Pago (el panel
    cortando un permiso) o conectar otra cuenta. Por eso solo se escribe si el negocio sigue con la misma cuenta y el
    mismo refresh token que se gastó (refresh_gastado, el cifrado que se leyó con el candado); si no, no se toca."""
    valores = {"mp_access_token_cifrado": cifrado.cifrar(access), "mp_refresh_token_cifrado": cifrado.cifrar(refresh),
               "mp_token_vence": vence}
    for intento in range(_INTENTOS_DE_GUARDAR):
        time.sleep(0.2 * intento)
        try:
            with sesion() as s:
                cambiadas = s.execute(update(Negocio).where(
                    Negocio.id == negocio_id, Negocio.mp_user_id == user_id,
                    Negocio.mp_refresh_token_cifrado == refresh_gastado).values(**valores)).rowcount
                s.commit()
            if not cambiadas:
                registro.warning("Reservas: el token renovado del negocio %s no se guardó: mientras tanto se desconectó "
                                 "o se conectó otra cuenta de Mercado Pago", negocio_id)
            return bool(cambiadas)
        except (PoolAgotado, DBAPIError) as error:
            ultimo = error
    registro.error("Reservas: no se pudo guardar el token renovado del negocio %s: se perdió. Seguirá cobrando con el "
                   "anterior mientras valga y va a tener que volver a conectar Mercado Pago", negocio_id)
    raise reservas._traducido(ultimo) from None


def renovar_token(negocio_id: str, *, forzar: bool = False, ahora: datetime | None = None) -> bool:
    """Renueva el access token si vence en menos de RENOVAR_ANTES (o siempre, con forzar: Mercado Pago lo rechazó).
    Devuelve si quedó un token para cobrar.

    - Mercado Pago no deja renovar (invalid_grant, expired_grant, o el refresh token ya no está): si el access token
      todavía vale y no lo rechazó, se sigue con él hasta que vence y se avisa que hay que volver a conectar
      (mp_reconectar). Si ya venció o lo rechazó, se borran los tokens y se avisa (mp_sin_cobro): sin cobro hasta
      reconectar.
    - Mercado Pago no respondió, o rechazó nuestras credenciales (es un error de configuración, no del negocio): no
      borra nada y levanta ErrorMercadoPago; quien llama sigue con el token actual si todavía vale.
    - La base no responde: BaseOcupada o ErrorInterno. Si falla justo al guardar el par nuevo, se reintenta.
    """
    momento = ahora or _ahora()
    a = ajustes_mp()
    with _candado_del_negocio(negocio_id) as s:
        negocio = _negocio_al_dia(s, negocio_id)
        if negocio is None or not mp_conectado(negocio):
            return False
        vence = negocio.mp_token_vence
        todavia_vale = not forzar and vence is not None and vence > momento
        if not forzar and vence is not None and vence - momento > RENOVAR_ANTES:
            return True  # otro ya lo renovó (o no hacía falta)
        if not negocio.mp_refresh_token_cifrado:
            # Ya se sabe que no se puede renovar (mp_reconectar): vale hasta que vence.
            if todavia_vale:
                return True
            registro.warning("Reservas: venció el permiso de Mercado Pago del negocio %s sin poder renovarlo: queda "
                             "sin cobro", negocio_id)
            _dejar_sin_permiso(s, negocio)
            s.commit()
            return False
        try:
            refresh = cifrado.descifrar(negocio.mp_refresh_token_cifrado)
        except (SinClave, ClaveDistinta) as error:
            registro.warning("Reservas: no se pudo leer el refresh token del negocio %s: %s", negocio_id, error)
            return False
        if not (a.client_id and a.client_secret):
            raise ErrorMercadoPago(None, "falta_configurar")
        try:
            datos = mp_api.renovar(client_id=a.client_id, client_secret=a.client_secret, refresh_token=refresh)
        except ErrorMercadoPago as error:
            if not error.no_deja_renovar:
                registro.warning("Reservas: no se pudo renovar el token del negocio %s (%s)", negocio_id, error)
                raise
            if todavia_vale:
                registro.warning("Reservas: Mercado Pago no renovó el permiso del negocio %s (%s): sigue cobrando con "
                                 "el token de ahora hasta que vence y tiene que volver a conectar", negocio_id, error)
                _dejar_sin_renovacion(s, negocio)
                s.commit()
                return True
            registro.warning("Reservas: Mercado Pago no renovó el permiso del negocio %s (%s): queda sin cobro",
                             negocio_id, error)
            _dejar_sin_permiso(s, negocio)
            s.commit()
            return False
        tokens = _tokens_de(datos)
        if tokens is None:
            registro.warning("Reservas: Mercado Pago renovó el token del negocio %s con una respuesta incompleta",
                             negocio_id)
            raise ErrorMercadoPago(200, "respuesta_invalida")
        access, nuevo_refresh, user_id, expira, _scope = tokens
        if user_id != negocio.mp_user_id:
            # Nunca debería pasar: el permiso es de una sola cuenta. Por las dudas, el token nuevo no se usa (cobraría
            # en otra cuenta) y se trata como un permiso que no se puede renovar.
            registro.error("Reservas: la renovación del negocio %s volvió con otra cuenta de Mercado Pago: no se usa",
                           negocio_id)
            if todavia_vale:
                _dejar_sin_renovacion(s, negocio)
                s.commit()
                return True
            _dejar_sin_permiso(s, negocio)
            s.commit()
            return False
        # El refresh token viejo ya se gastó: el par nuevo se guarda enseguida (y se reintenta si la base falla).
        refresh_gastado, cuenta = negocio.mp_refresh_token_cifrado, negocio.mp_user_id
        negocio.mp_access_token_cifrado = cifrado.cifrar(access)
        negocio.mp_refresh_token_cifrado = cifrado.cifrar(nuevo_refresh)
        negocio.mp_token_vence = momento + expira
        try:
            s.commit()
        except (PoolAgotado, DBAPIError):
            with suppress(DBAPIError):
                s.rollback()
            if not _guardar_renovacion(negocio_id, access, nuevo_refresh, momento + expira, user_id=cuenta,
                                       refresh_gastado=refresh_gastado):
                with reservas.errores_de_la_base(), sesion() as otra:
                    actual = otra.get(Negocio, negocio_id)
                    return actual is not None and mp_conectado(actual)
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


def _token_guardado(negocio_id: str) -> TokenDelNegocio:
    """El token que está guardado ahora, sin renovarlo. SinCobro si no hay."""
    with reservas.errores_de_la_base(), sesion() as s:
        negocio = s.get(Negocio, negocio_id)
    if negocio is None:
        raise SinCobro(SIN_COBRO)
    return _token(negocio)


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


def _anular_links_sin_usar(s, negocio_id: str, momento: datetime) -> None:
    """Los links de conexión de ese negocio que todavía no volvieron de Mercado Pago (abiertos o no) dejan de
    servir. También el que está volviendo: marcado como usado («error») mientras se canjea su code, fuera de la base.
    Así, desconectar o pedir un link nuevo en ese momento no queda pisado por la vuelta que termina después."""
    s.execute(update(ConexionMP).where(ConexionMP.negocio_id == negocio_id, ConexionMP.usado.is_(None))
              .values(usado=momento, resultado="reemplazada"))
    s.execute(update(ConexionMP).where(ConexionMP.negocio_id == negocio_id, ConexionMP.resultado == "error",
                                       ConexionMP.vence > momento).values(resultado="reemplazada"))


def link_de_conexion(negocio_id: object, *, ahora: datetime | None = None) -> LinkDeConexion:
    """Un link para que el dueño del negocio conecte SU Mercado Pago. Vence en una hora y sirve una sola vez.

    El state lleva un id al azar, el vencimiento y una firma que lo ata a este negocio: no se puede usar para conectar
    una cuenta a otro negocio ni inventarlo. Pedir un link nuevo anula el anterior que no se usó.
    """
    faltan = _faltan_para_conectar()
    if faltan:
        raise FaltaConfigurar("Para conectar Mercado Pago falta configurar: " + nombrar_faltantes(faltan) + ".")
    momento = ahora or _ahora()
    a = ajustes_mp()
    nonce = uuid.uuid4().hex
    vence = (momento + timedelta(minutes=MINUTOS_LINK_DE_CONEXION)).replace(microsecond=0)
    with reservas._transaccion() as s:
        negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
        if negocio is None:
            raise NoExiste(_NO_EXISTE_NEGOCIO)
        if not negocio.demo and solo_demo():
            raise SoloDemo(SOLO_DEMO)
        _anular_links_sin_usar(s, negocio.id, momento)
        s.add(ConexionMP(id=nonce, negocio_id=negocio.id, creado=momento, vence=vence, pkce=a.pkce))
        s.commit()
        negocio_id = negocio.id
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
_LINK_ANULADO = Vuelta(409, "No se conectó Mercado Pago",
                       "Mientras se conectaba, Aparecé anuló este link (se desconectó Mercado Pago o se pidió un link "
                       "nuevo), así que no se guardó nada. Si querés conectar, pedile a Aparecé un link nuevo.")
_SIN_CONFIRMAR = Vuelta(502, "No se pudo conectar", "Mercado Pago no confirmó la conexión. Pedile a Aparecé un link "
                                                    "nuevo y probá otra vez.")
_CUENTA_DE_APARECE = Vuelta(409, "Esa cuenta no se puede conectar",
                            "Entraste con la cuenta de Mercado Pago de Aparecé, y las señas se cobran en la cuenta del "
                            "negocio: no se conectó nada. Pedile a Aparecé un link nuevo y abrilo con la cuenta del "
                            "negocio (en una ventana de incógnito, así Mercado Pago te pide con qué cuenta entrar).")


_SOLO_DEMO = Vuelta(409, "No se conectó Mercado Pago",
                   "Aparecé todavía no conecta cuentas de negocios (está en prueba), así que no se guardó nada. Te "
                   "avisamos cuando se pueda.")


def _senas_con_link(s, negocio_id: str, *, vencen_despues_de: datetime,
                    creandose: datetime | None = None) -> tuple[int, datetime | None]:
    """Cuántas reservas del negocio tienen un link de seña y una retención que vence después de ese momento, y cuándo
    vence la última. No mira el estado del Pago ni el de la reserva: el link cobra en Mercado Pago hasta su hora
    límite aunque la seña ya esté paga (un segundo pago ahí es un pago_doble) o la reserva se haya cancelado
    (pago_sin_turno).

    creandose (la hora de ahora): cuentan también las retenidas que todavía no vencieron y no tienen ningún Pago. Su
    link se está creando en este momento, con el permiso que el pedido ya leyó.
    """
    con_link = exists().where(Pago.reserva_id == Reserva.id, Pago.link_pago.is_not(None))
    en_curso = and_(con_link, Reserva.vence > vencen_despues_de)
    if creandose is not None:
        sin_pago = ~exists().where(Pago.reserva_id == Reserva.id)
        # Con seña: una oferta sin seña de la lista de espera también es una retenida sin Pago, y nunca va a tener link.
        en_curso = or_(en_curso, and_(Reserva.estado == "retenida", Reserva.vence > creandose, Reserva.sena > 0,
                                      sin_pago))
    cuantas, ultima = s.execute(select(func.count(Reserva.id), func.max(Reserva.vence)).where(
        Reserva.negocio_id == negocio_id, en_curso)).one()
    return cuantas, ultima


def _no_se_conecta(s, negocio: Negocio, user_id: str, momento: datetime) -> Vuelta | None:
    """Por qué esa cuenta de Mercado Pago no se puede conectar a este negocio; None si se puede. Con el candado del
    negocio tomado.

    - Una cuenta de Aparecé: nunca (regla 1).
    - OTRA cuenta que la que el negocio ya tenía, mientras haya señas en curso: sus links cobran en la cuenta anterior,
      y con el permiso de la nueva esos pagos no se pueden consultar (ni confirmarían el turno ni se le avisaría al
      negocio). Cuenta todo link que todavía puede cobrar o cuyo aviso todavía puede llegar, esté paga o no su seña, y
      toda retenida que está creando el suyo (_senas_con_link). Se espera a que venza la última retención y
      MARGEN_PARA_CONSULTAR más. La misma cuenta se puede volver a conectar siempre.
    """
    if mp_api.es_cuenta_de_aparece(user_id):
        registro.error("Reservas: se quiso conectar una cuenta de Mercado Pago de Aparecé al negocio %s: no se guarda",
                       negocio.id)
        return _CUENTA_DE_APARECE
    if not negocio.mp_user_id or _mismo_usuario(user_id, negocio.mp_user_id):
        return None
    _cuantas, ultima = _senas_con_link(s, negocio.id, vencen_despues_de=momento - MARGEN_PARA_CONSULTAR,
                                       creandose=momento)
    if ultima is None:
        return None
    # Al minuto que sigue, para que «después de las 20:45» sea cierto aunque la retención venza a las 20:15:30.
    hasta = (ultima + MARGEN_PARA_CONSULTAR + timedelta(seconds=59, microseconds=999_999)).astimezone(
        ZONA_HORARIA).replace(second=0, microsecond=0)
    registro.warning("Reservas: no se conectó otra cuenta de Mercado Pago al negocio %s: tiene señas en curso en la "
                     "cuenta anterior", negocio.id)
    return Vuelta(409, "No se cambió la cuenta de Mercado Pago",
                  f"«{limpiar(negocio.nombre)}» tiene señas en curso en la cuenta de Mercado Pago que ya tenía "
                  "conectada: sus links de pago todavía pueden cobrar ahí, así que por ahora no se puede conectar otra "
                  f"cuenta: no se cambió nada. Probá de nuevo después de las {hasta:%H:%M} (hora de Argentina) del "
                  f"{hasta:%d/%m}, con un link nuevo que le pidas a Aparecé.")


def recibir_vuelta(*, code: str | None, state: str | None, error: str | None = None,
                   ahora: datetime | None = None) -> Vuelta:
    """El dueño del negocio vuelve de Mercado Pago. Valida el state (firma, vencimiento, un solo uso), canjea el code
    con PKCE y guarda los tokens cifrados y el user_id de su cuenta, salvo que esa cuenta no se pueda conectar
    (_no_se_conecta)."""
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
        if solo_demo() and not s.get(Negocio, conexion.negocio_id).demo:
            # El link se pidió con el interruptor abierto. No se canjea ni se marca: vuelve a andar si se abre en su hora.
            return _SOLO_DEMO
        # Un solo uso, decidido por la base: si dos vueltas llegan a la vez, una sola marca la fila.
        resultado = "rechazada" if error or not code else "error"
        marcadas = s.execute(update(ConexionMP).where(ConexionMP.id == nonce, ConexionMP.usado.is_(None),
                                                      ConexionMP.vence > momento)
                             .values(usado=momento, resultado=resultado)).rowcount
        s.commit()
        negocio_id, con_pkce = conexion.negocio_id, conexion.pkce
    if marcadas != 1:
        return _LINK_USADO
    if error or not code or len(code) > 512:
        return Vuelta(200, "No se conectó Mercado Pago", "No se dio el permiso en Mercado Pago, así que no se conectó "
                                                         "nada. Si fue sin querer, pedile a Aparecé un link nuevo.")

    a = ajustes_mp()
    try:
        datos = mp_api.canjear_code(client_id=a.client_id, client_secret=a.client_secret, code=code,
                                    redirect_uri=a.redirect_uri, de_prueba=a.tokens_de_prueba,
                                    code_verifier=cifrado.verificador_pkce(nonce) if con_pkce else None)
    except (ErrorMercadoPago, SinClave) as falla:
        registro.warning("Reservas: Mercado Pago no canjeó el code del negocio %s (%s)", negocio_id, falla)
        return _SIN_CONFIRMAR
    tokens = _tokens_de(datos)
    if tokens is None:
        registro.warning("Reservas: Mercado Pago canjeó el code del negocio %s con una respuesta incompleta", negocio_id)
        return _SIN_CONFIRMAR
    access, refresh, user_id, expira, scope = tokens
    try:
        with _candado_del_negocio(negocio_id) as s:
            negocio = s.scalars(select(Negocio).where(Negocio.id == negocio_id)
                                .execution_options(populate_existing=True)).one()
            # Mientras se canjeaba el code, el panel pudo desconectar o pedir un link nuevo (_anular_links_sin_usar,
            # con este mismo candado): entonces este link ya no vale y no se guarda nada.
            if s.scalar(select(ConexionMP.resultado).where(ConexionMP.id == nonce)
                        .execution_options(populate_existing=True)) != "error":
                return _LINK_ANULADO
            rechazo = _no_se_conecta(s, negocio, user_id, momento)
            if rechazo is not None:
                # No se guarda nada de esa cuenta: el negocio queda como estaba.
                s.execute(update(ConexionMP).where(ConexionMP.id == nonce, ConexionMP.resultado == "error")
                          .values(resultado="rechazada"))
                s.commit()
                return rechazo
            # Decide la base: link_de_conexion anula sin este candado, así que también puede llegar justo ahora.
            if s.execute(update(ConexionMP).where(ConexionMP.id == nonce, ConexionMP.resultado == "error")
                         .values(resultado="conectada")).rowcount != 1:
                s.rollback()
                return _LINK_ANULADO
            negocio.mp_access_token_cifrado = cifrado.cifrar(access)
            negocio.mp_refresh_token_cifrado = cifrado.cifrar(refresh)
            negocio.mp_user_id = user_id
            negocio.mp_token_vence = momento + expira
            # Los avisos de esta cuenta que llegaron sin permiso (desconectada, o con el permiso vencido) se cerraron
            # sin consultar el pago. La búsqueda periódica encuentra los pagos aprobados que faltan, pero no una
            # devolución ni un contracargo de un pago ya anotado: se vuelven a abrir y los procesa la tarea periódica.
            s.execute(update(EventoMP).where(
                EventoMP.mp_user_id == user_id, EventoMP.resultado == "sin_token",
                EventoMP.recibido > momento - timedelta(days=DIAS_PARA_REINTENTAR)).values(procesado=None, resultado=None))
            avisos.anotar(s, negocio.id, "mp_conectado")
            s.commit()
            nombre = limpiar(negocio.nombre)
    except ErrorDeConsulta:
        # El code ya se canjeó y el link ya se usó: no sirve recargar la página, hace falta un link nuevo.
        registro.warning("Reservas: no se pudo guardar la conexión de Mercado Pago del negocio %s", negocio_id)
        return Vuelta(503, "No se pudo conectar", "Mercado Pago dio el permiso, pero no pudimos guardarlo. Pedile a "
                                                  "Aparecé un link nuevo y probá otra vez en unos minutos.")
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
        raise NoExiste(_NO_EXISTE_NEGOCIO)
    faltan = faltan_para_cobrar()
    conectado = mp_conectado(negocio)
    vence = negocio.mp_token_vence.astimezone(ZONA_HORARIA) if negocio.mp_token_vence else None
    if negocio.demo and not cobra_con_demo_cobra(negocio):
        aviso = "Negocio de demostración: su seña es siempre simulada, aunque RESERVAS_DEMO_COBRA=1."
    elif negocio.demo and not ajustes_mp().demo_cobra:
        aviso = "Negocio de demostración: su seña es simulada (para cobrar de verdad, RESERVAS_DEMO_COBRA=1)."
    elif negocio.demo and not cobra_de_verdad(negocio, aunque_haya_vencido=True):
        # Con RESERVAS_DEMO_COBRA=1 el demo cobra cuando está conectado y configurado; mientras tanto, simulada.
        aviso = "Negocio de demostración: su seña sigue simulada (no hay link de pago) hasta que " + (
            "se configure " + nombrar_faltantes(faltan) if faltan else "conecte su Mercado Pago" if not conectado
            else "su permiso de Mercado Pago vuelva a andar") + "."
    elif not negocio.demo and solo_demo():
        aviso = "No toma señas: " + SOLO_DEMO
    elif faltan:
        aviso = "No toma señas: falta configurar " + nombrar_faltantes(faltan) + "."
    elif not conectado:
        aviso = "No toma señas: el negocio todavía no conectó su Mercado Pago."
    elif not permiso_legible(negocio):
        # Antes que el vencimiento: sin la clave de antes tampoco se puede renovar, y esta es la causa.
        aviso = ("No toma señas: su permiso de Mercado Pago no se puede leer con la RESERVAS_CLAVE_CIFRADO de ahora "
                 "(¿cambió?). Volvé a poner la de antes o pedile al negocio que vuelva a conectar.")
    elif permiso_vencido(negocio) and not negocio.mp_refresh_token_cifrado:
        # Mercado Pago ya no dejaba renovarlo (mp_reconectar): no hay nada que reintentar ni credenciales que revisar.
        aviso = ("No toma señas: Mercado Pago no dejó renovar el permiso y ya venció. El negocio tiene que volver a "
                 "conectar su Mercado Pago.")
    elif permiso_vencido(negocio):
        aviso = ("No toma señas: el permiso de Mercado Pago venció y no se pudo renovar (Mercado Pago no respondió o "
                 "rechazó las credenciales de la aplicación). Se reintenta solo cada pocos minutos; si sigue, revisá "
                 "MP_RESERVAS_CLIENT_ID y MP_RESERVAS_CLIENT_SECRET o pedile al negocio que vuelva a conectar.")
    elif not negocio.mp_refresh_token_cifrado and not alcanza_para_una_sena(negocio):
        aviso = ("No toma señas: Mercado Pago no dejó renovar el permiso y vence " +
                 (f"el {vence:%d/%m/%Y a las %H:%M}, " if vence else "") + "antes de que se pueda comprobar el pago "
                 "de una seña nueva. El negocio tiene que volver a conectar su Mercado Pago.")
    elif not negocio.mp_refresh_token_cifrado:
        # La fecha de corte, no la del vencimiento: deja de tomar señas nuevas una retención y 30 minutos antes.
        corte = corte_sin_renovacion(negocio)
        hasta = f" antes del {corte.astimezone(ZONA_HORARIA):%d/%m/%Y a las %H:%M}" if corte else ""
        aviso = ("Toma señas, pero Mercado Pago no dejó renovar el permiso: el negocio tiene que volver a conectar su "
                 f"Mercado Pago{hasta} o deja de tomar señas.")
    else:
        aviso = "Toma señas con su Mercado Pago."
    return EstadoDeCobro(
        negocio_id=negocio.id, conectado=conectado, toma_senas=toma_senas(negocio),
        mp_user_id=negocio.mp_user_id, token_vence=vence, faltan_variables=faltan, aviso=aviso)


def desconectar(negocio_id: object, *, ahora: datetime | None = None) -> EstadoDeCobro:
    """Borra los tokens del negocio: deja de tomar señas. Mercado Pago no tiene cómo revocar el permiso desde acá: el
    dueño lo quita desde su cuenta (Seguridad → Aplicaciones conectadas).

    No se frena aunque haya señas en curso (el panel tiene que poder cortar un permiso comprometido), pero los links
    que ya se entregaron siguen cobrando hasta su hora límite y, sin permiso, esos pagos no se pueden consultar: el
    aviso de la respuesta dice cuántos quedan abiertos y hasta cuándo."""
    momento = ahora or _ahora()
    if not es_id(negocio_id):
        raise NoExiste(_NO_EXISTE_NEGOCIO)
    with reservas.errores_de_la_base(), _candado_del_negocio(str(negocio_id)) as s:
        negocio = _negocio_al_dia(s, negocio_id)
        if negocio is None:
            raise NoExiste(_NO_EXISTE_NEGOCIO)
        # Los links que todavía pueden cobrar: dejan de hacerlo MARGEN_DEL_LINK antes de que venza la retención.
        abiertos, ultima = _senas_con_link(s, negocio.id, vencen_despues_de=momento + MARGEN_DEL_LINK)
        negocio.mp_access_token_cifrado = negocio.mp_refresh_token_cifrado = negocio.mp_token_vence = None
        _anular_links_sin_usar(s, negocio.id, momento)
        s.commit()
    estado = estado_de_cobro(negocio_id)
    if not abiertos:
        return estado
    registro.warning("Reservas: se desconectó Mercado Pago del negocio %s con %s señas con el link de pago abierto",
                     negocio_id, abiertos)
    # Al minuto que sigue, como en _no_se_conecta: que «hasta las 20:13» no se quede corto si vence a las 20:13:30.
    hasta = (ultima - MARGEN_DEL_LINK + timedelta(seconds=59, microseconds=999_999)).astimezone(
        ZONA_HORARIA).replace(second=0, microsecond=0)
    cuantas = ("quedó 1 seña con el link de pago abierto hasta" if abiertos == 1
               else f"quedaron {abiertos} señas con el link de pago abierto, la última hasta")
    return estado.model_copy(update={"aviso": (
        f"{estado.aviso} Ojo: {cuantas} las {hasta:%H:%M} (hora de Argentina) del {hasta:%d/%m}. Si alguien paga, la "
        "plata entra en la cuenta de Mercado Pago del negocio y Aparecé no la va a ver (el turno no se confirma y al "
        "negocio no le llega ningún aviso), salvo que se vuelva a conectar la misma cuenta: dentro de los "
        f"{DIAS_PARA_REINTENTAR} días si esa seña todavía no estaba paga, o dentro de la hora si ya lo estaba.")})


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
             ahora: datetime | None = None, codigo: object = None, via: object = None,
             politica_version: object = None) -> ReservaPublica:
    """Lo que hacen la tool reservar y POST /api/reservas/reservas.

    Sin seña: la reserva queda confirmada, como siempre. Con seña:
    - Si el negocio no toma señas: SinCobro y no se retiene el horario.
    - Si no: retiene el horario y devuelve el link de pago de la cuenta del negocio. El mismo pedido repetido devuelve
      la misma reserva con el mismo link (no crea otra preferencia).
    - Si Mercado Pago no puede crear el link: ErrorDePago y se suelta el horario.
    - El demo, si no cobra de verdad, retiene sin link (seña simulada).
    codigo: el código para ver y cancelar que generó la web (ver reservas.retener).
    via: de qué link vino, solo la web (ver reservas.retener). No cambia nada del cobro.
    politica_version: la versión de la política de cancelación que la persona tuvo delante (ver reservas.retener).
    """
    if codigo is not None:
        accesos.validar_para_registrar(codigo)  # antes de pedirle nada a Mercado Pago
    with reservas.errores_de_la_base():
        return _reservar(horario_id, nombre, telefono, email, canal=canal, momento=ahora or _ahora(), codigo=codigo,
                         via=via, politica_version=politica_version)


def _reservar(horario_id: object, nombre: object, telefono: object, email: object, *, canal: str,
              momento: datetime, codigo: object = None, via: object = None,
              politica_version: object = None) -> ReservaPublica:
    token, sin_cobro = None, None
    del_horario = _servicio_del_horario(horario_id)
    if del_horario is not None:
        servicio, negocio = del_horario
        if servicio.sena > 0 and servicio.activo and negocio.activo:
            if cobra_de_verdad(negocio, aunque_haya_vencido=True):
                try:
                    token = token_para_cobrar(negocio.id, ahora=momento)
                    _exigir_que_alcance_para_una_sena(negocio.id, momento)
                except SinCobro as error:
                    token, sin_cobro = None, error
            elif not negocio.demo:
                faltan = faltan_para_cobrar()
                if faltan and mp_conectado(negocio):
                    registro.warning("Reservas: el negocio %s no puede cobrar señas: falta %s", negocio.id,
                                     ", ".join(faltan))
                sin_cobro = SinCobro(SIN_COBRO)
    # Sin cobro no se retiene nada nuevo; pero si es el mismo pedido repetido, se devuelve la reserva que ya existe.
    publica = reservas.retener(horario_id, nombre, telefono, email, canal=canal, ahora=momento, no_retener=sin_cobro,
                               codigo=codigo, via=via, politica_version=politica_version)
    if token is None or publica.estado != "retenida":
        return publica
    return _con_link(publica, token, momento)


_YA_NO_DA_EL_TIEMPO = ("Ya no da el tiempo para pagar la seña de este turno: el plazo para tomarlo está por vencer. Si "
                       "sigue libre después, se puede reservar como cualquier otro.")


def tomar_oferta(reserva_id: object, codigo: object, telefono: object = None, *,
                 ahora: datetime | None = None) -> ReservaPublica:
    """Lo que hace POST /api/reservas/reservas/{id}/oferta: la persona de la lista de espera toma, con el código del
    mail, el turno que se le guardó (espera.py).

    Sin seña: queda confirmada por reservas.retener, el camino de cualquier reserva sin seña. Con seña: el horario ya
    está retenido; acá se crea el link de pago en la cuenta del negocio (la misma preferencia que en reservar) y lo
    único que confirma es el pago verificado. Pedirlo de nuevo devuelve el mismo link. El demo, si no cobra de verdad,
    queda retenido sin link (seña simulada). Si Mercado Pago no puede crear el link, ErrorDePago y la oferta sigue
    hasta que vence; si el negocio dejó de cobrar, SinCobro.
    """
    momento = ahora or _ahora()
    with reservas.errores_de_la_base():
        publica = reservas.tomar_oferta(reserva_id, codigo, telefono, ahora=momento)
        if not (publica.oferta and publica.estado == "retenida" and publica.falta_pagar_sena) or publica.link_pago:
            return publica
        with sesion() as s:
            negocio = s.get(Negocio, publica.negocio.id)
        if not cobra_de_verdad(negocio, aunque_haya_vencido=True):
            if negocio.demo:
                return publica  # seña simulada: no hay link
            raise SinCobro(SIN_COBRO)
        if reservas.link_guardado(publica.reserva_id):  # ya lo tenía (y dejó de cobrar, o el negocio dejó de tomar señas)
            return publica
        if publica.vence - reservas.MARGEN_DEL_LINK - momento < timedelta(minutes=1):
            raise reservas.TransicionInvalida(_YA_NO_DA_EL_TIEMPO)
        token = token_para_cobrar(negocio.id, ahora=momento)
        with sesion() as s:
            al_dia = s.get(Negocio, negocio.id)
        if not puede_consultar_pagos(al_dia, ahora=momento, hasta=publica.vence + MARGEN_PARA_CONSULTAR):
            raise SinCobro(SIN_COBRO)  # el link cobraría y el pago no se podría comprobar
        return _con_link(publica, token, momento)


def _exigir_que_alcance_para_una_sena(negocio_id: str, momento: datetime) -> None:
    """SinCobro si el permiso (ya renovado, si hacía falta) vence antes de que se pueda comprobar el pago de una seña
    que se toma ahora y no hay con qué renovarlo: el link cobraría y el pago no se podría consultar."""
    with sesion() as s:
        negocio = s.get(Negocio, negocio_id)
    if negocio is None or not alcanza_para_una_sena(negocio, ahora=momento):
        registro.warning("Reservas: el negocio %s no puede renovar su permiso de Mercado Pago y vence antes de que se "
                         "pueda comprobar una seña nueva: no toma señas", negocio_id)
        raise SinCobro(SIN_COBRO)


def _cuerpo_de_preferencia(reserva: Reserva, servicio: Servicio, negocio: Negocio, momento: datetime) -> dict:
    hasta = (reserva.vence - MARGEN_DEL_LINK).astimezone(ZONA_HORARIA)
    desde = (momento - timedelta(minutes=5)).astimezone(ZONA_HORARIA)
    titulo = limpiar(f"Seña: {limpiar(reserva.nombre_del(servicio))} en {limpiar(negocio.nombre)}", 250)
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
    } | _campos_de_vuelta(reserva)


def vuelta_de_la_web(reserva_id: str) -> str | None:
    """Adonde vuelve la persona después de pagar en Mercado Pago: la pantalla del turno de la web de Aparecé
    (/turnos/?r=<reserva>), que consulta el estado a la API y nunca confirma por lo que diga la dirección.

    Solo con RESERVAS_WEB_URL en https y un host público: Mercado Pago descarta las http (y con auto_return y sin
    success responde 400), y su guía pide no usar localhost. Si no, None: la persona vuelve con «atrás» o desde el
    mail."""
    base = mensajes.web_url()
    if base is None:
        return None
    host = urlsplit(base).hostname or ""
    if not base.startswith("https://") or "." not in host or host.endswith(".local") or _es_ip(host):
        return None
    return f"{base}/turnos/?r={reserva_id}"


def _es_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _campos_de_vuelta(reserva: Reserva) -> dict:
    """back_urls y auto_return, solo para lo que se reservó desde la web (a un agente no lo devuelve nadie)."""
    # Una oferta de la lista de espera se paga siempre desde la web (el link del mail), venga de donde venga la espera.
    url = vuelta_de_la_web(reserva.id) if reserva.origen == "web" or reserva.espera_id is not None else None
    if url is None:
        return {}
    # auto_return: Mercado Pago vuelve solo cuando el pago se aprueba (según su doc, con tarjeta de crédito; con otros
    # medios muestra el botón «Volver al sitio»).
    return {"back_urls": {"success": url, "pending": url, "failure": url}, "auto_return": "approved"}


def _fecha_mp(momento: datetime) -> str:
    """2026-12-17T18:30:00.000-03:00 (el formato de los ejemplos de la doc)."""
    return momento.strftime("%Y-%m-%dT%H:%M:%S.") + f"{momento.microsecond // 1000:03d}" + \
        momento.strftime("%z")[:3] + ":" + momento.strftime("%z")[3:]


def _link_valido(preferencia: dict, token: TokenDelNegocio) -> tuple[str, str] | None:
    """(id, init_point) si la preferencia dice que cobra la cuenta del negocio, sin comisión para la aplicación, y el
    link es de Mercado Pago. Si no, None."""
    pref_id, link = preferencia.get("id"), preferencia.get("init_point")
    if not (isinstance(pref_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", pref_id)):
        return None
    if not (isinstance(link, str) and len(link) <= 2000
            and re.fullmatch(r"https://(?:[a-z0-9-]+\.)*mercadopago\.com(?:\.ar)?/[^\s]*", link)):
        return None
    if not _mismo_usuario(preferencia.get("collector_id"), token.mp_user_id):
        # La plata iría a otra cuenta, o no se sabe a cuál: nunca se entrega ese link (regla 1). La doc incluye
        # collector_id en la respuesta de crear la preferencia.
        registro.error("Reservas: la preferencia de una seña del negocio %s volvió con otro cobrador o sin cobrador",
                       token.negocio_id)
        return None
    if not _sin_comision(preferencia.get("marketplace_fee")):
        # La aplicación (Aparecé) se quedaría con una parte de la seña: nunca se entrega ese link (regla 1). Pasa
        # también si se creó sin el campo (ver _crear_preferencia) y el valor por defecto no fue 0.
        registro.error("Reservas: la preferencia de una seña del negocio %s volvió con una comisión para la aplicación "
                       "(marketplace_fee distinto de 0): no se entrega el link", token.negocio_id)
        return None
    return pref_id, link


def _sin_comision(valor: object) -> bool:
    """¿El marketplace_fee de la preferencia es 0? Vale que no venga, y 0 como número o como texto."""
    if valor is None:
        return True
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        return False
    try:
        return Decimal(str(valor).strip()) == 0
    except InvalidOperation:
        return False


def _crear_preferencia(token: TokenDelNegocio, cuerpo: dict, momento: datetime) -> dict:
    """Crea la preferencia con el token del negocio. Si Mercado Pago rechaza un campo que no hace falta, se crea sin él:

    - marketplace_fee: la doc dice que «solo se puede enviar si también se ha definido un marketplace válido» y no
      aclara si con el token de un vendedor alcanza. Su valor por defecto es 0: Aparecé tampoco se queda con nada.
    - back_urls y auto_return (la vuelta a la web): una RESERVAS_WEB_URL que Mercado Pago no acepta no puede dejar a
      la web sin señas. Sin ellas, la persona vuelve con «atrás» o desde el mail.
    """
    for _ in range(3):
        try:
            return _con_token(token, lambda t, c=cuerpo: mp_api.crear_preferencia(t, c), ahora=momento)
        except ErrorMercadoPago as error:
            if error.estado != 400:
                raise
            if "back_urls" in cuerpo and ("back_url" in error.codigo or "auto_return" in error.codigo):
                registro.warning("Reservas: Mercado Pago rechazó la vuelta a la web (%s): revisá RESERVAS_WEB_URL; se "
                                 "crea sin ella", error.codigo)
                cuerpo = {clave: valor for clave, valor in cuerpo.items() if clave not in ("back_urls", "auto_return")}
            elif "marketplace" in error.codigo and cuerpo.get("marketplace_fee") == 0:
                registro.warning("Reservas: Mercado Pago rechazó marketplace_fee 0 para el negocio %s; se crea sin el "
                                 "campo (vale 0 por defecto)", token.negocio_id)
                cuerpo = {clave: valor for clave, valor in cuerpo.items() if clave != "marketplace_fee"}
            else:
                raise
    raise ErrorMercadoPago(400, "preferencia_rechazada")


def _mismo_usuario(valor: object, mp_user_id: str | None) -> bool:
    """¿Es esa cuenta de Mercado Pago? La doc da collector_id como número o como texto: se comparan los números."""
    if isinstance(valor, bool) or not mp_user_id or not isinstance(valor, (int, str)):
        return False
    texto = str(valor).strip()
    return texto.isascii() and texto.isdigit() and int(texto) == int(mp_user_id)


def _sigue_en_la_cuenta(token: TokenDelNegocio) -> bool:
    """¿El negocio sigue conectado a la cuenta de Mercado Pago del permiso con el que se creó la preferencia?

    Se mira con el candado del negocio, el mismo que toma la vuelta del OAuth (recibir_vuelta): una vuelta que está
    guardando otra cuenta termina antes de que se lea, y una que llega después ya encuentra la reserva retenida y no
    cambia nada (_no_se_conecta cuenta las retenidas sin Pago). El candado se suelta antes de guardar el link: nunca
    se tiene junto con la fila de una reserva, así que no hay orden de bloqueos que cuidar.
    """
    with _candado_del_negocio(token.negocio_id) as s:
        negocio = _negocio_al_dia(s, token.negocio_id)
        return negocio is not None and _mismo_usuario(negocio.mp_user_id, token.mp_user_id)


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
        if not _sigue_en_la_cuenta(token):
            # El permiso se leyó antes de retener, y en el medio el negocio pasó a otra cuenta: la preferencia cobra en
            # la anterior, cuyos pagos ya no se pueden consultar. Como una preferencia inválida: no se entrega.
            raise ErrorMercadoPago(200, "cuenta_cambiada")
    except (ErrorMercadoPago, SinCobro) as error:
        registro.warning("Reservas: no se entrega un link de pago para la reserva %s (%s)", reserva_id, error)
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
    cambia nada: registrar_pago reconoce un pago ya anotado.

    Corre en segundo plano y en la tarea periódica: nunca levanta. Si algo falla, el aviso queda sin procesar y lo
    reintenta la tarea periódica; al log va solo el tipo de error (su texto podría traer datos de la consulta).
    """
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
    except Exception as error:  # noqa: BLE001
        registro.error("Reservas: falló el aviso %s (%s); lo reintenta la tarea periódica", evento_id,
                       type(error).__name__)
        return None


def _ver_pago(token: TokenDelNegocio, pago_id: str, momento: datetime, *, usado: list | None = None) -> dict | None:
    """El pago consultado con el token del negocio. None si Mercado Pago no lo encuentra con ese token. En `usado[0]`
    queda el token con el que se consultó (el renovado, si Mercado Pago rechazó el que se pasó)."""
    try:
        return _con_token(token, _anotando(usado, lambda t: mp_api.ver_pago(t, pago_id)), ahora=momento)
    except ErrorMercadoPago as error:
        if error.pasajero:
            raise _Reintentar() from None
        return None


def _anotando(usado: list | None, pedido):
    """El pedido, anotando en usado[0] el token con el que se hace (para seguir con el renovado)."""
    def pedir(token: TokenDelNegocio):
        if usado is not None:
            usado[0] = token
        return pedido(token)
    return pedir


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
    if estado in ("refunded", "charged_back") and str(pago.get("id")) == pago_id and \
            reservas.anotar_devolucion(reserva.id, pago_id, ahora=momento):
        return "devuelto"  # un pago ya anotado que el negocio devolvió (o un contracargo)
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
    """Un aviso por pago: con la fila de la reserva tomada, así dos procesos con el mismo pago no avisan dos veces."""
    with reservas._transaccion() as s:
        if reservas._tomar(s, reserva.id) is None:
            return
        if s.scalar(select(Aviso.id).where(Aviso.tipo == tipo, Aviso.mp_payment_id == pago_id)) is None:
            avisos.anotar(s, reserva.negocio_id, tipo, reserva_id=reserva.id, mp_payment_id=pago_id)
            s.commit()


# --- Tarea periódica ---


# Hasta cuánto después de que vence la retención se buscan en cada vuelta los pagos de una reserva, en cualquier estado
# (para encontrar también un segundo pago). El link deja de cobrar 2 minutos antes de que venza (y con binary_mode un
# pago se aprueba o se rechaza en el momento), así que un pago de ese link ya existe: este margen es para el aviso que no
# llegó o no se pudo procesar. Las que siguen esperando su seña se buscan después también, hasta DIAS_PARA_REINTENTAR.
BUSCAR_HASTA = timedelta(minutes=60)
# Cuántas reservas se miran por vuelta, como mucho; si hay más, van por turnos. CUPO_VIEJAS de esos lugares son para las
# viejas que siguen esperando su seña (si las hay), para que las recientes no las tapen.
TOPE_POR_VUELTA = 50
CUPO_VIEJAS = 10


# Cuándo terminó bien la última búsqueda de pagos de la tarea periódica, en este proceso (lo muestra /salud).
_ultima_busqueda: datetime | None = None


def ultima_busqueda_de_pagos() -> datetime | None:
    return _ultima_busqueda


def tarea_periodica(*, ahora: datetime | None = None) -> dict[str, int]:
    """Cada tanto (la arranca el ciclo de la app): renueva los tokens que vencen pronto, reintenta los avisos que
    quedaron sin procesar y busca en Mercado Pago los pagos cuyo aviso no llegó.

    Cada parte corre aunque otra falle. Cada aviso y cada reserva se decide con la hora del momento en que se procesa
    (una vuelta con Mercado Pago lento puede durar minutos), salvo que se pase ahora (los tests).
    """
    reloj = (lambda: ahora) if ahora is not None else _ahora
    hecho = {}
    # «cortes» va después de «renovados»: si el permiso ya venció, renovados avisa mp_sin_cobro y el corte no se repite.
    for nombre, parte in (("renovados", _renovar_los_que_vencen), ("cortes", _avisar_cortes),
                          ("avisos", _reintentar_avisos), ("conciliados", _conciliar)):
        try:
            hecho[nombre] = parte(reloj)
            if nombre == "conciliados":
                global _ultima_busqueda
                _ultima_busqueda = reloj()
        except Exception as error:  # noqa: BLE001  la vuelta sigue con la parte que viene
            registro.warning("Reservas: falló la parte «%s» de la tarea periódica (%s)", nombre, type(error).__name__)
            hecho[nombre] = 0
    return hecho


def _renovar_los_que_vencen(reloj) -> int:
    """Renueva los que vencen pronto, y deja sin cobro a los que vencieron sin poder renovar (mp_reconectar)."""
    momento = reloj()
    with reservas.errores_de_la_base(), sesion() as s:
        ids = s.scalars(select(Negocio.id).where(
            Negocio.mp_access_token_cifrado.is_not(None),
            or_(and_(Negocio.mp_refresh_token_cifrado.is_not(None), Negocio.mp_token_vence < momento + RENOVAR_ANTES),
                and_(Negocio.mp_refresh_token_cifrado.is_(None), Negocio.mp_token_vence <= momento)))).all()
    renovados = 0
    for negocio_id in ids:
        try:
            renovados += renovar_token(negocio_id, ahora=reloj())
        except Exception as error:  # noqa: BLE001  sigue con el próximo negocio
            registro.warning("Reservas: no se renovó el token del negocio %s (%s)", negocio_id, type(error).__name__)
    return renovados


def _avisar_cortes(reloj) -> int:
    """Avisa al negocio cuando llega su fecha de corte: Mercado Pago no dejó renovar el permiso (mp_reconectar) y desde
    ahora no le alcanza para una seña nueva (catalogo.corte_sin_renovacion), así que deja de tomar señas aunque el
    permiso todavía no venció. Un aviso por corte: no se repite si ya hay un mp_corte después del último
    mp_reconectar o mp_conectado de ese negocio. Se mira con el candado del negocio (dos procesos no lo anotan dos
    veces)."""
    momento = reloj()
    with reservas.errores_de_la_base(), sesion() as s:
        ids = s.scalars(select(Negocio.id).where(
            Negocio.mp_access_token_cifrado.is_not(None), Negocio.mp_refresh_token_cifrado.is_(None),
            Negocio.mp_token_vence > momento)).all()
    avisados = 0
    for negocio_id in ids:
        try:
            with reservas.errores_de_la_base(), _candado_del_negocio(negocio_id) as s:
                negocio = _negocio_al_dia(s, negocio_id)
                momento = reloj()
                if (negocio is None or not mp_conectado(negocio) or negocio.mp_refresh_token_cifrado
                        or negocio.mp_token_vence is None or negocio.mp_token_vence <= momento):
                    continue
                corte = corte_sin_renovacion(negocio)
                if corte is None or corte > momento:
                    continue
                desde = s.scalar(select(func.max(Aviso.creado)).where(
                    Aviso.negocio_id == negocio_id, Aviso.tipo.in_(("mp_reconectar", "mp_conectado"))))
                consulta = select(Aviso.id).where(Aviso.negocio_id == negocio_id, Aviso.tipo == "mp_corte")
                if desde is not None:
                    consulta = consulta.where(Aviso.creado > desde)
                if s.scalar(consulta.limit(1)) is not None:
                    continue
                avisos.anotar(s, negocio_id, "mp_corte", ahora=momento)
                s.commit()
                avisados += 1
        except Exception as error:  # noqa: BLE001  sigue con el próximo negocio
            registro.warning("Reservas: no se pudo avisar el corte del negocio %s (%s)", negocio_id,
                             type(error).__name__)
    return avisados


def _reintentar_avisos(reloj) -> int:
    """Los avisos guardados que quedaron sin procesar. Los del último minuto no: los está procesando la ruta."""
    momento = reloj()
    with reservas.errores_de_la_base(), sesion() as s:
        ids = s.scalars(select(EventoMP.id).where(
            EventoMP.procesado.is_(None), EventoMP.recibido > momento - timedelta(days=DIAS_PARA_REINTENTAR),
            EventoMP.recibido <= momento - timedelta(minutes=1))
            .order_by(EventoMP.recibido).limit(100)).all()
    return sum(1 for evento_id in ids if procesar_evento(evento_id, ahora=reloj()) is not None)


def _conciliar(reloj) -> int:
    """Busca en Mercado Pago, con el token de cada negocio, los pagos cuyo aviso no llegó (también los de cuentas de
    prueba, que no avisan).

    - Recientes: las reservas con link que vencieron hace menos de BUSCAR_HASTA, en cualquier estado. Así se encuentra
      también el pago de una reserva cancelada o vencida (pago_sin_turno) y un segundo pago (pago_doble). Primero las
      que esperan su seña, de la más nueva a la más vieja.
    - Viejas: las que siguen esperando su seña hasta DIAS_PARA_REINTENTAR después de vencer (la tarea pudo no correr:
      el servicio dormido, la base o Mercado Pago caídos). Tienen al menos CUPO_VIEJAS lugares por vuelta.
    Si hay más de TOPE_POR_VUELTA, se miran por turnos (_por_turnos): ninguna queda sin mirar.
    """
    momento = reloj()
    con_link = exists().where(Pago.reserva_id == Reserva.id, Pago.mp_preference_id.is_not(None))
    con_pago = exists().where(Pago.reserva_id == Reserva.id, Pago.mp_payment_id.is_not(None))
    with reservas.errores_de_la_base(), sesion() as s:
        recientes = s.execute(
            select(Reserva.id, Reserva.negocio_id).where(con_link, Reserva.vence > momento - BUSCAR_HASTA)
            .order_by(case((con_pago, 1), else_=0), Reserva.vence.desc(), Reserva.id)).all()
        viejas = s.execute(
            select(Reserva.id, Reserva.negocio_id).where(
                con_link, ~con_pago, Reserva.vence <= momento - BUSCAR_HASTA,
                Reserva.vence > momento - timedelta(days=DIAS_PARA_REINTENTAR))
            .order_by(Reserva.vence.desc(), Reserva.id)).all()
    vuelta = next(_VUELTAS)
    elegidas = _por_turnos(recientes, TOPE_POR_VUELTA - min(len(viejas), CUPO_VIEJAS), vuelta)
    elegidas += _por_turnos(viejas, TOPE_POR_VUELTA - len(elegidas), vuelta)
    if len(recientes) + len(viejas) > len(elegidas):
        registro.warning("Reservas: hay %s reservas para buscar pagos y se miran hasta %s por vuelta: las demás van "
                         "por turnos", len(recientes) + len(viejas), TOPE_POR_VUELTA)
    # Una renovación por negocio en cada vuelta, como mucho: la primera vez se pide el token con token_para_cobrar
    # (que renueva si hace falta) y las siguientes se lee el guardado. Un negocio sin token no se reintenta.
    pedidos: set[str] = set()
    sin_token: set[str] = set()
    hechos = 0
    for reserva_id, negocio_id in elegidas:
        if negocio_id in sin_token:
            continue
        try:
            try:
                token = (_token_guardado(negocio_id) if negocio_id in pedidos
                         else token_para_cobrar(negocio_id, ahora=reloj()))
            except (ErrorMercadoPago, SinCobro):  # no hay token, o venció y no se pudo renovar
                sin_token.add(negocio_id)
                continue
            pedidos.add(negocio_id)
            anotados, sin_permiso = _buscar_pagos_de(reserva_id, token, reloj)
            hechos += anotados
            if sin_permiso:  # Mercado Pago rechazó el token y no se pudo renovar
                sin_token.add(negocio_id)
        except Exception as error:  # noqa: BLE001  la base ocupada, por ejemplo: sigue con la próxima reserva
            registro.warning("Reservas: no se buscaron los pagos de la reserva %s (%s)", reserva_id,
                             type(error).__name__)
    return hechos


def _contador_de_vueltas(azar: random.Random | None = None) -> itertools.count:
    """Cuenta las vueltas de la búsqueda en este proceso, para los turnos. No sale de la hora: si una vuelta tarda, la
    siguiente arranca más tarde y con la hora se saltearían turnos (y algunas reservas no se mirarían nunca). Arranca en
    un número al azar: el proceso se reinicia (Render gratis se duerme, un deploy) y, si arrancara siempre en 0, con
    reinicios seguidos se mirarían siempre las mismas."""
    return itertools.count((azar or random).randrange(1 << 30))


_VUELTAS = _contador_de_vueltas()


def _por_turnos(lista: list, cupo: int, vuelta: int) -> list:
    """Hasta `cupo` de la lista: la mitad, siempre las primeras (las que más importan); la otra mitad, por turnos
    entre las demás, según el número de vuelta. Como cada vuelta sigue donde terminó la anterior, con más de las que
    entran todas se miran cada tanto (si la lista cambia entre vueltas, puede tardar una vuelta más)."""
    if cupo <= 0:
        return []
    if len(lista) <= cupo:
        return list(lista)
    fijas = cupo // 2
    resto, lugares = lista[fijas:], cupo - fijas
    inicio = (vuelta * lugares) % len(resto)
    return list(lista[:fijas]) + list((resto + resto)[inicio:inicio + lugares])


def _buscar_pagos_de(reserva_id: str, token: TokenDelNegocio, reloj) -> tuple[int, bool]:
    """Anota los pagos aprobados de una reserva que todavía no están anotados. Devuelve cuántos anotó y si Mercado Pago
    rechazó el token y no se pudo renovar (quien llama saltea al negocio en esa vuelta)."""
    usado = [token]  # si Mercado Pago rechaza el token y se renueva, se sigue con el renovado (una renovación)
    try:
        encontrados = _con_token(token, _anotando(usado, lambda t: mp_api.buscar_pagos(t, reserva_id)),
                                 ahora=reloj())
    except SinCobro:
        return 0, True
    except ErrorMercadoPago as error:
        # Un 401 acá es con el token recién renovado (_con_token ya renovó y reintentó): Mercado Pago lo sigue
        # rechazando, así que se saltea al negocio y no se renueva otra vez por cada reserva. Lo demás (Mercado Pago
        # caído) se intenta en la vuelta que viene.
        return 0, error.estado == 401
    with reservas.errores_de_la_base(), sesion() as s:
        anotados = set(s.scalars(select(Pago.mp_payment_id).where(Pago.reserva_id == reserva_id,
                                                                  Pago.mp_payment_id.is_not(None))))
    hechos = 0
    for encontrado in encontrados:
        pago_id = _codigo(encontrado.get("id"), 20, r"[0-9]+")
        if pago_id is None or pago_id in anotados or encontrado.get("status") != "approved":
            continue
        try:
            momento = reloj()
            pago = _ver_pago(usado[0], pago_id, momento, usado=usado)  # el pago entero, por su id (como con un aviso)
            if pago is not None and _aplicar_pago(pago_id, pago, usado[0], momento) in (
                    "confirmada", "pago_sin_turno", "pago_doble"):
                hechos += 1
        except SinCobro:
            return hechos, True  # con los que ya se anotaron; quien llama saltea al negocio
        except (_Reintentar, ErrorDeConsulta) as error:  # la base ocupada, Mercado Pago sin responder
            registro.warning("Reservas: no se anotó el pago %s de la reserva %s (%s): se reintenta en la vuelta que "
                             "viene", pago_id, reserva_id, type(error).__name__)
    return hechos, False
