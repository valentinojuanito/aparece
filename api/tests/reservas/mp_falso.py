"""Un Mercado Pago de mentira para los tests (regla 7: nunca se llama al de verdad).

Se enchufa en mp_api.transporte con httpx.MockTransport y hace lo que la doc dice que hace Mercado Pago: OAuth con
PKCE y refresh tokens de un solo uso, preferencias en la cuenta del dueño del token, y pagos que solo ve su cobrador.
Anota cada pedido para que los tests miren qué se mandó y con qué token.
"""

import base64
import hashlib
import hmac
import itertools
import json
import secrets
from urllib.parse import parse_qs, urlparse

import httpx

CLAVE_CIFRADO = "una-clave-larga-de-prueba-para-cifrar-tokens-0123456789"
CONFIG = {
    "MP_RESERVAS_CLIENT_ID": "4815162342",
    "MP_RESERVAS_CLIENT_SECRET": "secreto-de-la-app-de-aparece-0001",
    "MP_RESERVAS_REDIRECT_URI": "https://reservas.aparece.test/api/reservas/mp/oauth/vuelta",
    "MP_RESERVAS_WEBHOOK_SECRET": "clave-de-los-avisos-de-prueba-0001",
    "RESERVAS_CLAVE_CIFRADO": CLAVE_CIFRADO,
    "ADMIN_CLAVE": "clave-larga-del-panel-de-reservas-0001",  # 32 caracteres o más: si no, el panel no abre
}
AVISOS_URL = "https://reservas.aparece.test/api/reservas/mp/avisos"


def _json(cuerpo: dict, estado: int = 200) -> httpx.Response:
    return httpx.Response(estado, json=cuerpo)


def _error(estado: int, clave: str, mensaje: str = "error de prueba") -> httpx.Response:
    return httpx.Response(estado, json={"message": mensaje, "status": estado, "errorKey": clave, "error": clave,
                                        "cause": []})


class MercadoPagoFalso:
    def __init__(self) -> None:
        self.pedidos: list[httpx.Request] = []
        self._codes: dict[str, dict] = {}
        self.tokens: dict[str, str] = {}  # access token vivo → user_id
        self._refresh: dict[str, str] = {}  # refresh token sin usar → user_id
        self.preferencias: dict[str, dict] = {}
        self.pagos: dict[str, dict] = {}
        # (método, comienzo de la ruta) → respuesta forzada: un código HTTP, (código, errorKey) o «red».
        self.fallas: dict[tuple[str, str], object] = {}
        self.expires_in = 15552000
        self.scope = "offline_access read write"
        self.cobrador_de_la_preferencia: str | None = None  # para simular una preferencia con otro cobrador
        self._numero = itertools.count(1)
        self._visible: dict[str, set[str]] = {}
        self.emitidos: list[str] = []  # todo code, access token y refresh token que se entregó (para buscarlos en logs)

    # --- Lo que hace la gente en Mercado Pago ---

    def autorizar(self, link: str, user_id: str) -> tuple[str, str]:
        """El dueño abre el link y acepta con SU cuenta: Mercado Pago lo manda de vuelta con code y state."""
        parametros = parse_qs(urlparse(link).query)
        code = f"TG-{secrets.token_hex(12)}"
        self.emitidos.append(code)
        self._codes[code] = {
            "user_id": user_id, "client_id": parametros["client_id"][0], "redirect_uri": parametros["redirect_uri"][0],
            "challenge": parametros.get("code_challenge", [None])[0], "usado": False,
        }
        return code, parametros["state"][0]

    def emitir_tokens(self, user_id: str) -> dict:
        access = f"APP_USR-{secrets.token_hex(16)}-{user_id}"
        refresh = f"TG-{secrets.token_hex(16)}-{user_id}"
        self.tokens[access] = user_id
        self._refresh[refresh] = user_id
        self.emitidos += [access, refresh]
        return {"access_token": access, "token_type": "bearer", "expires_in": self.expires_in, "scope": self.scope,
                "user_id": int(user_id), "refresh_token": refresh, "public_key": f"APP_USR-{secrets.token_hex(8)}",
                "live_mode": True}

    def quitar_permiso(self, user_id: str) -> None:
        """El dueño quita la aplicación desde su cuenta: sus access y refresh tokens dejan de valer."""
        self.tokens = {token: usuario for token, usuario in self.tokens.items() if usuario != user_id}
        self._refresh = {token: usuario for token, usuario in self._refresh.items() if usuario != user_id}

    def nuevo_pago(self, *, cobrador: str, referencia: str, monto: object = 5000, moneda: str = "ARS",
                   estado: str = "approved", pago_id: str | None = None, visible_para: str | None = None) -> str:
        """Un pago en la cuenta del cobrador. Lo ven con su token el cobrador y, si se dice, otra cuenta (la que pagó)."""
        pago_id = pago_id or str(90000000000 + next(self._numero))
        self._visible[pago_id] = {cobrador, visible_para or cobrador}
        self.pagos[pago_id] = {
            "id": int(pago_id), "status": estado, "status_detail": "accredited" if estado == "approved" else estado,
            "external_reference": referencia, "transaction_amount": monto, "currency_id": moneda,
            "collector_id": int(cobrador), "date_approved": "2026-12-13T20:05:00.000-03:00",
            "date_created": "2026-12-13T20:04:00.000-03:00", "live_mode": True,
            "payer": {"email": None, "identification": {"number": None}},
        }
        return pago_id

    # --- Lo que mira un test ---

    def pedidos_a(self, metodo: str, ruta: str) -> list[httpx.Request]:
        return [p for p in self.pedidos if p.method == metodo and p.url.path.startswith(ruta)]

    @staticmethod
    def cuerpo(pedido: httpx.Request) -> dict:
        return json.loads(pedido.content)

    @staticmethod
    def token_de(pedido: httpx.Request) -> str | None:
        valor = pedido.headers.get("authorization", "")
        return valor.removeprefix("Bearer ") if valor.startswith("Bearer ") else None

    # --- El servidor ---

    def atender(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        for (metodo, ruta), falla in self.fallas.items():
            if pedido.method == metodo and pedido.url.path.startswith(ruta):
                if falla == "red":
                    raise httpx.ConnectError("sin conexión", request=pedido)
                if isinstance(falla, tuple):
                    return _error(*falla)
                return _error(int(falla), "error_de_prueba")
        ruta = pedido.url.path
        if pedido.method == "POST" and ruta == "/oauth/token":
            return self._oauth(pedido)
        usuario = self.tokens.get(self.token_de(pedido) or "")
        if usuario is None:
            return _error(401, "unauthorized", "invalid access token")
        if pedido.method == "POST" and ruta == "/checkout/preferences":
            return self._preferencia(pedido, usuario)
        if pedido.method == "GET" and ruta == "/v1/payments/search":
            referencia = pedido.url.params.get("external_reference")
            resultados = sorted((p for i, p in self.pagos.items()
                                 if p["external_reference"] == referencia and usuario in self._visible[i]),
                                key=lambda p: (p["date_created"], p["id"]),
                                reverse=pedido.url.params.get("criteria") == "desc")
            # Como Mercado Pago: de a «limit» (30 si no se dice), desde «offset».
            limite, desde = int(pedido.url.params.get("limit", 30)), int(pedido.url.params.get("offset", 0))
            return _json({"paging": {"total": len(resultados), "limit": limite, "offset": desde},
                          "results": resultados[desde:desde + limite]})
        if pedido.method == "GET" and ruta.startswith("/v1/payments/"):
            pago = self.pagos.get(ruta.rsplit("/", 1)[1])
            if pago is None or usuario not in self._visible[str(pago["id"])]:
                return _error(404, "not_found", "Payment not found")
            return _json(pago)
        return _error(404, "not_found")

    def _oauth(self, pedido: httpx.Request) -> httpx.Response:
        assert "authorization" not in pedido.headers  # la doc: sin Authorization en /oauth/token
        datos = json.loads(pedido.content)
        if (datos.get("client_id"), datos.get("client_secret")) != (CONFIG["MP_RESERVAS_CLIENT_ID"],
                                                                     CONFIG["MP_RESERVAS_CLIENT_SECRET"]):
            return _error(400, "invalid_client")
        if datos.get("grant_type") == "authorization_code":
            code = self._codes.get(datos.get("code", ""))
            if code is None or code["usado"] or datos.get("redirect_uri") != code["redirect_uri"]:
                return _error(400, "invalid_grant")
            if code["challenge"]:
                verificador = datos.get("code_verifier") or ""
                desafio = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).decode().rstrip("=")
                if not hmac.compare_digest(desafio, code["challenge"]):
                    return _error(400, "invalid_grant")
            code["usado"] = True
            return _json(self.emitir_tokens(code["user_id"]))
        if datos.get("grant_type") == "refresh_token":
            usuario = self._refresh.pop(datos.get("refresh_token", ""), None)  # de un solo uso
            if usuario is None:
                return _error(400, "invalid_grant")
            return _json(self.emitir_tokens(usuario))
        return _error(400, "unsupported_grant_type")

    def _preferencia(self, pedido: httpx.Request, usuario: str) -> httpx.Response:
        cuerpo = json.loads(pedido.content)
        # Como el de verdad (doc de back_urls): las que no son https se descartan, y auto_return sin success da 400.
        vuelta = {clave: url for clave, url in (cuerpo.get("back_urls") or {}).items()
                  if isinstance(url, str) and url.startswith("https://")}
        if cuerpo.get("auto_return") and not vuelta.get("success"):
            return _error(400, "invalid_auto_return", "auto_return invalid. back_url.success must be defined")
        pref_id = f"{usuario}-{secrets.token_hex(8)}"
        self.preferencias[pref_id] = {"usuario": usuario, "cuerpo": cuerpo, "token": self.token_de(pedido)}
        return _json({
            "id": pref_id, "collector_id": int(self.cobrador_de_la_preferencia or usuario),
            "client_id": CONFIG["MP_RESERVAS_CLIENT_ID"], "marketplace": f"MP-MKT-{CONFIG['MP_RESERVAS_CLIENT_ID']}",
            "init_point": f"https://www.mercadopago.com.ar/checkout/v1/redirect?pref_id={pref_id}",
            "sandbox_init_point": f"https://sandbox.mercadopago.com.ar/checkout/v1/redirect?pref_id={pref_id}",
            "external_reference": cuerpo.get("external_reference"), "items": cuerpo.get("items"),
        }, 201)


def firma(data_id: str | None, request_id: str | None, ts: str, secreto: str | None = None) -> str:
    """El x-signature que manda Mercado Pago con la clave de los avisos de la aplicación."""
    partes = ([f"id:{data_id.lower()}"] if data_id else []) + ([f"request-id:{request_id}"] if request_id else [])
    manifiesto = ";".join(partes + [f"ts:{ts}"]) + ";"
    clave = (secreto or CONFIG["MP_RESERVAS_WEBHOOK_SECRET"]).encode()
    return f"ts={ts},v1={hmac.new(clave, manifiesto.encode(), hashlib.sha256).hexdigest()}"


def conectar(falso: MercadoPagoFalso, negocio_id: str, user_id: str, ahora=None) -> None:
    """El dueño del negocio conecta su Mercado Pago de punta a punta: link, autorización y vuelta."""
    from app.reservas import pagos_mp

    link = pagos_mp.link_de_conexion(negocio_id, ahora=ahora).link
    code, state = falso.autorizar(link, user_id)
    vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=ahora)
    assert vuelta.estado_http == 200 and vuelta.titulo == "Mercado Pago conectado", vuelta
