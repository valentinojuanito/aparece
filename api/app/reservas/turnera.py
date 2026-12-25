"""La turnera de un negocio: el horario semanal de cada profesional, los días sueltos y quién los cambia.

- Nadie la carga mes a mes. La semana se carga una vez y se repite sola; la ventana de días que se ofrecen avanza con el
  reloj (disponibilidad.py, el único motor).
- «Vale desde tal fecha»: un cambio de horario para más adelante convive con el de hoy (Regla.vale_desde y vale_hasta).
- Un día suelto (DiaSuelto) es un día puntual con otro horario, o un día que normalmente no atiende y ese sí. Para no
  atender está la ausencia (bloqueos.py), que gana siempre.
- Cambiar el horario nunca cancela ni mueve un turno ya dado: los que quedan fuera del horario nuevo siguen en pie y se
  avisa cuántos son.
- La primera turnera de cada negocio la aprueba Aparecé con la clave del panel: el dueño la confirma (para_revisar) y
  hasta que se aprueba no se ofrece ningún horario. Después el dueño cambia solo y vale al instante.
- Cada cambio queda en el historial (res_cambios_turnera): qué, cuándo y quién, con un resumen que arma el código. El
  último se puede deshacer. Lo raro (queda sin horarios, abre de noche, abre un domingo que antes no) se marca para el
  panel y no frena nada.

Lo llaman las rutas de «Mis horarios» (con la llave del dueño o la clave del panel) y el alta. Nunca una tool.
"""

import json
import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, select, update

from . import disponibilidad
from .disponibilidad import DIAS_SEMANA, DatoInvalido, NoExiste, es_id
from .modelos import MINUTOS_BLOQUE, ZONA_HORARIA, CambioDeTurnera, DiaSuelto, Negocio, Recurso, Regla, Reserva, Servicio
from .reservas import _transaccion, _viva, se_libero
from .textos import limpiar

ESTADOS = ("borrador", "para_revisar", "aprobada")
# Los cambios de horario: los únicos que se deshacen. PR de ausencias: se suman los suyos.
DE_HORARIOS = ("semana", "dia_suelto", "dia_suelto_quitado")
RAROS = {
    "sin_horarios": "Queda sin horarios en los próximos 30 días.",
    "de_noche": "Abre de noche (antes de las 6 o después de las 22).",
    "domingo": "Abre un domingo, y antes no.",
}
DIAS_DEL_HISTORIAL = 30
DIAS_ADELANTE = 366
# Cuántos cambios de horario «desde tal día» puede tener cargados un profesional para más adelante. Cada uno es una
# semana entera que se guarda y se vuelve a leer: sin tope, se podrían apilar cientos.
SEMANAS_POR_DELANTE = 12
MUCHAS_SEMANAS = (f"Ese profesional ya tiene {SEMANAS_POR_DELANTE} cambios de horario cargados para más adelante, que es "
                  "el máximo. Cargá este desde una fecha anterior (reemplaza a los que le siguen) o esperá a que "
                  "empiece alguno.")
DIAS_PARA_MIRAR = 30
_MADRUGADA, _NOCHE = 6 * 60, 22 * 60
_HORA = re.compile(r"([01]\d|2[0-3]):[0-5]\d|24:00")
_NO_EXISTE = "No existe ese negocio."
Quien = Literal["dueno", "aparece"]


# --- Los datos que se cargan (los usa también el alta) ---


class _Datos(BaseModel):
    # Un campo de más se rechaza en todos los niveles (rutas._explicar lo dice sin repetirlo): que nadie crea que quedó
    # anotado algo que no se guarda.
    model_config = ConfigDict(extra="forbid")


def _hora_valida(valor: str) -> str:
    if not isinstance(valor, str) or not _HORA.fullmatch(valor) or int(valor[3:]) % MINUTOS_BLOQUE:
        raise ValueError("va como HH:MM, en múltiplos de 5 minutos")
    return valor


def _minutos(hora: str) -> int:
    return int(hora[:2]) * 60 + int(hora[3:])


def _hhmm(minutos: int) -> str:
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


class Rato(_Datos):
    desde: str = Field(description="HH:MM.")
    hasta: str = Field(description="HH:MM (24:00 = medianoche).")

    _hora = field_validator("desde", "hasta")(_hora_valida)

    @property
    def minutos(self) -> tuple[int, int]:
        return _minutos(self.desde), _minutos(self.hasta)


class Tramo(Rato):
    dia: int = Field(ge=0, le=6, description="0 = lunes … 6 = domingo.")


def sin_pisarse(tramos: list[tuple[int, int, int]]) -> None:
    """ValueError si un tramo (día, desde, hasta) termina antes de empezar o dos del mismo día se pisan."""
    tramos = sorted(tramos)
    for _, desde, hasta in tramos:
        if desde >= hasta:
            raise ValueError("un horario termina antes de empezar")
    for (dia, _, hasta), (otro_dia, desde, _) in zip(tramos, tramos[1:]):
        if dia == otro_dia and desde < hasta:
            raise ValueError("dos horarios del mismo día se pisan")


class SemanaNueva(_Datos):
    horario: list[Tramo] = Field(max_length=42, description="La semana entera de ese profesional. Vacía: no atiende.")
    vale_desde: date | None = Field(None, description="Desde qué día vale, AAAA-MM-DD. Sin esto, desde hoy.")

    @model_validator(mode="after")
    def _en_orden(self) -> Self:
        sin_pisarse([(t.dia, *t.minutos) for t in self.horario])
        return self


class DiaNuevo(_Datos):
    horario: list[Rato] = Field(min_length=1, max_length=6, description="A qué hora atiende ese día.")

    @model_validator(mode="after")
    def _en_orden(self) -> Self:
        sin_pisarse([(0, *t.minutos) for t in self.horario])
        return self


# --- Lo que se devuelve ---


class SemanaQueViene(BaseModel):
    vale_desde: date
    horario: list[Tramo]


class DiaSueltoDeLaTurnera(BaseModel):
    dia: date
    dia_semana: str
    horario: list[Rato]


class ProfesionalDeLaTurnera(BaseModel):
    id: str
    nombre: str
    horario: list[Tramo] = Field(description="La semana que vale hoy.")
    proximas: list[SemanaQueViene] = Field(description="Las que ya están cargadas para más adelante, en orden.")
    dias_sueltos: list[DiaSueltoDeLaTurnera] = Field(description="Los días puntuales con otro horario, desde hoy.")


class Cambio(BaseModel):
    id: str
    cuando: datetime = Field(description="En hora de Argentina.")
    quien: str = Field(description="dueno o aparece.")
    tipo: str
    resumen: str
    raros: list[str] = Field(description="Lo raro que dejó el cambio, ya en texto. Vacía casi siempre.")
    deshecho: bool


class MisHorarios(BaseModel):
    negocio_id: str
    negocio: str
    demo: bool
    estado: str = Field(description="borrador, para_revisar o aprobada. Hasta «aprobada» no se ofrece ningún horario.")
    grilla_minutos: int
    profesionales: list[ProfesionalDeLaTurnera]
    historial: list[Cambio] = Field(description=f"Los cambios de los últimos {DIAS_DEL_HISTORIAL} días, el último primero.")
    se_puede_deshacer: bool = Field(description="true si el último cambio de horarios se puede deshacer.")
    avisos: list[str] = Field(description="Lo que conviene mirar después de guardar (turnos que quedaron fuera del horario).")


class CambioDelPanel(Cambio):
    negocio_id: str
    negocio: str
    se_puede_deshacer: bool


class ParaRevisar(BaseModel):
    negocio_id: str
    negocio: str
    estado: str


class CambiosDeLosNegocios(BaseModel):
    para_revisar: list[ParaRevisar] = Field(description="Los negocios con la turnera sin aprobar: no ofrecen horarios.")
    cambios: list[CambioDelPanel] = Field(description="Los de los últimos días; arriba los raros, después por fecha.")


# --- Leer ---


def _negocio(s, negocio_id: object, *, para_cambiar: bool = False) -> Negocio:
    if not es_id(negocio_id):
        raise NoExiste(_NO_EXISTE)
    consulta = select(Negocio).where(Negocio.id == negocio_id)
    if para_cambiar:  # dos cambios a la vez van de a uno, y reservar espera a quien cambia (reservas._compartir_negocio)
        consulta = consulta.with_for_update()
    negocio = s.scalars(consulta).first()
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def _recurso(s, negocio: Negocio, recurso_id: object) -> Recurso:
    recurso = s.get(Recurso, recurso_id) if es_id(recurso_id) else None
    if recurso is None or recurso.negocio_id != negocio.id or not recurso.activo:
        raise NoExiste("Ese profesional no es de este negocio.")
    return recurso


def _hoy(momento: datetime) -> date:
    return momento.astimezone(ZONA_HORARIA).date()


def _tramos(reglas) -> list[Tramo]:
    return [Tramo.model_construct(dia=dia, desde=_hhmm(desde), hasta=_hhmm(hasta))
            for dia, desde, hasta in sorted((r.dia, r.desde, r.hasta) for r in reglas)]


def _del_cambio(cambio: CambioDeTurnera) -> dict:
    return dict(id=cambio.id, cuando=cambio.creado.astimezone(ZONA_HORARIA), quien=cambio.quien, tipo=cambio.tipo,
                resumen=cambio.resumen, raros=[RAROS[r] for r in cambio.raro.split(",") if r in RAROS],
                deshecho=cambio.deshecho is not None)


def _ultimo_de_horarios(s, negocio_id: str) -> CambioDeTurnera | None:
    """El último cambio que cuenta para «Deshacer»: uno de horarios sin deshacer. Después de deshacer, ninguno."""
    ultimo = s.scalars(select(CambioDeTurnera).where(
        CambioDeTurnera.negocio_id == negocio_id, CambioDeTurnera.tipo.in_((*DE_HORARIOS, "deshizo")))
        .order_by(CambioDeTurnera.creado.desc(), CambioDeTurnera.id.desc()).limit(1)).first()
    if ultimo is None or ultimo.tipo == "deshizo" or ultimo.deshecho is not None or ultimo.antes is None:
        return None
    return ultimo


def _mis_horarios(s, negocio: Negocio, momento: datetime, avisos: list[str] | None = None) -> MisHorarios:
    s.flush()
    hoy = _hoy(momento)
    recursos = s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id, Recurso.activo.is_(True))
                         .order_by(Recurso.orden, Recurso.nombre, Recurso.id)).all()
    ids = [r.id for r in recursos]
    reglas = s.scalars(select(Regla).where(Regla.recurso_id.in_(ids))).all()
    sueltos = s.scalars(select(DiaSuelto).where(DiaSuelto.recurso_id.in_(ids), DiaSuelto.dia >= hoy)
                        .order_by(DiaSuelto.dia, DiaSuelto.desde)).all()
    profesionales = []
    for recurso in recursos:
        suyas = [r for r in reglas if r.recurso_id == recurso.id]
        # Cada día en que cambia algo: empieza una semana nueva o termina la que vale (un «no atiende desde el lunes»
        # solo le pone fin a las reglas de hoy: sin esto no se vería en ningún lado).
        futuras = sorted({r.vale_desde for r in suyas if r.vale_desde is not None and r.vale_desde > hoy}
                         | {r.vale_hasta + timedelta(days=1) for r in suyas
                            if r.vale_hasta is not None and r.vale_hasta >= hoy})
        dias = sorted({d.dia for d in sueltos if d.recurso_id == recurso.id})
        profesionales.append(ProfesionalDeLaTurnera(
            id=recurso.id, nombre=limpiar(recurso.nombre), horario=_tramos(r for r in suyas if r.vale_el(hoy)),
            proximas=[SemanaQueViene(vale_desde=desde, horario=_tramos(r for r in suyas if r.vale_el(desde)))
                      for desde in futuras],
            dias_sueltos=[DiaSueltoDeLaTurnera(dia=dia, dia_semana=DIAS_SEMANA[dia.weekday()], horario=[
                Rato.model_construct(desde=_hhmm(d.desde), hasta=_hhmm(d.hasta))
                for d in sueltos if d.recurso_id == recurso.id and d.dia == dia]) for dia in dias]))
    historial = s.scalars(select(CambioDeTurnera).where(
        CambioDeTurnera.negocio_id == negocio.id, CambioDeTurnera.creado >= momento - timedelta(days=DIAS_DEL_HISTORIAL))
        .order_by(CambioDeTurnera.creado.desc(), CambioDeTurnera.id.desc()).limit(100)).all()
    return MisHorarios(
        negocio_id=negocio.id, negocio=limpiar(negocio.nombre), demo=bool(negocio.demo), estado=negocio.turnera_estado,
        grilla_minutos=negocio.grilla_minutos, profesionales=profesionales,
        historial=[Cambio(**_del_cambio(c)) for c in historial],
        se_puede_deshacer=_ultimo_de_horarios(s, negocio.id) is not None, avisos=avisos or [])


def ver(negocio_id: object, *, ahora: datetime | None = None) -> MisHorarios:
    """La turnera del negocio, para «Mis horarios». Errores: NoExiste."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion(escribe=False) as s:
        return _mis_horarios(s, _negocio(s, negocio_id), momento)


# --- El resumen de un cambio, en palabras ---


def _hora_corta(minutos: int) -> str:
    return f"{minutos // 60}" if minutos % 60 == 0 else f"{minutos // 60}:{minutos % 60:02d}"


def _ratos_en_texto(ratos: list[tuple[int, int]]) -> str:
    return " y ".join(f"de {_hora_corta(d)} a {_hora_corta(h)}" for d, h in ratos)


def _dias_en_texto(dias: list[int]) -> str:
    if len(dias) > 2 and dias == list(range(dias[0], dias[-1] + 1)):
        return f"{DIAS_SEMANA[dias[0]]} a {DIAS_SEMANA[dias[-1]]}"
    nombres = [DIAS_SEMANA[d] for d in dias]
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def semana_en_texto(tramos: list[tuple[int, int, int]]) -> str:
    """«lunes a viernes de 9 a 13 y de 15 a 19; sábado de 9 a 12». Sin tramos, «no atiende»."""
    por_dia: dict[int, list[tuple[int, int]]] = {}
    for dia, desde, hasta in sorted(tramos):
        por_dia.setdefault(dia, []).append((desde, hasta))
    grupos: list[tuple[list[int], list[tuple[int, int]]]] = []
    for dia, ratos in por_dia.items():
        if grupos and grupos[-1][1] == ratos and grupos[-1][0][-1] == dia - 1:
            grupos[-1][0].append(dia)
        else:
            grupos.append(([dia], ratos))
    return "; ".join(f"{_dias_en_texto(dias)} {_ratos_en_texto(ratos)}" for dias, ratos in grupos) or "no atiende"


def _fecha(dia: date) -> str:
    return f"{DIAS_SEMANA[dia.weekday()]} {dia.day}/{dia.month}/{dia.year}"


# --- La foto de un profesional, para deshacer ---


def _foto(s, recurso: Recurso) -> dict:
    reglas = s.scalars(select(Regla).where(Regla.recurso_id == recurso.id)).all()
    sueltos = s.scalars(select(DiaSuelto).where(DiaSuelto.recurso_id == recurso.id)).all()
    return {"recurso_id": recurso.id,
            # Se ordena con «sin fecha» como texto vacío: dos reglas con el mismo día y la misma franja (la de hoy y
            # la que empieza más adelante) se comparan por sus fechas, y None no se compara con un texto.
            "reglas": sorted(([r.dia, r.desde, r.hasta, r.vale_desde and r.vale_desde.isoformat(),
                               r.vale_hasta and r.vale_hasta.isoformat()] for r in reglas),
                             key=lambda regla: (regla[0], regla[1], regla[2], regla[3] or "", regla[4] or "")),
            "sueltos": sorted([d.dia.isoformat(), d.desde, d.hasta] for d in sueltos)}


def _volver(s, negocio: Negocio, foto: dict) -> Recurso:
    """Deja al profesional de la foto como estaba en ella."""
    recurso = s.get(Recurso, foto["recurso_id"])
    if recurso is None or recurso.negocio_id != negocio.id:
        raise DatoInvalido("Ese cambio ya no se puede deshacer.")
    s.execute(delete(Regla).where(Regla.recurso_id == recurso.id))
    s.execute(delete(DiaSuelto).where(DiaSuelto.recurso_id == recurso.id))
    s.add_all(Regla(recurso_id=recurso.id, dia=dia, desde=desde, hasta=hasta,
                    vale_desde=date.fromisoformat(vd) if vd else None, vale_hasta=date.fromisoformat(vh) if vh else None)
              for dia, desde, hasta, vd, vh in foto["reglas"])
    s.add_all(DiaSuelto(negocio_id=negocio.id, recurso_id=recurso.id, dia=date.fromisoformat(dia), desde=desde, hasta=hasta)
              for dia, desde, hasta in foto["sueltos"])
    s.flush()
    return recurso


# --- Lo raro ---


def _abre_de_noche(ratos) -> bool:
    return any(desde < _MADRUGADA or hasta > _NOCHE for desde, hasta in ratos)


def _de_la_foto(foto: dict, hoy: date) -> tuple[list[tuple[int, int, int]], list[tuple[date, int, int]]]:
    """(tramos de la semana que valen de hoy en adelante, días sueltos de hoy en adelante) de una foto."""
    semana = [(dia, desde, hasta) for dia, desde, hasta, _, vale_hasta in foto["reglas"]
              if vale_hasta is None or date.fromisoformat(vale_hasta) >= hoy]
    sueltos = [(date.fromisoformat(dia), desde, hasta) for dia, desde, hasta in foto["sueltos"]
               if date.fromisoformat(dia) >= hoy]
    return semana, sueltos


def _raros(s, negocio: Negocio, antes: dict, despues: dict, momento: datetime) -> list[str]:
    hoy = _hoy(momento)
    semana_antes, sueltos_antes = _de_la_foto(antes, hoy)
    semana, sueltos = _de_la_foto(despues, hoy)
    raros = []
    if not _sigue_con_horarios(s, negocio, momento):
        raros.append("sin_horarios")
    noche_antes = _abre_de_noche([t[1:] for t in semana_antes] + [d[1:] for d in sueltos_antes])
    if _abre_de_noche([t[1:] for t in semana] + [d[1:] for d in sueltos]) and not noche_antes:
        raros.append("de_noche")
    domingo_antes = any(t[0] == 6 for t in semana_antes)
    nuevos = set(sueltos) - set(sueltos_antes)
    if not domingo_antes and (any(t[0] == 6 for t in semana) or any(d[0].weekday() == 6 for d in nuevos)):
        raros.append("domingo")
    return raros


def _sigue_con_horarios(s, negocio: Negocio, momento: datetime) -> bool:
    """¿Algún servicio tiene algún horario en los próximos días? Se mira como si la turnera estuviera aprobada."""
    s.flush()
    hoy = _hoy(momento)
    servicios = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio.id, Servicio.activo.is_(True))).all()
    for servicio in servicios:
        for _, del_dia in disponibilidad._dia_por_dia(s, servicio, hoy, hoy + timedelta(days=DIAS_PARA_MIRAR),
                                                     ahora=momento, sin_aprobar=True):
            if del_dia:
                return True
    return not servicios  # sin servicios cargados no es culpa del horario


# --- Cambiar ---


def _fuera_del_horario(s, recurso: Recurso, desde: date, momento: datetime) -> int:
    """Cuántos turnos ya dados de ese profesional, de ese día en adelante, quedaron fuera de su horario."""
    s.flush()
    inicio = max(momento, disponibilidad._instante(desde, 0))
    reservas = s.execute(select(Reserva.inicio, Reserva.fin).where(
        Reserva.recurso_id == recurso.id, _viva(momento), Reserva.inicio >= inicio)).all()
    if not reservas:
        return 0
    dias = [r.inicio.astimezone(ZONA_HORARIA).date() for r in reservas]
    atencion = disponibilidad.leer_atencion(s, [recurso.id], min(dias), max(dias))
    fuera = 0
    for (empieza, termina), dia in zip(reservas, dias):
        local = empieza.astimezone(ZONA_HORARIA)
        desde_min = local.hour * 60 + local.minute
        hasta_min = desde_min + int((termina - empieza).total_seconds() // 60)
        if not any(d <= desde_min and hasta_min <= h for d, h in atencion.del_dia(recurso.id, dia)):
            fuera += 1
    return fuera


def _aviso_de_turnos(fuera: int) -> list[str]:
    if not fuera:
        return []
    que = "1 turno ya dado quedó" if fuera == 1 else f"{fuera} turnos ya dados quedaron"
    return [f"{que} fuera del horario nuevo: siguen en pie. Si no se atienden, hay que moverlos o cancelarlos desde la "
            "agenda."]


def _anotar(s, negocio: Negocio, quien: str, tipo: str, resumen: str, momento: datetime, *, antes: dict | None = None,
            raros: list[str] | None = None) -> CambioDeTurnera:
    # El historial se ordena por «creado»: dos cambios en el mismo instante quedan igual en el orden en que se hicieron.
    # Quien llama tiene tomada la fila del negocio, así que no hay otro anotando a la vez.
    s.flush()
    ultimo = s.scalar(select(func.max(CambioDeTurnera.creado)).where(CambioDeTurnera.negocio_id == negocio.id))
    if ultimo is not None and ultimo >= momento:
        momento = ultimo + timedelta(microseconds=1)
    if antes is not None:
        # Se deshace solo el último cambio de horarios (_ultimo_de_horarios): la foto de los anteriores ya no sirve
        # para nada, y guardarlas todas hace crecer el historial con cada cambio (cada foto trae todas las semanas).
        s.execute(update(CambioDeTurnera).where(CambioDeTurnera.negocio_id == negocio.id,
                                                CambioDeTurnera.antes.is_not(None)).values(antes=None))
    cambio = CambioDeTurnera(creado=momento, negocio_id=negocio.id, quien=quien, tipo=tipo, resumen=resumen[:400],
                             antes=json.dumps(antes) if antes is not None else None, raro=",".join(raros or ()))
    s.add(cambio)
    return cambio


def poner_reglas(s, recurso: Recurso, tramos: list[tuple[int, int, int]], desde: date, hoy: date, *,
                 solo_la_de_hoy: bool = False) -> None:
    """Pone la semana de un profesional desde ese día. Lo que valía antes de ese día queda; lo que estaba cargado para
    después se reemplaza: vale lo último que se dijo.

    solo_la_de_hoy (el alta, que muestra y corrige solo la semana que vale hoy): cambia esa semana y nada más. Lo que
    el dueño dejó cargado para más adelante queda, y la semana corregida termina cuando terminaba la de antes."""
    reglas = s.scalars(select(Regla).where(Regla.recurso_id == recurso.id)).all()
    if solo_la_de_hoy:
        de_hoy = [r for r in reglas if r.vale_el(hoy)]
        fines = [r.vale_hasta for r in de_hoy if r.vale_hasta is not None]
        futuras = [r.vale_desde for r in reglas if r.vale_desde is not None and r.vale_desde > hoy]
        hasta = min(fines) if fines else min(futuras) - timedelta(days=1) if futuras else None
        for regla in de_hoy:
            s.delete(regla)
        s.flush()
        s.add_all(Regla(recurso_id=recurso.id, dia=dia, desde=d, hasta=h, vale_hasta=hasta) for dia, d, h in tramos)
        s.flush()
        return
    antes_de_esta = {r.vale_desde for r in reglas if r.vale_desde is not None and hoy < r.vale_desde < desde}
    if len(antes_de_esta) >= SEMANAS_POR_DELANTE:
        raise DatoInvalido(MUCHAS_SEMANAS)
    for regla in reglas:
        if regla.vale_hasta is not None and regla.vale_hasta < desde:
            continue
        if desde <= hoy or (regla.vale_desde is not None and regla.vale_desde >= desde):
            s.delete(regla)
        else:
            regla.vale_hasta = desde - timedelta(days=1)
    s.flush()
    s.add_all(Regla(recurso_id=recurso.id, dia=dia, desde=d, hasta=h, vale_desde=desde if desde > hoy else None)
              for dia, d, h in tramos)
    s.flush()


def _dia_valido(dia: date, hoy: date) -> None:
    if not hoy <= dia <= hoy + timedelta(days=DIAS_ADELANTE):
        raise DatoInvalido("Elegí un día desde hoy y hasta dentro de un año.")


def poner_semana(negocio_id: object, recurso_id: object, datos: SemanaNueva, *, quien: Quien,
                 ahora: datetime | None = None) -> MisHorarios:
    """Cambia la semana de un profesional, desde hoy o desde «vale_desde». No toca ningún turno ya dado."""
    momento = ahora or disponibilidad._ahora()
    hoy = _hoy(momento)
    desde = datos.vale_desde or hoy
    _dia_valido(desde, hoy)
    tramos = sorted((t.dia, *t.minutos) for t in datos.horario)
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        recurso = _recurso(s, negocio, recurso_id)
        antes = _foto(s, recurso)
        poner_reglas(s, recurso, tramos, desde, hoy)
        cuando = f", desde el {_fecha(desde)}" if desde > hoy else ""
        resumen = f"{limpiar(recurso.nombre)}: {semana_en_texto(tramos)}{cuando}."
        despues = _foto(s, recurso)
        if despues != antes:  # guardar de nuevo lo mismo (se perdió la respuesta) no pisa la foto de «Deshacer»
            _anotar(s, negocio, quien, "semana", resumen, momento, antes=antes,
                    raros=_raros(s, negocio, antes, despues, momento))
        respuesta = _mis_horarios(s, negocio, momento, _aviso_de_turnos(_fuera_del_horario(s, recurso, desde, momento)))
        aprobada, nid = negocio.turnera_estado == "aprobada", negocio.id
        s.commit()
    if aprobada:
        se_libero(nid, ahora=momento)  # un horario que se abre se le ofrece a la lista de espera
    return respuesta


def poner_dia(negocio_id: object, recurso_id: object, dia: date, datos: DiaNuevo, *, quien: Quien,
              ahora: datetime | None = None) -> MisHorarios:
    """Ese día puntual, ese profesional atiende en ese horario y no en el de su semana: sirve para un día con otro
    horario y para abrir un día que normalmente no atiende. Ponerlo de nuevo lo reemplaza."""
    momento = ahora or disponibilidad._ahora()
    _dia_valido(dia, _hoy(momento))
    ratos = sorted(t.minutos for t in datos.horario)
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        recurso = _recurso(s, negocio, recurso_id)
        antes = _foto(s, recurso)
        s.execute(delete(DiaSuelto).where(DiaSuelto.recurso_id == recurso.id, DiaSuelto.dia == dia))
        s.add_all(DiaSuelto(creado=momento, negocio_id=negocio.id, recurso_id=recurso.id, dia=dia, desde=d, hasta=h)
                  for d, h in ratos)
        s.flush()
        resumen = f"{limpiar(recurso.nombre)}: el {_fecha(dia)} atiende {_ratos_en_texto(ratos)}."
        despues = _foto(s, recurso)
        if despues != antes:  # como en poner_semana
            _anotar(s, negocio, quien, "dia_suelto", resumen, momento, antes=antes,
                    raros=_raros(s, negocio, antes, despues, momento))
        respuesta = _mis_horarios(s, negocio, momento, _aviso_de_turnos(_fuera_del_dia(s, recurso, dia, momento)))
        aprobada, nid = negocio.turnera_estado == "aprobada", negocio.id
        s.commit()
    if aprobada:
        se_libero(nid, ahora=momento)
    return respuesta


def _fuera_del_dia(s, recurso: Recurso, dia: date, momento: datetime) -> int:
    """Como _fuera_del_horario, pero solo los turnos de ese día."""
    s.flush()
    inicio, fin = disponibilidad._instante(dia, 0), disponibilidad._instante(dia, 24 * 60)
    reservas = s.execute(select(Reserva.inicio, Reserva.fin).where(
        Reserva.recurso_id == recurso.id, _viva(momento), Reserva.inicio >= max(inicio, momento), Reserva.inicio < fin)).all()
    ratos = disponibilidad.leer_atencion(s, [recurso.id], dia, dia).del_dia(recurso.id, dia)
    fuera = 0
    for empieza, termina in reservas:
        local = empieza.astimezone(ZONA_HORARIA)
        desde_min = local.hour * 60 + local.minute
        hasta_min = desde_min + int((termina - empieza).total_seconds() // 60)
        fuera += not any(d <= desde_min and hasta_min <= h for d, h in ratos)
    return fuera


def quitar_dia(negocio_id: object, recurso_id: object, dia: date, *, quien: Quien,
               ahora: datetime | None = None) -> MisHorarios:
    """Saca el horario suelto de ese día: vuelve a valer el de la semana. Si no había, no cambia nada."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        recurso = _recurso(s, negocio, recurso_id)
        antes = _foto(s, recurso)
        habia = s.scalar(select(func.count()).select_from(DiaSuelto).where(
            DiaSuelto.recurso_id == recurso.id, DiaSuelto.dia == dia))
        avisos: list[str] = []
        if habia:
            s.execute(delete(DiaSuelto).where(DiaSuelto.recurso_id == recurso.id, DiaSuelto.dia == dia))
            s.flush()
            resumen = f"{limpiar(recurso.nombre)}: el {_fecha(dia)} vuelve al horario de siempre."
            _anotar(s, negocio, quien, "dia_suelto_quitado", resumen, momento, antes=antes,
                    raros=_raros(s, negocio, antes, _foto(s, recurso), momento))
            avisos = _aviso_de_turnos(_fuera_del_dia(s, recurso, dia, momento))
        respuesta = _mis_horarios(s, negocio, momento, avisos)
        avisar, nid = bool(habia) and negocio.turnera_estado == "aprobada", negocio.id
        s.commit()
    if avisar:
        se_libero(nid, ahora=momento)  # al volver a la semana puede abrirse un horario que ese día no estaba
    return respuesta


def deshacer(negocio_id: object, *, quien: Quien, ahora: datetime | None = None) -> MisHorarios:
    """Deshace el último cambio de horarios: el profesional vuelve a como estaba antes de ese cambio. Solo el último, y
    una vez: después de deshacer no hay nada para deshacer hasta el próximo cambio. No toca ningún turno."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        ultimo = _ultimo_de_horarios(s, negocio.id)
        if ultimo is None:
            raise DatoInvalido("No hay ningún cambio de horarios para deshacer.")
        recurso = _volver(s, negocio, json.loads(ultimo.antes))
        ultimo.deshecho = momento
        _anotar(s, negocio, quien, "deshizo", f"Se deshizo: {ultimo.resumen}", momento)
        respuesta = _mis_horarios(s, negocio, momento,
                                  _aviso_de_turnos(_fuera_del_horario(s, recurso, _hoy(momento), momento)))
        aprobada, nid = negocio.turnera_estado == "aprobada", negocio.id
        s.commit()
    if aprobada:
        se_libero(nid, ahora=momento)
    return respuesta


# --- Confirmar y aprobar la primera turnera ---


def dar_por_lista(negocio_id: object, *, quien: Quien, ahora: datetime | None = None) -> MisHorarios:
    """El dueño dice que la turnera está bien: queda lista para que Aparecé la revise. Todavía no se ofrece nada.
    Confirmar una que ya está para revisar o aprobada no cambia nada."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        if negocio.turnera_estado == "borrador":
            negocio.turnera_estado = "para_revisar"
            _anotar(s, negocio, quien, "confirmo", "Confirmó la turnera: queda para que la revise Aparecé.", momento)
        respuesta = _mis_horarios(s, negocio, momento)
        s.commit()
    return respuesta


APROBADA = "Aparecé aprobó la turnera: ya se ofrecen sus horarios."


def aprobar(negocio_id: object, *, ahora: datetime | None = None) -> MisHorarios:
    """Aparecé aprueba la turnera (solo con la clave del panel): desde acá se ofrecen sus horarios. Aprobar una
    aprobada no cambia nada."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        cambio = negocio.turnera_estado != "aprobada"
        if cambio:
            negocio.turnera_estado = "aprobada"
            _anotar(s, negocio, "aparece", "aprobo", APROBADA, momento)
        respuesta = _mis_horarios(s, negocio, momento)
        nid = negocio.id
        s.commit()
    if cambio:
        se_libero(nid, ahora=momento)
    return respuesta


# --- El panel ---


def cambios_del_panel(*, ahora: datetime | None = None) -> CambiosDeLosNegocios:
    """Los cambios de turnera de los negocios reales en los últimos días y los que esperan que se apruebe la suya."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion(escribe=False) as s:
        negocios = {n.id: n for n in s.scalars(select(Negocio).where(Negocio.demo.is_(False)))}
        filas = s.scalars(select(CambioDeTurnera).where(
            CambioDeTurnera.negocio_id.in_(list(negocios)),
            CambioDeTurnera.creado >= momento - timedelta(days=DIAS_DEL_HISTORIAL))
            .order_by(CambioDeTurnera.creado.desc(), CambioDeTurnera.id.desc()).limit(200)).all()
        ultimos = {nid: _ultimo_de_horarios(s, nid) for nid in {c.negocio_id for c in filas}}
        cambios = [CambioDelPanel(**_del_cambio(c), negocio_id=c.negocio_id, negocio=limpiar(negocios[c.negocio_id].nombre),
                                  se_puede_deshacer=ultimos[c.negocio_id] is not None and ultimos[c.negocio_id].id == c.id)
                   for c in filas]
        para_revisar = [ParaRevisar(negocio_id=n.id, negocio=limpiar(n.nombre), estado=n.turnera_estado)
                        for n in sorted(negocios.values(), key=lambda n: (n.turnera_estado != "para_revisar", n.nombre, n.id))
                        if n.turnera_estado != "aprobada" and n.activo]
    cambios.sort(key=lambda c: not (c.raros and not c.deshecho))  # estable: adentro de cada grupo siguen por fecha
    return CambiosDeLosNegocios(para_revisar=para_revisar, cambios=cambios)
