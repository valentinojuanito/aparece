"""El negocio de prueba «Consultorio Demo»: lo que crea la semilla y los horarios que da."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import semilla
from app.reservas.disponibilidad import horarios_libres
from app.reservas.modelos import Negocio, Recurso, Regla, Servicio

from .ayudas import AHORA, LUNES, MIERCOLES, SABADO, horas

pytestmark = pytest.mark.usefixtures("base")
DOMINGO = SABADO + timedelta(days=1)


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
            ("demo-consulta", "Consulta", 30, 5000, None),
            ("demo-limpieza", "Limpieza", 45, 0, None),
            ("demo-blanqueamiento", "Blanqueamiento", 60, 0, None),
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
    # Los de siempre siguen sin precio; los nuevos tienen uno inventado, y su seña es siempre simulada.
    assert precios["demo-limpieza"] is None and precios["dental-limpieza"] == 35000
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
            ("estetica-limpieza-facial", "Limpieza facial", 60, 0, None, None),
            ("estetica-cejas", "Perfilado de cejas", 30, 0, None, None),
            ("estetica-depilacion", "Depilación láser", 45, 5000, None, None),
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
        for modelo in (Regla, Servicio, Recurso):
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


def test_los_demos_del_buscador_nacen_con_politica_y_sembrar_de_nuevo_no_pisa_la_que_se_cambio():
    """Comparar negocios es también comparar políticas: los dos consultorios del buscador traen una. Los demos de
    antes siguen sin política, como estaban; y la semilla no vuelve a escribir la de uno que ya existe."""
    from app.reservas import politica

    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        assert (politica.de(s, semilla.DENTAL_ID).horas_aviso, politica.de(s, semilla.SONRISAS_ID).horas_aviso) == (24, 48)
        assert politica.de(s, semilla.DENTAL_ID).version == 1
        assert not politica.de(s, semilla.NEGOCIO_ID).cargada and not politica.de(s, semilla.ESTETICA_ID).cargada

        politica.guardar(s, semilla.DENTAL_ID, politica.DatosDePolitica(horas_aviso=12, sena_descuenta=False,
                                                                        tolerancia_minutos=None), AHORA)
        s.commit()
        semilla.sembrar(s)
        s.commit()
        assert (politica.de(s, semilla.DENTAL_ID).version, politica.de(s, semilla.DENTAL_ID).horas_aviso) == (2, 12)
