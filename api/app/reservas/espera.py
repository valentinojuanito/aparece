"""La lista de espera que rellena cancelaciones (mejora 3).

Si no hay turno, la persona se anota para un servicio y unos días (anotar). Cuando un turno queda libre se le ofrece a
la primera de la lista a la que le sirve: el turno queda retenido para ella MINUTOS_OFERTA minutos y le llega un mail
con el link para tomarlo. Si no lo toma, pasa a la siguiente.

Cómo está hecho:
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
from sqlalchemy import delete, func, or_, select, update

from ..db import sesion
from . import avisos, catalogo, disponibilidad, mensajes, politica
from .ajustes import ajustes
from .clientes import (enmascarar_email, enmascarar_telefono, normalizar_telefono, validar_canal, validar_email,
                       validar_nombre)
from .disponibilidad import (AVISO_DEMO, DatoInvalido, ErrorDeConsulta, NegocioDeLaConsulta, NoExiste,
                             ServicioDeLaConsulta, _dia, _instante, es_id, horarios_libres)
from .modelos import ZONA_HORARIA, Bloque, Espera, Negocio, Pago, Reserva, Servicio
from .reservas import HorarioOcupado, _compartir_negocio, _tomar, _transaccion, ocupar_bloques
from .textos import limpiar

registro = logging.getLogger(__name__)

# Cuánto se le guarda el turno a quien se le ofrece. Es un plazo propio: la retención de una reserva común sigue
# saliendo de RESERVAS_MINUTOS_RETENCION.
MINUTOS_OFERTA = 20
PLAZO = timedelta(minutes=MINUTOS_OFERTA)
# Cuántas esperas vivas puede tener una persona (la misma casilla o el mismo teléfono), contando todos los negocios.
TOPE_ACTIVAS = 3
VIVAS = ("activa", "ofrecida")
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


class SinListaDeEspera(ErrorDeConsulta):
    """El negocio no anota a nadie: el aviso no podría salir (RESERVAS_SOLO_DEMO cerrado, mails sin configurar)."""


class HayHorarios(ErrorDeConsulta):
    """En esa ventana hay horarios libres: se reserva, no se espera."""


class LimiteDeEsperas(ErrorDeConsulta):
    """Esa persona ya tiene TOPE_ACTIVAS esperas vivas."""


class EsperaPublica(BaseModel):
    espera_id: str = Field(description="Número de la espera. No es una reserva.")
    estado: str = Field(description="activa (esperando), ofrecida (se liberó un turno y lo tiene guardado), reservo, "
                                    "vencida (pasaron los días que pidió) o baja.")
    ya_estaba: bool = Field(description="true si esa persona ya estaba anotada para ese servicio y esos días: no se "
                                        "anotó de nuevo.")
    negocio: NegocioDeLaConsulta
    servicio: ServicioDeLaConsulta
    desde: date = Field(description="Primer día que le sirve (Argentina).")
    hasta: date = Field(description="Último día que le sirve, incluido. Al terminar ese día la espera vence sola.")
    minutos_para_tomarlo: int = Field(description="Cuando se libera un turno, cuántos minutos lo tiene guardado antes de "
                                                  "que pase a la siguiente persona.")
    email: str = Field(description="Enmascarado. Ahí llega el aviso.")
    telefono: str | None = Field(description="Enmascarado. null si no lo dejó.")
    avisa: bool = Field(description="true si cuando se libere un turno le llega un mail a esa dirección. false en un "
                                    "negocio de demostración: no le prometas el mail.")
    link_baja: str | None = Field(description="Link para salir de la lista de espera. Pasáselo a la persona tal cual: "
                                              "solo sirve para eso. null si no hay.")
    proximo_paso: str = Field(description="Qué sigue, para decírselo a la persona.")
    avisos: list[str] = Field(description="Aclaraciones del sistema sobre esta respuesta.")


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


def _publicar(e: Espera, negocio: Negocio, servicio: Servicio, *, ya_estaba: bool) -> EsperaPublica:
    desde = e.desde.astimezone(ZONA_HORARIA).date()
    hasta = (e.hasta - timedelta(microseconds=1)).astimezone(ZONA_HORARIA).date()
    avisa = avisos.avisa_por_mail(negocio)
    if negocio.demo:
        paso = ("Lista de espera de prueba en un negocio de demostración: no hay turnos reales y no se manda ningún "
                "aviso de verdad (solo le llega a quien administra la prueba). No es una reserva.")
    else:
        paso = (f"Quedó en la lista de espera para esos días. No es una reserva: todavía no hay turno. Si se libera uno, "
                f"le llega un mail a la dirección que dejó y lo tiene guardado {MINUTOS_OFERTA} minutos: lo toma desde el "
                "link del mail (si el turno pide seña, pagándola ahí); si no lo toma a tiempo, pasa a la siguiente "
                "persona. Puede que no se libere ninguno. Para salir de la lista, el link de link_baja.")
    return EsperaPublica(
        espera_id=e.id, estado=e.estado, ya_estaba=ya_estaba,
        negocio=NegocioDeLaConsulta(id=negocio.id, nombre=limpiar(negocio.nombre), demo=negocio.demo),
        servicio=ServicioDeLaConsulta(id=servicio.id, nombre=limpiar(servicio.nombre), precio=servicio.precio,
                                      duracion_minutos=servicio.duracion_minutos, sena=servicio.sena),
        desde=desde, hasta=hasta, minutos_para_tomarlo=MINUTOS_OFERTA, email=enmascarar_email(e.email),
        telefono=enmascarar_telefono(e.telefono) if e.telefono else None, avisa=avisa,
        link_baja=mensajes.link_de_baja_de_espera(e.id, e.baja_llave), proximo_paso=paso,
        avisos=[AVISO_DEMO] if negocio.demo else [])


def anotar(negocio_id: object, servicio_id: object, desde: object, hasta: object, nombre: object, email: object,
           telefono: object = None, *, canal: str, ahora: datetime | None = None) -> EsperaPublica:
    """Anota a una persona en la lista de espera de un servicio, para los días de «desde» a «hasta» (Argentina, los dos
    incluidos). Solo si en esos días no hay ningún horario libre para ese servicio.

    El mismo pedido repetido (misma casilla, mismo nombre, mismo servicio y mismos días) devuelve la espera que ya
    estaba. Errores: DatoInvalido, NoExiste, SinListaDeEspera, HayHorarios, LimiteDeEsperas.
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
        de_la_persona = s.scalars(select(Espera).where(
            Espera.casilla == casilla, Espera.servicio_id == servicio.id, Espera.estado.in_(VIVAS),
            Espera.hasta > momento).order_by(Espera.orden)).all()
        for previa in de_la_persona:
            if (previa.desde, previa.hasta) == ventana and catalogo._normal(previa.nombre) == catalogo._normal(nombre):
                return _publicar(previa, negocio, servicio, ya_estaba=True)
        if horarios_libres(s, servicio, primero, ultimo, ahora=momento):
            raise HayHorarios(HAY_HORARIOS)
        # Las del negocio de demostración se cuentan aparte, como las retenidas: ahí cualquiera prueba con el email o
        # el teléfono de otro, y eso no le puede gastar el cupo en los negocios de verdad.
        de_quien = [Espera.casilla == casilla] + ([Espera.telefono == telefono] if telefono else [])
        vivas = s.scalar(select(func.count()).select_from(Espera).join(Negocio, Negocio.id == Espera.negocio_id).where(
            or_(*de_quien), Espera.estado.in_(VIVAS), Espera.hasta > momento, Negocio.demo == negocio.demo))
        if vivas >= TOPE_ACTIVAS:
            raise LimiteDeEsperas(
                f"Ese email o ese teléfono ya está en {TOPE_ACTIVAS} listas de espera, que es el máximo. Para anotarse "
                "en otra tiene que salir de alguna (con el link que recibió al anotarse) o esperar a que venzan. No se "
                "anotó nada.")
        orden = (s.scalar(select(func.max(Espera.orden)).where(Espera.negocio_id == negocio.id)) or 0) + 1
        e = Espera(id=uuid.uuid4().hex, creado=momento, negocio_id=negocio.id, servicio_id=servicio.id,
                   desde=ventana[0], hasta=ventana[1], nombre=nombre, email=email, casilla=casilla, telefono=telefono,
                   estado="activa", orden=orden, origen=canal, baja_llave=secrets.token_urlsafe(24))
        s.add(e)
        s.flush()
        publica = _publicar(e, negocio, servicio, ya_estaba=False)
        s.commit()
    return publica


# --- La baja ---


def dar_de_baja(espera_id: object, llave: object, *, ahora: datetime | None = None) -> Baja:
    """Saca a la persona de la lista con la llave de su link. NoExiste, siempre con el mismo texto, si la llave no es
    la de esa espera (exista o no). Repetirlo no es un error. Si tiene una oferta en curso, sigue su plazo: lo que no
    le llega son ofertas nuevas."""
    with _transaccion() as s:
        e = s.get(Espera, espera_id) if es_id(espera_id) else None
        if e is None or not e.baja_llave or not isinstance(llave, str) or not secrets.compare_digest(
                e.baja_llave.encode(), llave.encode("utf-8", "surrogatepass")):
            raise NoExiste(_LINK_QUE_NO_ES)
        s.execute(update(Espera).where(Espera.id == e.id, Espera.estado.in_(VIVAS)).values(estado="baja")
                  .execution_options(synchronize_session=False))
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


def _candidata(s, negocio: Negocio, momento: datetime):
    """La primera espera, en orden de llegada, a la que le sirve un horario libre, con ese horario. None si ninguna."""
    senas = catalogo.toma_senas(negocio)
    # El turno tiene que poder tomarse hasta el último minuto de la oferta: que siga cumpliendo la anticipación mínima.
    desde_cuando = momento + PLAZO + timedelta(minutes=ajustes().anticipacion_minutos)
    libres: dict[tuple[str, date, date], list] = {}
    con_cupo = avisos.con_cupo(s, momento)
    for esperas in _en_orden_de_llegada(s, negocio, momento):
        ya_ofrecidos = set(s.execute(select(Reserva.espera_id, Reserva.recurso_id, Reserva.inicio).where(
            Reserva.espera_id.in_([e.id for e in esperas]))).tuples().all())
        for e in esperas:
            if not avisos.le_llegaria(negocio, e.email) or not con_cupo(e.email):
                continue  # el mail no saldría: no se le retiene un turno a quien no se va a enterar
            servicio = s.get(Servicio, e.servicio_id)
            if servicio is None or not servicio.activo or (servicio.sena > 0 and not senas):
                continue
            primero = e.desde.astimezone(ZONA_HORARIA).date()
            ultimo = (e.hasta - timedelta(microseconds=1)).astimezone(ZONA_HORARIA).date()
            clave = (servicio.id, primero, ultimo)
            if clave not in libres:
                libres[clave] = horarios_libres(s, servicio, primero, ultimo, ahora=momento)
            for horario in libres[clave]:
                if (e.desde <= horario.inicio < e.hasta and horario.inicio >= desde_cuando
                        and (e.id, horario.recurso_id, horario.inicio) not in ya_ofrecidos):
                    return e, servicio, horario
    return None


def _ofrecer_una(negocio_id: str, momento: datetime) -> bool | None:
    """Arma una oferta, si hay a quién y qué: retiene el horario para la primera de la lista y anota su aviso, todo en
    una transacción. True si la armó; False si no hay nada para ofrecer; None si hay que mirar de nuevo (no armó nada).
    HorarioOcupado si alguien tomó ese horario en el medio (no cambió nada: también se mira de nuevo)."""
    with _transaccion() as s:
        _candados(s, f"negocio:{negocio_id}")
        negocio = s.get(Negocio, negocio_id)
        if negocio is None or not habilitada(negocio):
            return False
        # Con la fila del negocio compartida, como al reservar: cerrar un día o desactivarlo espera, o ya se ve acá.
        if not _compartir_negocio(s, negocio.id):
            return False
        elegida = _candidata(s, negocio, momento)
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
        avisos.anotar_oferta(s, oferta, ahora=momento)
        s.commit()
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
                                                                       Espera.estado.in_(VIVAS))):
            return 0  # lo de siempre: nadie espera
    _soltar_las_que_no_siguen(negocio_id, reloj())
    hechas = 0
    for _ in range(OFERTAS_POR_PASADA):
        try:
            hecha = _ofrecer_una(negocio_id, reloj())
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
    """Cada tanto (la llama el ciclo de la app): vence las esperas cuya ventana terminó, suelta las ofertas que nadie
    tomó y ofrece lo que esté libre. Es la que encuentra lo que no avisa nadie: una retención que venció sin pagar, una
    oferta que venció, un horario que se agregó desde el alta."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        vencidas = s.execute(update(Espera).where(Espera.estado == "activa", Espera.hasta <= momento)
                             .values(estado="vencida").execution_options(synchronize_session=False)).rowcount
        s.commit()
    with sesion() as s:
        negocios = s.scalars(select(Espera.negocio_id).where(Espera.estado.in_(VIVAS)).distinct()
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
        Espera.negocio_id == negocio_id, Espera.estado.in_(VIVAS), Espera.hasta > momento))
    return Recuperados(dias=DIAS_DE_LA_CUENTA, turnos=turnos, senas_pesos=int(pesos), esperando=esperando)


def borrar_datos_viejos(s, limite: datetime, momento: datetime) -> int:
    """Para retencion.py: nombre, email, teléfono y la llave de baja de las esperas cuya ventana terminó antes de
    «limite». La fila queda, sin datos de la persona, para las métricas. Quien llama hace el commit."""
    return s.execute(update(Espera).where(Espera.hasta < limite, Espera.datos_borrados.is_(None))
                     .values(nombre="", email="", casilla="", telefono="", baja_llave="", datos_borrados=momento)
                     .execution_options(synchronize_session=False)).rowcount

