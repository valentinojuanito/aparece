"""Cobros en modo prueba: Mercado Pago, Afip SDK y Resend simulados con httpx.MockTransport (sin llamadas reales)."""

import hashlib
import hmac
import json
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient


class MercadoPagoFalso:
    def __init__(self):
        self.suscripciones: dict[str, dict] = {}
        self.cobros: dict[str, dict] = {}
        self.cambios: list[tuple[str, dict]] = []
        self.planes: dict[str, dict] = {}
        self.rechazar_mail = False  # como el real con un mail que no es de una cuenta de Mercado Pago
        self.plan_no_deja_cambiar_suscripcion = False  # si la suscripción de un plan no acepta cambiar el monto

    def suscribirse_al_plan(self, plan_id: str, con_referencia: bool = True) -> str:
        """El cliente entra al init_point del plan con su cuenta y autoriza: Mercado Pago crea el preapproval."""
        pid = f"pre{len(self.suscripciones) + 1}"
        plan = self.planes[plan_id]
        self.suscripciones[pid] = {"id": pid, "status": "authorized", "preapproval_plan_id": plan_id,
                                   "auto_recurring": dict(plan["auto_recurring"]),
                                   "date_created": "2027-01-10T12:00:00.000-03:00",
                                   **({"external_reference": plan.get("external_reference")} if con_referencia else {})}
        return pid

    def cobrar(self, pre_id: str, monto: float, estado: str = "approved") -> str:
        cid = str(7000 + len(self.cobros))
        self.cobros[cid] = {"id": int(cid), "preapproval_id": pre_id, "transaction_amount": monto,
                            "date_created": "2027-01-10T12:00:00.000-03:00", "status": "processed",
                            "payment": {"id": 1, "status": estado}}
        self.suscripciones[pre_id]["status"] = "authorized"
        return cid

    def __call__(self, req: httpx.Request) -> httpx.Response:
        ruta = req.url.path
        assert req.headers["authorization"] == "Bearer TEST-token"
        if req.method == "POST" and ruta == "/preapproval_plan":
            cuerpo = json.loads(req.content)
            assert "payer_email" not in cuerpo and len(cuerpo["reason"]) <= 60
            plid = f"plan{len(self.planes) + 1}"
            self.planes[plid] = {**cuerpo, "id": plid, "status": "active",
                                 "init_point": f"https://www.mercadopago.com.ar/subscriptions/checkout?preapproval_plan_id={plid}"}
            return httpx.Response(201, json=self.planes[plid])
        if ruta.startswith("/preapproval_plan/"):
            plid = ruta.rsplit("/", 1)[1]
            if req.method == "PUT":
                cambio = json.loads(req.content)
                self.cambios.append((plid, cambio))
                if "auto_recurring" in cambio:
                    self.planes[plid]["auto_recurring"].update(cambio["auto_recurring"])
                if "status" in cambio:
                    self.planes[plid]["status"] = cambio["status"]
            return httpx.Response(200, json=self.planes[plid])
        if ruta == "/preapproval/search":
            plid = req.url.params["preapproval_plan_id"]
            return httpx.Response(200, json={"results": [x for x in self.suscripciones.values()
                                                         if x.get("preapproval_plan_id") == plid]})
        if req.method == "POST" and ruta == "/preapproval":
            cuerpo = json.loads(req.content)
            if cuerpo.get("card_token_id"):  # con tarjeta tokenizada: queda autorizada, sin init_point
                assert cuerpo["status"] == "authorized"
                pid = f"pre{len(self.suscripciones) + 1}"
                self.suscripciones[pid] = {**{k: v for k, v in cuerpo.items() if k != "card_token_id"}, "id": pid,
                                           "date_created": "2027-01-10T12:00:00.000-03:00"}
                return httpx.Response(201, json=self.suscripciones[pid])
            if self.rechazar_mail:
                return httpx.Response(400, json={"message": "User bad request", "status": 400})
            pid = f"pre{len(self.suscripciones) + 1}"
            self.suscripciones[pid] = {**cuerpo, "id": pid, "status": "pending",
                                       "init_point": f"https://www.mercadopago.com.ar/subscriptions/checkout?preapproval_id={pid}"}
            return httpx.Response(201, json=self.suscripciones[pid])
        if ruta.startswith("/preapproval/"):
            pid = ruta.rsplit("/", 1)[1]
            if req.method == "PUT":
                cambio = json.loads(req.content)
                if ("auto_recurring" in cambio and self.plan_no_deja_cambiar_suscripcion
                        and self.suscripciones[pid].get("preapproval_plan_id")):
                    return httpx.Response(400, json={"message": "Cannot modify a subscription of a plan", "status": 400})
                self.cambios.append((pid, cambio))
                if "auto_recurring" in cambio:
                    self.suscripciones[pid]["auto_recurring"].update(cambio["auto_recurring"])
                if "status" in cambio:
                    self.suscripciones[pid]["status"] = cambio["status"]
            return httpx.Response(200, json=self.suscripciones[pid])
        if ruta == "/authorized_payments/search":
            pid = req.url.params["preapproval_id"]
            return httpx.Response(200, json={"results": [c for c in self.cobros.values() if c["preapproval_id"] == pid]})
        if ruta.startswith("/authorized_payments/"):
            return httpx.Response(200, json=self.cobros[ruta.rsplit("/", 1)[1]])
        return httpx.Response(404, json={"message": "no"})


class AfipFalso:
    def __init__(self):
        self.pedidos: list[dict] = []
        self.ultimo = 0
        self.fallar = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        cuerpo = json.loads(req.content)
        self.pedidos.append(cuerpo)
        if req.url.path.endswith("/auth"):
            return httpx.Response(200, json={"token": "T", "sign": "S", "expiration": "2027-01-11"})
        if self.fallar:
            return httpx.Response(500, json={"message": "ARCA no responde"})
        if cuerpo["method"] == "FECompUltimoAutorizado":
            return httpx.Response(200, json={"FECompUltimoAutorizadoResult": {"CbteNro": self.ultimo}})
        self.ultimo += 1
        return httpx.Response(200, json={"FECAESolicitarResult": {"FeDetResp": {"FECAEDetResponse": [
            {"Resultado": "A", "CAE": "74123456789012", "CAEFchVto": "20270120"}]}}})


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    for clave in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "MP_WEBHOOK_SECRETO", "COBROS_DEMO",
                  "DATOS_TRANSFERENCIA_USD", "DATOS_TRANSFERENCIA_EUR", "ADMIN_CLAVE"):
        monkeypatch.setenv(clave, "")
    monkeypatch.setenv("MP_ACCESS_TOKEN", "TEST-token")
    monkeypatch.setenv("AFIPSDK_ACCESS_TOKEN", "sdk-token")
    monkeypatch.setenv("AFIP_CUIT", "20409378472")  # CUIT de prueba de Afip SDK
    monkeypatch.setenv("AFIP_ENTORNO", "dev")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("AVISOS_ADMIN", "admin@ejemplo.com")
    monkeypatch.setenv("WEB_URL", "https://aparece.com.ar")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    from app import db
    from app.cobros import avisos, facturacion, mercadopago
    from app.main import app

    mp, afip = MercadoPagoFalso(), AfipFalso()
    monkeypatch.setattr(mercadopago, "transporte", httpx.MockTransport(mp))
    monkeypatch.setattr(facturacion, "transporte", httpx.MockTransport(afip))
    monkeypatch.setattr(avisos, "transporte", httpx.MockTransport(lambda r: httpx.Response(200, json={"id": "m"})))
    avisos.enviados.clear()
    db.iniciar(f"sqlite:///{tmp_path / 'test.db'}")
    with TestClient(app) as c:
        yield c, mp, afip


DATOS = {"plan": "medicion", "periodo": "mensual", "moneda": "ARS", "negocio": "Café del Bosque",
         "zona": "el centro de La Plata", "rubro": "gastronomia", "nombre": "Ana Pérez", "email": "ana@ejemplo.com",
         "whatsapp": "+54 9 221 555-1234"}


def _webhook(c, tipo: str, data_id: str, **headers):
    return c.post(f"/api/cobros/mercadopago/webhook?data.id={data_id}&type={tipo}",
                  json={"type": tipo, "data": {"id": data_id}}, headers=headers)


def test_suscripcion_mensual_con_promo_alta_y_factura(entorno):
    c, mp, afip = entorno
    r = c.post("/api/cobros/checkout", json=DATOS)
    assert r.status_code == 201, r.text
    salida = r.json()
    assert salida["promo"] is True and salida["monto"] == 22500
    assert salida["ir_a"].startswith("https://www.mercadopago.com.ar/subscriptions/checkout")
    pre = mp.suscripciones["pre1"]
    assert pre["auto_recurring"] == {"frequency": 1, "frequency_type": "months", "transaction_amount": 22500,
                                     "currency_id": "ARS"}
    assert pre["external_reference"] == salida["suscripcion"] and pre["status"] == "pending"
    assert pre["back_url"] == f"https://aparece.com.ar/contratar/listo/?s={salida['suscripcion']}"

    # Antes de pagar, sigue pendiente.
    assert c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()["estado"] == "pendiente"

    cobro = mp.cobrar("pre1", 22500)
    r = _webhook(c, "subscription_authorized_payment", cobro)
    assert r.status_code == 200 and r.json()["resultado"] == "activa"

    estado = c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()
    assert estado["estado"] == "activa" and estado["factura"]
    # Después del primer mes con 50%, Mercado Pago cobra el precio de lista.
    assert mp.suscripciones["pre1"]["auto_recurring"]["transaction_amount"] == 45000

    # Factura C por wsfe: servicios, sin IVA, a consumidor final.
    pedido = [p for p in afip.pedidos if p.get("method") == "FECAESolicitar"][0]
    det = pedido["params"]["FeCAEReq"]["FeDetReq"]["FECAEDetRequest"]
    assert pedido["params"]["FeCAEReq"]["FeCabReq"]["CbteTipo"] == 11
    assert det["ImpTotal"] == 22500 and det["ImpIVA"] == 0 and det["Concepto"] == 2
    assert det["DocTipo"] == 99 and det["CondicionIVAReceptorId"] == 5
    f = c.get(f"/api/cobros/facturas/{estado['factura']}").json()
    assert f["cae"] == "74123456789012" and f["numero"] == 1 and f["qr"].startswith("https://www.afip.gob.ar/fe/qr/?p=")

    # Alta automática: el local queda creado y arranca su primer diagnóstico (en modo demo).
    panel = c.get("/api/cobros/panel").json()
    assert panel["activos"] == 1
    local_id = panel["clientes"][0]["local_id"]
    assert c.get(f"/api/locales/{local_id}").json()["evolucion"], "tiene que haber un diagnóstico del alta"
    from app.cobros import avisos
    asuntos = [m["subject"] for m in avisos.enviados]
    assert "¡Bienvenido a Aparecé!" in asuntos and any("Cliente nuevo" in a for a in asuntos)

    # El mismo aviso dos veces no duplica el pago.
    _webhook(c, "subscription_authorized_payment", cobro)
    assert len([p for p in afip.pedidos if p.get("method") == "FECAESolicitar"]) == 1


def test_baja_desde_mercado_pago_y_desde_el_panel(entorno):
    c, mp, _ = entorno
    s1 = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    mp.suscripciones["pre1"]["status"] = "cancelled"
    _webhook(c, "subscription_preapproval", "pre1")
    assert c.get(f"/api/cobros/estado/{s1}").json()["estado"] == "cancelada"
    assert c.get("/api/cobros/panel").json()["clientes"][0]["estado"] == "baja"

    s2 = c.post("/api/cobros/checkout", json={**DATOS, "negocio": "Otro Café"}).json()["suscripcion"]
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre2", 22500))
    r = c.post(f"/api/cobros/suscripciones/{s2}/baja")
    assert r.status_code == 200 and r.json()["estado"] == "cancelada"
    assert mp.suscripciones["pre2"]["status"] == "cancelled"


def test_anual_sin_promo(entorno):
    c, mp, _ = entorno
    r = c.post("/api/cobros/checkout", json={**DATOS, "plan": "gestion", "periodo": "anual"}).json()
    assert r["promo"] is False and r["monto"] == 1500000
    assert mp.suscripciones["pre1"]["auto_recurring"]["frequency"] == 12
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 1500000))
    susc = c.get("/api/cobros/panel").json()["clientes"][0]["suscripciones"][0]
    assert susc["proximo_cobro"] == "2028-01-10"


def test_promo_solo_para_los_primeros(entorno, monkeypatch):
    c, mp, _ = entorno
    monkeypatch.setenv("PROMO_CUPOS", "1")
    c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    r = c.post("/api/cobros/checkout", json={**DATOS, "negocio": "Segundo"}).json()
    assert r["promo"] is False and r["monto"] == 45000


def test_firma_del_webhook(entorno, monkeypatch):
    c, mp, _ = entorno
    monkeypatch.setenv("MP_WEBHOOK_SECRETO", "secreto")
    c.post("/api/cobros/checkout", json=DATOS)
    assert _webhook(c, "subscription_preapproval", "pre1", **{"x-signature": "ts=1,v1=malo"}).status_code == 401
    manifiesto = "id:pre1;request-id:abc;ts:1700000000;"
    v1 = hmac.new(b"secreto", manifiesto.encode(), hashlib.sha256).hexdigest()
    r = _webhook(c, "subscription_preapproval", "pre1",
                 **{"x-signature": f"ts=1700000000,v1={v1}", "x-request-id": "abc"})
    assert r.status_code == 200


def test_afuera_payoneer_pedido_mensual_y_factura_e(entorno):
    c, _, _ = entorno
    r = c.post("/api/cobros/checkout", json={**DATOS, "moneda": "USD", "metodo": "payoneer", "pais": "México",
                                             "zona": "Polanco, CDMX"})
    assert r.status_code == 201, r.text
    salida = r.json()
    assert salida["monto_texto"] == "US$14,50" and salida["instrucciones"]["metodo"] == "payoneer"
    panel = c.get("/api/cobros/panel").json()
    assert panel["cobros_pendientes"][0]["monto_texto"] == "US$14,50"
    pago_id = panel["cobros_pendientes"][0]["id"]

    hoy = date.today()
    r = c.post(f"/api/cobros/pagos/{pago_id}/confirmar", json={"fecha": hoy.isoformat()})
    assert r.status_code == 200
    panel = c.get("/api/cobros/panel").json()
    assert panel["clientes"][0]["estado"] == "activo"
    fe = panel["facturas_para_revisar"][0]
    assert fe["tipo"] == "E" and fe["estado"] == "pendiente" and fe["datos"]["moneda_arca"] == "DOL"
    r = c.post(f"/api/cobros/facturas/{fe['id']}/emitida", json={"numero": 1, "cae": "123"})
    assert r.json()["estado"] == "emitida"

    # Cinco días antes del próximo vencimiento sale el pedido del mes siguiente, a precio de lista y una sola vez.
    from app import db
    from app.cobros import ajustes, servicio
    with db.sesion() as s:
        cerca = servicio.sumar_meses(hoy, 1) - timedelta(days=4)
        assert servicio.tareas_diarias(s, ajustes.ajustes(), cerca)["cobros_afuera_nuevos"] == 1
        assert servicio.tareas_diarias(s, ajustes.ajustes(), cerca)["cobros_afuera_nuevos"] == 0
    pendientes = c.get("/api/cobros/panel").json()["cobros_pendientes"]
    assert [p["monto_texto"] for p in pendientes] == ["US$29"]


def test_transferencia_necesita_datos(entorno, monkeypatch):
    c, _, _ = entorno
    pedido = {**DATOS, "moneda": "EUR", "metodo": "transferencia", "pais": "España", "periodo": "anual"}
    assert c.post("/api/cobros/checkout", json=pedido).status_code == 503
    monkeypatch.setenv("DATOS_TRANSFERENCIA_EUR", "IBAN de prueba")
    r = c.post("/api/cobros/checkout", json=pedido).json()
    assert r["monto_texto"] == "€270" and r["instrucciones"]["datos_transferencia"] == "IBAN de prueba"


def test_modo_demo_sin_mercado_pago(entorno, monkeypatch):
    c, _, _ = entorno
    monkeypatch.setenv("MP_ACCESS_TOKEN", "")
    assert c.post("/api/cobros/checkout", json=DATOS).status_code == 503
    monkeypatch.setenv("COBROS_DEMO", "1")
    monkeypatch.setenv("AFIPSDK_ACCESS_TOKEN", "")
    r = c.post("/api/cobros/checkout", json=DATOS).json()
    assert r["ir_a"].endswith("&demo=1")
    estado = c.get(f"/api/cobros/estado/{r['suscripcion']}").json()
    assert estado["estado"] == "activa"
    f = c.get(f"/api/cobros/facturas/{estado['factura']}").json()
    assert f["estado"] == "simulada"


def test_factura_que_falla_se_reintenta(entorno):
    c, mp, afip = entorno
    afip.fallar = True
    c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    panel = c.get("/api/cobros/panel").json()
    assert panel["facturas_para_revisar"][0]["estado"] == "error"
    afip.fallar = False
    r = c.post("/api/cobros/tareas-diarias").json()
    assert r["facturas_reintentadas"] == 1
    assert c.get("/api/cobros/panel").json()["facturas_para_revisar"] == []


def test_cambio_de_precios_en_pesos(entorno, monkeypatch):
    c, mp, _ = entorno
    c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    monkeypatch.setenv("COBRO_MEDICION_ARS", "50000")
    assert c.post("/api/cobros/ajustar-precios").json()["cambiadas"] == 1
    assert mp.suscripciones["pre1"]["auto_recurring"]["transaction_amount"] == 50000


def test_validaciones(entorno):
    c, _, _ = entorno
    assert c.post("/api/cobros/checkout", json={**DATOS, "email": "no-es-mail"}).status_code == 422
    assert c.post("/api/cobros/checkout", json={**DATOS, "rubro": "autos"}).status_code == 422
    assert c.post("/api/cobros/checkout", json={**DATOS, "moneda": "USD"}).status_code == 422  # falta el país
    assert c.post("/api/cobros/checkout", json={**DATOS, "sitio": "spam"}).status_code == 400
    assert c.get("/api/cobros/opciones").json()["mercadopago"] is True


def test_boton_de_baja_y_arrepentimiento(entorno):
    c, mp, _ = entorno
    c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    r = c.post("/api/cobros/baja", json={"email": "ANA@ejemplo.com"})
    assert r.status_code == 201 and r.json()["codigo"].startswith("BAJA-")
    assert mp.suscripciones["pre1"]["status"] == "cancelled"
    assert c.get("/api/cobros/panel").json()["pedidos_para_revisar"] == []

    # Un mail sin plan también recibe código, y el pedido queda para revisar.
    r = c.post("/api/cobros/baja", json={"email": "nadie@ejemplo.com"})
    assert r.status_code == 201
    assert c.get("/api/cobros/panel").json()["pedidos_para_revisar"][0]["email"] == "nadie@ejemplo.com"

    # Arrepentimiento dentro de los 10 días: cancela y pide devolver la plata.
    c.post("/api/cobros/checkout", json={**DATOS, "email": "beto@ejemplo.com", "negocio": "Beto"})
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre2", 45000))
    r = c.post("/api/cobros/baja", json={"email": "beto@ejemplo.com", "tipo": "arrepentimiento"}).json()
    assert r["codigo"].startswith("ARR-") and mp.suscripciones["pre2"]["status"] == "cancelled"
    revisar = c.get("/api/cobros/panel").json()["pedidos_para_revisar"]
    assert any("Devolver" in (x["detalle"] or "") for x in revisar)


def test_mensaje_de_error_de_mercado_pago():
    import httpx as _httpx
    from app.cobros import mercadopago as mp
    from app.cobros.rutas import NO_RESPONDIO, mensaje_error_mp

    def err(codigo, cuerpo):
        return mp.ErrorMercadoPago(f"Mercado Pago respondió {codigo}: {cuerpo}")

    assert "WEB_URL" in mensaje_error_mp(err(400, '{"message":"Invalid value for back_url, must be a valid URL"}'))
    assert "no aceptó ese mail" in mensaje_error_mp(err(400, '{"message":"Invalid users involved","cause":"payer_email"}'))
    assert "no aceptó ese mail" in mensaje_error_mp(err(400, '{"message":"Both payer and collector must be real or test users"}'))
    assert "no pudo crear el pago con esa cuenta" in mensaje_error_mp(err(400, '{"message":"User bad request","status":400}'))
    assert mensaje_error_mp(err(503, "Service Unavailable")) == NO_RESPONDIO
    assert mensaje_error_mp(_httpx.ReadTimeout("timed out")) == NO_RESPONDIO
    assert mensaje_error_mp(err(400, '{"message":"Cannot pay an amount lower than 15"}')).startswith("Mercado Pago rechazó el pago")


def test_estado_publico_con_pago_rechazado_y_reintento(entorno):
    c, mp, _ = entorno
    salida = c.post("/api/cobros/checkout", json=DATOS).json()
    estado = c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()
    assert estado["estado"] == "pendiente" and estado["pagado"] is False and estado["rechazo"] is None
    assert estado["ir_a"] == salida["ir_a"] and estado["plan_id"] == "medicion"

    cobro = mp.cobrar("pre1", 22500, estado="rejected")
    mp.cobros[cobro]["payment"]["status_detail"] = "cc_rejected_insufficient_amount"
    estado = c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()
    assert estado["estado"] == "pendiente" and estado["pagado"] is False
    assert estado["rechazo"] == "La tarjeta no tiene saldo o límite suficiente."
    assert estado["ir_a"] == salida["ir_a"]  # puede reintentar con el mismo link

    mp.cobrar("pre1", 22500)
    estado = c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()
    assert estado["estado"] == "activa" and estado["pagado"] is True
    assert estado["rechazo"] is None and estado["ir_a"] is None and estado["factura"]


def test_mail_no_aceptado_va_por_plan_y_entra_por_webhook(entorno):
    c, mp, _ = entorno
    mp.rechazar_mail = True
    mp.plan_no_deja_cambiar_suscripcion = True
    r = c.post("/api/cobros/checkout", json=DATOS)
    assert r.status_code == 201, r.text  # sin error a la vista: va por plan
    salida = r.json()
    assert salida["ir_a"] == "https://www.mercadopago.com.ar/subscriptions/checkout?preapproval_plan_id=plan1"
    plan = mp.planes["plan1"]
    assert plan["back_url"] == f"https://aparece.com.ar/contratar/listo/?s={salida['suscripcion']}"
    assert plan["auto_recurring"]["transaction_amount"] == 22500 and plan["external_reference"] == salida["suscripcion"]
    estado = c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()
    assert estado["estado"] == "pendiente" and estado["ir_a"] == salida["ir_a"]

    # El cliente paga con su cuenta; el preapproval llega sin external_reference: se encuentra por el plan.
    pid = mp.suscribirse_al_plan("plan1", con_referencia=False)
    mp.cobrar(pid, 22500)
    r = _webhook(c, "subscription_preapproval", pid)
    assert r.status_code == 200 and r.json()["resultado"] == "activa"
    estado = c.get(f"/api/cobros/estado/{salida['suscripcion']}").json()
    assert estado["estado"] == "activa" and estado["pagado"] is True and estado["factura"]
    # Promo: la suscripción del plan no deja cambiar el monto, así que sube el plan al precio de lista.
    assert mp.planes["plan1"]["auto_recurring"]["transaction_amount"] == 45000

    # La baja cancela la suscripción y el plan (que nadie más se suscriba con ese link).
    panel = c.get("/api/cobros/panel").json()
    sid = panel["clientes"][0]["suscripciones"][0]["id"]
    assert c.post(f"/api/cobros/suscripciones/{sid}/baja").status_code == 200
    assert mp.suscripciones[pid]["status"] == "cancelled" and mp.planes["plan1"]["status"] == "cancelled"


def test_plan_vuelve_con_preapproval_id_o_se_busca_solo(entorno):
    c, mp, _ = entorno
    mp.rechazar_mail = True
    a = c.post("/api/cobros/checkout", json=DATOS).json()
    b = c.post("/api/cobros/checkout", json={**DATOS, "negocio": "Otro Café"}).json()

    # a: vuelve de Mercado Pago con ?preapproval_id=… (el de otro plan no se acepta).
    pb = mp.suscribirse_al_plan("plan2")
    mp.cobrar(pb, 22500)
    # Un preapproval de otro plan (ya pagado) no da de alta a esta suscripción.
    assert c.get(f"/api/cobros/estado/{a['suscripcion']}?preapproval_id={pb}").json()["estado"] == "pendiente"
    pa = mp.suscribirse_al_plan("plan1")
    mp.cobrar(pa, 22500)
    assert c.get(f"/api/cobros/estado/{a['suscripcion']}?preapproval_id={pa}").json()["estado"] == "activa"

    # b: sin preapproval_id ni webhook, la página que pregunta lo encuentra buscando por el plan.
    assert c.get(f"/api/cobros/estado/{b['suscripcion']}").json()["estado"] == "activa"


def test_error_que_no_es_400_no_va_por_plan(entorno, monkeypatch):
    c, mp, _ = entorno
    from app.cobros import mercadopago

    def caido(req):
        return httpx.Response(503, json={"message": "unavailable"})

    monkeypatch.setattr(mercadopago, "transporte", httpx.MockTransport(caido))
    r = c.post("/api/cobros/checkout", json=DATOS)
    assert r.status_code == 502 and "no respondió" in r.json()["detail"] and not mp.planes


# --- Alta repetida, altas abandonadas, avisos de cobro, bienvenida y panel ---

def _mails(para: str) -> list[dict]:
    from app.cobros import avisos
    return [m for m in avisos.enviados if m["to"] == [para]]


def test_alta_repetida_con_plan_activo_da_409(entorno):
    c, mp, _ = entorno
    r = c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    # Mismo mail y negocio (con otras mayúsculas y espacios): no se crea otra suscripción.
    otra = {**DATOS, "email": "ANA@ejemplo.com", "negocio": " café del  bosque", "plan": "gestion"}
    r = c.post("/api/cobros/checkout", json=otra)
    assert r.status_code == 409
    assert "Ya tenés el plan Medición activo" in r.json()["detail"] and "WhatsApp" in r.json()["detail"]
    assert len(mp.suscripciones) == 1
    # Otro negocio del mismo mail sí puede contratar.
    assert c.post("/api/cobros/checkout", json={**DATOS, "negocio": "Café del Lago"}).status_code == 201


def test_alta_pendiente_igual_devuelve_el_mismo_link(entorno):
    c, mp, _ = entorno
    primera = c.post("/api/cobros/checkout", json=DATOS).json()
    segunda = c.post("/api/cobros/checkout", json=DATOS)
    assert segunda.status_code == 201
    assert segunda.json()["suscripcion"] == primera["suscripcion"] and segunda.json()["ir_a"] == primera["ir_a"]
    assert len(mp.suscripciones) == 1
    # Con plan propio (mail no aceptado) tampoco se crea otro plan.
    mp.rechazar_mail = True
    datos = {**DATOS, "email": "beto@ejemplo.com"}
    a = c.post("/api/cobros/checkout", json=datos).json()
    b = c.post("/api/cobros/checkout", json=datos).json()
    assert a["ir_a"] == b["ir_a"] and len(mp.planes) == 1
    # Otro período es otra alta.
    anual = c.post("/api/cobros/checkout", json={**DATOS, "periodo": "anual"}).json()
    assert anual["suscripcion"] != primera["suscripcion"]
    # Afuera: devuelve las mismas instrucciones, sin otro pedido de pago.
    afuera = {**DATOS, "email": "carla@ejemplo.com", "moneda": "USD", "metodo": "payoneer", "pais": "México"}
    x = c.post("/api/cobros/checkout", json=afuera).json()
    y = c.post("/api/cobros/checkout", json=afuera).json()
    assert x["suscripcion"] == y["suscripcion"] and y["instrucciones"]["metodo"] == "payoneer"
    assert len(c.get("/api/cobros/panel").json()["cobros_pendientes"]) == 1


def test_alta_pendiente_vieja_se_vence_y_se_cancela_en_mercado_pago(entorno):
    from datetime import datetime, timezone

    from app import db
    from app.cobros.modelos import Suscripcion
    c, mp, _ = entorno
    vieja = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    mp.rechazar_mail = True
    vieja_plan = c.post("/api/cobros/checkout", json={**DATOS, "email": "beto@ejemplo.com"}).json()["suscripcion"]
    mp.rechazar_mail = False
    nueva = c.post("/api/cobros/checkout", json={**DATOS, "email": "carla@ejemplo.com"}).json()["suscripcion"]
    with db.sesion() as s:
        for sid in (vieja, vieja_plan):
            s.get(Suscripcion, sid).creado = datetime.now(timezone.utc) - timedelta(days=8)
        s.commit()
    r = c.post("/api/cobros/tareas-diarias")
    assert r.status_code == 200 and r.json()["altas_vencidas"] == 2, r.json()
    assert mp.suscripciones["pre1"]["status"] == "cancelled" and mp.planes["plan1"]["status"] == "cancelled"
    assert c.get(f"/api/cobros/estado/{vieja}").json()["estado"] == "vencida"
    assert c.get(f"/api/cobros/estado/{nueva}").json()["estado"] == "pendiente"
    # Vencida, el mismo pedido crea un alta nueva en vez de devolver el link cancelado.
    otra = c.post("/api/cobros/checkout", json=DATOS).json()
    assert otra["suscripcion"] != vieja


def test_alta_vieja_que_pago_a_ultimo_momento_no_se_vence(entorno):
    from datetime import datetime, timezone

    from app import db
    from app.cobros.modelos import Suscripcion
    c, mp, _ = entorno
    sid = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    with db.sesion() as s:
        s.get(Suscripcion, sid).creado = datetime.now(timezone.utc) - timedelta(days=9)
        s.commit()
    mp.cobrar("pre1", 22500)  # el webhook no llegó
    assert c.post("/api/cobros/tareas-diarias").json()["altas_vencidas"] == 0
    assert c.get(f"/api/cobros/estado/{sid}").json()["estado"] == "activa"


def test_pago_rechazado_pausa_y_reactivacion_avisan_al_cliente(entorno):
    c, mp, _ = entorno
    sid = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    # Primer intento rechazado: mail con el motivo, el link para reintentar y el WhatsApp. Una sola vez.
    cobro = mp.cobrar("pre1", 22500, estado="rejected")
    mp.cobros[cobro]["payment"]["status_detail"] = "cc_rejected_insufficient_amount"
    _webhook(c, "subscription_authorized_payment", cobro)
    c.get(f"/api/cobros/estado/{sid}")
    mails = _mails("ana@ejemplo.com")
    assert len(mails) == 1 and mails[0]["subject"] == "No pudimos cobrar tu plan de Aparecé"
    assert "no tiene saldo o límite suficiente" in mails[0]["text"] and "preapproval_id=pre1" in mails[0]["text"] and "wa.me/" in mails[0]["text"]
    # Paga: bienvenida con la factura y el botón de baja.
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    bienvenida = _mails("ana@ejemplo.com")[-1]
    assert bienvenida["subject"] == "¡Bienvenido a Aparecé!"
    assert "https://aparece.com.ar/baja/" in bienvenida["text"] and "https://aparece.com.ar/factura/?id=" in bienvenida["text"]
    assert "Qué sigue" in bienvenida["text"] and "escribinos «baja»" not in bienvenida["text"]
    # Mercado Pago pausa la suscripción: mail de pausa con el motivo.
    rechazo = mp.cobrar("pre1", 45000, estado="rejected")
    mp.suscripciones["pre1"]["status"] = "paused"
    _webhook(c, "subscription_preapproval", "pre1")
    pausa = _mails("ana@ejemplo.com")[-1]
    assert pausa["subject"] == "Tu plan de Aparecé está pausado" and "wa.me/" in pausa["text"]
    assert sum(1 for m in _mails("ana@ejemplo.com") if "No pudimos cobrar" in m["subject"]) == 1
    # Se reactiva: otro mail.
    mp.cobros[rechazo]["payment"]["status"] = "approved"
    mp.suscripciones["pre1"]["status"] = "authorized"
    _webhook(c, "subscription_preapproval", "pre1")
    assert _mails("ana@ejemplo.com")[-1]["subject"] == "Tu plan de Aparecé volvió a estar activo"
    assert c.get(f"/api/cobros/estado/{sid}").json()["estado"] == "activa"


def test_sin_resend_no_sale_ningun_mail(entorno, monkeypatch):
    from app.cobros import avisos
    monkeypatch.setenv("RESEND_API_KEY", "")
    mandados = []
    monkeypatch.setattr(avisos, "transporte", httpx.MockTransport(lambda r: mandados.append(r) or httpx.Response(200)))
    c, mp, _ = entorno
    c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500, estado="rejected"))
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    assert mandados == [] and avisos.enviados == []


def test_panel_con_numeros_del_mes_promo_y_alertas(entorno, monkeypatch):
    c, mp, _ = entorno
    panel = c.get("/api/cobros/panel").json()
    assert panel["promo"] == {"cupos": 10, "usados": 0, "libres": 10}
    assert len(panel["alertas"]) == 1 and "MP_WEBHOOK_SECRETO" in panel["alertas"][0]  # el entorno de prueba no lo tiene
    c.post("/api/cobros/checkout", json=DATOS)
    _webhook(c, "subscription_authorized_payment", mp.cobrar("pre1", 22500))
    sin_pagar = c.post("/api/cobros/checkout", json={**DATOS, "email": "beto@ejemplo.com", "negocio": "Bar Beto"}).json()
    panel = c.get("/api/cobros/panel").json()
    assert panel["mes"] == {"altas": 1, "bajas": 0}
    assert panel["promo"] == {"cupos": 10, "usados": 1, "libres": 9}
    assert [p["id"] for p in panel["pendientes_de_pago"]] == [sin_pagar["suscripcion"]]
    assert panel["pendientes_de_pago"][0]["link"] == sin_pagar["ir_a"]
    afuera = {**DATOS, "email": "carla@ejemplo.com", "moneda": "USD", "metodo": "payoneer", "pais": "México"}
    c.post("/api/cobros/checkout", json=afuera)
    assert len(c.get("/api/cobros/panel").json()["pendientes_de_pago"]) == 1  # las de afuera van en su propia lista
    susc = panel["clientes"][0]["suscripciones"][0]["id"]
    c.post(f"/api/cobros/suscripciones/{susc}/baja")
    assert c.get("/api/cobros/panel").json()["mes"] == {"altas": 1, "bajas": 1}
    # Mercado Pago activo sin secreto del webhook ni facturación: dos avisos.
    monkeypatch.setenv("AFIPSDK_ACCESS_TOKEN", "")
    alertas = c.get("/api/cobros/panel").json()["alertas"]
    assert len(alertas) == 2 and "MP_WEBHOOK_SECRETO" in alertas[0] and "facturación" in alertas[1]
    monkeypatch.setenv("MP_WEBHOOK_SECRETO", "secreto")
    monkeypatch.setenv("AFIPSDK_ACCESS_TOKEN", "sdk-token")
    assert c.get("/api/cobros/panel").json()["alertas"] == []


# --- Flujo autorizado: suscripción creada con card_token_id (POST /preapproval, status authorized) ---

def _autorizar_con_tarjeta(sid: str) -> str:
    from app.cobros import mercadopago
    from app.cobros.ajustes import ajustes
    p = mercadopago.crear_suscripcion(ajustes(), referencia=sid, email="test_user_1@testuser.com", motivo="Aparecé",
                                      monto=22500, cada_meses=1, volver_a="https://aparece.com.ar/contratar/listo/",
                                      card_token="tok-prueba")
    assert p["status"] == "authorized" and "card_token_id" not in p
    return p["id"]


def test_autorizada_con_tarjeta_entra_por_estado_con_preapproval_id(entorno):
    c, mp, _ = entorno
    sid = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]  # pre1, pendiente (el del init_point)
    pre = _autorizar_con_tarjeta(sid)
    mp.cobrar(pre, 22500)
    e = c.get(f"/api/cobros/estado/{sid}?preapproval_id={pre}").json()
    assert e["estado"] == "activa" and e["pagado"] is True and e["factura"]
    assert c.get(f"/api/cobros/facturas/{e['factura']}").json()["estado"] in ("emitida", "simulada")
    assert mp.suscripciones[pre]["auto_recurring"]["transaction_amount"] == 45000  # después del primer pago
    assert mp.suscripciones["pre1"]["status"] == "cancelled"  # el link pendiente ya no sirve para otra suscripción


def test_autorizada_con_tarjeta_entra_por_webhook(entorno):
    c, mp, _ = entorno
    sid = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    pre = _autorizar_con_tarjeta(sid)
    r = _webhook(c, "subscription_authorized_payment", mp.cobrar(pre, 22500))
    assert r.json()["resultado"] == "activa"
    assert c.get(f"/api/cobros/estado/{sid}").json()["estado"] == "activa"
    assert mp.suscripciones[pre]["auto_recurring"]["transaction_amount"] == 45000


def test_preapproval_de_otra_alta_no_se_adopta(entorno):
    c, mp, _ = entorno
    mia = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    otra = c.post("/api/cobros/checkout", json={**DATOS, "email": "beto@ejemplo.com"}).json()["suscripcion"]
    pre = _autorizar_con_tarjeta(otra)
    mp.cobrar(pre, 22500)
    assert c.get(f"/api/cobros/estado/{mia}?preapproval_id={pre}").json()["estado"] == "pendiente"
    assert mp.suscripciones["pre1"]["status"] == "pending"


def test_autorizada_esperando_el_primer_cobro_no_se_vence(entorno):
    from datetime import datetime, timezone

    from app import db
    from app.cobros.modelos import Suscripcion
    c, mp, _ = entorno
    sid = c.post("/api/cobros/checkout", json=DATOS).json()["suscripcion"]
    mp.suscripciones["pre1"]["status"] = "authorized"  # autorizó; Mercado Pago todavía no cobró
    with db.sesion() as s:
        s.get(Suscripcion, sid).creado = datetime.now(timezone.utc) - timedelta(days=8)
        s.commit()
    assert c.post("/api/cobros/tareas-diarias").json()["altas_vencidas"] == 0
    assert mp.suscripciones["pre1"]["status"] == "authorized"
    assert c.get(f"/api/cobros/estado/{sid}").json()["estado"] == "pendiente"


# ---------- Afuera: link con tarjeta, «Ya pagué», recordatorios y pausa ----------

AFUERA = {**DATOS, "moneda": "USD", "pais": "México", "zona": "Polanco, CDMX"}


def _tareas(hoy):
    from app import db
    from app.cobros import ajustes, servicio
    with db.sesion() as s:
        return servicio.tareas_diarias(s, ajustes.ajustes(), hoy)


def test_afuera_elige_solo_el_medio_mas_rapido(entorno, monkeypatch):
    c, _, _ = entorno
    opciones = c.get("/api/cobros/opciones").json()
    assert opciones["tarjeta_usd"] is False
    r = c.post("/api/cobros/checkout", json=AFUERA).json()
    assert r["instrucciones"]["metodo"] == "payoneer"
    assert c.post("/api/cobros/checkout", json={**AFUERA, "metodo": "tarjeta", "email": "b@ejemplo.com"}).status_code == 503

    monkeypatch.setenv("LINK_TARJETA_USD", "https://pagos.ejemplo.com/aparece")
    monkeypatch.setenv("LINK_TARJETA_EUR", "javascript:alert(1)")  # no es https: no se usa
    opciones = c.get("/api/cobros/opciones").json()
    assert opciones["tarjeta_usd"] is True and opciones["tarjeta_eur"] is False
    r = c.post("/api/cobros/checkout", json={**AFUERA, "email": "c@ejemplo.com"}).json()
    i = r["instrucciones"]
    assert i["metodo"] == "tarjeta" and i["link_pago"] == "https://pagos.ejemplo.com/aparece"
    assert i["primer_pago"] is True and i["informado"] is False and i["referencia"] in i["pasos"][1]
    from app.cobros import avisos
    mail = [m for m in avisos.enviados if m["to"] == ["c@ejemplo.com"]][-1]
    assert "https://pagos.ejemplo.com/aparece" in mail["text"] and "/contratar/listo/?s=" in mail["text"]


def test_datos_de_transferencia_en_campos_para_copiar(entorno, monkeypatch):
    c, _, _ = entorno
    monkeypatch.setenv("DATOS_TRANSFERENCIA_EUR", "Titular: Valentino Prueba\\nIBAN: ES00 0000 0000\\nCuenta en euros")
    r = c.post("/api/cobros/checkout", json={**AFUERA, "moneda": "EUR", "pais": "España"}).json()
    i = r["instrucciones"]
    assert i["metodo"] == "transferencia"
    assert i["datos"] == [{"campo": "Titular", "valor": "Valentino Prueba"}, {"campo": "IBAN", "valor": "ES00 0000 0000"},
                          {"campo": "", "valor": "Cuenta en euros"}]


def test_ya_pague_avisa_y_queda_primero_en_el_panel(entorno):
    c, _, _ = entorno
    otro = c.post("/api/cobros/checkout", json={**AFUERA, "email": "otro@ejemplo.com", "negocio": "Otro"}).json()
    r = c.post("/api/cobros/checkout", json=AFUERA).json()
    from app.cobros import avisos
    avisos.enviados.clear()
    a = c.post(f"/api/cobros/aviso-de-pago/{r['suscripcion']}", json={"comprobante": "OP-123"})
    assert a.status_code == 200 and a.json()["instrucciones"]["informado"] is True
    asuntos = [m["subject"] for m in avisos.enviados]
    assert "Recibimos tu aviso de pago" in asuntos and any("Avisó que pagó" in x for x in asuntos)
    # Avisar dos veces no manda dos mails
    c.post(f"/api/cobros/aviso-de-pago/{r['suscripcion']}", json={})
    assert len(avisos.enviados) == 2
    pendientes = c.get("/api/cobros/panel").json()["cobros_pendientes"]
    assert pendientes[0]["negocio"] == AFUERA["negocio"] and pendientes[0]["comprobante"] == "OP-123"
    assert pendientes[0]["primer_pago"] is True and pendientes[1]["negocio"] == "Otro"
    estado = c.get(f"/api/cobros/estado/{r['suscripcion']}").json()
    assert estado["instrucciones"]["informado"] is True
    # En pesos no hay nada que avisar
    pesos = c.post("/api/cobros/checkout", json={**DATOS, "email": "p@ejemplo.com"}).json()
    assert c.post(f"/api/cobros/aviso-de-pago/{pesos['suscripcion']}", json={}).status_code == 409
    assert c.post("/api/cobros/aviso-de-pago/nada", json={}).status_code == 404
    assert otro["suscripcion"]


def test_recordatorios_y_pausa_de_afuera_y_reactivacion(entorno):
    c, _, _ = entorno
    r = c.post("/api/cobros/checkout", json=AFUERA).json()
    pago = c.get("/api/cobros/panel").json()["cobros_pendientes"][0]["id"]
    hoy = date.today()
    c.post(f"/api/cobros/pagos/{pago}/confirmar", json={"fecha": hoy.isoformat()})
    vence = servicio_sumar_meses(hoy, 1)
    from app.cobros import avisos
    assert _tareas(vence - timedelta(days=4))["cobros_afuera_nuevos"] == 1
    avisos.enviados.clear()
    assert _tareas(vence)["recordatorios_afuera"] == 1
    assert _tareas(vence)["recordatorios_afuera"] == 0  # una sola vez por nivel
    assert _tareas(vence + timedelta(days=3))["recordatorios_afuera"] == 1
    assert [m["subject"] for m in avisos.enviados] == ["Hoy vence tu pago de Aparecé (US$29)",
                                                       "Recordatorio: pago de Aparecé pendiente (US$29)"]
    assert _tareas(vence + timedelta(days=10))["pausadas_afuera"] == 1
    estado = c.get(f"/api/cobros/estado/{r['suscripcion']}").json()
    assert estado["estado"] == "pausada" and estado["instrucciones"]["monto_texto"] == "US$29"
    panel = c.get("/api/cobros/panel").json()
    nuevo = panel["cobros_pendientes"][0]
    assert nuevo["pausada"] is True and nuevo["atraso"] >= 0
    avisos.enviados.clear()
    c.post(f"/api/cobros/pagos/{nuevo['id']}/confirmar", json={"fecha": (vence + timedelta(days=11)).isoformat()})
    assert c.get(f"/api/cobros/estado/{r['suscripcion']}").json()["estado"] == "activa"
    assert "Tu plan de Aparecé volvió a estar activo" in [m["subject"] for m in avisos.enviados]


def test_si_avisó_que_pagó_no_se_le_recuerda_ni_se_pausa(entorno):
    c, _, _ = entorno
    r = c.post("/api/cobros/checkout", json=AFUERA).json()
    pago = c.get("/api/cobros/panel").json()["cobros_pendientes"][0]["id"]
    hoy = date.today()
    c.post(f"/api/cobros/pagos/{pago}/confirmar", json={"fecha": hoy.isoformat()})
    vence = servicio_sumar_meses(hoy, 1)
    _tareas(vence - timedelta(days=4))
    c.post(f"/api/cobros/aviso-de-pago/{r['suscripcion']}", json={})
    resumen = _tareas(vence + timedelta(days=12))
    assert resumen["recordatorios_afuera"] == 0 and resumen["pausadas_afuera"] == 0


def test_alta_de_afuera_abandonada_vence_a_los_14_dias(entorno):
    c, _, _ = entorno
    r = c.post("/api/cobros/checkout", json=AFUERA).json()
    avisada = c.post("/api/cobros/checkout", json={**AFUERA, "email": "z@ejemplo.com", "negocio": "Avisó"}).json()
    c.post(f"/api/cobros/aviso-de-pago/{avisada['suscripcion']}", json={})
    assert _tareas(date.today() + timedelta(days=15))["altas_vencidas"] == 1
    assert c.get(f"/api/cobros/estado/{r['suscripcion']}").json()["estado"] == "vencida"
    assert c.get(f"/api/cobros/estado/{avisada['suscripcion']}").json()["estado"] == "pendiente"
    negocios = [p["negocio"] for p in c.get("/api/cobros/panel").json()["cobros_pendientes"]]
    assert negocios == ["Avisó"]


def servicio_sumar_meses(d, meses):
    from app.cobros.servicio import sumar_meses
    return sumar_meses(d, meses)


def test_alta_sin_pagar_recibe_un_solo_recordatorio(entorno):
    c, _, _ = entorno
    r = c.post("/api/cobros/checkout", json=DATOS).json()
    afuera = c.post("/api/cobros/checkout", json={**AFUERA, "email": "f@ejemplo.com"}).json()
    from app import db
    from app.cobros.modelos import Suscripcion
    from app.cobros import avisos
    with db.sesion() as s:
        for x in s.query(Suscripcion).all():
            x.creado = x.creado - timedelta(days=2)
        s.commit()
    avisos.enviados.clear()
    assert _tareas(date.today())["altas_recordadas"] == 2
    assert _tareas(date.today())["altas_recordadas"] == 0
    textos = {m["to"][0]: m["text"] for m in avisos.enviados if "pendiente" in m["subject"]}
    assert "mercadopago.com.ar" in textos[DATOS["email"]] and f"?s={afuera['suscripcion']}" in textos["f@ejemplo.com"]
    assert r["suscripcion"]


def test_panel_muestra_lo_que_se_cobra_el_proximo_mes(entorno):
    c, mp, _ = entorno
    r = c.post("/api/cobros/checkout", json={**AFUERA}).json()
    pago = c.get("/api/cobros/panel").json()["cobros_pendientes"][0]["id"]
    c.post(f"/api/cobros/pagos/{pago}/confirmar", json={"fecha": date.today().isoformat()})
    assert c.get("/api/cobros/panel").json()["proximo_mes"] == {"USD": "US$29"}
    assert r["suscripcion"]


def test_pasos_de_transferencia_no_dicen_donde_estan_los_datos(entorno, monkeypatch):
    # En la web los datos de la cuenta van antes de los pasos y en el mail después: «de abajo» queda mal en uno.
    monkeypatch.setenv("DATOS_TRANSFERENCIA_EUR", "Titular: Cuenta de ejemplo\\nIBAN: ES00 0000 0000 0000")
    c, _, _ = entorno
    r = c.post("/api/cobros/checkout", json={**DATOS, "moneda": "EUR", "metodo": "transferencia", "pais": "España"})
    assert r.status_code == 201, r.text
    pasos = " ".join(r.json()["instrucciones"]["pasos"])
    assert "Transferí €13,50 a la cuenta de Aparecé que te pasamos acá." in pasos
    assert "abajo" not in pasos and "arriba" not in pasos
