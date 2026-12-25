"""Lo que el dueño ocupa o cierra desde su agenda: los turnos que dio por fuera (WhatsApp, teléfono, mostrador) y los días
que no atiende.

- Ocupar un horario toma los mismos bloques de 5 minutos que una reserva, con reservas.ocupar_bloques: decide el UNIQUE
  de res_bloques (regla 2). Así ver_horarios, /reservar y la retención de la seña lo respetan sin un camino nuevo.
- Nunca pisa una reserva del puente. Si alguien está pagando la seña de ese horario, gana esa retención: ya estaba.
- Es un bloqueo, no una reserva: no guarda nada de la persona y no cuenta en las métricas. El rótulo sale de una lista
  fija y no es texto libre, para que nadie anote ahí un nombre ni un motivo de consulta (regla 3).
- Cerrar días es una Excepcion. Los turnos que ya estaban siguen en pie: se avisa cuántos.
- Los feriados nacionales están cerrados solos para el que no los atiende (feriados.py). Desde acá se abre uno puntual;
  para volver a cerrarlo está «Cerrar el día», el mismo de cualquier otro.
- Cerrar y reservar se esperan: cerrar toma la fila del negocio (FOR UPDATE) y reservas.retener la toma compartida
  antes de mirar las excepciones. Así una reserva no entra en un día que se está cerrando sin que el dueño la vea.

Solo lo llaman las rutas de la agenda (con la llave del dueño) y el alta (con ADMIN_CLAVE); nunca una tool.
"""

from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, or_, select

from . import disponibilidad, feriados
from .disponibilidad import DatoInvalido, NoExiste, _instante, es_id
from .modelos import (
    MINUTOS_BLOQUE, ZONA_HORARIA, Bloque, Bloqueo, DiaSuelto, Excepcion, FeriadoAbierto, Negocio, Recurso, Reserva,
    Servicio,
)
from .reservas import HorarioOcupado, TransicionInvalida, _transaccion, _viva, ocupar_bloques, se_libero
from .textos import limpiar

ROTULOS = ("whatsapp", "telefono", "mostrador")
MAXIMO_MINUTOS = 720
DIAS_ADELANTE = 366
# Hasta cuándo se le muestran los feriados al dueño en su agenda.
DIAS_DE_FERIADOS = 90
_NO_EXISTE = "No existe ese negocio."
_YA_LO_TENIAS = "Ese horario ya lo tenías ocupado."


class BloqueoDeLaAgenda(BaseModel):
    id: str | None = Field(description="Para liberarlo. null sin la llave ni la clave.")
    dia: str = Field(description="AAAA-MM-DD, Argentina.")
    hora: str = Field(description="HH:MM de inicio, Argentina.")
    hora_fin: str = Field(description="HH:MM de fin, Argentina.")
    recurso_id: str | None
    profesional: str
    rotulo: str | None = Field(description="whatsapp, telefono o mostrador. null si no se eligió, sin la llave ni la "
                                           "clave, y siempre en el demo.")


class CierreDeLaAgenda(BaseModel):
    id: str | None = Field(description="Para volver a abrir. null sin la llave ni la clave.")
    desde: date
    hasta: date = Field(description="El último día cerrado.")
    recurso_id: str | None = Field(description="null = todo el negocio.")
    profesional: str | None = Field(description="null = todo el negocio.")


class QuienAtiende(BaseModel):
    recurso_id: str
    profesional: str


class FeriadoDeLaAgenda(BaseModel):
    dia: str = Field(description="AAAA-MM-DD, Argentina.")
    nombre: str
    atiende: bool = Field(description="true si ese día se ofrecen turnos: el negocio atiende los feriados o abrió ese, y "
                                      "no cerró el día; o algún profesional cargó un horario para ese día puntual.")
    solo: list[QuienAtiende] = Field(default_factory=list, description="Si atienden solo algunos (los demás siguen "
                                                                       "cerrados por el feriado), quiénes. Vacío: "
                                                                       "todos o nadie.")


class CierreHecho(BaseModel):
    cierre: CierreDeLaAgenda
    turnos_en_pie: int = Field(description="Cuántos turnos ya dados caen en esos días: no se cancelan solos.")


class Hecho(BaseModel):
    ok: bool = True


# --- Leer ---


def del_bloqueo(bloqueo: Bloqueo, profesional: str, *, con_clave: bool, demo: bool) -> BloqueoDeLaAgenda:
    inicio, fin = bloqueo.inicio.astimezone(ZONA_HORARIA), bloqueo.fin.astimezone(ZONA_HORARIA)
    return BloqueoDeLaAgenda(
        id=bloqueo.id if con_clave else None, dia=inicio.date().isoformat(), hora=inicio.strftime("%H:%M"),
        hora_fin=fin.strftime("%H:%M"), recurso_id=bloqueo.recurso_id if con_clave else None,
        profesional=limpiar(profesional), rotulo=(bloqueo.rotulo or None) if con_clave and not demo else None)


def dias_enteros(excepcion: Excepcion) -> tuple[date, date] | None:
    """(primer día, último día) si cierra días enteros de Buenos Aires; si no, None."""
    desde, hasta = excepcion.desde.astimezone(ZONA_HORARIA), excepcion.hasta.astimezone(ZONA_HORARIA)
    if (desde.hour, desde.minute, hasta.hour, hasta.minute) != (0, 0, 0, 0):
        return None
    return desde.date(), hasta.date() - timedelta(days=1)


def del_cierre(excepcion: Excepcion, profesional: str | None, *, con_clave: bool) -> CierreDeLaAgenda | None:
    dias = dias_enteros(excepcion)
    if dias is None:
        return None
    return CierreDeLaAgenda(id=excepcion.id if con_clave else None, desde=dias[0], hasta=dias[1],
                            recurso_id=excepcion.recurso_id if con_clave else None,
                            profesional=limpiar(profesional) if profesional else None)


# --- Ocupar y liberar un horario ---


def _negocio(s, negocio_id: object) -> Negocio:
    negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def _recurso(s, negocio: Negocio, recurso_id: str | None) -> Recurso:
    if recurso_id is not None:
        recurso = s.get(Recurso, recurso_id) if es_id(recurso_id) else None
        if recurso is None or recurso.negocio_id != negocio.id or not recurso.activo:
            raise NoExiste("Ese profesional no es de este negocio.")
        return recurso
    activos = s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id, Recurso.activo.is_(True))).all()
    if len(activos) != 1:
        raise DatoInvalido("Elegí de quién es la agenda." if activos else "Este negocio no tiene a nadie que atienda.")
    return activos[0]


def _minutos_de(hora: object) -> int:
    partes = hora.split(":") if isinstance(hora, str) and len(hora) == 5 and hora.isascii() else []
    if len(partes) != 2 or not all(len(p) == 2 and p.isdigit() for p in partes):
        raise DatoInvalido("La hora va como HH:MM, por ejemplo 10:00.")
    minutos = int(partes[0]) * 60 + int(partes[1])
    if int(partes[0]) > 23 or int(partes[1]) > 59 or minutos % MINUTOS_BLOQUE:
        raise DatoInvalido("La hora va en múltiplos de 5 minutos, por ejemplo 10:05.")
    return minutos


def _dia_valido(dia: date, hoy: date) -> None:
    if not hoy <= dia <= hoy + timedelta(days=DIAS_ADELANTE):
        raise DatoInvalido("Elegí un día desde hoy y hasta dentro de un año.")


def ocupar(negocio_id: object, *, dia: date, hora: str, duracion_minutos: int | None = None,
           servicio_id: str | None = None, recurso_id: str | None = None, rotulo: str | None = None,
           ahora: datetime | None = None) -> BloqueoDeLaAgenda:
    """Ocupa un horario que el negocio dio por fuera. Dura duracion_minutos, o lo que dura el servicio (con su buffer).

    También fuera del horario de atención: el dueño sabe cuándo atiende. Errores: NoExiste, DatoInvalido y HorarioOcupado
    si pisa una reserva (la que sea, también una retenida que espera la seña) u otro bloqueo: no cambia nada.
    """
    momento = ahora or disponibilidad._ahora()
    minutos = _minutos_de(hora)
    _dia_valido(dia, momento.astimezone(ZONA_HORARIA).date())
    if rotulo is not None and rotulo not in ROTULOS:
        raise DatoInvalido("El rótulo es whatsapp, telefono o mostrador.")
    if (duracion_minutos is None) == (servicio_id is None):
        raise DatoInvalido("Elegí un servicio o cuánto dura.")
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id)
        recurso = _recurso(s, negocio, recurso_id)
        if servicio_id is not None:
            servicio = s.get(Servicio, servicio_id) if es_id(servicio_id) else None
            if servicio is None or servicio.negocio_id != negocio.id:
                raise NoExiste("Ese servicio no es de este negocio.")
            duracion_minutos = servicio.duracion_minutos + servicio.buffer_minutos
        elif not 0 < duracion_minutos <= MAXIMO_MINUTOS or duracion_minutos % MINUTOS_BLOQUE:
            raise DatoInvalido("La duración va en múltiplos de 5 minutos y hasta 12 horas.")
        inicio = _instante(dia, minutos)
        bloqueo = Bloqueo(creado=momento, negocio_id=negocio.id, recurso_id=recurso.id, inicio=inicio,
                          fin=inicio + timedelta(minutes=duracion_minutos), rotulo=rotulo or "")
        if bloqueo.fin <= momento:
            raise DatoInvalido("Ese horario ya pasó.")
        try:
            ocupar_bloques(s, bloqueo, ahora=momento)
        except HorarioOcupado:
            # La transacción ya se deshizo: se mira quién estaba, solo para explicarlo.
            raise HorarioOcupado(_quien_esta(s, recurso_id=recurso.id, desde=inicio,
                                             hasta=inicio + timedelta(minutes=duracion_minutos), momento=momento)) from None
        hecho = del_bloqueo(bloqueo, recurso.nombre, con_clave=True, demo=negocio.demo)
        s.commit()
    return hecho


class FilaCargada(BaseModel):
    fila: int = Field(description="Qué fila de las que se mandaron, desde 1.")
    ok: bool
    ya_estaba: bool = Field(False, description="true: ese horario ya lo tenía ocupado el negocio (la misma carga dos veces).")
    motivo: str | None = Field(None, description="Por qué no entró, para mostrárselo al dueño.")


class TurnosCargados(BaseModel):
    cargados: int
    ya_estaban: int
    con_problemas: int
    filas: list[FilaCargada]


TOPE_DE_UNA_CARGA = 150  # lo que entra en un pedido de 16 KB (rutas.LARGO_MAXIMO_PEDIDO)


def ocupar_varios(negocio_id: object, turnos: list[dict], *, ahora: datetime | None = None) -> TurnosCargados:
    """Los turnos que el negocio ya tenía dados antes de usar el puente, de a varios: cada uno entra como un horario
    ocupado, por el camino de «ocupar» (los mismos bloques, el mismo UNIQUE). Sin nombre ni teléfono: de cada fila se
    acepta solo dia, hora, duracion_minutos y recurso_id. Una fila que no entra no frena a las demás: se dice cuál y por
    qué. Cargar lo mismo dos veces no duplica nada."""
    momento = ahora or disponibilidad._ahora()
    if len(turnos) > TOPE_DE_UNA_CARGA:
        raise DatoInvalido(f"Hasta {TOPE_DE_UNA_CARGA} turnos por vez: cargalos en partes.")
    with _transaccion(escribe=False) as s:
        _negocio(s, negocio_id)
    filas = []
    for numero, turno in enumerate(turnos, start=1):
        try:
            ocupar(negocio_id, dia=turno["dia"], hora=turno["hora"], duracion_minutos=turno["duracion_minutos"],
                   recurso_id=turno.get("recurso_id"), ahora=momento)
            filas.append(FilaCargada(fila=numero, ok=True))
        except HorarioOcupado as falla:
            # «Ya estaba» es solo el mismo turno cargado dos veces: mismo profesional, misma hora y misma duración. Uno
            # que pisa a otro a medias es un problema: si no, una parte quedaría libre sin que nadie lo vea.
            ya_estaba = str(falla) == _YA_LO_TENIAS and _es_el_mismo(negocio_id, turno)
            motivo = _SE_PISA if str(falla) == _YA_LO_TENIAS and not ya_estaba else str(falla)
            filas.append(FilaCargada(fila=numero, ok=False, ya_estaba=ya_estaba, motivo=motivo))
        except (DatoInvalido, NoExiste) as falla:
            filas.append(FilaCargada(fila=numero, ok=False, motivo=str(falla)))
    return TurnosCargados(cargados=sum(f.ok for f in filas), ya_estaban=sum(f.ya_estaba for f in filas),
                          con_problemas=sum(not f.ok and not f.ya_estaba for f in filas), filas=filas)


_SE_PISA = ("Se pisa con otro horario que ya tenías ocupado, pero no es el mismo: empieza o termina a otra hora. Revisá "
            "cuál de los dos vale y corregilo desde la agenda.")


def _es_el_mismo(negocio_id: object, turno: dict) -> bool:
    """¿Ya hay un horario ocupado igual a esta fila (mismo inicio, misma duración y, si lo dice, mismo profesional)?"""
    inicio = _instante(turno["dia"], _minutos_de(turno["hora"]))
    fin = inicio + timedelta(minutes=turno["duracion_minutos"])
    de_quien = (Bloqueo.recurso_id == turno["recurso_id"],) if turno.get("recurso_id") else ()
    with _transaccion(escribe=False) as s:
        return s.scalar(select(Bloqueo.id).where(Bloqueo.negocio_id == negocio_id, Bloqueo.inicio == inicio,
                                                 Bloqueo.fin == fin, *de_quien).limit(1)) is not None


def _quien_esta(s, *, recurso_id: str, desde: datetime, hasta: datetime, momento: datetime) -> str:
    vivas = set(s.execute(select(Reserva.estado, Reserva.espera_id).join(Bloque, Bloque.reserva_id == Reserva.id).where(
        Bloque.recurso_id == recurso_id, Bloque.inicio >= desde, Bloque.inicio < hasta, _viva(momento))).all())
    estados = {estado for estado, _ in vivas}
    if estados == {"retenida"} and all(espera_id for _, espera_id in vivas):
        return ("Ese horario se le ofreció a alguien de la lista de espera y está guardado para esa persona por unos "
                "minutos. Si no lo toma, se libera solo.")
    if estados == {"retenida"}:
        return ("Ya hay una reserva a esa hora: está esperando que paguen la seña. Si no la pagan, el horario se libera "
                "solo en unos minutos.")
    if estados or not s.scalar(select(func.count()).select_from(Bloque).where(
            Bloque.recurso_id == recurso_id, Bloque.inicio >= desde, Bloque.inicio < hasta,
            Bloque.bloqueo_id.is_not(None))):
        return "Ya hay una reserva a esa hora."
    return _YA_LO_TENIAS


def liberar(bloqueo_id: object, *, negocio_id: str) -> Hecho:
    """Borra un bloqueo de este negocio y suelta su horario. El de otro negocio no existe para él. Una reserva no se
    libera por acá: se cancela."""
    with _transaccion() as s:
        bloqueo = s.scalars(select(Bloqueo).where(Bloqueo.id == bloqueo_id, Bloqueo.negocio_id == negocio_id)
                            .with_for_update()).first() if es_id(bloqueo_id) else None
        if bloqueo is None:
            raise NoExiste("Ese horario ya estaba liberado.")
        s.execute(delete(Bloque).where(Bloque.bloqueo_id == bloqueo.id))
        s.delete(bloqueo)
        s.commit()
    se_libero(negocio_id)  # un horario que el dueño libera sí se ofrece a la lista de espera
    return Hecho()


# --- Cerrar y volver a abrir días ---


# Cuántas ausencias y días cerrados con algo por delante puede tener un negocio. Cada una se vuelve a abrir en cada
# consulta de horarios (también las públicas): sin tope, quien tiene la llave de una agenda la llenaría hasta frenar a
# todos. Un consultorio no llega ni cerca.
TOPE_DE_CIERRES = 200
# Cuántos horarios ocupados trae la agenda, por fecha. Una carga de turnos ya dados llega a 1.000 filas: entran dos. Si
# hay más, la agenda lo dice (Agenda.hay_mas).
TOPE_DE_LA_AGENDA = 2000
SIN_LUGAR_PARA_OTRO = (f"Ya hay {TOPE_DE_CIERRES} ausencias y días cerrados cargados para más adelante, que es el "
                       "máximo. Borrá los que ya no valgan y cargá este de nuevo.")


def con_lugar_para_otro(s, negocio: Negocio, momento: datetime, *, sin: str | None = None) -> None:
    """TransicionInvalida si el negocio ya llegó al tope. Quien llama tomó la fila del negocio (FOR UPDATE): dos
    pedidos a la vez no se pasan los dos. «sin»: la que se está editando, que no cuenta contra sí misma.

    Cuenta lo mismo que lee una consulta de horarios de hoy en adelante (disponibilidad.cierres_entre): lo que no se
    repite y no terminó antes de hoy, y lo que se repite mientras le pueda quedar una vez."""
    hoy = momento.astimezone(ZONA_HORARIA).date()
    vigente = or_(and_(Excepcion.repite_cada == 0, Excepcion.hasta > _instante(hoy, 0)),
                  disponibilidad.repetida_vigente(hoy))
    cuenta = select(func.count()).select_from(Excepcion).where(
        Excepcion.negocio_id == negocio.id, Excepcion.tipo != "feriado", vigente)
    if sin is not None:
        cuenta = cuenta.where(Excepcion.id != sin)
    if s.scalar(cuenta) >= TOPE_DE_CIERRES:
        raise TransicionInvalida(SIN_LUGAR_PARA_OTRO)


def anotar_cierre(s, negocio: Negocio, desde: date, hasta: date, momento: datetime,
                  recurso: Recurso | None = None) -> tuple[Excepcion, int]:
    """Anota el cierre de esos días (los dos incluidos) y devuelve también cuántos turnos quedan en pie adentro. Quien
    llama ya tomó la fila del negocio (FOR UPDATE) y hace el commit. Cerrar dos veces lo mismo no lo anota de nuevo."""
    inicio, fin = _instante(desde, 0), _instante(hasta, 24 * 60)
    de_quien = Excepcion.recurso_id == recurso.id if recurso else Excepcion.recurso_id.is_(None)
    cierre = s.scalars(select(Excepcion).where(Excepcion.negocio_id == negocio.id, de_quien, Excepcion.desde == inicio,
                                               Excepcion.hasta == fin, Excepcion.repite_cada == 0)).first()
    if cierre is None:
        con_lugar_para_otro(s, negocio, momento)
        cierre = Excepcion(negocio_id=negocio.id, recurso_id=recurso.id if recurso else None,
                           tipo="vacaciones" if recurso else "cierre", desde=inicio, hasta=fin, creado=momento)
        s.add(cierre)
        s.flush()
    en_pie = s.scalar(select(func.count()).select_from(Reserva).where(
        Reserva.negocio_id == negocio.id, _viva(momento), Reserva.inicio < fin, Reserva.fin > inicio,
        Reserva.inicio > momento, *([Reserva.recurso_id == recurso.id] if recurso else [])))
    return cierre, en_pie


def _para_cerrar(s, negocio_id: object) -> Negocio:
    _negocio(s, negocio_id)
    return s.scalars(select(Negocio).where(Negocio.id == negocio_id).with_for_update()).one()


def cerrar(negocio_id: object, *, desde: date, hasta: date | None = None, recurso_id: str | None = None,
           ahora: datetime | None = None) -> CierreHecho:
    """Cierra un día o un rango, los dos incluidos, para todo el negocio o para un profesional."""
    momento = ahora or disponibilidad._ahora()
    hasta = hasta or desde
    hoy = momento.astimezone(ZONA_HORARIA).date()
    _dia_valido(desde, hoy)
    _dia_valido(hasta, hoy)
    if hasta < desde:
        raise DatoInvalido("El último día no puede ser anterior al primero.")
    with _transaccion() as s:
        negocio = _para_cerrar(s, negocio_id)
        recurso = _recurso(s, negocio, recurso_id) if recurso_id is not None else None
        cierre, en_pie = anotar_cierre(s, negocio, desde, hasta, momento, recurso)
        hecho = CierreHecho(cierre=del_cierre(cierre, recurso.nombre if recurso else None, con_clave=True),
                            turnos_en_pie=en_pie)
        s.commit()
    return hecho


def abrir(cierre_id: object, *, negocio_id: str) -> Hecho:
    """Saca un cierre de días enteros de este negocio: esos días vuelven a ofrecerse."""
    with _transaccion() as s:
        cierre = s.get(Excepcion, cierre_id) if es_id(cierre_id) else None
        if cierre is None or cierre.negocio_id != negocio_id or dias_enteros(cierre) is None or cierre.repite_cada:
            raise NoExiste("Esos días ya estaban abiertos.")
        s.delete(cierre)
        s.commit()
    se_libero(negocio_id)  # los días que vuelven a abrir, también
    return Hecho()


def _cerrado_a_mano(s, negocio_id: str, dia: date) -> bool:
    desde, hasta = _instante(dia, 0), _instante(dia, 24 * 60)
    return any(inicio <= desde and fin >= hasta for _, inicio, fin in disponibilidad.cierres_entre(
        s, negocio_id, desde, hasta, de=(Excepcion.recurso_id.is_(None),)))


def abrir_feriado(negocio_id: object, dia: date, *, ahora: datetime | None = None) -> Hecho:
    """El dueño atiende ese feriado nacional: ese día vuelve a ofrecerse, solo ese. Abrirlo dos veces no cambia nada."""
    momento = ahora or disponibilidad._ahora()
    _dia_valido(dia, momento.astimezone(ZONA_HORARIA).date())
    if feriados.nombre(dia) is None:
        raise DatoInvalido("Ese día no es un feriado nacional.")
    with _transaccion() as s:
        negocio = _para_cerrar(s, negocio_id)  # con la fila tomada: dos toques a la vez van de a uno
        if _cerrado_a_mano(s, negocio.id, dia):
            raise DatoInvalido("Ese feriado además está cerrado por vos: abrilo desde «Días cerrados».")
        if dia in feriados.cerrados(s, negocio.id, dia, dia):
            s.add(FeriadoAbierto(negocio_id=negocio.id, dia=dia, creado=momento))
        s.commit()
        nid = negocio.id
    se_libero(nid)  # un día que abre se ofrece a la lista de espera
    return Hecho()


def con_dia_suelto(s, negocio_id: str, dias, *,
                   momento: datetime | None = None) -> dict[date, dict[str, list[tuple[datetime, datetime]]]]:
    """De esos días, los ratos en que cada profesional activo atiende por tener cargado «otro horario un día», sin los
    que tapa entero una ausencia (suya o del negocio, aunque sea de unas horas).

    Con «momento» se mira solo lo que queda del rato: el que tocó «Hoy no llego» a mitad de la mañana ya no atiende,
    aunque haya atendido un rato. Uno que ya terminó se mira por su último bloque, así que sigue contando si nadie lo
    cortó."""
    dias = sorted(dias)
    if not dias:
        return {}
    filas = s.execute(select(DiaSuelto.dia, DiaSuelto.recurso_id, DiaSuelto.desde, DiaSuelto.hasta)
                      .join(Recurso, Recurso.id == DiaSuelto.recurso_id).where(
        DiaSuelto.negocio_id == negocio_id, DiaSuelto.dia.in_(dias), Recurso.activo.is_(True))).all()
    if not filas:
        return {}
    cierres = sorted(((inicio, fin, e.recurso_id) for e, inicio, fin in disponibilidad.cierres_entre(
        s, negocio_id, _instante(dias[0], 0), _instante(dias[-1], 24 * 60))), key=lambda c: c[:2])
    abren: dict[date, dict[str, list[tuple[datetime, datetime]]]] = {}
    for dia, recurso_id, desde, hasta in filas:
        inicio, fin = _instante(dia, desde), _instante(dia, hasta)
        libre_desde = inicio if momento is None else max(
            inicio, min(momento, fin - timedelta(minutes=MINUTOS_BLOQUE)))
        for cierra, abre, de_quien in cierres:
            if de_quien in (None, recurso_id) and cierra <= libre_desde:
                libre_desde = max(libre_desde, abre)
        if libre_desde < fin:
            abren.setdefault(dia, {}).setdefault(recurso_id, []).append((inicio, fin))
    return abren


def feriados_proximos(s, negocio: Negocio, momento: datetime) -> list[FeriadoDeLaAgenda]:
    """Los feriados nacionales de los próximos DIAS_DE_FERIADOS días y si ese día el negocio atiende."""
    hoy = momento.astimezone(ZONA_HORARIA).date()
    hasta = hoy + timedelta(days=DIAS_DE_FERIADOS)
    no_atiende = feriados.cerrados(s, negocio.id, hoy, hasta)
    sueltos = con_dia_suelto(s, negocio.id, no_atiende, momento=momento)
    activos = s.execute(select(Recurso.id, Recurso.nombre).where(
        Recurso.negocio_id == negocio.id, Recurso.activo.is_(True)).order_by(Recurso.orden, Recurso.nombre)).all()
    salida = []
    for dia in feriados.entre(hoy, hasta):
        atienden = [QuienAtiende(recurso_id=recurso_id, profesional=limpiar(nombre)) for recurso_id, nombre in activos
                    if recurso_id in sueltos.get(dia, {})]
        salida.append(FeriadoDeLaAgenda(
            dia=dia.isoformat(), nombre=feriados.nombre(dia),
            atiende=bool(atienden) if dia in no_atiende else not _cerrado_a_mano(s, negocio.id, dia),
            solo=atienden if dia in no_atiende and len(atienden) < len(activos) else []))
    return salida


def proximos(s, negocio: Negocio, desde: datetime, *, con_clave: bool):
    """(bloqueos, cierres) del negocio que no terminaron antes de «desde», en orden, para la agenda. De los bloqueos trae
    uno más que TOPE_DE_LA_AGENDA si no entran todos: así quien llama lo sabe y lo dice."""
    nombres = dict(s.execute(select(Recurso.id, Recurso.nombre).where(Recurso.negocio_id == negocio.id)).all())
    bloqueos = s.scalars(select(Bloqueo).where(Bloqueo.negocio_id == negocio.id, Bloqueo.fin > desde)
                         .order_by(Bloqueo.inicio, Bloqueo.id).limit(TOPE_DE_LA_AGENDA + 1)).all()
    # Los días cerrados de siempre: enteros y de una sola vez. Las ausencias de unas horas o que se repiten se ven en
    # «No atiendo» (ausencias.py), que las muestra todas.
    excepciones = s.scalars(select(Excepcion).where(Excepcion.negocio_id == negocio.id, Excepcion.hasta > desde,
                                                    Excepcion.repite_cada == 0)
                            .order_by(Excepcion.desde, Excepcion.id).limit(TOPE_DE_CIERRES)).all()
    return ([del_bloqueo(b, nombres.get(b.recurso_id, ""), con_clave=con_clave, demo=negocio.demo) for b in bloqueos],
            [c for e in excepciones
             if (c := del_cierre(e, nombres.get(e.recurso_id) if e.recurso_id else None, con_clave=con_clave))])
