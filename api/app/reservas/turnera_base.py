"""Las turneras de base: un punto de partida por rubro para no arrancar el alta con la hoja en blanco.

Son de ejemplo y se dice: días, franjas con corte al mediodía y servicios típicos con su duración. Sin precios ni señas:
eso lo dice cada negocio. Nada de esto se guarda solo: el alta lo carga en el formulario para corregir, y el negocio nace
con la turnera «de ejemplo» (borrador) hasta que el dueño la confirme y Aparecé la apruebe (turnera.py).

Es una lista fija, escrita a mano: no sale de ningún sitio ni de datos de ningún negocio.
"""

from pydantic import BaseModel, Field

from .turnera import Tramo, _hhmm

AVISO = ("Es una turnera de ejemplo para arrancar: corregí los días, los horarios y los servicios con lo que diga el "
         "negocio. Los precios y las señas van vacíos a propósito.")
_LUN_A_VIE, _SAB = range(5), (5,)

# rubro → (cada cuántos minutos, [(días, desde, hasta)], [(servicio, minutos)])
_BASES = {
    "odontologia": (30, [(_LUN_A_VIE, 540, 780), (_LUN_A_VIE, 900, 1140), (_SAB, 540, 780)],
                    [("Consulta", 30), ("Limpieza dental", 45), ("Urgencia", 30), ("Control de ortodoncia", 30),
                     ("Blanqueamiento", 60)]),
    "estetica": (30, [(_LUN_A_VIE, 600, 780), (_LUN_A_VIE, 900, 1200), (_SAB, 600, 840)],
                 [("Limpieza facial", 60), ("Depilación definitiva (zona chica)", 30), ("Perfilado de cejas", 30),
                  ("Masaje descontracturante", 60), ("Manicura semipermanente", 60)]),
    "peluqueria": (30, [(range(1, 6), 540, 780), (range(1, 6), 900, 1200)],
                   [("Corte", 30), ("Corte y barba", 45), ("Brushing", 30), ("Color", 90), ("Mechas", 120)]),
    "kinesiologia": (15, [(_LUN_A_VIE, 480, 720), (_LUN_A_VIE, 840, 1200)],
                     [("Sesión de kinesiología", 45), ("Evaluación inicial", 60), ("Rehabilitación deportiva", 45),
                      ("Drenaje linfático", 60)]),
}


class ServicioDeBase(BaseModel):
    nombre: str
    duracion_minutos: int
    precio: None = Field(None, description="Siempre vacío: lo dice el negocio.")
    sena: int = Field(0, description="Siempre 0: la define el negocio.")


class TurneraDeBase(BaseModel):
    rubro: str
    de_ejemplo: bool = True
    grilla_minutos: int
    horario: list[Tramo]
    servicios: list[ServicioDeBase]
    aviso: str = AVISO


class TurnerasDeBase(BaseModel):
    turneras: list[TurneraDeBase]


def de_base() -> TurnerasDeBase:
    """Las turneras de ejemplo de cada rubro que tiene una."""
    return TurnerasDeBase(turneras=[
        TurneraDeBase(rubro=rubro, grilla_minutos=grilla,
                      horario=[Tramo(dia=dia, desde=_hhmm(desde), hasta=_hhmm(hasta))
                               for dia in range(7) for dias, desde, hasta in franjas if dia in dias],
                      servicios=[ServicioDeBase(nombre=nombre, duracion_minutos=minutos) for nombre, minutos in servicios])
        for rubro, (grilla, franjas, servicios) in _BASES.items()])
