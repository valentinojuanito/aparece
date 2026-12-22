"""La tasa de faltas de un negocio: de los turnos que el dueño marcó, cuántos faltaron. Para su agenda y /admin/metricas.

- Tasa = ausente / (asistió + ausente). Un turno sin marcar no cuenta para ningún lado, y con menos de MINIMO_MARCADOS
  en la semana no hay tasa: con tan pocos, un turno la mueve demasiado.
- Las semanas son de 7 días desde el día del alta (Argentina), por el día del turno: la 1 es la del alta y se compara con
  la 4. Así la primera semana de cada negocio está completa, se haya dado de alta el día que sea.
- Lo que dijo el dueño antes de empezar (Negocio.faltas_de_cada_10) va al lado y aparte: es lo que recuerda, no un dato
  medido, y nunca se mezcla en la cuenta.

Nada de esto marca, confirma ni cancela: solo lee.
"""

from collections import defaultdict
from datetime import datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select

from .modelos import ZONA_HORARIA, Reserva

MINIMO_MARCADOS = 10
SEMANA_PARA_COMPARAR = 4


class SemanaDeFaltas(BaseModel):
    semana: int = Field(description="1 = los 7 días desde el alta.")
    desde: str = Field(description="AAAA-MM-DD, Argentina, incluido.")
    hasta: str = Field(description="AAAA-MM-DD, Argentina, incluido.")
    en_curso: bool = Field(description="true si la semana todavía no terminó.")
    asistio: int
    ausente: int
    marcados: int = Field(description="asistio + ausente.")
    porcentaje: float | None = Field(description=f"De los marcados, qué porcentaje faltó. null con menos de "
                                                 f"{MINIMO_MARCADOS} marcados: sin datos suficientes.")


class Faltas(BaseModel):
    segun_el_negocio: int | None = Field(description="Cuántos faltaban de cada 10 antes de empezar, según el dueño. No "
                                                     "es un dato medido. null si no lo dijo.")
    minimo: int = Field(description="Cuántos turnos marcados hacen falta en la semana para mostrar la tasa.")
    semanas: list[SemanaDeFaltas] = Field(description="Todas desde el alta, la última es la de hoy.")
    semana_del_alta: SemanaDeFaltas
    semana_4: SemanaDeFaltas | None = Field(description="null si todavía no llegó.")


def porcentaje(asistio: int, ausente: int) -> float | None:
    """La tasa, o None si no hay marcados suficientes."""
    marcados = asistio + ausente
    return round(100 * ausente / marcados, 1) if marcados >= MINIMO_MARCADOS else None


def calcular(s, negocios, momento: datetime) -> dict[str, Faltas]:
    """Las faltas de cada negocio (hace falta su id, creado y faltas_de_cada_10), con la sesión de quien llama."""
    marcados: dict[str, list] = defaultdict(list)
    ids = [n.id for n in negocios]
    if ids:
        for negocio_id, inicio, estado in s.execute(
                select(Reserva.negocio_id, Reserva.inicio, Reserva.estado)
                .where(Reserva.negocio_id.in_(ids), Reserva.estado.in_(("asistio", "ausente")))):
            marcados[negocio_id].append((inicio.astimezone(ZONA_HORARIA).date(), estado))
    hoy = momento.astimezone(ZONA_HORARIA).date()
    return {n.id: _de_un_negocio(n, marcados[n.id], hoy) for n in negocios}


def _de_un_negocio(negocio, marcados: list, hoy) -> Faltas:
    alta = negocio.creado.astimezone(ZONA_HORARIA).date()
    cuantas = max((hoy - alta).days, 0) // 7 + 1
    cuentas = [{"asistio": 0, "ausente": 0} for _ in range(cuantas)]
    for dia, estado in marcados:
        numero = (dia - alta).days // 7
        if 0 <= numero < cuantas:
            cuentas[numero][estado] += 1
    semanas = []
    for numero, cuenta in enumerate(cuentas):
        desde = alta + timedelta(days=7 * numero)
        hasta = desde + timedelta(days=6)
        semanas.append(SemanaDeFaltas(
            semana=numero + 1, desde=desde.isoformat(), hasta=hasta.isoformat(), en_curso=hoy <= hasta, **cuenta,
            marcados=cuenta["asistio"] + cuenta["ausente"], porcentaje=porcentaje(**cuenta)))
    return Faltas(segun_el_negocio=negocio.faltas_de_cada_10, minimo=MINIMO_MARCADOS, semanas=semanas,
                  semana_del_alta=semanas[0],
                  semana_4=semanas[SEMANA_PARA_COMPARAR - 1] if cuantas >= SEMANA_PARA_COMPARAR else None)
