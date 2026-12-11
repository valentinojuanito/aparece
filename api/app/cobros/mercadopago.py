"""Cliente mínimo de la API de suscripciones de Mercado Pago (preapproval), por HTTP con httpx.

Flujo: se crea la suscripción en estado «pending» y el cliente la completa en el link (init_point) eligiendo
cómo pagar. Mercado Pago cobra solo cada mes (o cada 12 meses en el anual) y avisa por webhook.
Docs: https://www.mercadopago.com.ar/developers/es/reference/online-payments/subscriptions/create-preapproval/post
"""

import hashlib
import hmac

import httpx

from .ajustes import AjustesCobros

BASE = "https://api.mercadopago.com"

# Los tests reemplazan esto por un httpx.MockTransport: nunca se llama a Mercado Pago de verdad en las pruebas.
transporte: httpx.BaseTransport | None = None


class ErrorMercadoPago(Exception):
    def __init__(self, mensaje: str, estado: int | None = None):
        super().__init__(mensaje)
        self.estado = estado  # código HTTP de Mercado Pago, si respondió


def _cliente(aj: AjustesCobros) -> httpx.Client:
    if not aj.mp_access_token:
        raise ErrorMercadoPago("Falta MP_ACCESS_TOKEN")
    return httpx.Client(base_url=BASE, timeout=20, transport=transporte,
                        headers={"Authorization": f"Bearer {aj.mp_access_token}"})


def _pedir(aj: AjustesCobros, metodo: str, ruta: str, **kwargs) -> dict:
    with _cliente(aj) as c:
        r = c.request(metodo, ruta, **kwargs)
    if r.status_code >= 400:
        raise ErrorMercadoPago(f"Mercado Pago respondió {r.status_code}: {r.text[:300]}", r.status_code)
    return r.json() if r.content else {}


def crear_suscripcion(aj: AjustesCobros, *, referencia: str, email: str, motivo: str, monto: float,
                      cada_meses: int, volver_a: str, card_token: str | None = None) -> dict:
    """Devuelve la suscripción creada; el cliente paga en su init_point. Con card_token (de /v1/card_tokens, hecho con
    la Public Key) se crea ya autorizada y Mercado Pago cobra solo, sin pasar por el init_point."""
    cuerpo = {
        "reason": motivo[:255],
        "external_reference": referencia,  # el id de nuestra suscripción: sin datos personales
        "payer_email": email,
        "auto_recurring": {
            "frequency": cada_meses,
            "frequency_type": "months",
            "transaction_amount": round(monto, 2),
            "currency_id": "ARS",
        },
        "back_url": volver_a,
        "status": "authorized" if card_token else "pending",
    }
    if card_token:
        cuerpo["card_token_id"] = card_token
    return _pedir(aj, "POST", "/preapproval", json=cuerpo)


def crear_plan(aj: AjustesCobros, *, referencia: str, motivo: str, monto: float, cada_meses: int,
               volver_a: str) -> dict:
    """Plan propio de esta alta (sin payer_email): el cliente entra a Mercado Pago con su cuenta desde el init_point.
    Sirve cuando Mercado Pago no acepta el mail (400 «User bad request»): pasa si el mail no es el de su cuenta."""
    cuerpo = {
        "reason": motivo[:60],
        "external_reference": referencia,
        "auto_recurring": {
            "frequency": cada_meses,
            "frequency_type": "months",
            "transaction_amount": round(monto, 2),
            "currency_id": "ARS",
        },
        "back_url": volver_a,
    }
    return _pedir(aj, "POST", "/preapproval_plan", json=cuerpo)


def cambiar_monto_plan(aj: AjustesCobros, plan_id: str, monto: float) -> dict:
    return _pedir(aj, "PUT", f"/preapproval_plan/{plan_id}",
                  json={"auto_recurring": {"transaction_amount": round(monto, 2), "currency_id": "ARS"}})


def cancelar_plan(aj: AjustesCobros, plan_id: str) -> dict:
    return _pedir(aj, "PUT", f"/preapproval_plan/{plan_id}", json={"status": "cancelled"})


def suscripciones_del_plan(aj: AjustesCobros, plan_id: str) -> list[dict]:
    datos = _pedir(aj, "GET", "/preapproval/search", params={"preapproval_plan_id": plan_id})
    return list(datos.get("results") or [])


def ver_suscripcion(aj: AjustesCobros, preapproval_id: str) -> dict:
    return _pedir(aj, "GET", f"/preapproval/{preapproval_id}")


def cambiar_monto(aj: AjustesCobros, preapproval_id: str, monto: float) -> dict:
    """Pasa la suscripción a un monto nuevo: después de la promo o con un cambio de precio."""
    return _pedir(aj, "PUT", f"/preapproval/{preapproval_id}",
                  json={"auto_recurring": {"transaction_amount": round(monto, 2), "currency_id": "ARS"}})


def cancelar(aj: AjustesCobros, preapproval_id: str) -> dict:
    return _pedir(aj, "PUT", f"/preapproval/{preapproval_id}", json={"status": "cancelled"})


def ver_cobro(aj: AjustesCobros, cobro_id: str) -> dict:
    """Un cobro de la suscripción (authorized_payment)."""
    return _pedir(aj, "GET", f"/authorized_payments/{cobro_id}")


def cobros_de(aj: AjustesCobros, preapproval_id: str) -> list[dict]:
    datos = _pedir(aj, "GET", "/authorized_payments/search", params={"preapproval_id": preapproval_id})
    return list(datos.get("results") or [])


def cobro_aprobado(cobro: dict) -> bool:
    """Un authorized_payment cuenta como cobrado cuando su pago quedó aprobado."""
    pago = cobro.get("payment") or {}
    return pago.get("status") == "approved" or cobro.get("status") == "approved"


MOTIVOS_RECHAZO = {
    "cc_rejected_insufficient_amount": "La tarjeta no tiene saldo o límite suficiente.",
    "cc_rejected_bad_filled_security_code": "El código de seguridad de la tarjeta no es correcto.",
    "cc_rejected_bad_filled_date": "La fecha de vencimiento de la tarjeta no es correcta.",
    "cc_rejected_bad_filled_card_number": "El número de tarjeta no es correcto.",
    "cc_rejected_bad_filled_other": "Algún dato de la tarjeta no es correcto.",
    "cc_rejected_call_for_authorize": "Tu banco pide que autorices el pago: llamalo y probá de nuevo.",
    "cc_rejected_card_disabled": "La tarjeta está deshabilitada: activala con tu banco o usá otra.",
    "cc_rejected_duplicated_payment": "Ya hiciste un pago igual hace un momento.",
    "cc_rejected_high_risk": "Mercado Pago no aceptó el pago por seguridad. Probá con otra tarjeta.",
    "cc_rejected_max_attempts": "Llegaste al máximo de intentos con esa tarjeta. Usá otra.",
    "cc_rejected_blacklist": "Mercado Pago no aceptó esa tarjeta. Usá otra.",
}


def motivo_rechazo(cobro: dict) -> str | None:
    """Si el cobro fue rechazado, por qué (en palabras para el cliente). Si no, None."""
    pago = cobro.get("payment") or {}
    if pago.get("status") != "rejected" and cobro.get("status") != "rejected":
        return None
    detalle = str(pago.get("status_detail") or cobro.get("status_detail") or "")
    return MOTIVOS_RECHAZO.get(detalle, "El banco o Mercado Pago rechazó el pago.")


def firma_valida(secreto: str, x_signature: str | None, x_request_id: str | None, data_id: str | None) -> bool:
    """Valida el header x-signature de un webhook: «ts=…,v1=…», HMAC-SHA256 del manifiesto con la clave secreta."""
    if not (secreto and x_signature):
        return False
    partes = dict(p.strip().split("=", 1) for p in x_signature.split(",") if "=" in p)
    ts, v1 = partes.get("ts"), partes.get("v1")
    if not (ts and v1):
        return False
    manifiesto = ""
    if data_id:
        manifiesto += f"id:{data_id.lower()};"
    if x_request_id:
        manifiesto += f"request-id:{x_request_id};"
    manifiesto += f"ts:{ts};"
    esperado = hmac.new(secreto.encode(), manifiesto.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, v1)
