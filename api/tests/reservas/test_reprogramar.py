"""Reprogramar (reprogramar.py, sus rutas y la tool reprogramar_reserva).

Una sola operación: toma el horario nuevo y libera el viejo en la misma transacción; si el nuevo ya no está, no cambió
nada. La seña pagada pasa al turno nuevo sin tocar Mercado Pago y un pago nunca confirma dos turnos. La persona cambia
una vez, con plazo; el negocio le manda un link de un solo turno cuando es él quien no puede atender.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select, update

from app.db import sesion
from app.reservas import (
    agenda, avisos, demo_nueva, disponibilidad, limites, llave_agenda, mensajes, metricas, politica, reprogramar,
    reservas,
)
from app.reservas.disponibilidad import DatoInvalido, NoExiste, armar_horario_id, horarios_libres
from app.reservas.modelos import Acceso, Aviso, Bloque, Envio, LinkDeCambio, Negocio, Pago, Recurso, Reserva, Servicio
from app.reservas.pagos import flujo
from app.reservas.reservas import HorarioOcupado, TransicionInvalida

from . import ayudas as A
from .ayudas import JUEVES, LUNES, MARTES, MIERCOLES, VIERNES, bsas
from .test_mcp_reservas import llamar

AHORA = A.AHORA  # domingo 13/12/2026 a las 20:00
TEL = "11 5555-0001"
COD = "c0d1g0-de-PRUEBA_para-ver-y-canc"
OTRO_COD = "otro-codigo-de-prueba-0123456789"
NUEVO_COD = "Zx9-codigo_NUEVO-del-link-4f7Qw2"
WEB = "https://web.ejemplo.com"


@pytest.fixture()
def n(cliente, monkeypatch):
    """Un consultorio real con dos profesionales (lunes a viernes de 9 a 12), un servicio con seña y otro sin, y otro
    consultorio aparte."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")
    monkeypatch.setenv("RESERVAS_WEB_URL", WEB)
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "200")
    limites.arrancar()
    with sesion() as s:
        neg = A.negocio(s, id="consultorio-uno")
        uno = A.recurso(s, neg, "Dra. Uno", horario=((range(5), "9:00", "12:00"),), orden=1)
        dos = A.recurso(s, neg, "Dr. Dos", horario=((range(5), "9:00", "12:00"),), orden=2)
        con_sena = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        sin_sena = A.servicio(s, neg, "Control", 30, precio=10000)
        otro = A.negocio(s, "Otro consultorio", id="consultorio-dos")
        luis = A.recurso(s, otro, "Dr. Luis", horario=((range(5), "9:00", "12:00"),))
        del_otro = A.servicio(s, otro, "Consulta", 30)
        s.commit()
        datos = {"id": neg.id, "uno": uno.id, "dos": dos.id, "con_sena": con_sena.id, "sin_sena": sin_sena.id,
                 "otro": otro.id, "luis": luis.id, "del_otro": del_otro.id}
    datos["llave"] = llave_agenda.generar(datos["id"]).llave
    datos["llave_del_otro"] = llave_agenda.generar(datos["otro"]).llave
    datos["cliente"] = cliente
    return datos


def horario(n, dia, hora, *, recurso="uno", servicio="con_sena") -> str:
    return armar_horario_id(n[servicio], n[recurso], bsas(dia, hora))


def turno(n, dia=MIERCOLES, hora="10:00", *, recurso="uno", servicio="con_sena", codigo=COD, telefono=TEL,
          pago: str | None = "mp-1", nombre="Ana Pérez") -> str:
    """Un turno confirmado. Con seña, pagada (y verificada) con ese número de pago."""
    r = reservas.retener(horario(n, dia, hora, recurso=recurso, servicio=servicio), nombre, telefono, None,
                         canal="web", ahora=AHORA, codigo=codigo)
    if servicio == "con_sena" and pago:
        assert reservas.registrar_pago(r.reserva_id, pago, monto=5000, pagado=AHORA, ahora=AHORA) == "confirmada"
    return r.reserva_id


def en_base(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


def pagos_de(reserva_id) -> list[tuple[str, str | None]]:
    with sesion() as s:
        return [(p.estado, p.mp_payment_id) for p in s.scalars(select(Pago).where(Pago.reserva_id == reserva_id))]


def bloques_de(reserva_id) -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(Bloque).where(Bloque.reserva_id == reserva_id))


def libres(n, dia, *, recurso="uno", servicio="con_sena") -> list[str]:
    with sesion() as s:
        todos = horarios_libres(s, s.get(Servicio, n[servicio]), dia, dia, ahora=AHORA)
    return [h.inicio.astimezone(A.ZONA_HORARIA).strftime("%H:%M") for h in todos if h.recurso_id == n[recurso]]


def cambiar(n, reserva_id, dia, hora, *, codigo=COD, **donde):
    return reprogramar.de_la_persona(reserva_id, horario(n, dia, hora, **donde), codigo=codigo, ahora=AHORA)


# --- Una sola operación ---


def test_reprogramar_toma_el_turno_nuevo_y_libera_el_viejo_y_queda_la_cadena(n):
    vieja = turno(n)
    assert "10:00" not in libres(n, MIERCOLES)
    nueva = cambiar(n, vieja, JUEVES, "11:00")
    assert nueva.reserva_id != vieja and nueva.estado == "confirmada" and nueva.reemplaza_a == vieja
    assert nueva.inicio == bsas(JUEVES, "11:00") and nueva.recurso.id == n["uno"] and not nueva.ya_existia
    assert "10:00" in libres(n, MIERCOLES) and "11:00" not in libres(n, JUEVES)
    a, b = en_base(vieja), en_base(nueva.reserva_id)
    assert (a.estado, a.reemplazada_por, b.reprograma_de, b.cambios) == ("cancelada", b.id, a.id, 1)
    assert bloques_de(vieja) == 0 and bloques_de(b.id) == 6
    # Los datos de la persona, el precio, la seña y la política son los de la reserva de antes: no se piden de nuevo.
    assert (b.cliente_nombre, b.cliente_telefono, b.precio, b.sena, b.origen, b.creado, b.confirmada_en) == \
        (a.cliente_nombre, a.cliente_telefono, a.precio, a.sena, a.origen, a.creado, a.confirmada_en)
    # La de antes, vista con su código, dice dónde quedó el turno; no dice que se canceló.
    vista = reservas.ver_reserva(vieja, None, codigo=COD, ahora=AHORA)
    assert vista.estado == "cancelada" and vista.reemplazada_por == nueva.reserva_id
    assert "se pasó a otro horario" in vista.proximo_paso and nueva.reserva_id in vista.proximo_paso
    # El mismo código abre la nueva.
    assert reservas.ver_reserva(nueva.reserva_id, None, codigo=COD, ahora=AHORA).estado == "confirmada"


def test_si_el_turno_nuevo_ya_no_esta_el_viejo_queda_como_estaba(n):
    vieja = turno(n)
    turno(n, JUEVES, "11:00", codigo=OTRO_COD, telefono="11 5555-0002", pago="mp-2")
    with pytest.raises(HorarioOcupado):
        cambiar(n, vieja, JUEVES, "11:00")
    a = en_base(vieja)
    assert (a.estado, a.reemplazada_por, a.cambios) == ("confirmada", None, 0)
    assert bloques_de(vieja) == 6 and "10:00" not in libres(n, MIERCOLES)
    assert pagos_de(vieja) == [("aprobado", "mp-1")]
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 2  # no quedó ninguna reserva a medias
    # Y todavía puede cambiarlo: el intento que falló no le gastó el cambio.
    assert cambiar(n, vieja, JUEVES, "9:00").estado == "confirmada"


def test_reprogramar_al_horario_de_al_lado_que_pisa_el_propio(n):
    """Una hora de servicio que se corre media hora: el turno nuevo pisa al viejo, y entra igual."""
    with sesion() as s:
        s.get(Servicio, n["sin_sena"]).duracion_minutos = 60
        s.commit()
    vieja = turno(n, MIERCOLES, "10:00", servicio="sin_sena")
    nueva = cambiar(n, vieja, MIERCOLES, "10:30", servicio="sin_sena")
    assert nueva.inicio == bsas(MIERCOLES, "10:30") and bloques_de(nueva.reserva_id) == 12 and bloques_de(vieja) == 0


def test_dos_personas_que_reprograman_al_mismo_turno_entra_una_y_la_otra_sigue_con_el_suyo(n):
    ana = turno(n, MIERCOLES, "9:00")
    bea = turno(n, MIERCOLES, "9:30", codigo=OTRO_COD, telefono="11 5555-0002", pago="mp-2", nombre="Bea Gómez")
    largada = threading.Barrier(2)

    def intento(reserva_id, codigo):
        def correr():
            largada.wait(timeout=10)
            try:
                return cambiar(n, reserva_id, VIERNES, "11:00", codigo=codigo).reserva_id
            except (HorarioOcupado, reservas.BaseOcupada) as falla:
                return type(falla).__name__
        return correr

    with ThreadPoolExecutor(max_workers=2) as hilos:
        resultados = [f.result(timeout=30) for f in [hilos.submit(intento(ana, COD)), hilos.submit(intento(bea, OTRO_COD))]]
    entraron = [r for r in resultados if r not in ("HorarioOcupado", "BaseOcupada")]
    assert len(entraron) == 1, resultados
    gano, perdio = (ana, bea) if resultados[0] == entraron[0] else (bea, ana)
    assert en_base(gano).estado == "cancelada" and en_base(gano).reemplazada_por == entraron[0]
    assert (en_base(perdio).estado, en_base(perdio).reemplazada_por, bloques_de(perdio)) == ("confirmada", None, 6)
    with sesion() as s:  # un solo turno el viernes a las 11, y cada seña en un solo turno vivo
        assert s.scalar(select(func.count()).select_from(Reserva).where(
            Reserva.inicio == bsas(VIERNES, "11:00"), Reserva.estado == "confirmada")) == 1
    assert sorted(pagos_de(entraron[0]) + pagos_de(perdio)) == [("aprobado", "mp-1"), ("aprobado", "mp-2")]


def test_repetir_el_mismo_pedido_devuelve_el_turno_nuevo_y_no_hace_otro(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00")
    otra_vez = cambiar(n, vieja, JUEVES, "11:00")
    assert otra_vez.reserva_id == nueva.reserva_id and otra_vez.ya_existia
    with pytest.raises(TransicionInvalida, match="ya se pasó a otro horario"):
        cambiar(n, vieja, JUEVES, "9:00")
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 2


def test_no_cuenta_como_cancelacion_ni_como_reserva_nueva(n):
    vieja = turno(n, servicio="sin_sena")
    hoy = AHORA.astimezone(A.ZONA_HORARIA).date().isoformat()
    antes = metricas.calcular(hoy, hoy, n["id"], ahora=AHORA).totales[0]
    nueva = cambiar(n, vieja, JUEVES, "11:00", servicio="sin_sena")
    despues = metricas.calcular(hoy, hoy, n["id"], ahora=AHORA).totales[0]
    assert (antes.reservas, antes.confirmadas, antes.canceladas) == (1, 1, 0)
    assert (despues.reservas, despues.confirmadas, despues.canceladas) == (1, 1, 0)
    # En la agenda del dueño está el turno nuevo y no aparece uno cancelado.
    la_agenda = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA)
    turnos = [t for t in la_agenda.despues] + [t for d in la_agenda.dias for t in d.turnos]
    assert [(t.reserva_id, t.estado) for t in turnos] == [(nueva.reserva_id, "confirmada")]
    # Tampoco es una falta: nadie quedó «ausente».
    assert en_base(vieja).estado == "cancelada" and en_base(vieja).asistencia_marcada is None


# --- La seña pasa al turno nuevo ---


def test_la_sena_pagada_pasa_al_turno_nuevo_sin_volver_a_pagar(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00")
    assert nueva.sena_pagada and not nueva.falta_pagar_sena and nueva.link_pago is None
    assert pagos_de(vieja) == [] and pagos_de(nueva.reserva_id) == [("aprobado", "mp-1")]
    with sesion() as s:
        pago = s.scalars(select(Pago)).one()  # el mismo pago: no se creó otro ni se tocó Mercado Pago
        assert (pago.reserva_id, pago.movido_de, pago.monto) == (nueva.reserva_id, vieja, 5000)
    assert not reservas.ver_reserva(vieja, None, codigo=COD, ahora=AHORA).sena_pagada


def test_un_pago_no_confirma_dos_turnos(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    # Mercado Pago repite el aviso de ese pago, que sigue nombrando la reserva de antes: no cambia nada.
    assert reservas.registrar_pago(vieja, "mp-1", monto=5000, pagado=AHORA, ahora=AHORA) == "ya_registrado"
    assert reservas.registrar_pago(nueva, "mp-1", monto=5000, pagado=AHORA, ahora=AHORA) == "ya_registrado"
    assert (en_base(vieja).estado, en_base(nueva).estado) == ("cancelada", "confirmada")
    # Alguien paga de nuevo el link viejo: ese pago no revive la reserva de antes ni confirma otro turno. Queda en el
    # turno nuevo, de más.
    assert reservas.registrar_pago(vieja, "mp-9", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_doble"
    assert en_base(vieja).estado == "cancelada" and bloques_de(vieja) == 0 and pagos_de(vieja) == []
    assert sorted(pagos_de(nueva)) == [("aprobado", "mp-1"), ("pago_doble", "mp-9")]
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Pago).where(Pago.estado == "aprobado")) == 1
        assert s.scalar(select(func.count()).select_from(Reserva).where(Reserva.estado == "confirmada")) == 1


def test_la_busqueda_de_pagos_sigue_mirando_el_link_de_un_turno_recien_pagado_que_se_movio(n, monkeypatch):
    """El pago pasa a la reserva nueva, pero el link de pago es de la primera y todavía cobra: si alguien lo paga de
    nuevo y el aviso de Mercado Pago se pierde, la búsqueda periódica es la única que lo encuentra."""
    miradas = []
    monkeypatch.setattr(flujo.proveedores.el("mercadopago").__class__, "permiso_para_cobrar", lambda *a, **k: None)
    monkeypatch.setattr(flujo, "_buscar_pagos_de", lambda reserva_id, *a: miradas.append(reserva_id) or (0, False))
    vieja = turno(n, pago=None)
    assert reservas.guardar_link(vieja, preference_id="pref-1", link="https://mp.ejemplo/1")
    assert reservas.registrar_pago(vieja, "mp-1", monto=5000, pagado=AHORA, ahora=AHORA) == "confirmada"
    flujo._conciliar(lambda: AHORA)
    assert miradas == [vieja]
    miradas.clear()
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    assert pagos_de(nueva) == [("aprobado", "mp-1")]
    flujo._conciliar(lambda: AHORA)
    assert miradas == [vieja]  # con el número de la primera, que es el del link


def test_si_pago_dos_veces_y_cancela_con_el_link_devolver_una_deja_la_otra_en_los_pendientes(n):
    reserva = turno(n, MARTES, "9:00")
    assert reservas.registrar_pago(reserva, "mp-2", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_doble"
    assert _cancelar_con_link(n, reserva, _llave_del_aviso(n, reserva)).status_code == 200
    assert reservas.anotar_devolucion(reserva, "mp-1", ahora=AHORA) is True  # el negocio devolvió una de las dos
    assert sorted(pagos_de(reserva)) == [("aprobado", "mp-2"), ("devuelto", "mp-1")]  # la otra la tiene todavía
    pendientes = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones
    assert [d.monto for d in pendientes] == [5000]
    assert reservas.anotar_devolucion(reserva, "mp-2", ahora=AHORA) is True
    assert agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones == []


def test_no_se_pasa_un_turno_a_un_servicio_que_desactivaron_mientras_se_esperaba_al_negocio(n, monkeypatch):
    """Desactivar un servicio toma la fila del negocio: reprogramar espera esa fila y vuelve a mirar, como retener."""
    vieja = turno(n, servicio="sin_sena")
    esperar = reservas._compartir_negocio

    def y_mientras_lo_desactivan(s, negocio_id):
        s.execute(update(Servicio).where(Servicio.negocio_id == negocio_id).values(activo=False))
        return esperar(s, negocio_id)

    monkeypatch.setattr(reservas, "_compartir_negocio", y_mientras_lo_desactivan)
    with pytest.raises(NoExiste):
        cambiar(n, vieja, JUEVES, "11:00", servicio="sin_sena")
    monkeypatch.undo()
    assert en_base(vieja).estado == "confirmada" and en_base(vieja).reemplazada_por is None


def test_un_turno_con_sena_que_se_mueve_dos_veces_lleva_el_pago_una_vez_cada_vez(n):
    """El segundo cambio lo pide el negocio (el de la persona ya se gastó): el pago sigue al turno y recuerda su origen."""
    primera = turno(n)
    segunda = cambiar(n, primera, JUEVES, "11:00").reserva_id
    llave = _llave_del_aviso(n, segunda)
    tercera = _cambiar_con_link(n, segunda, llave, VIERNES, "9:00").json()["reserva_id"]
    assert pagos_de(primera) == pagos_de(segunda) == [] and pagos_de(tercera) == [("aprobado", "mp-1")]
    with sesion() as s:
        assert s.scalars(select(Pago)).one().movido_de == primera  # la reserva que nombra Mercado Pago


def test_la_devolucion_de_un_pago_que_se_movio_es_del_turno_nuevo(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    # Mercado Pago avisa la devolución nombrando la reserva para la que se pagó.
    assert reservas.anotar_devolucion(vieja, "mp-1", ahora=AHORA) is True
    assert pagos_de(nueva) == [("devuelto", "mp-1")]
    assert not reservas.ver_reserva(nueva, None, codigo=COD, ahora=AHORA).sena_pagada
    assert reservas.anotar_devolucion(vieja, "mp-1", ahora=AHORA) is False  # el mismo aviso otra vez


def test_sin_sena_o_con_la_sena_sin_pagar_no_hay_nada_que_mover(n):
    sin = turno(n, servicio="sin_sena")
    assert not cambiar(n, sin, JUEVES, "9:00", servicio="sin_sena").sena_pagada
    # Una retenida (todavía no pagó) no es un turno: no se reprograma.
    retenida = turno(n, MARTES, "9:00", codigo=OTRO_COD, telefono="11 5555-0002", pago=None)
    with pytest.raises(TransicionInvalida, match="Solo se cambia de horario un turno confirmado"):
        cambiar(n, retenida, JUEVES, "10:00", codigo=OTRO_COD)
    assert en_base(retenida).estado == "retenida" and bloques_de(retenida) == 6


# --- Los límites de la persona ---


def test_el_segundo_cambio_de_la_persona_se_rechaza_y_todavia_puede_cancelar(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    assert reservas.ver_reserva(nueva, None, codigo=COD, ahora=AHORA).cambio_hasta is None
    with pytest.raises(TransicionInvalida, match="ya se cambió una vez"):
        cambiar(n, nueva, VIERNES, "9:00")
    assert en_base(nueva).estado == "confirmada" and "9:00" in [h.lstrip("0") for h in libres(n, VIERNES)]
    assert reservas.cancelar(nueva, codigo=COD, ahora=AHORA).estado == "cancelada"


def test_hasta_las_horas_de_aviso_de_la_politica_y_24_si_no_dice(n):
    # Sin política: 24 horas. El lunes a las 9 está a 13 horas: ya no. El martes a las 10, sí.
    cerca = turno(n, LUNES, "9:00", servicio="sin_sena")
    assert reservas.ver_reserva(cerca, None, codigo=COD, ahora=AHORA).cambio_hasta is None
    with pytest.raises(TransicionInvalida, match="hasta 24 horas antes"):
        cambiar(n, cerca, JUEVES, "9:00", servicio="sin_sena")
    lejos = turno(n, MARTES, "10:00", servicio="sin_sena", codigo=OTRO_COD)
    vista = reservas.ver_reserva(lejos, None, codigo=OTRO_COD, ahora=AHORA)
    assert vista.cambio_hasta == bsas(LUNES, "10:00")
    # Con una política de 12 horas, el del lunes a las 9 todavía se puede cambiar (faltan 13).
    with sesion() as s:
        politica.guardar(s, n["id"], politica.DatosDePolitica(horas_aviso=12, sena_descuenta=True,
                                                             tolerancia_minutos=10), AHORA)
        s.commit()
    con_politica = turno(n, LUNES, "9:30", servicio="sin_sena", codigo=NUEVO_COD, telefono="11 5555-0003")
    assert en_base(con_politica).politica_version == 1
    assert reservas.ver_reserva(con_politica, None, codigo=NUEVO_COD, ahora=AHORA).cambio_hasta == \
        bsas(LUNES, "9:30") - timedelta(hours=12)
    assert cambiar(n, con_politica, JUEVES, "9:00", servicio="sin_sena", codigo=NUEVO_COD).estado == "confirmada"
    # El que reservó sin política sigue con sus 24 horas: vale la que aceptó.
    with pytest.raises(TransicionInvalida, match="hasta 24 horas antes"):
        cambiar(n, cerca, JUEVES, "9:30", servicio="sin_sena")


def test_solo_dentro_de_los_proximos_30_dias_y_el_mismo_servicio(n):
    vieja = turno(n)
    with pytest.raises(DatoInvalido, match="próximos 30 días"):
        cambiar(n, vieja, MIERCOLES + timedelta(days=35), "10:00")
    with pytest.raises(DatoInvalido, match="otro servicio"):
        cambiar(n, vieja, JUEVES, "10:00", servicio="sin_sena")
    with pytest.raises(DatoInvalido, match="otro servicio"):  # ni a otro negocio
        reprogramar.de_la_persona(vieja, armar_horario_id(n["del_otro"], n["luis"], bsas(JUEVES, "10:00")), codigo=COD,
                                  ahora=AHORA)
    with pytest.raises(DatoInvalido, match="ya tiene el turno"):
        cambiar(n, vieja, MIERCOLES, "10:00")
    with pytest.raises(DatoInvalido):
        reprogramar.de_la_persona(vieja, "cualquier cosa", codigo=COD, ahora=AHORA)
    assert en_base(vieja).estado == "confirmada" and en_base(vieja).cambios == 0
    # A otro profesional del mismo negocio, sí: es el mismo servicio.
    assert cambiar(n, vieja, MIERCOLES, "10:00", recurso="dos").recurso.id == n["dos"]


def test_sin_el_codigo_de_esa_reserva_no_se_cambia_nada(n):
    vieja = turno(n)
    otra = turno(n, MARTES, "9:00", codigo=OTRO_COD, telefono="11 5555-0002", pago="mp-2")
    with pytest.raises(NoExiste):
        cambiar(n, vieja, JUEVES, "10:00", codigo=OTRO_COD)
    with pytest.raises(NoExiste):
        cambiar(n, "f" * 32, JUEVES, "10:00")
    for malo in ("", "corto", None, TEL):
        with pytest.raises(DatoInvalido):
            cambiar(n, vieja, JUEVES, "10:00", codigo=malo)
    assert (en_base(vieja).estado, en_base(otra).estado) == ("confirmada", "confirmada")


def test_un_turno_que_ya_empezo_o_que_no_es_un_turno_no_se_cambia(n):
    vieja = turno(n, servicio="sin_sena")
    tarde = bsas(MIERCOLES, "10:10")
    with pytest.raises(TransicionInvalida):
        reprogramar.de_la_persona(vieja, horario(n, JUEVES, "10:00", servicio="sin_sena"), codigo=COD, ahora=tarde)
    reservas.cancelar(vieja, codigo=COD, ahora=AHORA)
    with pytest.raises(TransicionInvalida, match="Solo se cambia de horario un turno confirmado"):
        cambiar(n, vieja, JUEVES, "10:00", servicio="sin_sena")


def test_con_una_agenda_externa_no_se_reprograma_desde_aca(n, monkeypatch):
    vieja = turno(n, servicio="sin_sena")
    monkeypatch.setattr(reservas, "_agenda_externa", lambda negocio: True)
    with pytest.raises(TransicionInvalida, match="otra agenda"):
        cambiar(n, vieja, JUEVES, "10:00", servicio="sin_sena")
    assert en_base(vieja).estado == "confirmada"


def test_un_horario_cerrado_por_una_ausencia_no_se_puede_elegir(n):
    vieja = turno(n)
    with sesion() as s:
        A.excepcion(s, s.get(Negocio, n["id"]), JUEVES, JUEVES, s.get(Recurso, n["uno"]))
        s.commit()
    with pytest.raises(HorarioOcupado):
        cambiar(n, vieja, JUEVES, "10:00")
    assert cambiar(n, vieja, JUEVES, "10:00", recurso="dos").estado == "confirmada"  # el otro profesional atiende


# --- Las rutas de la persona ---


def test_la_ruta_de_la_persona_y_sus_errores(n):
    c = n["cliente"]
    vieja = turno(n)
    ruta = f"/api/reservas/reservas/{vieja}/cambio"
    assert c.post(ruta, json={"codigo": OTRO_COD, "horario_id": horario(n, JUEVES, "11:00")}).status_code == 404
    assert c.post(ruta, json={"horario_id": horario(n, JUEVES, "11:00")}).status_code == 422
    r = c.post(ruta, json={"codigo": COD, "horario_id": horario(n, JUEVES, "11:00"), "motivo": "me duele"})
    assert r.status_code == 422 and "me duele" not in r.text
    r = c.post(ruta, json={"codigo": COD, "horario_id": horario(n, JUEVES, "11:00")})
    assert r.status_code == 200, r.text
    nueva = r.json()
    assert nueva["reemplaza_a"] == vieja and nueva["sena_pagada"] is True and nueva["estado"] == "confirmada"
    r = c.post(f"/api/reservas/reservas/{nueva['reserva_id']}/cambio",
               json={"codigo": COD, "horario_id": horario(n, VIERNES, "9:00")})
    assert r.status_code == 409 and "ya se cambió una vez" in r.json()["detail"]


# --- El link que manda el negocio ---


def _no_atiende(reserva_id) -> None:
    """El negocio carga en «No atiendo» justo el rato de ese turno (de ese profesional): queda para mover."""
    from app.reservas import ausencias

    with sesion() as s:
        reserva = s.get(Reserva, reserva_id)
        if reserva is None or ausencias.hay_que_moverlo(s, reserva):
            return
        negocio, recurso = reserva.negocio_id, reserva.recurso_id
        inicio, fin = reserva.inicio.astimezone(A.ZONA_HORARIA), reserva.fin.astimezone(A.ZONA_HORARIA)
    ausencias.cargar(negocio, ausencias.AusenciaConTurnos(
        recurso_id=recurso, desde=inicio.date(), hora_desde=f"{inicio:%H:%M}", hora_hasta=f"{fin:%H:%M}"), ahora=AHORA)


def _avisar(n, reserva_id, llave=None, negocio=None, *, para_mover=True):
    """El dueño toca «Avisar por WhatsApp». Se avisa por un turno que hay que mover: salvo que se pida que no, antes se
    carga la ausencia que lo tapa."""
    if para_mover:
        _no_atiende(reserva_id)
    return n["cliente"].post(f"/api/reservas/negocios/{negocio or n['id']}/agenda/reservas/{reserva_id}/aviso-de-cambio",
                             data={"llave": llave or n["llave"]}, follow_redirects=False)


def _llave_del_aviso(n, reserva_id) -> str:
    r = _avisar(n, reserva_id)
    assert r.status_code == 303, r.text
    texto = parse_qs(urlsplit(r.headers["location"]).query)["text"][0]
    link = next(p for p in texto.split() if p.startswith(WEB))
    partes = urlsplit(link)
    assert parse_qs(partes.query) == {"n": [n["id"]], "r": [reserva_id]} and partes.path == "/turnos/cambiar/"
    return partes.fragment.removeprefix("t=")


def _ver_con_link(n, reserva_id, llave, negocio=None):
    return n["cliente"].get(f"/api/reservas/negocios/{negocio or n['id']}/cambios/{reserva_id}",
                            headers={"X-Cambio": llave} if llave else {})


def _cambiar_con_link(n, reserva_id, llave, dia, hora, *, codigo=NUEVO_COD, negocio=None, **donde):
    return n["cliente"].post(f"/api/reservas/negocios/{negocio or n['id']}/cambios/{reserva_id}",
                             json={"horario_id": horario(n, dia, hora, **donde), "codigo": codigo},
                             headers={"X-Cambio": llave})


def _cancelar_con_link(n, reserva_id, llave, negocio=None):
    return n["cliente"].post(f"/api/reservas/negocios/{negocio or n['id']}/cambios/{reserva_id}/cancelacion",
                             headers={"X-Cambio": llave})


def test_avisar_por_whatsapp_abre_el_mensaje_con_un_link_de_ese_turno_y_guarda_solo_la_huella(n):
    reserva = turno(n, LUNES, "9:00", telefono="11 5555-1234")
    r = _avisar(n, reserva)
    assert r.status_code == 303 and r.headers["cache-control"] == "no-store"
    destino = urlsplit(r.headers["location"])
    assert (destino.netloc, destino.path) == ("wa.me", "/5491155551234")
    texto = parse_qs(destino.query)["text"][0]
    assert texto.startswith("Hola Ana, te escribimos de Consultorio de prueba. No vamos a poder atenderte en tu turno de "
                            "Consulta del lunes 14/12 a las 09:00.") and "Pérez" not in texto
    llave = _llave_del_aviso(n, reserva)  # pedirlo de nuevo arma otro link
    assert len(llave) == 43
    with sesion() as s:
        link = s.scalars(select(LinkDeCambio)).one()
        assert (link.reserva_id, link.negocio_id, link.vence, link.usado) == (reserva, n["id"], bsas(LUNES, "9:00"), None)
        assert len(link.huella) == 64 and llave not in link.huella
    # Con su llave, la persona ve su turno y nada más.
    visto = _ver_con_link(n, reserva, llave)
    assert visto.status_code == 200 and visto.headers["cache-control"] == "no-store"
    assert visto.json() == {
        "negocio_id": n["id"], "negocio": "Consultorio de prueba", "demo": False, "reserva_id": reserva,
        "servicio_id": n["con_sena"], "servicio": "Consulta", "profesional": "Dra. Uno",
        "inicio": bsas(LUNES, "9:00").astimezone(A.ZONA_HORARIA).isoformat(), "dia_semana": "lunes", "sena": 5000,
        "sena_pagada": True, "dias_adelante": 30}


def test_solo_el_dueno_de_ese_negocio_avisa_y_solo_por_un_turno_confirmado(n):
    reserva = turno(n)
    assert _avisar(n, reserva, llave=n["llave_del_otro"]).status_code == 401
    assert _avisar(n, reserva, llave=n["llave_del_otro"], negocio=n["otro"]).status_code == 404  # no es su reserva
    assert _avisar(n, "f" * 32).status_code == 404
    reservas.cancelar(reserva, codigo=COD, ahora=AHORA)
    r = _avisar(n, reserva)
    assert r.status_code == 409 and "Solo se avisa por un turno confirmado" in r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(LinkDeCambio)) == 0


def test_con_el_link_la_persona_cambia_sin_limite_de_horas_y_sin_gastar_su_cambio(n):
    reserva = turno(n, LUNES, "9:00")  # mañana a las 9: por su cuenta ya no podría (faltan 13 horas)
    llave = _llave_del_aviso(n, reserva)
    assert agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).cambios_avisados == [reserva]
    r = _cambiar_con_link(n, reserva, llave, JUEVES, "11:00")
    assert r.status_code == 200, r.text
    nueva = r.json()
    assert nueva["reemplaza_a"] == reserva and nueva["sena_pagada"] is True and nueva["codigo_vale"] is True
    assert (en_base(nueva["reserva_id"]).cambios, en_base(reserva).estado) == (0, "cancelada")
    assert pagos_de(nueva["reserva_id"]) == [("aprobado", "mp-1")]
    assert agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).cambios_avisados == []
    # El código que armó la página abre el turno nuevo, y la persona todavía tiene su cambio.
    assert reservas.ver_reserva(nueva["reserva_id"], None, codigo=NUEVO_COD, ahora=AHORA).cambio_hasta is not None
    assert cambiar(n, nueva["reserva_id"], VIERNES, "9:00", codigo=NUEVO_COD).estado == "confirmada"


def test_el_link_es_de_un_solo_uso_de_un_solo_turno_y_vence(n):
    reserva = turno(n, MARTES, "9:00")
    otra = turno(n, MARTES, "9:30", codigo=OTRO_COD, telefono="11 5555-0002", pago="mp-2")
    llave = _llave_del_aviso(n, reserva)
    # De otro turno, de otro negocio, sin llave, con una mal formada o con una vieja: 401, siempre igual.
    for respuesta in (_ver_con_link(n, otra, llave), _ver_con_link(n, reserva, llave, negocio=n["otro"]),
                      _ver_con_link(n, reserva, None), _ver_con_link(n, reserva, "x" * 43),
                      _ver_con_link(n, reserva, "corta"), _ver_con_link(n, "f" * 32, llave),
                      _cambiar_con_link(n, otra, llave, JUEVES, "10:00"),
                      _cambiar_con_link(n, reserva, llave, JUEVES, "10:00", negocio=n["otro"]),
                      _cancelar_con_link(n, otra, llave), _cancelar_con_link(n, reserva, llave, negocio=n["otro"])):
        assert respuesta.status_code == 401, respuesta.text
        assert respuesta.json()["detail"].startswith("Ese link ya no sirve")
    assert (en_base(reserva).estado, en_base(otra).estado) == ("confirmada", "confirmada")
    # Pedir otro aviso deja sin efecto el anterior.
    nueva_llave = _llave_del_aviso(n, reserva)
    assert nueva_llave != llave and _ver_con_link(n, reserva, llave).status_code == 401
    # Si el horario que eligió ya no está, el turno queda como estaba y el link sigue sirviendo.
    r = _cambiar_con_link(n, reserva, nueva_llave, MARTES, "9:30")
    assert r.status_code == 409 and en_base(reserva).estado == "confirmada"
    r = _cambiar_con_link(n, reserva, nueva_llave, JUEVES, "10:00")
    assert r.status_code == 200
    # Usado: no abre nada más. El mismo pedido repetido devuelve el turno nuevo, sin hacer otro.
    assert _ver_con_link(n, reserva, nueva_llave).status_code == 401
    assert _cambiar_con_link(n, reserva, nueva_llave, VIERNES, "10:00").status_code == 409
    assert _cancelar_con_link(n, reserva, nueva_llave).status_code == 401
    repetido = _cambiar_con_link(n, reserva, nueva_llave, JUEVES, "10:00")
    assert repetido.status_code == 200 and repetido.json()["reserva_id"] == r.json()["reserva_id"]
    assert repetido.json()["ya_existia"] is True and repetido.json()["codigo_vale"] is True
    con_otro_codigo = _cambiar_con_link(n, reserva, nueva_llave, JUEVES, "10:00", codigo="Qw8-otro_CODIGO-distinto-9hT3mZk")
    assert con_otro_codigo.status_code == 200 and con_otro_codigo.json()["codigo_vale"] is False
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 3


def test_el_link_vence_cuando_empieza_el_turno(n, monkeypatch):
    reserva = turno(n, LUNES, "9:00")
    llave = _llave_del_aviso(n, reserva)
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(LUNES, "9:00"))
    assert _ver_con_link(n, reserva, llave).status_code == 401
    assert _cambiar_con_link(n, reserva, llave, JUEVES, "10:00").status_code == 401
    assert _cancelar_con_link(n, reserva, llave).status_code == 401


def test_con_el_link_tambien_valen_el_mismo_servicio_y_los_30_dias(n):
    reserva = turno(n, MARTES, "9:00")
    llave = _llave_del_aviso(n, reserva)
    assert _cambiar_con_link(n, reserva, llave, JUEVES, "10:00", servicio="sin_sena").status_code == 422
    assert _cambiar_con_link(n, reserva, llave, MARTES + timedelta(days=35), "10:00").status_code == 422
    assert _cambiar_con_link(n, reserva, llave, JUEVES, "10:00", codigo="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa").status_code == 422
    assert en_base(reserva).estado == "confirmada" and _ver_con_link(n, reserva, llave).status_code == 200


def test_si_cancela_con_el_link_el_dueno_ve_devolver_la_sena_y_la_marca_hecha(n):
    c = n["cliente"]
    reserva = turno(n, MARTES, "9:00", nombre="Ana Pérez")
    llave = _llave_del_aviso(n, reserva)
    r = _cancelar_con_link(n, reserva, llave)
    assert r.status_code == 200 and r.json()["estado"] == "cancelada" and bloques_de(reserva) == 0
    assert "09:00" not in libres(n, MARTES)  # el horario quedó suelto, pero el negocio no atiende a esa hora
    assert _cancelar_con_link(n, reserva, llave).status_code == 200  # el pedido repetido no es un error
    assert pagos_de(reserva) == [("aprobado", "mp-1")]  # Aparecé no devuelve plata: la devuelve el dueño
    pendientes = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones
    assert [(d.texto, d.reserva_id, d.dia, d.hora, d.servicio, d.inicial) for d in pendientes] == \
        [("Devolver la seña de $5.000", reserva, MARTES.isoformat(), "09:00", "Consulta", "A.")]
    # Sin clave no se ven; con la llave de otro negocio no se marcan.
    assert agenda.ver(n["id"], con_clave=False, ahora=AHORA).devoluciones is None
    hecha = f"/api/reservas/negocios/{n['id']}/agenda/devoluciones/{pendientes[0].pago_id}/hecha"
    assert c.post(hecha, headers={"X-Agenda": n["llave_del_otro"]}).status_code == 401
    de_otro = f"/api/reservas/negocios/{n['otro']}/agenda/devoluciones/{pendientes[0].pago_id}/hecha"
    assert c.post(de_otro, headers={"X-Agenda": n["llave_del_otro"]}).status_code == 404
    r = c.post(hecha, headers={"X-Agenda": n["llave"]})
    assert r.status_code == 200 and r.json() == {"devoluciones": []}
    assert c.post(hecha, headers={"X-Agenda": n["llave"]}).status_code == 200  # marcarla dos veces no cambia nada
    assert agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones == []
    assert pagos_de(reserva) == [("aprobado", "mp-1")]  # sigue siendo el pago verificado: solo se anotó que la devolvió


def test_si_mercado_pago_avisa_la_devolucion_deja_de_estar_pendiente_sola(n):
    reserva = turno(n, MARTES, "9:00")
    _cancelar_con_link(n, reserva, _llave_del_aviso(n, reserva))
    assert len(agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones) == 1
    assert reservas.anotar_devolucion(reserva, "mp-1", ahora=AHORA) is True
    assert agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones == []


def _para_devolver(n) -> list[tuple[str, int, str]]:
    return [(d.reserva_id, d.monto, d.por_que)
            for d in agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones]


@pytest.mark.parametrize("quien", ["dueno", "panel"])
def test_si_cancela_el_negocio_un_turno_con_la_sena_paga_le_queda_devolver_la_sena(n, monkeypatch, quien):
    c, clave = n["cliente"], "clave-larga-del-panel-de-reservas-0001"
    monkeypatch.setenv("ADMIN_CLAVE", clave)
    reserva, sin_sena = turno(n, MARTES, "9:00"), turno(n, MARTES, "10:00", servicio="sin_sena", codigo=OTRO_COD)
    for cual in (reserva, sin_sena, reserva):  # la segunda vez es un reintento: no cambia nada
        r = c.post(f"/api/reservas/negocios/{n['id']}/agenda/reservas/{cual}/cancelacion",
                   headers={"X-Agenda": n["llave"]}) if quien == "dueno" else \
            c.post(f"/api/reservas/admin/reservas/{cual}/cancelacion", headers={"X-Clave": clave})
        assert r.status_code == 200, r.text
    assert _para_devolver(n) == [(reserva, 5000, "El turno se canceló.")]
    assert pagos_de(reserva) == [("aprobado", "mp-1")]  # Aparecé no mueve plata
    [pendiente] = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones
    assert c.post(f"/api/reservas/negocios/{n['id']}/agenda/devoluciones/{pendiente.pago_id}/hecha",
                  headers={"X-Agenda": n["llave"]}).json() == {"devoluciones": []}


def test_si_pago_dos_veces_y_cancela_el_negocio_tiene_que_devolver_las_dos(n):
    reserva = turno(n, MARTES, "9:00")
    assert reservas.registrar_pago(reserva, "mp-2", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_doble"
    reservas.cancelar_por_el_negocio(reserva, negocio_id=n["id"], ahora=AHORA)
    assert sorted(_para_devolver(n)) == [(reserva, 5000, "El turno se canceló."), (reserva, 5000, "Pagó dos veces.")]
    # Devuelve la primera y la marca; después Mercado Pago avisa esa misma devolución. La otra sigue pendiente.
    with sesion() as s:
        primera = s.scalars(select(Pago.id).where(Pago.mp_payment_id == "mp-1")).one()
    assert len(reprogramar.devolucion_hecha(n["id"], primera, ahora=AHORA).devoluciones) == 1
    assert reservas.anotar_devolucion(reserva, "mp-1", ahora=AHORA) is True
    assert _para_devolver(n) == [(reserva, 5000, "El turno se canceló.")]
    with sesion() as s:
        segunda = s.scalars(select(Pago.id).where(Pago.mp_payment_id == "mp-2")).one()
    assert reprogramar.devolucion_hecha(n["id"], segunda, ahora=AHORA).devoluciones == []
    assert reservas.anotar_devolucion(reserva, "mp-2", ahora=AHORA) is True and _para_devolver(n) == []


@pytest.mark.parametrize("devolvio, marco", [("mp-1", "mp-2"), ("mp-2", "mp-1")])
def test_si_marca_la_que_no_devolvio_la_otra_sigue_para_devolver(n, devolvio, marco):
    """Las dos se ven iguales en la agenda: lo que cuenta es cuál se devolvió en Mercado Pago."""
    reserva = turno(n, MARTES, "9:00")
    reservas.registrar_pago(reserva, "mp-2", monto=5000, pagado=AHORA, ahora=AHORA)
    reservas.cancelar_por_el_negocio(reserva, negocio_id=n["id"], ahora=AHORA)
    with sesion() as s:
        marcada = s.scalars(select(Pago.id).where(Pago.mp_payment_id == marco)).one()
    reprogramar.devolucion_hecha(n["id"], marcada, ahora=AHORA)
    assert reservas.anotar_devolucion(reserva, devolvio, ahora=AHORA) is True
    [queda] = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones
    assert queda.pago_id == marcada
    assert reservas.anotar_devolucion(reserva, marco, ahora=AHORA) is True and _para_devolver(n) == []


def test_si_marco_las_dos_como_devueltas_el_aviso_de_una_no_vuelve_a_pedir_la_otra(n):
    reserva = turno(n, MARTES, "9:00")
    reservas.registrar_pago(reserva, "mp-2", monto=5000, pagado=AHORA, ahora=AHORA)
    reservas.cancelar_por_el_negocio(reserva, negocio_id=n["id"], ahora=AHORA)
    for d in agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones:
        reprogramar.devolucion_hecha(n["id"], d.pago_id, ahora=AHORA)
    assert reservas.anotar_devolucion(reserva, "mp-1", ahora=AHORA) is True and _para_devolver(n) == []


def test_un_segundo_pago_despues_de_mover_el_turno_queda_en_el_turno_movido_y_a_la_vista_del_dueno(n):
    primera = turno(n)
    segunda = cambiar(n, primera, JUEVES, "11:00").reserva_id
    tercera = _cambiar_con_link(n, segunda, _llave_del_aviso(n, segunda), VIERNES, "9:00").json()["reserva_id"]
    # El link de pago sigue nombrando la primera reserva.
    assert reservas.registrar_pago(primera, "mp-9", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_doble"
    assert reservas.registrar_pago(primera, "mp-9", monto=5000, pagado=AHORA, ahora=AHORA) == "ya_registrado"
    assert pagos_de(primera) == pagos_de(segunda) == []
    assert sorted(pagos_de(tercera)) == [("aprobado", "mp-1"), ("pago_doble", "mp-9")]
    assert _para_devolver(n) == [(tercera, 5000, "Pagó dos veces: devolvé una sola.")]
    with sesion() as s:
        assert s.scalars(select(Pago.movido_de).where(Pago.mp_payment_id == "mp-9")).one() == primera
        assert s.scalars(select(Aviso.reserva_id).where(Aviso.tipo == "pago_doble")).all() == [tercera]
    vista = reservas.ver_reserva(tercera, None, codigo=NUEVO_COD, ahora=AHORA)
    assert vista.estado == "confirmada" and vista.sena_pagada and not vista.pago_sin_turno
    # Da lo mismo cuál devuelva: si devuelve la primera, la segunda es la seña y ya no hay nada pendiente.
    assert reservas.anotar_devolucion(primera, "mp-1", ahora=AHORA) is True
    assert sorted(pagos_de(tercera)) == [("aprobado", "mp-9"), ("devuelto", "mp-1")] and _para_devolver(n) == []


def test_un_pago_por_el_link_viejo_de_un_turno_movido_y_cancelado_queda_para_devolver(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    reservas.cancelar(nueva, codigo=COD, ahora=AHORA)  # canceló la persona: por la primera seña vale la política
    assert _para_devolver(n) == []
    assert reservas.registrar_pago(vieja, "mp-9", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_doble"
    assert _para_devolver(n) == [(nueva, 5000, "Pagó dos veces.")]
    # Y si la primera seña ya se había devuelto, la que entra no tiene turno: también queda a la vista, en el nuevo.
    otra = turno(n, MARTES, "9:00", codigo=OTRO_COD, telefono="11 5555-0002", pago="mp-3")
    movida = cambiar(n, otra, JUEVES, "9:00", codigo=OTRO_COD).reserva_id
    assert reservas.anotar_devolucion(otra, "mp-3", ahora=AHORA) is True
    reservas.cancelar(movida, codigo=OTRO_COD, ahora=AHORA)
    assert reservas.registrar_pago(otra, "mp-10", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_sin_turno"
    assert pagos_de(otra) == [] and (movida, 5000, "Pagó cuando ya no había turno.") in _para_devolver(n)
    assert reservas.anotar_devolucion(otra, "mp-10", ahora=AHORA) is True and len(_para_devolver(n)) == 1


def test_cancelar_por_su_cuenta_no_deja_una_devolucion_pendiente(n):
    """La devolución pendiente es de cuando el que no puede es el negocio. Si cancela la persona, vale la política."""
    reserva = turno(n, MARTES, "9:00")
    reservas.cancelar(reserva, codigo=COD, ahora=AHORA)
    assert agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).devoluciones == []


def test_en_un_demo_el_aviso_va_sin_numero_y_sin_el_nombre_de_quien_probo(n):
    with sesion() as s:
        s.get(Negocio, n["id"]).demo = True
        s.commit()
    reserva = turno(n, MARTES, "9:00", servicio="sin_sena", nombre="Valentino Real", telefono="11 5555-9999")
    r = _avisar(n, reserva)
    assert r.status_code == 303
    destino = urlsplit(r.headers["location"])
    texto = parse_qs(destino.query)["text"][0]
    assert destino.path == "/" and "5555" not in r.headers["location"] and "Valentino" not in texto
    assert texto.startswith("(Ejemplo de un negocio de demostración, con datos inventados.) Hola Ana,")


def test_con_solo_demo_un_negocio_real_no_avisa_y_uno_de_prueba_si(n, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    reserva = turno(n, MARTES, "9:00", servicio="sin_sena")
    r = _avisar(n, reserva)
    assert r.status_code == 409 and "todavía no están habilitados" in r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(LinkDeCambio)) == 0
        s.get(Negocio, n["id"]).prueba = True
        s.commit()
    assert _avisar(n, reserva).status_code == 303


def test_ni_la_llave_ni_el_telefono_quedan_en_el_log(n, caplog):
    reserva = turno(n, MARTES, "9:00", telefono="11 5555-1234")
    with caplog.at_level("DEBUG"):
        llave = _llave_del_aviso(n, reserva)
        _ver_con_link(n, reserva, llave)
        _cambiar_con_link(n, reserva, llave, JUEVES, "10:00")
    assert llave not in caplog.text and "55551234" not in caplog.text and NUEVO_COD not in caplog.text


# --- Los mails ---


def test_el_mail_del_turno_nuevo_dice_que_cambio_de_horario_y_no_hay_mail_de_cancelacion(n):
    vieja = turno(n)
    with sesion() as s:
        antes = s.scalar(select(func.count()).select_from(Envio))
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    with sesion() as s:
        nuevos = s.execute(select(Envio.tipo, Envio.destinatario, Envio.reserva_id).order_by(Envio.creado, Envio.id)
                           .offset(antes)).all()
        assert sorted(nuevos) == [("reserva_confirmada", "negocio", nueva), ("reserva_confirmada", "persona", nueva)]
        negocio = s.get(Negocio, n["id"])
        t = avisos._turno(s, s.get(Reserva, nueva), negocio)
        de_antes = avisos._turno(s, s.get(Reserva, vieja), negocio)
    assert t.reemplaza == "miércoles 16/12 a las 10:00" and de_antes.reemplaza is None and t.sena_pagada
    a_la_persona = mensajes.a_la_persona_confirmada(t, codigo=COD, responder_a=None)
    assert "Tu turno cambió de horario" in a_la_persona.html
    assert "Tu turno del miércoles 16/12 a las 10:00 pasó a este horario" in a_la_persona.texto
    assert "no hay que pagar de nuevo" in a_la_persona.texto
    al_negocio = mensajes.al_negocio_reserva(t, "reserva_confirmada")
    assert al_negocio.asunto == "Turno cambiado: jueves 17/12 a las 11:00"
    assert "Antes era el miércoles 16/12 a las 10:00" in al_negocio.texto and TEL not in al_negocio.texto
    # Un turno común sigue diciendo lo de siempre.
    assert mensajes.al_negocio_reserva(de_antes, "reserva_confirmada").asunto.startswith("Turno confirmado")


# --- La tool MCP ---


def test_reprogramar_reserva_por_mcp_con_el_mismo_numero_y_codigo_que_cancelar(n):
    vieja = turno(n)
    r = llamar("reprogramar_reserva", {"reserva_id": vieja, "codigo": COD, "horario_id": horario(n, JUEVES, "11:00")})
    assert not r.is_error, r.content
    nueva = r.structured_content
    assert nueva["reemplaza_a"] == vieja and nueva["estado"] == "confirmada" and nueva["sena_pagada"] is True
    assert nueva["cambio_hasta"] is None  # ya usó su cambio
    # ver_reserva de la anterior dice dónde quedó el turno.
    vista = llamar("ver_reserva", {"reserva_id": vieja, "codigo": COD}).structured_content
    assert vista["reemplazada_por"] == nueva["reserva_id"] and vista["estado"] == "cancelada"
    # El segundo cambio se rechaza con un texto que el agente puede decir, y no cambia nada.
    otra = llamar("reprogramar_reserva", {"reserva_id": nueva["reserva_id"], "codigo": COD,
                                          "horario_id": horario(n, VIERNES, "9:00")})
    assert otra.is_error and "ya se cambió una vez" in otra.content[0].text
    assert en_base(nueva["reserva_id"]).estado == "confirmada"


@pytest.mark.parametrize("argumentos, dice", [
    ({"codigo": ""}, "Sin el código no se puede cambiar"),
    ({"codigo": "1155550001"}, "Sin el código no se puede cambiar"),
    ({"codigo": OTRO_COD}, "No encontramos una reserva"),
    ({"codigo": COD, "motivo": "dolor de muela"}, "no acepta"),
    ({"codigo": COD, "telefono": TEL}, "no acepta"),
])
def test_reprogramar_reserva_por_mcp_no_hace_nada_sin_el_codigo_ni_con_datos_de_mas(n, argumentos, dice):
    vieja = turno(n)
    r = llamar("reprogramar_reserva", {"reserva_id": vieja, "horario_id": horario(n, JUEVES, "11:00")} | argumentos)
    assert r.is_error and dice in r.content[0].text and "dolor" not in r.content[0].text
    assert en_base(vieja).estado == "confirmada" and en_base(vieja).reemplazada_por is None


def test_la_tool_dice_sus_limites_y_que_la_sena_pasa(n):
    import asyncio

    from app.reservas.mcp_server import servidor

    tools = {t.name: t for t in asyncio.run(servidor.list_tools())}
    tool = tools["reprogramar_reserva"]
    assert tool.input_schema["required"] == ["reserva_id", "codigo", "horario_id"]
    assert set(tool.input_schema["properties"]) == {"reserva_id", "codigo", "horario_id"}
    for frase in ("una sola vez", "24 si la política no", "próximos 30 días", "no hay que pagar de nuevo",
                  "confirmá con la persona", "cambio_hasta", "OTRO número"):
        assert frase in tool.description, frase
    assert tool.annotations.read_only_hint is False and tool.annotations.idempotent_hint is True


# --- Con una ausencia: el recorrido entero ---


def test_vacaciones_un_turno_que_hay_que_mover_y_la_persona_que_lo_pasa_a_otro_dia(n):
    from app.reservas import ausencias

    reserva = turno(n, MARTES, "10:00")
    c, dueno = n["cliente"], {"X-Agenda": n["llave"]}
    cuerpo = {"recurso_id": n["uno"], "desde": LUNES.isoformat(), "hasta": VIERNES.isoformat(), "rotulo": "vacaciones"}
    r = c.post(f"/api/reservas/negocios/{n['id']}/agenda/ausencias", json=cuerpo | {"turnos": []}, headers=dueno)
    assert r.status_code == 201, r.text
    # La ausencia no canceló ni movió nada: el turno sigue confirmado y queda arriba, para mover.
    assert en_base(reserva).estado == "confirmada"
    por_mover = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA).por_mover
    assert [t.reserva_id for t in por_mover] == [reserva]
    llave = _llave_del_aviso(n, reserva)
    # La persona ve los horarios del servicio: esa semana solo atiende el otro profesional.
    horarios = c.get(f"/api/reservas/negocios/{n['id']}/horarios",
                     params={"servicio_id": n["con_sena"], "desde": LUNES.isoformat(), "hasta": VIERNES.isoformat()}).json()
    assert {h["recurso"]["id"] for h in horarios["horarios"]} == {n["dos"]}
    assert "vacaciones" not in str(horarios)
    r = _cambiar_con_link(n, reserva, llave, JUEVES, "11:00", recurso="dos")
    assert r.status_code == 200, r.text
    assert "vacaciones" not in r.text and r.json()["sena_pagada"] is True
    la_agenda = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA)
    assert la_agenda.por_mover == [] and la_agenda.cambios_avisados == [] and la_agenda.devoluciones == []
    assert ausencias.ver(n["id"], ahora=AHORA).ausencias  # la ausencia sigue: nadie la tocó


def test_dejar_la_demo_como_nueva_borra_tambien_los_links(n):
    with sesion() as s:
        s.get(Negocio, n["id"]).demo = True
        s.commit()
    reserva = turno(n, MARTES, "9:00", servicio="sin_sena")
    _llave_del_aviso(n, reserva)
    with sesion() as s:
        demo_nueva._borrar_reservas(s, n["id"])
        s.commit()
        assert s.scalar(select(func.count()).select_from(LinkDeCambio)) == 0
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0
        assert s.scalar(select(func.count()).select_from(Acceso)) == 0


# --- Lo que encontró la revisión ---


def test_el_codigo_con_el_que_se_reservo_sigue_abriendo_el_turno_que_se_movio_con_el_link_del_negocio(n):
    vieja = turno(n, MARTES, "9:00")
    nueva = _cambiar_con_link(n, vieja, _llave_del_aviso(n, vieja), JUEVES, "11:00").json()["reserva_id"]
    de_antes = reservas.ver_reserva(vieja, None, codigo=COD, ahora=AHORA)
    assert de_antes.reemplazada_por == nueva and "mismo código" in de_antes.proximo_paso
    # Lo que dice es cierto: el código del primer mail abre el turno nuevo, igual que el que armó la página.
    assert reservas.ver_reserva(nueva, None, codigo=COD, ahora=AHORA).estado == "confirmada"
    assert reservas.ver_reserva(nueva, None, codigo=NUEVO_COD, ahora=AHORA).estado == "confirmada"
    # Y sirve para lo mismo que antes: el cambio de la persona (que no se gastó) y cancelar.
    tercera = cambiar(n, nueva, VIERNES, "9:00").reserva_id
    assert reservas.cancelar(tercera, codigo=COD, ahora=AHORA).estado == "cancelada"
    # El código de otra reserva no abre nada de esta cadena.
    for reserva_id in (vieja, nueva, tercera):
        with pytest.raises(NoExiste):
            reservas.ver_reserva(reserva_id, None, codigo=OTRO_COD, ahora=AHORA)


def test_cancelar_con_el_numero_viejo_no_dice_que_ya_estaba_cancelada(n):
    vieja = turno(n)
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    with pytest.raises(TransicionInvalida, match=f"sigue en pie: ahora es la reserva {nueva}.*con el mismo código"):
        reservas.cancelar(vieja, codigo=COD, ahora=AHORA)
    assert en_base(nueva).estado == "confirmada" and bloques_de(nueva) > 0
    # Por MCP, lo mismo: el agente no puede contar que canceló.
    r = llamar("cancelar_reserva", {"reserva_id": vieja, "codigo": COD})
    assert r.is_error and nueva in r.content[0].text and "sigue en pie" in r.content[0].text
    assert reservas.cancelar(nueva, codigo=COD, ahora=AHORA).estado == "cancelada"


def test_el_numero_viejo_sigue_llevando_al_turno_hasta_que_termina_el_nuevo(n):
    vieja = turno(n, MARTES, "10:00")
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    despues_del_viejo = bsas(MARTES, "12:00")  # el horario de antes ya pasó; el turno es el jueves
    assert reservas.ver_reserva(vieja, None, codigo=COD, ahora=despues_del_viejo).reemplazada_por == nueva
    assert reservas.ver_reserva(vieja, TEL, ahora=despues_del_viejo).reemplazada_por == nueva
    assert reservas.ver_reserva(nueva, None, codigo=COD, ahora=despues_del_viejo).estado == "confirmada"
    with pytest.raises(TransicionInvalida, match=nueva):
        reservas.cancelar(vieja, codigo=COD, ahora=despues_del_viejo)
    # Terminado el turno nuevo, vence todo junto.
    despues_del_nuevo = bsas(JUEVES, "12:00")
    for reserva_id in (vieja, nueva):
        with pytest.raises(reservas.CodigoVencido):
            reservas.ver_reserva(reserva_id, None, codigo=COD, ahora=despues_del_nuevo)
    with pytest.raises(NoExiste):
        reservas.ver_reserva(vieja, TEL, ahora=despues_del_nuevo)


def test_el_pago_de_mas_que_falta_devolver_pasa_con_la_sena(n):
    vieja = turno(n)
    assert reservas.registrar_pago(vieja, "mp-2", monto=5000, pagado=AHORA, ahora=AHORA) == "pago_doble"
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    assert pagos_de(vieja) == [] and sorted(pagos_de(nueva)) == [("aprobado", "mp-1"), ("pago_doble", "mp-2")]
    with sesion() as s:
        avisados = s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == "sena_devuelta"))
    # El negocio devuelve el que valía, que es lo que se le pidió: el otro pasa a ser la seña, sin aviso.
    assert reservas.anotar_devolucion(vieja, "mp-1", ahora=AHORA) is True
    assert sorted(pagos_de(nueva)) == [("aprobado", "mp-2"), ("devuelto", "mp-1")]
    assert reservas.ver_reserva(nueva, None, codigo=COD, ahora=AHORA).sena_pagada
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == "sena_devuelta")) == avisados


def test_la_devolucion_sigue_al_turno_por_toda_la_cadena(n):
    primera = turno(n)
    segunda = cambiar(n, primera, JUEVES, "11:00").reserva_id
    tercera = _cambiar_con_link(n, segunda, _llave_del_aviso(n, segunda), VIERNES, "9:00").json()["reserva_id"]
    # Mercado Pago nombra la reserva para la que se pagó; un pago que no es de esta cadena no cambia nada.
    assert reservas.anotar_devolucion(primera, "mp-no-es", ahora=AHORA) is False
    assert reservas.anotar_devolucion(primera, "mp-1", ahora=AHORA) is True
    assert pagos_de(tercera) == [("devuelto", "mp-1")] and pagos_de(primera) == pagos_de(segunda) == []


def test_el_link_deja_de_servir_si_el_dueno_resuelve_el_turno_de_otra_manera(n):
    from app.reservas import ausencias

    reserva = turno(n, MARTES, "9:00")
    # Sin una ausencia que lo tape no hay nada que avisar.
    r = _avisar(n, reserva, para_mover=False)
    assert r.status_code == 409 and "No atiendo" in r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(LinkDeCambio)) == 0
    llave = _llave_del_aviso(n, reserva)
    assert _ver_con_link(n, reserva, llave).status_code == 200
    # El dueño cambia de idea: «Lo atiendo igual». El link ya no muestra, no mueve ni cancela.
    ausencias.elegir(n["id"], reserva, ausencias.Eleccion(reserva_id=reserva, eleccion="atiendo"), ahora=AHORA)
    for respuesta in (_ver_con_link(n, reserva, llave), _cambiar_con_link(n, reserva, llave, JUEVES, "11:00"),
                      _cancelar_con_link(n, reserva, llave)):
        assert respuesta.status_code == 401
        assert respuesta.json()["detail"].startswith("Ese link ya no hace falta: el negocio va a atender ese turno")
    la_agenda = agenda.ver(n["id"], con_clave=True, del_dueno=True, ahora=AHORA)
    assert en_base(reserva).estado == "confirmada" and la_agenda.devoluciones == []
    assert _avisar(n, reserva, para_mover=False).status_code == 409  # ni se avisa de nuevo


def test_el_link_deja_de_servir_si_se_borra_la_ausencia_o_lo_atiende_otro(n):
    from app.reservas import ausencias

    reserva = turno(n, MARTES, "9:00")
    llave = _llave_del_aviso(n, reserva)
    ausencias.elegir(n["id"], reserva, ausencias.Eleccion(reserva_id=reserva, eleccion="otro", recurso_id=n["dos"]),
                     ahora=AHORA)
    assert _cancelar_con_link(n, reserva, llave).status_code == 401 and en_base(reserva).recurso_id == n["dos"]
    otra = turno(n, MIERCOLES, "9:00", codigo=OTRO_COD, telefono="11 5555-0002", pago="mp-2")
    llave = _llave_del_aviso(n, otra)
    for ausencia in ausencias.ver(n["id"], ahora=AHORA).ausencias:
        ausencias.borrar(n["id"], ausencia.id, ahora=AHORA)
    assert _cambiar_con_link(n, otra, llave, JUEVES, "11:00").status_code == 401
    assert en_base(otra).estado == "confirmada" and pagos_de(otra) == [("aprobado", "mp-2")]


def test_un_turno_recuperado_por_la_lista_de_espera_lo_sigue_siendo_si_se_cambia_de_dia(n):
    from app.reservas import espera

    vieja = turno(n)
    with sesion() as s:
        s.get(Reserva, vieja).espera_id = "e" * 32
        s.commit()
        assert espera.recuperados(s, n["id"], AHORA).turnos == 1
    nueva = cambiar(n, vieja, JUEVES, "11:00").reserva_id
    with sesion() as s:
        cuenta = espera.recuperados(s, n["id"], AHORA)
        assert (cuenta.turnos, cuenta.senas_pesos) == (1, 5000) and s.get(Reserva, nueva).espera_id == "e" * 32


def test_las_respuestas_del_link_del_negocio_no_traen_ningun_dato_de_la_persona(n):
    """El link sale de la agenda del dueño, y con la llave de la agenda no sale el nombre, el teléfono ni el email."""
    reserva = turno(n, MARTES, "9:00", nombre="Juana Realdeverdad", telefono="11 4444-1234")
    otra = turno(n, MARTES, "9:30", codigo=OTRO_COD, telefono="11 4444-5678", nombre="Pedro Tambienreal", pago="mp-2")
    vista = _ver_con_link(n, reserva, _llave_del_aviso(n, reserva))
    cambiada = _cambiar_con_link(n, reserva, _llave_del_aviso(n, reserva), JUEVES, "11:00")
    cancelada = _cancelar_con_link(n, otra, _llave_del_aviso(n, otra))
    for respuesta in (vista, cambiada, cancelada):
        assert respuesta.status_code == 200, respuesta.text
        for dato in ("Juana", "Realdeverdad", "Pedro", "Tambienreal", "1234", "5678", "4444"):
            assert dato not in respuesta.text
    assert cambiada.json()["cliente"] is None and cancelada.json()["cliente"] is None


@pytest.mark.parametrize("demo", [True, False])
def test_el_codigo_que_arma_la_pagina_del_link_abre_el_turno_sin_los_datos_de_la_persona(n, demo):
    """Quien tiene la llave de la agenda puede armarse ese link y elegir el código: con ese código el turno se ve y se
    cancela, pero sin el nombre, el teléfono ni el email. El demo importa más: su agenda se muestra en las charlas."""
    with sesion() as s:
        s.get(Negocio, n["id"]).demo = demo
        s.commit()
    vieja = turno(n, MARTES, "9:00", servicio="sin_sena", nombre="Juana Realdeverdad", telefono="11 4444-1234")
    nueva = _cambiar_con_link(n, vieja, _llave_del_aviso(n, vieja), JUEVES, "11:00", servicio="sin_sena")
    nueva = nueva.json()["reserva_id"]
    for reserva in (vieja, nueva):
        r = n["cliente"].post(f"/api/reservas/reservas/{reserva}/consulta", json={"codigo": NUEVO_COD})
        if reserva == vieja:
            assert r.status_code == 404  # ese código es del turno nuevo
            continue
        assert r.status_code == 200 and r.json()["cliente"] is None, r.text
        for dato in ("Juana", "Realdeverdad", "1234", "4444"):
            assert dato not in r.text
    # Tampoco «reservando de nuevo» ese horario con el código: es el pedido repetido, que devuelve la reserva que hay.
    repetido = n["cliente"].post("/api/reservas/reservas", json={
        "horario_id": horario(n, JUEVES, "11:00", servicio="sin_sena"), "nombre": "Otro Nombre",
        "telefono": "11 6666-7777", "codigo": NUEVO_COD})
    assert repetido.status_code == 200 and repetido.json()["reserva_id"] == nueva and repetido.json()["cliente"] is None
    assert "Realdeverdad" not in repetido.text and "1234" not in repetido.text
    # Ni sirve para probar direcciones: con un email en el pedido, el aviso sale igual, sea o no el de la persona.
    with sesion() as s:
        s.execute(update(Reserva).where(Reserva.id == nueva).values(cliente_email="juana@ejemplo.com"))
        s.commit()
    con_email = [n["cliente"].post("/api/reservas/reservas", json={
        "horario_id": horario(n, JUEVES, "11:00", servicio="sin_sena"), "nombre": "Otro Nombre",
        "telefono": "11 6666-7777", "codigo": NUEVO_COD, "email": email}).json()["avisos"]
        for email in ("juana@ejemplo.com", "otra@ejemplo.com")]
    assert con_email[0] == con_email[1] != []
    # El código con el que reservó la persona sigue mostrando sus datos, que son de ella.
    assert reservas.ver_reserva(nueva, None, codigo=COD, ahora=AHORA).cliente.nombre == "Juana Realdeverdad"
    # Con el código del link también se puede usar el cambio de la persona: el turno al que pasa sigue sin sus datos.
    tercera = cambiar(n, nueva, VIERNES, "9:00", servicio="sin_sena", codigo=NUEVO_COD)
    assert tercera.cliente is None
    assert reservas.ver_reserva(tercera.reserva_id, None, codigo=NUEVO_COD, ahora=AHORA).cliente is None
    assert reservas.ver_reserva(tercera.reserva_id, None, codigo=COD, ahora=AHORA).cliente.nombre == "Juana Realdeverdad"
    cancelada = reservas.cancelar(tercera.reserva_id, codigo=NUEVO_COD, ahora=AHORA)
    assert cancelada.estado == "cancelada" and cancelada.cliente is None


def test_un_turno_que_se_paso_de_horario_cuenta_una_sola_vez_para_el_tope_sin_sena(n, monkeypatch):
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_HORA", "2")
    sin = turno(n, servicio="sin_sena")
    cambiar(n, sin, JUEVES, "9:00", servicio="sin_sena")
    # Es un solo turno: la segunda persona reserva; recién la tercera llega al tope.
    segunda = reservas.retener(horario(n, MARTES, "9:00", servicio="sin_sena"), "Beto Paz", "11 5555-0002", None,
                               canal="web", ahora=AHORA, codigo=OTRO_COD)
    assert segunda.estado == "confirmada"
    with pytest.raises(reservas.LimiteDelNegocio):
        reservas.retener(horario(n, MARTES, "9:30", servicio="sin_sena"), "Caro Sosa", "11 5555-0003", None,
                         canal="web", ahora=AHORA, codigo=NUEVO_COD)


def test_repetir_el_cambio_a_un_horario_del_que_el_turno_ya_se_movio_no_dice_listo(n):
    """La página del link muestra «Listo: tu turno pasó a otro horario» con cualquier 200: si después se movió a otro
    día, repetir el pedido de antes (una pestaña vieja) no puede contestar el horario del medio."""
    primera = turno(n, MARTES, "9:00")
    llave = _llave_del_aviso(n, primera)
    segunda = _cambiar_con_link(n, primera, llave, JUEVES, "10:00").json()["reserva_id"]
    tercera = cambiar(n, segunda, VIERNES, "11:00").reserva_id
    r = _cambiar_con_link(n, primera, llave, JUEVES, "10:00")
    assert r.status_code == 409 or r.json()["reserva_id"] == tercera


def test_repetir_el_cambio_a_un_turno_que_ya_se_cancelo_no_dice_listo(n):
    """Lo mismo si el turno nuevo se canceló: con un 200, la página diría «Confirmado» de un turno que no existe."""
    primera = turno(n, MARTES, "9:00")
    llave = _llave_del_aviso(n, primera)
    segunda = _cambiar_con_link(n, primera, llave, JUEVES, "10:00").json()["reserva_id"]
    reservas.cancelar(segunda, codigo=COD, ahora=AHORA)
    assert _cambiar_con_link(n, primera, llave, JUEVES, "10:00").status_code == 409
