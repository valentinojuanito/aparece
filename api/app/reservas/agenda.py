"""La agenda del negocio (día 7): los turnos de hoy y de mañana (Argentina) y los números del día, para /reservar/agenda.

Lo que se ve de cada turno: hora, servicio, profesional, estado, si la seña está paga, canal y via, y solo la inicial
del nombre. Nunca el teléfono, el email, el nombre completo ni el código: la agenda se mira en el mostrador o en un
video, y la del demo se abre sin clave. El número de reserva (para marcar la asistencia o cancelar desde la página) sale
solo cuando el pedido trae ADMIN_CLAVE en X-Clave.

Un negocio real se ve solo con X-Clave. El demo (Negocio.demo) se ve sin clave: sus datos son inventados.

Los números del día son los de /admin/metricas (metricas.calcular) para hoy y ese negocio, sin copiar la cuenta.

Nada de esto confirma, retiene ni cancela: solo lee.
"""

import csv
import io
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from . import disponibilidad, metricas
from .disponibilidad import AVISO_DEMO, NoExiste, es_id
from .modelos import ZONA_HORARIA, Negocio, Pago, Recurso, Reserva, Servicio
from .reservas import _estado_visible
from .textos import limpiar

# Las vencidas (la seña no se pagó a tiempo) no ocupan el horario: en la agenda serían ruido.
SIN_MOSTRAR = ("vencida",)
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class TurnoDeLaAgenda(BaseModel):
    reserva_id: str | None = Field(description="Número de la reserva: solo con X-Clave (para marcar la asistencia o "
                                                "cancelar). null sin clave.")
    dia: str = Field(description="AAAA-MM-DD, Argentina.")
    hora: str = Field(description="HH:MM de inicio, Argentina.")
    hora_fin: str = Field(description="HH:MM de fin, Argentina.")
    servicio: str
    profesional: str
    estado: str = Field(description="retenida (espera la seña), confirmada, cancelada, asistio o ausente.")
    sena: int = Field(description="La seña del turno, en pesos. 0 si no lleva.")
    sena_pagada: bool = Field(description="true si Mercado Pago confirmó el pago de la seña.")
    canal: str = Field(description="claude, chatgpt, gemini, web, whatsapp u otro.")
    via: str = Field(description="Solo en la web: qr, instagram, google, whatsapp_link, link u otro.")
    inicial: str = Field(description="La inicial del nombre, con punto (por ejemplo «J.»). Nada más de la persona.")
    termino: bool = Field(description="true si el turno ya terminó (se puede marcar la asistencia).")


class DiaDeLaAgenda(BaseModel):
    fecha: str = Field(description="AAAA-MM-DD, Argentina.")
    nombre: str = Field(description="«Hoy» o «Mañana», con el día de la semana.")
    turnos: list[TurnoDeLaAgenda]


class NumerosDelDia(BaseModel):
    """Lo de hoy, de /admin/metricas: las reservas se cuentan por el día en que se hicieron, no por el del turno."""
    visitas: int
    busquedas: int
    reservas: int
    confirmadas: int
    canceladas: int
    senas_cobradas: int
    senas_pesos: int


class Agenda(BaseModel):
    negocio_id: str
    negocio: str
    demo: bool
    con_clave: bool = Field(description="true si el pedido trajo la clave: sale el número de reserva y se puede actuar.")
    ahora: str = Field(description="Hora de Argentina de la respuesta, HH:MM.")
    dias: list[DiaDeLaAgenda] = Field(description="Hoy y mañana, en hora de Argentina.")
    hoy: NumerosDelDia
    avisos: list[str]


def _dias(momento: datetime) -> tuple[date, date]:
    hoy = momento.astimezone(ZONA_HORARIA).date()
    return hoy, hoy + timedelta(days=1)


def _inicio_del_dia(dia: date) -> datetime:
    return datetime.combine(dia, time(0), ZONA_HORARIA)


def _inicial(nombre: str) -> str:
    limpio = limpiar(nombre or "", 120).strip()
    return f"{limpio[0].upper()}." if limpio else "—"


def es_demo(negocio_id: object) -> bool:
    """¿Ese id es de un negocio de demostración? False si no existe (la ruta pide la clave y después dice 404)."""
    if not es_id(negocio_id):
        return False
    with sesion() as s:
        return bool(s.scalar(select(Negocio.demo).where(Negocio.id == negocio_id)))


def ver(negocio_id: object, *, con_clave: bool, ahora: datetime | None = None) -> Agenda:
    """La agenda de hoy y mañana. Errores: NoExiste. Quién puede verla lo decide la ruta (es_demo y la clave)."""
    momento = ahora or disponibilidad._ahora()
    if not es_id(negocio_id):
        raise NoExiste("No existe ese negocio.")
    hoy, manana = _dias(momento)
    desde, hasta = _inicio_del_dia(hoy), _inicio_del_dia(manana + timedelta(days=1))
    with sesion() as s:
        negocio = s.get(Negocio, negocio_id)
        if negocio is None:
            raise NoExiste("No existe ese negocio.")
        filas = s.execute(
            select(Reserva, Servicio, Recurso.nombre)
            .join(Servicio, Servicio.id == Reserva.servicio_id).join(Recurso, Recurso.id == Reserva.recurso_id)
            .where(Reserva.negocio_id == negocio.id, Reserva.inicio >= desde, Reserva.inicio < hasta)
            .order_by(Reserva.inicio, Recurso.orden, Reserva.id)).all()
        ids = [reserva.id for reserva, _, _ in filas]
        pagadas = set(s.scalars(select(Pago.reserva_id).where(Pago.reserva_id.in_(ids), Pago.estado == "aprobado"))
                      ) if ids else set()
        por_dia: dict[date, list[TurnoDeLaAgenda]] = {hoy: [], manana: []}
        for reserva, servicio, recurso in filas:
            estado = _estado_visible(reserva, momento)
            if estado in SIN_MOSTRAR:
                continue
            inicio = reserva.inicio.astimezone(ZONA_HORARIA)
            fin = reserva.fin.astimezone(ZONA_HORARIA)
            dia = inicio.date()
            if dia not in por_dia:
                continue
            por_dia[dia].append(TurnoDeLaAgenda(
                reserva_id=reserva.id if con_clave else None, dia=dia.isoformat(), hora=inicio.strftime("%H:%M"),
                hora_fin=fin.strftime("%H:%M"), servicio=limpiar(reserva.nombre_del(servicio)), profesional=limpiar(recurso),
                estado=estado, sena=reserva.sena or 0, sena_pagada=reserva.id in pagadas, canal=reserva.origen or "",
                via=reserva.via or "", inicial=_inicial(reserva.cliente_nombre), termino=reserva.fin <= momento))
        nombre, demo, de_prueba = limpiar(negocio.nombre), bool(negocio.demo), bool(negocio.demo or negocio.prueba)

    datos = metricas.calcular(hoy.isoformat(), hoy.isoformat(), negocio_id, incluir_demo=True, ahora=momento)
    total = next(fila for fila in datos.totales if fila.de_prueba == de_prueba)
    avisos = [AVISO_DEMO] if demo else []
    return Agenda(
        negocio_id=negocio_id, negocio=nombre, demo=demo, con_clave=con_clave,
        ahora=momento.astimezone(ZONA_HORARIA).strftime("%H:%M"),
        dias=[DiaDeLaAgenda(fecha=dia.isoformat(), nombre=f"{titulo}, {DIAS_SEMANA[dia.weekday()]} {dia.day}/{dia.month}",
                            turnos=por_dia[dia]) for titulo, dia in (("Hoy", hoy), ("Mañana", manana))],
        hoy=NumerosDelDia(visitas=total.visitas, busquedas=total.busquedas, reservas=total.reservas,
                          confirmadas=total.confirmadas, canceladas=total.canceladas,
                          senas_cobradas=total.senas_cobradas, senas_pesos=total.senas_pesos),
        avisos=avisos)


COLUMNAS = ("dia", "hora", "hora_fin", "servicio", "profesional", "estado", "sena", "sena_pagada", "canal", "via",
            "inicial")


def a_csv(agenda: Agenda, *, para_excel_en_castellano: bool = False) -> str:
    """Los turnos de hoy y mañana, con las columnas de COLUMNAS (sin el número de reserva ni datos de la persona).

    Como /admin/metricas: con coma, o para Excel en castellano con punto y coma y BOM UTF-8. Sí/no como «si»/«no».
    """
    salida = io.StringIO()
    if para_excel_en_castellano:
        salida.write("\ufeff")
    escritor = csv.writer(salida, delimiter=";" if para_excel_en_castellano else ",")
    escritor.writerow(COLUMNAS)
    for dia in agenda.dias:
        for turno in dia.turnos:
            datos = turno.model_dump()
            escritor.writerow(["si" if datos[c] is True else "no" if datos[c] is False else datos[c] for c in COLUMNAS])
    return salida.getvalue()
