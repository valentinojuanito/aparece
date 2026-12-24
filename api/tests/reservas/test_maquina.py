"""La máquina de estados de una reserva: retener, confirmar, cancelar y vencer (punto A del día 2).

El reloj se inyecta (ahora=…): nada espera de verdad.
"""

import logging
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from app.db import sesion
from app.reservas import accesos, limites, reservas
from app.reservas.disponibilidad import DatoInvalido, NoExiste, armar_horario_id, horarios_libres
from app.reservas.modelos import ZONA_HORARIA, Bloque, Reserva, Servicio
from app.reservas.reservas import (
    BaseOcupada, ErrorInterno, HorarioOcupado, LimiteDeRetenidas, LimiteSinSena, TransicionInvalida, cancelar,
    cancelar_por_el_negocio, confirmar, retener, vencer_retenidas, ver_reserva,
)

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, MAR, MARTES, bsas

TEL = "11 5555-0001"
TEL_NORMAL = "+5491155550001"
OTRO_TEL = "11 5555-0002"
# El código para ver y cancelar (día 4). Cada reserva de estos tests lo registra al reservar, como hace la web: la huella
# está atada a la reserva, así que el mismo código no abre otra.
COD = "codigo-de-prueba-ver-y-cancelar0"
OTRO_COD = "otro-codigo-de-prueba-0123456789"


def mas(minutos: int):
    return AHORA + timedelta(minutes=minutos)


@pytest.fixture()
def c(base):
    """Un consultorio que atiende los lunes de 9 a 12, con un servicio con seña y otro sin seña, de 30 minutos."""
    with sesion() as s:
        neg = A.negocio(s)
        ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
        con_sena = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        sin_sena = A.servicio(s, neg, "Control", 30, precio=10000)
        s.commit()
    return SimpleNamespace(negocio=neg, ana=ana, con_sena=con_sena, sin_sena=sin_sena)


def hid(c, hora="9:00", servicio=None, dia=LUNES):
    return armar_horario_id((servicio or c.con_sena).id, c.ana.id, bsas(dia, hora))


def reservar(c, hora="9:00", telefono=TEL, servicio=None, ahora=AHORA, nombre="Ana Pérez", email=None, canal="claude",
             codigo=COD):
    return retener(hid(c, hora, servicio), nombre, telefono, email, canal=canal, ahora=ahora, codigo=codigo)


def libres(c, ahora=AHORA, servicio=None):
    with sesion() as s:
        sv = s.get(Servicio, (servicio or c.con_sena).id)
        return A.horas(horarios_libres(s, sv, LUNES, LUNES, ahora=ahora))


def en_base(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


def bloques(reserva_id=None) -> int:
    with sesion() as s:
        consulta = select(func.count()).select_from(Bloque)
        if reserva_id:
            consulta = consulta.where(Bloque.reserva_id == reserva_id)
        return s.scalar(consulta)


def reservas_guardadas() -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(Reserva))


def poner_estado(reserva_id, estado):
    with sesion() as s:
        s.execute(update(Reserva).where(Reserva.id == reserva_id).values(estado=estado))
        s.commit()


# --- Retener ---


def test_con_sena_queda_retenida_15_minutos_y_ocupa_el_horario(c):
    r = reservar(c)

    assert r.estado == "retenida" and r.ya_existia is False
    assert r.vence == mas(15) and r.vence.tzinfo is not None
    assert r.vence.astimezone(ZONA_HORARIA).strftime("%H:%M") == "20:15"
    assert r.falta_pagar_sena is True
    # retener solo no crea el link (lo hace pagos_mp.reservar): lo dice, sin inventar uno.
    assert r.proximo_paso.startswith("Falta pagar la seña y todavía no hay link de pago")
    assert "retenido 15 minutos, hasta las 20:15 (hora de Argentina)" in r.proximo_paso
    # Reservó con un código de la web (el helper lo manda): se le dice que con ese link ve o cancela. Sin mail
    # configurado, no le llega otro por mail. Dice «la página web»: si después lo lee un agente (ver_reserva por MCP),
    # sabe de qué link se trata (día 5: con «te mostramos», los agentes simulados creían que se lo tenían que dar ellos).
    assert "Con el link que te dio la página web al reservar ves o cancelás el turno" in r.proximo_paso
    assert r.recibe_codigo is False
    assert r.link_pago is None and r.pago_hasta is None and r.sena_pagada is False
    assert "09:00" not in libres(c)
    assert bloques(r.reserva_id) == 6
    guardada = en_base(r.reserva_id)
    assert (guardada.estado, guardada.origen, guardada.cliente_telefono, guardada.cliente_nombre) == \
        ("retenida", "claude", TEL_NORMAL, "Ana Pérez")
    assert (guardada.precio, guardada.sena) == (20000, 5000)


def test_lo_que_devuelve_esta_en_hora_argentina_y_con_los_datos_del_cliente_enmascarados(c):
    r = reservar(c, email="ana.perez@ejemplo.com")

    assert r.inicio.isoformat() == "2026-12-14T09:00:00-03:00"
    assert r.fin.isoformat() == "2026-12-14T09:30:00-03:00"
    assert r.vence.isoformat() == "2026-12-13T20:15:00-03:00"
    assert r.dia_semana == "lunes"
    assert (r.negocio.id, r.servicio.id, r.recurso.id) == (c.negocio.id, c.con_sena.id, c.ana.id)
    assert (r.servicio.precio, r.servicio.sena) == (20000, 5000)
    assert r.cliente.model_dump() == {"nombre": "Ana Pérez", "telefono": "+549******0001", "email": "a***@ejemplo.com"}
    assert (r.negocio.zona, r.negocio.direccion) == ("CABA", None)  # sin dirección cargada: null, no se inventa
    assert TEL_NORMAL not in r.model_dump_json() and "ana.perez" not in r.model_dump_json()


def test_el_vencimiento_se_muestra_sin_microsegundos(c):
    r = reservar(c, ahora=AHORA.replace(microsecond=987654))
    assert r.vence.isoformat() == "2026-12-13T20:15:00-03:00"
    assert en_base(r.reserva_id).vence.microsecond == 987654  # lo guardado no cambia


def test_los_minutos_de_retencion_salen_de_la_variable_de_entorno(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_MINUTOS_RETENCION", "5")
    assert reservar(c).vence == mas(5)


def test_la_retencion_nunca_pasa_del_inicio_del_turno(c, monkeypatch):
    """Con RESERVAS_ANTICIPACION_MINUTOS menor que la retención: el lunes a las 8:50 se retiene el turno de las 9:00."""
    monkeypatch.setenv("RESERVAS_ANTICIPACION_MINUTOS", "0")
    r = reservar(c, ahora=bsas(LUNES, "8:50"))
    assert r.estado == "retenida" and r.vence == r.inicio == bsas(LUNES, "9:00")  # y no hasta las 9:05
    assert "El turno queda retenido 10 minutos, hasta las 09:00" in r.proximo_paso
    # Más lejos del inicio que la retención, nada cambia: los 15 minutos de siempre.
    assert reservar(c, "9:30", ahora=bsas(LUNES, "8:50")).vence == bsas(LUNES, "9:05")


def test_con_sena_y_menos_de_5_minutos_para_el_inicio_no_se_reserva(c, monkeypatch):
    """Si no da el tiempo para pagar la seña antes de que empiece el turno, no se entrega un link que vence enseguida."""
    monkeypatch.setenv("RESERVAS_ANTICIPACION_MINUTOS", "0")
    with pytest.raises(DatoInvalido) as error:
        reservar(c, ahora=bsas(LUNES, "8:56"))
    assert str(error.value) == ("Ese horario empieza muy pronto y ya no da el tiempo para pagar la seña. Pedí los "
                                "horarios de nuevo y elegí otro.")
    assert reservas_guardadas() == 0 and bloques() == 0
    # Con 5 minutos justos todavía se puede, y sin seña no hay nada que pagar: se reserva igual.
    assert reservar(c, ahora=bsas(LUNES, "8:55")).vence == bsas(LUNES, "9:00")
    assert reservar(c, "9:30", servicio=c.sin_sena, telefono=OTRO_TEL, ahora=bsas(LUNES, "9:28")).estado == "confirmada"


def test_sin_sena_queda_confirmada_directo(c):
    r = reservar(c, servicio=c.sin_sena)

    assert r.estado == "confirmada" and r.vence is None and r.falta_pagar_sena is False
    assert r.proximo_paso.startswith("Turno confirmado.")
    assert en_base(r.reserva_id).estado == "confirmada"
    assert bloques(r.reserva_id) == 6
    assert "09:00" not in libres(c, servicio=c.sin_sena)


def test_el_id_de_la_reserva_no_se_puede_adivinar(c):
    ids = [reservar(c, hora).reserva_id for hora in ("9:00", "9:30")]

    assert all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)  # 128 bits al azar (uuid4)
    assert ids[0] != ids[1] and ids[0][:8] != ids[1][:8]


def test_el_canal_se_guarda_en_el_origen(c):
    r = reservar(c, canal="web")
    assert en_base(r.reserva_id).origen == "web"


def test_un_canal_que_no_esta_en_la_lista_es_un_error_de_programacion(c):
    with pytest.raises(ValueError):
        reservar(c, canal="Claude Desktop 1.2")
    assert reservas_guardadas() == 0


@pytest.mark.parametrize("cambio, error", [
    ({"nombre": "Ana dolor de muela"}, DatoInvalido),
    ({"nombre": "A"}, DatoInvalido),
    ({"telefono": "15 1234-5678"}, DatoInvalido),
    ({"telefono": "+598 99 123 456"}, DatoInvalido),
    ({"email": "ana@"}, DatoInvalido),
])
def test_los_datos_del_cliente_se_validan_antes_de_guardar_nada(c, cambio, error):
    with pytest.raises(error):
        reservar(c, **cambio)
    assert reservas_guardadas() == 0 and bloques() == 0


@pytest.mark.parametrize("horario_id", ["", "h1_", "h1_xxxx", "9:00", None, 42])
def test_un_horario_id_que_no_es_nuestro_es_un_dato_invalido(c, horario_id):
    with pytest.raises(DatoInvalido, match="horario_id"):
        retener(horario_id, "Ana Pérez", TEL, canal="claude", ahora=AHORA)


def test_un_horario_de_un_servicio_que_ya_no_se_ofrece_no_existe(c):
    with sesion() as s:
        s.get(Servicio, c.con_sena.id).activo = False
        s.commit()
    with pytest.raises(NoExiste):
        reservar(c)


@pytest.mark.parametrize("hora, dia", [
    ("12:00", LUNES),  # fuera del horario de atención
    ("9:00", MARTES),  # el martes no atiende
    ("9:10", LUNES),  # fuera de la grilla de 30 minutos
])
def test_se_revalida_contra_el_motor_de_horarios(c, hora, dia):
    with pytest.raises(HorarioOcupado, match="ya no está libre"):
        retener(hid(c, hora, dia=dia), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    assert reservas_guardadas() == 0


@pytest.mark.parametrize("dia, ahora, motivo", [
    (LUNES, bsas(LUNES, "10:00"), "ya pasó"),
    (LUNES, bsas(LUNES, "9:00"), "ya pasó"),
    # ver_horarios a las 8:00 ofreció las 9:00 (justo una hora antes); la persona tardó 2 minutos en reservar.
    (LUNES, bsas(LUNES, "8:02"), "muy cerca: los turnos se reservan con al menos 60 minutos"),
    (LUNES + timedelta(days=35), AHORA, "hasta 30 días adelante"),
])
def test_si_el_horario_ya_paso_o_quedo_cerca_se_dice_el_motivo(c, dia, ahora, motivo):
    """No es que otra persona se lo ganó: decir «ya no está libre» confundiría a quien reserva."""
    assert "09:00" in libres(c, ahora=bsas(LUNES, "8:00"))
    with pytest.raises(DatoInvalido, match=motivo):
        retener(hid(c, "9:00", dia=dia), "Ana Pérez", TEL, canal="claude", ahora=ahora)
    assert reservas_guardadas() == 0


def test_otra_persona_en_el_mismo_horario_recibe_horario_ocupado(c):
    reservar(c)
    with pytest.raises(HorarioOcupado):
        reservar(c, telefono=OTRO_TEL, codigo=OTRO_COD)  # otra persona, desde su navegador
    with pytest.raises(HorarioOcupado):
        reservar(c, telefono=OTRO_TEL, codigo=None)  # o por un agente
    assert reservas_guardadas() == 1


# --- Idempotencia ---


def test_el_mismo_telefono_en_el_mismo_horario_devuelve_la_misma_reserva(c):
    primera = reservar(c)
    segunda = reservar(c, telefono="+54 9 11 5555 0001", nombre="  ana   PEREZ ", ahora=mas(5))

    assert segunda.reserva_id == primera.reserva_id
    assert (primera.ya_existia, segunda.ya_existia) == (False, True)
    assert segunda.vence == primera.vence  # no se estira la retención
    assert segunda.cliente.nombre == "Ana Pérez"  # no se cambia nada
    assert reservas_guardadas() == 1 and bloques() == 6


def test_el_pedido_repetido_con_otro_email_no_lo_cambia_y_lo_dice(c):
    """Ronda 3: la persona ve que escribió mal su email y el agente repite el pedido con el bueno. La reserva es la
    misma y el email no cambia (si cambiara, quien sabe nombre, teléfono y horario se mandaría el código a sí mismo),
    pero antes nadie se enteraba: el código para ver y cancelar iba a salir a la casilla equivocada."""
    primera = reservar(c, email="ana@gmial.com", codigo=None)
    segunda = reservar(c, email="ana@gmail.com", codigo=None, ahora=mas(3))

    assert segunda.reserva_id == primera.reserva_id and segunda.ya_existia
    assert en_base(primera.reserva_id).cliente_email == "ana@gmial.com"
    assert any("el email no se cambia" in aviso for aviso in segunda.avisos)
    assert segunda.cliente.email == "a***@gmial.com"


def test_el_aviso_del_email_sale_aunque_coincida_para_no_confirmar_cual_es(c):
    """Quien repite el pedido sabe el nombre, el teléfono y el horario; el aviso sale igual coincida o no el email,
    así no sirve para probar direcciones."""
    reservar(c, email="ana@gmail.com", codigo=None)
    igual = reservar(c, email="ana@gmail.com", codigo=None, ahora=mas(3))
    sin_email = reservar(c, codigo=None, ahora=mas(4))

    assert any("el email no se cambia" in aviso for aviso in igual.avisos)
    assert not any("email" in aviso for aviso in sin_email.avisos)


def test_con_el_codigo_el_aviso_del_email_sale_solo_si_cambio(c):
    """Con el código (la web, después de una respuesta perdida) quien pide es la dueña: se le dice solo si cambió."""
    primera = reservar(c, email="ana@gmail.com")
    misma = reservar(c, email="ana@gmail.com", ahora=mas(3))
    otra = reservar(c, email="ana.perez@gmail.com", ahora=mas(4))

    assert misma.reserva_id == otra.reserva_id == primera.reserva_id
    assert not any("email" in aviso for aviso in misma.avisos)
    assert any("el email no se cambia" in aviso for aviso in otra.avisos)
    assert en_base(primera.reserva_id).cliente_email == "ana@gmail.com"


def test_con_el_telefono_de_otra_persona_no_se_averigua_su_reserva(c):
    """La idempotencia no es un oráculo: con otro nombre se recibe lo mismo que cualquiera, sin id ni datos."""
    de_ana = reservar(c)
    with pytest.raises(HorarioOcupado) as error:
        reservar(c, nombre="Alguien Más", ahora=mas(1), codigo=OTRO_COD)
    assert de_ana.reserva_id not in str(error.value) and "Ana" not in str(error.value)
    with pytest.raises(HorarioOcupado) as de_un_desconocido:
        reservar(c, telefono=OTRO_TEL, ahora=mas(1), codigo=OTRO_COD)
    assert str(error.value) == str(de_un_desconocido.value)
    assert reservas_guardadas() == 1


def test_la_idempotencia_es_solo_para_reintentos_de_hace_minutos(c):
    """Con el nombre y el teléfono (sin el código de la reserva, como un agente). Con el código, la dueña la recibe
    siempre: test_accesos.py."""
    confirmada = reservar(c, servicio=c.sin_sena)
    assert reservar(c, servicio=c.sin_sena, ahora=mas(14), codigo=None).reserva_id == confirmada.reserva_id
    # Pasados los minutos de retención, el mismo pedido ya no devuelve la reserva (una de hace horas tampoco).
    for codigo in (None, OTRO_COD):
        with pytest.raises(HorarioOcupado):
            reservar(c, servicio=c.sin_sena, ahora=mas(15), codigo=codigo)
        with pytest.raises(HorarioOcupado):
            reservar(c, servicio=c.sin_sena, ahora=mas(60 * 8), codigo=codigo)


def test_la_idempotencia_tambien_vale_sin_sena(c):
    primera = reservar(c, servicio=c.sin_sena)
    segunda = reservar(c, servicio=c.sin_sena)
    assert segunda.reserva_id == primera.reserva_id and segunda.ya_existia
    assert reservas_guardadas() == 1


def test_despues_de_cancelar_o_vencer_se_puede_reservar_de_nuevo(c):
    cancelada = reservar(c)
    cancelar(cancelada.reserva_id, codigo=COD, ahora=mas(1))
    vencida = reservar(c, ahora=mas(2))
    nueva = reservar(c, ahora=mas(20))  # la anterior venció a los 17 minutos

    assert len({cancelada.reserva_id, vencida.reserva_id, nueva.reserva_id}) == 3
    assert not nueva.ya_existia
    assert [en_base(r.reserva_id).estado for r in (cancelada, vencida, nueva)] == ["cancelada", "vencida", "retenida"]


# --- Confirmar ---


def test_confirmar_una_retenida_vigente(c):
    r = reservar(c)
    confirmada = confirmar(r.reserva_id, ahora=mas(10))

    assert confirmada.estado == "confirmada" and confirmada.falta_pagar_sena is False
    assert en_base(r.reserva_id).estado == "confirmada"
    assert bloques(r.reserva_id) == 6
    # Un aviso de pago repetido no es un error ni cambia nada.
    assert confirmar(r.reserva_id, ahora=mas(11)).estado == "confirmada"
    assert bloques(r.reserva_id) == 6


def test_un_pago_tardio_con_el_horario_libre_confirma(c):
    r = reservar(c)
    assert confirmar(r.reserva_id, ahora=mas(30)).estado == "confirmada"
    assert bloques(r.reserva_id) == 6 and "09:00" not in libres(c, ahora=mas(30))


def test_un_pago_tardio_despues_de_vencer_retenidas_vuelve_a_ocupar(c):
    r = reservar(c)
    assert vencer_retenidas(ahora=mas(20)) == 1
    assert bloques(r.reserva_id) == 0

    assert confirmar(r.reserva_id, ahora=mas(30)).estado == "confirmada"
    assert bloques(r.reserva_id) == 6


def test_un_pago_tardio_con_el_horario_ya_tomado_no_confirma(c):
    r = reservar(c)
    otra = reservar(c, telefono=OTRO_TEL, ahora=mas(20))

    with pytest.raises(HorarioOcupado):
        confirmar(r.reserva_id, ahora=mas(30))
    assert en_base(r.reserva_id).estado == "vencida"
    assert en_base(otra.reserva_id).estado == "retenida" and bloques(otra.reserva_id) == 6


def test_confirmar_lee_la_reserva_de_nuevo_aunque_la_sesion_la_tuviera_vieja(c, monkeypatch):
    """Si la reserva quedó cargada en la sesión de antes de que otra la venciera, confirmar no la da por vigente."""
    de_ana = reservar(c)
    vieja = en_base(de_ana.reserva_id)  # «retenida», leída antes de vencer
    reservar(c, telefono=OTRO_TEL, ahora=mas(16))  # otra persona toma el horario: la de Ana pasa a vencida
    sesion_vieja = reservas.sesion()
    sesion_vieja.add(vieja)  # la sesión que va a usar confirmar ya tiene la reserva con los datos viejos
    monkeypatch.setattr(reservas, "sesion", lambda: sesion_vieja)

    with pytest.raises(HorarioOcupado):
        confirmar(de_ana.reserva_id, ahora=mas(10))  # con su reloj, todavía no venció
    assert en_base(de_ana.reserva_id).estado == "vencida" and bloques(de_ana.reserva_id) == 0


def test_confirmar_una_reserva_que_no_existe(c):
    with pytest.raises(NoExiste):
        confirmar("0" * 32, ahora=AHORA)


# --- Cancelar ---


def test_cancelar_una_confirmada_libera_el_horario(c):
    r = reservar(c, servicio=c.sin_sena)
    cancelada = cancelar(r.reserva_id, codigo=COD, ahora=mas(5))

    assert cancelada.estado == "cancelada"
    assert en_base(r.reserva_id).estado == "cancelada"
    assert bloques() == 0
    assert "09:00" in libres(c, ahora=mas(5))
    assert reservar(c, telefono=OTRO_TEL, ahora=mas(6)).estado == "retenida"


def test_cancelar_una_retenida_libera_el_horario(c):
    r = reservar(c)
    assert cancelar(r.reserva_id, codigo=COD, ahora=mas(1)).estado == "cancelada"
    assert bloques() == 0 and "09:00" in libres(c, ahora=mas(1))


def test_el_negocio_cancela_con_su_propia_funcion(c):
    r = reservar(c)
    with pytest.raises(TypeError):
        cancelar(r.reserva_id, ahora=mas(1))  # olvidarse el código no cancela nada
    with pytest.raises(DatoInvalido):
        cancelar(r.reserva_id, codigo=None, ahora=mas(1))  # y None no quiere decir «el negocio»
    assert cancelar_por_el_negocio(r.reserva_id, ahora=mas(1)).estado == "cancelada"


# --- Vencer ---


def test_una_retenida_vencida_no_ocupa_aunque_nadie_la_haya_vencido(c):
    r = reservar(c)

    assert "09:00" not in libres(c, ahora=mas(14))
    assert "09:00" in libres(c, ahora=mas(15))  # vence a las 20:15 en punto
    # Se muestra vencida aunque en la base siga retenida.
    assert ver_reserva(r.reserva_id, TEL, ahora=mas(15)).estado == "vencida"
    assert en_base(r.reserva_id).estado == "retenida"
    # Y otra persona la puede tomar: la vieja pasa a vencida en esa misma transacción.
    otra = reservar(c, telefono=OTRO_TEL, ahora=mas(16))
    assert otra.estado == "retenida"
    assert en_base(r.reserva_id).estado == "vencida" and bloques(r.reserva_id) == 0


def test_vencer_retenidas_suelta_solo_las_vencidas(c):
    vieja1 = reservar(c, "9:00")
    vieja2 = reservar(c, "9:30", telefono=OTRO_TEL)
    nueva = reservar(c, "10:00", ahora=mas(10))
    confirmada = reservar(c, "10:30", servicio=c.sin_sena)

    assert vencer_retenidas(ahora=mas(20)) == 2
    assert [en_base(r.reserva_id).estado for r in (vieja1, vieja2, nueva, confirmada)] == \
        ["vencida", "vencida", "retenida", "confirmada"]
    assert [bloques(r.reserva_id) for r in (vieja1, vieja2, nueva, confirmada)] == [0, 0, 6, 6]
    assert vencer_retenidas(ahora=mas(20)) == 0


# --- Transiciones inválidas ---


def test_no_se_cancela_una_vencida(c):
    r = reservar(c)
    with pytest.raises(TransicionInvalida, match="venció"):
        cancelar(r.reserva_id, codigo=COD, ahora=mas(20))  # vencida por la hora
    vencer_retenidas(ahora=mas(20))
    with pytest.raises(TransicionInvalida, match="venció"):
        cancelar(r.reserva_id, codigo=COD, ahora=mas(20))  # vencida en la base


def test_cancelar_dos_veces_no_es_un_error(c):
    """Un reintento (por ejemplo, si se cortó la respuesta) recibe la reserva cancelada y un aviso, no un error."""
    r = reservar(c)
    primera = cancelar(r.reserva_id, codigo=COD, ahora=mas(1))
    segunda = cancelar(r.reserva_id, codigo=COD, ahora=mas(2))
    assert (primera.estado, segunda.estado) == ("cancelada", "cancelada")
    assert primera.avisos == [] and segunda.avisos == ["Esa reserva ya estaba cancelada: no cambió nada."]
    assert en_base(r.reserva_id).estado == "cancelada" and bloques() == 0
    with pytest.raises(NoExiste):
        cancelar(r.reserva_id, codigo=OTRO_COD, ahora=mas(3))  # el código se sigue pidiendo


def test_no_se_cancela_un_turno_que_ya_empezo(c):
    r = reservar(c, servicio=c.sin_sena)
    with pytest.raises(TransicionInvalida, match="ya empezó"):
        cancelar(r.reserva_id, codigo=COD, ahora=bsas(LUNES, "9:00"))
    assert en_base(r.reserva_id).estado == "confirmada" and bloques(r.reserva_id) == 6


@pytest.mark.parametrize("estado", ["asistio", "ausente"])
def test_un_turno_que_ya_paso_no_se_cancela_ni_se_confirma(c, estado):
    r = reservar(c, servicio=c.sin_sena)
    poner_estado(r.reserva_id, estado)
    with pytest.raises(TransicionInvalida):
        cancelar(r.reserva_id, codigo=COD, ahora=mas(1))
    with pytest.raises(TransicionInvalida):
        confirmar(r.reserva_id, ahora=mas(1))
    assert en_base(r.reserva_id).estado == estado


def test_una_cancelada_no_se_confirma(c):
    r = reservar(c)
    cancelar(r.reserva_id, codigo=COD, ahora=mas(1))
    with pytest.raises(TransicionInvalida, match="cancelada"):
        confirmar(r.reserva_id, ahora=mas(2))
    assert en_base(r.reserva_id).estado == "cancelada" and bloques() == 0


# --- Teléfono que no coincide ---


def test_con_otro_telefono_o_codigo_la_reserva_no_existe(c):
    r = reservar(c)
    with pytest.raises(NoExiste) as no_existe:
        ver_reserva("f" * 32, TEL, ahora=mas(1))
    with pytest.raises(NoExiste) as no_existe_con_codigo:
        cancelar("f" * 32, codigo=COD, ahora=mas(1))

    for intento, igual_a in ((lambda: ver_reserva(r.reserva_id, OTRO_TEL, ahora=mas(1)), no_existe),
                             (lambda: ver_reserva("../../etc", TEL, ahora=mas(1)), no_existe),
                             (lambda: cancelar(r.reserva_id, codigo=OTRO_COD, ahora=mas(1)), no_existe_con_codigo),
                             (lambda: ver_reserva(r.reserva_id, codigo=OTRO_COD, ahora=mas(1)), no_existe_con_codigo),
                             (lambda: cancelar("", codigo=COD, ahora=mas(1)), no_existe_con_codigo)):
        with pytest.raises(NoExiste) as error:
            intento()
        assert str(error.value) == str(igual_a.value)  # el mismo texto: no confirma que la reserva exista
    assert en_base(r.reserva_id).estado == "retenida" and bloques(r.reserva_id) == 6


def test_con_5_telefonos_equivocados_la_reserva_se_cierra_un_dia(c, monkeypatch):
    reloj = [0.0]
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos(reloj=lambda: reloj[0]))
    r = reservar(c)
    for n in range(5):
        reloj[0] += 3600  # uno por hora: la ventana es de 24 horas, no de una
        with pytest.raises(NoExiste):
            ver_reserva(r.reserva_id, f"11 5555-{9000 + n}", ahora=mas(1))
    # Ahora tampoco con el teléfono correcto, y con el mismo texto de siempre.
    with pytest.raises(NoExiste, match="No encontramos una reserva con ese número y ese teléfono."):
        ver_reserva(r.reserva_id, TEL, ahora=mas(1))
    # Con el código, la dueña ve igual (test_accesos.py lo mira entero).
    assert ver_reserva(r.reserva_id, codigo=COD, ahora=mas(1)).reserva_id == r.reserva_id
    reloj[0] = 3600 + 24 * 3600 + 1  # el primero de los 5 cumplió 24 horas
    assert ver_reserva(r.reserva_id, TEL, ahora=mas(2)).reserva_id == r.reserva_id


def test_equivocarse_en_reservas_propias_no_le_devuelve_intentos_a_una_ajena(c, monkeypatch):
    """4 teléfonos equivocados para una reserva ajena, uno en cada reserva propia hasta pasar el tope de claves del
    contador, y otros 4 para la ajena: son 8 en menos de una hora, y el correcto ya no la abre."""
    reloj = [0.0]
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos(reloj=lambda: reloj[0], tope_claves=3))
    ajena = reservar(c, "9:00")
    propias = [reservar(c, hora, telefono=f"11 4444-000{n}", nombre="Quien Ataca", codigo=None)
               for n, hora in enumerate(("9:30", "10:00", "10:30"))]

    def equivocado(reserva_id, n):
        reloj[0] += 60
        with pytest.raises(NoExiste):
            ver_reserva(reserva_id, f"11 5555-{9000 + n}", ahora=mas(1))

    for n in range(4):
        equivocado(ajena.reserva_id, n)
    for n, propia in enumerate(propias):
        equivocado(propia.reserva_id, 100 + n)
    for n in range(4, 8):
        equivocado(ajena.reserva_id, n)
    assert reloj[0] < 3600
    with pytest.raises(NoExiste):
        ver_reserva(ajena.reserva_id, TEL, ahora=mas(2))
    assert ver_reserva(ajena.reserva_id, codigo=COD, ahora=mas(2)).reserva_id == ajena.reserva_id  # la dueña entra


def test_reservar_no_sirve_para_adivinar_el_telefono(c, monkeypatch):
    """Con el nombre y el horario de una reserva ajena, probar teléfonos en reservar tampoco pasa de 5 por día: el
    correcto daría la misma reserva, con su código."""
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c)
    for n in range(5):
        with pytest.raises(HorarioOcupado):
            reservar(c, telefono=f"11 5555-{9000 + n}", ahora=mas(1), codigo=None)
    with pytest.raises(HorarioOcupado):  # el correcto, sin el código, ya no devuelve la reserva
        reservar(c, ahora=mas(2), codigo=None)
    with pytest.raises(NoExiste):  # y ver con el teléfono queda cerrado igual que con 5 equivocados en ver
        ver_reserva(r.reserva_id, TEL, ahora=mas(2))


def test_los_telefonos_equivocados_no_le_traban_el_reintento_a_la_duena(c, monkeypatch):
    """Día 4: quien repite su pedido con el código que ya es de esa reserva (la web reintenta con el mismo) recibe su
    reserva aunque alguien haya gastado los 5 teléfonos equivocados con su nombre y su horario, y sigue viéndola y
    pudiendo cancelarla con el código."""
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c)
    for n in range(5):
        with pytest.raises(HorarioOcupado):
            reservar(c, telefono=f"11 5555-{9000 + n}", ahora=mas(1), codigo=None)
    otra = reservar(c, ahora=mas(2))  # la dueña, con su teléfono y su código
    assert (otra.reserva_id, otra.ya_existia) == (r.reserva_id, True)
    assert ver_reserva(r.reserva_id, codigo=COD, ahora=mas(2)).reserva_id == r.reserva_id
    # Con el código de otra persona (aunque tenga el teléfono correcto) no pasa: sigue el límite.
    with pytest.raises(HorarioOcupado):
        reservar(c, ahora=mas(2), codigo=OTRO_COD)
    assert cancelar(r.reserva_id, codigo=COD, ahora=mas(3)).estado == "cancelada"


def test_otro_nombre_en_el_mismo_horario_no_cuenta_como_intento(c, monkeypatch):
    """Dos personas que eligen el mismo horario es lo normal: solo cuenta quien repite el nombre de la reserva."""
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c)
    for n in range(6):
        with pytest.raises(HorarioOcupado):
            reservar(c, telefono=f"11 5555-{9000 + n}", nombre=f"Otra Persona {chr(65 + n)}", ahora=mas(1),
                     codigo=OTRO_COD)
    assert reservar(c, ahora=mas(2)).reserva_id == r.reserva_id
    assert ver_reserva(r.reserva_id, TEL, ahora=mas(2)).reserva_id == r.reserva_id


def test_un_nombre_equivocado_con_el_telefono_correcto_cuenta_como_intento(c, monkeypatch):
    """Quien sabe el teléfono de una reserva ajena y prueba nombres en reservar no puede probar sin límite: como con los
    teléfonos equivocados, a los 5 se cierra el camino del teléfono de esa reserva. (Reserva hecha sin código, como por
    un agente: ahí el pedido repetido por nombre y teléfono es lo único que hay.)"""
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c, codigo=None)
    for nombre in ("Ana P", "Ana María Pérez", "Anabel Pérez", "Ana Peres", "Anita Pérez"):
        with pytest.raises(HorarioOcupado):
            reservar(c, nombre=nombre, ahora=mas(1), codigo=None)
    with pytest.raises(HorarioOcupado):  # el nombre correcto ya no devuelve la reserva
        reservar(c, ahora=mas(2), codigo=None)
    with pytest.raises(NoExiste):  # y ver con el teléfono queda cerrado igual que con 5 teléfonos equivocados
        ver_reserva(r.reserva_id, TEL, ahora=mas(2))
    assert en_base(r.reserva_id).estado == "retenida"  # la reserva sigue en pie


def test_menos_de_5_nombres_equivocados_no_le_traban_el_reintento_a_quien_reservo(c, monkeypatch):
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c, codigo=None)
    for nombre in ("Ana P", "Ana María Pérez", "Anabel Pérez", "Ana Peres"):
        with pytest.raises(HorarioOcupado):
            reservar(c, nombre=nombre, ahora=mas(1), codigo=None)
    otra = reservar(c, nombre="ana perez", ahora=mas(2), codigo=None)
    assert (otra.reserva_id, otra.ya_existia) == (r.reserva_id, True)


def test_ver_reserva_con_el_telefono_correcto(c):
    r = reservar(c)
    vista = ver_reserva(r.reserva_id, "011 15 5555-0001", ahora=mas(1))
    assert vista.model_dump(exclude={"ya_existia"}) == r.model_dump(exclude={"ya_existia"})
    assert vista.ya_existia is False


# --- Límite de 3 retenidas por teléfono ---


def test_un_telefono_tiene_hasta_3_retenidas_vivas(c):
    for hora in ("9:00", "9:30", "10:00"):
        reservar(c, hora)
    with pytest.raises(LimiteDeRetenidas, match="3"):
        reservar(c, "10:30")
    assert reservas_guardadas() == 3

    # Las que no esperan seña no cuentan, y repetir una que ya existe tampoco es una nueva.
    assert reservar(c, "10:30", servicio=c.sin_sena).estado == "confirmada"
    assert reservar(c, "9:00").ya_existia
    # Otro teléfono tiene sus propias 3.
    assert reservar(c, "11:00", telefono=OTRO_TEL).estado == "retenida"


def test_el_limite_libera_lugar_al_cancelar_al_confirmar_y_al_vencer(c):
    primera, segunda, _ = (reservar(c, hora, ahora=mas(i)) for i, hora in enumerate(("9:00", "9:30", "10:00")))
    cancelar(primera.reserva_id, codigo=COD, ahora=mas(3))
    assert reservar(c, "10:30", ahora=mas(3)).estado == "retenida"
    confirmar(segunda.reserva_id, ahora=mas(4))
    assert reservar(c, "11:00", ahora=mas(4)).estado == "retenida"
    with pytest.raises(LimiteDeRetenidas):
        reservar(c, "11:30", ahora=mas(5))
    # A los 17 minutos venció la de las 10:00 (retenida en el minuto 2): hay lugar otra vez.
    assert reservar(c, "11:30", ahora=mas(17)).estado == "retenida"


def test_el_limite_cuenta_las_retenidas_de_todos_los_negocios(c):
    with sesion() as s:
        otro = A.negocio(s, "Estética de prueba")
        luis = A.recurso(s, otro, "Luis", horario=((LUN, "9:00", "12:00"),))
        sv = A.servicio(s, otro, "Limpieza facial", 60, sena=3000)
        s.commit()
    for hora in ("9:00", "10:00"):
        retener(armar_horario_id(sv.id, luis.id, bsas(LUNES, hora)), "Ana Pérez", TEL, canal="chatgpt", ahora=AHORA)
    reservar(c, "9:00")
    with pytest.raises(LimiteDeRetenidas):
        reservar(c, "9:30")


def test_las_retenidas_del_demo_no_gastan_el_cupo_de_los_negocios_reales_ni_al_reves(c):
    """Cualquiera puede hacer reservas de prueba en el negocio de demostración con el teléfono de otra persona (el
    teléfono no se verifica y ahí la seña es simulada): esas no le sacan a la dueña del teléfono su cupo de retenidas
    en los negocios reales. El demo tiene su propio tope de 3."""
    with sesion() as s:
        demo = A.negocio(s, "Consultorio Demo de prueba", demo=True)
        dra = A.recurso(s, demo, "Dra. Demo", horario=((LUN, "9:00", "12:00"),))
        prueba = A.servicio(s, demo, "Consulta de prueba", 30, sena=5000)
        s.commit()

    def en_el_demo(hora, nombre="Cualquiera"):
        return retener(armar_horario_id(prueba.id, dra.id, bsas(LUNES, hora)), nombre, TEL, canal="web", ahora=AHORA)

    for hora in ("9:00", "9:30", "10:00"):
        assert en_el_demo(hora).estado == "retenida"
    with pytest.raises(LimiteDeRetenidas):  # el demo sigue teniendo su tope de 3
        en_el_demo("10:30")

    # La dueña del teléfono reserva con seña en un negocio real: tiene sus 3 enteras.
    for hora in ("9:00", "9:30", "10:00"):
        assert reservar(c, hora).estado == "retenida"
    with pytest.raises(LimiteDeRetenidas):
        reservar(c, "10:30")
    assert reservas_guardadas() == 6


def test_el_error_del_tope_de_retenidas_no_manda_solo_a_cancelar(c):
    """Quien no hizo esas reservas no las puede cancelar (cancelar pide el código): el texto dice que se liberan solas."""
    for hora in ("9:00", "9:30", "10:00"):
        reservar(c, hora)
    with pytest.raises(LimiteDeRetenidas) as error:
        reservar(c, "10:30")
    assert str(error.value) == (
        "Ese teléfono ya tiene 3 reservas esperando el pago de la seña. Las que no se pagan se liberan solas en 15 "
        "minutos como mucho: esperá y probá de nuevo. Si las hiciste vos, también podés pagar o cancelar alguna.")


# --- Tope de 5 turnos sin seña por delante, por teléfono y nombre, en cada negocio ---

SEIS_HORAS = ("9:00", "9:30", "10:00", "10:30", "11:00", "11:30")
TOPE_SIN_SENA = ("Ya hay 5 turnos por delante a ese nombre y ese teléfono en este negocio. Para sacar otro, cancelá "
                 "alguno o comunicate con el negocio.")


def sin_sena(c, hora, **cambios):
    return reservar(c, hora, servicio=c.sin_sena, **cambios)


def test_un_telefono_tiene_hasta_5_turnos_sin_sena_por_delante_en_un_negocio(c):
    """Sin seña la reserva queda confirmada y no vence sola: sin un tope, un teléfono llenaba la agenda entera."""
    for hora in SEIS_HORAS[:5]:
        assert sin_sena(c, hora).estado == "confirmada"
    with pytest.raises(LimiteSinSena) as error:
        sin_sena(c, "11:30")
    assert str(error.value) == TOPE_SIN_SENA
    assert reservas_guardadas() == 5 and "11:30" in libres(c, servicio=c.sin_sena)  # no se reservó ni ocupó nada

    # El pedido repetido sigue devolviendo la reserva que ya existe: la idempotencia corre antes que el tope.
    assert sin_sena(c, "9:00").ya_existia
    # Otro teléfono tiene su propio tope.
    assert sin_sena(c, "11:30", telefono=OTRO_TEL, nombre="Beto Gómez").estado == "confirmada"


@pytest.fixture()
def kine(base):
    """Un negocio real con un solo servicio, sin seña, y 12 horarios: lunes y martes de 9 a 12."""
    with sesion() as s:
        neg = A.negocio(s, "Kinesiología de prueba", rubro="kinesiologia", zona="La Plata")
        lic = A.recurso(s, neg, "Lic. Uno", horario=(((LUN, MAR), "9:00", "12:00"),))
        sesion_kine = A.servicio(s, neg, "Sesión", 30, precio=10000)
        s.commit()
    return SimpleNamespace(negocio=neg, lic=lic, sesion=sesion_kine)


def en_kine(kine, dia, hora, nombre, telefono=TEL):
    return retener(armar_horario_id(kine.sesion.id, kine.lic.id, bsas(dia, hora)), nombre, telefono, canal="web",
                   ahora=AHORA)


def cuantas_entran(kine, dia, nombre, telefono):
    """Reserva los seis horarios del día y devuelve cuántas entraron antes del tope."""
    entraron = 0
    for hora in SEIS_HORAS:
        try:
            en_kine(kine, dia, hora, nombre, telefono)
        except LimiteSinSena:
            break
        entraron += 1
    return entraron


def test_el_tope_sin_sena_no_cuenta_los_turnos_que_ese_telefono_tiene_a_otro_nombre(kine, monkeypatch):
    """El teléfono no se verifica. Si el tope contara todos los turnos del teléfono, quien solo sabe el número de otra
    persona se enteraría de cuántos turnos tiene ella en ese negocio: 5 menos los que le dejan sacar."""
    # Son 15 reservas sin seña en un rato en el mismo negocio: acá se mira el tope por teléfono, no el del negocio.
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_HORA", "100")
    for hora in SEIS_HORAS[:2]:
        en_kine(kine, LUNES, hora, "Vera Gómez")
    # Con otro nombre y el teléfono de Vera entran las mismas que con un teléfono que no tiene ningún turno.
    assert cuantas_entran(kine, MARTES, "Otro Nombre", TEL) == 5
    with sesion() as s:  # se sueltan los horarios del martes para repetir la cuenta con otro teléfono
        del_martes = s.scalars(select(Reserva.id).where(Reserva.cliente_nombre == "Otro Nombre")).all()
    for reserva_id in del_martes:
        cancelar_por_el_negocio(reserva_id, ahora=AHORA)
    assert cuantas_entran(kine, MARTES, "Otro Nombre", OTRO_TEL) == 5
    # Y a Vera esas reservas no le gastaron su cupo: le quedan las 3 que le faltaban.
    assert cuantas_entran(kine, LUNES, "Vera Gómez", TEL) == 3 + 2  # las 2 primeras vuelven como ya_existia


def test_con_el_cupo_lleno_de_otra_persona_quien_pide_con_otro_nombre_no_recibe_el_tope(kine):
    for hora in SEIS_HORAS[:5]:
        en_kine(kine, LUNES, hora, "Vera Gómez")
    with pytest.raises(LimiteSinSena):
        en_kine(kine, LUNES, "11:30", "Vera Gómez")
    assert en_kine(kine, LUNES, "11:30", "Otro Nombre").estado == "confirmada"


def test_el_tope_sin_sena_compara_el_nombre_sin_tildes_ni_mayusculas(kine):
    """«Vera Gómez» y «vera gomez» son la misma persona, como en el pedido repetido."""
    for hora, nombre in zip(SEIS_HORAS[:5], ("Vera Gómez", "vera gomez", "VERA GÓMEZ", "Vera  Gomez", "Vera Gómez")):
        assert en_kine(kine, LUNES, hora, nombre).estado == "confirmada"
    for nombre in ("vera gomez", "Vera Gómez"):
        with pytest.raises(LimiteSinSena) as error:
            en_kine(kine, LUNES, "11:30", nombre)
        assert str(error.value) == TOPE_SIN_SENA
    assert reservas_guardadas() == 5


def test_el_tope_sin_sena_libera_lugar_al_cancelar(c):
    primera = sin_sena(c, "9:00")
    for hora in SEIS_HORAS[1:5]:
        sin_sena(c, hora)
    with pytest.raises(LimiteSinSena):
        sin_sena(c, "11:30")
    cancelar(primera.reserva_id, codigo=COD, ahora=mas(1))
    assert sin_sena(c, "11:30", ahora=mas(1)).estado == "confirmada"


def test_el_tope_sin_sena_es_por_negocio(c):
    with sesion() as s:
        otro = A.negocio(s, "Peluquería de prueba", rubro="peluqueria")
        sofia = A.recurso(s, otro, "Sofía", horario=((LUN, "9:00", "12:00"),))
        corte = A.servicio(s, otro, "Corte", 30, precio=10000)
        s.commit()

    def en_el_otro(hora):
        return retener(armar_horario_id(corte.id, sofia.id, bsas(LUNES, hora)), "Ana Pérez", TEL, canal="web",
                       ahora=AHORA)

    for hora in SEIS_HORAS[:5]:
        sin_sena(c, hora)
    # Con el cupo lleno en un negocio, en otro tiene sus 5 enteras.
    for hora in SEIS_HORAS[:5]:
        assert en_el_otro(hora).estado == "confirmada"
    with pytest.raises(LimiteSinSena):
        en_el_otro("11:30")
    with pytest.raises(LimiteSinSena):
        sin_sena(c, "11:30")


def test_un_turno_que_ya_paso_no_cuenta_para_el_tope_sin_sena(c):
    for hora in SEIS_HORAS[:5]:
        sin_sena(c, hora)
    with pytest.raises(LimiteSinSena):
        sin_sena(c, "11:30")
    # El lunes a las 9:10 el turno de las 9:00 ya empezó: quedan 4 por delante.
    assert sin_sena(c, "11:30", ahora=bsas(LUNES, "9:10")).estado == "confirmada"


def test_el_tope_sin_sena_no_frena_las_reservas_con_sena_ni_cuenta_las_retenidas(c):
    for hora in SEIS_HORAS[:3]:
        assert reservar(c, hora).estado == "retenida"  # con seña: esperan el pago, no son turnos confirmados
    for hora in SEIS_HORAS[3:]:
        assert sin_sena(c, hora, telefono=OTRO_TEL, nombre="Beto Gómez").estado == "confirmada"
    assert reservas_guardadas() == 6


def test_con_5_turnos_por_delante_todavia_se_reserva_con_sena(c):
    for hora in SEIS_HORAS[:5]:
        sin_sena(c, hora)
    assert reservar(c, "11:30").estado == "retenida"  # el tope de retenidas es otro y va aparte


# --- La base ocupada ---


def _error_de_sqlite(texto, codigo):
    error = sqlite3.OperationalError(texto)
    error.sqlite_errorcode, error.sqlite_errorname = codigo, "SQLITE_BUSY" if codigo == 5 else "SQLITE_ERROR"
    return OperationalError("SELECT …", {}, error)


def test_si_la_base_esta_trabada_se_pide_probar_de_nuevo(c, monkeypatch):
    def trabada(*_, **__):
        raise _error_de_sqlite("database is locked", 5)

    monkeypatch.setattr(reservas, "horarios_libres", trabada)
    with pytest.raises(BaseOcupada, match="probá de nuevo"):
        reservar(c)
    assert reservas_guardadas() == 0


def test_un_error_de_la_base_que_no_es_de_espera_no_se_disfraza_de_ocupada(c, monkeypatch):
    def rota(*_, **__):
        raise _error_de_sqlite("no such table: res_reglas", 1)

    monkeypatch.setattr(reservas, "horarios_libres", rota)
    with pytest.raises(ErrorInterno, match="error nuestro"):
        reservar(c)


class _ErrorDePostgres(Exception):
    def __init__(self, sqlstate):
        super().__init__(f"error {sqlstate}")
        self.sqlstate = sqlstate


@pytest.mark.parametrize("sqlstate, conexion_cortada, esperado", [
    ("57P01", True, BaseOcupada),  # el servidor cortó la conexión (reinicio, mantenimiento, failover)
    ("57P01", False, BaseOcupada),
    ("57P02", False, BaseOcupada),
    ("57P03", False, BaseOcupada),  # la base está arrancando
    ("08006", False, BaseOcupada),
    ("42P01", True, BaseOcupada),  # con la conexión perdida, reintentar es lo que corresponde
    ("42P01", False, ErrorInterno),  # una tabla que no existe es un error nuestro
])
def test_si_postgres_corta_la_conexion_se_pide_probar_de_nuevo(c, monkeypatch, sqlstate, conexion_cortada, esperado):
    def falla(*_, **__):
        raise OperationalError("SELECT …", {}, _ErrorDePostgres(sqlstate), connection_invalidated=conexion_cortada)

    monkeypatch.setattr(reservas, "horarios_libres", falla)
    with pytest.raises(esperado):
        reservar(c)
    assert reservas_guardadas() == 0


def test_si_no_se_puede_conectar_queda_en_el_log_sin_el_texto_del_error(c, monkeypatch, caplog):
    """Sin código puede ser también una clave mal puesta: se pide reintentar, pero queda en el log para verlo."""
    def falla(*_, **__):
        raise OperationalError(None, None, _ErrorDePostgres(None))  # sin consulta: falló al conectar

    monkeypatch.setattr(reservas, "horarios_libres", falla)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(BaseOcupada):
            reservar(c)
    assert "no se pudo conectar" in caplog.text and "error None" not in caplog.text


def test_un_error_de_postgres_sin_codigo_en_una_consulta_es_nuestro(c, monkeypatch):
    """libpq también rechaza sin código una consulta mal armada (más de 65.535 parámetros): reintentar no la arregla."""
    def falla(*_, **__):
        raise OperationalError("INSERT INTO res_bloques …", {}, _ErrorDePostgres(None))

    monkeypatch.setattr(reservas, "horarios_libres", falla)
    with pytest.raises(ErrorInterno):
        reservar(c)


def test_un_error_de_sqlite_sin_codigo_sigue_siendo_nuestro(c, monkeypatch):
    def falla(*_, **__):
        raise OperationalError("SELECT …", {}, sqlite3.OperationalError("no such table: res_reservas"))

    monkeypatch.setattr(reservas, "horarios_libres", falla)
    with pytest.raises(ErrorInterno):
        reservar(c)


def test_las_consultas_con_el_pool_lleno_piden_probar_de_nuevo():
    from sqlalchemy.exc import TimeoutError as PoolLleno

    with pytest.raises(BaseOcupada, match="probá de nuevo"):
        with reservas.errores_de_la_base():
            raise PoolLleno("QueuePool limit of size 5 overflow 10 reached")


def test_los_datos_del_cliente_no_terminan_en_el_log_ni_en_el_error(c, monkeypatch, caplog):
    """Un error de la base trae en su texto los parámetros (nombre, teléfono, email). No sale de acá."""
    def falla(s, reserva, **_):
        s.add(reserva)
        s.flush()
        raise IntegrityError("INSERT INTO res_reservas …", {"cliente_nombre": reserva.cliente_nombre,
                                                           "cliente_telefono": reserva.cliente_telefono},
                             sqlite3.IntegrityError("CHECK constraint failed: ck_res_reservas_rango"))

    monkeypatch.setattr(reservas, "ocupar_bloques", falla)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ErrorInterno) as error:
            reservar(c, nombre="Juana Víctima", email="juana@ejemplo.com")
    for dato in ("Juana", "5491155550001", "juana@"):
        assert dato not in str(error.value) and dato not in caplog.text
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert "IntegrityError" in caplog.text


# --- Concurrencia (con Postgres: RESERVAS_TESTS_DB=postgresql://…/algo_prueba) ---


def _a_la_vez(intentos):
    """Larga todas las funciones juntas y devuelve, de cada una, lo que devolvió o el nombre del error que levantó."""
    largada = threading.Barrier(len(intentos))

    def correr(intento):
        largada.wait(timeout=30)
        try:
            return intento()
        except (HorarioOcupado, LimiteDeRetenidas) as error:
            return type(error).__name__

    with ThreadPoolExecutor(max_workers=len(intentos)) as hilos:
        return [f.result(timeout=120) for f in [hilos.submit(correr, i) for i in intentos]]


def test_20_hilos_quieren_el_mismo_horario_gana_exactamente_uno(c):
    telefonos = [f"11 5555-{n:04d}" for n in range(100, 120)]
    salidas = _a_la_vez([lambda t=t: reservar(c, telefono=t, codigo=accesos.nuevo()) for t in telefonos])

    ganadoras = [r for r in salidas if not isinstance(r, str)]
    assert len(ganadoras) == 1
    assert salidas.count("HorarioOcupado") == 19
    assert reservas_guardadas() == 1 and bloques(ganadoras[0].reserva_id) == 6


def test_10_hilos_del_mismo_telefono_dejan_una_sola_reserva(c):
    salidas = _a_la_vez([lambda: reservar(c)] * 10)

    assert all(not isinstance(r, str) for r in salidas), salidas
    assert len({r.reserva_id for r in salidas}) == 1
    assert sorted(r.ya_existia for r in salidas) == [False] + [True] * 9
    assert reservas_guardadas() == 1 and bloques() == 6


def test_6_hilos_del_mismo_telefono_en_horarios_distintos_retienen_exactamente_3(c):
    horas = ("9:00", "9:30", "10:00", "10:30", "11:00", "11:30")
    salidas = _a_la_vez([lambda h=h: reservar(c, h) for h in horas])

    assert sum(not isinstance(r, str) for r in salidas) == 3
    assert salidas.count("LimiteDeRetenidas") == 3
    assert reservas_guardadas() == 3 and bloques() == 18
