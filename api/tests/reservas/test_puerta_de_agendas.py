"""La puerta de agendas: la misma batería contra la agenda propia y contra una externa (la simulada de los tests), y lo que
pasa cuando un negocio usa una de afuera: apartar, pagar, conflictos, caídas, la lista de espera y la conciliación.

Todos los tests de antes siguen iguales: son los que dicen que con la agenda propia el comportamiento no cambió.
"""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import agenda, avisos, disponibilidad, espera, ficha, metricas, reservas
from app.reservas.agendas import base, conexion, flujo, fuentes, panel
from app.reservas.agendas.base import AgendaCaida, AgendaEnUso, Capacidades, Conexion, HorarioTomado, TurnoDelPuente, Vinculo
from app.reservas.disponibilidad import DatoInvalido, armar_horario_id
from app.reservas.modelos import Aviso, Bloque, Envio, Espera, Negocio, Pago, Reserva
from app.reservas.pagos import flujo as pagos
from app.reservas.reservas import HorarioOcupado, TransicionInvalida

from . import ayudas as A
from .agendas_simulada import Simulada, firmar
from .google_falso import PRINCIPAL, dar_permiso
from .ayudas import AHORA, LUN, LUNES, MAR, bsas
from .mp_falso import conectar
from .test_espera import ANA, BEA, anotar, estado, ofertas, tomar
from .test_mp_avisos import armar_aviso

CUENTA = "123456789"
CONEXION = {"usuario": "sonrisas", "clave": "secreto-de-la-agenda"}
MIN = timedelta(minutes=1)


@pytest.fixture()
def e(mp, resend, monkeypatch):
    """El consultorio de los tests de pagos (lunes de 9 a 10, martes de 9 a 9:30; «Consulta» pide $5.000 de seña), con
    Mercado Pago y la agenda simulada conectados. El reloj, quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setattr(flujo, "_cache", flujo._Cache())
    monkeypatch.setattr(flujo, "_ultima_vuelta", None)
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas", email="turnos@sonrisas.com.ar", telefono="221 555-0000")
        dra = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "10:00"), (MAR, "9:00", "9:30")))
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        s.commit()
        c = SimpleNamespace(id=neg.id, dra=dra.id, control=control.id, consulta=consulta.id, mp=mp, resend=resend)
    conectar(mp, c.id, CUENTA, ahora=AHORA)
    c.sim = Simulada([c.dra])
    monkeypatch.setitem(fuentes.FUENTES, "simulada", c.sim)
    c.vinculos = [{"servicio_id": sv, "id_externo": f"allá-{n}"} for n, sv in enumerate((c.control, c.consulta))]
    usar(c, "simulada")
    return c


def usar(c, fuente, **datos):
    externa = {"conexion": CONEXION, "vinculos": c.vinculos} if fuente != "propia" else {}
    return panel.guardar(c.id, panel.DatosDeAgenda(fuente=fuente, **externa | datos), ahora=AHORA)


def pedir(c, hora="9:00", servicio="consulta", quien=ANA, ahora=AHORA, canal="claude", **datos):
    nombre, email, telefono = quien
    return pagos.reservar(armar_horario_id(getattr(c, servicio), c.dra, bsas(LUNES, hora)), nombre, telefono, email,
                          canal=canal, ahora=ahora, **datos)


def libres(c, servicio="consulta", ahora=AHORA):
    return disponibilidad.consultar_horarios(c.id, getattr(c, servicio), LUNES.isoformat(), LUNES.isoformat(), ahora=ahora)


def horas(c, servicio="consulta", ahora=AHORA):
    return A.horas(libres(c, servicio, ahora).horarios)


def fila(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


def pagar(c, reserva_id, ahora=AHORA, pago_id=None):
    """Llega el aviso de un pago aprobado. Devuelve (número de pago, resultado)."""
    pago_id = pago_id or c.mp.nuevo_pago(cobrador=CUENTA, referencia=reserva_id, estado="approved", visible_para=CUENTA)
    query, encabezados, cuerpo = armar_aviso(pago_id, momento=ahora)
    _, evento = pagos.recibir_aviso(query=query, encabezados=encabezados, cuerpo=cuerpo, ahora=ahora,
                                    proveedor="mercadopago")
    return pago_id, pagos.procesar_evento(evento, ahora=ahora) if evento else None


def tipos_de_aviso(c) -> list[str]:
    with sesion() as s:
        return sorted(s.scalars(select(Aviso.tipo).where(Aviso.negocio_id == c.id, Aviso.tipo != "mp_conectado")))


def bloques(reserva_id) -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(Bloque).where(Bloque.reserva_id == reserva_id))


# --- El contrato: vale para cualquier agenda ---


@pytest.fixture(params=["propia", "simulada", "google"])
def a(request, e, google):
    """Cada adaptador, con dos reservas retenidas para el mismo horario, sin ocupar nada todavía. Google, con su API
    simulada (google_falso.py)."""
    usar(e, "propia")
    with sesion() as s:
        neg = s.get(Negocio, e.id)
        for nombre in ("una", "otra"):
            r = Reserva(negocio_id=e.id, servicio_id=e.consulta, recurso_id=e.dra, inicio=bsas(LUNES, "9:00"),
                        fin=bsas(LUNES, "9:30"), buffer_minutos=0, estado="retenida", vence=AHORA + 15 * MIN, sena=5000,
                        cliente_nombre="Ana Pérez", cliente_telefono="+5491155550001")
            s.add(r)
            s.flush()
            setattr(e, nombre, TurnoDelPuente.de(r))
        s.commit()
        e.negocio, e.servicio = neg, s.get(disponibilidad.Servicio, e.consulta)
    e.agenda, e.nombre = fuentes.la(request.param), request.param
    e.conexion = Conexion(e.id, CONEXION, (Vinculo(e.consulta, None, "allá"),))
    if request.param == "google":
        e.conexion = Conexion(e.id, dar_permiso(google), (Vinculo(e.consulta, None, PRINCIPAL),))
    return e


def _libres(a) -> set:
    return {(h.recurso_id, h.inicio) for h in a.agenda.horarios_libres(a.negocio, a.servicio, LUNES, LUNES,
                                                                      conexion=a.conexion, ahora=AHORA)}


def _soltar_en_el_puente(turno):
    with sesion() as s:
        s.get(Reserva, turno.reserva_id).estado = "vencida"
        s.commit()


def test_contrato_dice_quien_es_y_lo_que_puede(a):
    puede = a.agenda.capacidades()
    assert isinstance(puede, Capacidades) and a.agenda.nombre == a.nombre and a.agenda.marca
    if puede.avisos:
        with pytest.raises(base.FirmaInvalida):
            a.agenda.leer_aviso({"x-firma": "0" * 64}, b"x", query={}, ahora=AHORA)
    else:
        with pytest.raises(base.NoSoportado):
            a.agenda.leer_aviso({}, b"x", query={}, ahora=AHORA)


def test_contrato_los_horarios_traen_su_profesional(a):
    nueve, y_media = (a.dra, bsas(LUNES, "9:00")), (a.dra, bsas(LUNES, "9:30"))
    assert {nueve, y_media} <= _libres(a)


def test_contrato_apartar_ocupa_una_vez_y_no_deja_entrar_a_otra(a):
    id_externo = a.agenda.apartar(a.una, conexion=a.conexion)
    assert id_externo and a.agenda.apartar(a.una, conexion=a.conexion) == id_externo
    assert (a.dra, bsas(LUNES, "9:00")) not in _libres(a) and (a.dra, bsas(LUNES, "9:30")) in _libres(a)
    with pytest.raises(HorarioTomado):
        a.agenda.apartar(a.otra, conexion=a.conexion)
    with pytest.raises(HorarioTomado):
        a.agenda.confirmar(None, a.otra, conexion=a.conexion)


def test_contrato_confirmar_vale_apartado_o_no_y_repetirlo_no_anota_dos(a):
    apartado = a.agenda.apartar(a.una, conexion=a.conexion)
    firme = a.agenda.confirmar(apartado, a.una, conexion=a.conexion)
    assert a.agenda.confirmar(firme, a.una, conexion=a.conexion) == firme
    assert a.agenda.confirmar(None, a.una, conexion=a.conexion) == firme


def test_contrato_liberar_devuelve_el_horario_y_repetirlo_no_es_un_error(a):
    id_externo = a.agenda.apartar(a.una, conexion=a.conexion)
    _soltar_en_el_puente(a.una)
    for _ in range(2):
        a.agenda.liberar(id_externo, conexion=a.conexion)
    assert (a.dra, bsas(LUNES, "9:00")) in _libres(a)
    assert a.agenda.apartar(a.otra, conexion=a.conexion)


def test_contrato_los_cambios_no_traen_nada_de_la_persona_y_dan_un_cursor(a):
    a.agenda.apartar(a.una, conexion=a.conexion)
    cambios = a.agenda.cambios_desde(None, conexion=a.conexion)
    assert isinstance(cambios, base.Cambios)
    assert a.agenda.cambios_desde(cambios.cursor, conexion=a.conexion).turnos == ()
    assert "Ana" not in repr(cambios) and "secreto" not in repr(a.conexion)


def test_la_propia_no_suelta_los_bloques_de_una_reserva_viva(e):
    usar(e, "propia")
    hecha = pedir(e, servicio="control")
    with pytest.raises(ValueError):
        fuentes.la("propia").liberar(hecha.reserva_id, conexion=Conexion(e.id, {}))
    assert bloques(hecha.reserva_id) == 6


# --- Con la agenda propia no pasa nada nuevo ---


def test_con_la_propia_no_se_habla_con_ninguna_agenda_ni_se_anota_nada(e, monkeypatch):
    usar(e, "propia")
    for nombre in ("_abrir", "_pedir", "_tomar_la_palabra", "_leer"):
        monkeypatch.setattr(flujo, nombre, lambda *a, **k: pytest.fail("habló con una agenda"))
    assert horas(e) == ["09:00", "09:30"] and libres(e).avisos == []
    con_sena, sin_sena = pedir(e), pedir(e, "9:30", "control", BEA)
    assert (con_sena.estado, sin_sena.estado) == ("retenida", "confirmada")
    assert pagar(e, con_sena.reserva_id)[1] == "confirmada"
    reservas.cancelar_por_el_negocio(sin_sena.reserva_id, negocio_id=e.id, ahora=AHORA)
    assert flujo.tarea_periodica(ahora=AHORA) == 0
    for reserva_id in (con_sena.reserva_id, sin_sena.reserva_id):
        r = fila(reserva_id)
        assert (r.id_externo_agenda, r.agenda_en_uso, r.agenda_revisar, r.sena_vista) == (None,) * 4
    assert e.sim.llamadas == []


def test_un_negocio_nuevo_usa_la_propia(base):
    with sesion() as s:
        neg = A.negocio(s, "Nuevo")
        s.commit()
        assert neg.fuente_agenda == "propia" and not fuentes.externa(neg)


# --- RESERVAS_SOLO_DEMO ---


def test_solo_demo_cerrado_un_negocio_real_sigue_con_la_propia_aunque_tenga_otra_cargada(e, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    e.sim.ocupar(bsas(LUNES, "9:00"))
    assert horas(e, "control") == ["09:00", "09:30"]
    hecha = pedir(e, servicio="control")
    assert hecha.estado == "confirmada" and fila(hecha.reserva_id).id_externo_agenda is None
    assert flujo.tarea_periodica(ahora=AHORA) == 0
    assert not flujo.conciliar(e.id, ahora=AHORA)
    cuerpo = e.id.encode()
    assert flujo.recibir_aviso("simulada", query={}, encabezados={"x-firma": firmar(cuerpo)}, cuerpo=cuerpo) == (200, None)
    assert e.sim.llamadas == [] and panel.ver(e.id).en_uso is False


def test_solo_demo_cerrado_el_demo_si_puede_usar_una_externa(e, monkeypatch):
    with sesion() as s:
        s.get(Negocio, e.id).demo = True
        s.commit()
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    e.sim.ocupar(bsas(LUNES, "9:00"))
    assert horas(e, "control") == ["09:30"] and panel.ver(e.id).en_uso


# --- Ver horarios: caché, caídas y lo que se dice ---


def test_se_ofrece_lo_del_puente_que_ademas_esta_libre_afuera(e):
    """La agenda externa dice que hay lugar de 8 a 20, pero el negocio atiende en el puente de 9 a 10: nunca agrega."""
    assert horas(e) == ["09:00", "09:30"]
    e.sim.ocupar(bsas(LUNES, "9:00"))
    flujo.olvidar(e.id)
    assert horas(e) == ["09:30"]


def test_la_cache_dura_60_segundos_y_se_borra_al_apartar_y_al_liberar(e, monkeypatch):
    reloj = SimpleNamespace(ahora=1000.0)
    monkeypatch.setattr(flujo.time, "monotonic", lambda: reloj.ahora)
    horas(e), horas(e)
    assert e.sim.cuantas("horarios_libres") == 1
    e.sim.ocupar(bsas(LUNES, "9:30"))
    reloj.ahora += 59
    assert horas(e) == ["09:00", "09:30"] and e.sim.cuantas("horarios_libres") == 1
    reloj.ahora += 2
    assert horas(e) == ["09:00"] and e.sim.cuantas("horarios_libres") == 2

    hecha = pedir(e)
    assert horas(e) == [] and (antes := e.sim.cuantas("horarios_libres"))
    assert horas(e) == [] and e.sim.cuantas("horarios_libres") == antes
    reservas.cancelar_por_el_negocio(hecha.reserva_id, negocio_id=e.id, ahora=AHORA)
    assert horas(e) == ["09:00"]


def test_lo_leido_mientras_algo_cambiaba_no_queda_en_la_cache(e):
    version = flujo._cache.version(e.id)
    flujo.olvidar(e.id)
    flujo._cache.guardar(e.id, e.consulta, {LUNES: frozenset()}, version, flujo.time.monotonic())
    assert flujo._cache.leer(e.id, e.consulta, [LUNES]) == {}


def test_se_respeta_cuantos_dias_acepta_por_consulta(e):
    e.sim.dias_por_consulta = 3
    disponibilidad.consultar_horarios(e.id, e.consulta, LUNES.isoformat(), (LUNES + timedelta(days=7)).isoformat(),
                                      ahora=AHORA)
    tandas = [(ll[1], ll[2]) for ll in e.sim.llamadas if ll[0] == "horarios_libres"]
    assert tandas[0][0] == LUNES and tandas[-1][1] == LUNES + timedelta(days=7)
    assert all((hasta - desde).days < 3 for desde, hasta in tandas)
    assert all(b[0] == a[1] + timedelta(days=1) for a, b in zip(tandas, tandas[1:]))


def test_con_la_agenda_caida_ver_horarios_avisa_y_no_inventa(e, caplog, monkeypatch):
    e.sim.caida = {"todo"}
    with caplog.at_level(logging.INFO):
        visto = libres(e)
    assert visto.horarios == [] and visto.avisos == [disponibilidad.AVISO_AGENDA_CAIDA]
    with pytest.raises(AgendaCaida, match="No se reservó nada"):
        pedir(e)
    with pytest.raises(AgendaCaida):
        espera.anotar(e.id, e.control, LUNES.isoformat(), LUNES.isoformat(), *ANA, canal="claude", ahora=AHORA)
    publica = ficha.ver_negocio(e.id, ahora=AHORA)
    assert disponibilidad.AVISO_AGENDA_CAIDA in publica.avisos
    assert all(sv.primer_horario_manana is None for sv in publica.servicios)
    with sesion() as s:
        assert not s.scalars(select(Reserva)).all() and not s.scalars(select(Espera)).all()
    assert "secreto" not in caplog.text and "no contesta" not in caplog.text
    # El error no queda guardado: cuando vuelve, vuelve. Como recién falló, por unos segundos no se le pregunta de
    # nuevo (una agenda colgada no puede tener a todos los pedidos esperándola): mientras tanto, nada sin chequear.
    e.sim.caida = set()
    assert horas(e) == []
    ahora = flujo.time.monotonic()
    monkeypatch.setattr(flujo.time, "monotonic", lambda: ahora + flujo.SEGUNDOS_SIN_MIRAR + 1)
    assert horas(e) == ["09:00", "09:30"]
    assert ficha.ver_negocio(e.id, ahora=AHORA).servicios[0].primer_horario_manana.inicio == bsas(LUNES, "9:00")


def test_la_ficha_espera_una_sola_vez_a_una_agenda_caida(e):
    e.sim.caida = {"horarios_libres"}
    ficha.ver_negocio(e.id, ahora=AHORA)
    assert e.sim.cuantas("horarios_libres") == 1


def test_un_servicio_sin_vincular_no_se_ofrece_y_los_demas_si(e):
    e.vinculos = e.vinculos[:1]
    usar(e, "simulada")
    assert libres(e, "consulta").avisos == [disponibilidad.AVISO_AGENDA_CAIDA] and horas(e, "control")
    primeros = {sv.nombre: sv.primer_horario_manana for sv in ficha.ver_negocio(e.id, ahora=AHORA).servicios}
    assert primeros["Consulta"] is None and primeros["Control"] is not None


def test_una_agenda_que_no_existe_es_una_caida_y_no_la_propia(e, monkeypatch):
    monkeypatch.delitem(fuentes.FUENTES, "simulada")
    assert libres(e).horarios == [] and libres(e).avisos == [disponibilidad.AVISO_AGENDA_CAIDA]
    with pytest.raises(AgendaCaida):
        pedir(e)


def test_si_no_aparta_los_horarios_salen_sujetos_a_confirmacion(e):
    assert libres(e).avisos == [] and pedir(e).avisos == []
    e.sim.provisionales = False
    assert libres(e).avisos == [disponibilidad.AVISO_SUJETO]
    assert disponibilidad.AVISO_SUJETO in ficha.ver_negocio(e.id, ahora=AHORA).avisos
    assert disponibilidad.AVISO_SUJETO in pedir(e, "9:30", quien=BEA).avisos
    assert "sujetos a confirmación" in disponibilidad.AVISO_SUJETO


# --- Reservar ---


def test_con_sena_se_aparta_y_el_pago_lo_deja_firme(e):
    hecha = pedir(e)
    [turno] = e.sim.de(hecha.reserva_id)
    assert hecha.estado == "retenida" and hecha.link_pago and not turno.firme
    assert fila(hecha.reserva_id).id_externo_agenda == turno.id
    # Pedirla de nuevo no aparta otra vez.
    assert pedir(e).reserva_id == hecha.reserva_id and e.sim.cuantas("apartar") == 1

    assert pagar(e, hecha.reserva_id)[1] == "confirmada"
    [turno] = e.sim.de(hecha.reserva_id)
    r = fila(hecha.reserva_id)
    assert turno.firme and (r.estado, r.id_externo_agenda, r.agenda_en_uso) == ("confirmada", turno.id, None)
    assert tipos_de_aviso(e) == []


def test_sin_sena_se_anota_firme_antes_de_confirmar(e):
    hecha = pedir(e, servicio="control")
    [turno] = e.sim.de(hecha.reserva_id)
    assert hecha.estado == "confirmada" and turno.firme and e.sim.cuantas("apartar") == 0
    r = fila(hecha.reserva_id)
    assert r.confirmada_en == AHORA and r.vence is None and r.id_externo_agenda == turno.id
    with sesion() as s:
        assert sorted(s.scalars(select(Envio.destinatario).where(Envio.reserva_id == r.id))) == ["negocio", "persona"]
    otra_vez = pedir(e, servicio="control")
    assert otra_vez.reserva_id == hecha.reserva_id and otra_vez.ya_existia and e.sim.cuantas("confirmar") == 1


def test_una_con_sena_no_se_confirma_nunca_por_el_camino_de_las_que_no_tienen(e):
    hecha = pedir(e)
    with pytest.raises(TransicionInvalida):
        reservas.terminar_sin_sena(hecha.reserva_id, ahora=AHORA)
    assert fila(hecha.reserva_id).estado == "retenida"


def test_afuera_no_va_nada_de_la_persona(e):
    pagar(e, pedir(e).reserva_id)
    pedir(e, "9:30", "control", BEA)
    flujo.conciliar(e.id, ahora=AHORA)
    mandado = repr(e.sim.llamadas)
    for dato in ("Ana Pérez", "Bea", "5555", "correo.com.ar"):
        assert dato not in mandado


@pytest.mark.parametrize("servicio", ["consulta", "control"])
def test_si_lo_toman_afuera_justo_antes_no_queda_nada_reservado(e, servicio):
    horas(e, servicio)  # queda en la caché como libre
    e.sim.ocupar(bsas(LUNES, "9:00"))
    with pytest.raises(HorarioOcupado):
        pedir(e, servicio=servicio)
    with sesion() as s:
        [r] = s.scalars(select(Reserva)).all()
        assert r.estado == "cancelada" and s.scalar(select(func.count()).select_from(Bloque)) == 0
        assert not s.scalars(select(Envio).where(Envio.reserva_id == r.id)).all()


@pytest.mark.parametrize("servicio, operacion", [("consulta", "apartar"), ("control", "confirmar")])
def test_si_se_cae_al_anotar_no_queda_nada_reservado_y_se_puede_repetir(e, servicio, operacion):
    e.sim.caida = {operacion}
    with pytest.raises(AgendaCaida):
        pedir(e, servicio=servicio)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Bloque)) == 0 and e.mp.preferencias == {}
    e.sim.caida = set()
    assert pedir(e, servicio=servicio).estado == ("retenida" if servicio == "consulta" else "confirmada")


@pytest.mark.parametrize("servicio, operacion", [("consulta", "apartar"), ("control", "confirmar")])
def test_si_se_corta_la_respuesta_la_conciliacion_saca_el_resto(e, servicio, operacion):
    """Allá quedó anotado y acá no: el horario no puede quedar tapado para siempre."""
    e.sim.cortada = {operacion}
    with pytest.raises(AgendaCaida):
        pedir(e, servicio=servicio)
    e.sim.cortada = set()
    assert len(e.sim.turnos) == 1
    assert flujo.conciliar(e.id, ahora=AHORA) and e.sim.turnos == {}
    assert horas(e, servicio) == ["09:00", "09:30"]


def test_si_se_corta_el_proceso_despues_de_apartar_la_conciliacion_lo_encuentra_y_despues_lo_suelta(e):
    """Allá quedó apartado, acá la reserva está retenida y sin saberlo. Se lee mientras otro pedido habla por ella, y
    después: el cursor no lo puede dejar atrás."""
    hecha = pedir(e)
    [turno] = e.sim.de(hecha.reserva_id)
    with sesion() as s:
        r = s.get(Reserva, hecha.reserva_id)
        r.id_externo_agenda, r.agenda_en_uso = None, AHORA + flujo.EN_USO
        s.commit()
    flujo.conciliar(e.id, ahora=AHORA)
    assert fila(hecha.reserva_id).id_externo_agenda is None
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert fila(hecha.reserva_id).id_externo_agenda == turno.id
    flujo.conciliar(e.id, ahora=AHORA + 20 * MIN)
    assert e.sim.turnos == {}


def test_un_turno_con_un_numero_que_no_es_de_esta_base_no_se_toca(e):
    suyo = e.sim.ocupar(bsas(LUNES, "9:00"))
    e.sim.turnos[suyo] = replace(e.sim.turnos[suyo], reserva_id="f" * 32)
    flujo.conciliar(e.id, ahora=AHORA)
    assert suyo in e.sim.turnos


def test_doble_reserva_por_web_y_por_agente_con_la_agenda_lenta(e):
    """Los dos miran a la vez, los dos ven el horario libre, y la agenda tarda: se lo queda uno solo, en los dos lados."""
    e.sim.latencia = 0.15
    salida = threading.Barrier(2)

    def pide(quien, canal):
        salida.wait()
        try:
            return pedir(e, quien=quien, canal=canal)
        except HorarioOcupado as error:
            return error

    with ThreadPoolExecutor(2) as hilos:
        hechas = list(hilos.map(pide, (ANA, BEA), ("web", "claude")))
    [ganadora] = [h for h in hechas if not isinstance(h, HorarioOcupado)]
    assert ganadora.estado == "retenida" and ganadora.link_pago
    [turno] = e.sim.turnos.values()
    assert turno.reserva_id == ganadora.reserva_id and bloques(ganadora.reserva_id) == 6


@pytest.mark.parametrize("servicio", ["consulta", "control"])
def test_el_mismo_pedido_dos_veces_a_la_vez_es_una_sola_reserva(e, servicio):
    e.sim.latencia = 0.15
    salida = threading.Barrier(2)

    def pide(_):
        salida.wait()
        try:
            return pedir(e, servicio=servicio)
        except AgendaEnUso:  # con seña, el otro todavía no sabe si el horario es suyo: que espere, sin link para pagar
            return None

    with ThreadPoolExecutor(2) as hilos:
        hechas = [h for h in hilos.map(pide, range(2)) if h is not None]
    una = hechas[0]
    assert {h.reserva_id for h in hechas} == {una.reserva_id} and len(e.sim.turnos) == 1
    assert len(hechas) == 2 or servicio == "consulta"
    final = "retenida" if servicio == "consulta" else "confirmada"
    assert fila(una.reserva_id).estado == final and pedir(e, servicio=servicio).estado == final


def test_mientras_no_se_sabe_si_se_aparto_no_hay_link_para_pagar(e, monkeypatch):
    """El pedido repetido llega mientras el primero espera a la agenda, que termina diciendo que el horario es de otro."""
    apartar, repetido = e.sim.apartar, []

    def lento(*args, **kwargs):
        monkeypatch.setattr(e.sim, "apartar", apartar)
        with pytest.raises(AgendaEnUso) as error:
            pedir(e)
        repetido.append(error.value)
        e.sim.ocupar(bsas(LUNES, "9:00"))
        return apartar(*args, **kwargs)

    monkeypatch.setattr(e.sim, "apartar", lento)
    with pytest.raises(HorarioOcupado):
        pedir(e)
    assert repetido and e.mp.preferencias == {}
    with sesion() as s:
        assert [r.estado for r in s.scalars(select(Reserva))] == ["cancelada"]


@pytest.mark.parametrize("servicio", ["consulta", "control"])
def test_si_la_base_se_ocupa_al_abrir_la_conexion_no_queda_nada_tomado(e, servicio, monkeypatch):
    abrir, veces = flujo._abrir, []

    def ocupada(negocio):
        veces.append(1)
        if len(veces) == 2:  # la primera es al mirar los horarios
            raise reservas.BaseOcupada("probá de nuevo")
        return abrir(negocio)

    monkeypatch.setattr(flujo, "_abrir", ocupada)
    with pytest.raises(AgendaCaida):
        pedir(e, servicio=servicio)
    with sesion() as s:
        [r] = s.scalars(select(Reserva)).all()
    assert r.estado == "cancelada" and r.agenda_en_uso is None and bloques(r.id) == 0
    assert pedir(e, servicio=servicio).reserva_id != r.id


def test_si_se_corta_el_proceso_a_mitad_el_pedido_repetido_lo_termina(e):
    """La reserva sin seña quedó retenida y sin anotar: nadie la dice confirmada, y repetir el pedido la completa."""
    negocio, mirada = flujo._mirar_el_horario(armar_horario_id(e.control, e.dra, bsas(LUNES, "9:00")), AHORA)
    a_medias = reservas.retener(armar_horario_id(e.control, e.dra, bsas(LUNES, "9:00")), ANA[0], ANA[2], ANA[1],
                                canal="claude", ahora=AHORA, agenda=mirada)
    assert a_medias.estado == "retenida" and not a_medias.falta_pagar_sena and "todavía no está confirmado" in \
        a_medias.proximo_paso
    completa = pedir(e, servicio="control")
    assert completa.reserva_id == a_medias.reserva_id and completa.estado == "confirmada"


def test_una_retenida_que_vence_y_una_cancelada_se_sueltan_afuera(e):
    vence, cancela = pedir(e), pedir(e, "9:30", "control", BEA)
    reservas.cancelar_por_el_negocio(cancela.reserva_id, negocio_id=e.id, ahora=AHORA)
    assert e.sim.de(cancela.reserva_id) == [] and e.sim.de(vence.reserva_id)
    despues = AHORA + 16 * MIN
    flujo.conciliar(e.id, ahora=despues)
    assert e.sim.turnos == {} and fila(vence.reserva_id).id_externo_agenda is None


def test_si_no_se_puede_soltar_la_cancelacion_vale_igual_y_se_reintenta(e):
    hecha = pedir(e, servicio="control")
    e.sim.caida = {"liberar"}
    assert reservas.cancelar_por_el_negocio(hecha.reserva_id, negocio_id=e.id, ahora=AHORA).estado == "cancelada"
    assert e.sim.de(hecha.reserva_id) and fila(hecha.reserva_id).agenda_en_uso is None
    e.sim.caida = set()
    flujo.conciliar(e.id, ahora=AHORA)
    assert e.sim.turnos == {}


# --- Conflictos ---


@pytest.mark.parametrize("aparta", [True, False])
def test_sena_pagada_con_el_horario_tomado_afuera_es_un_conflicto(e, aparta):
    """El caso que más importa. Con provisionales, el negocio borró el turno apartado y puso otro; sin provisionales, lo
    tomaron mientras la persona pagaba."""
    e.sim.provisionales = aparta
    hecha = pedir(e)
    if aparta:
        e.sim.borrar(fila(hecha.reserva_id).id_externo_agenda)
    e.sim.ocupar(bsas(LUNES, "9:00"))
    momento = AHORA + 3 * MIN
    pago_id, resultado = pagar(e, hecha.reserva_id, momento)

    assert resultado == "conflicto"
    r = fila(hecha.reserva_id)
    assert (r.estado, r.confirmada_en, r.agenda_en_uso) == ("conflicto", None, None) and bloques(r.id) == 0
    with sesion() as s:
        [pago] = s.scalars(select(Pago)).all()
        assert (pago.estado, pago.mp_payment_id) == ("pago_sin_turno", pago_id)  # no suma en las señas cobradas
    assert tipos_de_aviso(e) == ["conflicto"] and e.sim.de(r.id) == []

    avisos.despachar(ahora=momento)
    [a_la_persona] = e.resend.a(ANA[1])
    assert "NO quedó confirmado" in a_la_persona.texto and "$5.000" in a_la_persona.texto.replace("$ ", "$")
    assert "Mercado Pago del negocio" in a_la_persona.texto
    assert "devolv" in [m for m in e.resend.a("turnos@sonrisas.com.ar") if "ocupado" in m.asunto][0].texto

    # La persona ve qué pasó, sin link para pagar otra vez, y no hay nada que cancelar.
    publica = reservas.publicar_por_id(r.id, ahora=momento)
    assert publica.estado == "conflicto" and publica.link_pago is None and not publica.falta_pagar_sena
    assert publica.pago_sin_turno and "no hay turno" in publica.proximo_paso
    with pytest.raises(TransicionInvalida):
        reservas.cancelar_por_el_negocio(r.id, negocio_id=e.id, ahora=momento)
    # El dueño lo ve en su agenda; las métricas no lo cuentan como confirmado ni como seña cobrada.
    [turno] = [t for d in agenda.ver(e.id, con_clave=True, ahora=momento).dias for t in d.turnos]
    assert turno.estado == "conflicto" and not turno.sena_pagada
    total = metricas.calcular("2026-12-13", "2026-12-13", e.id, ahora=momento).totales[0]
    assert (total.reservas, total.confirmadas, total.senas_cobradas) == (1, 0, 0)

    # El mismo aviso, y la búsqueda de pagos, no cambian nada ni mandan otro mail.
    assert pagar(e, r.id, momento, pago_id)[1] in (None, "ya_registrado")
    pagos.tarea_periodica(ahora=momento + 5 * MIN)
    avisos.despachar(ahora=momento + 5 * MIN)
    assert tipos_de_aviso(e) == ["conflicto"] and len(e.resend.a(ANA[1])) == 1


def test_un_segundo_pago_sobre_un_conflicto_queda_sin_turno(e):
    e.sim.provisionales = False
    hecha = pedir(e)
    e.sim.ocupar(bsas(LUNES, "9:00"))
    assert pagar(e, hecha.reserva_id)[1] == "conflicto"
    assert pagar(e, hecha.reserva_id)[1] == "pago_sin_turno"
    assert fila(hecha.reserva_id).estado == "conflicto" and tipos_de_aviso(e) == ["conflicto", "pago_sin_turno"]


def test_el_mail_de_conflicto_no_sale_si_el_negocio_ya_devolvio(e):
    e.sim.provisionales = False
    hecha = pedir(e)
    e.sim.ocupar(bsas(LUNES, "9:00"))
    pagar(e, hecha.reserva_id)
    with sesion() as s:
        s.scalars(select(Pago)).one().estado = "devuelto"
        s.commit()
    avisos.despachar(ahora=AHORA)
    assert e.resend.a(ANA[1]) == []


def test_el_horario_de_un_conflicto_no_se_ofrece(e):
    e.sim.provisionales = False
    hecha = pedir(e)
    e.sim.ocupar(bsas(LUNES, "9:00"))
    pagar(e, hecha.reserva_id)
    assert horas(e) == ["09:30"]


def test_pago_con_la_agenda_caida_no_confirma_guarda_el_lugar_y_termina_cuando_vuelve(e):
    hecha = pedir(e)
    e.sim.caida = {"todo"}
    momento = AHORA + 14 * MIN
    assert pagar(e, hecha.reserva_id, momento)[1] is None
    r = fila(hecha.reserva_id)
    assert r.estado == "retenida" and r.sena_vista == momento and r.vence > AHORA + 20 * MIN and bloques(r.id) == 6
    publica = reservas.publicar_por_id(r.id, ahora=momento)
    assert publica.link_pago is None and not publica.falta_pagar_sena and "no la pagues de nuevo" in publica.proximo_paso
    # Pasa el rato en que hubiera vencido: nadie se lo queda y afuera no se suelta.
    despues = AHORA + 18 * MIN
    pagos.tarea_periodica(ahora=despues)
    assert fila(r.id).estado == "retenida" and e.sim.de(r.id)
    e.sim.caida = set()
    flujo.soltar_pendientes(e.id, ahora=AHORA + timedelta(hours=1))
    assert e.sim.de(r.id)
    pagos.tarea_periodica(ahora=despues + 2 * MIN)
    assert fila(r.id).estado == "confirmada" and e.sim.de(r.id)[0].firme and tipos_de_aviso(e) == []


def test_mientras_espera_a_la_agenda_el_duenio_ve_la_sena_paga(e):
    hecha = pedir(e)
    e.sim.caida = {"todo"}
    pagar(e, hecha.reserva_id)
    [turno] = [t for d in agenda.ver(e.id, con_clave=True, ahora=AHORA).dias for t in d.turnos]
    assert turno.estado == "retenida" and turno.sena_pagada


def test_si_devuelven_la_sena_mientras_se_espera_a_la_agenda_el_lugar_se_suelta(e):
    hecha = pedir(e)
    e.sim.caida = {"todo"}
    pago_id, _ = pagar(e, hecha.reserva_id)
    assert fila(hecha.reserva_id).sena_vista
    e.mp.pagos[pago_id]["status"] = "refunded"
    pagos.tarea_periodica(ahora=AHORA + 2 * MIN)
    assert fila(hecha.reserva_id).sena_vista is None
    e.sim.caida = set()
    despues = AHORA + 30 * MIN
    flujo.conciliar(e.id, ahora=despues)
    assert e.sim.turnos == {} and tipos_de_aviso(e) == []
    assert "ya está paga" not in reservas.publicar_por_id(hecha.reserva_id, ahora=despues).proximo_paso


def test_el_mail_del_conflicto_sale_aunque_el_turno_ya_haya_empezado(e):
    hecha = pedir(e, ahora=bsas(LUNES, "8:50") - timedelta(hours=12))
    pagado = bsas(LUNES, "8:50") - timedelta(hours=12)
    empezado = bsas(LUNES, "9:05")
    assert reservas.registrar_conflicto(hecha.reserva_id, "777", monto=5000, pagado=pagado, ahora=empezado) == "conflicto"
    avisos.despachar(ahora=empezado)
    assert [m for m in e.resend.entregados if m.asunto.startswith("No pudimos confirmar tu turno")]


def test_pago_tardio_con_el_horario_libre_en_los_dos_lados_confirma(e):
    hecha = pedir(e)
    despues = AHORA + 30 * MIN
    flujo.conciliar(e.id, ahora=despues)
    assert e.sim.turnos == {}
    assert pagar(e, hecha.reserva_id, despues)[1] == "confirmada" and e.sim.de(hecha.reserva_id)[0].firme


def test_pago_tardio_con_el_horario_de_otra_del_puente_sigue_siendo_pago_sin_turno(e):
    hecha = pedir(e)
    despues = AHORA + 30 * MIN
    otra = pedir(e, quien=BEA, servicio="control", ahora=despues)
    assert pagar(e, hecha.reserva_id, despues)[1] == "pago_sin_turno"
    assert tipos_de_aviso(e) == ["pago_sin_turno"] and fila(hecha.reserva_id).estado == "vencida"
    assert [t.reserva_id for t in e.sim.turnos.values()] == [otra.reserva_id]


def test_dos_avisos_del_mismo_pago_a_la_vez_confirman_una_vez(e):
    hecha = pedir(e)
    e.sim.latencia = 0.15
    pago_id = e.mp.nuevo_pago(cobrador=CUENTA, referencia=hecha.reserva_id, estado="approved", visible_para=CUENTA)
    with ThreadPoolExecutor(2) as hilos:
        resultados = list(hilos.map(lambda n: pagar(e, hecha.reserva_id, AHORA + n * timedelta(seconds=1), pago_id)[1],
                                    range(2)))
    assert "confirmada" in resultados and set(resultados) <= {"confirmada", "ya_registrado", None}
    assert len(e.sim.de(hecha.reserva_id)) == 1 and tipos_de_aviso(e) == []


def test_si_la_cancelan_mientras_se_habla_con_la_agenda_el_pago_queda_sin_turno(e, monkeypatch):
    hecha = pedir(e)
    confirmar = e.sim.confirmar

    def cancelan_en_el_medio(*args, **kwargs):
        reservas.cancelar_por_el_negocio(hecha.reserva_id, negocio_id=e.id, ahora=AHORA)
        return confirmar(*args, **kwargs)

    monkeypatch.setattr(e.sim, "confirmar", cancelan_en_el_medio)
    assert pagar(e, hecha.reserva_id)[1] == "pago_sin_turno"
    assert fila(hecha.reserva_id).estado == "cancelada" and e.sim.turnos == {}


# --- La conciliación ---


def test_un_turno_que_desaparece_afuera_queda_para_revisar_y_no_se_cancela(e):
    hecha = pedir(e, servicio="control")
    flujo.conciliar(e.id, ahora=AHORA)
    e.sim.borrar(fila(hecha.reserva_id).id_externo_agenda)
    for n in range(3):
        flujo.conciliar(e.id, ahora=AHORA + n * 5 * MIN)
    r = fila(hecha.reserva_id)
    assert r.estado == "confirmada" and r.agenda_revisar == AHORA and bloques(r.id) == 6
    assert tipos_de_aviso(e) == ["turno_para_revisar"] and panel.ver(e.id).por_revisar == 1
    [turno] = [t for d in agenda.ver(e.id, con_clave=True, ahora=AHORA).dias for t in d.turnos]
    assert turno.para_revisar and turno.estado == "confirmada"
    avisos.despachar(ahora=AHORA)
    [mail] = [m for m in e.resend.a("turnos@sonrisas.com.ar") if "revisar" in m.asunto]
    assert "No lo cancelamos" in mail.texto.replace("\n", " ")


def test_un_turno_que_se_mueve_afuera_se_marca_y_si_vuelve_a_su_hora_se_limpia(e):
    hecha = pedir(e, servicio="control")
    flujo.conciliar(e.id, ahora=AHORA)
    externo = fila(hecha.reserva_id).id_externo_agenda
    e.sim.mover(externo, bsas(LUNES, "15:00"))
    flujo.conciliar(e.id, ahora=AHORA)
    assert fila(hecha.reserva_id).agenda_revisar and fila(hecha.reserva_id).inicio == bsas(LUNES, "9:00")
    e.sim.mover(externo, bsas(LUNES, "9:00"))
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert fila(hecha.reserva_id).agenda_revisar is None


def test_uno_que_movieron_y_devolvieron_entre_dos_lecturas_no_se_marca(e):
    hecha = pedir(e, servicio="control")
    flujo.conciliar(e.id, ahora=AHORA)
    externo = fila(hecha.reserva_id).id_externo_agenda
    e.sim.mover(externo, bsas(LUNES, "15:00"))
    e.sim.mover(externo, bsas(LUNES, "9:00"))
    flujo.conciliar(e.id, ahora=AHORA)
    assert fila(hecha.reserva_id).agenda_revisar is None and tipos_de_aviso(e) == []


def test_el_aviso_para_revisar_no_promete_que_la_marca_se_va(e):
    """Lo que el negocio anota a mano no se puede distinguir de un turno de otra persona a la misma hora: no se adopta."""
    hecha = pedir(e, servicio="control")
    flujo.conciliar(e.id, ahora=AHORA)
    e.sim.borrar(fila(hecha.reserva_id).id_externo_agenda)
    a_mano = e.sim.ocupar(bsas(LUNES, "9:00"))
    flujo.conciliar(e.id, ahora=AHORA)
    assert fila(hecha.reserva_id).agenda_revisar
    avisos.despachar(ahora=AHORA)
    [mail] = [m for m in e.resend.a("turnos@sonrisas.com.ar") if "revisar" in m.asunto]
    assert "queda hasta que pase el turno" in mail.texto.replace("\n", " ")
    reservas.cancelar_por_el_negocio(hecha.reserva_id, negocio_id=e.id, ahora=AHORA)
    assert a_mano in e.sim.turnos


def test_un_turno_sin_vinculo_no_frena_la_conciliacion(e):
    usar(e, "propia")
    sin_vinculo, suyo = pedir(e, "9:00", "control"), pedir(e, "9:30", "consulta", BEA)
    pagar(e, suyo.reserva_id)
    usar(e, "simulada", vinculos=e.vinculos[1:])
    assert flujo.conciliar(e.id, ahora=AHORA)
    assert e.sim.de(suyo.reserva_id) and not e.sim.de(sin_vinculo.reserva_id)
    assert fila(sin_vinculo.reserva_id).agenda_revisar and fila(sin_vinculo.reserva_id).estado == "confirmada"
    # Los cambios se leen igual, y al vincularlo se anota y la marca se va.
    e.sim.borrar(fila(suyo.reserva_id).id_externo_agenda)
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert fila(suyo.reserva_id).agenda_revisar
    usar(e, "simulada", conexion=None)
    flujo.conciliar(e.id, ahora=AHORA + 10 * MIN)
    assert e.sim.de(sin_vinculo.reserva_id) and fila(sin_vinculo.reserva_id).agenda_revisar is None


def test_si_uno_no_se_puede_anotar_los_demas_si(e, monkeypatch):
    usar(e, "propia")
    una, otra = pedir(e, servicio="control"), pedir(e, "9:30", "control", BEA)
    usar(e, "simulada")
    confirmar = e.sim.confirmar

    def uno_falla(id_externo, reserva, **mas):
        if reserva.reserva_id == una.reserva_id:
            raise base.ErrorDeLaAgenda("500")
        return confirmar(id_externo, reserva, **mas)

    monkeypatch.setattr(e.sim, "confirmar", uno_falla)
    assert flujo.conciliar(e.id, ahora=AHORA)
    assert e.sim.de(otra.reserva_id) and fila(una.reserva_id).agenda_en_uso is None


def test_en_una_vuelta_larga_la_palabra_cuenta_desde_ahora(e, monkeypatch):
    """Con una agenda lenta y muchos turnos, la marca de «alguien está hablando» no puede nacer vencida."""
    usar(e, "propia")
    una, otra = pedir(e, servicio="control"), pedir(e, "9:30", "control", BEA)
    usar(e, "simulada")
    reloj, marcas, confirmar = [1000.0], [], e.sim.confirmar
    monkeypatch.setattr(flujo.time, "monotonic", lambda: reloj[0])

    def lento(id_externo, reserva, **mas):
        marcas.append(fila(reserva.reserva_id).agenda_en_uso)
        reloj[0] += 180
        return confirmar(id_externo, reserva, **mas)

    monkeypatch.setattr(e.sim, "confirmar", lento)
    flujo.conciliar(e.id, ahora=AHORA)
    assert marcas == [AHORA + flujo.EN_USO, AHORA + timedelta(seconds=180) + flujo.EN_USO]
    assert una.reserva_id != otra.reserva_id


def test_la_primera_lectura_y_un_cursor_vencido_tambien_encuentran_lo_que_falta(e):
    una, otra = pedir(e, servicio="control"), pedir(e, "9:30", "control", BEA)
    e.sim.borrar(fila(una.reserva_id).id_externo_agenda)
    flujo.conciliar(e.id, ahora=AHORA)
    assert fila(una.reserva_id).agenda_revisar and fila(otra.reserva_id).agenda_revisar is None
    e.sim.borrar(fila(otra.reserva_id).id_externo_agenda)
    e.sim.cursor_minimo = 10_000
    flujo.conciliar(e.id, ahora=AHORA)
    assert fila(otra.reserva_id).agenda_revisar


def test_con_la_agenda_caida_la_conciliacion_no_marca_nada(e):
    hecha = pedir(e, servicio="control")
    e.sim.caida = {"todo"}
    assert not flujo.conciliar(e.id, ahora=AHORA)
    assert fila(hecha.reserva_id).agenda_revisar is None and tipos_de_aviso(e) == []


def test_las_confirmadas_de_antes_de_conectar_se_anotan_afuera(e):
    usar(e, "propia")
    una, otra = pedir(e, servicio="control"), pedir(e, "9:30", "control", BEA)
    usar(e, "simulada")
    e.sim.ocupar(bsas(LUNES, "9:30"))
    flujo.conciliar(e.id, ahora=AHORA)
    assert e.sim.de(una.reserva_id)[0].firme
    # La que choca queda para revisar; cuando el horario se libera, se anota y la marca se va.
    assert fila(otra.reserva_id).agenda_revisar and fila(otra.reserva_id).estado == "confirmada"
    e.sim.borrar(next(t.id for t in e.sim.turnos.values() if t.reserva_id is None))
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert e.sim.de(otra.reserva_id) and fila(otra.reserva_id).agenda_revisar is None
    assert tipos_de_aviso(e) == ["turno_para_revisar"]


def test_la_tarea_concilia_cada_5_minutos_como_mucho(e):
    assert flujo.tarea_periodica(ahora=AHORA) == 1
    assert flujo.tarea_periodica(ahora=AHORA + 2 * MIN) is None
    assert flujo.tarea_periodica(ahora=AHORA + 4 * MIN) == 1


def test_un_horario_que_se_libera_afuera_va_a_la_lista_de_espera(e):
    suyos = [e.sim.ocupar(bsas(LUNES, hora)) for hora in ("9:00", "9:30")]
    ana = anotar(e)
    flujo.conciliar(e.id, ahora=AHORA)
    assert ofertas() == []
    e.sim.borrar(suyos[1])
    flujo.conciliar(e.id, ahora=AHORA)
    [oferta] = ofertas()
    assert oferta.inicio == bsas(LUNES, "9:30") and oferta.espera_id == ana.espera_id and e.sim.de(oferta.id)


# --- La lista de espera ---


def _llenar_y_anotar(e, *quienes, servicio="control"):
    """El lunes lleno, gente en la lista y el primer turno cancelado: sale la oferta. Devuelve las esperas."""
    primera = pedir(e, "9:00", "control", ("Uno Primero", None, "11 4444-0001"))
    pedir(e, "9:30", "control", ("Dos Segundo", None, "11 4444-0002"))
    esperas = [anotar(e, quien, servicio=servicio) for quien in quienes]
    return primera, esperas


def _mails_de_oferta(e):
    return [m for m in e.resend.entregados if "liberó" in m.asunto]


def test_la_oferta_se_aparta_afuera_antes_de_avisar_y_al_tomarla_queda_firme(e):
    primera, [ana] = _llenar_y_anotar(e, ANA)
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    [oferta] = ofertas()
    [turno] = e.sim.de(oferta.id)
    assert not turno.firme and estado(ana.espera_id) == "ofrecida"
    avisos.despachar(ahora=AHORA)
    assert len(_mails_de_oferta(e)) == 1

    tomada, _, _ = tomar(e, ahora=AHORA + MIN)
    assert tomada.estado == "confirmada" and estado(ana.espera_id) == "reservo"
    assert e.sim.turnos[turno.id].firme and fila(tomada.reserva_id).id_externo_agenda == turno.id
    assert fila(oferta.id).id_externo_agenda is None
    # Ni la conciliación ni tomarla de nuevo la tocan.
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert tomar(e, ahora=AHORA + 5 * MIN)[0].reserva_id == tomada.reserva_id
    assert turno.id in e.sim.turnos and e.sim.cuantas("confirmar") == 3


def test_con_sena_la_oferta_se_paga_y_queda_firme(e):
    primera, [ana] = _llenar_y_anotar(e, ANA, servicio="consulta")
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    tomada, reserva_id, _ = tomar(e, ahora=AHORA + MIN)
    assert tomada.estado == "retenida" and tomada.link_pago
    assert pagar(e, reserva_id, AHORA + 2 * MIN)[1] == "confirmada" and e.sim.de(reserva_id)[0].firme
    assert estado(ana.espera_id) == "reservo"


def test_la_oferta_que_vence_se_suelta_afuera_y_pasa_a_la_siguiente(e):
    primera, [ana, bea] = _llenar_y_anotar(e, ANA, BEA)
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    espera.tarea_periodica(ahora=AHORA + 21 * MIN)
    [de_ana, de_bea] = ofertas()
    assert de_ana.espera_id == ana.espera_id and de_bea.espera_id == bea.espera_id
    assert e.sim.de(de_ana.id) == [] and e.sim.de(de_bea.id)


def test_si_no_se_puede_apartar_no_se_avisa_y_la_espera_sigue_en_su_lugar(e):
    primera, [ana] = _llenar_y_anotar(e, ANA)
    e.sim.caida = {"apartar"}
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    assert _mails_de_oferta(e) == [] and estado(ana.espera_id) == "activa"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva).where(Reserva.estado == "retenida")) == 0
    # Cuando vuelve, se le ofrece ese mismo horario.
    e.sim.caida = set()
    espera.tarea_periodica(ahora=AHORA + 2 * MIN)
    avisos.despachar(ahora=AHORA + 2 * MIN)
    assert ofertas()[-1].inicio == bsas(LUNES, "9:00") and len(_mails_de_oferta(e)) == 1


def test_una_oferta_que_quedo_a_medias_se_deshace_y_se_vuelve_a_ofrecer(e, monkeypatch):
    """El proceso se corta con la oferta ya guardada y sin apartar: la persona no se enteró y no pierde ese horario."""
    primera, [ana] = _llenar_y_anotar(e, ANA)
    apartar = flujo.apartar_oferta

    def se_corta(*_args, **_mas):
        raise RuntimeError("se reinició el servicio")

    monkeypatch.setattr(flujo, "apartar_oferta", se_corta)
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    [a_medias] = ofertas()
    assert a_medias.estado == "retenida" and estado(ana.espera_id) == "ofrecida"
    monkeypatch.setattr(flujo, "apartar_oferta", apartar)
    flujo.conciliar(e.id, ahora=AHORA + MIN)
    assert fila(a_medias.id).estado == "retenida"  # recién creada: puede estar en eso
    flujo.conciliar(e.id, ahora=AHORA + 3 * MIN)
    assert fila(a_medias.id).estado == "vencida"
    nueva = ofertas()[-1]
    assert nueva.id != a_medias.id and nueva.inicio == bsas(LUNES, "9:00") and estado(ana.espera_id) == "ofrecida"
    avisos.despachar(ahora=AHORA + 3 * MIN)
    assert len(_mails_de_oferta(e)) == 1
    # Una de la que sí se avisó no se toca.
    flujo.conciliar(e.id, ahora=AHORA + 8 * MIN)
    assert fila(nueva.id).estado == "retenida"


def test_con_la_agenda_caida_no_se_ofrece_nada(e):
    primera, [ana] = _llenar_y_anotar(e, ANA)
    e.sim.caida = {"todo"}
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    assert ofertas() == [] and estado(ana.espera_id) == "activa"


def test_tomar_la_oferta_con_la_agenda_caida_no_la_pierde(e):
    primera, [ana] = _llenar_y_anotar(e, ANA)
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    e.sim.caida = {"todo"}
    with pytest.raises(AgendaCaida):
        tomar(e, ahora=AHORA + MIN)
    assert ofertas()[0].estado == "retenida" and estado(ana.espera_id) == "ofrecida"
    e.sim.caida = set()
    assert tomar(e, ahora=AHORA + 2 * MIN)[0].estado == "confirmada"


def test_tomar_una_oferta_que_el_negocio_ya_dio_afuera_no_confirma(e):
    primera, [ana] = _llenar_y_anotar(e, ANA)
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    [oferta] = ofertas()
    e.sim.borrar(oferta.id_externo_agenda)
    e.sim.ocupar(bsas(LUNES, "9:00"))
    with pytest.raises(HorarioOcupado):
        tomar(e, ahora=AHORA + MIN)
    assert fila(oferta.id).estado == "vencida" and estado(ana.espera_id) == "activa" and bloques(oferta.id) == 0
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva).where(Reserva.espera_id.is_not(None),
                                                                        Reserva.estado == "confirmada")) == 0


# --- Los avisos de la agenda ---


def test_un_aviso_solo_dispara_una_lectura(e, cliente):
    hecha = pedir(e, servicio="control")
    flujo.conciliar(e.id, ahora=AHORA)
    e.sim.borrar(fila(hecha.reserva_id).id_externo_agenda)
    antes, cuerpo = e.sim.cuantas("cambios_desde"), e.id.encode()

    def avisar(ruta="simulada", firma=None):
        return cliente.post(f"/api/reservas/agendas/{ruta}/avisos", content=cuerpo,
                            headers={"x-firma": firma or firmar(cuerpo)}).status_code

    assert avisar(firma="0" * 64) == 401 and avisar("propia") == 404 and avisar("otra") == 404
    assert e.sim.cuantas("cambios_desde") == antes and fila(hecha.reserva_id).agenda_revisar is None
    assert avisar() == 200
    assert e.sim.cuantas("cambios_desde") == antes + 1
    assert fila(hecha.reserva_id).agenda_revisar and fila(hecha.reserva_id).estado == "confirmada"


# --- El panel ---


@pytest.fixture()
def con_clave(cliente, monkeypatch):
    clave = "clave-del-panel-bien-larga-para-los-tests-1234"
    monkeypatch.setenv("ADMIN_CLAVE", clave)
    cliente.headers["X-Clave"] = clave
    return cliente


def _ruta(e):
    return f"/api/reservas/admin/negocios/{e.id}/agenda/fuente"


def test_el_panel_no_muestra_nunca_la_conexion_y_la_guarda_cifrada(e, con_clave):
    datos = {"fuente": "simulada", "conexion": CONEXION, "vinculos": e.vinculos[:1]}
    guardada = con_clave.put(_ruta(e), json=datos)
    assert guardada.status_code == 200, guardada.text
    vista = con_clave.get(_ruta(e))
    for respuesta in (guardada, vista):
        assert "secreto" not in respuesta.text and "sonrisas" not in respuesta.text
    datos = vista.json()
    assert datos["conectada"] and datos["en_uso"] and datos["campos_de_conexion"] == ["usuario", "clave"]
    assert [s["nombre"] for s in datos["servicios_sin_vincular"]] == ["Consulta"]
    with sesion() as s:
        neg = s.get(Negocio, e.id)
        assert "secreto" not in neg.agenda_conexion_cifrada and conexion.leer(s, neg).datos == CONEXION
    # Un error tampoco repite lo que se mandó.
    for mala in ({"usuario": "sonrisas"}, {**CONEXION, "otro-secreto": "x"}, {"usuario": 5, "clave": ["secreto"]}):
        respuesta = con_clave.put(_ruta(e), json={"fuente": "simulada", "conexion": mala})
        assert respuesta.status_code == 422 and "secreto" not in respuesta.text and "sonrisas" not in respuesta.text
    # Sin mandarla de nuevo, queda la que estaba.
    assert con_clave.put(_ruta(e), json={"fuente": "simulada", "vinculos": e.vinculos}).json()["conectada"]


def test_el_panel_pide_la_clave(e, cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", "clave-del-panel-bien-larga-para-los-tests-1234")
    assert cliente.get(_ruta(e)).status_code == 401
    assert cliente.put(_ruta(e), json={"fuente": "propia"}).status_code == 401
    assert panel.ver(e.id).fuente == "simulada"


@pytest.mark.parametrize("datos, texto", [
    ({"fuente": "google"}, "No hay ninguna agenda"),
    ({"fuente": "propia", "vinculos": [{"servicio_id": "x", "id_externo": "y"}]}, "no lleva vínculos"),
    ({"fuente": "simulada", "vinculos": [{"servicio_id": "x", "id_externo": "y"}]}, "no es de ese negocio"),
])
def test_el_panel_rechaza_lo_que_no_cierra(e, datos, texto):
    with pytest.raises(DatoInvalido, match=texto):
        panel.guardar(e.id, panel.DatosDeAgenda(**datos), ahora=AHORA)


def test_sin_la_clave_de_cifrado_no_se_guarda_la_conexion(e, monkeypatch):
    monkeypatch.delenv("RESERVAS_CLAVE_CIFRADO")
    with pytest.raises(DatoInvalido, match="RESERVAS_CLAVE_CIFRADO"):
        usar(e, "simulada")
    assert libres(e).avisos == [disponibilidad.AVISO_AGENDA_CAIDA]  # y lo guardado no se puede leer: caída, no propia


def test_no_se_pasa_a_otra_externa_con_turnos_por_venir_anotados(e, monkeypatch):
    monkeypatch.setitem(fuentes.FUENTES, "otra", Simulada([e.dra]))
    hecha = pedir(e, servicio="control")
    with pytest.raises(TransicionInvalida, match="primero volvé a la propia"):
        usar(e, "otra")
    reservas.cancelar_por_el_negocio(hecha.reserva_id, negocio_id=e.id, ahora=AHORA)
    assert usar(e, "otra").fuente == "otra"


def test_con_la_externa_caida_se_puede_volver_a_la_propia(e):
    hecha, con_sena = pedir(e, servicio="control"), pedir(e, "9:30", quien=BEA)
    e.sim.caida = {"todo"}
    pago_id, _ = pagar(e, con_sena.reserva_id)
    assert usar(e, "propia").conectada is False
    with sesion() as s:
        assert s.get(Negocio, e.id).agenda_conexion_cifrada is None
    r = fila(hecha.reserva_id)
    assert (r.estado, r.id_externo_agenda, r.agenda_revisar) == ("confirmada", None, None) and bloques(r.id) == 6
    assert libres(e).avisos == []
    # La seña que esperaba a la agenda se confirma con la propia.
    pagos.tarea_periodica(ahora=AHORA + 2 * MIN)
    assert fila(con_sena.reserva_id).estado == "confirmada"
    # Y al reconectar la misma, los turnos que quedaron allá se reconocen: no se anotan dos veces.
    e.sim.caida = set()
    usar(e, "simulada")
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert len(e.sim.turnos) == 2 and fila(hecha.reserva_id).id_externo_agenda and tipos_de_aviso(e) == []


@pytest.mark.parametrize("a_cual", ["propia", "simulada"])
def test_no_se_cambia_mientras_se_esta_anotando_un_turno(e, a_cual):
    hecha = pedir(e)
    with sesion() as s:
        s.get(Reserva, hecha.reserva_id).agenda_en_uso = AHORA + MIN
        s.commit()
    with pytest.raises(TransicionInvalida, match="se está anotando"):
        usar(e, a_cual)


def test_si_cambio_de_agenda_justo_antes_de_hablar_no_se_usa_la_vieja(e):
    viejo = flujo._negocio(e.id)
    hecha = pedir(e)
    usar(e, "propia")
    antes = len(e.sim.llamadas)
    with pytest.raises(AgendaCaida):
        flujo._pedir(viejo, fila(hecha.reserva_id), "confirmar")
    assert len(e.sim.llamadas) == antes


def test_con_otra_cuenta_los_turnos_se_anotan_ahi_y_no_quedan_para_revisar(e):
    una, otra = pedir(e, servicio="control"), pedir(e, "9:30", "control", BEA)
    flujo.conciliar(e.id, ahora=AHORA)
    e.sim.turnos, e.sim.cambios = {}, []  # la cuenta nueva está vacía
    usar(e, "simulada")
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    for hecha in (una, otra):
        assert e.sim.de(hecha.reserva_id) and fila(hecha.reserva_id).id_externo_agenda
        assert fila(hecha.reserva_id).agenda_revisar is None
    assert tipos_de_aviso(e) == []


def test_con_la_misma_cuenta_y_otra_clave_no_cambia_nada(e):
    """También un turno que salió de la lista de espera: allá sigue con el número de la oferta."""
    primera, _ = _llenar_y_anotar(e, ANA)
    reservas.cancelar_por_el_negocio(primera.reserva_id, negocio_id=e.id, ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    tomada, _, _ = tomar(e, ahora=AHORA + MIN)
    antes, externo = dict(e.sim.turnos), fila(tomada.reserva_id).id_externo_agenda
    usar(e, "simulada")
    flujo.conciliar(e.id, ahora=AHORA + 5 * MIN)
    assert e.sim.turnos == antes and fila(tomada.reserva_id).id_externo_agenda == externo and tipos_de_aviso(e) == []


def test_por_la_web_una_agenda_caida_es_503_y_se_puede_reintentar(e, cliente):
    e.sim.caida = {"todo"}
    respuesta = cliente.post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(e.control, e.dra, bsas(LUNES, "9:00")), "nombre": "Ana Pérez",
        "telefono": "11 5555-0001"})
    assert respuesta.status_code == 503 and respuesta.headers["retry-after"] == "60"
    assert "No se reservó nada" in json.loads(respuesta.text)["detail"]
