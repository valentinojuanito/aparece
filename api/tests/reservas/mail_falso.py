"""Resend simulado (httpx.MockTransport): los tests nunca le mandan un mail de verdad a nadie (regla 7).

Imita lo que importa del de verdad (https://resend.com/docs/dashboard/emails/idempotency-keys):
- POST /emails con «Authorization: Bearer …» y el encabezado Idempotency-Key.
- La clave se guarda solo si el pedido salió bien (un pedido que falló no la gasta).
- La misma clave con el mismo cuerpo: 200 y no sale otro mail. Con otro cuerpo: 409 invalid_idempotent_request.
- Los modos de falla que el código tiene que aguantar: un 500, un 422, la cuota del día (429) y el corte después de
  entregar (el mail salió pero la respuesta no llegó).
"""

import json
from dataclasses import dataclass, field

import httpx

CLAVE = "re_clave_de_prueba_0001"
REMITENTE = "Aparecé Reservas <reservas@aparece.com.ar>"
CONFIG = {"RESERVAS_MAIL_PROVEEDOR": "resend", "RESERVAS_MAIL_CLAVE": CLAVE, "RESERVAS_MAIL_REMITENTE": REMITENTE}


@dataclass
class Entregado:
    para: str
    asunto: str
    html: str
    texto: str
    responder_a: str | None
    clave: str
    cuerpo: dict = field(repr=False)


class ResendFalso:
    def __init__(self) -> None:
        self.entregados: list[Entregado] = []
        self.pedidos: list[httpx.Request] = []
        # clave de idempotencia → el cuerpo con el que salió
        self.claves: dict[str, bytes] = {}
        # Lo que tiene que pasar con los próximos pedidos: «500», «422», «remitente» (422 del remitente), «cuota»,
        # «cortar» (entrega y corta) o «red» (no llega). Se consume de a uno; vacío = sale bien.
        self.fallas: list[str] = []
        # Si no es None, todos los pedidos fallan así (Resend caído).
        self.siempre: str | None = None

    def atender(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        assert pedido.method == "POST" and pedido.url.host == "api.resend.com" and pedido.url.path == "/emails"
        assert pedido.headers["authorization"] == f"Bearer {CLAVE}"
        clave = pedido.headers.get("idempotency-key")
        assert clave, "todo pedido a Resend lleva Idempotency-Key"
        falla = self.siempre or (self.fallas.pop(0) if self.fallas else None)
        if falla == "red":
            raise httpx.ConnectError("sin red", request=pedido)
        if falla == "500":
            return httpx.Response(500, json={"statusCode": 500, "name": "internal_server_error", "message": "x"})
        if falla == "422":
            return httpx.Response(422, json={"statusCode": 422, "name": "validation_error", "message": "x"})
        if falla == "remitente":
            return httpx.Response(422, json={"statusCode": 422, "name": "invalid_from_address", "message": "x"})
        if falla == "cuota":
            return httpx.Response(429, json={"statusCode": 429, "name": "daily_quota_exceeded", "message": "x"})
        if clave in self.claves:
            if self.claves[clave] == pedido.content:
                return httpx.Response(200, json={"id": f"repetido-{clave}"})
            return httpx.Response(409, json={"statusCode": 409, "name": "invalid_idempotent_request",
                                             "message": "Same idempotency key used with a different request payload"})
        cuerpo = json.loads(pedido.content)
        self.claves[clave] = pedido.content
        [para] = cuerpo["to"]
        self.entregados.append(Entregado(para=para, asunto=cuerpo["subject"], html=cuerpo["html"],
                                         texto=cuerpo["text"], responder_a=cuerpo.get("reply_to"), clave=clave,
                                         cuerpo=cuerpo))
        if falla == "cortar":
            raise httpx.ReadTimeout("se cortó después de entregar", request=pedido)
        return httpx.Response(200, json={"id": f"mail-{len(self.entregados)}"})

    def a(self, para: str) -> list[Entregado]:
        return [e for e in self.entregados if e.para == para]
