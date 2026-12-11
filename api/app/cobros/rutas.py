"""Rutas de cobros: /api/cobros/…"""

import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..consultas import RUBROS
from ..db import Diagnostico, sesion
from ..seguridad import requiere_clave
from . import facturacion, mercadopago as mp, planes, servicio
from .ajustes import ajustes
from .modelos import Cliente, Factura, Pago, Pedido, Suscripcion

log = logging.getLogger("aparece.cobros")
router = APIRouter(prefix="/api/cobros", tags=["cobros"])

EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

NO_RESPONDIO = "Mercado Pago no respondió. Probá de nuevo en un rato o escribinos por WhatsApp."


def mensaje_error_mp(error: Exception | str) -> str:
    """Lo que ve el cliente cuando Mercado Pago no crea la suscripción, según lo que respondió."""
    texto = str(error)
    t = texto.lower()
    if isinstance(error, httpx.TimeoutException) or "timeout" in t or "timed out" in t:
        return NO_RESPONDIO
    codigo = re.search(r"respondió (\d{3})", texto)
    if codigo and codigo.group(1).startswith("5"):
        return NO_RESPONDIO
    if "back_url" in t:
        return ("Falta configurar la dirección de vuelta de Mercado Pago: WEB_URL tiene que ser una dirección "
                "pública con https. Escribinos por WhatsApp.")
    if "user bad request" in t:  # Mercado Pago no acepta la combinación de cuentas (vendedor y comprador)
        return ("Mercado Pago no pudo crear el pago con esa cuenta. Probá con otro mail de Mercado Pago o escribinos "
                "por WhatsApp y lo resolvemos.")
    if "payer" in t or "email" in t or "test user" in t:
        return "Mercado Pago no aceptó ese mail. Usá el mail de tu cuenta de Mercado Pago y probá de nuevo."
    if isinstance(error, httpx.HTTPError) and not codigo:
        return NO_RESPONDIO
    return "Mercado Pago rechazó el pago. Revisá los datos y probá de nuevo, o escribinos por WhatsApp."


class Checkout(BaseModel):
    plan: Literal["medicion", "gestion"]
    periodo: Literal["mensual", "anual"] = "mensual"
    moneda: Literal["ARS", "USD", "EUR"] = "ARS"
    metodo: Literal["tarjeta", "transferencia", "payoneer"] | None = None  # solo afuera
    negocio: str = Field(min_length=2, max_length=120)
    zona: str = Field(min_length=2, max_length=120)
    rubro: str = Field(min_length=2, max_length=40)
    nombre: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=200, pattern=EMAIL)
    whatsapp: str = Field(min_length=6, max_length=40)
    pais: str | None = Field(default=None, max_length=60)
    documento: str | None = Field(default=None, max_length=20, pattern=r"^[0-9.\- ]*$")
    condicion_iva: Literal["consumidor_final", "responsable_inscripto", "monotributo", "exento"] = "consumidor_final"
    razon_social: str | None = Field(default=None, max_length=200)
    domicilio: str | None = Field(default=None, max_length=200)
    sitio: str | None = None  # campo trampa para bots: las personas no lo ven


class PedidoBaja(BaseModel):
    tipo: Literal["baja", "arrepentimiento"] = "baja"
    email: str = Field(max_length=200, pattern=EMAIL)
    negocio: str | None = Field(default=None, max_length=120)
    sitio: str | None = None


class AvisoDePago(BaseModel):
    comprobante: str | None = Field(default=None, max_length=200)
    sitio: str | None = None


class Confirmacion(BaseModel):
    fecha: date | None = None


class Emision(BaseModel):
    numero: int = Field(gt=0)
    cae: str | None = Field(default=None, max_length=20)


def _arrancar_diagnosticos(s, tareas: BackgroundTasks) -> None:
    """Alta automática: el primer diagnóstico del cliente nuevo corre solo (salvo que tenga uno de hace poco)."""
    altas = s.info.pop("altas", [])
    if not altas or not ajustes().alta_diagnostico:
        return
    from ..main import _crear, _motores_validos  # acá adentro para no importar main al cargar este módulo
    from ..servicio import ejecutar
    from ..db import Local
    hace_poco = facturacion.hoy_ar() - timedelta(days=15)
    for local_id in altas:
        loc = s.get(Local, local_id)
        if loc is None or loc.rubro not in RUBROS:
            continue
        reciente = s.scalar(select(Diagnostico).where(Diagnostico.local_id == local_id).order_by(
            Diagnostico.creado.desc()).limit(1))
        if reciente is not None and reciente.creado.date() >= hace_poco:
            continue
        try:
            tareas.add_task(ejecutar, _crear(s, loc, _motores_validos(None)))
        except Exception as e:
            log.warning("No arrancó el diagnóstico del alta %s: %s", local_id, e)


def _estado_publico(susc: Suscripcion, rechazo: str | None = None) -> dict:
    aprobado = next((p for p in reversed(susc.pagos) if p.estado == "aprobado"), None)
    factura = aprobado.factura if aprobado else None
    pendiente_mp = susc.estado == "pendiente" and susc.metodo == "mercadopago"
    return {"estado": susc.estado, "plan": planes.NOMBRES[susc.plan], "plan_id": susc.plan, "periodo": susc.periodo,
            "moneda": susc.moneda, "metodo": susc.metodo, "negocio": susc.cliente.negocio,
            "pagado": aprobado is not None,
            "monto_texto": planes.formato(aprobado.monto if aprobado else susc.monto_actual, susc.moneda),  # type: ignore
            "proximo_cobro": susc.proximo_cobro.isoformat() if susc.proximo_cobro else None,
            # Para reintentar: el mismo link de Mercado Pago, mientras la suscripción siga sin pagar.
            "ir_a": susc.mp_link if pendiente_mp else None,
            "rechazo": rechazo if susc.estado == "pendiente" else None,
            "factura": factura.id if factura and factura.estado in ("emitida", "simulada") else None}


# ---------- Públicas ----------

@router.get("/opciones")
def opciones() -> dict:
    with sesion() as s:
        return {**servicio.opciones(s, ajustes()), "rubros": [{"id": k, "nombre": v["nombre"]} for k, v in
                                                               RUBROS.items()]}


@router.post("/checkout", status_code=201)
def checkout(datos: Checkout, tareas: BackgroundTasks) -> dict:
    if datos.sitio:
        raise HTTPException(400, "No se pudo procesar el pedido.")
    if datos.rubro not in RUBROS and datos.rubro != "otro":
        raise HTTPException(422, "Elegí un rubro de la lista.")
    if datos.moneda != "ARS" and not (datos.pais or "").strip():
        raise HTTPException(422, "Contanos en qué país está tu negocio.")
    with sesion() as s:
        try:
            salida = servicio.crear_checkout(s, datos.model_dump(), ajustes())
        except servicio.NoDisponible as e:
            raise HTTPException(503, str(e))
        except servicio.YaActiva as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))
        except (mp.ErrorMercadoPago, httpx.HTTPError) as e:
            log.warning("Checkout de Mercado Pago: %s", e)
            raise HTTPException(502, mensaje_error_mp(e))
        _arrancar_diagnosticos(s, tareas)
        return salida


@router.get("/estado/{susc_id}")
def estado(susc_id: str, tareas: BackgroundTasks, preapproval_id: str | None = None) -> dict:
    """La página /contratar/listo pregunta acá hasta que el pago entra. No muestra datos personales."""
    aj = ajustes()
    with sesion() as s:
        susc = s.get(Suscripcion, susc_id)
        if susc is None:
            raise HTTPException(404, "No existe esa suscripción")
        rechazos: list[str] = []
        if susc.metodo == "mercadopago" and susc.estado == "pendiente":
            try:
                if preapproval_id:  # vuelve de Mercado Pago con el id: se verifica que sea de esta alta
                    servicio.vincular_plan(s, susc, aj, preapproval_id)
                servicio.sincronizar(s, susc, aj, rechazos)
                _arrancar_diagnosticos(s, tareas)
            except (mp.ErrorMercadoPago, httpx.HTTPError) as e:
                log.warning("Sincronizar %s: %s", susc_id, e)
        salida = _estado_publico(susc, rechazos[-1] if rechazos else None)
        pendiente = servicio.pago_pendiente(susc)
        if susc.moneda != "ARS" and pendiente is not None:
            salida["instrucciones"] = servicio.instrucciones_afuera(susc, pendiente, aj)
        return salida


@router.post("/aviso-de-pago/{susc_id}")
def aviso_de_pago(susc_id: str, a: AvisoDePago) -> dict:
    """Botón «Ya pagué» de los clientes de afuera: avisa a Valentino para que confirme el pago en el panel."""
    if a.sitio:
        raise HTTPException(400, "No se pudo procesar el pedido.")
    aj = ajustes()
    with sesion() as s:
        susc = s.get(Suscripcion, susc_id)
        if susc is None:
            raise HTTPException(404, "No existe esa suscripción")
        try:
            pago = servicio.avisar_pago(s, susc, aj, a.comprobante)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True, "instrucciones": servicio.instrucciones_afuera(susc, pago, aj)}


@router.post("/mercadopago/webhook")
async def webhook_mercadopago(request: Request, tareas: BackgroundTasks) -> dict:
    """Mercado Pago avisa acá cuando se autoriza, se cobra, se pausa o se cancela una suscripción."""
    aj = ajustes()
    q = request.query_params
    try:
        cuerpo = await request.json()
    except Exception:
        cuerpo = {}
    data_id = q.get("data.id") or q.get("id") or str((cuerpo.get("data") or {}).get("id") or "")
    tipo = q.get("type") or q.get("topic") or cuerpo.get("type") or cuerpo.get("topic") or ""
    if aj.mp_webhook_secreto and not mp.firma_valida(aj.mp_webhook_secreto, request.headers.get("x-signature"),
                                                     request.headers.get("x-request-id"), data_id):
        raise HTTPException(401, "Firma inválida")
    if not data_id or not aj.mercadopago_listo:
        return {"ok": True, "resultado": "ignorado"}
    with sesion() as s:
        try:
            resultado = servicio.procesar_webhook(s, tipo, data_id, aj)
        except mp.ErrorMercadoPago as e:  # 502: Mercado Pago lo reintenta solo
            log.warning("Webhook %s %s: %s", tipo, data_id, e)
            raise HTTPException(502, "No se pudo leer el recurso en Mercado Pago")
        _arrancar_diagnosticos(s, tareas)
    return {"ok": True, "resultado": resultado}


@router.post("/baja", status_code=201)
def boton_de_baja(p: PedidoBaja) -> dict:
    """Botón de baja y de arrepentimiento: sin registrarse, con código en el momento. No dice si el mail existe."""
    if p.sitio:
        raise HTTPException(400, "No se pudo procesar el pedido.")
    with sesion() as s:
        pedido = servicio.pedir_baja(s, p.tipo, p.email, (p.negocio or "").strip() or None, ajustes())
        return {"codigo": pedido.codigo, "tipo": pedido.tipo, "creado": pedido.creado.isoformat()}


@router.get("/facturas/{factura_id}")
def ver_factura(factura_id: str) -> dict:
    """Pública por su link, como los informes: es la que se manda al cliente."""
    aj = ajustes()
    with sesion() as s:
        f = s.get(Factura, factura_id)
        if f is None or f.estado not in ("emitida", "simulada"):
            raise HTTPException(404, "No existe esa factura")
        return {"id": f.id, "tipo": f.tipo, "estado": f.estado, "punto_venta": f.punto_venta, "numero": f.numero,
                "cae": f.cae, "cae_vto": f.cae_vto.isoformat() if f.cae_vto else None, "fecha": f.fecha.isoformat(),
                "monto": f.monto, "moneda": f.moneda, "monto_texto": planes.formato(f.monto, f.moneda),  # type: ignore
                "concepto": f.datos.get("concepto"), "desde": f.datos.get("desde"), "hasta": f.datos.get("hasta"),
                "receptor": {k: f.datos.get("receptor", {}).get(k) for k in
                             ("nombre", "negocio", "documento", "condicion_iva", "pais", "domicilio")},
                "emisor": {"nombre": aj.emisor_nombre, "cuit": aj.afip_cuit, "domicilio": aj.emisor_domicilio,
                           "inicio_actividades": aj.emisor_inicio, "condicion": "Responsable Monotributo"},
                "qr": f.datos.get("qr") or (facturacion.qr_arca(f, aj.afip_cuit) if f.tipo == "C" else None)}


# ---------- Panel (con clave) ----------

def _susc_panel(x: Suscripcion) -> dict:
    return {"id": x.id, "plan": planes.NOMBRES[x.plan], "periodo": x.periodo, "moneda": x.moneda,
            "metodo": x.metodo, "estado": x.estado, "monto_actual": x.monto_actual,
            "monto_texto": planes.formato(x.monto_actual, x.moneda),  # type: ignore[arg-type]
            "promo": x.promo, "proximo_cobro": x.proximo_cobro.isoformat() if x.proximo_cobro else None,
            "creado": x.creado.isoformat(), "mp": bool(x.mp_preapproval_id)}


def _factura_panel(f: Factura) -> dict:
    return {"id": f.id, "tipo": f.tipo, "estado": f.estado, "origen": f.origen, "numero": f.numero,
            "punto_venta": f.punto_venta, "fecha": f.fecha.isoformat(), "monto": f.monto, "moneda": f.moneda,
            "monto_texto": planes.formato(f.monto, f.moneda), "error": f.error, "datos": f.datos}  # type: ignore


@router.get("/panel", dependencies=[Depends(requiere_clave)])
def panel() -> dict:
    aj = ajustes()
    with sesion() as s:
        clientes = s.scalars(select(Cliente).where(Cliente.estado != "pendiente").order_by(Cliente.creado.desc())).all()
        pendientes = s.scalars(select(Pago).where(Pago.estado == "pendiente").order_by(Pago.desde)).all()
        facturas = s.scalars(select(Factura).where(Factura.estado.in_(("pendiente", "error")))
                             .order_by(Factura.creado)).all()
        ultimas = s.scalars(select(Factura).where(Factura.estado.in_(("emitida", "simulada")))
                            .order_by(Factura.creado.desc()).limit(20)).all()
        pedidos = s.scalars(select(Pedido).where(Pedido.estado == "revisar").order_by(Pedido.creado.desc())
                            .limit(30)).all()
        # Solo Mercado Pago: las de afuera ya están en «Cobros de afuera por confirmar».
        sin_pagar = s.scalars(select(Suscripcion).where(Suscripcion.estado == "pendiente",
                                                        Suscripcion.metodo == "mercadopago")
                              .order_by(Suscripcion.creado.desc())).all()
        hoy = facturacion.hoy_ar()
        inicio_mes = datetime(hoy.year, hoy.month, 1, 3, tzinfo=timezone.utc)  # 00:00 de Argentina (UTC-3)

        def en_el_mes(d: datetime | None) -> bool:
            return d is not None and (d if d.tzinfo else d.replace(tzinfo=timezone.utc)) >= inicio_mes

        usadas = servicio.promo_usadas(s)
        alertas = []
        if aj.mercadopago_listo and not aj.mp_webhook_secreto:
            alertas.append("Mercado Pago está activo sin MP_WEBHOOK_SECRETO: cualquiera puede mandar avisos falsos al "
                           "webhook. Copiá la clave secreta de Webhooks en Mercado Pago y ponela en Render.")
        if aj.mercadopago_listo and aj.facturacion != "afipsdk":
            alertas.append("Mercado Pago está activo sin facturación: las facturas salen simuladas. Completá "
                           "AFIPSDK_ACCESS_TOKEN y AFIP_CUIT en Render antes de cobrar de verdad.")
        mensual: dict[str, float] = {}
        for c in clientes:
            for x in c.suscripciones:
                if x.estado == "activa":
                    mensual[x.moneda] = mensual.get(x.moneda, 0) + x.monto_lista / planes.MESES[x.periodo]
        return {
            "configuracion": {"mercadopago": aj.mercadopago_listo, "demo": aj.demo, "facturacion": aj.facturacion,
                              "entorno_arca": aj.afip_entorno, "avisos_por_mail": bool(aj.resend_api_key)},
            "alertas": alertas,
            "activos": sum(1 for c in clientes if c.estado == "activo"),
            "mes": {"altas": sum(1 for c in clientes if en_el_mes(c.alta)),
                    "bajas": sum(1 for c in clientes if c.estado == "baja" and en_el_mes(c.baja))},
            "promo": {"cupos": aj.promo_cupos, "usados": usadas, "libres": max(aj.promo_cupos - usadas, 0)},
            "pendientes_de_pago": [{"id": x.id, "negocio": x.cliente.negocio, "email": x.cliente.email,
                                    "whatsapp": x.cliente.whatsapp, "plan": planes.NOMBRES[x.plan],
                                    "periodo": x.periodo, "metodo": x.metodo,
                                    "monto_texto": planes.formato(x.monto_actual, x.moneda),  # type: ignore
                                    "creado": x.creado.isoformat(), "link": x.mp_link} for x in sin_pagar],
            "ingreso_mensual": {k: planes.formato(round(v, 2), k) for k, v in mensual.items()},  # type: ignore
            "proximo_mes": {k: planes.formato(round(v, 2), k)  # type: ignore[arg-type]
                                 for k, v in servicio.proximos_cobros(s, hoy).items()},
            "clientes": [{"id": c.id, "negocio": c.negocio, "zona": c.zona, "nombre": c.nombre, "email": c.email,
                          "whatsapp": c.whatsapp, "pais": c.pais, "estado": c.estado, "local_id": c.local_id,
                          "alta": c.alta.isoformat() if c.alta else None,
                          "suscripciones": [_susc_panel(x) for x in c.suscripciones]} for c in clientes],
            # Primero los que avisaron que pagaron: son los que hay que mirar en la cuenta.
            "cobros_pendientes": [{"id": p.id, "negocio": p.suscripcion.cliente.negocio,
                                   "nombre": p.suscripcion.cliente.nombre,
                                   "email": p.suscripcion.cliente.email, "whatsapp": p.suscripcion.cliente.whatsapp,
                                   "pais": p.suscripcion.cliente.pais, "metodo": p.origen,
                                   "monto_texto": planes.formato(p.monto, p.moneda),  # type: ignore[arg-type]
                                   "vence": p.desde.isoformat(), "referencia": servicio.referencia(p.suscripcion),
                                   "primer_pago": p.suscripcion.estado == "pendiente",
                                   "pausada": p.suscripcion.estado == "pausada",
                                   "atraso": max((hoy - p.desde).days, 0),
                                   "informado": p.informado.isoformat() if p.informado else None,
                                   "comprobante": p.comprobante,
                                   "link": servicio.susc_link(p.suscripcion, aj)}
                                  for p in sorted(pendientes, key=lambda p: (p.informado is None, p.desde))
                                  if p.suscripcion.estado in ("pendiente", "activa", "pausada")],
            "facturas_para_revisar": [_factura_panel(f) for f in facturas],
            "facturas_recientes": [_factura_panel(f) for f in ultimas],
            "pedidos_para_revisar": [{"id": x.id, "tipo": x.tipo, "codigo": x.codigo, "email": x.email,
                                      "negocio": x.negocio, "creado": x.creado.isoformat(), "detalle": x.detalle}
                                     for x in pedidos],
        }


@router.post("/pedidos/{pedido_id}/resuelto", dependencies=[Depends(requiere_clave)])
def pedido_resuelto(pedido_id: str) -> dict:
    with sesion() as s:
        x = s.get(Pedido, pedido_id)
        if x is None:
            raise HTTPException(404, "No existe ese pedido")
        x.estado = "resuelta"
        s.commit()
        return {"ok": True}


@router.post("/pagos/{pago_id}/confirmar", dependencies=[Depends(requiere_clave)])
def confirmar(pago_id: str, c: Confirmacion, tareas: BackgroundTasks) -> dict:
    with sesion() as s:
        pago = s.get(Pago, pago_id)
        if pago is None:
            raise HTTPException(404, "No existe ese cobro")
        if pago.origen == "mercadopago":
            raise HTTPException(409, "Los cobros de Mercado Pago se confirman solos.")
        servicio.confirmar_pago_afuera(s, pago, ajustes(), c.fecha)
        _arrancar_diagnosticos(s, tareas)
        return {"ok": True, "factura": pago.factura.id if pago.factura else None}


@router.post("/facturas/{factura_id}/emitida", dependencies=[Depends(requiere_clave)])
def factura_emitida(factura_id: str, e: Emision) -> dict:
    with sesion() as s:
        f = s.get(Factura, factura_id)
        if f is None:
            raise HTTPException(404, "No existe esa factura")
        if f.tipo != "E":
            raise HTTPException(409, "Las Facturas C salen solas: si fallaron, se reintentan cada día.")
        facturacion.marcar_emitida(f, e.numero, e.cae)
        s.commit()
        return _factura_panel(f)


@router.post("/suscripciones/{susc_id}/baja", dependencies=[Depends(requiere_clave)])
def baja(susc_id: str) -> dict:
    with sesion() as s:
        susc = s.get(Suscripcion, susc_id)
        if susc is None:
            raise HTTPException(404, "No existe esa suscripción")
        try:
            servicio.dar_de_baja(s, susc, ajustes())
        except mp.ErrorMercadoPago as e:
            raise HTTPException(502, f"Mercado Pago no la canceló: {e}")
        s.commit()
        return _susc_panel(susc)


@router.post("/tareas-diarias", dependencies=[Depends(requiere_clave)])
def tareas_diarias(tareas: BackgroundTasks) -> dict:
    """La llama el cron (GitHub Actions) una vez por día."""
    with sesion() as s:
        resumen = servicio.tareas_diarias(s, ajustes())
        _arrancar_diagnosticos(s, tareas)
        return resumen


@router.post("/ajustar-precios", dependencies=[Depends(requiere_clave)])
def ajustar_precios() -> dict:
    with sesion() as s:
        return servicio.ajustar_precios_ars(s, ajustes())
