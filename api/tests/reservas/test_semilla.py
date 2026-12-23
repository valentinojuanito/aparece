"""El negocio de prueba «Consultorio Demo»: lo que crea la semilla y los horarios que da."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import semilla
from app.reservas.disponibilidad import horarios_libres
from app.reservas.modelos import (
    ZONA_HORARIA, Bloque, Bloqueo, Negocio, Politica, Pregunta, Recurso, Regla, Reserva, Servicio,
)

from . import ayudas as A
from .ayudas import AHORA, LUNES, MIERCOLES, SABADO, horas

pytestmark = pytest.mark.usefixtures("base")
DOMINGO = SABADO + timedelta(days=1)
NAVIDAD = date(2026, 12, 25)


def test_crea_el_consultorio_demo():
    with sesion() as s:
        negocio = semilla.sembrar(s)
        s.commit()

        assert (negocio.id, negocio.nombre, negocio.rubro, negocio.zona) == \
            ("consultorio-demo", "Consultorio Demo", "odontologia", "CABA")
        assert negocio.demo is True  # lo simulado se dice
        profesionales = s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id).order_by(Recurso.orden)).all()
        assert [(p.id, p.nombre, p.tipo) for p in profesionales] == [
            ("demo-dra-ana", "Dra. Ana Demo", "profesional"), ("demo-dr-luis", "Dr. Luis Demo", "profesional")]
        servicios = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio.id).order_by(Servicio.orden)).all()
        assert [(x.id, x.nombre, x.duracion_minutos, x.sena, x.precio) for x in servicios] == [
            ("demo-consulta", "Consulta", 30, 5000, 25000),
            ("demo-limpieza", "Limpieza", 45, 0, 35000),
            ("demo-blanqueamiento", "Blanqueamiento", 60, 0, 120000),
        ]
        # Lunes a viernes de 9 a 18 y sábados de 9 a 13, para cada profesional.
        for p in profesionales:
            reglas = s.scalars(select(Regla).where(Regla.recurso_id == p.id).order_by(Regla.dia)).all()
            assert [(r.dia, r.desde, r.hasta) for r in reglas] == [(d, 540, 1080) for d in range(5)] + [(5, 540, 780)]


def test_sembrar_dos_veces_no_duplica():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        semilla.sembrar(s)
        s.commit()
        cuenta = {m.__tablename__: s.scalar(select(func.count()).select_from(m))
                  for m in (Negocio, Recurso, Servicio, Regla)}
    # El Consultorio Demo (2 profesionales, 3 servicios, 12 reglas), la Estética Demo (2, 3 y 10) y, desde el buscador
    # entre negocios, Dental Palermo Demo (1, 3 y 5) y Sonrisas Belgrano Demo (1, 2 y 6).
    assert cuenta == {"res_negocios": 4, "res_recursos": 6, "res_servicios": 11, "res_reglas": 33}


def test_los_demos_tienen_donde_quedan_y_a_uno_de_antes_solo_se_le_completa_si_le_falta():
    """El buscador entre negocios filtra por zona: los demos creados antes no tenían localidad ni barrio."""
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        assert {n.id: (n.localidad, n.barrio) for n in s.scalars(select(Negocio))} == {
            "consultorio-demo": ("caba", "palermo"), "estetica-demo": ("la-plata", "centro"),
            "dental-demo": ("caba", "palermo"), "sonrisas-demo": ("caba", "belgrano")}
        assert all(n.demo and n.lat is not None and round(n.lat, 3) == n.lat for n in s.scalars(select(Negocio)))
        # Uno de antes, sin lugar: se completa. Y otro al que se lo cambiaron desde el panel: queda como está.
        viejo, cambiado = s.get(Negocio, "consultorio-demo"), s.get(Negocio, "estetica-demo")
        viejo.localidad = viejo.barrio = viejo.lat = viejo.lng = None
        cambiado.barrio, cambiado.lat = "tolosa", -34.9
        precios = {sv.id: sv.precio for sv in s.scalars(select(Servicio))}
        s.commit()
        semilla.sembrar(s)
        s.commit()
        assert (viejo.localidad, viejo.barrio, viejo.lat, viejo.lng) == ("caba", "palermo", -34.58, -58.425)
        assert (cambiado.barrio, cambiado.lat) == ("tolosa", -34.9)
        assert {sv.id: sv.precio for sv in s.scalars(select(Servicio))} == precios  # nada más se toca
    assert set(semilla.SIEMPRE_SIMULADA) == {"estetica-demo", "dental-demo", "sonrisas-demo"}


def test_horarios_del_consultorio_demo():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        ids = ("demo-consulta", "demo-limpieza", "demo-blanqueamiento")
        consulta, limpieza, blanqueamiento = (s.get(Servicio, i) for i in ids)
        ana = s.get(Recurso, "demo-dra-ana")

        semana = horarios_libres(s, consulta, LUNES, DOMINGO, ahora=AHORA)
        de_ana = horas(horarios_libres(s, consulta, MIERCOLES, MIERCOLES, ahora=AHORA), ana)
        sabado = horas(horarios_libres(s, consulta, SABADO, SABADO, ahora=AHORA), ana)
        domingo = horarios_libres(s, consulta, DOMINGO, DOMINGO, ahora=AHORA)
        limpieza_sabado = horas(horarios_libres(s, limpieza, SABADO, SABADO, ahora=AHORA), ana)
        blanqueamiento_lunes = horas(horarios_libres(s, blanqueamiento, LUNES, LUNES, ahora=AHORA), ana)

    assert de_ana[0] == "09:00" and de_ana[-1] == "17:30" and len(de_ana) == 18
    assert sabado[0] == "09:00" and sabado[-1] == "12:30" and len(sabado) == 8
    assert domingo == []
    assert len(semana) == 2 * (5 * 18 + 8)  # dos profesionales
    assert limpieza_sabado[-1] == "12:00"  # 45 minutos: el de las 12:30 no entra
    assert blanqueamiento_lunes[-1] == "17:00"  # 60 minutos: termina justo a las 18


# --- Día 7: la Estética Demo ---


def test_crea_la_estetica_demo():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        negocio = s.get(Negocio, "estetica-demo")
        assert (negocio.nombre, negocio.rubro, negocio.zona, negocio.demo) == (
            "Estética Demo", "estetica", "La Plata", True)
        assert negocio.direccion is None and negocio.telefono is None and negocio.email is None  # nada inventado
        profesionales = s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id).order_by(Recurso.orden)).all()
        assert [(p.id, p.nombre) for p in profesionales] == [
            ("estetica-sofia", "Sofía Demo"), ("estetica-marta", "Marta Demo")]
        servicios = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio.id).order_by(Servicio.orden)).all()
        assert [(x.id, x.nombre, x.duracion_minutos, x.sena, x.precio, x.descripcion) for x in servicios] == [
            ("estetica-limpieza-facial", "Limpieza facial", 60, 0, 35000, None),
            ("estetica-cejas", "Perfilado de cejas", 30, 0, 18000, None),
            ("estetica-depilacion", "Depilación láser", 45, 5000, 40000, None),
        ]
        # Martes a viernes de 10 a 19 y sábados de 9 a 14, cada una.
        for p in profesionales:
            reglas = s.scalars(select(Regla).where(Regla.recurso_id == p.id).order_by(Regla.dia)).all()
            assert [(r.dia, r.desde, r.hasta) for r in reglas] == [(d, 600, 1140) for d in range(1, 5)] + [(5, 540, 840)]


def test_la_estetica_atiende_los_sabados_y_no_los_lunes():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        facial = s.get(Servicio, "estetica-limpieza-facial")
        sofia = s.get(Recurso, "estetica-sofia")
        sabado = horas(horarios_libres(s, facial, SABADO, SABADO, ahora=AHORA), sofia)
        assert sabado[0] == "09:00" and sabado[-1] == "13:00"  # 60 minutos: termina a las 14
        assert horarios_libres(s, facial, LUNES, LUNES, ahora=AHORA) == []


def test_sembrar_mira_cada_negocio_por_id_y_no_pisa_lo_cargado():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        s.get(Negocio, "consultorio-demo").nombre = "Consultorio Demo (editado a mano)"
        s.get(Servicio, "estetica-cejas").activo = False
        s.delete(s.get(Regla, s.scalar(select(Regla.id).where(Regla.recurso_id == "estetica-marta").limit(1))))
        s.commit()
        semilla.sembrar(s)
        s.commit()
        assert s.get(Negocio, "consultorio-demo").nombre == "Consultorio Demo (editado a mano)"
        assert s.get(Servicio, "estetica-cejas").activo is False
        assert s.scalar(select(func.count()).select_from(Regla).where(Regla.recurso_id == "estetica-marta")) == 4


def test_una_base_que_ya_tenia_el_consultorio_suma_la_estetica():
    """Como Render: la base tiene el Consultorio Demo del día 1 y se vuelve a correr la semilla."""
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        for modelo in (Politica, Pregunta, Regla, Servicio, Recurso):
            for fila in s.scalars(select(modelo)).all():
                negocio_de = fila.negocio_id if hasattr(fila, "negocio_id") else s.get(Recurso, fila.recurso_id).negocio_id
                if negocio_de == "estetica-demo":
                    s.delete(fila)
            s.flush()
        s.delete(s.get(Negocio, "estetica-demo"))
        s.commit()
        semilla.sembrar(s)
        s.commit()
        assert s.get(Negocio, "estetica-demo") is not None
        assert s.scalar(select(func.count()).select_from(Servicio).where(Servicio.negocio_id == "estetica-demo")) == 3


# --- Los demos completos (23/12/2026): política, precios, coberturas y preguntas ---


def test_los_cuatro_demos_se_ven_como_negocios_de_verdad(monkeypatch):
    """Lo que ve el dueño en la demo: lo que devuelven ver_negocio y ver_servicios."""
    from app.reservas import catalogo, disponibilidad, ficha

    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    horas_aviso = {}
    for demo in semilla.DEMOS:
        f = ficha.ver_negocio(demo.id)
        assert f.politica.cargada and f.politica.version == 1 and f.politica.sena_descuenta
        horas_aviso[demo.id] = f.politica.horas_aviso
        assert "Particular" in f.coberturas and 3 <= len(f.coberturas) <= 4
        assert len(f.texto_del_negocio.preguntas_frecuentes) == 3
        assert f.localidad and f.barrio
        assert f.negocio.direccion is None and f.negocio.telefono is None  # nada que pueda ser de alguien real
        servicios = catalogo.ver_servicios(demo.id)
        assert servicios.politica.cargada
        for sv in servicios.servicios:
            assert sv.precio and sv.precio >= 10000 and sv.sena < sv.precio and sv.sena != 500, sv.nombre
    assert horas_aviso == {"consultorio-demo": 24, "estetica-demo": 48, "dental-demo": 24, "sonrisas-demo": 48}
    consultorio = ficha.ver_negocio(semilla.NEGOCIO_ID).politica
    assert consultorio.tolerancia_minutos == 10 and "24 horas" in consultorio.texto


def _como_render_el_23(s):
    """La base como estaba en Render: los demos de antes sin precios, política, coberturas ni preguntas, y la seña de la
    Consulta en $500 (de cuando se grabó el pago real)."""
    semilla.sembrar(s)
    s.flush()
    for fila in [*s.scalars(select(Pregunta)), *s.scalars(select(Politica).where(
            Politica.negocio_id.in_([semilla.NEGOCIO_ID, semilla.ESTETICA_ID])))]:
        s.delete(fila)
    for n in s.scalars(select(Negocio)):
        n.coberturas = ""
    for sv in s.scalars(select(Servicio).where(Servicio.negocio_id.in_([semilla.NEGOCIO_ID, semilla.ESTETICA_ID]))):
        sv.precio = None
    s.get(Servicio, "demo-consulta").sena = 500
    s.commit()


def _foto(s) -> dict:
    """Todas las filas de los datos de los negocios, para comparar antes y después."""
    s.expire_all()
    return {f"{m.__tablename__}/{fila.id}": {c.name: getattr(fila, c.name) for c in m.__table__.columns}
            for m in (Negocio, Recurso, Servicio, Regla, Politica, Pregunta) for fila in s.scalars(select(m))}


def test_sembrar_completa_los_demos_de_render_y_la_segunda_vez_no_cambia_nada():
    from app.reservas import politica

    with sesion() as s:
        _como_render_el_23(s)
        assert not politica.de(s, semilla.NEGOCIO_ID).cargada
        semilla.sembrar(s)
        s.commit()
        assert (s.get(Servicio, "demo-consulta").sena, s.get(Servicio, "demo-consulta").precio) == (5000, 25000)
        assert politica.de(s, semilla.NEGOCIO_ID).horas_aviso == 24 and politica.de(s, semilla.ESTETICA_ID).horas_aviso == 48
        assert s.scalar(select(func.count()).select_from(Servicio).where(Servicio.sena == 500)) == 0
        una_vez = _foto(s)
        semilla.sembrar(s)
        s.commit()
        assert _foto(s) == una_vez


def test_sembrar_no_pisa_lo_que_se_cargo_a_mano_en_un_demo():
    from app.reservas import ficha, politica

    with sesion() as s:
        semilla.sembrar(s)
        politica.guardar(s, semilla.DENTAL_ID, politica.DatosDePolitica(horas_aviso=12, sena_descuenta=False,
                                                                        tolerancia_minutos=None), AHORA)
        s.commit()
    ficha.guardar(semilla.ESTETICA_ID, {"localidad": "la-plata", "barrio": "tolosa", "coberturas": ["ioma"],
                                        "politica": {"horas_aviso": 72, "sena_descuenta": True, "tolerancia_minutos": 5},
                                        "preguntas": [{"pregunta": "¿Hay wifi?", "respuesta": "Sí."}]}, ahora=AHORA)
    with sesion() as s:
        s.get(Servicio, "demo-limpieza").precio, s.get(Servicio, "demo-consulta").sena = 41000, 6000
        s.commit()
        antes = _foto(s)
        semilla.sembrar(s)
        s.commit()
        assert _foto(s) == antes
        assert politica.de(s, semilla.DENTAL_ID).version == 2


def test_sembrar_no_toca_a_un_negocio_real_aunque_le_falte_todo():
    """Uno real al lado, sin precios ni política y con una seña de $500; y uno real que se quedó con el id de un demo."""
    with sesion() as s:
        for id_ in ("negocio-real", semilla.SONRISAS_ID):
            n = A.negocio(s, "Negocio real", id=id_)
            A.recurso(s, n, id=f"{id_}-rec")
            A.servicio(s, n, id=f"{id_}-sv" if id_ == "negocio-real" else "sonrisas-consulta", sena=500)
        s.commit()
        antes = _foto(s)
        semilla.sembrar(s)
        s.commit()
        semilla.ocupar_demos(ahora=AHORA)
        despues = _foto(s)
        assert {clave: despues[clave] for clave in antes} == antes
        de_reales = select(func.count()).select_from(Bloqueo).where(
            Bloqueo.negocio_id.in_(["negocio-real", semilla.SONRISAS_ID]))
        assert s.scalar(de_reales) == 0
        assert not [c for c, fila in despues.items() if c not in antes and fila.get("negocio_id") in
                    ("negocio-real", semilla.SONRISAS_ID)]


def test_mientras_se_graba_un_pago_real_la_sena_de_500_no_se_sube(monkeypatch):
    """Con RESERVAS_DEMO_COBRA=1 (demo.md, «Antes: grabar el pago real») la seña se bajó a propósito: subirla en una
    publicación cobraría $5.000 de verdad."""
    with sesion() as s:
        _como_render_el_23(s)
        monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
        semilla.sembrar(s)
        s.commit()
        assert s.get(Servicio, "demo-consulta").sena == 500
        monkeypatch.delenv("RESERVAS_DEMO_COBRA")
        semilla.sembrar(s)
        assert s.get(Servicio, "demo-consulta").sena == 5000


# --- Los turnos ya tomados de los demos ---


def _tomados(s) -> dict:
    """(negocio, día) → [(id, inicio, fin)] de los bloqueos."""
    s.expire_all()
    por_dia: dict = {}
    for b in s.scalars(select(Bloqueo).order_by(Bloqueo.inicio)):
        por_dia.setdefault((b.negocio_id, b.inicio.astimezone(ZONA_HORARIA).date()), []).append((b.id, b.inicio, b.fin))
    return por_dia


def test_cada_demo_tiene_dos_o_tres_turnos_tomados_por_dia_y_quedan_libres():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        semilla.ocupar_demos(ahora=AHORA)
        tomados = _tomados(s)
        for demo in semilla.DEMOS:
            for n in range(1, semilla.DIAS_OCUPADOS):
                dia = AHORA.date() + timedelta(days=n)
                reglas = s.scalars(select(Regla.id).where(Regla.recurso_id == demo.profesionales[0][0],
                                                          Regla.dia == dia.weekday())).all()
                cerrado = not reglas or dia == NAVIDAD
                cuantos = len(tomados.get((demo.id, dia), []))
                assert cuantos == 0 if cerrado else cuantos in (2, 3), (demo.id, dia, cuantos)
                if not cerrado:
                    assert horarios_libres(s, s.get(Servicio, demo.servicios[0][0]), dia, dia, ahora=AHORA)
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0  # son del dueño: ninguna persona


def test_los_turnos_tomados_no_se_duplican_y_cada_dia_suma_el_que_sigue():
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        semilla.ocupar_demos(ahora=AHORA)
        antes = _tomados(s)
        assert semilla.ocupar_demos(ahora=AHORA) == 0 and _tomados(s) == antes
        assert semilla.ocupar_demos(ahora=AHORA + timedelta(days=1)) > 0
        despues = _tomados(s)
        assert {k: despues[k] for k in antes} == antes
        assert {dia for _, dia in set(despues) - set(antes)} == {AHORA.date() + timedelta(days=semilla.DIAS_OCUPADOS)}


def test_los_turnos_tomados_no_pisan_una_reserva_ni_vuelven_si_alguien_libera_uno():
    from app.reservas import bloqueos

    with sesion() as s:
        semilla.sembrar(s)
        sv, ana = s.get(Servicio, "dental-consulta"), s.get(Recurso, "dental-dra-lucia")
        reserva = A.reservar(s, sv, ana, A.bsas(MIERCOLES, "11:00"), ahora=AHORA)
        s.commit()
        semilla.ocupar_demos(ahora=AHORA)
        assert s.scalar(select(func.count()).select_from(Bloque).where(Bloque.reserva_id == reserva.id)) == 6
        del_dia = _tomados(s)[(semilla.DENTAL_ID, MIERCOLES)]
        bloqueos.liberar(del_dia[0][0], negocio_id=semilla.DENTAL_ID)
        assert semilla.ocupar_demos(ahora=AHORA) == 0
        assert len(_tomados(s)[(semilla.DENTAL_ID, MIERCOLES)]) == len(del_dia) - 1


def test_los_turnos_tomados_no_se_llevan_los_ultimos_horarios_de_hoy():
    """Publicado un miércoles a las 15:30: a los demos les queda poco lugar hoy, y ese lugar es para quien reserva."""
    tarde = A.bsas(MIERCOLES, "15:30")
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        consulta = s.get(Servicio, "demo-consulta")
        antes = horarios_libres(s, consulta, MIERCOLES, MIERCOLES, ahora=tarde)
        assert 0 < len(antes) < semilla.MINIMO_LIBRES
        semilla.ocupar_demos(ahora=tarde)
        assert horarios_libres(s, consulta, MIERCOLES, MIERCOLES, ahora=tarde) == antes
        assert (semilla.NEGOCIO_ID, MIERCOLES + timedelta(days=1)) in _tomados(s)


def test_volver_a_correrla_mira_los_horarios_una_sola_vez_por_demo(monkeypatch):
    """Corre en cada arranque, antes de que la API atienda: los domingos y feriados no se recalculan de a uno."""
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    semilla.ocupar_demos(ahora=AHORA)
    miradas, motor = [], semilla.disponibilidad.horarios_libres
    monkeypatch.setattr(semilla.disponibilidad, "horarios_libres", lambda *a, **k: miradas.append(a) or motor(*a, **k))
    assert semilla.ocupar_demos(ahora=AHORA) == 0
    assert len(miradas) <= len(semilla.DEMOS)


def test_sembrar_toma_la_fila_de_cada_demo_antes_de_completarlo():
    """Como el panel (ficha.guardar): si no, las dos escriben la versión 1 de la política y la API no arranca."""
    from sqlalchemy import event
    from sqlalchemy.dialects import postgresql

    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        pedidas = []
        event.listen(s, "do_orm_execute", lambda e: pedidas.append(
            str(e.statement.compile(dialect=postgresql.dialect()))) if e.is_select else None)
        semilla.sembrar(s)
        tomadas = [p for p in pedidas if "FROM res_negocios" in p and "FOR UPDATE" in p]
        assert len(tomadas) == len(semilla.DEMOS)


def test_la_tarea_corre_una_vez_por_dia(monkeypatch):
    vueltas = []
    monkeypatch.setattr(semilla, "_ultimo_dia", None)
    monkeypatch.setattr(semilla, "ocupar_demos", lambda *, ahora: vueltas.append(ahora) or 0)
    for horas_despues in (0, 1, 3, 5, 20):  # AHORA es domingo a las 20: a las 4 horas ya es lunes
        semilla.tarea_diaria(ahora=AHORA + timedelta(hours=horas_despues))
    assert vueltas == [AHORA, AHORA + timedelta(hours=5)]
