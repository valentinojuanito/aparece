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

# tarjeta: link de cobro (Takenos, Payoneer u otro) que el cliente paga en el momento.
# transferencia: a la cuenta en dólares o euros. payoneer: pedido de pago que manda Valentino por mail.
METODOS_AFUERA = ("tarjeta", "transferencia", "payoneer")
DIAS_AVISO_AFUERA = 5  # el pedido de pago de afuera sale 5 días antes del vencimiento
DIAS_PAUSA_AFUERA = 10  # sin pagar 10 días después del vencimiento, la suscripción de afuera se pausa
DIAS_VENCE_ALTA_AFUERA = 14  # alta de afuera que no pagó ni avisó en 14 días: queda vencida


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
        return {**salida, "instrucciones": instrucciones_afuera(igual, pendiente, aj)}
    return None


def opciones(s, aj: AjustesCobros) -> dict:
    """Qué medios de pago están andando, para que la web muestre solo esos."""
    return {
        "mercadopago": aj.mercadopago_listo or aj.demo,
        "demo": aj.demo and not aj.mercadopago_listo,
        "payoneer": True,  # el pedido de pago lo manda Valentino desde Payoneer
        "tarjeta_usd": bool(aj.link_tarjeta_usd),
        "tarjeta_eur": bool(aj.link_tarjeta_eur),
        "transferencia_usd": bool(aj.datos_transferencia_usd),
        "transferencia_eur": bool(aj.datos_transferencia_eur),
        "promo": promo_disponible(s, aj),
    }


def metodo_afuera_por_defecto(moneda: str, aj: AjustesCobros) -> str:
    """El más rápido que esté andando: link con tarjeta, después transferencia y, si no, el pedido por Payoneer."""
    if aj.link_tarjeta(moneda):
        return "tarjeta"
    if aj.datos_transferencia(moneda):
        return "transferencia"
    return "payoneer"


def datos_en_campos(texto: str) -> list[dict]:
    """«Banco: Wise\nIBAN: ES12…» -> [{"campo": "Banco", "valor": "Wise"}, …], para copiar cada dato con un toque.

    Una línea sin «Campo: valor» va entera, sin nombre.
    """
    campos = []
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea:
            continue
        campo, sep, valor = linea.partition(":")
        if sep and valor.strip() and 0 < len(campo.strip()) <= 40 and "//" not in valor[:3]:
            campos.append({"campo": campo.strip(), "valor": valor.strip()})
        else:
            campos.append({"campo": "", "valor": linea})
    return campos


def instrucciones_afuera(susc: Suscripcion, pago: Pago, aj: AjustesCobros) -> dict:
    """Cómo pagar un cobro de afuera: lo ve el cliente en la web y le llega igual por mail."""
    cliente = susc.cliente
    monto = planes.formato(pago.monto, susc.moneda)  # type: ignore[arg-type]
    ref = referencia(susc)
    link, datos = "", ""
    if susc.metodo == "tarjeta" and aj.link_tarjeta(susc.moneda):
        link = aj.link_tarjeta(susc.moneda)
        pasos = [f"Abrí el link de pago y pagá {monto} con tu tarjeta.",
                 f"Donde pide concepto o mensaje, poné {ref}: así sabemos que el pago es tuyo.",
                 "Cuando termines, avisanos con «Ya pagué». Lo confirmamos en el día hábil."]
    elif susc.metodo == "transferencia" and aj.datos_transferencia(susc.moneda):
        datos = aj.datos_transferencia(susc.moneda)
        # Sin «arriba» ni «abajo»: en la web los datos van antes de los pasos y en el mail, después.
        pasos = [f"Transferí {monto} a la cuenta de Aparecé que te pasamos acá.",
                 f"En el concepto poné {ref}: así sabemos que el pago es tuyo.",
                 "Avisanos con «Ya pagué». Cuando entra la plata te confirmamos y te mandamos la factura."]
    else:
        pasos = [f"Te mandamos un pedido de pago de Payoneer por {monto} a {cliente.email}, en el día hábil.",
                 "Lo pagás desde ese mismo mail, con tarjeta o transferencia. No hace falta tener cuenta.",
                 "Cuando entra el pago te confirmamos y te mandamos la factura."]
        if aj.payoneer_link:
            link = aj.payoneer_link
            pasos[0] = f"Pagá {monto} desde el link de Payoneer, con tarjeta o transferencia."
    primero = not any(p.estado == "aprobado" for p in susc.pagos)
    return {"metodo": susc.metodo, "monto": pago.monto, "moneda": susc.moneda, "monto_texto": monto,
            "referencia": ref, "pasos": pasos, "datos_transferencia": datos, "datos": datos_en_campos(datos),
            "link_pago": link, "vence": pago.desde.isoformat(), "primer_pago": primero,
            "informado": pago.informado is not None}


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
        metodo = d.get("metodo") or metodo_afuera_por_defecto(moneda, aj)
        if metodo not in METODOS_AFUERA:
            raise ValueError("Elegí cómo vas a pagar: tarjeta, transferencia o Payoneer.")
        if metodo == "transferencia" and not aj.datos_transferencia(moneda):
            raise NoDisponible(f"Todavía no tenemos cuenta para transferencias en {moneda}. Elegí otra forma de pago.")
        if metodo == "tarjeta" and not aj.link_tarjeta(moneda):
            raise NoDisponible(f"Todavía no tenemos link para pagar con tarjeta en {moneda}. Elegí otra forma de pago.")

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
    pago = Pago(suscripcion_id=susc.id, origen=metodo, monto=primero, moneda=moneda, desde=hoy,
                hasta=sumar_meses(hoy, meses) - timedelta(days=1), avisado=_ahora(), recordatorios=0)
    pago.suscripcion = susc
    s.add(pago)
    s.commit()
    inst = instrucciones_afuera(susc, pago, aj)
    _avisar_cobro_afuera(susc, inst, aj, primero_vez=True)
    return {**salida, "instrucciones": inst}


def _firma(aj: AjustesCobros) -> str:
    return f"Cualquier duda, respondé este mail o escribime por WhatsApp: {_whatsapp(aj)}\n\nValentino\nAparecé"


def _texto_para_pagar(susc: Suscripcion, inst: dict) -> str:
    """Los pasos, el link y los datos de la cuenta, para el mail (la web muestra lo mismo con botones)."""
    pasos = "\n".join(f"{n}. {p}" for n, p in enumerate(inst["pasos"], 1))
    extra = ""
    if inst["link_pago"]:
        extra += f"\n\nLink de pago: {inst['link_pago']}"
    if inst["datos_transferencia"]:
        extra += "\n\nDatos de la cuenta:\n" + inst["datos_transferencia"]
    return pasos + extra


def _avisar_cobro_afuera(susc: Suscripcion, inst: dict, aj: AjustesCobros, primero_vez: bool) -> None:
    c = susc.cliente
    estado = f"{susc_link(susc, aj)}"
    if primero_vez:
        asunto = f"Cómo pagar tu plan de Aparecé ({inst['monto_texto']})"
        intro = f"Gracias por elegir Aparecé para {c.negocio}. Falta un paso: el pago de {inst['monto_texto']}."
    else:
        asunto = f"Tu próximo pago de Aparecé ({inst['monto_texto']})"
        intro = (f"El plan {planes.NOMBRES[susc.plan]} de {c.negocio} se renueva el "
                 f"{date.fromisoformat(inst['vence']).strftime('%d/%m')}. Te dejo cómo pagarlo.")
    avisos.enviar(aj, c.email, asunto,
                  f"Hola {c.nombre},\n\n{intro}\n\n{_texto_para_pagar(susc, inst)}\n\n"
                  f"Todo esto también está acá, con botones para copiar: {estado}\n\n{_firma(aj)}")
    if susc.metodo == "payoneer":
        avisos.al_admin(aj, "Mandar pedido de Payoneer",
                        f"{inst['monto_texto']} a {c.email} ({c.negocio}, {c.pais}), plan "
                        f"{planes.NOMBRES[susc.plan]} {susc.periodo}. Referencia {inst['referencia']}.")


def susc_link(susc: Suscripcion, aj: AjustesCobros) -> str:
    """Página del estado del plan (la misma de la vuelta de Mercado Pago): ahí se paga y se avisa el pago."""
    return f"{aj.web_url}/contratar/listo/?s={susc.id}"


def pago_pendiente(susc: Suscripcion) -> Pago | None:
    return next((p for p in sorted(susc.pagos, key=lambda p: p.desde) if p.estado == "pendiente"), None)


def avisar_pago(s, susc: Suscripcion, aj: AjustesCobros, comprobante: str | None) -> Pago:
    """El cliente de afuera tocó «Ya pagué». Queda marcado en el panel para confirmarlo cuando entra la plata."""
    if susc.moneda == "ARS" or susc.estado in ("cancelada", "vencida"):
        raise ValueError("Este plan no tiene pagos para avisar.")
    pago = pago_pendiente(susc)
    if pago is None:
        raise ValueError("No hay ningún pago pendiente: ya está todo pago.")
    primera = pago.informado is None
    pago.informado = _ahora()
    if comprobante:
        pago.comprobante = comprobante.strip()[:200]
    s.commit()
    c = susc.cliente
    if primera:
        avisos.al_admin(aj, f"Avisó que pagó: {c.negocio}",
                        f"{c.nombre} ({c.email}) dice que pagó {planes.formato(pago.monto, pago.moneda)} "  # type: ignore
                        f"por {susc.metodo}. Referencia {referencia(susc)}."
                        + (f" Comprobante: {pago.comprobante}." if pago.comprobante else "")
                        + " Cuando lo veas, tocá «Llegó el pago» en el panel.")
        avisos.enviar(aj, c.email, "Recibimos tu aviso de pago",
                      f"Hola {c.nombre},\n\nGracias por avisar. Apenas veamos el pago de "
                      f"{planes.formato(pago.monto, pago.moneda)} te confirmamos por mail, en general en el día "  # type: ignore
                      f"hábil.\n\n{_firma(aj)}")
    return pago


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
    reactiva_afuera = susc.estado == "pausada" and susc.metodo in METODOS_AFUERA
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
    elif reactiva_afuera:
        c = susc.cliente
        avisos.enviar(aj, c.email, "Tu plan de Aparecé volvió a estar activo",
                      f"Hola {c.nombre},\n\nEntró el pago y {c.negocio} vuelve a tener el plan "
                      f"{planes.NOMBRES[susc.plan]} activo. Gracias.\n\n{_firma(aj)}")
        avisos.al_admin(aj, f"Reactivado: {c.negocio}", "Pagó el cobro atrasado y la suscripción volvió a estar activa.")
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
                    avisado=_ahora(), recordatorios=0)
        pago.suscripcion = susc
        s.add(pago)
        _avisar_cobro_afuera(susc, instrucciones_afuera(susc, pago, aj), aj, primero_vez=False)
        nuevos.append(pago)
    s.commit()
    return nuevos


def recordar_cobros_afuera(s, aj: AjustesCobros, hoy: date) -> dict:
    """Cobros de afuera sin pagar: recordatorio el día que vence y a los 3 días; a los 10, se pausa el plan.

    Si el cliente ya avisó que pagó, no se le recuerda nada: falta que Valentino lo confirme en el panel.
    """
    recordados = pausadas = 0
    pendientes = s.scalars(select(Pago).join(Suscripcion).where(
        Pago.estado == "pendiente", Pago.moneda != "ARS", Suscripcion.estado == "activa")).all()
    for pago in pendientes:
        susc = pago.suscripcion
        if pago.informado is not None:
            continue
        atraso = (hoy - pago.desde).days
        c = susc.cliente
        inst = instrucciones_afuera(susc, pago, aj)
        if atraso >= DIAS_PAUSA_AFUERA:
            susc.estado = "pausada"
            avisos.enviar(aj, c.email, "Pausamos tu plan de Aparecé",
                          f"Hola {c.nombre},\n\nNo nos llegó el pago de {inst['monto_texto']} que vencía el "
                          f"{pago.desde.strftime('%d/%m')}, así que pausamos el plan de {c.negocio}. "
                          "Se reactiva en cuanto entra el pago, con todo lo que ya hicimos.\n\n"
                          f"{_texto_para_pagar(susc, inst)}\n\nSi ya pagaste, avisanos acá y lo revisamos: "
                          f"{susc_link(susc, aj)}\n\n{_firma(aj)}")
            avisos.al_admin(aj, f"Pausado por falta de pago: {c.negocio}",
                            f"{inst['monto_texto']} vencido el {pago.desde.strftime('%d/%m/%Y')}, sin aviso de pago.")
            pausadas += 1
            continue
        nivel = 2 if atraso >= 3 else 1 if atraso >= 0 else 0
        if nivel <= (pago.recordatorios or 0):
            continue
        pago.recordatorios = nivel
        if nivel == 1:
            asunto, intro = (f"Hoy vence tu pago de Aparecé ({inst['monto_texto']})",
                             f"Hoy vence el pago del plan de {c.negocio}. Si ya lo hiciste, avisanos con «Ya pagué» "
                             "así no te volvemos a escribir.")
        else:
            asunto, intro = (f"Recordatorio: pago de Aparecé pendiente ({inst['monto_texto']})",
                             f"Todavía no nos llegó el pago que vencía el {pago.desde.strftime('%d/%m')}. Puede "
                             "ser que se haya cruzado: si ya pagaste, avisanos con «Ya pagué».")
        avisos.enviar(aj, c.email, asunto,
                      f"Hola {c.nombre},\n\n{intro}\n\n{_texto_para_pagar(susc, inst)}\n\n"
                      f"Para pagar o avisar: {susc_link(susc, aj)}\n\n{_firma(aj)}")
        recordados += 1
    s.commit()
    return {"recordatorios_afuera": recordados, "pausadas_afuera": pausadas}


def recordar_altas_sin_pagar(s, aj: AjustesCobros) -> int:
    """Una vez, entre 1 y 6 días después: «¿te quedó algo pendiente?», con el link para terminar.

    Muchas altas se cortan por una tarjeta rechazada o porque se fueron a hacer otra cosa: un mail corto recupera
    varias. No sale si ya pagó, si avisó que pagó o si el link venció.
    """
    ahora = _ahora()
    altas = s.scalars(select(Suscripcion).where(Suscripcion.estado == "pendiente",
                                                Suscripcion.recordada.is_(None))).all()
    mandados = 0
    for susc in altas:
        edad = ahora - _con_zona(susc.creado)
        if not (timedelta(days=1) <= edad < timedelta(days=6)) or any(p.informado for p in susc.pagos):
            continue
        c = susc.cliente
        if susc.metodo == "mercadopago":
            if not susc.mp_link:
                continue
            como = f"Si querés terminarlo, el link de Mercado Pago sigue andando unos días más:\n{susc.mp_link}"
        else:
            como = f"Si querés terminarlo, acá están los datos para pagar:\n{susc_link(susc, aj)}"
        avisos.enviar(aj, c.email, "¿Te quedó algo pendiente con Aparecé?",
                      f"Hola {c.nombre},\n\nVi que empezaste a contratar el plan {planes.NOMBRES[susc.plan]} para "
                      f"{c.negocio} y el pago no se completó. A veces es la tarjeta, a veces se corta la conexión.\n\n"
                      f"{como}\n\nSi algo no te cerró del plan o del precio, contame y lo vemos.\n\n{_firma(aj)}")
        susc.recordada = ahora
        mandados += 1
    s.commit()
    return mandados


def proximos_cobros(s, hoy: date, dias: int = 31) -> dict[str, float]:
    """Lo que se espera cobrar en el próximo mes (31 días), por moneda: renovaciones activas con fecha de cobro."""
    total: dict[str, float] = {}
    activas = s.scalars(select(Suscripcion).where(Suscripcion.estado == "activa",
                                                  Suscripcion.proximo_cobro.is_not(None),
                                                  Suscripcion.proximo_cobro <= hoy + timedelta(days=dias))).all()
    for susc in activas:
        total[susc.moneda] = total.get(susc.moneda, 0) + susc.monto_actual
    return total


def vencer_altas_afuera(s, hoy: date) -> int:
    """Altas de afuera que en 14 días no pagaron ni avisaron: quedan vencidas (como las de Mercado Pago)."""
    limite = datetime(hoy.year, hoy.month, hoy.day, tzinfo=timezone.utc) - timedelta(days=DIAS_VENCE_ALTA_AFUERA)
    viejas = s.scalars(select(Suscripcion).where(Suscripcion.metodo.in_(METODOS_AFUERA),
                                                 Suscripcion.estado == "pendiente")).all()
    vencidas = 0
    for susc in viejas:
        if _con_zona(susc.creado) >= limite or any(p.informado for p in susc.pagos):
            continue
        susc.estado = "vencida"
        for p in susc.pagos:
            if p.estado == "pendiente":
                p.estado = "rechazado"
        vencidas += 1
    s.commit()
    return vencidas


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
    afuera = recordar_cobros_afuera(s, aj, hoy)
    afuera["altas_recordadas"] = recordar_altas_sin_pagar(s, aj)
    vencidas += vencer_altas_afuera(s, hoy)
    reintentos = 0
    for f in s.scalars(select(Factura).where(Factura.tipo == "C", Factura.estado == "error",
                                             Factura.intentos < 6)).all():
        facturacion.facturar(s, f.pago, aj)
        reintentos += 1
    s.commit()
    vencidos = s.scalars(select(Pago).where(Pago.estado == "pendiente", Pago.moneda != "ARS",
                                            Pago.desde < hoy - timedelta(days=10))).all()
    return {"sincronizadas": sincronizadas, "altas_vencidas": vencidas, "cobros_afuera_nuevos": len(nuevos), "facturas_reintentadas": reintentos,
            "cobros_afuera_vencidos": len(vencidos), **afuera, "errores": errores}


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
