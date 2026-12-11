"""Lógica de cobros: checkout, pagos, altas, bajas, cobros de afuera y tareas diarias."""

import calendar
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select

from ..db import buscar_o_crear_local
from . import avisos, facturacion, mercadopago as mp, planes
from .ajustes import AjustesCobros
from .facturacion import hoy_ar
from .modelos import Cliente, Factura, Pago, Suscripcion

log = logging.getLogger("aparece.cobros")

METODOS_AFUERA = ("payoneer", "transferencia")
DIAS_AVISO_AFUERA = 5  # el pedido de pago de afuera sale 5 días antes del vencimiento


class NoDisponible(Exception):
    """El medio de pago elegido todavía no está configurado."""


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def sumar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    anio, mes = d.year + m // 12, m % 12 + 1
    return date(anio, mes, min(d.day, calendar.monthrange(anio, mes)[1]))


def referencia(susc: Suscripcion) -> str:
    """Código corto para que el cliente ponga en la transferencia: APA-1A2B3C."""
    return f"APA-{susc.id[:6].upper()}"


class YaActiva(Exception):
    """El mismo mail y negocio ya tienen un plan activo (o pausado)."""


def _con_zona(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def promo_usadas(s) -> int:
    """Cupos de la promo usados: suscripciones con promo que ya pagaron."""
    return s.scalar(select(func.count(func.distinct(Suscripcion.id))).join(Pago)
                    .where(Suscripcion.promo.is_(True), Pago.estado == "aprobado")) or 0


def promo_disponible(s, aj: AjustesCobros) -> bool:
    """Quedan lugares de la promo de los primeros clientes: cuentan los que ya pagaron con promo."""
    return promo_usadas(s) < aj.promo_cupos


def _whatsapp(aj: AjustesCobros) -> str:
    return f"https://wa.me/{aj.whatsapp}"


def _mismo_negocio(a: str, b: str) -> bool:
    return " ".join(a.lower().split()) == " ".join(b.lower().split())


def _repetida(s, d: dict, metodo: str, aj: AjustesCobros) -> dict | None:
    """Alta repetida: si ya tiene el plan activo, YaActiva; si hay una igual pendiente de menos de 7 días, su salida."""
    previas = [x for x in s.scalars(select(Suscripcion).join(Cliente)
                                    .where(func.lower(Cliente.email) == d["email"].strip().lower())
                                    .order_by(Suscripcion.creado.desc())).all()
               if _mismo_negocio(x.cliente.negocio, d["negocio"])]
    activa = next((x for x in previas if x.estado in ("activa", "pausada")), None)
    if activa is not None:
        raise YaActiva(f"Ya tenés el plan {planes.NOMBRES[activa.plan]} activo para {activa.cliente.negocio}. "
                       "Si querés cambiarlo o sumar otro, escribinos por WhatsApp.")
    hace_una_semana = _ahora() - timedelta(days=7)
    igual = next((x for x in previas if x.estado == "pendiente" and x.metodo == metodo and x.plan == d["plan"]
                  and x.periodo == d["periodo"] and x.moneda == d["moneda"]
                  and _con_zona(x.creado) > hace_una_semana), None)
    if igual is None:
        return None
    salida = {"suscripcion": igual.id, "monto": igual.monto_actual,
              "monto_texto": planes.formato(igual.monto_actual, igual.moneda),  # type: ignore[arg-type]
              "promo": igual.promo, "lista_texto": planes.formato(igual.monto_lista, igual.moneda),  # type: ignore
              "repetida": True}
    if igual.mp_link:
        return {**salida, "ir_a": igual.mp_link}
    pendiente = next((p for p in igual.pagos if p.estado == "pendiente"), None)
    if pendiente is not None:
        return {**salida, "instrucciones": instrucciones_afuera(igual, pendiente.monto, aj)}
    return None


def opciones(s, aj: AjustesCobros) -> dict:
    """Qué medios de pago están andando, para que la web muestre solo esos."""
    return {
        "mercadopago": aj.mercadopago_listo or aj.demo,
        "demo": aj.demo and not aj.mercadopago_listo,
        "payoneer": True,  # el pedido de pago lo manda Valentino desde Payoneer
        "transferencia_usd": bool(aj.datos_transferencia_usd),
        "transferencia_eur": bool(aj.datos_transferencia_eur),
        "promo": promo_disponible(s, aj),
    }


def instrucciones_afuera(susc: Suscripcion, monto: float, aj: AjustesCobros) -> dict:
    cliente = susc.cliente
    texto_monto = planes.formato(monto, susc.moneda)  # type: ignore[arg-type]
    if susc.metodo == "payoneer":
        pasos = [f"Te mandamos un pedido de pago de Payoneer por {texto_monto} a {cliente.email}.",
                 "Lo podés pagar con tarjeta o transferencia desde el mismo mail."]
        if aj.payoneer_link:
            pasos.append(f"Si querés pagar ahora, también podés hacerlo acá: {aj.payoneer_link}")
        datos = ""
    else:
        datos = aj.datos_transferencia_usd if susc.moneda == "USD" else aj.datos_transferencia_eur
        pasos = [f"Transferí {texto_monto} a esta cuenta y poné la referencia {referencia(susc)}.",
                 "Cuando la recibimos te damos de alta y te mandamos la factura."]
    return {"metodo": susc.metodo, "monto": monto, "moneda": susc.moneda, "monto_texto": texto_monto,
            "referencia": referencia(susc), "pasos": pasos, "datos_transferencia": datos}


# ---------- Checkout ----------

def crear_checkout(s, d: dict, aj: AjustesCobros) -> dict:
    """d trae plan, periodo, moneda, metodo (afuera) y los datos del cliente. Devuelve a dónde ir o qué hacer."""
    plan, periodo, moneda = d["plan"], d["periodo"], d["moneda"]
    if moneda == "ARS":
        if aj.mercadopago_listo:
            metodo = "mercadopago"
        elif aj.demo:
            metodo = "demo"
        else:
            raise NoDisponible("Todavía no estamos cobrando online en pesos. Escribinos por WhatsApp.")
    else:
        metodo = d.get("metodo") or "payoneer"
        if metodo not in METODOS_AFUERA:
            raise ValueError("Elegí Payoneer o transferencia.")
        if metodo == "transferencia" and not (aj.datos_transferencia_usd if moneda == "USD"
                                               else aj.datos_transferencia_eur):
            raise NoDisponible(f"Todavía no tenemos cuenta para transferencias en {moneda}. Elegí Payoneer.")

    ya = _repetida(s, d, metodo, aj)
    if ya is not None:
        return ya
    con_promo = periodo == "mensual" and promo_disponible(s, aj)
    lista = planes.precio(plan, periodo, moneda, aj)
    primero = planes.primer_cobro(plan, periodo, moneda, aj, con_promo)
    cliente = Cliente(negocio=d["negocio"], zona=d["zona"], rubro=d["rubro"], nombre=d["nombre"], email=d["email"],
                      whatsapp=d["whatsapp"], pais=d.get("pais") or ("Argentina" if moneda == "ARS" else ""),
                      documento=d.get("documento") or None,
                      condicion_iva=d.get("condicion_iva") or "consumidor_final",
                      razon_social=d.get("razon_social") or None, domicilio=d.get("domicilio") or None)
    s.add(cliente)
    s.flush()
    susc = Suscripcion(cliente_id=cliente.id, plan=plan, periodo=periodo, moneda=moneda, metodo=metodo,
                       monto_lista=lista, monto_actual=primero, promo=con_promo)
    susc.cliente = cliente
    s.add(susc)
    s.flush()
    salida = {"suscripcion": susc.id, "monto": primero, "monto_texto": planes.formato(primero, moneda),
              "promo": con_promo, "lista_texto": planes.formato(lista, moneda)}
    volver = f"{aj.web_url}/contratar/listo/?s={susc.id}"

    if metodo == "mercadopago":
        datos_mp = dict(referencia=susc.id, motivo=planes.detalle(plan, periodo), monto=primero,
                        cada_meses=planes.MESES[periodo], volver_a=volver)
        try:
            r = mp.crear_suscripcion(aj, email=cliente.email, **datos_mp)
            susc.mp_preapproval_id, susc.mp_link = str(r["id"]), r.get("init_point")
        except mp.ErrorMercadoPago as e:
            if e.estado != 400:
                raise
            # Mercado Pago no aceptó el mail: plan propio, sin mail. El cliente entra con su cuenta. Sin error a la vista.
            log.info("Suscripción %s con mail no aceptado (%s): va por plan", susc.id, e)
            r = mp.crear_plan(aj, **datos_mp)
            susc.mp_plan_id, susc.mp_link = str(r["id"]), r.get("init_point")
        s.commit()
        return {**salida, "ir_a": susc.mp_link}
    if metodo == "demo":  # simula el pago entero: no se cobra nada y la factura sale marcada como simulada
        registrar_pago(s, susc, aj, origen="demo", externo_id=None, monto=primero, fecha=hoy_ar())
        s.commit()
        return {**salida, "ir_a": volver + "&demo=1"}

    # Afuera: el primer cobro queda pendiente hasta que llega la plata.
    hoy = hoy_ar()
    meses = planes.MESES[periodo]
    s.add(Pago(suscripcion_id=susc.id, origen=metodo, monto=primero, moneda=moneda, desde=hoy,
               hasta=sumar_meses(hoy, meses) - timedelta(days=1), avisado=_ahora()))
    s.commit()
    inst = instrucciones_afuera(susc, primero, aj)
    _avisar_cobro_afuera(susc, primero, inst, aj, primero_vez=True)
    return {**salida, "instrucciones": inst}


def _avisar_cobro_afuera(susc: Suscripcion, monto: float, inst: dict, aj: AjustesCobros, primero_vez: bool) -> None:
    c = susc.cliente
    texto = "\n".join(inst["pasos"])
    if inst["datos_transferencia"]:
        texto += "\n\n" + inst["datos_transferencia"]
    avisos.enviar(aj, c.email, "Tu pago de Aparecé" if primero_vez else "Próximo pago de Aparecé",
                  f"Hola {c.nombre},\n\n{texto}\n\nCualquier duda, escribinos por WhatsApp: https://wa.me/{aj.whatsapp}\n\n"
                  "Valentino, de Aparecé")
    if susc.metodo == "payoneer":
        avisos.al_admin(aj, "Mandar pedido de Payoneer",
                        f"{inst['monto_texto']} a {c.email} ({c.negocio}, {c.pais}), plan "
                        f"{planes.NOMBRES[susc.plan]} {susc.periodo}. Referencia {inst['referencia']}.")


# ---------- Pagos, altas y bajas ----------

def registrar_pago(s, susc: Suscripcion, aj: AjustesCobros, *, origen: str, externo_id: str | None, monto: float,
                   fecha: date) -> Pago:
    """Registra un pago aprobado (una sola vez por externo_id), da el alta, factura y saca la promo."""
    if externo_id:
        ya = s.scalar(select(Pago).where(Pago.externo_id == externo_id))
        if ya is not None:
            return ya
    pago = Pago(suscripcion_id=susc.id, origen=origen, externo_id=externo_id, monto=monto, moneda=susc.moneda,
                desde=fecha, hasta=fecha)
    pago.suscripcion = susc
    s.add(pago)
    s.flush()
    return aplicar_pago(s, pago, aj, fecha)


def aplicar_pago(s, pago: Pago, aj: AjustesCobros, fecha: date) -> Pago:
    susc = pago.suscripcion
    meses = planes.MESES[susc.periodo]
    primero = not any(p.estado == "aprobado" for p in susc.pagos if p.id != pago.id)
    if primero:
        pago.desde = fecha  # el primer período arranca cuando paga
    pago.hasta = sumar_meses(pago.desde, meses) - timedelta(days=1)
    pago.estado, pago.pagado = "aprobado", _ahora()
    susc.estado = "activa"
    susc.proximo_cobro = sumar_meses(pago.desde, meses)
    alta = primero and activar(s, susc.cliente, susc, aj)
    if susc.promo and susc.monto_actual < susc.monto_lista:
        sacar_promo(susc, aj)
    s.flush()
    facturacion.facturar(s, pago, aj)
    if alta:
        bienvenida(susc, pago, aj)  # después de facturar, para mandar el link a la factura
    return pago


def cambiar_monto_mp(aj: AjustesCobros, susc: Suscripcion, monto: float) -> None:
    """Cambia lo que cobra Mercado Pago. Si el alta fue por plan y la suscripción no acepta el cambio, cambia el plan."""
    if susc.metodo != "mercadopago":
        return
    if susc.mp_preapproval_id:
        try:
            mp.cambiar_monto(aj, susc.mp_preapproval_id, monto)
            return
        except mp.ErrorMercadoPago:
            if not susc.mp_plan_id:
                raise
    if susc.mp_plan_id:
        mp.cambiar_monto_plan(aj, susc.mp_plan_id, monto)


def _es_de(p: dict, susc: Suscripcion) -> bool:
    """El preapproval es de esta alta: trae su external_reference o es de su plan."""
    return p.get("external_reference") == susc.id or (
        bool(susc.mp_plan_id) and str(p.get("preapproval_plan_id") or "") == susc.mp_plan_id)


def adoptar(s, susc: Suscripcion, aj: AjustesCobros, p: dict) -> bool:
    """Pasa la suscripción al preapproval `p` si es de esta alta y corresponde: no tenía ninguno, o `p` está autorizado
    y el guardado no (por ejemplo, el del checkout quedó pendiente y el cliente autorizó otro, o se creó con tarjeta).
    El viejo pendiente se cancela, para que ese link no cree una segunda suscripción. True si cambió."""
    nuevo = str(p.get("id") or "")
    if not nuevo or nuevo == susc.mp_preapproval_id or not _es_de(p, susc):
        return False
    viejo = susc.mp_preapproval_id
    if viejo and p.get("status") not in ("authorized", "paused"):
        return False
    if viejo:
        try:
            if mp.ver_suscripcion(aj, viejo).get("status") in ("authorized", "paused"):
                return False  # el que ya teníamos sigue vivo: no se cambia
            mp.cancelar(aj, viejo)
        except Exception as e:  # cancelar el viejo es prolijidad: no frena el alta
            log.warning("No se pudo revisar o cancelar el preapproval viejo %s: %s", viejo, e)
    susc.mp_preapproval_id = nuevo
    s.commit()
    return True


def vincular_plan(s, susc: Suscripcion, aj: AjustesCobros, preapproval_id: str | None = None) -> bool:
    """Encuentra el preapproval que autorizó el cliente y lo guarda. Con `preapproval_id` (vuelta de Mercado Pago) lo
    verifica y lo adopta; sin él, en las altas por plan, busca entre las suscripciones del plan. True si hay uno."""
    if preapproval_id:
        p = mp.ver_suscripcion(aj, preapproval_id)
        if not _es_de(p, susc):
            return bool(susc.mp_preapproval_id)  # no es de esta alta
        adoptar(s, susc, aj, p)
        return bool(susc.mp_preapproval_id)
    if susc.mp_preapproval_id or not susc.mp_plan_id:
        return bool(susc.mp_preapproval_id)
    else:
        candidatos = mp.suscripciones_del_plan(aj, susc.mp_plan_id)
    if not candidatos:
        return False
    vivos = [c for c in candidatos if c.get("status") != "cancelled"] or candidatos
    elegido = sorted(vivos, key=lambda c: str(c.get("date_created", "")))[-1]
    susc.mp_preapproval_id = str(elegido["id"])
    s.commit()
    return True


def sacar_promo(susc: Suscripcion, aj: AjustesCobros) -> None:
    """Después del primer pago con 50%, el resto de los meses va a precio de lista."""
    if susc.metodo == "mercadopago" and (susc.mp_preapproval_id or susc.mp_plan_id):
        try:
            cambiar_monto_mp(aj, susc, susc.monto_lista)
        except Exception as e:  # se reintenta en las tareas diarias
            log.warning("No se pudo pasar a precio de lista la suscripción %s: %s", susc.id, e)
            return
    susc.monto_actual = susc.monto_lista


def activar(s, cliente: Cliente, susc: Suscripcion, aj: AjustesCobros) -> bool:
    """Alta en Aparecé: el cliente queda activo y unido a su local (el que se mide en el panel)."""
    if cliente.estado == "activo":
        return False
    local = buscar_o_crear_local(s, cliente.negocio.strip(), cliente.zona.strip(), cliente.rubro)
    cliente.local_id, cliente.estado, cliente.alta, cliente.baja = local.id, "activo", _ahora(), None
    s.info.setdefault("altas", []).append(local.id)  # la API arranca el primer diagnóstico después de guardar
    nombre_plan = planes.NOMBRES[susc.plan]
    avisos.al_admin(aj, f"Cliente nuevo: {cliente.negocio}",
                    f"{cliente.nombre} ({cliente.email}, WhatsApp {cliente.whatsapp}) contrató {nombre_plan} "
                    f"{susc.periodo} en {susc.moneda}. Zona: {cliente.zona}. Está en el panel, en Cobros.")
    return True


def bienvenida(susc: Suscripcion, pago: Pago, aj: AjustesCobros) -> bool:
    """Mail de bienvenida: qué sigue, la factura (si ya salió) y el botón de baja."""
    c = susc.cliente
    cobro = ("Mercado Pago te cobra solo cada " + ("año." if susc.periodo == "anual" else "mes.")
             if susc.metodo == "mercadopago" else "Antes de cada pago te mandamos por mail cómo pagar.")
    f = pago.factura
    factura = (f"Tu factura: {aj.web_url}/factura/?id={f.id}\n\n" if f is not None and f.estado in ("emitida", "simulada")
               else "")
    texto = (f"Hola {c.nombre},\n\n"
             f"Ya estás dado de alta en el plan {planes.NOMBRES[susc.plan]} {susc.periodo} para {c.negocio}.\n\n"
             "Qué sigue:\n"
             "1. En las próximas horas hábiles te escribimos por WhatsApp para arrancar.\n"
             "2. Preparamos la primera medición de tu negocio y te mandamos el informe.\n"
             f"3. {cobro} Te das de baja cuando quieras.\n\n"
             f"{factura}"
             f"Para darte de baja: {aj.web_url}/baja/ (sin registrarte; te damos un código en el momento).\n\n"
             f"Cualquier duda, escribinos por WhatsApp: {_whatsapp(aj)}\n\n"
             "Valentino, de Aparecé")
    return avisos.enviar(aj, c.email, "¡Bienvenido a Aparecé!", texto)


def _avisar_cobro_mp(susc: Suscripcion, aj: AjustesCobros, tipo: str, motivo: str | None = None) -> bool:
    """Mails al cliente de Mercado Pago: rechazado, pausada o reactivada. Sin RESEND_API_KEY no sale nada."""
    c = susc.cliente
    estado = f"{aj.web_url}/contratar/listo/?s={susc.id}"
    plan = f"tu plan {planes.NOMBRES[susc.plan]} para {c.negocio}"
    ayuda = f"Si necesitás ayuda, escribinos por WhatsApp: {_whatsapp(aj)}\n\nValentino, de Aparecé"
    if tipo == "rechazado":
        if susc.estado == "pendiente" and susc.mp_link:
            reintento = f"Podés probar de nuevo, con la misma tarjeta o con otra, acá: {susc.mp_link}"
        else:
            reintento = ("Mercado Pago lo vuelve a intentar en los próximos días. Si querés cambiar la tarjeta, entrá a "
                         "https://www.mercadopago.com.ar/subscriptions")
        asunto, cuerpo = "No pudimos cobrar tu plan de Aparecé", (
            f"Mercado Pago rechazó el pago de {plan}.\n\nMotivo: {motivo or 'el banco o Mercado Pago no lo aceptó.'}"
            f"\n\n{reintento}\n\nNo se te cobró nada por este intento.")
    elif tipo == "pausada":
        asunto, cuerpo = "Tu plan de Aparecé está pausado", (
            f"Mercado Pago pausó {plan} porque no pudo hacer el cobro."
            + (f"\n\nMotivo: {motivo}" if motivo else "")
            + "\n\nPara reactivarlo, entrá a https://www.mercadopago.com.ar/subscriptions y cambiá el medio de pago: "
              f"se reactiva solo. Podés ver el estado acá: {estado}")
    else:
        asunto, cuerpo = "Tu plan de Aparecé volvió a estar activo", (
            f"Mercado Pago reactivó {plan}: el cobro pasó y seguimos trabajando como siempre.\n\nEstado: {estado}")
    return avisos.enviar(aj, c.email, asunto, f"Hola {c.nombre},\n\n{cuerpo}\n\n{ayuda}")


def dar_de_baja(s, susc: Suscripcion, aj: AjustesCobros, *, desde_mercadopago: bool = False) -> Suscripcion:
    """Baja: no se cobra más. El servicio sigue hasta el final del período que ya pagó (proximo_cobro)."""
    if susc.estado == "cancelada":
        return susc
    if susc.metodo == "mercadopago" and not desde_mercadopago:
        if susc.mp_preapproval_id:
            mp.cancelar(aj, susc.mp_preapproval_id)
        if susc.mp_plan_id:  # el plan es solo de esta alta: que nadie más pueda suscribirse con ese link
            try:
                mp.cancelar_plan(aj, susc.mp_plan_id)
            except mp.ErrorMercadoPago as e:
                log.warning("No se pudo cancelar el plan %s: %s", susc.mp_plan_id, e)
    susc.estado, susc.cancelada = "cancelada", _ahora()
    for p in susc.pagos:  # los cobros de afuera que no se pagaron ya no corren
        if p.estado == "pendiente":
            p.estado = "rechazado"
    cliente = susc.cliente
    if cliente.estado == "activo" and not any(x.estado == "activa" for x in cliente.suscripciones if x.id != susc.id):
        cliente.estado, cliente.baja = "baja", _ahora()
        hasta = susc.proximo_cobro.strftime("%d/%m/%Y") if susc.proximo_cobro else "fin del período"
        avisos.al_admin(aj, f"Baja: {cliente.negocio}", f"Se dio de baja {cliente.nombre}. Tiene servicio hasta {hasta}.")
    elif cliente.estado == "pendiente":
        cliente.estado = "baja"
    return susc


# ---------- Mercado Pago ----------

def _fecha_mp(texto: str | None) -> date:
    if not texto:
        return hoy_ar()
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).date()
    except ValueError:
        return hoy_ar()


def sincronizar(s, susc: Suscripcion, aj: AjustesCobros, rechazos: list[str] | None = None) -> Suscripcion:
    """Trae de Mercado Pago el estado de la suscripción y sus cobros. Es la fuente de verdad: no el webhook.
    Si se pasa `rechazos`, le agrega el motivo del último cobro si fue rechazado (para mostrárselo al cliente)."""
    if susc.metodo == "mercadopago" and not susc.mp_preapproval_id and susc.mp_plan_id:
        vincular_plan(s, susc, aj)
    if susc.metodo != "mercadopago" or not susc.mp_preapproval_id:
        return susc
    antes = susc.estado
    p = mp.ver_suscripcion(aj, susc.mp_preapproval_id)
    cobros = sorted(mp.cobros_de(aj, susc.mp_preapproval_id), key=lambda c: str(c.get("date_created", "")))
    motivo = mp.motivo_rechazo(cobros[-1]) if cobros else None
    if rechazos is not None and motivo:
        rechazos.append(motivo)
    rechazo_nuevo = bool(motivo) and susc.mp_ultimo_rechazo != str(cobros[-1]["id"])
    if rechazo_nuevo:
        susc.mp_ultimo_rechazo = str(cobros[-1]["id"])
    for cobro in cobros:
        if mp.cobro_aprobado(cobro):
            monto = cobro.get("transaction_amount") or (cobro.get("payment") or {}).get("transaction_amount") or \
                susc.monto_actual
            registrar_pago(s, susc, aj, origen="mercadopago", externo_id=f"mp-{cobro['id']}", monto=float(monto),
                           fecha=_fecha_mp(cobro.get("debit_date") or cobro.get("date_created")))
    estado = p.get("status")
    if estado == "cancelled":
        dar_de_baja(s, susc, aj, desde_mercadopago=True)
    elif estado == "paused" and susc.estado == "activa":
        susc.estado = "pausada"
        avisos.al_admin(aj, f"Suscripción pausada: {susc.cliente.negocio}", "Mercado Pago la pausó (pago rechazado o "
                        "pausa del cliente). Mirá el panel de Mercado Pago.")
        _avisar_cobro_mp(susc, aj, "pausada", motivo)
        rechazo_nuevo = False  # el mail de pausa ya dice el motivo
    elif estado == "authorized" and susc.estado == "pausada":
        susc.estado = "activa"
    if antes == "pausada" and susc.estado == "activa":  # por el estado de Mercado Pago o porque entró un cobro
        _avisar_cobro_mp(susc, aj, "reactivada")
    if rechazo_nuevo and susc.estado in ("pendiente", "activa"):
        _avisar_cobro_mp(susc, aj, "rechazado", motivo)
    siguiente = p.get("next_payment_date")
    if siguiente and susc.estado == "activa":
        susc.proximo_cobro = _fecha_mp(siguiente)
    if susc.promo and susc.monto_actual < susc.monto_lista and any(x.estado == "aprobado" for x in susc.pagos):
        sacar_promo(susc, aj)
    s.commit()
    return susc


def procesar_webhook(s, tipo: str, data_id: str, aj: AjustesCobros) -> str:
    """Webhook de Mercado Pago: busca la suscripción y la sincroniza. Devuelve qué hizo (para el log)."""
    if tipo in ("subscription_preapproval", "preapproval"):
        preapproval_id = data_id
    elif tipo in ("subscription_authorized_payment", "authorized_payment"):
        preapproval_id = str(mp.ver_cobro(aj, data_id).get("preapproval_id") or "")
    else:
        return "ignorado"
    susc = s.scalar(select(Suscripcion).where(Suscripcion.mp_preapproval_id == preapproval_id))
    if susc is None:
        p = mp.ver_suscripcion(aj, preapproval_id) if preapproval_id else {}
        susc = s.get(Suscripcion, str(p.get("external_reference") or ""))
        if susc is None and p.get("preapproval_plan_id"):  # alta por plan sin external_reference
            susc = s.scalar(select(Suscripcion).where(Suscripcion.mp_plan_id == str(p["preapproval_plan_id"])))
        if susc is not None:
            adoptar(s, susc, aj, {**p, "id": preapproval_id})
    if susc is None:
        return "desconocida"
    sincronizar(s, susc, aj)
    return susc.estado


# ---------- Afuera y tareas de todos los días ----------

def confirmar_pago_afuera(s, pago: Pago, aj: AjustesCobros, fecha: date | None = None) -> Pago:
    """Llegó la plata de Payoneer o de la transferencia: se marca en el panel y sigue solo."""
    if pago.estado == "aprobado":
        return pago
    aplicar_pago(s, pago, aj, fecha or hoy_ar())
    s.commit()
    return pago


def generar_cobros_afuera(s, aj: AjustesCobros, hoy: date) -> list[Pago]:
    """Crea el pedido de pago del próximo período de cada cliente de afuera y avisa (a él y a Valentino)."""
    nuevos = []
    limite = hoy + timedelta(days=DIAS_AVISO_AFUERA)
    activas = s.scalars(select(Suscripcion).where(Suscripcion.moneda != "ARS", Suscripcion.estado == "activa",
                                                  Suscripcion.proximo_cobro <= limite)).all()
    for susc in activas:
        if any(p.desde == susc.proximo_cobro for p in susc.pagos):
            continue
        meses = planes.MESES[susc.periodo]
        pago = Pago(suscripcion_id=susc.id, origen=susc.metodo, monto=susc.monto_actual, moneda=susc.moneda,
                    desde=susc.proximo_cobro, hasta=sumar_meses(susc.proximo_cobro, meses) - timedelta(days=1),
                    avisado=_ahora())
        pago.suscripcion = susc
        s.add(pago)
        inst = instrucciones_afuera(susc, pago.monto, aj)
        inst["pasos"].insert(0, f"Vence el {susc.proximo_cobro.strftime('%d/%m/%Y')}.")
        _avisar_cobro_afuera(susc, pago.monto, inst, aj, primero_vez=False)
        nuevos.append(pago)
    s.commit()
    return nuevos


def vencer(s, susc: Suscripcion, aj: AjustesCobros) -> Suscripcion:
    """Alta que no se pagó en 7 días: se cancela su preapproval o su plan en Mercado Pago (que el link ya no sirva)."""
    if susc.mp_preapproval_id:
        mp.cancelar(aj, susc.mp_preapproval_id)
    if susc.mp_plan_id:
        mp.cancelar_plan(aj, susc.mp_plan_id)
    susc.estado = "vencida"
    s.commit()
    return susc


def tareas_diarias(s, aj: AjustesCobros, hoy: date | None = None) -> dict:
    """La llama un cron una vez por día: concilia Mercado Pago, pide los cobros de afuera y reintenta facturas."""
    hoy = hoy or hoy_ar()
    errores = []
    hace_una_semana = _ahora() - timedelta(days=7)
    mp_subs = s.scalars(select(Suscripcion).where(Suscripcion.metodo == "mercadopago",
                                                  Suscripcion.estado.in_(("pendiente", "activa", "pausada")))).all()
    sincronizadas = vencidas = 0
    for susc in mp_subs:
        if susc.estado == "pendiente" and _con_zona(susc.creado) < hace_una_semana:
            try:  # alta abandonada: si al final no pagó, se cancela en Mercado Pago y queda vencida
                sincronizar(s, susc, aj)
                if susc.estado == "pendiente" and not (
                        susc.mp_preapproval_id and mp.ver_suscripcion(aj, susc.mp_preapproval_id).get("status") == "authorized"):
                    vencer(s, susc, aj)  # autorizada esperando el primer cobro: no se toca
                    vencidas += 1
            except Exception as e:
                s.rollback()
                errores.append(f"Suscripción {susc.id}: {e}")
            continue
        try:
            sincronizar(s, susc, aj)
            sincronizadas += 1
        except Exception as e:
            s.rollback()
            errores.append(f"Suscripción {susc.id}: {e}")
    nuevos = generar_cobros_afuera(s, aj, hoy)
    reintentos = 0
    for f in s.scalars(select(Factura).where(Factura.tipo == "C", Factura.estado == "error",
                                             Factura.intentos < 6)).all():
        facturacion.facturar(s, f.pago, aj)
        reintentos += 1
    s.commit()
    vencidos = s.scalars(select(Pago).where(Pago.estado == "pendiente", Pago.moneda != "ARS",
                                            Pago.desde < hoy - timedelta(days=10))).all()
    return {"sincronizadas": sincronizadas, "altas_vencidas": vencidas, "cobros_afuera_nuevos": len(nuevos), "facturas_reintentadas": reintentos,
            "cobros_afuera_vencidos": len(vencidos), "errores": errores}


def ajustar_precios_ars(s, aj: AjustesCobros) -> dict:
    """Después de cambiar COBRO_*_ARS (cambio de precio), pasa las suscripciones mensuales en pesos al precio nuevo.

    El anual tiene precio fijo: no se toca. Los que todavía están en su mes de promo pasan al precio nuevo después.
    """
    cambiadas, errores = 0, []
    subs = s.scalars(select(Suscripcion).where(Suscripcion.moneda == "ARS", Suscripcion.periodo == "mensual",
                                               Suscripcion.estado.in_(("activa", "pausada")))).all()
    for susc in subs:
        nuevo = planes.precio(susc.plan, "mensual", "ARS", aj)  # type: ignore[arg-type]
        if susc.monto_lista == nuevo:
            continue
        en_promo = susc.monto_actual < susc.monto_lista
        susc.monto_lista = nuevo
        if en_promo:
            continue
        try:
            cambiar_monto_mp(aj, susc, nuevo)
            susc.monto_actual = nuevo
            cambiadas += 1
        except Exception as e:
            errores.append(f"Suscripción {susc.id}: {e}")
    s.commit()
    return {"cambiadas": cambiadas, "errores": errores}


# ---------- Botón de baja y de arrepentimiento ----------

DIAS_ARREPENTIMIENTO = 10


def pedir_baja(s, tipo: str, email: str, negocio: str | None, aj: AjustesCobros) -> "Pedido":
    """Da de baja sola cada suscripción activa de ese mail. Arrepentimiento: además, se devuelve lo pagado."""
    import secrets

    from .modelos import Pedido

    email = email.strip().lower()
    subs = s.scalars(select(Suscripcion).join(Cliente).where(func.lower(Cliente.email) == email,
                                                             Suscripcion.estado.in_(("activa", "pausada")))).all()
    if negocio:
        mismas = [x for x in subs if x.cliente.negocio.strip().lower() == negocio.strip().lower()]
        subs = mismas or subs
    pedido = Pedido(tipo=tipo, codigo=f"{'BAJA' if tipo == 'baja' else 'ARR'}-{secrets.token_hex(3).upper()}",
                    email=email, negocio=negocio, estado="resuelta")
    detalle = []
    for susc in subs:
        try:
            dar_de_baja(s, susc, aj)
            detalle.append(f"Cancelada {planes.NOMBRES[susc.plan]} {susc.periodo} de {susc.cliente.negocio}.")
        except Exception as e:
            pedido.estado = "revisar"
            detalle.append(f"No se pudo cancelar {susc.id}: {e}")
        if tipo == "arrepentimiento":
            primero = next((p for p in susc.pagos if p.estado == "aprobado"), None)
            if primero and primero.pagado and (_ahora() - (primero.pagado if primero.pagado.tzinfo else
                                                           primero.pagado.replace(tzinfo=timezone.utc))).days \
                    <= DIAS_ARREPENTIMIENTO:
                pedido.estado = "revisar"
                detalle.append(f"Devolver {planes.formato(primero.monto, primero.moneda)} ({primero.origen}) "  # type: ignore
                               "y hacer la nota de crédito.")
    if not subs:
        pedido.estado = "revisar"
        detalle.append("No encontramos un plan activo con ese mail.")
    pedido.detalle = "\n".join(detalle)
    s.add(pedido)
    s.commit()
    nombre = "baja" if tipo == "baja" else "arrepentimiento"
    avisos.enviar(aj, email, f"Recibimos tu pedido de {nombre}: {pedido.codigo}",
                  f"Hola,\n\nRecibimos tu pedido de {nombre}. Tu código es {pedido.codigo}.\n\n"
                  + ("Ya no se te va a cobrar más." if subs and pedido.estado == "resuelta" else
                     "Lo revisamos y te escribimos dentro de las 24 horas.")
                  + f"\n\nCualquier duda, escribinos por WhatsApp: https://wa.me/{aj.whatsapp}\n\nValentino, de Aparecé")
    avisos.al_admin(aj, f"Pedido de {nombre} {pedido.codigo} ({pedido.estado})", f"{email}\n{pedido.detalle}")
    return pedido
