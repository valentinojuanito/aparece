"""Lo que la base no deja guardar, pase lo que pase en el código: son las mismas validaciones en SQLite y en Postgres."""

from datetime import timedelta

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint, func, insert, select
from sqlalchemy.exc import IntegrityError

from app.db import sesion
from app.reservas import modelos
from app.reservas.modelos import Bloque, EventoMP, Excepcion, Pago, Regla, Reserva

from . import ayudas as A
from .ayudas import AHORA, LUNES, bsas

pytestmark = pytest.mark.usefixtures("base")


def _consultorio(s):
    neg = A.negocio(s)
    ana = A.recurso(s, neg, "Dra. Ana")
    sv = A.servicio(s, neg)
    s.commit()
    return neg, ana, sv


def _no_entra(s, *filas):
    """Guardar esas filas tiene que fallar por una validación de la base."""
    s.add_all(filas)
    with pytest.raises(IntegrityError):
        s.flush()
    s.rollback()


def test_un_bloque_que_no_cae_justo_en_los_5_minutos_no_entra():
    """Regla 2: el UNIQUE solo protege si los bloques caen siempre en el mismo lugar; 9:00:00 y 9:00:01 serían dos filas."""
    with sesion() as s:
        _, ana, sv = _consultorio(s)
        r = A.reservar(s, sv, ana, bsas(LUNES, "9:00"))  # ocupa de 9:00 a 9:25
        corridas = (timedelta(minutes=3), timedelta(seconds=1), timedelta(microseconds=1), timedelta(minutes=5, seconds=30))
        for corrida in corridas:
            _no_entra(s, Bloque(reserva_id=r.id, recurso_id=ana.id, inicio=bsas(LUNES, "10:00") + corrida))
        # Los que caen justo, entran (cualquier múltiplo de 5 minutos, a cualquier hora).
        for hora in ("10:00", "10:05", "10:55", "0:00", "23:55"):
            s.add(Bloque(reserva_id=r.id, recurso_id=ana.id, inicio=bsas(LUNES, hora)))
        s.commit()
        assert s.scalar(select(func.count()).select_from(Bloque)) == 6 + 5


def test_una_retenida_sin_vencimiento_no_entra():
    """Ocuparía el horario para siempre: nadie la podría vencer."""
    with sesion() as s:
        _, ana, sv = _consultorio(s)
        _no_entra(s, A.reserva(sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=None))
        # «retenida» es el estado con el que nace una reserva si no se dice otra cosa: sin «vence» tampoco entra.
        sin_estado = Reserva(negocio_id=sv.negocio_id, servicio_id=sv.id, recurso_id=ana.id, inicio=bsas(LUNES, "9:00"),
                             fin=bsas(LUNES, "9:30"), cliente_nombre="Cliente de prueba", cliente_telefono="1155550000")
        _no_entra(s, sin_estado)
        # Con vencimiento, entra; y una confirmada no lo necesita.
        s.add(A.reserva(sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15)))
        s.add(A.reserva(sv, ana, bsas(LUNES, "9:30"), estado="confirmada"))
        s.commit()


def test_una_reserva_al_reves_o_con_numeros_imposibles_no_entra():
    with sesion() as s:
        _, ana, sv = _consultorio(s)

        def armar(**cambios):
            r = A.reserva(sv, ana, bsas(LUNES, "9:00"))
            for campo, valor in cambios.items():
                setattr(r, campo, valor)
            return r

        _no_entra(s, armar(fin=bsas(LUNES, "9:00")))   # dura cero
        _no_entra(s, armar(fin=bsas(LUNES, "8:30")))   # termina antes de empezar
        _no_entra(s, armar(buffer_minutos=-5))
        _no_entra(s, armar(buffer_minutos=7))          # no es múltiplo de 5
        _no_entra(s, armar(sena=-1))
        _no_entra(s, armar(precio=-1))
        s.add(armar(precio=None, sena=5000))           # seña sin precio publicado: sí
        s.add(armar(precio=0, sena=5000))              # consulta sin cargo que se reserva con seña: también
        s.commit()


def test_una_excepcion_al_reves_no_entra():
    """No bloquearía nada: el negocio creería que cerró y se seguirían ofreciendo turnos."""
    with sesion() as s:
        neg, _, _ = _consultorio(s)
        _no_entra(s, Excepcion(negocio_id=neg.id, desde=bsas(LUNES, "12:00"), hasta=bsas(LUNES, "9:00")))
        _no_entra(s, Excepcion(negocio_id=neg.id, desde=bsas(LUNES, "9:00"), hasta=bsas(LUNES, "9:00")))


def test_un_pago_tiene_monto_y_el_mismo_pago_de_mercado_pago_no_entra_dos_veces():
    with sesion() as s:
        neg, ana, sv = _consultorio(s)
        r = A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        _no_entra(s, Pago(reserva_id=r.id, negocio_id=neg.id, monto=0))
        _no_entra(s, Pago(reserva_id=r.id, negocio_id=neg.id, monto=-100))
        s.add(Pago(reserva_id=r.id, negocio_id=neg.id, monto=5000, mp_payment_id="123"))
        s.add(Pago(reserva_id=r.id, negocio_id=neg.id, monto=5000))  # varios sin pago de Mercado Pago todavía: sí
        s.add(Pago(reserva_id=r.id, negocio_id=neg.id, monto=5000))
        s.commit()
        _no_entra(s, Pago(reserva_id=r.id, negocio_id=neg.id, monto=5000, mp_payment_id="123"))


def test_el_mismo_aviso_de_mercado_pago_no_entra_dos_veces():
    with sesion() as s:
        s.add(EventoMP(evento_id="aviso-1", tipo="payment"))
        s.commit()
        _no_entra(s, EventoMP(evento_id="aviso-1", tipo="payment"))
        assert s.scalar(select(func.count()).select_from(EventoMP)) == 1


def test_las_claves_foraneas_se_validan_tambien_en_sqlite():
    """En producción (Postgres) siempre se validan. Si en los tests no, un error de orden al guardar pasaría sin verse."""
    with sesion() as s:
        neg, ana, sv = _consultorio(s)
        _no_entra(s, Regla(recurso_id="no-existe", dia=0, desde=540, hasta=720))
        fantasma = A.reserva(sv, ana, bsas(LUNES, "9:00"))
        fantasma.servicio_id = "no-existe"
        _no_entra(s, fantasma)
        _no_entra(s, Pago(reserva_id="no-existe", negocio_id=neg.id, monto=5000))


def test_las_validaciones_tienen_nombre():
    """Los nombres son parte de las tablas: el código los usa para saber qué falló («ese horario ya está ocupado»)."""
    def nombres(modelo, clase):
        return {c.name for c in modelo.__table__.constraints if isinstance(c, clase)}

    assert nombres(modelos.Bloque, UniqueConstraint) == {"uq_res_bloques_recurso_inicio"}
    # La alineación es una por motor, con el mismo nombre. «de_uno»: de una reserva o de un bloqueo, nunca de los dos.
    assert nombres(modelos.Bloque, CheckConstraint) == {"ck_res_bloques_alineado", "ck_res_bloques_de_uno"}
    assert nombres(modelos.Pago, UniqueConstraint) == {"uq_res_pagos_mp_payment"}
    assert nombres(modelos.EventoMP, UniqueConstraint) == {"uq_res_eventos_mp_evento"}
    assert nombres(modelos.Reserva, CheckConstraint) == {
        "ck_res_reservas_rango", "ck_res_reservas_buffer", "ck_res_reservas_plata", "ck_res_reservas_retenida_vence"}
    assert nombres(modelos.Excepcion, CheckConstraint) == {"ck_res_excepciones_rango"}
    assert nombres(modelos.Pago, CheckConstraint) == {"ck_res_pagos_monto"}


def test_las_columnas_nuevas_del_dia_6_se_agregan_solas_a_una_base_que_ya_estaba():
    """create_all no agrega columnas a una tabla que ya existe: las agrega db._migrar (decisión de Valentino), y
    correrla otra vez no cambia nada. Las reservas que ya estaban quedan con via vacía y sin confirmada_en."""
    import os

    from sqlalchemy import inspect, text

    from app import db

    with sesion() as s:
        neg, ana, sv = _consultorio(s)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
    with db._engine.begin() as con:
        for indice, _, _ in db._INDICES_NUEVOS_RESERVAS:  # una base de antes tampoco tenía sus índices
            con.execute(text(f"DROP INDEX {indice}"))
        for tabla, columna, _ in db._COLUMNAS_NUEVAS_RESERVAS:
            con.execute(text(f"ALTER TABLE {tabla} DROP COLUMN {columna}"))
    columnas = lambda tabla: {c["name"] for c in inspect(db._engine).get_columns(tabla)}  # noqa: E731
    indices = lambda tabla: {i["name"] for i in inspect(db._engine).get_indexes(tabla)}  # noqa: E731
    assert "via" not in columnas("res_reservas") and "prueba" not in columnas("res_negocios")
    assert "ix_res_reservas_espera_id" not in indices("res_reservas")

    for _ in range(2):
        db.iniciar(os.environ["DATABASE_URL"])
        assert {"via", "confirmada_en", "espera_id"} <= columnas("res_reservas") and "prueba" in columnas("res_negocios")
        assert "ix_res_reservas_espera_id" in indices("res_reservas")
    with sesion() as s:
        (reserva,) = s.scalars(select(Reserva)).all()
        assert (reserva.via, reserva.confirmada_en, s.get(modelos.Negocio, reserva.negocio_id).prueba) == ("", None, False)


def test_los_bloques_de_una_base_vieja_aceptan_un_bloqueo_sin_perder_ninguno():
    """res_bloques.reserva_id era NOT NULL y no había bloqueo_id: db._migrar lo cambia solo, y correrla otra vez no
    cambia nada. Los bloques de las reservas que ya estaban siguen, con su UNIQUE."""
    import os

    from sqlalchemy import inspect, text

    from app import db
    from app.reservas import bloqueos
    from app.reservas.reservas import HorarioOcupado

    with sesion() as s:
        neg, ana, sv = _consultorio(s)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        negocio_id = neg.id
        antes = s.execute(select(Bloque.id, Bloque.reserva_id, Bloque.inicio).order_by(Bloque.id)).all()
    with db._engine.begin() as con:
        if db._engine.dialect.name == "sqlite":
            con.execute(text("DROP TABLE res_bloques"))
            con.execute(text(
                "CREATE TABLE res_bloques (id INTEGER NOT NULL PRIMARY KEY, reserva_id VARCHAR(32) NOT NULL REFERENCES "
                "res_reservas (id), recurso_id VARCHAR(32) NOT NULL, inicio DATETIME NOT NULL, "
                "CONSTRAINT uq_res_bloques_recurso_inicio UNIQUE (recurso_id, inicio))"))
            con.execute(text("CREATE INDEX ix_res_bloques_reserva_id ON res_bloques (reserva_id)"))
            con.execute(insert(Bloque), [{"id": i, "reserva_id": r, "recurso_id": ana.id, "inicio": n}
                                         for i, r, n in antes])
        else:
            con.execute(text("ALTER TABLE res_bloques DROP COLUMN bloqueo_id"))
            con.execute(text("ALTER TABLE res_bloques ALTER COLUMN reserva_id SET NOT NULL"))
    for _ in range(2):
        db.iniciar(os.environ["DATABASE_URL"])
        columnas = {c["name"]: c for c in inspect(db._engine).get_columns("res_bloques")}
        assert columnas["bloqueo_id"]["nullable"] and columnas["reserva_id"]["nullable"]
        assert "res_bloques_vieja" not in inspect(db._engine).get_table_names()
        assert {i["name"] for i in inspect(db._engine).get_indexes("res_bloques")} >= {
            "ix_res_bloques_reserva_id", "ix_res_bloques_bloqueo_id"}
    with sesion() as s:
        assert s.execute(select(Bloque.id, Bloque.reserva_id, Bloque.inicio).order_by(Bloque.id)).all() == antes
        s.add(Bloque(recurso_id=ana.id, inicio=bsas(LUNES, "11:00")))  # ni de una reserva ni de un bloqueo
        with pytest.raises(IntegrityError):
            s.flush()
    with pytest.raises(HorarioOcupado):
        bloqueos.ocupar(negocio_id, dia=LUNES, hora="09:00", duracion_minutos=30, ahora=A.AHORA)
    bloqueos.ocupar(negocio_id, dia=LUNES, hora="10:00", duracion_minutos=30, ahora=A.AHORA)
