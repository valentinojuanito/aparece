"""Los datos de las personas se borran 12 meses después del turno (retencion.py); la reserva y la seña quedan."""

import secrets
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import metricas, retencion
from app.reservas.clientes import normalizar_telefono
from app.reservas.disponibilidad import DatoInvalido
from app.reservas.modelos import Acceso, Pago, Reserva

from . import ayudas as A

AHORA = datetime(2027, 12, 19, 15, 0, tzinfo=UTC)


def _armar(s, cuando_termina: datetime, *, email="juana@example.com", estado="confirmada", pago_id=None):
    n = A.negocio(s)
    rec = A.recurso(s, n)
    sv = A.servicio(s, n)
    r = A.reserva(sv, rec, cuando_termina - timedelta(minutes=30), estado=estado)
    r.cliente_nombre, r.cliente_telefono, r.cliente_email = "Juana Prueba", "+5491155551234", email
    r.precio, r.sena, r.origen, r.via = 20000, 5000, "web", "qr"
    s.add(r)
    s.flush()
    s.add(Pago(reserva_id=r.id, negocio_id=n.id, monto=5000, estado="aprobado", mp_payment_id=pago_id or
               str(secrets.randbelow(10**9))))
    s.add(Acceso(reserva_id=r.id, negocio_id=n.id, huella="a" * 64, origen="web", vence=r.fin))
    s.commit()
    return r.id


def _reserva(rid):
    with sesion() as s:
        return s.get(Reserva, rid)


@pytest.mark.parametrize(("ahora", "esperado"), [
    (datetime(2027, 12, 19, 15, tzinfo=UTC), datetime(2026, 12, 19, 15, tzinfo=UTC)),
    (datetime(2028, 2, 29, 12, tzinfo=UTC), datetime(2027, 2, 28, 12, tzinfo=UTC)),
    (datetime(2027, 1, 31, 3, tzinfo=UTC), datetime(2026, 1, 31, 3, tzinfo=UTC)),
])
def test_el_limite_es_doce_meses_antes(ahora, esperado):
    assert retencion.MESES == 12
    assert retencion.limite(ahora) == esperado


def test_a_los_doce_meses_se_borran_nombre_telefono_y_email(base):
    with sesion() as s:
        vieja = _armar(s, AHORA - timedelta(days=366), pago_id="123456789")
    assert retencion.borrar_datos_viejos(ahora=AHORA) == 1
    r = _reserva(vieja)
    assert (r.cliente_nombre, r.cliente_telefono, r.cliente_email) == ("", "", None)
    assert r.datos_borrados == AHORA
    # La reserva queda para las métricas, sin datos de la persona.
    assert (r.estado, r.precio, r.sena, r.origen, r.via) == ("confirmada", 20000, 5000, "web", "qr")
    with sesion() as s:
        # La seña se conserva entera (cuentas del negocio); las huellas de los códigos se van.
        pago = s.scalar(select(Pago).where(Pago.reserva_id == vieja))
        assert (pago.monto, pago.estado, pago.mp_payment_id) == (5000, "aprobado", "123456789")
        assert not s.scalars(select(Acceso).where(Acceso.reserva_id == vieja)).all()


def test_antes_de_los_doce_meses_no_se_toca_nada(base):
    with sesion() as s:
        reciente = _armar(s, AHORA - timedelta(days=364))
        justo = _armar(s, retencion.limite(AHORA))  # termina justo en el límite: todavía no
    assert retencion.borrar_datos_viejos(ahora=AHORA) == 0
    for rid in (reciente, justo):
        r = _reserva(rid)
        assert (r.cliente_nombre, r.cliente_email, r.datos_borrados) == ("Juana Prueba", "juana@example.com", None)
    with sesion() as s:
        assert len(s.scalars(select(Acceso)).all()) == 2


@pytest.mark.parametrize("estado", ["confirmada", "cancelada", "vencida", "asistio", "ausente"])
def test_se_borra_en_cualquier_estado(base, estado):
    with sesion() as s:
        rid = _armar(s, AHORA - timedelta(days=400), estado=estado, email=None)
    assert retencion.borrar_datos_viejos(ahora=AHORA) == 1
    assert _reserva(rid).cliente_telefono == ""


def test_correrlo_de_nuevo_no_cambia_nada(base):
    with sesion() as s:
        rid = _armar(s, AHORA - timedelta(days=500))
    assert retencion.borrar_datos_viejos(ahora=AHORA) == 1
    primera = _reserva(rid).datos_borrados
    assert retencion.borrar_datos_viejos(ahora=AHORA + timedelta(days=30)) == 0
    assert _reserva(rid).datos_borrados == primera


def test_en_lotes_borra_todas(base):
    with sesion() as s:
        ids = [_armar(s, AHORA - timedelta(days=400 + i)) for i in range(5)]
    assert retencion.borrar_datos_viejos(ahora=AHORA, lote=2) == 5
    assert all(_reserva(rid).datos_borrados == AHORA for rid in ids)


def test_las_metricas_siguen_contando_la_reserva(base):
    with sesion() as s:
        rid = _armar(s, AHORA - timedelta(days=400))
        r = s.get(Reserva, rid)
        dia = r.creado.astimezone(A.ZONA_HORARIA).date().isoformat()
    antes = metricas.calcular(dia, dia, incluir_demo=True).model_dump()
    retencion.borrar_datos_viejos(ahora=AHORA)
    assert metricas.calcular(dia, dia, incluir_demo=True).model_dump() == antes


def test_la_tarea_diaria_corre_una_vez_por_dia(base, monkeypatch):
    monkeypatch.setattr(retencion, "_ultima_vuelta", None)
    with sesion() as s:
        _armar(s, AHORA - timedelta(days=400))
    assert retencion.tarea_diaria(ahora=AHORA) == 1
    with sesion() as s:
        _armar(s, AHORA - timedelta(days=400))
    assert retencion.tarea_diaria(ahora=AHORA + timedelta(hours=23)) is None
    assert retencion.tarea_diaria(ahora=AHORA + timedelta(hours=24)) == 1


def test_el_telefono_borrado_no_se_puede_pedir(base):
    # Vacío nunca es un teléfono válido: una reserva borrada no se encuentra «con el teléfono».
    with pytest.raises(DatoInvalido):
        normalizar_telefono("")
