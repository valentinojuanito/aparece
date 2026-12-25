"""La seña, igual con cualquier proveedor: reservar con el cobro creado, tomar una oferta de la lista de espera, procesar
los avisos de pago y buscar los pagos cuyo aviso no llegó.

Regla 1: Aparecé no guarda saldos, no paga ni devuelve nada: si un pago llega cuando ya no hay turno, o llega dos veces,
se anota y se le avisa al negocio para que lo devuelva.

Con el proveedor habla solo por la interfaz (base.Proveedor). Lo único que confirma una reserva con seña es
reservas.registrar_pago, y lo llama solo _aplicar_pago, con un pago recién consultado al proveedor:
- reservar retiene el horario y devuelve el link de pago del negocio (o un error claro si no toma señas).
- recibir_aviso valida la firma y guarda el aviso; procesar_evento consulta el pago con el permiso del negocio y recién
  ahí confirma. tarea_periodica reintenta los avisos y busca los pagos cuyo aviso no llegó.
"""

import itertools
import logging
import random
from datetime import datetime, timedelta

from sqlalchemy import case, exists, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.db import sesion
from app.reservas import accesos, avisos, reservas
from app.reservas.agendas import flujo as agendas
from app.reservas.agendas.base import AgendaCaida
from app.reservas.catalogo import MARGEN_PARA_CONSULTAR, alcanza_para_una_sena, cobra_de_verdad, puede_consultar_pagos
from app.reservas.disponibilidad import ErrorDeConsulta, HorarioInvalido, es_id, leer_horario_id
from app.reservas.modelos import Aviso, EventoMP, Negocio, Pago, Reserva, Servicio
from app.reservas.pagos import proveedores
from app.reservas.pagos.base import (
    DIAS_PARA_REINTENTAR, ErrorDelProveedor, ErrorDePago, Estado, EstadoCobro, FaltaConfigurar, FirmaInvalida, Permiso,
    Proveedor, SinCobro,
)
from app.reservas.reservas import MARGEN_DEL_LINK, ReservaPublica

registro = logging.getLogger(__name__)

# Regla 1: Aparecé no se queda con nada de la seña.
COMISION_PLATAFORMA = 0
# La seña se guarda en pesos.
MONEDA = "ARS"


class _Reintentar(Exception):
    """El proveedor no respondió: el aviso queda sin procesar y se reintenta más tarde."""


def _ahora() -> datetime:
    return reservas._ahora()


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
    - Si el proveedor no puede crear el link: ErrorDePago y se suelta el horario.
    - El demo, si no cobra de verdad, retiene sin link (seña simulada).
    codigo: el código para ver y cancelar que generó la web (ver reservas.retener).
    via: de qué link vino, solo la web (ver reservas.retener). No cambia nada del cobro.
    politica_version: la versión de la política de cancelación que la persona tuvo delante (ver reservas.retener).
    """
    if codigo is not None:
        accesos.validar_para_registrar(codigo)  # antes de pedirle nada al proveedor
    with reservas.errores_de_la_base():
        return _reservar(horario_id, nombre, telefono, email, canal=canal, momento=ahora or _ahora(), codigo=codigo,
                         via=via, politica_version=politica_version)


def _reservar(horario_id: object, nombre: object, telefono: object, email: object, *, canal: str,
              momento: datetime, codigo: object = None, via: object = None,
              politica_version: object = None) -> ReservaPublica:
    permiso, sin_cobro, proveedor = None, None, proveedores.activo()
    del_horario = _servicio_del_horario(horario_id)
    if del_horario is not None:
        servicio, negocio = del_horario
        if servicio.sena > 0 and servicio.activo and negocio.activo:
            if cobra_de_verdad(negocio, aunque_haya_vencido=True):
                try:
                    permiso = proveedor.permiso_para_cobrar(negocio.id, ahora=momento)
                    _exigir_que_alcance_para_una_sena(negocio.id, momento)
                except SinCobro as error:
                    permiso, sin_cobro = None, error
            elif not negocio.demo:
                faltan = proveedor.faltan()
                if faltan and proveedor.conectado(negocio):
                    registro.warning("Reservas: el negocio %s no puede cobrar señas: falta %s", negocio.id,
                                     ", ".join(faltan))
                sin_cobro = SinCobro(proveedor.textos.sin_cobro)
    # Sin cobro no se retiene nada nuevo; pero si es el mismo pedido repetido, se devuelve la reserva que ya existe.
    publica = agendas.retener(horario_id, nombre, telefono, email, canal=canal, ahora=momento, no_retener=sin_cobro,
                              codigo=codigo, via=via, politica_version=politica_version)
    if permiso is None or not publica.falta_pagar_sena:
        return publica
    return _con_link(publica, permiso, momento)


_YA_NO_DA_EL_TIEMPO = ("Ya no da el tiempo para pagar la seña de este turno: el plazo para tomarlo está por vencer. Si "
                       "sigue libre después, se puede reservar como cualquier otro.")


def tomar_oferta(reserva_id: object, codigo: object, telefono: object = None, *,
                 ahora: datetime | None = None) -> ReservaPublica:
    """Lo que hace POST /api/reservas/reservas/{id}/oferta: la persona de la lista de espera toma, con el código del
    mail, el turno que se le guardó (espera.py).

    Sin seña: queda confirmada por reservas.retener, el camino de cualquier reserva sin seña. Con seña: el horario ya
    está retenido; acá se crea el link de pago en la cuenta del negocio (la misma preferencia que en reservar) y lo
    único que confirma es el pago verificado. Pedirlo de nuevo devuelve el mismo link. El demo, si no cobra de verdad,
    queda retenido sin link (seña simulada). Si el proveedor no puede crear el link, ErrorDePago y la oferta sigue
    hasta que vence; si el negocio dejó de cobrar, SinCobro.
    """
    momento, proveedor = ahora or _ahora(), proveedores.activo()
    with reservas.errores_de_la_base():
        publica = reservas.tomar_oferta(reserva_id, codigo, telefono, ahora=momento)
        if not (publica.oferta and publica.estado == "retenida" and publica.falta_pagar_sena) or publica.link_pago:
            return publica
        with sesion() as s:
            negocio = s.get(Negocio, publica.negocio.id)
        if not cobra_de_verdad(negocio, aunque_haya_vencido=True):
            if negocio.demo:
                return publica  # seña simulada: no hay link
            raise SinCobro(proveedor.textos.sin_cobro)
        if reservas.link_guardado(publica.reserva_id):  # ya lo tenía (y dejó de cobrar, o el negocio dejó de tomar señas)
            return publica
        if publica.vence - reservas.MARGEN_DEL_LINK - momento < timedelta(minutes=1):
            raise reservas.TransicionInvalida(_YA_NO_DA_EL_TIEMPO)
        permiso = proveedor.permiso_para_cobrar(negocio.id, ahora=momento)
        with sesion() as s:
            al_dia = s.get(Negocio, negocio.id)
        if not puede_consultar_pagos(al_dia, ahora=momento, hasta=publica.vence + MARGEN_PARA_CONSULTAR):
            raise SinCobro(proveedor.textos.sin_cobro)  # el link cobraría y el pago no se podría comprobar
        return _con_link(publica, permiso, momento)


def _exigir_que_alcance_para_una_sena(negocio_id: str, momento: datetime) -> None:
    """SinCobro si el permiso (ya renovado, si hacía falta) vence antes de que se pueda comprobar el pago de una seña
    que se toma ahora y no hay con qué renovarlo: el link cobraría y el pago no se podría consultar."""
    with sesion() as s:
        negocio = s.get(Negocio, negocio_id)
    if negocio is None or not alcanza_para_una_sena(negocio, ahora=momento):
        registro.warning("Reservas: el negocio %s no puede renovar su permiso de %s y vence antes de que se "
                         "pueda comprobar una seña nueva: no toma señas", negocio_id, proveedores.activo().marca)
        raise SinCobro(proveedores.activo().textos.sin_cobro)


def _con_link(publica: ReservaPublica, permiso: Permiso, momento: datetime) -> ReservaPublica:
    reserva_id, proveedor = publica.reserva_id, proveedores.activo()
    if reservas.link_guardado(reserva_id):
        return reservas.publicar_por_id(reserva_id, ahora=momento, ya_existia=publica.ya_existia)
    with reservas.errores_de_la_base(), sesion() as s:
        reserva = s.get(Reserva, reserva_id)
    try:
        proveedor.crear_cobro(reserva, reserva.sena, COMISION_PLATAFORMA, reserva.vence - MARGEN_DEL_LINK,
                              reservas.clave_de_cobro(reserva_id), permiso=permiso, ahora=momento)
    except (ErrorDelProveedor, SinCobro) as error:
        registro.warning("Reservas: no se entrega un link de pago para la reserva %s (%s)", reserva_id, error)
        # Se suelta el horario solo si esta llamada lo retuvo y nadie guardó un link mientras tanto. Si es un reintento,
        # el primer pedido puede estar creando su link ahora mismo: la reserva queda y vence sola.
        soltada = not publica.ya_existia and reservas.cancelar_sin_link(reserva_id, ahora=momento)
        if isinstance(error, SinCobro) and soltada:
            raise SinCobro(proveedor.textos.sin_cobro) from None
        raise ErrorDePago(proveedor.textos.sin_link if soltada else proveedor.textos.sin_link_todavia) from None
    return reservas.publicar_por_id(reserva_id, ahora=momento, ya_existia=publica.ya_existia)


# --- Avisos del proveedor ---


_LARGO_MAXIMO_AVISO = 64 * 1024


def recibir_aviso(*, query: dict, encabezados: dict, cuerpo: bytes, ahora: datetime | None = None,
                  proveedor: str = proveedores.POR_DEFECTO) -> tuple[int, str | None]:
    """Valida y guarda un aviso de pago. Devuelve (código HTTP, id del aviso guardado para procesar o None).

    - Falta la clave con la que se valida la firma: 503 (el proveedor reintenta cuando esté configurada).
    - Un aviso que no se usa: 200 y nada.
    - Firma mala o vieja: 401 y no se guarda nada.
    - Repetido (mismo id de aviso): 200 y nada más.
    No se habla con el proveedor acá: la ruta responde enseguida y el aviso se procesa después.
    """
    momento = ahora or _ahora()
    try:
        aviso = proveedores.el(proveedor).leer_aviso(encabezados, cuerpo, query=query, ahora=momento)
    except FaltaConfigurar:
        return 503, None
    except FirmaInvalida:
        return 401, None
    if aviso is None:
        return 200, None
    evento = EventoMP(evento_id=aviso.evento_id, recibido=momento, tipo=aviso.tipo, accion=aviso.accion,
                      recurso_mp_id=aviso.id_externo, mp_user_id=aviso.cuenta, proveedor=proveedor)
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
        if evento.tipo != proveedores.el(evento.proveedor).tipo_de_pago:
            resultado = "tipo_ignorado"
        else:
            try:
                resultado = procesar_pago(evento.recurso_mp_id, evento.mp_user_id, ahora=momento,
                                          proveedor=evento.proveedor)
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


def _consultar(proveedor: Proveedor, pago_id: str, permiso: Permiso, momento: datetime) -> EstadoCobro | None:
    """El pago, consultado con el permiso del negocio. None si el proveedor no lo encuentra con ese permiso."""
    try:
        return proveedor.consultar(pago_id, permiso=permiso, ahora=momento)
    except ErrorDelProveedor as error:
        if error.pasajero:
            raise _Reintentar() from None
        return None


def procesar_pago(pago_id: str | None, cuenta: str | None, *, ahora: datetime | None = None,
                  proveedor: str = proveedores.POR_DEFECTO) -> str:
    """Consulta el pago al proveedor (nunca se confía en el aviso) y confirma la reserva solo si todo coincide.

    Con el permiso de un negocio de la cuenta que dice el aviso se lee la referencia (la reserva); si la reserva es de
    otro negocio, se vuelve a consultar con el permiso del negocio dueño. Confirma solo si el pago está aprobado, es de
    esa reserva, el monto y la moneda son los de la seña y el cobrador es la cuenta de ese negocio.
    """
    momento = ahora or _ahora()
    quien = proveedores.el(proveedor)
    if not quien.es_un_id(pago_id):
        return "pago_invalido"
    if not cuenta:
        return "negocio_desconocido"
    candidatos = quien.negocios_de(cuenta)
    permiso = None
    for negocio_id in candidatos:
        try:
            permiso = quien.permiso_para_cobrar(negocio_id, ahora=momento)
            break
        except SinCobro:
            continue
    if permiso is None:
        return "negocio_desconocido" if not candidatos else "sin_token"
    pago = _consultar(quien, pago_id, permiso, momento)
    if pago is None:
        return "pago_no_encontrado"
    return _aplicar_pago(pago_id, pago, permiso, momento)


def _aplicar_pago(pago_id: str, pago: EstadoCobro, permiso: Permiso, momento: datetime) -> str:
    proveedor = proveedores.el(pago.proveedor)
    with reservas.errores_de_la_base(), sesion() as s:
        reserva = s.get(Reserva, pago.referencia) if es_id(pago.referencia) else None
    if reserva is None:
        return "referencia_desconocida"
    if reserva.negocio_id != permiso.negocio_id:
        # El permiso tiene que ser el del negocio dueño de la reserva: se vuelve a consultar con el suyo.
        try:
            permiso = proveedor.permiso_para_cobrar(reserva.negocio_id, ahora=momento)
        except SinCobro:
            return "sin_token"
        pago = _consultar(proveedor, pago_id, permiso, momento)
        if pago is None:
            return "pago_no_encontrado"
        if pago.referencia != reserva.id:
            return "referencia_distinta"
    with reservas.errores_de_la_base(), sesion() as s:
        duenio = s.get(Negocio, reserva.negocio_id)
    if pago.estado is Estado.DEVUELTO and pago.id_externo == pago_id and \
            reservas.anotar_devolucion(reserva.id, pago_id, ahora=momento):
        return "devuelto"  # un pago ya anotado que el negocio devolvió (o un contracargo)
    if pago.estado is not Estado.APROBADO:
        return f"no_aprobado:{pago.crudo}"
    if pago.id_externo != pago_id:
        return "pago_distinto"
    if not proveedor.cobro_el_negocio(pago, duenio):
        return "cobrador_distinto"  # la plata no está en la cuenta del negocio: no se confirma ni se le avisa
    if pago.de_prueba and not proveedor.vale_plata_de_prueba(duenio):
        return "pago_de_prueba"
    if pago.moneda != MONEDA:
        _avisar_una_vez(reserva, "pago_no_coincide", pago_id)
        return "moneda_distinta"
    if pago.monto != reserva.sena:
        _avisar_una_vez(reserva, "pago_no_coincide", pago_id)
        return "monto_distinto"
    pagado = pago.pagado or momento
    # Si el negocio usa una agenda externa, primero se asegura el horario allá. Si no contesta, el aviso queda sin
    # procesar y se reintenta, sin confirmar nada.
    try:
        conflicto = agendas.antes_de_confirmar(reserva.id, pago_id, monto=reserva.sena, pagado=pagado, ahora=momento)
    except AgendaCaida:
        raise _Reintentar() from None
    if conflicto is not None:
        return conflicto
    resultado = reservas.registrar_pago(reserva.id, pago_id, monto=reserva.sena, pagado=pagado, ahora=momento)
    if resultado == "pago_sin_turno":
        agendas.soltar_pendientes(reserva.negocio_id, ahora=momento)
    return resultado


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
    quedaron sin procesar y busca en el proveedor los pagos cuyo aviso no llegó.

    Cada parte corre aunque otra falle. Cada aviso y cada reserva se decide con la hora del momento en que se procesa
    (una vuelta con el proveedor lento puede durar minutos), salvo que se pase ahora (los tests).
    """
    reloj = (lambda: ahora) if ahora is not None else _ahora
    hecho = {}
    propias = [tarea for proveedor in proveedores.todos() for tarea in proveedor.tareas()]
    for nombre, parte in (*propias, ("avisos", _reintentar_avisos), ("conciliados", _conciliar)):
        try:
            hecho[nombre] = parte(reloj)
            if nombre == "conciliados":
                global _ultima_busqueda
                _ultima_busqueda = reloj()
        except Exception as error:  # noqa: BLE001  la vuelta sigue con la parte que viene
            registro.warning("Reservas: falló la parte «%s» de la tarea periódica (%s)", nombre, type(error).__name__)
            hecho[nombre] = 0
    return hecho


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
    """Busca en el proveedor, con el permiso de cada negocio, los pagos cuyo aviso no llegó (también los de cuentas de
    prueba, que no avisan).

    - Recientes: las reservas con link que vencieron hace menos de BUSCAR_HASTA, en cualquier estado. Así se encuentra
      también el pago de una reserva cancelada o vencida (pago_sin_turno) y un segundo pago (pago_doble). Primero las
      que esperan su seña, de la más nueva a la más vieja.
    - Viejas: las que siguen esperando su seña hasta DIAS_PARA_REINTENTAR después de vencer (la tarea pudo no correr:
      el servicio dormido, la base o el proveedor caídos). Tienen al menos CUPO_VIEJAS lugares por vuelta.
    Si hay más de TOPE_POR_VUELTA, se miran por turnos (_por_turnos): ninguna queda sin mirar.
    """
    momento = reloj()
    # El pago de un turno que se pasó de horario está en la reserva nueva (movido_de dice de cuál salió), pero el link
    # de pago sigue siendo el de la primera: un segundo pago se busca con ese número.
    de_esta = or_(Pago.reserva_id == Reserva.id, Pago.movido_de == Reserva.id)
    con_link = exists().where(de_esta, Pago.mp_preference_id.is_not(None))
    con_pago = exists().where(de_esta, Pago.mp_payment_id.is_not(None))
    with reservas.errores_de_la_base(), sesion() as s:
        recientes = s.execute(
            select(Reserva.id, Reserva.negocio_id, Reserva.proveedor_pago)
            .where(con_link, Reserva.vence > momento - BUSCAR_HASTA)
            .order_by(case((con_pago, 1), else_=0), Reserva.vence.desc(), Reserva.id)).all()
        viejas = s.execute(
            select(Reserva.id, Reserva.negocio_id, Reserva.proveedor_pago).where(
                con_link, ~con_pago, Reserva.vence <= momento - BUSCAR_HASTA,
                Reserva.vence > momento - timedelta(days=DIAS_PARA_REINTENTAR))
            .order_by(Reserva.vence.desc(), Reserva.id)).all()
    vuelta = next(_VUELTAS)
    elegidas = _por_turnos(recientes, TOPE_POR_VUELTA - min(len(viejas), CUPO_VIEJAS), vuelta)
    elegidas += _por_turnos(viejas, TOPE_POR_VUELTA - len(elegidas), vuelta)
    if len(recientes) + len(viejas) > len(elegidas):
        registro.warning("Reservas: hay %s reservas para buscar pagos y se miran hasta %s por vuelta: las demás van "
                         "por turnos", len(recientes) + len(viejas), TOPE_POR_VUELTA)
    # Una renovación por negocio en cada vuelta, como mucho: la primera vez se pide con permiso_para_cobrar (que
    # renueva si hace falta) y las siguientes se lee el guardado. Un negocio sin permiso no se reintenta.
    pedidos: set[tuple[str, str]] = set()
    sin_permiso: set[tuple[str, str]] = set()
    hechos = 0
    for reserva_id, negocio_id, nombre in elegidas:
        quien = (nombre or proveedores.POR_DEFECTO, negocio_id)
        if quien in sin_permiso:
            continue
        try:
            proveedor = proveedores.el(quien[0])
            try:
                permiso = (proveedor.permiso_guardado(negocio_id) if quien in pedidos
                           else proveedor.permiso_para_cobrar(negocio_id, ahora=reloj()))
            except (ErrorDelProveedor, SinCobro):  # no hay permiso, o venció y no se pudo renovar
                sin_permiso.add(quien)
                continue
            pedidos.add(quien)
            anotados, rechazado = _buscar_pagos_de(reserva_id, permiso, reloj, proveedor)
            hechos += anotados
            if rechazado:  # el proveedor rechazó el permiso y no se pudo renovar
                sin_permiso.add(quien)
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


def _buscar_pagos_de(reserva_id: str, permiso: Permiso, reloj, proveedor: Proveedor) -> tuple[int, bool]:
    """Anota los pagos aprobados de una reserva que todavía no están anotados. Devuelve cuántos anotó y si el proveedor
    rechazó el permiso y no se pudo renovar (quien llama saltea al negocio en esa vuelta)."""
    try:
        encontrados = proveedor.buscar(reserva_id, permiso=permiso, ahora=reloj())
    except SinCobro:
        return 0, True
    except ErrorDelProveedor as error:
        # Si rechazó el permiso, fue recién renovado: se saltea al negocio y no se renueva otra vez por cada reserva. Lo
        # demás (el proveedor caído) se intenta en la vuelta que viene.
        return 0, error.rechazo_el_permiso
    with reservas.errores_de_la_base(), sesion() as s:
        anotados = set(s.scalars(select(Pago.mp_payment_id).where(
            or_(Pago.reserva_id == reserva_id, Pago.movido_de == reserva_id), Pago.mp_payment_id.is_not(None))))
    hechos = 0
    for encontrado in encontrados:
        pago_id = encontrado.id_externo
        if pago_id in anotados or encontrado.estado is not Estado.APROBADO:
            continue
        try:
            momento = reloj()
            pago = _consultar(proveedor, pago_id, permiso, momento)  # el pago entero, por su id (como con un aviso)
            if pago is not None and _aplicar_pago(pago_id, pago, permiso, momento) in (
                    "confirmada", "pago_sin_turno", "pago_doble", "conflicto"):
                hechos += 1
        except SinCobro:
            return hechos, True  # con los que ya se anotaron; quien llama saltea al negocio
        except (_Reintentar, ErrorDeConsulta) as error:  # la base ocupada, el proveedor sin responder
            registro.warning("Reservas: no se anotó el pago %s de la reserva %s (%s): se reintenta en la vuelta que "
                             "viene", pago_id, reserva_id, type(error).__name__)
    return hechos, False
