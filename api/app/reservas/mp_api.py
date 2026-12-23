"""Cliente mínimo de la API de Mercado Pago para las señas, por HTTP con httpx. No toca la base.

Todo lo que cobra usa el token DEL NEGOCIO (regla 1): las funciones que cobran o consultan pagos piden un
TokenDelNegocio, que solo arma pagos/mercadopago.py con lo que el negocio autorizó por OAuth. Las credenciales de la aplicación
de Aparecé (client_id y client_secret) sirven solo para el OAuth.

Nunca se escribe en un error ni en un log un token, una clave ni el cuerpo de una respuesta (regla 8): un error lleva
solo el código HTTP y el código de error de Mercado Pago.

Docs:
- OAuth: https://www.mercadopago.com.ar/developers/es/docs/security/oauth/creation
- Preferencia: https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-preferences/create-preference/post
- Pago: https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-preferences/get-payment/get
- Buscar pagos: https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-preferences/search-payments/get
- Avisos: https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/payment-notifications
"""

import hashlib
import hmac
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

from .pagos.base import ErrorDelProveedor

BASE = "https://api.mercadopago.com"
# La guía de OAuth y casi todos los SDKs oficiales usan .com; la guía de Split de Argentina usa .com.ar. Si Mercado
# Pago rechazara uno, MP_RESERVAS_AUTORIZACION permite usar el otro sin cambiar el código.
AUTORIZACION = "https://auth.mercadopago.com/authorization"
AUTORIZACIONES_VALIDAS = (AUTORIZACION, "https://auth.mercadopago.com.ar/authorization")

# Los tests reemplazan esto por un httpx.MockTransport: nunca se llama a Mercado Pago de verdad en las pruebas.
transporte: httpx.BaseTransport | None = None
# Menos que los 22 segundos que Mercado Pago espera la respuesta de un aviso, y corto para quien está reservando.
_ESPERA = httpx.Timeout(10.0)
_CODIGO = re.compile(r"[a-z0-9_.-]{1,40}")


class ErrorMercadoPago(ErrorDelProveedor):
    """Mercado Pago no respondió o respondió con error. Solo el código HTTP y el código de error, nunca el cuerpo."""

    def __init__(self, estado: int | None, codigo: str = "") -> None:
        self.estado = estado  # None: no hubo respuesta (red, tiempo agotado)
        self.codigo = codigo
        texto = f"Mercado Pago respondió {estado}" if estado else "No se pudo hablar con Mercado Pago"
        super().__init__(f"{texto} ({codigo})" if codigo else texto)

    @property
    def pasajero(self) -> bool:
        """¿Conviene reintentar más tarde? Sin respuesta, 429 o un error de Mercado Pago (5xx)."""
        return self.estado is None or self.estado == 429 or self.estado >= 500

    @property
    def rechazo_el_permiso(self) -> bool:
        return self.estado == 401

    @property
    def no_deja_renovar(self) -> bool:
        """El refresh token ya no sirve (se usó, venció o el negocio quitó el permiso): hay que volver a conectar."""
        return self.estado == 400 and self.codigo in ("invalid_grant", "expired_grant")


@dataclass
class TokenDelNegocio:
    """El access token de un negocio, descifrado. Lo arma solo pagos/mercadopago.py, que lo cambia por el renovado si
    Mercado Pago lo rechaza en medio de una búsqueda. El valor no sale en el repr ni en un log."""
    negocio_id: str
    mp_user_id: str
    valor: str = field(repr=False)


# Las credenciales de Aparecé que nunca pueden cobrar una seña: la de cobros (MP_ACCESS_TOKEN) y la clave de la
# aplicación de reservas. Se miran en cada cobro como última barrera (regla 1).
_CREDENCIALES_DE_APARECE = ("MP_ACCESS_TOKEN", "MP_RESERVAS_CLIENT_SECRET", "MP_RESERVAS_WEBHOOK_SECRET",
                            "MP_WEBHOOK_SECRETO")
# Los tokens de producción de Mercado Pago terminan en «-<user_id de la cuenta>».
_CUENTA_DEL_TOKEN = re.compile(r"-([1-9][0-9]{0,19})$")


class CredencialDeAparece(PermissionError):
    """Se quiso cobrar o consultar una seña con una credencial de Aparecé, o en una cuenta de Mercado Pago de Aparecé.
    Nunca pasa a Mercado Pago."""


def cuentas_de_aparece() -> frozenset[str]:
    """Los user_id de las cuentas de Mercado Pago de Aparecé, donde nunca se cobra una seña (regla 1): la del token de
    cobros (el final de MP_ACCESS_TOKEN) y las de MP_RESERVAS_CUENTAS_DE_APARECE (ids separados por coma: la cuenta
    dueña de la aplicación de reservas si es otra, o la de cobros si su token no termina en el user_id). Se lee del
    entorno, sin llamar a Mercado Pago."""
    cuentas = set()
    del_token = _CUENTA_DEL_TOKEN.search((os.getenv("MP_ACCESS_TOKEN") or "").strip())
    if del_token:
        cuentas.add(del_token.group(1))
    for cuenta in (os.getenv("MP_RESERVAS_CUENTAS_DE_APARECE") or "").split(","):
        cuenta = cuenta.strip()
        if cuenta.isascii() and cuenta.isdigit():
            cuentas.add(str(int(cuenta)))
    return frozenset(cuentas)


def es_cuenta_de_aparece(mp_user_id: object) -> bool:
    cuenta = str(mp_user_id or "").strip()
    return cuenta.isascii() and cuenta.isdigit() and str(int(cuenta)) in cuentas_de_aparece()


def _del_negocio(token: object) -> TokenDelNegocio:
    if not isinstance(token, TokenDelNegocio) or not token.valor:
        raise TypeError("Las señas se cobran solo con el token del negocio (regla 1).")
    for variable in _CREDENCIALES_DE_APARECE:
        propia = (os.getenv(variable) or "").strip()
        if propia and hmac.compare_digest(propia.encode(), token.valor.encode()):
            raise CredencialDeAparece("Ese token es una credencial de Aparecé: las señas se cobran solo con el token "
                                      "del negocio (regla 1).")
    if es_cuenta_de_aparece(token.mp_user_id):
        # Otro token, la misma cuenta: un permiso de OAuth que alguien dio con la cuenta de Aparecé.
        raise CredencialDeAparece("Ese token es de una cuenta de Mercado Pago de Aparecé: las señas se cobran solo en "
                                  "la cuenta del negocio (regla 1).")
    return token


def _codigo_de_error(respuesta: httpx.Response) -> str:
    """El código de error de Mercado Pago («invalid_grant», «not_found»…) si tiene forma de código; si no, nada.

    /oauth/token lo manda en «errorKey» (con «message» y «status»); otras rutas, en «error». Se guarda solo si tiene
    forma de código: un texto libre podría traer datos.
    """
    try:
        datos = respuesta.json()
    except ValueError:
        return ""
    if not isinstance(datos, dict):
        return ""
    for campo in ("errorKey", "error", "message"):
        codigo = str(datos.get(campo) or "").strip().lower()
        if _CODIGO.fullmatch(codigo):
            return codigo
    return ""


def _pedir(metodo: str, ruta: str, *, token: str | None = None, **kwargs) -> dict:
    encabezados = {"Accept": "application/json"}  # httpx suma Content-Type: application/json con json=
    if token:
        encabezados["Authorization"] = f"Bearer {token}"
    try:
        with httpx.Client(base_url=BASE, timeout=_ESPERA, transport=transporte, follow_redirects=False) as cliente:
            respuesta = cliente.request(metodo, ruta, headers=encabezados, **kwargs)
    except httpx.HTTPError:
        # Sin encadenar: el error de httpx trae el pedido, y el pedido lleva el token en un encabezado.
        raise ErrorMercadoPago(None, "red") from None
    if respuesta.status_code >= 400:
        raise ErrorMercadoPago(respuesta.status_code, _codigo_de_error(respuesta))
    try:
        datos = respuesta.json()
    except ValueError:
        raise ErrorMercadoPago(respuesta.status_code, "respuesta_invalida") from None
    if not isinstance(datos, dict):
        raise ErrorMercadoPago(respuesta.status_code, "respuesta_invalida")
    return datos


# --- OAuth del negocio ---


def url_de_autorizacion(*, client_id: str, redirect_uri: str, state: str, code_challenge: str | None,
                        base: str = AUTORIZACION) -> str:
    """Adonde va el dueño del negocio a autorizar a Aparecé a cobrar en su nombre. Con PKCE (S256) si hay desafío."""
    parametros = {"client_id": client_id, "response_type": "code", "platform_id": "mp", "state": state,
                  "redirect_uri": redirect_uri}
    if code_challenge:
        parametros |= {"code_challenge": code_challenge, "code_challenge_method": "S256"}
    return (base if base in AUTORIZACIONES_VALIDAS else AUTORIZACION) + "?" + urlencode(parametros)


def canjear_code(*, client_id: str, client_secret: str, code: str, redirect_uri: str, code_verifier: str | None,
                 de_prueba: bool = False) -> dict:
    """Cambia el code de la vuelta por los tokens del negocio. Devuelve access_token, refresh_token, user_id,
    expires_in, scope… Un code vale 10 minutos y se usa una vez. Solo los campos que pide la doc: uno de más da error
    (code_verifier solo con PKCE, test_token solo para probar)."""
    cuerpo = {"client_id": client_id, "client_secret": client_secret, "grant_type": "authorization_code",
              "code": code, "redirect_uri": redirect_uri}
    if code_verifier:
        cuerpo["code_verifier"] = code_verifier
    if de_prueba:
        cuerpo["test_token"] = "true"
    return _pedir("POST", "/oauth/token", json=cuerpo)


def renovar(*, client_id: str, client_secret: str, refresh_token: str) -> dict:
    """Un access token nuevo con el refresh token. El refresh token es de un solo uso: Mercado Pago devuelve uno nuevo,
    que hay que guardar enseguida (por eso se renueva de a uno por negocio)."""
    return _pedir("POST", "/oauth/token", json={"client_id": client_id, "client_secret": client_secret,
                                                 "grant_type": "refresh_token", "refresh_token": refresh_token})


# --- Seña: preferencia y pagos, siempre con el token del negocio ---


def crear_preferencia(token: TokenDelNegocio, cuerpo: dict) -> dict:
    """Crea la preferencia de Checkout Pro EN LA CUENTA DEL NEGOCIO. Devuelve id, init_point, collector_id…"""
    return _pedir("POST", "/checkout/preferences", token=_del_negocio(token).valor, json=cuerpo)


def ver_pago(token: TokenDelNegocio, pago_id: str) -> dict:
    """Un pago, consultado con el token del negocio. Nunca se confía en lo que trae el aviso: se pregunta acá."""
    if not re.fullmatch(r"[0-9]{1,20}", pago_id or ""):
        raise ErrorMercadoPago(404, "id_invalido")
    return _pedir("GET", f"/v1/payments/{pago_id}", token=_del_negocio(token).valor)


# Mercado Pago devuelve la búsqueda de a 30. Cada intento de tarjeta rechazado de un link es un pago más con la misma
# referencia: se pasa por todas las páginas, hasta este tope (300 pagos de una sola reserva ya es un bot).
_POR_PAGINA, _PAGINAS = 30, 10


def buscar_pagos(token: TokenDelNegocio, external_reference: str) -> list[dict]:
    """Los pagos de los últimos 30 días con esa referencia (la reserva), en la cuenta del negocio, de todas las páginas
    (hasta _PAGINAS).

    Sirve para no perder un pago si su aviso no llegó (la API estaba caída o Mercado Pago no pudo entregarlo).
    """
    pagos: list[dict] = []
    for pagina in range(_PAGINAS):
        datos = _pedir("GET", "/v1/payments/search", token=_del_negocio(token).valor, params={
            "sort": "date_created", "criteria": "asc", "external_reference": external_reference,
            "range": "date_created", "begin_date": "NOW-30DAYS", "end_date": "NOW",
            "limit": _POR_PAGINA, "offset": pagina * _POR_PAGINA})
        resultados = datos.get("results")
        resultados = [r for r in resultados if isinstance(r, dict)] if isinstance(resultados, list) else []
        pagos += resultados
        paginado = datos.get("paging")
        total = paginado.get("total") if isinstance(paginado, dict) else None
        if len(resultados) < _POR_PAGINA or not isinstance(total, int) or len(pagos) >= total:
            break
    return pagos


# --- Firma de los avisos (x-signature) ---


@dataclass(frozen=True)
class Firma:
    ts: str
    v1: str


def leer_firma(x_signature: str | None) -> Firma | None:
    """«ts=…,v1=…» → Firma. None si falta alguna de las dos partes."""
    partes = {}
    for parte in (x_signature or "").split(","):
        clave, igual, valor = parte.partition("=")
        if igual:
            partes[clave.strip().lower()] = valor.strip()  # otras versiones (v2…) se ignoran
    ts, v1 = partes.get("ts", ""), partes.get("v1", "")
    if not re.fullmatch(r"[0-9]{1,16}", ts) or not re.fullmatch(r"[0-9a-fA-F]{64}", v1):
        return None
    return Firma(ts=ts, v1=v1.lower())


def manifiesto(*, data_id: str | None, request_id: str | None, ts: str) -> str:
    """El texto que firma Mercado Pago: «id:{data.id};request-id:{x-request-id};ts:{ts};», sin las partes que faltan.

    data.id es el del query string y va en minúsculas (la doc lo pide para los ids con letras; los de pagos son
    números y no cambian).
    """
    partes = []
    if data_id:
        partes.append(f"id:{data_id.lower()}")
    if request_id:
        partes.append(f"request-id:{request_id}")
    partes.append(f"ts:{ts}")
    return ";".join(partes) + ";"


def firma_valida(secreto: str, firma: Firma, *, data_id: str | None, request_id: str | None) -> bool:
    """HMAC-SHA256 en hexadecimal con la clave secreta de los avisos, comparado en tiempo constante."""
    if not secreto:
        return False
    esperado = hmac.new(secreto.encode(), manifiesto(data_id=data_id, request_id=request_id, ts=firma.ts).encode(),
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, firma.v1)


def ts_en_segundos(ts: str) -> float:
    """La doc dice que ts viene en milisegundos, pero hay ejemplos y SDKs oficiales con segundos: se decide por el
    tamaño (13 cifras o más = milisegundos, como hace el SDK de Go)."""
    numero = int(ts)
    return numero / 1000 if len(ts) >= 13 else float(numero)
