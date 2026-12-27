"""Ronda del 26/12/2026: fallas del buscador que le llegaban a la persona.

El reloj está quieto el domingo 13/12/2026 a las 20:00 (la fixture «red» de test_buscador.py).
"""

from datetime import date

import pytest

from app.db import sesion
from app.reservas import buscador
from app.reservas.modelos import Servicio

from .ayudas import JUE, JUEVES, LUN, LUNES, MAR, MARTES, MIE, MIERCOLES, VIE, VIERNES
from .test_buscador import buscar, consultorio, red  # noqa: F401  («red» es una fixture)

TODA_LA_SEMANA = (LUN, MAR, MIE, JUE, VIE)


def _dias_ofrecidos(que):
    """En qué días de la semana del 14/12 hay turnos para ese texto: un consultorio por día, así salen todos.

    «A partir del miércoles» también trae el lunes siguiente: acá se mira solo esa semana."""
    with sesion() as s:
        for dia in TODA_LA_SEMANA:
            consultorio(s, f"Abre el {dia}", horario=((dia, "9:00", "20:00"),))
        s.commit()
    r = buscador.buscar_turnos(que, limite=10)
    return sorted({h.inicio.date() for o in r.opciones for h in o.horarios if h.inicio.date() <= VIERNES})


# --- 1. Un rango o una excepción de días se lee como «solo esos días» ---


@pytest.mark.parametrize("que, esperados", [
    ("limpieza dental de lunes a viernes", [LUNES, MARTES, MIERCOLES, JUEVES, VIERNES]),
    ("limpieza dental a partir del miércoles", [MIERCOLES, JUEVES, VIERNES]),
    ("limpieza dental cualquier día menos el lunes", [MARTES, MIERCOLES, JUEVES, VIERNES]),
])
def test_un_rango_o_una_excepcion_de_dias_no_es_solo_esos_dias(red, que, esperados):
    assert _dias_ofrecidos(que) == esperados


# --- 2. La hora pegada al día se lee como el número del día ---


@pytest.mark.parametrize("que, dia, hora", [
    ("limpieza dental el lunes 18hs", LUNES, 18),
    ("limpieza dental martes 10 hs", MARTES, 10),
])
def test_la_hora_despues_del_dia_no_es_una_fecha(red, que, dia, hora):
    with sesion() as s:
        consultorio(s, "Toda la semana", horario=((TODA_LA_SEMANA, "9:00", "20:00"),))
        s.commit()
    r = buscador.buscar_turnos(que)
    assert (r.desde, r.hasta) == (dia, dia)
    assert [h.inicio.hour for o in r.opciones for h in o.horarios][:1] == [hora]


# --- 3. El tope de dos servicios por negocio corta antes de mirar si se pueden reservar ---


def _en_ese_orden(s, neg):
    """El orden en que el negocio los cargó, como lo deja el alta (si no, decide el id, que es al azar)."""
    for n, id_ in enumerate(neg.servicios):
        s.get(Servicio, id_).orden = n
    s.commit()


def test_el_tope_de_dos_servicios_no_esconde_el_que_si_se_puede_reservar(red):
    """Los dos primeros piden seña y el negocio no tiene Mercado Pago; el tercero no pide y tiene lugar."""
    with sesion() as s:
        neg = consultorio(s, "Tres limpiezas", servicios=(
            ("Limpieza con ultrasonido", 45, 50000, 5000), ("Limpieza profunda", 45, 45000, 5000),
            ("Limpieza dental", 45, 30000, 0)))
        _en_ese_orden(s, neg)
    r = buscar()
    assert not r.sin_resultados
    assert r.opciones[0].servicio.id == neg.servicios[2]


def test_el_tope_de_dos_servicios_no_esconde_el_que_tiene_lugar(red):
    """Los dos primeros no entran en el rato que atiende ese día; el tercero, de 30 minutos, sí."""
    with sesion() as s:
        neg = consultorio(s, "Atiende una hora", horario=((JUE, "9:00", "10:00"),), servicios=(
            ("Limpieza y blanqueamiento", 90, 50000, 0), ("Limpieza profunda", 90, 45000, 0),
            ("Limpieza dental", 30, 30000, 0)))
        _en_ese_orden(s, neg)
    r = buscar()
    assert [o.servicio.id for o in r.opciones] == [neg.servicios[2]]


def test_a_una_agenda_de_afuera_no_se_le_pregunta_por_mas_servicios_de_los_que_salen(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "Con cuatro", servicios=tuple((f"Limpieza {n}", 45, 30000, 0) for n in range(4)))
        s.commit()
    preguntados, leidos = [], {}
    horarios = buscador._horarios

    def contar(candidato, *cuando):
        preguntados.append(candidato.servicio.nombre)
        if candidato.servicio.id not in leidos:
            leidos[candidato.servicio.id] = horarios(candidato, *cuando)
        return leidos[candidato.servicio.id]

    monkeypatch.setattr(buscador, "_horarios", contar)
    assert len(buscar().opciones) == 2 and len(preguntados) == 4  # la propia: los mira a todos y salen los 2 mejores
    preguntados.clear()
    monkeypatch.setattr(buscador.fuentes, "externa", lambda negocio: True)  # con los horarios que ya se leyeron
    assert len(buscar().opciones) == 2 and len(preguntados) == 2
    # Uno sin vincular no se pregunta y no deja afuera a los otros de su negocio.
    preguntados.clear()
    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", lambda negocio_id: {list(leidos)[2]})
    assert [o.servicio.id for o in buscar().opciones] == [list(leidos)[2]] and len(preguntados) == 1


def test_para_sugerir_otra_fecha_tampoco_se_le_pregunta_de_mas(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "Con seis", servicios=tuple((f"Limpieza {n}", 45, 30000, 0) for n in range(6)))
        s.commit()
    pedidos = []
    horarios = buscador._horarios

    def contar(candidato, desde, hasta, momento):
        pedidos.append(desde)
        with monkeypatch.context() as m:  # los de verdad, sin salir a ninguna agenda de afuera
            m.setattr(buscador.fuentes, "externa", lambda negocio: False)
            return horarios(candidato, desde, hasta, momento)

    monkeypatch.setattr(buscador, "_horarios", contar)
    monkeypatch.setattr(buscador.fuentes, "externa", lambda negocio: True)
    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", lambda negocio_id: Todos())
    r = buscador.buscar_turnos("limpieza dental", desde="2026-12-15", hasta="2026-12-15")  # martes: atiende los lunes
    assert r.sin_resultados and [g.filtro for g in r.sugerencias] == ["fechas"]
    assert len([d for d in pedidos if d.isoformat() == "2026-12-15"]) == 6 and len(pedidos) == 8


class Todos(set):
    def __contains__(self, _):
        return True


def test_un_rango_muy_largo_busca_los_primeros_14_dias_y_avisa(red):
    r = buscador.buscar_turnos("limpieza dental hasta el 5 de enero")
    assert (r.hasta - r.desde).days == 13 and any("hasta 14 días por vez" in aviso for aviso in r.avisos)
    # Con los días en su campo manda el campo: no hay nada que avisar.
    r = buscador.buscar_turnos("limpieza dental hasta el 5 de enero", desde="2026-12-14", hasta="2026-12-15")
    assert not any("por vez" in aviso for aviso in r.avisos)


# --- 4. Con días salteados, la lista de espera que se ofrece es una que se puede usar ---


def test_no_ofrece_lista_de_espera_si_hay_lugar_en_un_dia_del_medio(red, monkeypatch):
    """anotar_espera toma un rango de corrido y no anota si hay algún horario libre adentro."""
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    with sesion() as s:
        consultorio(s, "Abre el miércoles", horario=((MIE, "9:00", "20:00"),))
        s.commit()
    entre_medio = buscador.buscar_turnos("limpieza dental el lunes o el viernes")
    assert entre_medio.sin_resultados and entre_medio.lista_de_espera == []
    sin_lugar = buscador.buscar_turnos("limpieza dental el lunes o el martes")
    assert sin_lugar.sin_resultados and [e.nombre for e in sin_lugar.lista_de_espera] == ["Abre el miércoles"]


def test_no_ofrece_lista_de_espera_si_un_dia_del_medio_no_le_sirve(red, monkeypatch):
    """La lista toma el rango entero: le ofrecería justo el día que dijo que no puede."""
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    with sesion() as s:
        consultorio(s, "Sin horarios", horario=())
        s.commit()
    assert buscador.buscar_turnos("limpieza dental").lista_de_espera
    r = buscador.buscar_turnos("limpieza dental menos el martes")
    assert r.sin_resultados and r.lista_de_espera == []


# --- 5. Lo que la persona dijo que no ---


@pytest.mark.parametrize("que, abre", [("limpieza dental menos los lunes", LUN), ("limpieza dental de lunes a viernes", 5)])
def test_la_sugerencia_de_otra_fecha_respeta_los_dias_que_no_sirven(red, que, abre):
    with sesion() as s:
        consultorio(s, "Un solo día", horario=((abre, "9:00", "20:00"),))
        s.commit()
    r = buscador.buscar_turnos(que)
    assert r.sin_resultados and [g for g in r.sugerencias if g.filtro == "fechas"] == []


def test_un_no_que_no_se_entiende_se_avisa(red):
    with sesion() as s:
        consultorio(s, "Toda la semana", horario=((TODA_LA_SEMANA, "9:00", "20:00"),))
        s.commit()
    r = buscador.buscar_turnos("limpieza dental, no puedo el lunes a la mañana")
    assert r.opciones and buscador.NO_SE_ENTENDIO in r.avisos and r.entendido.sin_filtrar
    r = buscador.buscar_turnos("limpieza dental, no puedo el lunes a la mañana", desde="2026-12-15", franja="tarde")
    assert buscador.NO_SE_ENTENDIO not in r.avisos and not r.entendido.sin_filtrar  # los campos ya lo dicen


def test_si_la_base_no_contesta_por_una_agenda_de_afuera_se_omite_solo_ese_negocio(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "De afuera")
        propio = consultorio(s, "Propio")
        s.commit()
    monkeypatch.setattr(buscador.fuentes, "externa", lambda negocio: negocio.nombre == "De afuera")

    def ocupada(negocio_id):
        raise buscador.reservas.BaseOcupada("ocupada")

    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", ocupada)
    r = buscar()
    assert [o.negocio_id for o in r.opciones] == [propio.id] and [n.nombre for n in r.omitidos] == ["De afuera"]


def test_menos_el_lunes_vale_tambien_con_los_dias_en_su_campo(red):
    with sesion() as s:
        consultorio(s, "Toda la semana", horario=((TODA_LA_SEMANA, "9:00", "20:00"),))
        s.commit()
    r = buscador.buscar_turnos("limpieza dental menos el lunes", desde="2026-12-14", hasta="2026-12-18")
    assert r.opciones and date(2026, 12, 14) not in r.entendido.dias
    assert all(h.inicio.isoformat()[:10] > "2026-12-14" for h in r.opciones[0].horarios)
    # Si el día elegido en el campo es justo ese, gana el campo.
    assert buscador.buscar_turnos("limpieza dental menos el lunes", desde="2026-12-14", hasta="2026-12-14").opciones


def test_no_ofrece_lista_de_espera_si_no_se_entendio_que_no_le_sirve(red, monkeypatch):
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    with sesion() as s:
        consultorio(s, "Sin horarios", horario=())
        s.commit()
    r = buscador.buscar_turnos("limpieza dental menos entre semana")
    assert r.entendido.sin_filtrar and r.sin_resultados and r.lista_de_espera == []


def test_la_exclusion_y_la_lista_de_espera_con_los_dias_en_su_campo(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "Solo lunes", horario=((LUN, "9:00", "20:00"),))
        s.commit()
    r = buscador.buscar_turnos("limpieza dental menos los lunes", desde="2026-12-15", hasta="2026-12-18")
    assert r.sin_resultados and [g for g in r.sugerencias if g.filtro == "fechas"] == []
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    r = buscador.buscar_turnos("limpieza dental, no puedo el lunes a la mañana", desde="2026-12-15", hasta="2026-12-15")
    assert r.lista_de_espera  # el día lo eligió en su campo


def test_si_la_agenda_de_afuera_se_corta_despues_no_se_pierde_lo_que_habia(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "Con tres", servicios=tuple((f"Limpieza {n}", 45, 30000, 0) for n in range(3)))
        s.commit()
    horarios, vistos = buscador._horarios, []

    def se_corta(candidato, *cuando):
        vistos.append(candidato)
        if len(vistos) > 1:
            raise buscador.AgendaCaida("no contesta")
        with monkeypatch.context() as m:
            m.setattr(buscador.fuentes, "externa", lambda negocio: False)
            return horarios(candidato, *cuando)

    monkeypatch.setattr(buscador, "_horarios", se_corta)
    monkeypatch.setattr(buscador.fuentes, "externa", lambda negocio: True)
    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", lambda negocio_id: Todos())
    r = buscar()
    assert len(r.opciones) == 1 and r.omitidos == []


# --- Lo que solo se parece va aparte ---


def test_lo_que_solo_se_parece_va_aparte_y_rotulado(red):
    with sesion() as s:
        consultorio(s, "Las dos", rubro="estetica", servicios=(("Limpieza de cejas", 30, 9000, 0), ("Limpieza facial", 45, 30000, 0)))
        consultorio(s, "Solo cejas", rubro="estetica", servicios=(("Limpieza de cejas", 30, 8000, 0),))
        s.commit()
    r = buscador.buscar_turnos("limpieza facial")
    assert [(o.nombre, o.servicio.nombre, o.cumple_todo) for o in r.opciones] == [("Las dos", "Limpieza facial", True)]
    assert {(o.nombre, o.servicio.nombre) for o in r.parecidos} == {("Las dos", "Limpieza de cejas"), ("Solo cejas", "Limpieza de cejas")}
    assert all(not o.cumple_todo and o.por_que.startswith("Es un parecido") and o.horarios for o in r.parecidos)
    assert buscador.HAY_PARECIDOS in r.avisos and not r.sin_resultados


def test_con_solo_parecidos_no_hay_resultados_ni_sugerencias_de_ellos(red, monkeypatch):
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    with sesion() as s:
        consultorio(s, "Solo cejas", rubro="estetica", servicios=(("Limpieza de cejas", 30, 8000, 0),))
        s.commit()
    r = buscador.buscar_turnos("limpieza facial", precio_maximo=5000)
    assert r.sin_resultados and r.opciones == r.parecidos == r.sugerencias == r.lista_de_espera == []
    r = buscador.buscar_turnos("limpieza facial")
    assert r.sin_resultados and len(r.parecidos) == 1 and r.sugerencias == r.lista_de_espera == []


def test_un_negocio_con_parecidos_no_le_saca_el_lugar_a_uno_con_lo_pedido(red, monkeypatch):
    monkeypatch.setattr(buscador, "TOPE_NEGOCIOS", 1)
    with sesion() as s:
        for n in range(4):
            consultorio(s, f"Cejas {n}", rubro="estetica", servicios=(("Limpieza de cejas", 30, 8000, 0),))
        consultorio(s, "La facial", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0),))
        s.commit()
    assert [o.nombre for o in buscador.buscar_turnos("limpieza facial").opciones] == ["La facial"]


def test_la_hora_del_primer_dia_vale_solo_para_ese_dia(red):
    with sesion() as s:
        consultorio(s, "Toda la semana", horario=((TODA_LA_SEMANA, "9:00", "20:00"),))
        s.commit()
    primero = buscador.buscar_turnos("limpieza dental a partir del lunes a las 18").opciones[0].horarios[0].inicio
    assert (primero.day, primero.hour) == (14, 18)
    with sesion() as s:
        consultorio(s, "Martes temprano", horario=(([1], "9:00", "10:00"),))
        s.commit()
    r = buscador.buscar_turnos("limpieza dental a partir del lunes a las 18")
    assert "Martes temprano" in [o.nombre for o in r.opciones]  # el martes, a cualquier hora


def test_la_hora_del_primer_dia_se_dice_y_vale_con_el_dia_en_su_campo(red):
    with sesion() as s:
        consultorio(s, "Toda la semana", horario=((TODA_LA_SEMANA, "9:00", "20:00"),))
        s.commit()
    que = "limpieza dental a partir del lunes a las 18"
    solo_texto = buscador.buscar_turnos(que)
    assert (solo_texto.entendido.primer_dia_desde, solo_texto.entendido.ultimo_dia_hasta) == ("18:00", None)
    con_campo = buscador.buscar_turnos(que, desde=solo_texto.desde.isoformat())
    assert con_campo.entendido.primer_dia_desde == "18:00" and con_campo.opciones[0].horarios == solo_texto.opciones[0].horarios
    # Otro día en el campo: no se filtra por esa hora, y se avisa. Con la franja elegida aparte, vale la franja.
    otro = buscador.buscar_turnos(que, desde="2026-12-16")
    assert otro.entendido.primer_dia_desde is None and buscador.HORA_SIN_USAR in otro.avisos
    cualquiera = buscador.buscar_turnos(que, franja="cualquiera")
    assert cualquiera.entendido.primer_dia_desde is None and buscador.HORA_SIN_USAR not in cualquiera.avisos


def test_un_parecido_que_no_contesta_no_tapa_lo_pedido(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "De afuera", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0)))
        s.commit()

    def horarios(candidato, desde, hasta, momento):
        if candidato.parecido:
            raise buscador.AgendaCaida("no contesta")
        return []

    monkeypatch.setattr(buscador, "_horarios", horarios)
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    r = buscador.buscar_turnos("limpieza facial")
    assert r.omitidos == [] and [e.servicio for e in r.lista_de_espera] == ["Limpieza facial"]


def test_sin_turnos_por_la_hora_de_un_dia_se_sugiere_sacarla(red):
    with sesion() as s:
        consultorio(s, "Viernes a la tarde", horario=(([4], "15:00", "18:00"),))
        s.commit()
    r = buscador.buscar_turnos("limpieza dental hasta el viernes a las 13")
    assert r.sin_resultados and [(g.filtro, g.probar_con) for g in r.sugerencias][0] == ("franja", {"franja": "cualquiera"})
    assert buscador.buscar_turnos("limpieza dental hasta el viernes a las 13", franja="cualquiera").opciones[0].horarios


def test_lo_que_no_se_uso_va_en_entendido_para_la_pagina(red):
    assert buscador.buscar_turnos("limpieza dental hasta el 5 de febrero").entendido.se_corto
    r = buscador.buscar_turnos("limpieza dental a partir del lunes a las 18", desde="2026-12-16")
    assert r.entendido.hora_sin_usar and not r.entendido.se_corto
