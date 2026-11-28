"""Puntaje Aparecé de 0 a 100. Es la misma cuenta que la planilla de diagnósticos.

- Visibilidad, hasta 60: porcentaje de respuestas base en las que aparece el local, por 0,6.
- Posición, hasta 20: promedio cuando aparece. 20 si sale entre los 3 primeros, 10 en el 4.º o 5.º, 5 después.
- Exactitud, hasta 20: 20 si los datos están bien, 10 si hay un error, 0 si hay varios o no lo conoce.
"""

PUNTOS_DATOS = {"correctos": 20, "un_error": 10, "varios_errores": 0, "no_lo_conoce": 0}


def puntos_posicion(posicion: int | None) -> int:
    if posicion is not None and posicion <= 3:
        return 20
    if posicion is not None and posicion <= 5:
        return 10
    return 5  # aparece más abajo, o se lo nombra fuera de la lista


def nivel(puntaje: int) -> str:
    if puntaje <= 30:
        return "rojo"
    if puntaje <= 60:
        return "amarillo"
    return "verde"


def calcular(base: list[tuple[bool, int | None]], datos: str | None) -> dict:
    """base: (aparece, posición) de cada respuesta base sin error. datos: veredicto de exactitud."""
    total = len(base)
    posiciones = [p for aparece, p in base if aparece]
    apariciones = len(posiciones)
    visibilidad = apariciones / total * 60 if total else 0.0
    posicion = sum(puntos_posicion(p) for p in posiciones) / apariciones if apariciones else 0.0
    exactitud = PUNTOS_DATOS.get(datos or "", 0)
    completo = datos is not None
    total_puntos = round(visibilidad + posicion + exactitud)
    return {
        "respuestas": total,
        "apariciones": apariciones,
        "visibilidad": round(visibilidad, 1),
        "posicion": round(posicion, 1),
        "exactitud": exactitud,
        "completo": completo,
        "puntaje": total_puntos,
        "nivel": nivel(total_puntos),
    }
