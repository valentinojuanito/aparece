"""Medir si el buscador entiende lo que pide una persona, y si «Pasame tu horario» entiende lo que escribe un negocio
(rama puente-precision). Es todo determinístico: no usa IA, no sale a internet y corre en CI (test_precision.py).

Los pedidos están en datos/pedidos.json: pedidos de turno escritos a mano, en rioplatense y sin datos de personas reales,
cada uno con lo que se espera que el buscador entienda (rubro, servicio, zona, días y horas) o con «nada» si no tiene que
ofrecer nada. El 30 % está apartado («apartado»: true): no se mira al ajustar, solo para la tabla de antes y después.
La tanda 2 son pedidos más difíciles, escritos con el buscador ya ajustado: ninguno se usa para ajustar, y es donde
se ven los errores que quedan.

Cada pedido se le pasa entero a buscador.buscar_turnos, contra un catálogo de negocios inventados (acá abajo), con el
reloj quieto el miércoles 13/01/2027 a las 10:30 de Buenos Aires. Tres resultados posibles:

- acierto: entendió todo lo esperado (y, si en esa zona hay negocios del catálogo, ofreció algo); en un caso «nada», no
  ofreció nada.
- equivocado: ofreció turnos habiendo entendido otra cosa (otro servicio, otra zona, otro día, otra hora), o los ofreció
  en un caso «nada». Es lo peor: es mejor no ofrecer nada que ofrecer algo equivocado.
- vacio: no ofreció nada cuando tenía que ofrecer.
"""

import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from app.reservas import buscador, listas, turnera_texto
from app.reservas.disponibilidad import DatoInvalido
from app.reservas.modelos import ZONA_HORARIA, Negocio, Recurso, Regla, Servicio

DATOS = Path(__file__).parent / "datos"
AHORA = datetime(2027, 1, 13, 10, 30, tzinfo=ZONA_HORARIA)  # miércoles
HOY = AHORA.date()
FRANJAS = {"manana": (0, 720), "tarde": (720, 1080), "noche": (1080, 1440)}
TODO_EL_DIA = (0, 1440)

# El catálogo de prueba: en cada una de estas zonas hay un negocio inventado de cada rubro, abierto todos los días de 8
# a 21, con los servicios típicos. En el resto de los barrios no hay nadie: ahí no se tiene que ofrecer nada.
ZONAS_CON_NEGOCIOS = (
    ("caba", "palermo"), ("caba", "belgrano"), ("caba", "caballito"), ("caba", "recoleta"), ("caba", "almagro"),
    ("caba", "villa-urquiza"), ("caba", "flores"), ("caba", "villa-crespo"), ("caba", "villa-devoto"),
    ("caba", "san-telmo"), ("caba", "nunez"), ("caba", "villa-pueyrredon"), ("caba", "balvanera"),
    ("caba", "colegiales"), ("caba", "boedo"),
    ("la-plata", "centro"), ("la-plata", "city-bell"), ("la-plata", "tolosa"), ("la-plata", "gonnet"),
    ("la-plata", "los-hornos"), ("la-plata", "villa-elisa"),
)
SERVICIOS_DEL_RUBRO = {
    "odontologia": ("Limpieza dental", "Consulta odontológica", "Blanqueamiento dental", "Ortodoncia (brackets)",
                    "Extracción", "Tratamiento de conducto", "Implante dental"),
    "estetica": ("Limpieza facial", "Depilación láser", "Depilación con cera", "Perfilado de cejas",
                 "Manicura semipermanente", "Pedicura", "Lifting de pestañas", "Masaje descontracturante"),
    "kinesiologia": ("Sesión de kinesiología",),
    "nutricion": ("Consulta nutricional",),
    "peluqueria": ("Corte de pelo", "Color", "Alisado", "Baño de crema", "Peinado"),
    "barberia": ("Corte", "Arreglo de barba"),
    "veterinaria": ("Consulta veterinaria", "Vacunación", "Castración", "Peluquería canina"),
}


def sembrar_catalogo(s) -> int:
    """Carga el catálogo de prueba en una base vacía. Devuelve cuántos negocios cargó."""
    cuantos = 0
    for localidad, barrio in ZONAS_CON_NEGOCIOS:
        for rubro, servicios in SERVICIOS_DEL_RUBRO.items():
            negocio = Negocio(nombre=f"{rubro.capitalize()} {barrio} de prueba", grilla_minutos=30, rubro=rubro,
                              zona=barrio, localidad=localidad, barrio=barrio)
            s.add(negocio)
            s.flush()
            recurso = Recurso(negocio_id=negocio.id, nombre="Profesional de prueba")
            s.add(recurso)
            s.flush()
            for dia in range(7):
                s.add(Regla(recurso_id=recurso.id, dia=dia, desde=8 * 60, hasta=21 * 60))
            for nombre in servicios:
                s.add(Servicio(negocio_id=negocio.id, nombre=nombre, duracion_minutos=30, buffer_minutos=0))
            cuantos += 1
    s.flush()
    return cuantos


def pedidos(apartado: bool | None = None, tanda: int = 1) -> list[dict]:
    """Los pedidos del dataset. Tanda 1, con apartado=False: los de ajustar; True: el 30 % apartado; None: todos.
    Tanda 2: los más difíciles, escritos con el buscador ya ajustado (todos apartados)."""
    casos = json.loads((DATOS / "pedidos.json").read_text(encoding="utf-8"))["pedidos"]
    return [c for c in casos if c["tanda"] == tanda and (apartado is None or c["apartado"] is apartado)]


def _horas(franja: str | None, desde: int | None = None, hasta: int | None = None) -> tuple[int, int]:
    """La franja y las horas como un solo rango de minutos del día."""
    a, b = FRANJAS.get(franja or "", TODO_EL_DIA)
    return max(a, desde if desde is not None else 0), min(b, hasta if hasta is not None else 1440)


def _en_minutos(hhmm: str | None) -> int | None:
    return None if not hhmm else int(hhmm[:2]) * 60 + int(hhmm[3:])


def _horas_esperadas(horas: str | None) -> tuple[int, int]:
    """«tarde», «18:00-» (desde las 18) o «-10:00» (antes de las 10)."""
    if horas is None or horas in FRANJAS:
        return _horas(horas)
    desde, _, hasta = horas.partition("-")
    return _en_minutos(desde) or 0, _en_minutos(hasta) or 1440


def _dias_esperados(dias: str | None) -> tuple[date, date]:
    """Sin días en el pedido, el buscador mira los próximos 7 (hoy y seis más)."""
    if dias is None:
        return HOY, HOY + timedelta(days=buscador.DIAS_POR_DEFECTO - 1)
    desde, _, hasta = dias.partition("..")
    return date.fromisoformat(desde), date.fromisoformat(hasta or desde)


@dataclass(frozen=True)
class Resultado:
    caso: dict
    veredicto: str  # acierto, equivocado o vacio
    entendido: dict | None  # lo que entendió el buscador; None si rechazó el pedido
    ofrecio: bool
    aviso: str = ""  # por qué lo rechazó, si lo rechazó


def medir_uno(caso: dict, buscar=None) -> Resultado:
    """Le pasa el texto entero al buscador y compara lo que entendió con lo esperado."""
    buscar = buscar or (lambda texto: buscador.buscar_turnos(texto, limite=3, ahora=AHORA))
    try:
        r = buscar(caso["texto"])
    except DatoInvalido as rechazo:
        return Resultado(caso, "acierto" if caso["nada"] else "vacio", None, False, str(rechazo))
    ofrecio = not r.sin_resultados
    e = r.entendido
    # El buscador devuelve los nombres («Ciudad de Buenos Aires», «Núñez»); el dataset usa los ids de las listas.
    localidad_id = next((id_ for id_, nombre in listas.LOCALIDADES.items() if nombre == e.localidad), None)
    barrio_id = next((id_ for id_, nombre in listas.BARRIOS.get(localidad_id or "", {}).items() if nombre == e.barrio), None)
    entendido = {
        "categoria": e.categoria, "servicio": e.servicio, "localidad": localidad_id, "barrio": barrio_id,
        "desde": r.desde.isoformat(), "hasta": r.hasta.isoformat(),
        # getattr: el medidor también corre contra el código de antes (--codigo), que no tenía estos dos campos.
        "horas": list(_horas(e.franja, _en_minutos(getattr(e, "hora_desde", None)),
                             _en_minutos(getattr(e, "hora_hasta", None)))),
    }
    if caso["nada"]:
        return Resultado(caso, "equivocado" if ofrecio else "acierto", entendido, ofrecio)
    localidad, _, barrio = (caso["zona"] or "").partition("/")
    desde, hasta = _dias_esperados(caso["dias"])
    esperado = {
        "categoria": caso["categoria"], "servicio": caso["servicio"], "localidad": localidad or None,
        "barrio": barrio or None, "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "horas": list(_horas_esperadas(caso["horas"])),
    }
    hay_en_la_zona = not barrio or (localidad, barrio) in ZONAS_CON_NEGOCIOS
    if entendido == esperado and (ofrecio or not hay_en_la_zona):
        return Resultado(caso, "acierto", entendido, ofrecio)
    return Resultado(caso, "equivocado" if ofrecio else "vacio", entendido, ofrecio)


def medir(casos: list[dict], buscar=None) -> list[Resultado]:
    return [medir_uno(caso, buscar) for caso in casos]


def tabla(resultados: list[Resultado]) -> list[tuple[str, int, int, int, int]]:
    """Por tipo de caso: (tipo, casos, aciertos, equivocados, vacíos); el último renglón es el total."""
    por_tipo: dict[str, Counter] = {}
    for r in resultados:
        por_tipo.setdefault(r.caso["tipo"], Counter())[r.veredicto] += 1
    filas = [(tipo, sum(c.values()), c["acierto"], c["equivocado"], c["vacio"]) for tipo, c in por_tipo.items()]
    total = Counter(r.veredicto for r in resultados)
    return [*filas, ("total", len(resultados), total["acierto"], total["equivocado"], total["vacio"])]


def en_markdown(filas, titulo: str = "") -> str:
    renglones = [f"| {titulo or 'Tipo'} | Casos | Aciertos | Equivocados | Vacíos de más |", "| --- | ---: | ---: | ---: | ---: |"]
    for tipo, casos, aciertos, equivocados, vacios in filas:
        renglones.append(f"| {tipo} | {casos} | {aciertos} ({round(100 * aciertos / casos)} %) | {equivocados} | {vacios} |")
    return "\n".join(renglones)


# --- «Pasame tu horario»: el texto que escribe un negocio ---
#
# datos/horarios.json: textos de horarios escritos a mano, cada uno con la turnera esperada (por profesional) o con
# «preguntar» si lo correcto es preguntar y no dar ningún horario. Acá es peor todavía inventar: un horario equivocado
# que el dueño no mira termina ofreciendo turnos a una hora en que no atiende.
#
# - acierto: salió exactamente la turnera esperada (y la grilla, si el texto la dice), o preguntó cuando había que
#   preguntar sin dar ningún horario.
# - equivocado: dio un horario que no es el esperado, o dio alguno cuando había que preguntar.
# - vacio: no dio ningún horario cuando el texto alcanzaba para darlo.


def horarios(apartado: bool | None = None) -> list[dict]:
    casos = json.loads((DATOS / "horarios.json").read_text(encoding="utf-8"))["horarios"]
    return [c for c in casos if apartado is None or c["apartado"] is apartado]


def _tramos(escrito: str) -> set[tuple[int, str, str]]:
    """«0-4 09:00-13:00 15:00-19:00; 5 09:00-12:00» → {(día, desde, hasta)}."""
    tramos = set()
    for parte in escrito.split(";"):
        dias, *ratos = parte.split()
        if "-" in dias:
            primero, ultimo = dias.split("-")
            lista = range(int(primero), int(ultimo) + 1)
        else:
            lista = [int(dia) for dia in dias.split(",")]
        tramos |= {(dia, *rato.split("-")) for dia in lista for rato in ratos}
    return tramos


def medir_un_horario(caso: dict, interpretar=None) -> Resultado:
    borrador = (interpretar or turnera_texto.interpretar)(caso["texto"])
    salio = {profesional.nombre or "": {(t.dia, t.desde, t.hasta) for t in profesional.horario}
             for profesional in borrador.profesionales}
    salio = {quien: tramos for quien, tramos in salio.items() if tramos}
    pregunto = bool(borrador.preguntas or borrador.sin_entender)
    entendido = {"horario": {quien: sorted(tramos) for quien, tramos in salio.items()},
                 "grilla": borrador.grilla_minutos, "pregunto": pregunto}
    if caso["preguntar"]:
        bien = not salio and pregunto
    else:
        bien = salio == {quien: _tramos(escrito) for quien, escrito in caso["horario"].items()}
        if caso["preguntar_grilla"]:
            bien = bien and bool(borrador.preguntas)
        elif caso["grilla"] is not None:
            bien = bien and borrador.grilla_minutos == caso["grilla"]
    return Resultado(caso, "acierto" if bien else "equivocado" if salio else "vacio", entendido, bool(salio))


def medir_horarios(casos: list[dict], interpretar=None) -> list[Resultado]:
    return [medir_un_horario(caso, interpretar) for caso in casos]
