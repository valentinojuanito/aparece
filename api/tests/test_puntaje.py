"""El puntaje tiene que dar lo mismo que la planilla de diagnósticos (casos probados ahí el 28/11/2026)."""

from app.puntaje import calcular, nivel, puntos_posicion


def test_casos_de_la_planilla():
    assert calcular([(True, 3), (False, None), (True, 5)], "correctos")["puntaje"] == 75
    assert calcular([(True, 2), (True, 1), (False, None)], "un_error")["puntaje"] == 70
    assert calcular([(True, 4), (True, 2), (False, None)], "no_lo_conoce")["puntaje"] == 55
    assert calcular([(False, None)] * 3, "correctos")["puntaje"] == 20


def test_posicion():
    assert puntos_posicion(1) == 20
    assert puntos_posicion(3) == 20
    assert puntos_posicion(4) == 10
    assert puntos_posicion(5) == 10
    assert puntos_posicion(6) == 5
    assert puntos_posicion(None) == 5  # nombrado fuera de la lista


def test_niveles():
    assert nivel(30) == "rojo"
    assert nivel(31) == "amarillo"
    assert nivel(60) == "amarillo"
    assert nivel(61) == "verde"


def test_sin_datos_revisados_es_parcial():
    r = calcular([(True, 1)], None)
    assert r["completo"] is False
    assert r["puntaje"] == 80  # 60 de visibilidad + 20 de posición, sin exactitud


def test_sin_respuestas():
    assert calcular([], "correctos")["puntaje"] == 20
