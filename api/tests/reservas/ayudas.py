"""Ayudas para armar negocios de prueba y leer los resultados en hora de Buenos Aires."""

from datetime import date, datetime, timedelta

from app.reservas import reservas
from app.reservas.modelos import ZONA_HORARIA, Excepcion, Negocio, Recurso, Regla, Reserva, Servicio

# Una semana cualquiera: el lunes 14/12/2026. Por defecto los tests «miran» desde el domingo 13 a las 20:00.
LUNES = date(2026, 12, 14)
MARTES, MIERCOLES, JUEVES, VIERNES, SABADO, DOMINGO = (LUNES + timedelta(days=n) for n in range(1, 7))
LUN, MAR, MIE, JUE, VIE, SAB, DOM = range(7)


def minutos(hora: str) -> int:
    """«9:30» → 570 (minutos desde la medianoche)."""
    h, m = hora.split(":")
    return int(h) * 60 + int(m)


def bsas(dia: date, hora: str = "0:00") -> datetime:
    """Ese día a esa hora en Buenos Aires, con zona."""
    return datetime(dia.year, dia.month, dia.day, tzinfo=ZONA_HORARIA) + timedelta(minutes=minutos(hora))


AHORA = bsas(LUNES - timedelta(days=1), "20:00")


def negocio(s, nombre: str = "Consultorio de prueba", grilla: int = 30, **datos) -> Negocio:
    n = Negocio(nombre=nombre, grilla_minutos=grilla, **{"rubro": "odontologia", "zona": "CABA", **datos})
    s.add(n)
    s.flush()
    return n


def recurso(s, neg: Negocio, nombre: str = "Dra. Uno", horario=((LUN, "9:00", "12:00"),), **datos) -> Recurso:
    """Un profesional con su horario: lista de (día, desde, hasta). El día puede ser uno o varios."""
    r = Recurso(negocio_id=neg.id, nombre=nombre, **datos)
    s.add(r)
    s.flush()
    for dias, desde, hasta in horario:
        for dia in ([dias] if isinstance(dias, int) else dias):
            s.add(Regla(recurso_id=r.id, dia=dia, desde=minutos(desde), hasta=minutos(hasta)))
    s.flush()
    return r


def servicio(s, neg: Negocio, nombre: str = "Consulta", duracion: int = 30, buffer: int = 0, **datos) -> Servicio:
    sv = Servicio(negocio_id=neg.id, nombre=nombre, duracion_minutos=duracion, buffer_minutos=buffer, **datos)
    s.add(sv)
    s.flush()
    return sv


def excepcion(s, neg: Negocio, desde: date, hasta: date | None = None, rec: Recurso | None = None,
              tipo: str = "feriado") -> Excepcion:
    """Días enteros sin atención, los dos incluidos. Sin recurso es para todo el negocio."""
    e = Excepcion(negocio_id=neg.id, recurso_id=rec.id if rec else None, tipo=tipo,
                  desde=bsas(desde), hasta=bsas((hasta or desde) + timedelta(days=1)))
    s.add(e)
    s.flush()
    return e


def reserva(sv: Servicio, rec: Recurso, inicio: datetime, estado: str = "confirmada",
            vence: datetime | None = None) -> Reserva:
    """Una reserva armada a mano (todavía sin ocupar bloques)."""
    return Reserva(negocio_id=sv.negocio_id, servicio_id=sv.id, recurso_id=rec.id, inicio=inicio,
                   fin=inicio + timedelta(minutes=sv.duracion_minutos), buffer_minutos=sv.buffer_minutos,
                   estado=estado, vence=vence, cliente_nombre="Cliente de prueba", cliente_telefono="1155550000")


def reservar(s, sv: Servicio, rec: Recurso, inicio: datetime, ahora: datetime = AHORA, **datos) -> Reserva:
    """Crea la reserva, ocupa sus bloques y guarda."""
    r = reserva(sv, rec, inicio, **datos)
    reservas.ocupar_bloques(s, r, ahora=ahora)
    s.commit()
    return r


def horas(horarios, rec: Recurso | None = None) -> list[str]:
    """Las horas de inicio en Buenos Aires («09:30»), para comparar fácil. Con recurso, solo las suyas."""
    return [h.inicio.astimezone(ZONA_HORARIA).strftime("%H:%M") for h in horarios if rec is None or h.recurso_id == rec.id]


def dias(horarios) -> list[date]:
    """Los días (de Buenos Aires) que tienen algún horario, sin repetir y en orden."""
    return sorted({h.inicio.astimezone(ZONA_HORARIA).date() for h in horarios})
