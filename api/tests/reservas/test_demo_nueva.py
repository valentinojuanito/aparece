"""«Dejar la demo como nueva»: limpia un negocio de demostración y solo ese. Uno real o de prueba se rechaza y no pierde
nada, aunque se llame a la función directo."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from app.db import sesion
from app.reservas import bloqueos, demo_nueva, disponibilidad, llave_agenda, reservas, semilla, turnera
from app.reservas.disponibilidad import NoExiste
from app.reservas.modelos import (
    Acceso, Aviso, Bloque, Bloqueo, CambioDeTurnera, CodigoDeEspera, Contador, DiaSuelto, Envio, Espera, Excepcion,
    FeriadoAbierto, Negocio, Pago, Recurso, Regla, Reserva, Servicio,
)

from . import ayudas as A
from .ayudas import JUEVES, MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")
DEMO, OTRO_DEMO, REAL, PRUEBA = "consultorio-demo", "estetica-demo", "estetica-real", "negocio-de-prueba"
CON_NEGOCIO = (Reserva, Acceso, Aviso, Envio, Espera, Bloqueo, Excepcion, FeriadoAbierto, Pago, DiaSuelto, CambioDeTurnera)


@pytest.fixture()
def base(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        semilla.sembrar(s)
        for id_, datos in ((REAL, {}), (PRUEBA, {"prueba": True})):
            n = A.negocio(s, nombre=f"Negocio {id_}", id=id_, **datos)
            A.recurso(s, n, nombre="Sofía", horario=[(tuple(range(7)), "9:00", "18:00")], id=f"{id_}-rec")
            A.servicio(s, n, nombre="Limpieza", duracion=30, id=f"{id_}-sv")
        s.commit()
    semilla.ocupar_demos(ahora=AHORA)
    return cliente


def _reiniciar(cliente, negocio=DEMO, llave=None):
    return cliente.post(f"/api/reservas/negocios/{negocio}/agenda/demo/reinicio",
                        headers=llave or {"X-Agenda": llave_agenda.generar(negocio).llave})


def _foto(negocio: str) -> dict:
    """Todo lo que tiene un negocio, fila por fila: para saber que algo no cambió."""
    with sesion() as s:
        foto = {c.__tablename__: sorted(s.scalars(select(c.id).where(c.negocio_id == negocio))) for c in CON_NEGOCIO}
        foto["bloques"] = sorted((r, inicio) for r, inicio in s.execute(select(Bloque.recurso_id, Bloque.inicio).join(
            Recurso, Recurso.id == Bloque.recurso_id).where(Recurso.negocio_id == negocio)))
        foto["turnera"] = (s.get(Negocio, negocio).turnera_estado, sorted(
            (r.recurso_id, r.dia, r.desde, r.hasta, r.vale_desde, r.vale_hasta) for r in s.scalars(select(Regla).join(
                Recurso, Recurso.id == Regla.recurso_id).where(Recurso.negocio_id == negocio))))
        foto["codigos"] = s.scalar(select(func.count()).select_from(CodigoDeEspera).where(
            CodigoDeEspera.espera_id.in_(select(Espera.id).where(Espera.negocio_id == negocio))))
        return foto


def _usar(negocio: str, *, dia=MIERCOLES) -> str:
    """Una charla entera: una reserva confirmada con su acceso, su aviso y su mail, otra que la reprograma, alguien en
    la lista de espera, un horario ocupado, un día cerrado y un feriado abierto. Devuelve el id de la primera."""
    with sesion() as s:
        sv = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio, Servicio.sena == 0)
                       .order_by(Servicio.id)).first()
        libre = disponibilidad.horarios_libres(s, sv, dia, dia, ahora=AHORA)
        rec = s.get(Recurso, libre[0].recurso_id)
        una = A.reservar(s, sv, rec, libre[0].inicio, ahora=AHORA)
        ultimo = [h for h in libre if h.recurso_id == rec.id][-1]
        otra = A.reservar(s, sv, rec, ultimo.inicio, ahora=AHORA)
        otra.reprograma_de = una.id
        aviso = Aviso(negocio_id=negocio, tipo="conflicto", reserva_id=una.id)
        e = Espera(negocio_id=negocio, servicio_id=sv.id, desde=bsas(dia), hasta=bsas(JUEVES), nombre="Juana",
                   email="j@ejemplo.com", casilla="j@ejemplo.com", orden=1, baja_llave="c" * 64)
        s.add_all([aviso, e, Acceso(reserva_id=una.id, negocio_id=negocio, huella="a" * 64, origen="web", vence=una.fin)])
        s.flush()
        s.add(CodigoDeEspera(espera_id=e.id, huella="b" * 64, vence=AHORA + timedelta(days=1)))
        for n, de in enumerate(({"reserva_id": una.id}, {"aviso_id": aviso.id}, {"espera_id": e.id})):
            s.add(Envio(clave=f"{negocio}:{n}", tipo="conflicto", destinatario="negocio", negocio_id=negocio,
                        caduca=AHORA + timedelta(days=1), **de))
        s.commit()
        una_id, recurso_id = una.id, rec.id
    bloqueos.ocupar(negocio, dia=JUEVES, hora="21:00", duracion_minutos=30, recurso_id=recurso_id, ahora=AHORA)
    bloqueos.cerrar(negocio, desde=JUEVES + timedelta(days=5), ahora=AHORA)
    bloqueos.abrir_feriado(negocio, semilla.date(2026, 12, 25), ahora=AHORA)
    _tocar_la_turnera(negocio)
    return una_id


def test_la_demo_queda_como_nueva(base):
    nueva = _foto(DEMO)
    assert nueva["res_bloqueos"] and not nueva["res_reservas"]
    with sesion() as s:
        s.add(Contador(fecha=MARTES, negocio_id=DEMO, canal="web", paso="visita", cantidad=3))
        s.commit()
    _usar(DEMO)
    usada = _foto(DEMO)
    assert all(usada[t] != nueva[t] for t in usada if t != "res_pagos"), usada

    r = _reiniciar(base)
    assert r.status_code == 200 and r.json() == {"ok": True, "reservas": 2, "quedan": 0}
    assert _foto(DEMO) == nueva
    with sesion() as s:  # lo que no es de la charla sigue igual
        assert s.scalar(select(func.sum(Contador.cantidad)).where(Contador.negocio_id == DEMO)) == 3
        assert s.get(Negocio, DEMO).activo and s.get(Negocio, DEMO).agenda_huella
    # Repetirlo no cambia nada, y el horario que se había usado se puede reservar de nuevo.
    assert _reiniciar(base).json() == {"ok": True, "reservas": 0, "quedan": 0}
    _usar(DEMO)


def test_el_link_privado_sigue_andando(base):
    llave = {"X-Agenda": llave_agenda.generar(DEMO).llave}
    assert [_reiniciar(base, llave=llave).status_code for _ in range(2)] == [200, 200]


def test_repone_los_turnos_tomados_que_se_liberaron(base):
    antes = _foto(DEMO)["res_bloqueos"]
    del_dia = [b for b in antes if b.startswith(f"{DEMO}-{MIERCOLES:%Y%m%d}")]
    for uno in (del_dia[0], next(b for b in antes if b not in del_dia)):  # uno de un día y otro de otro
        bloqueos.liberar(uno, negocio_id=DEMO)
    assert len(_foto(DEMO)["res_bloqueos"]) == len(antes) - 2
    _reiniciar(base)
    assert _foto(DEMO)["res_bloqueos"] == antes


def test_los_negocios_de_al_lado_quedan_intactos(base):
    for negocio in (REAL, PRUEBA, OTRO_DEMO, DEMO):
        _usar(negocio)
    antes = {n: _foto(n) for n in (REAL, PRUEBA, OTRO_DEMO)}
    assert antes[REAL]["res_reservas"] and antes[REAL]["codigos"] and antes[REAL]["bloques"]
    assert _reiniciar(base).status_code == 200
    assert {n: _foto(n) for n in antes} == antes


@pytest.mark.parametrize("negocio", [REAL, PRUEBA])
def test_uno_que_no_es_demo_se_rechaza_y_no_pierde_nada(base, negocio):
    _usar(negocio)
    antes = _foto(negocio)
    r = _reiniciar(base, negocio)
    assert r.status_code == 403 and "demostración" in r.json()["detail"]
    with pytest.raises(demo_nueva.NoEsDemo):  # sin pasar por la ruta
        demo_nueva.dejar_como_nueva(negocio)
    assert _foto(negocio) == antes


def test_sin_la_llave_de_ese_demo_no_entra(base, monkeypatch):
    clave = "clave-larga-del-panel-de-reservas-0001"
    monkeypatch.setenv("ADMIN_CLAVE", clave)
    _usar(DEMO)
    antes = _foto(DEMO)
    for headers in ({"X-Agenda": "x" * 43}, {"X-Clave": clave}, {"X-Agenda": llave_agenda.generar(OTRO_DEMO).llave}):
        assert _reiniciar(base, llave=headers).status_code == 401
    assert _foto(DEMO) == antes
    with pytest.raises(NoExiste):
        demo_nueva.dejar_como_nueva("no-existe")


def test_un_pago_de_verdad_o_un_turno_en_otra_agenda_no_se_borran(base):
    una = _usar(DEMO)
    with sesion() as s:
        s.add(Pago(reserva_id=una, negocio_id=DEMO, monto=500, estado="aprobado", mp_payment_id="123"))
        s.commit()
    assert _reiniciar(base).json() == {"ok": True, "reservas": 1, "quedan": 1}
    foto = _foto(DEMO)
    assert foto["res_reservas"] == [una] and len(foto["res_pagos"]) == 1 and foto["res_accesos"]
    with sesion() as s:
        s.delete(s.scalars(select(Pago)).one())
        s.get(Reserva, una).id_externo_agenda = "turno-de-alla"
        s.commit()
    assert _reiniciar(base).json() == {"ok": True, "reservas": 0, "quedan": 1}


def test_si_reponer_falla_lo_borrado_queda_borrado(base, monkeypatch):
    def rota(**_):
        raise RuntimeError("no anda")

    _usar(DEMO)
    monkeypatch.setattr(semilla, "ocupar_demos", rota)
    assert _reiniciar(base).status_code == 200
    assert _foto(DEMO)["res_reservas"] == []


def test_no_se_traba_con_una_reserva_que_se_esta_cancelando(base):
    """Confirmar y cancelar toman la reserva y después el negocio; el reinicio, al revés. Con el negocio tomado FOR
    UPDATE, Postgres cortaba a uno de los dos."""
    una = _usar(DEMO)
    with sesion() as s:
        if s.get_bind().dialect.name != "postgresql":
            pytest.skip("SQLite escribe de a uno: no hay filas tomadas")
        s.execute(text("SET LOCAL lock_timeout = '3s'"))
        assert reservas._tomar(s, una) is not None
        with ThreadPoolExecutor(max_workers=1) as hilo:
            reinicio = hilo.submit(demo_nueva.dejar_como_nueva, DEMO, ahora=AHORA)
            try:
                with pytest.raises(TimeoutError):
                    reinicio.result(timeout=1)  # ya tomó el negocio y espera por esta reserva
                assert reservas._compartir_negocio(s, DEMO)  # con FOR UPDATE, acá se trababan
            finally:
                s.rollback()
            assert reinicio.result(timeout=30).quedan == 0


def _tocar_la_turnera(negocio: str) -> None:
    """Lo que se prueba en «Mis horarios» en una charla: otra semana, una para más adelante y un día suelto."""
    with sesion() as s:
        recurso = s.scalars(select(Recurso.id).where(Recurso.negocio_id == negocio).order_by(Recurso.orden)).first()
    turnera.poner_semana(negocio, recurso, turnera.SemanaNueva(horario=[{"dia": 0, "desde": "14:00", "hasta": "16:00"}]),
                         quien="dueno", ahora=AHORA)
    turnera.poner_semana(negocio, recurso, turnera.SemanaNueva(horario=[{"dia": 6, "desde": "22:00", "hasta": "23:00"}],
                                                               vale_desde=JUEVES + timedelta(days=7)),
                         quien="dueno", ahora=AHORA)
    turnera.poner_dia(negocio, recurso, JUEVES, turnera.DiaNuevo(horario=[{"desde": "07:00", "hasta": "08:00"}]),
                      quien="dueno", ahora=AHORA)


def test_la_turnera_del_demo_vuelve_a_la_de_la_semilla(base):
    antes = _foto(DEMO)
    _tocar_la_turnera(DEMO)
    with sesion() as s:
        s.get(Negocio, DEMO).turnera_estado = "para_revisar"
        s.commit()
    assert _foto(DEMO)["turnera"] != antes["turnera"]
    assert _reiniciar(base).status_code == 200
    despues = _foto(DEMO)
    assert despues["turnera"] == antes["turnera"] and despues["turnera"][0] == "aprobada"
    assert despues["res_dias_sueltos"] == [] == despues["res_cambios_turnera"]
    datos = base.get(f"/api/reservas/negocios/{DEMO}/agenda/horarios",
                     headers={"X-Agenda": llave_agenda.generar(DEMO).llave}).json()
    assert datos["historial"] == [] and not datos["se_puede_deshacer"]
    assert all(len(p["horario"]) == 6 and not p["proximas"] and not p["dias_sueltos"] for p in datos["profesionales"])


def test_la_turnera_de_un_negocio_real_no_se_toca(base):
    _tocar_la_turnera(REAL)
    antes = _foto(REAL)
    assert antes["res_dias_sueltos"] and len(antes["res_cambios_turnera"]) == 3
    assert _reiniciar(base, REAL).status_code == 403
    with pytest.raises(demo_nueva.NoEsDemo):
        demo_nueva.dejar_como_nueva(REAL, ahora=AHORA)
    assert _foto(REAL) == antes
