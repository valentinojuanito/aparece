"""Los feriados nacionales de Argentina de 2026 y 2027, y qué días no atiende por eso un negocio.

Es una lista fija en el código, no filas en la base: si un decreto cambia una fecha se corrige acá, para todos a la vez.
El motor de horarios (disponibilidad._dia_por_dia) pregunta «cerrados»: por ese único camino no ofrecen turnos esos días
ver_horarios, buscar_turnos, ver_negocio, /reservar, la reserva y la lista de espera.

- Cada negocio tiene «Atiende los feriados» (Negocio.atiende_feriados, por defecto no).
- El que no atiende puede abrir uno puntual desde su agenda (bloqueos.abrir_feriado → FeriadoAbierto).
- Un turno que ya estaba en un feriado no se cancela ni se toca: la agenda lo avisa.

De dónde salen las fechas (consultadas el 23/12/2026):
- Ley 27.399, art. 1 (cuáles son), art. 6 (los trasladables que caen martes o miércoles pasan al lunes anterior; jueves o
  viernes, al siguiente) y art. 7 (los días no laborables con fines turísticos):
  https://www.argentina.gob.ar/normativa/nacional/ley-27399-281835/texto
- Decreto 614/2025: un trasladable que cae sábado o domingo puede moverse, si lo decide la Jefatura de Gabinete:
  https://www.argentina.gob.ar/normativa/nacional/416911/texto
- Calendario oficial de 2026: https://www.argentina.gob.ar/feriados
- Decreto 1103/2026, el feriado del 9/11/2026: https://www.argentina.gob.ar/normativa/nacional/norma-430580/texto
- Resolución 164/2025 de la Jefatura de Gabinete, los días no laborables turísticos de 2026:
  https://www.argentina.gob.ar/normativa/nacional/norma-421799/texto

Las fechas de 2027 salen de la ley: las fijas, las que dependen de la Pascua (28/3/2027) y las trasladables que caen de
martes a viernes. Coinciden con la lista que publicó La Nación el 23/12/2026. El decreto de 2027 todavía no salió: cuando
salga, CONFIRMAR los tres trasladados (21/6, 16/8 y 11/10). Quedó AFUERA, sin confirmar: el Día de la Soberanía Nacional
(20/11/2027), que cae sábado y puede pasar al viernes 19 o al lunes 22. Tampoco hay norma con los días turísticos de 2027.

No están los feriados provinciales o de una ciudad ni los días no laborables de cada religión (el Jueves Santo sí, porque
es para todos): cada negocio los cierra desde su agenda. Antes de que termine 2027 hay que cargar 2028.
"""

from datetime import date

from sqlalchemy import select

from .modelos import FeriadoAbierto, Negocio

NACIONALES: dict[date, str] = {
    date(2026, 1, 1): "Año Nuevo",
    date(2026, 2, 16): "Carnaval",
    date(2026, 2, 17): "Carnaval",
    date(2026, 3, 24): "Día Nacional de la Memoria por la Verdad y la Justicia",
    date(2026, 4, 2): "Día del Veterano y de los Caídos en la Guerra de Malvinas",
    date(2026, 4, 3): "Viernes Santo",
    date(2026, 5, 1): "Día del Trabajador",
    date(2026, 5, 25): "Día de la Revolución de Mayo",
    date(2026, 6, 15): "Paso a la Inmortalidad del General Güemes",  # el 17/6 cayó miércoles
    date(2026, 6, 20): "Paso a la Inmortalidad del General Belgrano",
    date(2026, 7, 9): "Día de la Independencia",
    date(2026, 8, 17): "Paso a la Inmortalidad del General San Martín",
    date(2026, 10, 12): "Día del Respeto a la Diversidad Cultural",
    date(2026, 11, 9): "Feriado nacional extraordinario",  # decreto 1103/2026
    date(2026, 11, 23): "Día de la Soberanía Nacional",  # el 20/11 cayó viernes
    date(2026, 12, 8): "Inmaculada Concepción de María",
    date(2026, 12, 25): "Navidad",
    date(2027, 1, 1): "Año Nuevo",
    date(2027, 2, 8): "Carnaval",
    date(2027, 2, 9): "Carnaval",
    date(2027, 3, 24): "Día Nacional de la Memoria por la Verdad y la Justicia",
    date(2027, 3, 26): "Viernes Santo",
    date(2027, 4, 2): "Día del Veterano y de los Caídos en la Guerra de Malvinas",
    date(2027, 5, 1): "Día del Trabajador",
    date(2027, 5, 25): "Día de la Revolución de Mayo",
    date(2027, 6, 20): "Paso a la Inmortalidad del General Belgrano",
    date(2027, 6, 21): "Paso a la Inmortalidad del General Güemes",  # el 17/6 cae jueves
    date(2027, 7, 9): "Día de la Independencia",
    date(2027, 8, 16): "Paso a la Inmortalidad del General San Martín",  # el 17/8 cae martes
    date(2027, 10, 11): "Día del Respeto a la Diversidad Cultural",  # el 12/10 cae martes
    date(2027, 12, 8): "Inmaculada Concepción de María",
    date(2027, 12, 25): "Navidad",
}

# Los días no laborables: los turísticos («puentes») y el Jueves Santo. No son feriados: cada empleador decide. Están
# anotados y APAGADOS: nada los usa, y esos días se ofrecen turnos como cualquier otro.
NO_LABORABLES: dict[date, str] = {
    date(2026, 3, 23): "Día no laborable con fines turísticos",
    date(2026, 7, 10): "Día no laborable con fines turísticos",
    date(2026, 12, 7): "Día no laborable con fines turísticos",
    date(2027, 3, 25): "Jueves Santo",
}


def nombre(dia: date) -> str | None:
    """Qué feriado nacional es ese día de Buenos Aires. None si no es uno."""
    return NACIONALES.get(dia)


def entre(desde: date, hasta: date) -> list[date]:
    """Los feriados nacionales entre dos días, los dos incluidos, en orden."""
    return sorted(dia for dia in NACIONALES if desde <= dia <= hasta)


def cerrados(s, negocio_id: str, desde: date, hasta: date) -> set[date]:
    """Los feriados de esos días en que el negocio no atiende: todos, salvo que atienda los feriados o haya abierto ese.

    Lee la casilla de la base y no del objeto ya cargado: al reservar se pregunta con la fila del negocio tomada, y pudo
    cambiar mientras se la esperaba. Sin feriados en el rango no consulta nada."""
    dias = entre(desde, hasta)
    if not dias or s.scalar(select(Negocio.atiende_feriados).where(Negocio.id == negocio_id)):
        return set()
    return set(dias) - set(s.scalars(select(FeriadoAbierto.dia).where(
        FeriadoAbierto.negocio_id == negocio_id, FeriadoAbierto.dia.in_(dias))))
