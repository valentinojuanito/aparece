"""Elegir los 2 servicios de cada negocio después de mirar los horarios, y mostrar aparte lo que solo se parece.

El reloj está quieto el domingo 13/12/2026 a las 20:00 (la fixture «red» de test_buscador.py).
"""

from datetime import date

import pytest

from app.db import sesion
from app.reservas import buscador, pedido
from app.reservas.agendas.base import AgendaCaida, AgendaSinPermiso
from app.reservas.modelos import Servicio

from .ayudas import JUE
from .test_buscador import DIA, buscar, consultorio, red  # noqa: F401  («red» es una fixture)


# --- Los 2 servicios se eligen después de mirar los horarios ---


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
        neg = consultorio(s, "Con cuatro", servicios=tuple((f"Limpieza {n}", 45, 30000, 0) for n in range(4)))
        s.commit()
    preguntados = []
    horarios = buscador._horarios

    def contar(candidato, *cuando):
        preguntados.append(candidato.servicio.nombre)
        with monkeypatch.context() as m:  # los de verdad, sin salir a ninguna agenda de afuera
            m.setattr(buscador.fuentes, "externa", lambda negocio: False)
            return horarios(candidato, *cuando)

    monkeypatch.setattr(buscador, "_horarios", contar)
    assert len(buscar().opciones) == 2 and len(preguntados) == 2  # con dos que tienen lugar alcanza
    preguntados.clear()
    monkeypatch.setattr(buscador.fuentes, "externa", lambda negocio: True)  # con los horarios de la propia
    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", lambda negocio_id: Todos())
    assert len(buscar().opciones) == 2 and len(preguntados) == 2
    # Uno sin vincular no se pregunta y no deja afuera a los otros de su negocio.
    preguntados.clear()
    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", lambda negocio_id: {neg.servicios[2]})
    assert [o.servicio.id for o in buscar().opciones] == [neg.servicios[2]] and len(preguntados) == 1


class Todos(set):
    def __contains__(self, _):
        return True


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
    assert len([d for d in pedidos if d.isoformat() == "2026-12-15"]) == buscador.SERVICIOS_QUE_SE_MIRAN
    assert len(pedidos) == buscador.SERVICIOS_QUE_SE_MIRAN + 2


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


def test_si_la_agenda_de_afuera_falla_a_mitad_de_camino_no_se_ofrece_nada_de_ese_negocio(red, monkeypatch):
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
    assert r.opciones == [] and [n.nombre for n in r.omitidos] == ["Con tres"]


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


@pytest.mark.parametrize("error, quedan", [(AgendaCaida, ["Limpieza facial"]), (AgendaSinPermiso, [])])
def test_un_parecido_que_no_contesta_no_tapa_lo_pedido_pero_sin_permiso_no_se_ofrece_nada(red, monkeypatch, error, quedan):
    with sesion() as s:
        consultorio(s, "Las dos", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0)))
        consultorio(s, "Solo cejas", rubro="estetica", servicios=(("Limpieza de cejas", 30, 8000, 0),))
        s.commit()
    horarios = buscador._horarios

    def se_corta(candidato, *cuando):
        if candidato.parecido:
            raise error("no contesta")
        return horarios(candidato, *cuando)

    monkeypatch.setattr(buscador, "_horarios", se_corta)
    r = buscador.buscar_turnos("limpieza facial")
    assert [o.servicio.nombre for o in r.opciones] == quedan and r.parecidos == []
    assert [n.nombre for n in r.omitidos] == ([] if quedan else ["Las dos"])


def test_no_dice_que_hay_mas_negocios_si_los_que_faltan_solo_tienen_un_parecido(red, monkeypatch):
    monkeypatch.setattr(buscador, "TOPE_NEGOCIOS", 1)
    with sesion() as s:
        consultorio(s, "La facial", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0),))
        consultorio(s, "Solo cejas", rubro="estetica", servicios=(("Limpieza de cejas", 30, 8000, 0),))
        s.commit()
    assert not buscador.buscar_turnos("limpieza facial").hay_mas


def _con_agenda_de_afuera(monkeypatch, vinculados):
    monkeypatch.setattr(buscador.fuentes, "externa", lambda negocio: True)
    monkeypatch.setattr(buscador.flujo, "servicios_vinculados", lambda negocio_id: set(vinculados))
    monkeypatch.setattr(buscador.flujo, "mirar", lambda *a, **k: buscador.flujo.PROPIA)


def test_los_servicios_sin_vincular_no_gastan_el_tope(red, monkeypatch):
    with sesion() as s:
        neg = consultorio(s, "Ocho", servicios=tuple((f"Limpieza {n}", 30, 1000, 0) for n in range(8)))
        _en_ese_orden(s, neg)
    _con_agenda_de_afuera(monkeypatch, [neg.servicios[6]])
    r = buscar()
    assert [o.servicio.id for o in r.opciones] == [neg.servicios[6]] and r.omitidos == []


def test_si_lo_pedido_no_esta_vinculado_se_avisa_aunque_haya_un_parecido(red, monkeypatch):
    with sesion() as s:
        neg = consultorio(s, "Las dos", rubro="estetica",
                          servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0)))
        _en_ese_orden(s, neg)
    _con_agenda_de_afuera(monkeypatch, [neg.servicios[1]])
    r = buscador.buscar_turnos("limpieza facial")
    assert r.opciones == [] and r.parecidos == [] and [n.nombre for n in r.omitidos] == ["Las dos"]


@pytest.mark.parametrize("minutos, mirados", [(30, buscador.SERVICIOS_POR_NEGOCIO), (700, buscador.SERVICIOS_QUE_SE_MIRAN)])
def test_no_se_miran_los_horarios_de_todos_los_servicios(red, monkeypatch, minutos, mirados):
    """Cada uno son varias consultas a la base: con dos que tengan lugar alcanza, y si no hay lugar, hay un tope."""
    with sesion() as s:
        consultorio(s, "Muchas", servicios=tuple((f"Limpieza {n}", minutos, 1000, 0) for n in range(9)))
        s.commit()
    horarios, vistos = buscador._horarios, []
    monkeypatch.setattr(buscador, "_horarios", lambda c, *cuando: vistos.append(c.servicio.id) or horarios(c, *cuando))
    monkeypatch.setattr(buscador, "_sugerencias", lambda *a: [])
    buscar()
    assert len(vistos) == mirados


def test_lo_pedido_sin_vincular_se_avisa_aunque_haya_otro_que_no_se_puede_reservar(red, monkeypatch):
    with sesion() as s:
        neg = consultorio(s, "Las dos", servicios=(("Limpieza dental", 45, 30000, 0), ("Limpieza profunda", 45, 45000, 5000)))
        _en_ese_orden(s, neg)
    _con_agenda_de_afuera(monkeypatch, [])
    r = buscar()
    assert r.sin_resultados and [n.nombre for n in r.omitidos] == ["Las dos"]


@pytest.mark.parametrize("que, nombre", [
    ("uñas de los pies", "Uñas de los pies"), ("uñas semipermanentes de pies", "Esmaltado de pies"), ("kapping, pies", "Kapping"),
    ("esmaltado + pestañas", "Esmaltado semipermanente"), ("láser axilas, tengo manchas", "Láser axilas"), ("esmaltado/cejas", "Kapping"),
    ("limpieza facial y de cejas", "Limpieza de cejas"), ("manicura y ceja", "Semipermanente cejas"), ("manicura y pie", "Esmaltado de pies"), ("manicura y pedicura", "Esmaltado de pies"),
    ("hacerme las manos y los pies", "Semipermanente pies"), ("hacerme las unas y pestanas", "Uñas esculpidas"),
])
def test_lo_que_la_persona_nombro_nunca_es_un_parecido(red, que, nombre):
    """Por la búsqueda entera: el texto llega a la tabla ya sin comas y con algunas palabras cambiadas."""
    with sesion() as s:
        consultorio(s, "El local", rubro="estetica", servicios=((nombre, 45, 30000, 0),))
        s.commit()
    r = buscador.buscar_turnos(que)
    assert [o.servicio.nombre for o in r.opciones] == [nombre] and r.parecidos == [] and not r.sin_resultados


def test_un_parecido_que_no_contesta_no_cambia_nada_de_lo_pedido(red, monkeypatch):
    """Ni la sugerencia ni la lista de espera. La agenda que falla queda frenada unos segundos: por eso los parecidos se
    miran al final."""
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    frenada = []
    with sesion() as s:
        neg = consultorio(s, "Las dos", rubro="estetica",
                          servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0)))
        _en_ese_orden(s, neg)

    def se_corta(candidato, *cuando):
        if candidato.parecido or frenada:
            frenada.append(candidato)
            raise AgendaCaida("no contesta")
        return [] if cuando[1].isoformat() == "2026-12-15" else horarios(candidato, *cuando)

    horarios = buscador._horarios
    monkeypatch.setattr(buscador, "_horarios", se_corta)
    r = buscador.buscar_turnos("limpieza facial", desde="2026-12-15", hasta="2026-12-15")
    assert r.sin_resultados and frenada and r.omitidos == r.parecidos == []
    assert [g.filtro for g in r.sugerencias] == ["fechas"] and [n.nombre for n in r.lista_de_espera] == ["Las dos"]


@pytest.mark.parametrize("nombre", ["Arreglo de manos", "Manos en gel"])
def test_un_nombre_que_no_esta_en_ninguna_lista_sigue_siendo_lo_pedido(red, monkeypatch, nombre):
    """Con lugar es una opción; sin lugar esos días, se sugiere otro día y la lista de espera, como siempre."""
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    with sesion() as s:
        consultorio(s, "Manos", rubro="estetica", horario=((JUE, "9:00", "18:00"),), servicios=((nombre, 45, 30000, 0),))
        s.commit()
    r = buscador.buscar_turnos("hacerme las manos")
    assert [o.servicio.nombre for o in r.opciones] == [nombre] and r.parecidos == [] and not r.sin_resultados
    r = buscador.buscar_turnos("hacerme las manos", desde="2026-12-15", hasta="2026-12-15")  # martes
    assert r.sin_resultados and [g.filtro for g in r.sugerencias] == ["fechas"] and [n.nombre for n in r.lista_de_espera] == ["Manos"]


def test_un_parecido_que_no_contesta_no_tapa_a_otro_ni_omite_al_negocio(red, monkeypatch):
    with sesion() as s:
        neg = consultorio(s, "Las tres", rubro="estetica", servicios=(
            ("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0), ("Limpieza de espalda", 30, 9000, 0)))
        _en_ese_orden(s, neg)
    horarios = buscador._horarios

    def se_corta(candidato, *cuando):
        if candidato.servicio.nombre == "Limpieza de espalda":
            raise AgendaCaida("no contesta")
        return horarios(candidato, *cuando) if candidato.parecido else []

    monkeypatch.setattr(buscador, "_horarios", se_corta)
    r = buscador.buscar_turnos("limpieza facial")
    assert [o.servicio.nombre for o in r.parecidos] == ["Limpieza de cejas"] and r.opciones == r.omitidos == []


@pytest.mark.parametrize("que, aparte", [
    ("uñas esculpidas", False), ("uñas", False), ("hacerme las uñas", False), ("hacerme las uñas de los pies", False),
    ("manicura", True), ("manicura de uñas", True), ("uñas de las manos", True)])
def test_quien_pide_unas_sin_decir_cuales_ve_tambien_las_de_los_pies(red, que, aparte):
    with sesion() as s:
        consultorio(s, "Uno", rubro="estetica", servicios=(("Uñas de los pies", 45, 9000, 0),))
        s.commit()
    r = buscador.buscar_turnos(que, **DIA)
    assert (bool(r.opciones), bool(r.parecidos)) == (not aparte, aparte)


def test_se_sugiere_otro_dia_aunque_la_agenda_no_conteste_por_un_servicio(red, monkeypatch):
    with sesion() as s:
        neg = consultorio(s, "Uno", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cutis", 45, 9000, 0)))
        _en_ese_orden(s, neg)
    horarios = buscador._horarios

    def se_corta(candidato, desde, hasta, momento):
        if desde == hasta:
            return []
        if candidato.servicio.nombre == "Limpieza de cutis":
            raise AgendaCaida("no contesta")
        return horarios(candidato, desde, hasta, momento)

    monkeypatch.setattr(buscador, "_horarios", se_corta)
    r = buscador.buscar_turnos("limpieza facial", **DIA)
    assert [s.filtro for s in r.sugerencias] == ["fechas"]


def test_si_al_mirar_un_parecido_se_pierde_el_permiso_no_queda_nada_de_ese_negocio(red, monkeypatch):
    monkeypatch.setattr(buscador.catalogo, "lista_de_espera", lambda negocio: True)
    with sesion() as s:
        consultorio(s, "Las dos", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0)))
        s.commit()

    def se_corta(candidato, *cuando):
        if candidato.parecido:
            raise AgendaSinPermiso("sin permiso")
        return []

    monkeypatch.setattr(buscador, "_horarios", se_corta)
    r = buscador.buscar_turnos("limpieza facial")
    assert [n.nombre for n in r.omitidos] == ["Las dos"]
    assert r.opciones == r.parecidos == r.sugerencias == r.lista_de_espera == []


def test_el_que_pide_una_sena_que_no_se_puede_cobrar_se_muestra_aunque_los_otros_no_tengan_lugar(red):
    with sesion() as s:
        consultorio(s, "Cinco", servicios=(("Limpieza con seña", 30, 9000, 3000), *((f"Limpieza {n}", 700, 1000, 0) for n in range(5))))
        s.commit()
    r = buscar()
    assert [(o.servicio.nombre, o.se_puede_reservar) for o in r.opciones] == [("Limpieza con seña", False)]


def test_si_la_base_esta_ocupada_al_mirar_un_parecido_no_se_pierde_lo_pedido(red, monkeypatch):
    with sesion() as s:
        consultorio(s, "Las dos", rubro="estetica", servicios=(("Limpieza facial", 45, 30000, 0), ("Limpieza de cejas", 30, 9000, 0)))
        s.commit()
    horarios = buscador._horarios

    def ocupada(candidato, *cuando):
        if candidato.parecido:
            raise buscador.reservas.BaseOcupada("ocupada")
        return horarios(candidato, *cuando)

    monkeypatch.setattr(buscador, "_horarios", ocupada)
    r = buscador.buscar_turnos("limpieza facial")
    assert [o.servicio.nombre for o in r.opciones] == ["Limpieza facial"] and r.parecidos == r.omitidos == []


def test_los_parecidos_sin_vincular_tampoco_gastan_el_tope(red, monkeypatch):
    with sesion() as s:
        neg = consultorio(s, "Seis", rubro="estetica", servicios=tuple((f"Limpieza de cejas {n}", 30, 1000, 0) for n in range(6)))
        _en_ese_orden(s, neg)
    _con_agenda_de_afuera(monkeypatch, [neg.servicios[5]])
    r = buscador.buscar_turnos("limpieza facial")
    assert [o.servicio.id for o in r.parecidos] == [neg.servicios[5]] and r.opciones == r.omitidos == []


def test_el_que_perdio_el_permiso_tampoco_sale_en_las_sugerencias(red, monkeypatch):
    """Aunque los horarios de su otro servicio sigan en la caché."""
    with sesion() as s:
        consultorio(s, "Las tres", rubro="estetica", servicios=(("Limpieza facial", 45, 3000, 0), ("Limpieza facial premium", 45, 90000, 0),
                                                                ("Limpieza de cejas", 30, 3000, 0)))
        s.commit()
    horarios = buscador._horarios

    def mirar(candidato, *cuando):
        if candidato.parecido:
            raise AgendaSinPermiso("sin permiso")
        return horarios(candidato, *cuando) if "premium" in candidato.servicio.nombre else []

    monkeypatch.setattr(buscador, "_horarios", mirar)
    r = buscador.buscar_turnos("limpieza facial", precio_maximo=5000)
    assert [n.nombre for n in r.omitidos] == ["Las tres"] and r.sugerencias == r.opciones == r.parecidos == []


@pytest.mark.parametrize("que", ["las uñas", "las unas", "mis unas", "hacerme las unas", "pintarme las unas", "unas esculpidas",
                                 "unas semipermanentes", "unas de gel", "arreglarme las unas el jueves"])
def test_unas_sin_enie_es_lo_mismo_que_con_enie(red, que):
    with sesion() as s:
        consultorio(s, "Manos", rubro="estetica", servicios=(("Kapping", 45, 3000, 0),))
        consultorio(s, "Cejas", rubro="estetica", servicios=(("Semipermanente cejas", 45, 3000, 0),))
        s.commit()
    r = buscador.buscar_turnos(que)
    assert ({o.servicio.nombre for o in r.opciones}, {o.servicio.nombre for o in r.parecidos}) == ({"Kapping"}, {"Semipermanente cejas"})


def test_unas_que_es_el_articulo_no_es_un_servicio():
    for que in ("limpieza facial, tengo unas manchas", "limpieza dental, unas 2 horas", "corte a las unas 5"):
        assert not pedido.leer(que, date(2026, 12, 14)).dijo_unas
