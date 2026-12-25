"""«No atiendo»: las ausencias del negocio o de un profesional, «Hoy no llego» y qué pasa con los turnos ya dados que
caen adentro. Todo con la llave del dueño.

- Una ausencia es una Excepcion, la misma tabla de los días cerrados de siempre: el motor (disponibilidad.py) ya la
  resta. No hay otro camino para decir «no atiendo». Puede ser de días enteros o de unas horas de un día, y repetirse cada
  semana o cada dos, con o sin fin: las repeticiones no se guardan, las abre el motor al mirar.
- Cargar, cambiar o borrar una ausencia nunca cancela ni mueve un turno. Los turnos ya dados que caen adentro se muestran
  antes de guardar (hora, servicio e inicial) y el dueño elige por cada uno: «Lo atiendo igual», «Lo atiende otro
  profesional» (solo si a esa hora atiende y está libre) o «Hay que moverlo».
- Los que hay que mover no se guardan en ningún lado: son los turnos vivos que caen en una ausencia y no tienen «Lo
  atiendo igual». Por eso, al borrar la ausencia dejan de estar pendientes solos, y una persona que estaba pagando la
  seña cuando se cerró el horario (gana su retención) aparece entre los pendientes sin que nadie la anote.
- Una ausencia no le ofrece nada a la lista de espera; al borrarla o acortarla, lo que se abre sí.
- El rótulo es opcional, de una lista fija (nunca texto libre) y solo lo ve el dueño: no sale en ninguna respuesta
  pública, ni en el historial que ve Aparecé. Al agente se le dice que no hay horarios, nunca por qué.
"""

import hashlib
from datetime import date, datetime, timedelta
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from . import disponibilidad, feriados, turnera
from .agendas import fuentes
from .bloqueos import con_lugar_para_otro
from .disponibilidad import DatoInvalido, ErrorDeConsulta, NoExiste, _instante, es_id
from .modelos import MINUTOS_BLOQUE, ZONA_HORARIA, Bloque, Excepcion, Negocio, Recurso, Reserva, Servicio
from .reservas import TransicionInvalida, _compartir_negocio, _tomar, _transaccion, _viva, ocupar_bloques, se_libero
from .textos import inicial, limpiar
from .turnera import _Datos, _hhmm, _hora_valida, _minutos

ROTULOS = {"vacaciones": "Vacaciones", "curso": "Curso o congreso", "tramite": "Trámite", "personal": "Personal"}
DIAS_ADELANTE = 366
# Cuántas ausencias se listan y cuántos turnos se muestran, como mucho.
TOPE = 200
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre")
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_NO_EXISTE = "No existe ese negocio."
_NO_ESTA = "Esa ausencia ya no está: actualizá la página."
LA_CAMBIARON = ("Esa ausencia cambió desde que abriste esta pantalla, así que no guardamos nada. Fijate cómo quedó y, si "
                "hace falta, cambiala de nuevo.")


# --- Lo que se carga ---


class AusenciaNueva(_Datos):
    recurso_id: str | None = Field(None, max_length=32, description="Quién no atiende. Sin esto, todo el negocio.")
    desde: date = Field(description="El primer día, AAAA-MM-DD (Argentina).")
    hasta: date | None = Field(None, description="El último día. Sin esto, uno solo.")
    hora_desde: str | None = Field(None, max_length=5, description="HH:MM. Con hora_hasta: solo esas horas de ese día. "
                                                                    "Sin las dos: todo el día.")
    hora_hasta: str | None = Field(None, max_length=5, description="HH:MM (24:00 = hasta el fin del día).")
    repite_cada_dias: Literal[0, 7, 14] = Field(0, description="7: todas las semanas. 14: semana por medio. 0: no se "
                                                               "repite.")
    repite_hasta: date | None = Field(None, description="El último día en que puede empezar una repetición. Sin esto, "
                                                        "no tiene fin.")
    rotulo: Literal["vacaciones", "curso", "tramite", "personal"] | None = Field(
        None, description="Opcional, de una lista fija. Solo lo ve el dueño.")

    @field_validator("hora_desde", "hora_hasta")
    @classmethod
    def _hora(cls, valor: str | None) -> str | None:
        return valor if valor is None else _hora_valida(valor)

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        ultimo = self.hasta or self.desde
        if ultimo < self.desde:
            raise ValueError("el último día no puede ser anterior al primero")
        if (self.hora_desde is None) != (self.hora_hasta is None):
            raise ValueError("las horas van las dos (desde y hasta) o ninguna")
        if self.hora_desde is not None:
            if ultimo != self.desde:
                raise ValueError("unas horas son de un solo día: para varios días, elegí todo el día")
            if _minutos(self.hora_desde) >= _minutos(self.hora_hasta):
                raise ValueError("la hora de fin tiene que ser posterior a la de inicio")
        if self.repite_cada_dias:
            if (ultimo - self.desde).days >= self.repite_cada_dias:
                raise ValueError("una ausencia que se repite no puede durar más que lo que tarda en repetirse")
            if self.repite_hasta is not None and self.repite_hasta < self.desde:
                raise ValueError("la repetición no puede terminar antes de empezar")
        elif self.repite_hasta is not None:
            raise ValueError("el fin de la repetición va solo si se repite")
        return self


class Eleccion(_Datos):
    reserva_id: str = Field(max_length=32)
    eleccion: Literal["atiendo", "otro", "mover"] = Field(description="atiendo: lo atiende igual. otro: lo atiende "
                                                          "otro profesional (recurso_id). mover: hay que moverlo.")
    recurso_id: str | None = Field(None, max_length=32, description="Solo con «otro»: quién lo atiende.")

    @model_validator(mode="after")
    def _con_quien(self) -> Self:
        if (self.eleccion == "otro") != (self.recurso_id is not None):
            raise ValueError("el profesional va solo cuando lo atiende otro")
        return self


class AusenciaConTurnos(AusenciaNueva):
    turnos: list[Eleccion] = Field(default_factory=list, max_length=TOPE,
                                   description="Qué se hace con cada turno ya dado que cae adentro. El que no viene "
                                               "queda como estaba: para mover, salvo que ya se atendiera igual.")


class AusenciaCambiada(AusenciaConTurnos):
    huella: str | None = Field(None, max_length=32, description="La «huella» de la ausencia que se veía al editarla. Si "
                                                                "ya no es esa (la cambiaron en otro lado), o no viene, "
                                                                "409 y no cambia nada.")


class HastaCuando(_Datos):
    hasta: date = Field(description="El nuevo último día (o, si se repite, el último día de la repetición).")
    huella: str | None = Field(None, max_length=32, description="Como al editar: la «huella» que se veía.")


class QuienNoLlega(_Datos):
    recurso_id: str | None = Field(None, max_length=32, description="Quién no llega. Sin esto, nadie.")


# --- Lo que se devuelve (solo al dueño) ---


class OtroProfesional(BaseModel):
    recurso_id: str
    nombre: str


class TurnoAfectado(BaseModel):
    """Un turno ya dado que cae en una ausencia. De la persona, solo la inicial."""
    reserva_id: str
    dia: str = Field(description="AAAA-MM-DD, Argentina.")
    hora: str
    hora_fin: str
    servicio: str
    profesional: str
    inicial: str
    estado: str = Field(description="confirmada, o retenida: está pagando la seña y su lugar se le guarda igual.")
    eleccion: Literal["atiendo", "mover"] = Field(description="atiendo: el dueño dijo que lo atiende igual. mover: hay "
                                                              "que moverlo (es lo que vale si no dijo nada).")
    otros: list[OtroProfesional] = Field(description="Quién más lo puede atender: a esa hora atiende y está libre.")


class Ausencia(BaseModel):
    id: str
    recurso_id: str | None = Field(description="null = todo el negocio.")
    profesional: str | None
    desde: date
    hasta: date = Field(description="El último día.")
    hora_desde: str | None = Field(description="null = todo el día.")
    hora_hasta: str | None
    repite_cada_dias: int
    repite_hasta: date | None
    rotulo: str | None = Field(description="El código del rótulo (los nombres van en «rotulos»). Solo para el dueño.")
    resumen: str = Field(description="«Dr. Luis no atiende del 11 al 22 de enero.»")
    se_puede_acortar: bool = Field(description="true si es de varios días o se repite.")
    huella: str = Field(description="Cambia si cambia la ausencia. Se manda al editarla o acortarla, para no pisar lo que "
                                    "cambió otra persona.")


class Rotulo(BaseModel):
    id: str
    nombre: str


class VistaPrevia(BaseModel):
    resumen: str
    turnos: list[TurnoAfectado] = Field(description="Los turnos ya dados que caen adentro, en orden. Ninguno se cancela "
                                                    "ni se mueve solo.")


class Ausencias(BaseModel):
    negocio_id: str
    negocio: str
    demo: bool
    hoy: date
    rotulos: list[Rotulo]
    profesionales: list[OtroProfesional]
    ausencias: list[Ausencia] = Field(description="Las que vienen y las que están en curso, en orden.")
    pendientes: list[TurnoAfectado] = Field(description="Los turnos que hay que mover, en orden: caen en una ausencia y "
                                                        "nadie dijo que se atienden igual.")
    avisos: list[str] = Field(default_factory=list)


class HoyNoLlego(Ausencias):
    ausencia: Ausencia
    turnos_de_hoy: list[TurnoAfectado] = Field(description="Los turnos de hoy que quedaron adentro, por hora: para "
                                                           "avisarle primero al que viene antes.")


# --- Textos ---


def _dia_en_texto(dia: date, hoy: date, *, con_semana: bool = False) -> str:
    texto = f"{dia.day} de {MESES[dia.month - 1]}"
    if dia.year != hoy.year:
        texto += f" de {dia.year}"
    return f"{DIAS_SEMANA[dia.weekday()]} {texto}" if con_semana else texto


def _cuando(desde: date, hasta: date, hora_desde: str | None, hora_hasta: str | None, hoy: date) -> str:
    if hora_desde is not None:
        hasta_el_fin = hora_hasta == "24:00"
        if desde != hasta:  # solo en lo cargado por otro lado: desde acá, unas horas son de un solo día
            return (f"del {_dia_en_texto(desde, hoy)} a las {hora_desde} al {_dia_en_texto(hasta, hoy)}"
                    + ("" if hasta_el_fin else f" a las {hora_hasta}"))
        horas = f"desde las {hora_desde}" if hasta_el_fin else f"de {hora_desde} a {hora_hasta}"
        return f"el {_dia_en_texto(desde, hoy, con_semana=True)}, {horas}"
    if desde == hasta:
        return f"el {_dia_en_texto(desde, hoy, con_semana=True)}"
    if (desde.year, desde.month) == (hasta.year, hasta.month):
        return f"del {desde.day} al {_dia_en_texto(hasta, hoy)}"
    return f"del {_dia_en_texto(desde, hoy)} al {_dia_en_texto(hasta, hoy)}"


def resumir(profesional: str | None, desde: date, hasta: date, hora_desde: str | None, hora_hasta: str | None,
            repite_cada: int, repite_hasta: date | None, hoy: date) -> str:
    """«Dr. Luis no atiende del 11 al 22 de enero.» Sin el rótulo: este texto va también al historial."""
    quien = f"{limpiar(profesional)} no atiende" if profesional else "No se atiende"
    texto = f"{quien} {_cuando(desde, hasta, hora_desde, hora_hasta, hoy)}"
    if repite_cada:
        texto += ", y se repite " + ("todas las semanas" if repite_cada == 7 else "semana por medio")
        texto += f" hasta el {_dia_en_texto(repite_hasta, hoy)}" if repite_hasta else ", sin fecha de fin"
    return texto + "."


# --- Leer ---


def _negocio(s, negocio_id: object, *, para_cambiar: bool = False) -> Negocio:
    if not es_id(negocio_id):
        raise NoExiste(_NO_EXISTE)
    consulta = select(Negocio).where(Negocio.id == negocio_id)
    if para_cambiar:  # dos cambios a la vez van de a uno, y reservar espera a quien cierra (reservas._compartir_negocio)
        consulta = consulta.with_for_update()
    negocio = s.scalars(consulta).first()
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def _recursos(s, negocio: Negocio) -> list[Recurso]:
    return list(s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id, Recurso.activo.is_(True))
                          .order_by(Recurso.orden, Recurso.nombre, Recurso.id)))


def _recurso(s, negocio: Negocio, recurso_id: object) -> Recurso:
    recurso = s.get(Recurso, recurso_id) if es_id(recurso_id) else None
    if recurso is None or recurso.negocio_id != negocio.id or not recurso.activo:
        raise NoExiste("Ese profesional no es de este negocio.")
    return recurso


def _partes(excepcion: Excepcion) -> tuple[date, date, str | None, str | None]:
    """(primer día, último día, hora desde, hora hasta) de lo guardado; las horas, None si son días enteros."""
    desde, hasta = excepcion.desde.astimezone(ZONA_HORARIA), excepcion.hasta.astimezone(ZONA_HORARIA)
    medianoche = (hasta.hour, hasta.minute) == (0, 0)
    ultimo = hasta.date() - timedelta(days=1) if medianoche else hasta.date()
    if medianoche and (desde.hour, desde.minute) == (0, 0):
        return desde.date(), ultimo, None, None
    return desde.date(), ultimo, f"{desde:%H:%M}", "24:00" if medianoche else f"{hasta:%H:%M}"


def _huella(excepcion: Excepcion) -> str:
    """Un resumen de lo que dice la ausencia hoy: dos pantallas con la misma huella ven lo mismo."""
    partes = (excepcion.id, excepcion.recurso_id, excepcion.desde.astimezone(ZONA_HORARIA).isoformat(),
              excepcion.hasta.astimezone(ZONA_HORARIA).isoformat(), excepcion.repite_cada or 0, excepcion.repite_hasta,
              excepcion.rotulo or "")
    return hashlib.sha256("|".join(str(p) for p in partes).encode()).hexdigest()[:16]


def _que_sea_la_misma(excepcion: Excepcion, huella: str | None) -> None:
    """TransicionInvalida si la ausencia ya no es la que se veía en la pantalla. Con la fila del negocio tomada."""
    if huella != _huella(excepcion):
        raise TransicionInvalida(LA_CAMBIARON)


def _de_la(excepcion: Excepcion, nombres: dict[str, str], hoy: date) -> Ausencia:
    desde, hasta, hora_desde, hora_hasta = _partes(excepcion)
    profesional = nombres.get(excepcion.recurso_id) if excepcion.recurso_id else None
    return Ausencia(
        id=excepcion.id, recurso_id=excepcion.recurso_id, profesional=limpiar(profesional) if profesional else None,
        desde=desde, hasta=hasta, hora_desde=hora_desde, hora_hasta=hora_hasta,
        repite_cada_dias=excepcion.repite_cada or 0, repite_hasta=excepcion.repite_hasta,
        rotulo=excepcion.rotulo or None,
        resumen=resumir(profesional, desde, hasta, hora_desde, hora_hasta, excepcion.repite_cada or 0,
                        excepcion.repite_hasta, hoy),
        se_puede_acortar=bool(excepcion.repite_cada) or (hora_desde is None and desde != hasta),
        huella=_huella(excepcion))


def _sigue(excepcion: Excepcion, momento: datetime) -> bool:
    """¿Le queda algo por delante? Una que se repite, mientras no haya pasado su último día."""
    if not excepcion.repite_cada:
        return excepcion.hasta > momento
    return next(disponibilidad.veces(excepcion, momento, momento + timedelta(days=DIAS_ADELANTE * 2)), None) is not None


def _libre_para(s, negocio: Negocio, reserva: Reserva, recursos: list[Recurso], cierres: list[tuple],
                momento: datetime) -> list[OtroProfesional]:
    """Quién más puede atender ese turno: otro profesional activo que a esa hora atiende, no está ausente y no tiene
    nada en ese horario. En este modelo cualquier profesional del negocio hace cualquiera de sus servicios. Con una
    agenda externa, nadie: el turno también vive allá y no se pasa de un calendario a otro desde acá."""
    if fuentes.externa(negocio) or len(recursos) < 2:
        return []
    local = reserva.inicio.astimezone(ZONA_HORARIA)
    dia, desde_min = local.date(), local.hour * 60 + local.minute
    hasta_min = desde_min + int((reserva.fin - reserva.inicio).total_seconds() // 60)
    ocupa_hasta = reserva.fin + timedelta(minutes=reserva.buffer_minutos or 0)
    otros = [r for r in recursos if r.id != reserva.recurso_id]
    atencion = disponibilidad.leer_atencion(s, [r.id for r in otros], dia, dia)
    feriado = dia in feriados.cerrados(s, negocio.id, dia, dia)
    ocupados = set(s.scalars(
        select(Bloque.recurso_id).outerjoin(Reserva, Reserva.id == Bloque.reserva_id).where(
            Bloque.recurso_id.in_([r.id for r in otros]), Bloque.inicio >= reserva.inicio, Bloque.inicio < ocupa_hasta,
            (Bloque.bloqueo_id.is_not(None)) | _viva(momento))))
    libres = []
    for recurso in otros:
        if recurso.id in ocupados or (feriado and not atencion.es_suelto(recurso.id, dia)):
            continue
        if not any(d <= desde_min and hasta_min <= h for d, h in atencion.del_dia(recurso.id, dia)):
            continue
        if any((quien is None or quien == recurso.id) and inicio < reserva.fin and fin > reserva.inicio
               for quien, inicio, fin in cierres):
            continue
        libres.append(OtroProfesional(recurso_id=recurso.id, nombre=limpiar(recurso.nombre)))
    return libres


def _se_atiende(reserva: Reserva, ratos: list[tuple]) -> bool:
    """¿Vale el «Lo atiendo igual» de ese turno? Solo si se eligió sabiendo de todas las ausencias que hoy lo tapan: una
    ausencia cargada después (otra, o «Hoy no llego») lo vuelve a dejar para mover."""
    if reserva.se_atiende_igual is None:
        return False
    return all(creado is None or creado <= reserva.se_atiende_igual for recurso_id, inicio, fin, creado in ratos
               if (recurso_id is None or recurso_id == reserva.recurso_id) and inicio < reserva.fin
               and fin > reserva.inicio)


def _afectados(s, negocio: Negocio, ratos: list[tuple], momento: datetime, *, solo_para_mover: bool = False,
               con_otros: bool = True, sin_guardar: bool = False, sin: str | None = None) -> list[TurnoAfectado]:
    """Los turnos vivos que todavía no empezaron y caen en alguno de esos ratos (recurso o None, inicio, fin, cuándo se
    cargó la ausencia), en orden. Un turno en curso no entra: ya se está atendiendo.

    «sin_guardar»: los ratos son de una ausencia que todavía no está en la base (la vista previa), así que también
    cuentan para saber qué otro profesional queda libre. «sin»: la ausencia que se está editando, que no cuenta."""
    if not ratos:
        return []
    primero, ultimo = min(r[1] for r in ratos), max(r[2] for r in ratos)
    filas = s.execute(
        select(Reserva, Servicio, Recurso.nombre)
        .join(Servicio, Servicio.id == Reserva.servicio_id).join(Recurso, Recurso.id == Reserva.recurso_id)
        .where(Reserva.negocio_id == negocio.id, _viva(momento), Reserva.inicio > momento, Reserva.inicio < ultimo,
               Reserva.fin > primero).order_by(Reserva.inicio, Recurso.orden, Reserva.id)).all()
    adentro = [(reserva, servicio, nombre) for reserva, servicio, nombre in filas
               if not (solo_para_mover and _se_atiende(reserva, ratos))
               and any((recurso_id is None or recurso_id == reserva.recurso_id) and inicio < reserva.fin
                       and fin > reserva.inicio for recurso_id, inicio, fin, _ in ratos)][:TOPE]
    if not adentro:
        return []
    recursos = _recursos(s, negocio) if con_otros else []
    cierres = []
    if con_otros:
        cierres = [(e.recurso_id, inicio, fin) for e, inicio, fin in disponibilidad.cierres_entre(
            s, negocio.id, adentro[0][0].inicio, max(r.fin for r, _, _ in adentro)) if e.id != sin]
        if sin_guardar:
            cierres += [(recurso_id, inicio, fin) for recurso_id, inicio, fin, _ in ratos]
    turnos = []
    for reserva, servicio, nombre in adentro:
        inicio, fin = reserva.inicio.astimezone(ZONA_HORARIA), reserva.fin.astimezone(ZONA_HORARIA)
        turnos.append(TurnoAfectado(
            reserva_id=reserva.id, dia=inicio.date().isoformat(), hora=f"{inicio:%H:%M}", hora_fin=f"{fin:%H:%M}",
            servicio=limpiar(reserva.nombre_del(servicio)), profesional=limpiar(nombre),
            inicial=inicial(reserva.cliente_nombre), estado=reserva.estado,
            eleccion="atiendo" if _se_atiende(reserva, ratos) else "mover",
            otros=_libre_para(s, negocio, reserva, recursos, cierres, momento) if con_otros else []))
    return turnos


def _ratos_de(s, negocio: Negocio, momento: datetime, *, sin: str | None = None) -> list[tuple]:
    """Cada rato cerrado del negocio de acá a un año: (recurso o None, inicio, fin, cuándo se cargó)."""
    hasta = momento + timedelta(days=DIAS_ADELANTE)
    return [(e.recurso_id, inicio, fin, e.creado)
            for e, inicio, fin in disponibilidad.cierres_entre(s, negocio.id, momento, hasta) if e.id != sin]


def para_mover(s, negocio: Negocio, momento: datetime, *, con_otros: bool = True) -> list[TurnoAfectado]:
    """Los pendientes de la agenda: los turnos que caen en una ausencia y nadie dijo que se atienden igual."""
    return _afectados(s, negocio, _ratos_de(s, negocio, momento), momento, solo_para_mover=True, con_otros=con_otros)


def hay_que_moverlo(s, reserva: Reserva) -> bool:
    """¿Ese turno cae hoy en una ausencia y nadie dijo que se atiende igual? La misma cuenta que para_mover, para un
    turno solo. La usa reprogramar.py: el link que manda el negocio vale mientras el turno siga para mover."""
    ratos = [(e.recurso_id, inicio, fin, e.creado)
             for e, inicio, fin in disponibilidad.cierres_entre(s, reserva.negocio_id, reserva.inicio, reserva.fin)]
    lo_tapa = any((recurso_id is None or recurso_id == reserva.recurso_id) and inicio < reserva.fin
                  and fin > reserva.inicio for recurso_id, inicio, fin, _ in ratos)
    return lo_tapa and not _se_atiende(reserva, ratos)


def _todo(s, negocio: Negocio, momento: datetime, avisos: list[str] | None = None) -> dict:
    s.flush()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    recursos = _recursos(s, negocio)
    nombres = dict(s.execute(select(Recurso.id, Recurso.nombre).where(Recurso.negocio_id == negocio.id)).all())
    excepciones = s.scalars(select(Excepcion).where(Excepcion.negocio_id == negocio.id)
                            .order_by(Excepcion.desde, Excepcion.id)).all()
    return dict(
        negocio_id=negocio.id, negocio=limpiar(negocio.nombre), demo=bool(negocio.demo), hoy=hoy,
        rotulos=[Rotulo(id=codigo, nombre=nombre) for codigo, nombre in ROTULOS.items()],
        profesionales=[OtroProfesional(recurso_id=r.id, nombre=limpiar(r.nombre)) for r in recursos],
        ausencias=[_de_la(e, nombres, hoy) for e in excepciones if _sigue(e, momento)][:TOPE],
        pendientes=para_mover(s, negocio, momento), avisos=avisos or [])


def ver(negocio_id: object, *, ahora: datetime | None = None) -> Ausencias:
    """Las ausencias que vienen y los turnos que hay que mover. Errores: NoExiste."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion(escribe=False) as s:
        return Ausencias(**_todo(s, _negocio(s, negocio_id), momento))


# --- Cargar, cambiar y borrar ---


def _rato(datos: AusenciaNueva) -> tuple[datetime, datetime]:
    if datos.hora_desde is not None:
        return _instante(datos.desde, _minutos(datos.hora_desde)), _instante(datos.desde, _minutos(datos.hora_hasta))
    return _instante(datos.desde, 0), _instante(datos.hasta or datos.desde, 24 * 60)


YA_PASO = "Ese horario de hoy ya pasó: no hay nada para cerrar. Fijate la hora."


def _validar(datos: AusenciaNueva, hoy: date, *, ya_empezo: bool = False) -> None:
    limite = hoy + timedelta(days=DIAS_ADELANTE)
    if not ya_empezo and datos.desde < hoy:
        raise DatoInvalido("Una ausencia empieza de hoy en adelante.")
    if datos.desde > limite or (datos.hasta or datos.desde) > limite:
        raise DatoInvalido("Elegí días de acá a un año.")


def _veces_de(datos: AusenciaNueva, recurso_id: str | None, momento: datetime,
              creado: datetime | None = None) -> list[tuple]:
    """Los ratos que cerraría esa ausencia de acá a un año, sin guardarla. «creado»: desde cuándo está cargada, si se
    está editando una que ya estaba; una nueva se carga ahora."""
    desde, hasta = _rato(datos)
    molde = Excepcion(recurso_id=recurso_id, desde=desde, hasta=hasta, repite_cada=datos.repite_cada_dias,
                      repite_hasta=datos.repite_hasta)
    return [(recurso_id, inicio, fin, creado or momento) for inicio, fin in
            disponibilidad.veces(molde, momento, momento + timedelta(days=DIAS_ADELANTE))]


def _resumen_de(datos: AusenciaNueva, profesional: str | None, hoy: date) -> str:
    return resumir(profesional, datos.desde, datos.hasta or datos.desde, datos.hora_desde, datos.hora_hasta,
                   datos.repite_cada_dias, datos.repite_hasta, hoy)


def vista_previa(negocio_id: object, datos: AusenciaNueva, *, ausencia_id: object = None,
                 ahora: datetime | None = None) -> VistaPrevia:
    """El resumen de una ausencia y los turnos ya dados que caen adentro, antes de guardarla. No cambia nada."""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    with _transaccion(escribe=False) as s:
        negocio = _negocio(s, negocio_id)
        _validar(datos, hoy, ya_empezo=ausencia_id is not None)
        if ausencia_id is None and not datos.repite_cada_dias and _rato(datos)[1] <= momento:
            raise DatoInvalido(YA_PASO)
        recurso = _recurso(s, negocio, datos.recurso_id) if datos.recurso_id is not None else None
        editada = s.get(Excepcion, ausencia_id) if es_id(ausencia_id) else None
        if editada is not None and editada.negocio_id != negocio.id:
            editada = None
        ratos = _veces_de(datos, recurso.id if recurso else None, momento, editada.creado if editada else None)
        return VistaPrevia(resumen=_resumen_de(datos, recurso.nombre if recurso else None, hoy),
                           turnos=_afectados(s, negocio, ratos, momento, sin_guardar=True,
                                             sin=editada.id if editada else None))


def _elegir(s, negocio: Negocio, ratos: list[tuple], elecciones: list[Eleccion], momento: datetime) -> list[Eleccion]:
    """Las elecciones que valen: las de turnos que caen en esos ratos. No anota nada: cada una va después, en su
    transacción (_aplicar). Acá el negocio está tomado para cambiar, y quien confirma un pago toma primero la reserva y
    después espera al negocio: tocar una reserva con el negocio tomado los dejaría esperándose uno al otro."""
    adentro = {t.reserva_id for t in _afectados(s, negocio, ratos, momento, con_otros=False)}
    # Si ya no cae adentro (se canceló, o cambió la ausencia), no hay nada que elegir.
    return [eleccion for eleccion in elecciones if eleccion.reserva_id in adentro]


def _anotar_eleccion(negocio_id: str, reserva_id: object, atiendo: bool, momento: datetime) -> None:
    """«Lo atiendo igual» o «Hay que moverlo» en un turno. Toma primero la reserva, como todo lo que la cambia."""
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id) if es_id(reserva_id) else None
        if reserva is None or reserva.negocio_id != negocio_id:
            raise NoExiste("Ese turno no es de este negocio.")
        reserva.se_atiende_igual = momento if atiendo else None
        s.commit()


def pasar_a_otro(negocio_id: object, reserva_id: object, recurso_id: object, *, ahora: datetime | None = None) -> None:
    """Ese turno lo atiende otro profesional, a la misma hora: cambia de agenda en una sola transacción (ocupa los
    bloques del otro y suelta los suyos; si el otro ya no está libre, queda como estaba). Solo si el otro atiende a esa
    hora, no está ausente y está libre. Errores: NoExiste, DatoInvalido, HorarioOcupado."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id) if es_id(reserva_id) else None
        if reserva is None or reserva.negocio_id != negocio_id:
            raise NoExiste("Ese turno no es de este negocio.")
        _compartir_negocio(s, reserva.negocio_id)  # espera a quien está cargando una ausencia
        negocio = _negocio(s, reserva.negocio_id)
        viva = reserva.estado == "confirmada" or (reserva.estado == "retenida" and reserva.vence > momento)
        if not viva or reserva.inicio <= momento:
            raise DatoInvalido("Ese turno ya no se puede pasar: se canceló o ya empezó.")
        cierres = [(e.recurso_id, inicio, fin)
                   for e, inicio, fin in disponibilidad.cierres_entre(s, negocio.id, reserva.inicio, reserva.fin)]
        libres = {o.recurso_id for o in _libre_para(s, negocio, reserva, _recursos(s, negocio), cierres, momento)}
        if recurso_id not in libres:
            raise DatoInvalido("Ese profesional no puede tomar el turno: a esa hora no atiende o ya tiene otro.")
        reserva.recurso_id, reserva.se_atiende_igual = recurso_id, None
        ocupar_bloques(s, reserva, ahora=momento)
        s.commit()


def _aplicar(negocio_id: str, elecciones: list[Eleccion], momento: datetime) -> list[str]:
    """Lo que el dueño eligió para cada turno, de a uno y cada uno en su transacción (ocupar_bloques va una vez por
    transacción). Devuelve los avisos de lo que no se pudo."""
    avisos = []
    for eleccion in elecciones:
        try:
            if eleccion.eleccion == "otro":
                pasar_a_otro(negocio_id, eleccion.reserva_id, eleccion.recurso_id, ahora=momento)
            else:
                _anotar_eleccion(negocio_id, eleccion.reserva_id, eleccion.eleccion == "atiendo", momento)
        except NoExiste:
            continue  # el turno ya no está: no hay nada que elegir
        except ErrorDeConsulta:
            avisos.append("Un turno no se pudo pasar al otro profesional (ya no está libre a esa hora): quedó entre "
                          "los que hay que mover.")
    return avisos


def _raros(s, negocio: Negocio, momento: datetime) -> list[str]:
    return [] if turnera._sigue_con_horarios(s, negocio, momento) else ["sin_horarios"]


def cargar(negocio_id: object, datos: AusenciaConTurnos, *, ahora: datetime | None = None) -> Ausencias:
    """Carga una ausencia. Los turnos ya dados siguen en pie: con «turnos» se dice qué se hace con cada uno."""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    _validar(datos, hoy)
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        recurso = _recurso(s, negocio, datos.recurso_id) if datos.recurso_id is not None else None
        desde, hasta = _rato(datos)
        if not datos.repite_cada_dias and hasta <= momento:
            raise DatoInvalido(YA_PASO)
        # Guardar de nuevo la misma (se perdió la respuesta y la pantalla dice «probá de nuevo») no carga otra: con dos
        # iguales, borrar una dejaba el día cerrado por la otra. Lo elegido para cada turno sí se aplica.
        de_quien = Excepcion.recurso_id == recurso.id if recurso else Excepcion.recurso_id.is_(None)
        hasta_cuando = (Excepcion.repite_hasta == datos.repite_hasta if datos.repite_hasta is not None
                        else Excepcion.repite_hasta.is_(None))
        igual = s.scalars(select(Excepcion).where(
            Excepcion.negocio_id == negocio.id, Excepcion.tipo != "feriado", de_quien, Excepcion.desde == desde,
            Excepcion.hasta == hasta, Excepcion.repite_cada == datos.repite_cada_dias, hasta_cuando)).first()
        if igual is not None:
            igual.rotulo = datos.rotulo or igual.rotulo
        else:
            con_lugar_para_otro(s, negocio, momento)
            s.add(Excepcion(negocio_id=negocio.id, recurso_id=recurso.id if recurso else None,
                            tipo="vacaciones" if recurso else "cierre", desde=desde, hasta=hasta, creado=momento,
                            rotulo=datos.rotulo or "", repite_cada=datos.repite_cada_dias,
                            repite_hasta=datos.repite_hasta))
        s.flush()
        a_otro = _elegir(s, negocio, _veces_de(datos, recurso.id if recurso else None, momento), datos.turnos, momento)
        if igual is None:
            turnera._anotar(s, negocio, "dueno", "ausencia",
                            _resumen_de(datos, recurso.nombre if recurso else None, hoy), momento,
                            raros=_raros(s, negocio, momento))
        nid = negocio.id
        s.commit()
    avisos = _aplicar(nid, a_otro, momento)
    with _transaccion(escribe=False) as s:
        return Ausencias(**_todo(s, _negocio(s, nid), momento, avisos))


def _la_ausencia(s, negocio: Negocio, ausencia_id: object) -> Excepcion:
    excepcion = s.get(Excepcion, ausencia_id) if es_id(ausencia_id) else None
    if excepcion is None or excepcion.negocio_id != negocio.id:
        raise NoExiste(_NO_ESTA)
    return excepcion


def cambiar(negocio_id: object, ausencia_id: object, datos: AusenciaCambiada, *,
            ahora: datetime | None = None) -> Ausencias:
    """Edita una ausencia: valen los datos nuevos enteros. Lo que deja de estar cerrado se le ofrece a la lista de
    espera. Si la ausencia ya no es la que se veía en la pantalla, TransicionInvalida y queda como está."""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        excepcion = _la_ausencia(s, negocio, ausencia_id)
        _que_sea_la_misma(excepcion, datos.huella)
        _validar(datos, hoy, ya_empezo=excepcion.desde <= momento)
        if excepcion.desde <= momento and datos.desde < excepcion.desde.astimezone(ZONA_HORARIA).date():
            raise DatoInvalido("Una ausencia que ya empezó no se puede correr para atrás: dejá el día en que empezó.")
        con_lugar_para_otro(s, negocio, momento, sin=excepcion.id)
        recurso = _recurso(s, negocio, datos.recurso_id) if datos.recurso_id is not None else None
        desde, hasta = _rato(datos)
        recurso_id = recurso.id if recurso else None
        solo_achica = (excepcion.recurso_id == recurso_id and desde >= excepcion.desde and hasta <= excepcion.hasta
                       and datos.repite_cada_dias == (excepcion.repite_cada or 0)
                       and (excepcion.repite_hasta is None or (datos.repite_hasta is not None
                                                               and datos.repite_hasta <= excepcion.repite_hasta)))
        if not solo_achica:
            # Lo que se cierra ahora se cerró ahora: un pago que llega tarde por una retención ya vencida no recupera un
            # horario que se cerró después (reservas._cerraron_despues_de_vencer mira «creado»).
            excepcion.creado = momento
        excepcion.recurso_id, excepcion.tipo = recurso_id, "vacaciones" if recurso else "cierre"
        excepcion.desde, excepcion.hasta, excepcion.rotulo = desde, hasta, datos.rotulo or ""
        excepcion.repite_cada, excepcion.repite_hasta = datos.repite_cada_dias, datos.repite_hasta
        s.flush()
        a_otro = _elegir(s, negocio, _veces_de(datos, recurso_id, momento, excepcion.creado), datos.turnos,
                         momento)
        turnera._anotar(s, negocio, "dueno", "ausencia_cambio",
                        "Cambió una ausencia: " + _resumen_de(datos, recurso.nombre if recurso else None, hoy),
                        momento, raros=_raros(s, negocio, momento))
        nid = negocio.id
        s.commit()
    avisos = _aplicar(nid, a_otro, momento)
    se_libero(nid, ahora=momento)
    with _transaccion(escribe=False) as s:
        return Ausencias(**_todo(s, _negocio(s, nid), momento, avisos))


def acortar(negocio_id: object, ausencia_id: object, hasta: date, huella: str | None, *,
            ahora: datetime | None = None) -> Ausencias:
    """«Vuelvo antes»: el nuevo último día de una ausencia de varios días o, si se repite, de la repetición. Lo que se
    abre se le ofrece a la lista de espera. Como cambiar: solo si sigue siendo la que se veía."""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        excepcion = _la_ausencia(s, negocio, ausencia_id)
        _que_sea_la_misma(excepcion, huella)
        desde, ultimo, hora_desde, hora_hasta = _partes(excepcion)
        if excepcion.repite_cada:
            if hasta < desde or (excepcion.repite_hasta is not None and hasta >= excepcion.repite_hasta):
                raise DatoInvalido("Para acortar, elegí un día anterior al último que tenía.")
            excepcion.repite_hasta = hasta
        elif hora_desde is not None or desde == ultimo:
            raise DatoInvalido("Esa ausencia es de un solo día: para cambiarla, editala o borrala.")
        elif not desde <= hasta < ultimo:
            raise DatoInvalido("Para acortar, elegí un día anterior al último que tenía.")
        else:
            excepcion.hasta = _instante(hasta, 24 * 60)
        s.flush()
        nombres = dict(s.execute(select(Recurso.id, Recurso.nombre).where(Recurso.negocio_id == negocio.id)).all())
        turnera._anotar(s, negocio, "dueno", "ausencia_cambio",
                        "Acortó una ausencia: " + _de_la(excepcion, nombres, hoy).resumen, momento)
        nid = negocio.id
        s.commit()
    se_libero(nid, ahora=momento)
    with _transaccion(escribe=False) as s:
        return Ausencias(**_todo(s, _negocio(s, nid), momento))


def borrar(negocio_id: object, ausencia_id: object, *, ahora: datetime | None = None) -> Ausencias:
    """Borra una ausencia: esos horarios vuelven a ofrecerse, también a la lista de espera, y sus turnos dejan de estar
    pendientes. Borrar una que ya no está no cambia nada."""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        excepcion = s.get(Excepcion, ausencia_id) if es_id(ausencia_id) else None
        if excepcion is not None and excepcion.negocio_id != negocio.id:
            raise NoExiste(_NO_ESTA)
        if excepcion is not None:
            nombres = dict(s.execute(select(Recurso.id, Recurso.nombre).where(Recurso.negocio_id == negocio.id)).all())
            turnera._anotar(s, negocio, "dueno", "ausencia_baja",
                            "Borró una ausencia: " + _de_la(excepcion, nombres, hoy).resumen, momento)
            s.delete(excepcion)
        nid = negocio.id
        s.commit()
    se_libero(nid, ahora=momento)
    with _transaccion(escribe=False) as s:
        return Ausencias(**_todo(s, _negocio(s, nid), momento))


def hoy_no_llego(negocio_id: object, recurso_id: object = None, *, ahora: datetime | None = None) -> HoyNoLlego:
    """Cierra desde ahora hasta el fin del día, para un profesional o para todos, y devuelve los turnos de hoy que
    quedaron adentro, por hora. No cancela ninguno: el que está en curso se sigue atendiendo y no figura. Tocarlo dos
    veces no carga dos ausencias. Sobre un día que ya estaba cerrado carga la suya igual: es más nueva que lo que se
    había elegido para cada turno, y los deja de nuevo para mover."""
    momento = ahora or disponibilidad._ahora()
    local = momento.astimezone(ZONA_HORARIA)
    hoy = local.date()
    desde = momento.replace(second=0, microsecond=0) - timedelta(minutes=local.minute % MINUTOS_BLOQUE)
    hasta = _instante(hoy + timedelta(days=1), 0)
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        recurso = _recurso(s, negocio, recurso_id) if recurso_id is not None else None
        de_quien = Excepcion.recurso_id == recurso.id if recurso else Excepcion.recurso_id.is_(None)
        # Solo se reusa la de un «Hoy no llego» anterior: empezó hoy y se cargó en ese mismo momento («desde» es la hora
        # del toque, redondeada para abajo al bloque). Un cierre que ya estaba (vacaciones, el día cerrado, unas horas
        # cargadas a mano) no: con ese, los turnos marcados «Lo atiendo igual» seguirían así, y el que no llega no los
        # vería para avisar. Se mira acá y no en la consulta para restar las dos horas igual en SQLite y en Postgres.
        candidatas = s.scalars(select(Excepcion).where(
            Excepcion.negocio_id == negocio.id, de_quien, Excepcion.repite_cada == 0, Excepcion.desde <= momento,
            Excepcion.hasta >= hasta, Excepcion.desde >= _instante(hoy, 0)).order_by(Excepcion.desde, Excepcion.id))
        excepcion = next((e for e in candidatas if e.creado is not None
                          and timedelta(0) <= e.creado - e.desde < timedelta(minutes=MINUTOS_BLOQUE)), None)
        if excepcion is None:
            con_lugar_para_otro(s, negocio, momento)
            excepcion = Excepcion(negocio_id=negocio.id, recurso_id=recurso.id if recurso else None,
                                  tipo="vacaciones" if recurso else "cierre", desde=desde, hasta=hasta, creado=momento)
            s.add(excepcion)
            s.flush()
            nombre = f"{limpiar(recurso.nombre)} no llega" if recurso else "No se atiende"
            turnera._anotar(s, negocio, "dueno", "ausencia", f"Hoy no llego: {nombre} desde las {_hhmm_de(desde)}.",
                            momento, raros=_raros(s, negocio, momento))
        nombres = dict(s.execute(select(Recurso.id, Recurso.nombre).where(Recurso.negocio_id == negocio.id)).all())
        de_hoy = _afectados(s, negocio, [(excepcion.recurso_id, max(excepcion.desde, desde), hasta, excepcion.creado)],
                            momento)
        respuesta = HoyNoLlego(**_todo(s, negocio, momento), ausencia=_de_la(excepcion, nombres, hoy),
                               turnos_de_hoy=de_hoy)
        s.commit()
    return respuesta


def _hhmm_de(momento: datetime) -> str:
    local = momento.astimezone(ZONA_HORARIA)
    return _hhmm(local.hour * 60 + local.minute)


def elegir(negocio_id: object, reserva_id: object, eleccion: Eleccion, *, ahora: datetime | None = None) -> Ausencias:
    """Desde los pendientes de la agenda: qué se hace con un turno que cae en una ausencia."""
    momento = ahora or disponibilidad._ahora()
    if eleccion.eleccion == "otro":
        pasar_a_otro(negocio_id, reserva_id, eleccion.recurso_id, ahora=momento)
        return ver(negocio_id, ahora=momento)
    with _transaccion(escribe=False) as s:
        negocio_id = _negocio(s, negocio_id).id
    _anotar_eleccion(negocio_id, reserva_id, eleccion.eleccion == "atiendo", momento)
    return ver(negocio_id, ahora=momento)
