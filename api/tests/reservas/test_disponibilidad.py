"""Horarios libres = reglas semanales - excepciones - bloques ocupados, con duración, buffer, anticipación y tope."""

from datetime import datetime, timedelta, timezone

import pytest

from app.db import sesion
from app.reservas import disponibilidad
from app.reservas.disponibilidad import horarios_libres
from app.reservas.modelos import ZONA_HORARIA

from . import ayudas as A
from .ayudas import AHORA, JUEVES, LUN, LUNES, MAR, MARTES, MIE, MIERCOLES, SABADO, VIERNES, bsas, horas

pytestmark = pytest.mark.usefixtures("base")


def test_horario_simple():
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg, duracion=30)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert horas(libres) == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
    primero = libres[0]
    assert primero.inicio == bsas(LUNES, "9:00") and primero.fin == bsas(LUNES, "9:30")
    assert primero.inicio.utcoffset() == timedelta(0)  # adentro se trabaja en UTC
    assert (primero.recurso_id, primero.servicio_id) == (rec.id, sv.id)


def test_solo_los_dias_que_tienen_regla():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[((LUN, MIE), "9:00", "10:00")])
        sv = A.servicio(s, neg)
        libres = horarios_libres(s, sv, LUNES, VIERNES, ahora=AHORA)

    assert A.dias(libres) == [LUNES, MIERCOLES]


def test_los_turnos_que_no_entran_al_final_del_dia_no_se_ofrecen():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg, duracion=60)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # El de las 11:30 terminaría 12:30, después del cierre.
    assert horas(libres) == ["09:00", "09:30", "10:00", "10:30", "11:00"]
    assert libres[-1].fin == bsas(LUNES, "12:00")


def test_un_servicio_mas_largo_que_el_horario_no_tiene_turnos():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "10:00")])
        sv = A.servicio(s, neg, duracion=90)
        assert horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA) == []


def test_buffer():
    """El buffer es el tiempo que el profesional necesita después de cada turno: separa de los dos lados."""
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg, duracion=30, buffer=10)
        antes = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
        A.reservar(s, sv, rec, bsas(LUNES, "10:00"))  # ocupa de 10:00 a 10:40
        despues = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # Sin reservas se ofrece toda la grilla; el último (11:30) entra porque el turno termina 12:00:
    # el buffer puede pasarse del cierre.
    assert horas(antes) == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
    assert antes[0].fin == bsas(LUNES, "9:30")  # el fin que se muestra es el del turno, sin el buffer
    # 9:30 no: su buffer (10:00 a 10:10) pisa el turno de las 10. 10:30 no: el buffer del turno de las 10 llega a 10:40.
    assert horas(despues) == ["09:00", "11:00", "11:30"]


def test_un_buffer_de_5_minutos_tambien_separa():
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "11:00")])
        sv = A.servicio(s, neg, duracion=30, buffer=5)
        A.reservar(s, sv, rec, bsas(LUNES, "10:00"))  # ocupa de 10:00 a 10:35
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # El de las 9:30 no: su último bloque (el buffer, de 10:00 a 10:05) pisa el turno de las 10.
    assert horas(libres) == ["09:00"]


def test_el_buffer_que_cruza_la_medianoche_tambien_cuenta():
    """Un turno no cruza la medianoche, pero su buffer sí: se mira aunque caiga fuera de los días pedidos."""
    with sesion() as s:
        neg = A.negocio(s, grilla=60)
        rec = A.recurso(s, neg, "Cancha 1", tipo="cancha", horario=[((LUN, MAR), "0:00", "24:00")])
        sv = A.servicio(s, neg, "Turno de cancha", duracion=60, buffer=30)
        A.reservar(s, sv, rec, bsas(MARTES, "0:00"))
        lunes = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
    # El del lunes a las 23:00 no: su buffer (0:00 a 0:30 del martes) pisa la reserva del martes.
    assert horas(lunes)[-1] == "22:00"

    with sesion() as s:
        neg = A.negocio(s, grilla=60)
        rec = A.recurso(s, neg, "Cancha 2", tipo="cancha", horario=[(LUN, "23:00", "24:00"), (MAR, "0:00", "2:00")])
        sv = A.servicio(s, neg, "Turno de cancha", duracion=60, buffer=5)
        A.reservar(s, sv, rec, bsas(LUNES, "23:00"))  # turno hasta las 24:00, buffer de 0:00 a 0:05 del martes
        martes = horarios_libres(s, sv, MARTES, MARTES, ahora=AHORA)
    # El del martes a las 0:00 no: su primer bloque es el buffer de la reserva del lunes.
    assert horas(martes) == ["01:00"]


def test_feriado():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[((LUN, MAR, MIE), "9:00", "10:00")])
        sv = A.servicio(s, neg)
        A.excepcion(s, neg, MARTES)
        libres = horarios_libres(s, sv, LUNES, MIERCOLES, ahora=AHORA)

    assert A.dias(libres) == [LUNES, MIERCOLES]


def test_el_feriado_de_un_negocio_no_cierra_a_otro():
    with sesion() as s:
        cerrado, abierto = A.negocio(s, "Cerrado"), A.negocio(s, "Abierto")
        A.recurso(s, cerrado, horario=[(MAR, "9:00", "10:00")])
        A.recurso(s, abierto, horario=[(MAR, "9:00", "10:00")])
        sv_cerrado, sv_abierto = A.servicio(s, cerrado), A.servicio(s, abierto)
        A.excepcion(s, cerrado, MARTES)

        assert horarios_libres(s, sv_cerrado, MARTES, MARTES, ahora=AHORA) == []
        assert horas(horarios_libres(s, sv_abierto, MARTES, MARTES, ahora=AHORA)) == ["09:00", "09:30"]


def test_vacaciones_de_un_profesional():
    with sesion() as s:
        neg = A.negocio(s)
        semana = [(range(5), "9:00", "10:00")]
        ana = A.recurso(s, neg, "Dra. Ana", horario=semana)
        luis = A.recurso(s, neg, "Dr. Luis", horario=semana)
        sv = A.servicio(s, neg)
        A.excepcion(s, neg, MARTES, JUEVES, rec=ana, tipo="vacaciones")
        libres = horarios_libres(s, sv, LUNES, VIERNES, ahora=AHORA)

    assert A.dias([h for h in libres if h.recurso_id == ana.id]) == [LUNES, VIERNES]
    assert A.dias([h for h in libres if h.recurso_id == luis.id]) == [LUNES, MARTES, MIERCOLES, JUEVES, VIERNES]


def test_vacaciones_que_empiezan_antes_o_terminan_despues_de_los_dias_pedidos():
    with sesion() as s:
        neg = A.negocio(s)
        ana = A.recurso(s, neg, "Dra. Ana", horario=[(range(5), "9:00", "10:00")])
        sv = A.servicio(s, neg)
        A.excepcion(s, neg, MARTES, JUEVES, rec=ana, tipo="vacaciones")

        assert A.dias(horarios_libres(s, sv, MIERCOLES, VIERNES, ahora=AHORA)) == [VIERNES]  # empezaron antes
        assert A.dias(horarios_libres(s, sv, LUNES, MIERCOLES, ahora=AHORA)) == [LUNES]      # terminan después
        assert horarios_libres(s, sv, MIERCOLES, MIERCOLES, ahora=AHORA) == []               # las dos cosas


def test_excepcion_de_medio_dia():
    """Una excepción es un intervalo: sirve para «el 24 atendemos hasta las 11»."""
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg, duracion=60)
        e = A.excepcion(s, neg, LUNES)
        e.desde = bsas(LUNES, "11:00")
        s.flush()
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # El turno entero tiene que quedar antes de las 11: el de las 10:30 no entra.
    assert horas(libres) == ["09:00", "09:30", "10:00"]


def test_cuando_termina_una_excepcion_se_vuelve_a_atender():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg)
        e = A.excepcion(s, neg, LUNES)
        e.hasta = bsas(LUNES, "10:00")  # «el lunes abrimos a las 10»
        s.flush()
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert horas(libres) == ["10:00", "10:30", "11:00", "11:30"]


def test_el_buffer_puede_pasarse_de_una_excepcion_igual_que_del_cierre():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg, duracion=30, buffer=30)
        e = A.excepcion(s, neg, LUNES)
        e.desde = bsas(LUNES, "11:00")
        s.flush()
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # El de las 10:30 termina a las 11:00, justo cuando empieza la excepción: entra (el buffer es tiempo del profesional).
    assert horas(libres) == ["09:00", "09:30", "10:00", "10:30"]


def test_dos_recursos_en_paralelo():
    with sesion() as s:
        neg = A.negocio(s)
        ana = A.recurso(s, neg, "Dra. Ana", horario=[(LUN, "9:00", "10:00")], orden=1)
        luis = A.recurso(s, neg, "Dr. Luis", horario=[(LUN, "9:00", "10:30")], orden=2)
        sv = A.servicio(s, neg)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        despues = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # Cada profesional tiene sus propios horarios; salen ordenados por hora y, a igual hora, por el orden del recurso.
    assert [(h.inicio.astimezone(ZONA_HORARIA).strftime("%H:%M"), h.recurso_nombre) for h in libres] == [
        ("09:00", "Dra. Ana"), ("09:00", "Dr. Luis"), ("09:30", "Dra. Ana"), ("09:30", "Dr. Luis"), ("10:00", "Dr. Luis"),
    ]
    # La reserva con Ana no le saca el horario a Luis.
    assert horas(despues, ana) == ["09:30"]
    assert horas(despues, luis) == ["09:00", "09:30", "10:00"]


def test_recursos_y_servicios_dados_de_baja_no_se_ofrecen():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, "Dra. Ana", horario=[(LUN, "9:00", "10:00")], activo=False)
        luis = A.recurso(s, neg, "Dr. Luis", horario=[(LUN, "9:00", "10:00")])
        sv = A.servicio(s, neg)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert {h.recurso_id for h in libres} == {luis.id}


def test_anticipacion_minima(monkeypatch):
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg)

        # Por defecto, 60 minutos: a las 9:10 lo primero que se puede reservar es 10:30.
        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=bsas(LUNES, "9:10")))[0] == "10:30"
        # Justo en el borde entra: a las 9:00 en punto se puede reservar el de las 10:00.
        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=bsas(LUNES, "9:00")))[0] == "10:00"
        # Cuando ya no queda nada con anticipación suficiente, el día sale vacío.
        assert horarios_libres(s, sv, LUNES, LUNES, ahora=bsas(LUNES, "10:31")) == []

        monkeypatch.setenv("RESERVAS_ANTICIPACION_MINUTOS", "120")
        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=bsas(LUNES, "9:00")))[0] == "11:00"


def test_no_se_ofrece_nada_en_el_pasado():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(range(7), "9:00", "10:00")])
        sv = A.servicio(s, neg)
        libres = horarios_libres(s, sv, LUNES - timedelta(days=10), MARTES, ahora=bsas(LUNES, "13:00"))

    assert A.dias(libres) == [MARTES]


def test_tope_de_dias_hacia_adelante(monkeypatch):
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(range(7), "9:00", "10:00")])
        sv = A.servicio(s, neg)
        hoy = AHORA.astimezone(ZONA_HORARIA).date()

        # Por defecto, 30 días: el día 30 entra entero y el 31 no.
        libres = horarios_libres(s, sv, hoy, hoy + timedelta(days=90), ahora=AHORA)
        assert A.dias(libres)[-1] == hoy + timedelta(days=30)
        assert horas([h for h in libres if h.inicio >= bsas(hoy + timedelta(days=30))]) == ["09:00", "09:30"]

        monkeypatch.setenv("RESERVAS_DIAS_ADELANTE", "7")
        assert A.dias(horarios_libres(s, sv, hoy, hoy + timedelta(days=90), ahora=AHORA))[-1] == hoy + timedelta(days=7)
        # Un rango entero después del tope no devuelve nada.
        assert horarios_libres(s, sv, hoy + timedelta(days=8), hoy + timedelta(days=9), ahora=AHORA) == []


def test_una_reserva_ocupa_y_saca_el_horario():
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "11:00")])
        sv = A.servicio(s, neg)
        antes = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
        A.reservar(s, sv, rec, bsas(LUNES, "9:30"))
        despues = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert horas(antes) == ["09:00", "09:30", "10:00", "10:30"]
    assert horas(despues) == ["09:00", "10:00", "10:30"]


def test_turno_de_45_minutos_con_grilla_de_30():
    with sesion() as s:
        neg = A.negocio(s, grilla=30)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "12:00")])
        sv = A.servicio(s, neg, "Limpieza", duracion=45)
        antes = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
        A.reservar(s, sv, rec, bsas(LUNES, "9:30"))  # ocupa de 9:30 a 10:15
        despues = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # Los turnos arrancan sobre la grilla (cada 30) y duran 45: el último que entra es el de las 11:00 (termina 11:45).
    assert horas(antes) == ["09:00", "09:30", "10:00", "10:30", "11:00"]
    assert [h.fin - h.inicio for h in antes] == [timedelta(minutes=45)] * 5
    # El de las 9:00 (hasta 9:45) y el de las 10:00 pisan la reserva: se van los dos.
    assert horas(despues) == ["10:30", "11:00"]


def test_la_grilla_arranca_cuando_abre_el_recurso():
    with sesion() as s:
        neg = A.negocio(s, grilla=60)
        A.recurso(s, neg, horario=[(LUN, "9:15", "12:00")])
        sv = A.servicio(s, neg, duracion=45)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert horas(libres) == ["09:15", "10:15", "11:15"]


def test_horario_cortado():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "10:00"), (LUN, "16:00", "17:00")])
        sv = A.servicio(s, neg, duracion=60)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert horas(libres) == ["09:00", "16:00"]


def test_reglas_pegadas_o_superpuestas_valen_como_un_solo_tramo():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "10:00"), (LUN, "10:00", "11:00"), (LUN, "10:30", "12:00")])
        sv = A.servicio(s, neg, duracion=60)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    # Un turno puede cruzar de una regla a la otra y ningún horario sale repetido.
    assert horas(libres) == ["09:00", "09:30", "10:00", "10:30", "11:00"]


def test_una_regla_adentro_de_otra_no_acorta_el_horario():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(LUN, "9:00", "12:00"), (LUN, "10:00", "11:00")])
        sv = A.servicio(s, neg, duracion=60)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    assert horas(libres) == ["09:00", "09:30", "10:00", "10:30", "11:00"]


def test_retenida_vigente_ocupa_y_vencida_no():
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "10:00")])
        sv = A.servicio(s, neg)
        A.reservar(s, sv, rec, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))

        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)) == ["09:30"]
        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA + timedelta(minutes=14))) == ["09:30"]
        # A los 15 minutos venció: el horario vuelve a ofrecerse (y mirar no cambia nada en la base).
        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA + timedelta(minutes=15))) == ["09:00", "09:30"]


def test_una_confirmada_sigue_ocupando_aunque_conserve_un_vence_viejo():
    """Al confirmarse, una reserva puede conservar el «vence» de cuando estaba retenida: no por eso su horario se ofrece."""
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "10:00")])
        sv = A.servicio(s, neg)
        A.reservar(s, sv, rec, bsas(LUNES, "9:00"), estado="confirmada", vence=AHORA - timedelta(days=1))

        assert horas(horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)) == ["09:30"]


def test_horarios_de_noche_caen_en_el_dia_de_buenos_aires():
    """De 21 a 24 en Buenos Aires ya es el día siguiente en UTC: el horario es del día local."""
    with sesion() as s:
        neg = A.negocio(s, grilla=60)
        A.recurso(s, neg, "Cancha 1", tipo="cancha", horario=[(LUN, "21:00", "24:00")])
        sv = A.servicio(s, neg, "Turno de cancha", duracion=60)

        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
        assert horas(libres) == ["21:00", "22:00", "23:00"]
        assert libres[-1].fin == bsas(MARTES, "0:00")
        assert horarios_libres(s, sv, MARTES, MARTES, ahora=AHORA) == []


def test_hoy_es_el_dia_de_buenos_aires_aunque_en_utc_ya_sea_manana():
    with sesion() as s:
        neg = A.negocio(s, grilla=60)
        A.recurso(s, neg, horario=[(range(7), "9:00", "10:00")])
        sv = A.servicio(s, neg, duracion=60)
        casi_medianoche = bsas(LUNES, "23:30")  # en UTC ya es martes 2:30

        libres = horarios_libres(s, sv, LUNES, SABADO + timedelta(days=60), ahora=casi_medianoche)
        assert A.dias(libres)[0] == MARTES
        assert A.dias(libres)[-1] == LUNES + timedelta(days=30)


def test_rango_al_reves_no_devuelve_nada():
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, horario=[(range(7), "9:00", "10:00")])
        sv = A.servicio(s, neg)
        assert horarios_libres(s, sv, MARTES, LUNES, ahora=AHORA) == []


# --- horario_id ---


def test_horario_id_va_y_vuelve():
    with sesion() as s:
        neg = A.negocio(s)
        rec = A.recurso(s, neg, horario=[(LUN, "9:00", "10:00")])
        sv = A.servicio(s, neg)
        libres = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)
        otra_vez = horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA)

    ids = [h.horario_id for h in libres]
    assert len(set(ids)) == 2 and ids == [h.horario_id for h in otra_vez]  # distintos entre sí y siempre los mismos
    assert all(i.startswith("h1_") and i.isascii() and " " not in i for i in ids)
    assert disponibilidad.leer_horario_id(ids[1]) == (sv.id, rec.id, bsas(LUNES, "9:30"))


@pytest.mark.parametrize("roto", ["", "hola", "h1_", "h1_AAAA", "h1_%%%", "h2_abc", "martes 9:30", None, 5])
def test_horario_id_inventado_o_roto_se_rechaza(roto):
    with pytest.raises(disponibilidad.HorarioInvalido):
        disponibilidad.leer_horario_id(roto)


@pytest.mark.parametrize("inicio", [
    datetime(1, 1, 1, tzinfo=timezone.utc),
    datetime(1, 1, 1, 3, 53, tzinfo=timezone.utc),  # en el año 1 Buenos Aires iba 3 h 53 min 48 s detrás de UTC
], ids=["el_primer_minuto_que_existe", "el_ultimo_que_en_buenos_aires_cae_antes_del_anio_1"])
def test_horario_id_con_una_fecha_que_no_existe_en_buenos_aires_se_rechaza(inicio):
    """Bien armado, pero al pasarlo a hora de Buenos Aires cae antes del año 1: más adelante, cualquier cuenta con esa
    fecha rompería con un error de Python en vez de un texto para la persona."""
    armado = disponibilidad.armar_horario_id("servicio1", "recurso1", inicio)
    with pytest.raises(disponibilidad.HorarioInvalido):
        disponibilidad.leer_horario_id(armado)


@pytest.mark.parametrize("inicio", [
    datetime(1, 1, 1, 3, 54, tzinfo=timezone.utc), datetime(9999, 12, 31, 23, 59, tzinfo=timezone.utc),
], ids=["el_primer_minuto_del_anio_1_en_buenos_aires", "el_ultimo_minuto_que_existe"])
def test_horario_id_en_los_extremos_del_calendario_se_lee(inicio):
    """Los extremos que sí existen se leen: que ya pasaron o que falta demasiado lo dice después el motor."""
    armado = disponibilidad.armar_horario_id("servicio1", "recurso1", inicio)
    assert disponibilidad.leer_horario_id(armado) == ("servicio1", "recurso1", inicio)


class _FechaComoEnWindows(datetime):
    """datetime.fromtimestamp como en Windows: usa el reloj de la plataforma, que solo conoce de 1970 al año 3000 y fuera
    de eso levanta OSError (Errno 22). En Linux y macOS no pasa; así se reproduce acá lo que encontró Codex con Windows y
    Python 3.14 (decisiones.md, día 6)."""

    @classmethod
    def fromtimestamp(cls, t, tz=None):
        if t < 0 or t > 32536799999:
            raise OSError(22, "Invalid argument")
        return super().fromtimestamp(t, tz)


@pytest.mark.parametrize("inicio, se_lee", [
    (datetime(1, 1, 1, tzinfo=timezone.utc), False),
    (datetime(1, 1, 1, 3, 54, tzinfo=timezone.utc), True),
    (datetime(1969, 12, 31, 23, 55, tzinfo=timezone.utc), True),
    (datetime(9999, 12, 31, 23, 59, tzinfo=timezone.utc), True),
], ids=["antes_del_anio_1_en_buenos_aires", "anio_1", "antes_de_1970", "anio_9999"])
def test_horario_id_no_depende_del_reloj_de_la_plataforma(monkeypatch, inicio, se_lee):
    """Leer un horario_id es pura cuenta: rechaza lo mismo en Windows que en Linux. Antes, en Windows, los extremos
    que sí existen daban «no es válido» porque fromtimestamp rompía antes de la validación."""
    armado = disponibilidad.armar_horario_id("servicio1", "recurso1", inicio)
    monkeypatch.setattr(disponibilidad, "datetime", _FechaComoEnWindows)
    if se_lee:
        assert disponibilidad.leer_horario_id(armado) == ("servicio1", "recurso1", inicio)
    else:
        with pytest.raises(disponibilidad.HorarioInvalido):
            disponibilidad.leer_horario_id(armado)


def test_horario_id_con_minutos_fuera_del_calendario_se_rechaza():
    """Más allá del año 9999 (o antes del 1) ni siquiera hay fecha: el id se arma a mano, con su suma de control."""
    import base64
    import hashlib
    import json

    for minutos in (-(10 ** 12), 10 ** 12, 253402300800 // 60):
        cuerpo = json.dumps(["servicio1", "recurso1", minutos], separators=(",", ":")).encode()
        armado = "h1_" + base64.urlsafe_b64encode(cuerpo + hashlib.sha256(cuerpo).digest()[:4]).decode().rstrip("=")
        with pytest.raises(disponibilidad.HorarioInvalido):
            disponibilidad.leer_horario_id(armado)


@pytest.mark.parametrize("servicio_id, recurso_id", [
    ("a\x00b", "recurso1"), ("servicio1", "con espacio"), ("x" * 33, "recurso1"), ("", "recurso1"), ("servicio1", "ñandú"),
])
def test_horario_id_con_ids_que_no_pueden_existir_se_rechaza(servicio_id, recurso_id):
    # Bien armado y con la suma de control correcta (no es un secreto), pero con ids que ninguna tabla puede tener.
    armado = disponibilidad.armar_horario_id(servicio_id, recurso_id, bsas(LUNES, "9:30"))
    with pytest.raises(disponibilidad.HorarioInvalido):
        disponibilidad.leer_horario_id(armado)


def test_la_forma_de_un_id():
    from app.db import _id
    from app.reservas import semilla

    assert all(disponibilidad.es_id(_id()) for _ in range(50))
    del_demo = [semilla.NEGOCIO_ID, *(p[0] for p in semilla.PROFESIONALES), *(sv[0] for sv in semilla.SERVICIOS)]
    assert all(disponibilidad.es_id(i) for i in del_demo)
    assert not any(disponibilidad.es_id(malo) for malo in ["", "a b", "a\x00b", "ñandú", "a/b", "a.b", "x" * 33, None, 5])


def test_horario_id_mal_copiado_se_rechaza():
    bueno = disponibilidad.armar_horario_id("servicio1", "recurso1", bsas(LUNES, "9:30"))
    assert disponibilidad.leer_horario_id(bueno) == ("servicio1", "recurso1", bsas(LUNES, "9:30"))
    for i in range(3, len(bueno)):
        cambiado = bueno[:i] + ("A" if bueno[i] != "A" else "B") + bueno[i + 1:]
        with pytest.raises(disponibilidad.HorarioInvalido):
            disponibilidad.leer_horario_id(cambiado)
    with pytest.raises(disponibilidad.HorarioInvalido):
        disponibilidad.leer_horario_id(bueno[:-2])


def test_horario_id_tiene_una_sola_forma_de_escribirse():
    """Dos textos distintos nunca valen como el mismo horario: ni con relleno de más ni cambiando los bits que sobran."""
    letras = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    for recurso_id in ("r", "re", "rec"):  # tres largos distintos: con y sin bits de sobra al final
        bueno = disponibilidad.armar_horario_id("servicio1", recurso_id, bsas(LUNES, "9:30"))
        assert disponibilidad.leer_horario_id(bueno) == ("servicio1", recurso_id, bsas(LUNES, "9:30"))
        variantes = [bueno + "=", bueno + "=="] + [bueno[:-1] + letra for letra in letras if letra != bueno[-1]]
        for variante in variantes:
            with pytest.raises(disponibilidad.HorarioInvalido):
                disponibilidad.leer_horario_id(variante)
