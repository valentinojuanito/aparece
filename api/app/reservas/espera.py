"""La lista de espera que rellena cancelaciones (mejora 3).

Si no hay turno, la persona se anota para un servicio y unos días (anotar) y confirma que ese email es suyo con el link
que le llega (confirmar_email). Cuando un turno queda libre se le ofrece a la primera de la lista a la que le sirve: el turno
queda retenido para ella MINUTOS_OFERTA minutos y le llega un mail con el link para tomarlo. Si no lo toma, pasa a la
siguiente.

Cómo está hecho:
- Una espera nueva está «pendiente» hasta que se confirma: el casador no la ve, no cuenta como alguien que espera y, si
  nadie la confirma en 24 horas, vence y se borran sus datos. Sí cuenta para el tope por persona.
- Quien se anota no prueba quién es, así que la respuesta es siempre la misma, haya o no una espera igual: no trae el
  link de baja, ni el número, ni si ya estaba. Lo que haya que decir va por mail a la dirección de la espera.
- La oferta es una reserva común en estado «retenida», con su `espera_id` y sus bloques tomados con
  reservas.ocupar_bloques en la misma transacción (regla 2): mientras dura, nadie más ve ni reserva ese horario, y decide
  el UNIQUE de res_bloques, no una lectura. Vence sola como cualquier retenida.
- Con seña, se confirma solo con el pago verificado de Mercado Pago, por el camino de siempre (reservas.registrar_pago).
  Un pago que llega con la oferta vencida confirma si el horario sigue libre y, si no, queda pago_sin_turno.
- Sin seña, la persona la toma desde el link del mail y la reserva se hace por reservas.retener, como cualquier reserva
  sin seña: en esa misma transacción la oferta deja el lugar (reservas.tomar_oferta).
- Qué se ofrece lo dice el motor de horarios (disponibilidad.horarios_libres): un horario que el dueño ocupó o un día
  que cerró no están libres, así que no se ofrecen; cuando los libera o vuelve a abrir, sí.
- No hay un evento por cada forma de liberar un turno. Hay un solo «casador» (ofrecer) que mira qué horarios libres
  le sirven a quién. Corre después del commit de cada cancelación y de cada liberación del dueño (se_libero) y con la
  tarea periódica de la app (tarea_periodica), que es la que encuentra las retenciones y las ofertas que vencieron.
- Un mismo horario no se le ofrece dos veces a la misma espera: así una oferta que nadie toma recorre la lista una vez
  y el horario queda libre para cualquiera.
- Solo se ofrece si el aviso puede salir (avisos.le_llegaria): con RESERVAS_SOLO_DEMO cerrado un negocio real no anota a
  nadie ni retiene nada (habilitada), y el demo le ofrece solo a quien se anotó con RESERVAS_DEMO_EMAIL.

De la persona se guarda nombre, email y, si lo deja, teléfono (regla 3): no hay campos de texto libre.
"""

import hashlib
import logging
import secrets
import uuid
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, or_, select, update

from ..db import sesion
from . import accesos, avisos, catalogo, disponibilidad, politica
from .ajustes import ajustes
from .clientes import (enmascarar_email, enmascarar_telefono, normalizar_telefono, validar_canal, validar_email,
                       validar_nombre)
from .disponibilidad import (AVISO_DEMO, DatoInvalido, ErrorDeConsulta, NegocioDeLaConsulta, NoExiste,
                             ServicioDeLaConsulta, _dia, _instante, es_id, horarios_libres)
from .modelos import ZONA_HORARIA, Bloque, CodigoDeEspera, Espera, Negocio, Pago, Reserva, Servicio
from .reservas import CodigoVencido, HorarioOcupado, _compartir_negocio, _tomar, _transaccion, ocupar_bloques
from .textos import limpiar

registro = logging.getLogger(__name__)

# Cuánto se le guarda el turno a quien se le ofrece. Es un plazo propio: la retención de una reserva común sigue
# saliendo de RESERVAS_MINUTOS_RETENCION.
MINUTOS_OFERTA = 20
PLAZO = timedelta(minutes=MINUTOS_OFERTA)
HORAS_PARA_CONFIRMAR = avisos.PLAZO_PARA_CONFIRMAR // timedelta(hours=1)
# Cuántas esperas vivas puede tener una persona (la misma casilla o el mismo teléfono), contando todos los negocios.
TOPE_ACTIVAS = 3
# Las que están en la lista: a las que se les ofrece un turno. Una pendiente todavía no.
EN_LA_LISTA = ("activa", "ofrecida")
# Cuántas ofertas, como mucho, arma una pasada del casador para un negocio (la próxima pasada sigue).
OFERTAS_POR_PASADA = 20
# De a cuántas esperas se lee la lista de un negocio. Se lee entera, en orden de llegada, hasta dar con una a la que le
# sirva un horario: muchas esperas a las que hoy no les sirve nada no tapan a la que viene después.
ESPERAS_POR_TANDA = 200

SIN_LISTA = ("Este negocio todavía no tiene lista de espera. No se anotó nada: para ese servicio solo se puede reservar "
             "un horario que devuelva ver_horarios.")
SIN_LISTA_CON_SENA = ("Ese servicio pide seña y el negocio todavía no toma reservas con seña, así que no tiene lista de "
                      "espera. No se anotó nada.")
HAY_HORARIOS = ("En esos días hay horarios libres para ese servicio: la lista de espera es para cuando no hay. Pedilos "
                "con ver_horarios y reservá uno. No se anotó nada.")
_LINK_QUE_NO_ES = "Ese link para salir de la lista de espera no anda. Si querés salir, avisale al negocio."
_SIN_EMAIL = ("Para la lista de espera hace falta un email: es el único aviso que hay cuando se libera un turno. No se "
              "anotó nada.")
_NO_ES_DE_CONFIRMAR = ("Ese link para confirmar la lista de espera no anda. Fijate que sea el del último mail, entero, o "
                       "volvé a anotarte.")
_CONFIRMACION_VENCIDA = ("Ese link para confirmar ya venció: valía 24 horas o hasta que terminaran los días que pediste. "
                         "No quedaste en la lista de espera. Si todavía te sirve, volvé a anotarte.")
# El mismo texto esté o no la espera que se pide: si no, llegando al tope con el email de otra persona se sabría en
# cuáles listas está.
_TOPE = (f"Ese email o ese teléfono ya está en {TOPE_ACTIVAS} listas de espera, que es el máximo (cuentan también las que "
         "falta confirmar). No se anotó nada nuevo. Para anotarse en otra tiene que salir de alguna, con el link que "
         "lleva cada mail de la lista de espera, o esperar a que venzan.")
# Va en los dos errores de abajo, también esté o no. En un demo no: no se promete ningún mail.
_SI_YA_ESTABA = (" Si ya se había anotado para esto mismo, le mandamos de nuevo el mail de la lista (con el link para "
                 "salir) a la dirección con la que se anotó.")


# Lo que se borra de la persona (al vencer sin confirmar, o a los 12 meses).
_SIN_DATOS = {"nombre": "", "email": "", "casilla": "", "telefono": "", "baja_llave": ""}


class SinListaDeEspera(ErrorDeConsulta):
    """El negocio no anota a nadie: el aviso no podría salir (RESERVAS_SOLO_DEMO cerrado, mails sin configurar)."""


class HayHorarios(ErrorDeConsulta):
    """En esa ventana hay horarios libres: se reserva, no se espera."""


class LimiteDeEsperas(ErrorDeConsulta):
    """Esa persona ya tiene TOPE_ACTIVAS esperas vivas."""


class EsperaPublica(BaseModel):
    """El pedido, como se recibió. Es igual si la persona ya estaba en la lista: no dice nada de lo que había."""
    estado: str = Field(description="Siempre pendiente: falta que la persona toque el link del mail de confirmación. "
                                    "Hasta entonces no está en la lista ni se le guarda ningún turno.")
    negocio: NegocioDeLaConsulta
    servicio: ServicioDeLaConsulta
    desde: date = Field(description="Primer día que le sirve (Argentina).")
    hasta: date = Field(description="Último día que le sirve, incluido. Al terminar ese día la espera vence sola.")
    minutos_para_tomarlo: int = Field(description="Cuando se libera un turno, cuántos minutos lo tiene guardado antes de "
                                                  "que pase a la siguiente persona.")
    horas_para_confirmar: int = Field(description="Cuántas horas vale el link del mail de confirmación.")
    email: str = Field(description="Enmascarado. Ahí llega el mail para confirmar.")
    telefono: str | None = Field(description="Enmascarado. null si no lo dejó.")
    avisa: bool = Field(description="true si le llega el mail para confirmar y, después, el de cada turno que se libere. "
                                    "false en un negocio de demostración: no le prometas ningún mail.")
    proximo_paso: str = Field(description="Qué sigue, para decírselo a la persona.")
    avisos: list[str] = Field(description="Aclaraciones del sistema sobre esta respuesta.")


class Confirmada(BaseModel):
    """Para la página del link de confirmación. Nada de la persona: solo qué está esperando."""
    en_la_lista: bool = Field(description="true: el email quedó confirmado y está en la lista de espera. false: ese lugar "
                                          "ya no está (salió de la lista, terminaron los días o ya tomó un turno).")
    negocio: NegocioDeLaConsulta
    servicio: str
    desde: date
    hasta: date
    minutos_para_tomarlo: int


class Baja(BaseModel):
    en_la_lista: bool = Field(description="false: salió de la lista de espera y no le llegan más avisos.")


class Recuperados(BaseModel):
    """Lo que la lista de espera le devolvió a un negocio, para la cabecera de su agenda."""
    dias: int = Field(description="De cuántos días para atrás es la cuenta.")
    turnos: int = Field(description="Turnos que se liberaron, se le ofrecieron a alguien de la lista y quedaron "
                                    "confirmados (sin los que después se cancelaron).")
    senas_pesos: int = Field(description="Las señas de esos turnos, en pesos (cobradas en la cuenta del negocio).")
    esperando: int = Field(description="Cuántas personas hay hoy en la lista de espera del negocio.")


# --- Quién puede ---


def habilitada(negocio: Negocio) -> bool:
    """¿Este negocio anota gente en su lista de espera? Lo dice catalogo.lista_de_espera, que es también lo que ven la
    página y el agente en ver_servicios."""
    return catalogo.lista_de_espera(negocio)


def _viva(momento: datetime):
    """Las que cuentan para el tope de una persona: las de la lista y las que todavía se pueden confirmar."""
    return and_(Espera.hasta > momento, or_(Espera.estado.in_(EN_LA_LISTA), and_(
        Espera.estado == "pendiente", Espera.pendiente_hasta > momento)))


def _clave(texto: str) -> int:
    return int.from_bytes(hashlib.sha256(f"res_espera:{texto}".encode()).digest()[:8], "big", signed=True)


def _candados(s, *textos: str) -> None:
    """Postgres: pone en fila, hasta el fin de la transacción, a quienes tocan lo mismo (la lista de un negocio, las
    esperas de una casilla o de un teléfono). Siempre en el mismo orden, y antes que cualquier fila, para que no se
    traben entre sí. En SQLite ya van de a uno (BEGIN IMMEDIATE)."""
    if s.get_bind().dialect.name == "sqlite":
        return
    for clave in sorted({_clave(texto) for texto in textos if texto}):
        s.execute(select(func.pg_advisory_xact_lock(clave)))


# --- Anotarse ---


def _dias(desde: datetime, hasta: datetime) -> tuple[date, date]:
    """El primer y el último día (de Argentina, los dos incluidos) de una ventana [desde, hasta)."""
    return desde.astimezone(ZONA_HORARIA).date(), (hasta - timedelta(microseconds=1)).astimezone(ZONA_HORARIA).date()


def _el_negocio(negocio: Negocio) -> NegocioDeLaConsulta:
    return NegocioDeLaConsulta(id=negocio.id, nombre=limpiar(negocio.nombre), demo=negocio.demo)


def _publicar(negocio: Negocio, servicio: Servicio, ventana: tuple[datetime, datetime], email: str,
              telefono: str) -> EsperaPublica:
    """La respuesta a quien se anota: sale solo del pedido y del negocio, nunca de una espera guardada."""
    desde, hasta = _dias(*ventana)
    if negocio.demo:
        paso = ("Lista de espera de prueba en un negocio de demostración: no hay turnos reales y no se manda ningún "
                "mail de verdad (solo le llega a quien administra la prueba). En un negocio real, acá llega un mail para "
                "confirmar. No es una reserva.")
    else:
        paso = (f"Te mandamos un mail para confirmar: hasta que toques el botón de ese mail (vale {HORAS_PARA_CONFIRMAR} "
                "horas) no estás en la lista de espera. No es una reserva: todavía no hay turno. Una vez que confirmes, "
                f"si se libera uno y te toca, te llega otro mail y lo tenés guardado {MINUTOS_OFERTA} minutos: se toma desde el link "
                "de ese mail (si el turno pide seña, pagándola ahí); si no, pasa a la siguiente persona. Puede que no se "
                "libere ninguno. Cada mail trae el link para salir de la lista. Si ya te habías anotado para esto mismo, "
                "el mail va a la dirección con la que te anotaste.")
    return EsperaPublica(
        estado="pendiente", negocio=_el_negocio(negocio), horas_para_confirmar=HORAS_PARA_CONFIRMAR,
        servicio=ServicioDeLaConsulta(id=servicio.id, nombre=limpiar(servicio.nombre), precio=servicio.precio,
                                      duracion_minutos=servicio.duracion_minutos, sena=servicio.sena),
        desde=desde, hasta=hasta, minutos_para_tomarlo=MINUTOS_OFERTA, email=enmascarar_email(email),
        telefono=enmascarar_telefono(telefono) if telefono else None, avisa=avisos.avisa_por_mail(negocio),
        proximo_paso=paso,
        avisos=[AVISO_DEMO] if negocio.demo else [])


def anotar(negocio_id: object, servicio_id: object, desde: object, hasta: object, nombre: object, email: object,
           telefono: object = None, *, canal: str, ahora: datetime | None = None) -> EsperaPublica:
    """Anota a una persona en la lista de espera de un servicio, para los días de «desde» a «hasta» (Argentina, los dos
    incluidos). Solo si en esos días no hay ningún horario libre para ese servicio.

    La espera nueva queda pendiente y sale el mail para confirmarla. El mismo pedido repetido (mismo nombre, servicio y
    días, y el mismo email o el mismo teléfono) responde exactamente lo mismo, y el mail (el de confirmar o, si ya está
    en la lista, el del link de baja) le llega a la dirección de la espera que estaba. Con el mismo teléfono y otro
    email, además, se anota aparte: el teléfono no se verifica, así que no alcanza para decir que es la misma persona
    (si no, anotando a alguien con un email ajeno se la dejaría afuera de la lista). Errores: DatoInvalido, NoExiste, SinListaDeEspera, HayHorarios, LimiteDeEsperas.
    """
    validar_canal(canal)
    nombre = validar_nombre(nombre)
    email = validar_email(email)
    if email is None:
        raise DatoInvalido(_SIN_EMAIL)
    telefono = normalizar_telefono(telefono) if telefono not in (None, "") else ""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    primero, ultimo = _dia(desde, "desde"), _dia(hasta, "hasta")
    if primero is None or ultimo is None:
        raise DatoInvalido("Hacen falta «desde» y «hasta»: los días que le sirven a la persona, AAAA-MM-DD.")
    if ultimo < primero:
        raise DatoInvalido("«hasta» no puede ser anterior a «desde».")
    if ultimo < hoy:
        raise DatoInvalido(f"Esos días ya pasaron: hoy es {hoy.isoformat()}.")
    reservable_hasta = hoy + timedelta(days=ajustes().dias_adelante)
    if ultimo > reservable_hasta:
        raise DatoInvalido(f"Todavía no se puede reservar tan adelante: la lista de espera llega hasta el "
                           f"{reservable_hasta.isoformat()}.")
    primero = max(primero, hoy)
    ventana = (_instante(primero, 0), _instante(ultimo, 24 * 60))
    casilla = avisos.buzon(email)
    from .agendas import flujo as agendas  # acá adentro: importa este módulo

    mirada = agendas.mirar_dias(negocio_id, servicio_id, primero, ultimo, ahora=momento)  # nada con la agenda propia

    with _transaccion() as s:
        _candados(s, f"negocio:{negocio_id}" if es_id(negocio_id) else "", f"casilla:{casilla}",
                  f"telefono:{telefono}" if telefono else "")
        negocio = catalogo.negocio_activo(s, negocio_id)
        servicio = s.get(Servicio, servicio_id) if es_id(servicio_id) else None
        if servicio is None or not servicio.activo or servicio.negocio_id != negocio.id:
            raise NoExiste("Ese negocio no tiene ese servicio.")
        if not habilitada(negocio):
            raise SinListaDeEspera(SIN_LISTA)
        if servicio.sena > 0 and not catalogo.toma_senas(negocio):
            raise SinListaDeEspera(SIN_LISTA_CON_SENA)
        de_quien = [Espera.casilla == casilla] + ([Espera.telefono == telefono] if telefono else [])
        # Los días que ya pasaron no cuentan: «del 22 al 24» es el mismo pedido si se repite el 23.
        mismo_desde = Espera.desde <= ventana[0] if primero == hoy else Espera.desde == ventana[0]
        iguales = [previa for previa in s.scalars(select(Espera).where(
            or_(*de_quien), Espera.servicio_id == servicio.id, mismo_desde, Espera.hasta == ventana[1],
            _viva(momento)).order_by(Espera.orden)) if catalogo._normal(previa.nombre) == catalogo._normal(nombre)]
        for previa in iguales:
            avisos.anotar_de_la_lista(s, previa, ahora=momento)
        # El mail de la que ya estaba sale igual (es la forma de recuperar el link para salir), y a quien pide se le
        # contesta lo mismo que a cualquiera.
        si_ya_estaba = "" if negocio.demo else _SI_YA_ESTABA
        # Si la agenda del negocio no contesta, AgendaCaida: no se anota a nadie sin saber si hay lugar.
        if mirada.filtrar(horarios_libres(s, servicio, primero, ultimo, ahora=momento)):
            s.commit()
            raise HayHorarios(HAY_HORARIOS + si_ya_estaba)
        ya_estaba = any(previa.casilla == casilla for previa in iguales)
        # Las del negocio de demostración se cuentan aparte, como las retenidas: ahí cualquiera prueba con el email o
        # el teléfono de otro, y eso no le puede gastar el cupo en los negocios de verdad.
        vivas = s.scalar(select(func.count()).select_from(Espera).join(Negocio, Negocio.id == Espera.negocio_id).where(
            or_(*de_quien), _viva(momento), Negocio.demo == negocio.demo))
        lleno = vivas >= TOPE_ACTIVAS
        if not lleno and not ya_estaba:
            orden = (s.scalar(select(func.max(Espera.orden)).where(Espera.negocio_id == negocio.id)) or 0) + 1
            e = Espera(id=uuid.uuid4().hex, creado=momento, negocio_id=negocio.id, servicio_id=servicio.id,
                       desde=ventana[0], hasta=ventana[1], nombre=nombre, email=email, casilla=casilla,
                       telefono=telefono, estado="pendiente", pendiente_hasta=momento + avisos.PLAZO_PARA_CONFIRMAR,
                       orden=orden, origen=canal, baja_llave=secrets.token_urlsafe(24))
            s.add(e)
            s.flush()
            avisos.anotar_de_la_lista(s, e, ahora=momento)
        publica = _publicar(negocio, servicio, ventana, email, telefono)
        s.commit()  # también en el tope
    if lleno:
        raise LimiteDeEsperas(_TOPE + si_ya_estaba)
    return publica


# --- Confirmar el email ---


def confirmar_email(espera_id: object, codigo: object, *, ahora: datetime | None = None) -> Confirmada:
    """La persona toca el link del mail: su email queda verificado, la espera pasa a la lista (con el lugar de cuando se
    anotó) y, si hay un turno libre que le sirve, se le ofrece enseguida.

    NoExiste, siempre con el mismo texto, si el código no es de esa espera (exista o no). CodigoVencido si no confirmó
    a tiempo. Repetirlo no cambia nada, y a quien ya salió de la lista no la vuelve a anotar."""
    momento = ahora or disponibilidad._ahora()
    if not es_id(espera_id) or not accesos.tiene_forma(codigo):
        raise NoExiste(_NO_ES_DE_CONFIRMAR)
    recien = False
    with _transaccion() as s:
        e = s.scalars(select(Espera).where(Espera.id == espera_id).with_for_update()).first()
        codigo_es = accesos.verificar_de_espera(s, espera_id, codigo, momento) if e is not None else "no"
        if codigo_es == "no":
            raise NoExiste(_NO_ES_DE_CONFIRMAR)
        if e.confirmada is None and e.estado in ("pendiente", "vencida"):
            if e.estado == "vencida" or codigo_es == "vencido" or e.pendiente_hasta <= momento or e.hasta <= momento:
                raise CodigoVencido(_CONFIRMACION_VENCIDA)
            e.estado, e.confirmada, recien = "activa", momento, True
        negocio, servicio = s.get(Negocio, e.negocio_id), s.get(Servicio, e.servicio_id)
        desde, hasta = _dias(e.desde, e.hasta)
        publica = Confirmada(en_la_lista=e.estado in EN_LA_LISTA and e.hasta > momento, negocio=_el_negocio(negocio),
                             servicio=limpiar(servicio.nombre), desde=desde, hasta=hasta,
                             minutos_para_tomarlo=MINUTOS_OFERTA)
        s.commit()
    if recien:
        se_libero(publica.negocio.id, ahora=ahora)
    return publica


# --- La baja ---


def dar_de_baja(espera_id: object, llave: object, *, ahora: datetime | None = None) -> Baja:
    """Saca a la persona de la lista con la llave de su link. NoExiste, siempre con el mismo texto, si la llave no es
    la de esa espera (exista o no). Repetirlo no es un error. Si tiene una oferta en curso, sigue su plazo: lo que no
    le llega son ofertas nuevas."""
    with _transaccion() as s:
        # Con la fila tomada: si se está confirmando en este instante, espera y la saca igual.
        e = s.scalars(select(Espera).where(Espera.id == espera_id).with_for_update()).first() \
            if es_id(espera_id) else None
        if e is None or not e.baja_llave or not isinstance(llave, str) or not secrets.compare_digest(
                e.baja_llave.encode(), llave.encode("utf-8", "surrogatepass")):
            raise NoExiste(_LINK_QUE_NO_ES)
        if e.estado in ("pendiente", *EN_LA_LISTA):
            e.estado = "baja"  # si no había confirmado, sus datos los borra tarea_periodica a las 24 horas del mail
        s.commit()
    return Baja(en_la_lista=False)


# --- El casador: a quién se le ofrece qué ---


def _soltar_las_que_no_siguen(negocio_id: str, momento: datetime) -> int:
    """Las esperas «ofrecida» del negocio cuya oferta ya no está: venció sin que la tomen (se suelta el horario, como
    en reservas.vencer_retenidas), la persona la rechazó o el turno quedó confirmado. Vuelven a «activa» (o pasan a
    «reservo»). Primero la fila de la reserva y después la de la espera, como en el resto del módulo."""
    with sesion() as s:
        vencidas = s.scalars(select(Reserva.id).where(
            Reserva.negocio_id == negocio_id, Reserva.espera_id.is_not(None), Reserva.estado == "retenida",
            Reserva.vence <= momento).order_by(Reserva.id)).all()
        ofrecidas = s.scalars(select(Espera.id).where(Espera.negocio_id == negocio_id, Espera.estado == "ofrecida")
                              .order_by(Espera.orden)).all()
    # Las ofertas que vencieron, sea cual sea el estado de su espera (pudo darse de baja con la oferta en curso).
    for reserva_id in vencidas:
        with _transaccion() as s:
            oferta = _tomar(s, reserva_id)
            if oferta is not None and oferta.estado == "retenida" and oferta.vence <= momento:
                oferta.estado = "vencida"
                s.flush()
                s.execute(delete(Bloque).where(Bloque.reserva_id == oferta.id))
            s.commit()
    sueltas = 0
    for espera_id in ofrecidas:
        with _transaccion() as s:
            ultima = s.scalar(select(Reserva.id).where(Reserva.espera_id == espera_id)
                              .order_by(Reserva.creado.desc(), Reserva.id.desc()).limit(1))
            oferta = _tomar(s, ultima) if ultima else None
            if oferta is not None and oferta.estado == "retenida":
                if oferta.vence > momento:
                    continue  # sigue guardado para ella
                oferta.estado = "vencida"
                s.flush()
                s.execute(delete(Bloque).where(Bloque.reserva_id == oferta.id))
            tomado = s.scalar(select(func.count()).select_from(Reserva).where(
                Reserva.espera_id == espera_id, Reserva.confirmada_en.is_not(None))) > 0
            sueltas += s.execute(update(Espera).where(Espera.id == espera_id, Espera.estado == "ofrecida")
                                 .values(estado="reservo" if tomado else "activa")
                                 .execution_options(synchronize_session=False)).rowcount
            s.commit()
    return sueltas


def _en_orden_de_llegada(s, negocio: Negocio, momento: datetime):
    """Las esperas activas del negocio, de a tandas y en orden de llegada, hasta el final de la lista. En el negocio de
    demostración, solo las de quien prueba (RESERVAS_DEMO_EMAIL): a las demás el mail no les llegaría, y cualquiera
    puede anotarse ahí."""
    filtro = [Espera.negocio_id == negocio.id, Espera.estado == "activa", Espera.hasta > momento]
    if negocio.demo:
        de_quien_prueba = avisos._email_del_demo()
        if not de_quien_prueba:
            return
        filtro.append(Espera.casilla == avisos.buzon(de_quien_prueba))
    ultimo = 0
    while True:
        tanda = s.scalars(select(Espera).where(*filtro, Espera.orden > ultimo).order_by(Espera.orden)
                          .limit(ESPERAS_POR_TANDA)).all()
        if not tanda:
            return
        yield tanda
        ultimo = tanda[-1].orden


def _candidata(s, negocio: Negocio, momento: datetime, miradas: dict | None):
    """La primera espera, en orden de llegada, a la que le sirve un horario libre, con ese horario. None si ninguna.
    «miradas»: lo que dice la agenda externa del negocio, por servicio; None con la propia."""
    senas = catalogo.toma_senas(negocio)
    # El turno tiene que poder tomarse hasta el último minuto de la oferta: que siga cumpliendo la anticipación mínima.
    desde_cuando = momento + PLAZO + timedelta(minutes=ajustes().anticipacion_minutos)
    libres: dict[tuple[str, date, date], list] = {}
    con_cupo = avisos.con_cupo(s, momento)
    for esperas in _en_orden_de_llegada(s, negocio, momento):
        ya_ofrecidos = set(s.execute(select(Reserva.espera_id, Reserva.recurso_id, Reserva.inicio).where(
            Reserva.espera_id.in_([e.id for e in esperas]),
            # Una que no se pudo apartar en la agenda externa no se le avisó a nadie (agendas.flujo._deshacer_oferta).
            or_(Reserva.vence.is_(None), Reserva.vence > Reserva.creado))).tuples().all())
        for e in esperas:
            if not avisos.le_llegaria(negocio, e.email) or not con_cupo(e.email):
                continue  # el mail no saldría: no se le retiene un turno a quien no se va a enterar
            servicio = s.get(Servicio, e.servicio_id)
            if servicio is None or not servicio.activo or (servicio.sena > 0 and not senas):
                continue
            mirada = miradas.get(servicio.id) if miradas is not None else None
            if miradas is not None and (mirada is None or mirada.falla):
                continue  # no se sabe qué hay libre en la agenda del negocio: no se ofrece nada
            primero = e.desde.astimezone(ZONA_HORARIA).date()
            ultimo = (e.hasta - timedelta(microseconds=1)).astimezone(ZONA_HORARIA).date()
            clave = (servicio.id, primero, ultimo)
            if clave not in libres:
                del_motor = horarios_libres(s, servicio, primero, ultimo, ahora=momento)
                libres[clave] = mirada.filtrar(del_motor) if mirada is not None else del_motor
            for horario in libres[clave]:
                if (e.desde <= horario.inicio < e.hasta and horario.inicio >= desde_cuando
                        and (e.id, horario.recurso_id, horario.inicio) not in ya_ofrecidos):
                    return e, servicio, horario
    return None


def _ofrecer_una(negocio_id: str, momento: datetime, miradas: dict | None = None) -> bool | None:
    """Arma una oferta, si hay a quién y qué: retiene el horario para la primera de la lista y anota su aviso, todo en
    una transacción. True si la armó; False si no hay nada para ofrecer; None si hay que mirar de nuevo (no armó nada).
    HorarioOcupado si alguien tomó ese horario en el medio (no cambió nada: también se mira de nuevo).
    Con una agenda externa que aparta, el aviso se anota recién cuando el turno quedó apartado también allá."""
    from .agendas import flujo as agendas, fuentes  # acá adentro: importan este módulo

    with _transaccion() as s:
        _candados(s, f"negocio:{negocio_id}")
        negocio = s.get(Negocio, negocio_id)
        if negocio is None or not habilitada(negocio):
            return False
        # Con la fila del negocio compartida, como al reservar: cerrar un día o desactivarlo espera, o ya se ve acá.
        if not _compartir_negocio(s, negocio.id):
            return False
        if miradas is None and fuentes.externa(negocio):
            return None  # le cargaron una agenda externa en este instante: se mira de nuevo, con ella
        elegida = _candidata(s, negocio, momento, miradas)
        if elegida is None:
            return False
        e, servicio, horario = elegida
        vigente = politica.de(s, negocio.id)
        oferta = Reserva(
            id=uuid.uuid4().hex, creado=momento, negocio_id=negocio.id, servicio_id=servicio.id,
            recurso_id=horario.recurso_id, inicio=horario.inicio, fin=horario.fin,
            buffer_minutos=servicio.buffer_minutos, estado="retenida", vence=momento + PLAZO, origen=e.origen, via="",
            cliente_nombre=e.nombre, cliente_telefono=e.telefono, cliente_email=e.email,
            servicio_nombre=servicio.nombre, precio=servicio.precio, sena=servicio.sena,
            politica_version=vigente.version, politica_texto=vigente.texto, espera_id=e.id)
        ocupar_bloques(s, oferta, ahora=momento)  # si choca, deshace todo y levanta HorarioOcupado
        # Recién ahora la fila de la espera (primero la reserva y sus bloques). Si ya no está activa (se dio de baja en
        # este instante), no hay oferta.
        if s.execute(update(Espera).where(Espera.id == e.id, Espera.estado == "activa").values(estado="ofrecida")
                     .execution_options(synchronize_session=False)).rowcount != 1:
            s.rollback()
            return None  # se mira de nuevo, sin esa
        apartar = miradas is not None and miradas[servicio.id].provisionales
        if not apartar:
            avisos.anotar_oferta(s, oferta, ahora=momento)
        s.commit()
    if apartar:
        apartada = agendas.apartar_oferta(oferta.id, ahora=momento)
        if not apartada:
            return apartada
    registro.info("Reservas: se ofreció un turno del negocio %s a la lista de espera (reserva %s)", negocio_id,
                  oferta.id)
    return True


def ofrecer(negocio_id: str, *, ahora: datetime | None = None) -> int:
    """Mira los horarios libres del negocio y se los ofrece a quienes esperan, en orden de llegada. Devuelve cuántas
    ofertas armó. Se puede llamar cuantas veces haga falta y desde varios lugares a la vez: cada oferta es una
    transacción, las de un mismo negocio van de a una y el horario lo decide el UNIQUE de res_bloques."""
    reloj = (lambda: ahora) if ahora is not None else disponibilidad._ahora
    with sesion() as s:
        if not s.scalar(select(func.count()).select_from(Espera).where(Espera.negocio_id == negocio_id,
                                                                       Espera.estado.in_(EN_LA_LISTA))):
            return 0  # lo de siempre: nadie espera (las pendientes no cuentan)
    from .agendas import flujo as agendas  # acá adentro: importa este módulo

    _soltar_las_que_no_siguen(negocio_id, reloj())
    agendas.soltar_pendientes(negocio_id, ahora=ahora)
    hechas = 0
    for _ in range(OFERTAS_POR_PASADA):
        try:
            hecha = _ofrecer_una(negocio_id, reloj(), agendas.mirar_para_ofrecer(negocio_id, ahora=reloj()))
        except HorarioOcupado:
            continue
        if hecha is False:
            break
        hechas += bool(hecha)
    return hechas


def se_libero(negocio_id: str, *, ahora: datetime | None = None) -> None:
    """Para quien acaba de dejar libre un horario (una cancelación, un horario que el dueño liberó, un día que volvió a
    abrir): lo llama después de su commit. Nunca levanta un error: lo que se canceló ya está guardado y un problema
    acá no lo puede romper (la tarea periódica lo intenta de nuevo)."""
    try:
        ofrecer(negocio_id, ahora=ahora)
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: no se pudo ofrecer a la lista de espera del negocio %s (%s)", negocio_id,
                         type(error).__name__)


def tarea_periodica(*, ahora: datetime | None = None) -> dict[str, int]:
    """Cada tanto (la llama el ciclo de la app): vence las esperas cuya ventana terminó y las que nadie confirmó, suelta las ofertas que nadie
    tomó y ofrece lo que esté libre. Es la que encuentra lo que no avisa nadie: una retención que venció sin pagar, una
    oferta que venció, un horario que se agregó desde el alta."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        vencidas = s.execute(update(Espera).where(Espera.estado == "activa", Espera.hasta <= momento)
                             .values(estado="vencida").execution_options(synchronize_session=False)).rowcount
        # Una que nadie confirmó puede tener el email de otra persona: sus datos se borran acá, no a los 12 meses. Recién
        # a las 24 horas del último mail, aunque los días pedidos hayan pasado antes: el tope de mails por dirección
        # cuenta con ese email, y borrarlo antes lo volvería a cero. La huella del código queda, para poder decirle
        # «venció» a quien toque el link tarde.
        vencidas += s.execute(
            update(Espera).where(Espera.estado == "pendiente", Espera.pendiente_hasta <= momento)
            .values(estado="vencida", datos_borrados=momento, **_SIN_DATOS)
            .execution_options(synchronize_session=False)).rowcount
        # Lo mismo si salió de la lista sin haber confirmado. La llave queda: repetir la baja no es un error.
        s.execute(update(Espera).where(Espera.estado == "baja", Espera.confirmada.is_(None),
                                       Espera.pendiente_hasta <= momento, Espera.email != "")
                  .values({campo: "" for campo in _SIN_DATOS if campo != "baja_llave"})
                  .execution_options(synchronize_session=False))
        s.commit()
    with sesion() as s:
        negocios = s.scalars(select(Espera.negocio_id).where(Espera.estado.in_(EN_LA_LISTA)).distinct()
                             .order_by(Espera.negocio_id)).all()
        # Y los que tienen una oferta vencida de alguien que ya no espera (se dio de baja con la oferta en curso).
        con_vencidas = s.scalars(select(Reserva.negocio_id).where(
            Reserva.espera_id.is_not(None), Reserva.estado == "retenida", Reserva.vence <= momento).distinct()).all()
    ofertas = 0
    for negocio_id in sorted({*negocios, *con_vencidas}):
        try:
            if negocio_id not in negocios:
                _soltar_las_que_no_siguen(negocio_id, momento)
                continue
            ofertas += ofrecer(negocio_id, ahora=ahora)
        except Exception as error:  # noqa: BLE001  sigue con el próximo negocio
            registro.warning("Reservas: falló la lista de espera del negocio %s (%s)", negocio_id, type(error).__name__)
    return {"vencidas": vencidas, "ofertas": ofertas}


# --- Para la agenda y las métricas (solo leen) ---

DIAS_DE_LA_CUENTA = 30


def recuperados(s, negocio_id: str, momento: datetime) -> Recuperados:
    """Los turnos que la lista de espera le recuperó a un negocio en los últimos DIAS_DE_LA_CUENTA días: las ofertas
    que terminaron en una reserva confirmada, y sus señas. Sin nada de las personas. Un turno recuperado que después
    se canceló no cuenta: al dueño se le dice lo que le quedó en la agenda."""
    desde = momento - timedelta(days=DIAS_DE_LA_CUENTA)
    de_la_lista = (Reserva.negocio_id == negocio_id, Reserva.espera_id.is_not(None),
                   Reserva.confirmada_en.is_not(None), Reserva.confirmada_en > desde,
                   Reserva.estado.in_(("confirmada", "asistio", "ausente")))
    turnos = s.scalar(select(func.count()).select_from(Reserva).where(*de_la_lista))
    pesos = s.scalar(select(func.coalesce(func.sum(Pago.monto), 0)).join(Reserva, Reserva.id == Pago.reserva_id)
                     .where(*de_la_lista, Pago.estado == "aprobado"))
    esperando = s.scalar(select(func.count()).select_from(Espera).where(
        Espera.negocio_id == negocio_id, Espera.estado.in_(EN_LA_LISTA), Espera.hasta > momento))
    return Recuperados(dias=DIAS_DE_LA_CUENTA, turnos=turnos, senas_pesos=int(pesos), esperando=esperando)


def borrar_datos_viejos(s, limite: datetime, momento: datetime) -> int:
    """Para retencion.py: nombre, email, teléfono y la llave de baja de las esperas cuya ventana terminó antes de
    «limite», y las huellas de sus códigos. La fila queda, sin datos de la persona, para las métricas. Quien llama hace
    el commit."""
    s.execute(delete(CodigoDeEspera).where(CodigoDeEspera.espera_id.in_(
        select(Espera.id).where(Espera.hasta < limite))).execution_options(synchronize_session=False))
    return s.execute(update(Espera).where(Espera.hasta < limite, Espera.datos_borrados.is_(None))
                     .values(datos_borrados=momento, **_SIN_DATOS)
                     .execution_options(synchronize_session=False)).rowcount

