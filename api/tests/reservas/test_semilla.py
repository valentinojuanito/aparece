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
    assert cuenta == {"res_negocios": 1, "res_recursos": 2, "res_servicios": 3, "res_reglas": 12}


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
