"""ocupar_bloques: nunca dos reservas en el mismo horario del mismo recurso (decide el UNIQUE de res_bloques)."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db import sesion
from app.reservas.modelos import Bloque, EventoMP, Negocio, Reserva
from app.reservas.reservas import HorarioOcupado, _es_choque_de_bloques, ocupar_bloques

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, bsas

pytestmark = pytest.mark.usefixtures("base")


def _consultorio(s, duracion=30, buffer=0, recursos=("Dra. Ana",)):
    neg = A.negocio(s)
    recs = [A.recurso(s, neg, nombre, horario=[(LUN, "9:00", "12:00")]) for nombre in recursos]
    sv = A.servicio(s, neg, duracion=duracion, buffer=buffer)
    s.commit()
    return sv, recs


def _bloques(s, reserva_id=None) -> list[datetime]:
    consulta = select(Bloque.inicio).order_by(Bloque.inicio)
    if reserva_id:
        consulta = consulta.where(Bloque.reserva_id == reserva_id)
    return list(s.scalars(consulta))


def test_ocupa_bloques_de_5_minutos_incluido_el_buffer():
    with sesion() as s:
        sv, (ana,) = _consultorio(s, duracion=30, buffer=10)
        r = A.reserva(sv, ana, bsas(LUNES, "9:00"))
        cuantos = ocupar_bloques(s, r, ahora=AHORA)
        s.commit()

        # 30 de turno + 10 de buffer = 8 bloques, de 9:00 a 9:35 (hora de Buenos Aires), guardados en UTC.
        assert cuantos == 8
        esperados = [datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc) + timedelta(minutes=5 * n) for n in range(8)]
        assert _bloques(s, r.id) == esperados
        assert all(b.utcoffset() == timedelta(0) for b in _bloques(s))
        guardada = s.get(Reserva, r.id)
        assert guardada.inicio == bsas(LUNES, "9:00") and guardada.fin == bsas(LUNES, "9:30")


def test_dos_reservas_al_mismo_horario_la_segunda_falla():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        primera = A.reservar(s, sv, ana, bsas(LUNES, "9:00"))

        segunda = A.reserva(sv, ana, bsas(LUNES, "9:00"))
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, segunda, ahora=AHORA)
        s.commit()  # aunque quien llama guarde después, de la segunda no queda nada

        assert s.scalars(select(Reserva.id)).all() == [primera.id]
        assert s.scalar(select(func.count()).select_from(Bloque)) == 6
        assert set(s.scalars(select(Bloque.reserva_id))) == {primera.id}


def test_reservas_que_se_pisan_en_parte_tambien_fallan():
    with sesion() as s:
        sv, (ana,) = _consultorio(s, duracion=45)
        A.reservar(s, sv, ana, bsas(LUNES, "9:30"))  # de 9:30 a 10:15

        for hora in ("9:00", "9:45", "10:00", "10:10"):
            with pytest.raises(HorarioOcupado):
                ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, hora)), ahora=AHORA)
        assert s.scalar(select(func.count()).select_from(Bloque)) == 9  # no quedó ningún bloque a medias

        # Pegada antes o después, entra.
        A.reservar(s, sv, ana, bsas(LUNES, "8:45"))
        A.reservar(s, sv, ana, bsas(LUNES, "10:15"))
        assert s.scalar(select(func.count()).select_from(Reserva)) == 3


def test_el_buffer_tambien_reserva_lugar():
    with sesion() as s:
        sv, (ana,) = _consultorio(s, duracion=30, buffer=15)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))  # turno hasta 9:30, buffer hasta 9:45

        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:30")), ahora=AHORA)
        A.reservar(s, sv, ana, bsas(LUNES, "9:45"))


def test_el_mismo_horario_con_otro_recurso_no_choca():
    with sesion() as s:
        sv, (ana, luis) = _consultorio(s, recursos=("Dra. Ana", "Dr. Luis"))
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        A.reservar(s, sv, luis, bsas(LUNES, "9:00"))
        assert s.scalar(select(func.count()).select_from(Bloque)) == 12


def test_la_misma_hora_escrita_en_otra_zona_choca():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        en_utc = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)  # las 9:00 de Buenos Aires
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, A.reserva(sv, ana, en_utc), ahora=AHORA)


def test_horas_sin_zona_o_fuera_de_los_5_minutos_no_se_aceptan():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        with pytest.raises(ValueError):
            ocupar_bloques(s, A.reserva(sv, ana, datetime(2026, 12, 14, 9, 0)), ahora=AHORA)
        s.rollback()
        with pytest.raises(ValueError):  # la hora actual también lleva zona
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=datetime(2026, 12, 13, 20, 0))
        s.rollback()
        for corrida in (timedelta(minutes=3), timedelta(seconds=1), timedelta(microseconds=1)):
            with pytest.raises(ValueError):
                ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00") + corrida), ahora=AHORA)
            s.rollback()
        assert s.scalar(select(func.count()).select_from(Bloque)) == 0
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0


def test_un_turno_dura_un_multiplo_de_5_minutos_y_mas_que_cero():
    """Con 32 minutos entrarían 6 bloques y los 2 minutos de más quedarían sin cuidar: otra reserva podría pisarlos."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        for minutos in (32, 0):
            rara = A.reserva(sv, ana, bsas(LUNES, "9:00"))
            rara.fin = rara.inicio + timedelta(minutes=minutos)
            with pytest.raises(ValueError):
                ocupar_bloques(s, rara, ahora=AHORA)
            s.rollback()
        assert s.scalar(select(func.count()).select_from(Bloque)) == 0
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0


def test_una_retenida_vencida_se_puede_pisar():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))

        # Mientras no venció, no se puede.
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=AHORA + timedelta(minutes=14))
        assert s.get(Reserva, vieja.id).estado == "retenida"

        # Vencida: la nueva entra, la vieja queda «vencida» y sin bloques.
        nueva = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), ahora=AHORA + timedelta(minutes=15))
        assert vieja.estado == "vencida"  # el objeto que ya estaba cargado en la sesión también se entera
        s.expire_all()
        assert s.get(Reserva, vieja.id).estado == "vencida"
        assert _bloques(s, vieja.id) == []
        assert len(_bloques(s, nueva.id)) == 6


def test_una_vencida_que_se_pisa_en_parte_libera_todos_sus_bloques():
    with sesion() as s:
        sv, (ana,) = _consultorio(s, duracion=60)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        despues = AHORA + timedelta(hours=1)

        A.reservar(s, sv, ana, bsas(LUNES, "9:30"), ahora=despues)  # pisa solo la segunda mitad
        s.expire_all()
        assert s.get(Reserva, vieja.id).estado == "vencida" and _bloques(s, vieja.id) == []
        # Lo que quedó libre (9:00 a 9:30) se puede volver a ocupar.
        corto = A.servicio(s, s.get(Negocio, sv.negocio_id), "Control", duracion=30)
        A.reservar(s, corto, ana, bsas(LUNES, "9:00"), ahora=despues)


def test_una_vencida_que_se_pisa_en_un_solo_bloque_tambien_se_libera():
    with sesion() as s:
        sv, (ana,) = _consultorio(s, duracion=30, buffer=5)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))

        # La nueva arranca 9:30: de la vieja pisa solo el último bloque (su buffer, de 9:30 a 9:35).
        A.reservar(s, sv, ana, bsas(LUNES, "9:30"), ahora=AHORA + timedelta(hours=1))
        s.expire_all()
        assert s.get(Reserva, vieja.id).estado == "vencida" and _bloques(s, vieja.id) == []


def test_las_vencidas_que_no_se_pisan_no_se_tocan():
    """Ni las pegadas (terminan justo cuando empieza la nueva, o empiezan justo cuando termina) ni las de otro recurso."""
    with sesion() as s:
        sv, (ana, luis) = _consultorio(s, recursos=("Dra. Ana", "Dr. Luis"))
        vence = AHORA + timedelta(minutes=15)
        viejas = [A.reservar(s, sv, rec, bsas(LUNES, hora), estado="retenida", vence=vence)
                  for rec, hora in ((ana, "9:00"), (ana, "10:00"), (luis, "9:30"))]

        A.reservar(s, sv, ana, bsas(LUNES, "9:30"), ahora=AHORA + timedelta(hours=1))  # justo entre las dos de Ana
        s.expire_all()
        for vieja in viejas:
            assert s.get(Reserva, vieja.id).estado == "retenida" and len(_bloques(s, vieja.id)) == 6


def test_confirmadas_y_retenidas_vigentes_no_se_pisan_aunque_tengan_vence_viejo():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        # Una confirmada conserva el «vence» de cuando estaba retenida: no por eso se libera.
        confirmada = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="confirmada", vence=AHORA - timedelta(days=1))
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=AHORA)
        assert s.get(Reserva, confirmada.id).estado == "confirmada"
        assert len(_bloques(s, confirmada.id)) == 6


def test_si_choca_no_se_pierde_lo_que_ya_estaba_guardado_ni_se_vence_nada():
    """Si la reserva nueva pisa una vencida y además una confirmada, falla y la vencida queda como estaba."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vencida = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        A.reservar(s, sv, ana, bsas(LUNES, "9:30"))
        largo = A.servicio(s, s.get(Negocio, sv.negocio_id), "Blanqueamiento", duracion=60)
        s.commit()

        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, A.reserva(largo, ana, bsas(LUNES, "9:00")), ahora=AHORA + timedelta(hours=1))
        s.commit()
        s.expire_all()
        assert s.get(Reserva, vencida.id).estado == "retenida"
        assert len(_bloques(s, vencida.id)) == 6
        assert s.scalar(select(func.count()).select_from(Reserva)) == 2


def test_si_ocupa_y_quien_llama_deshace_no_queda_nada():
    """ocupar_bloques no guarda por su cuenta: si quien llama deshace, no queda ni la reserva ni un bloque."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=AHORA)
        s.rollback()
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0
        assert s.scalar(select(func.count()).select_from(Bloque)) == 0


def test_si_choca_se_deshace_tambien_lo_que_quien_llama_escribio_antes():
    """HorarioOcupado = la transacción entera ya no está.

    Lo que no se puede perder (el aviso de Mercado Pago) se guarda con su propio commit ANTES de intentar ocupar.
    """
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        s.add(EventoMP(evento_id="aviso-1", tipo="payment"))
        s.flush()
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=AHORA)
        s.commit()
    with sesion() as s:
        assert s.scalars(select(EventoMP.evento_id)).all() == []


def test_si_choca_nunca_queda_una_reserva_viva_sin_bloques():
    """Aunque quien llama la haya agregado o confirmado antes, y aunque guarde después del error."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        vencida = A.reserva(sv, ana, bsas(LUNES, "9:00"), estado="vencida")
        s.add(vencida)
        s.commit()

        nueva = A.reserva(sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        s.add(nueva)  # agregada antes de llamar
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, nueva, ahora=AHORA)
        s.commit()

        vencida = s.get(Reserva, vencida.id)
        vencida.estado = "confirmada"  # como en un pago tardío: confirmada antes de saber si hay lugar
        with pytest.raises(HorarioOcupado):
            ocupar_bloques(s, vencida, ahora=AHORA)
        s.commit()
    with sesion() as s:
        con_bloques = set(s.scalars(select(Bloque.reserva_id)))
        vivas = s.scalars(select(Reserva.id).where(Reserva.estado.in_(["retenida", "confirmada"]))).all()
        assert set(vivas) == con_bloques and len(vivas) == 1


def test_una_vencida_puede_volver_a_ocupar_su_horario_si_sigue_libre():
    """Lo que va a necesitar el pago tardío: la misma reserva, ya vencida y sin bloques, vuelve a tomar su lugar."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reserva(sv, ana, bsas(LUNES, "9:00"), estado="vencida")
        s.add(vieja)
        s.commit()

        vieja.estado = "confirmada"
        assert ocupar_bloques(s, vieja, ahora=AHORA) == 6
        s.commit()
        assert s.get(Reserva, vieja.id).estado == "confirmada"
        assert len(_bloques(s, vieja.id)) == 6


def test_un_pago_tardio_no_choca_con_los_bloques_de_su_propia_reserva():
    """El pago tardío más común: la retenida venció, nadie tomó el horario y sus bloques siguen ahí."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        tarde = AHORA + timedelta(minutes=40)

        vieja.estado = "confirmada"
        assert ocupar_bloques(s, vieja, ahora=tarde) == 6
        s.commit()
        s.expire_all()
        assert s.get(Reserva, vieja.id).estado == "confirmada"
        assert len(_bloques(s)) == 6 and _bloques(s) == _bloques(s, vieja.id)  # los mismos 6: ni uno de más
        with pytest.raises(HorarioOcupado):  # y el horario sigue siendo suyo
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=tarde)


def test_volver_a_ocupar_no_vence_a_la_propia_reserva():
    """Si se venciera a sí misma quedaría «vencida» y con bloques: taparía el horario para siempre."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))

        assert ocupar_bloques(s, vieja, ahora=AHORA + timedelta(hours=1)) == 6
        s.commit()
        s.expire_all()
        assert (s.get(Reserva, vieja.id).estado, len(_bloques(s, vieja.id))) == ("retenida", 6)


def test_un_error_que_no_es_de_horario_no_se_disfraza_de_horario_ocupado():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        primera = A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        repetida = A.reserva(sv, ana, bsas(LUNES, "10:00"))
        repetida.id = primera.id  # choca la clave de res_reservas, no el horario
        s.expunge(primera)
        with pytest.raises(IntegrityError):
            ocupar_bloques(s, repetida, ahora=AHORA)
        # Y una retenida sin vencimiento la frena la base, no pasa por «horario ocupado».
        with pytest.raises(IntegrityError):
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "11:00"), estado="retenida"), ahora=AHORA)
        assert s.scalar(select(func.count()).select_from(Reserva)) == 1


def test_de_los_errores_de_res_bloques_solo_el_unique_es_horario_ocupado():
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        r = A.reservar(s, sv, ana, bsas(LUNES, "9:00"))
        errores = []
        for hora in ("10:01", "9:00"):  # un bloque que no cae en un múltiplo de 5, y uno que ya está tomado
            s.add(Bloque(reserva_id=r.id, recurso_id=ana.id, inicio=bsas(LUNES, hora)))
            with pytest.raises(IntegrityError) as error:
                s.flush()
            errores.append(error.value)
            s.rollback()
    assert [_es_choque_de_bloques(error) for error in errores] == [False, True]


def _carrera(intentos):
    """Corre las funciones a la vez (largan juntas) y devuelve lo que devolvió cada una. Si una explota, explota el test."""
    largada = threading.Barrier(len(intentos))

    def correr(intento):
        largada.wait(timeout=10)
        return intento()

    with ThreadPoolExecutor(max_workers=len(intentos)) as hilos:
        futuros = [hilos.submit(correr, intento) for intento in intentos]
        return [f.result(timeout=30) for f in futuros]


def _intento(sv, rec, hora, ahora=AHORA):
    def intentar():
        with sesion() as s:
            try:
                ocupar_bloques(s, A.reserva(sv, rec, bsas(LUNES, hora)), ahora=ahora)
                s.commit()
                return "reservó"
            except HorarioOcupado:
                return "ocupado"
    return intentar


def test_dos_a_la_vez_gana_una_sola():
    """Varios hilos quieren el mismo horario al mismo tiempo: entra uno solo, pase lo que pase."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
    salidas = _carrera([_intento(sv, ana, "9:00")] * 6)

    assert sorted(salidas) == ["ocupado"] * 5 + ["reservó"]
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 1
        assert s.scalar(select(func.count()).select_from(Bloque)) == 6


def test_solapadas_a_la_vez_nunca_se_pisan():
    """Seis turnos de 45 minutos que arrancan cada 15, todos a la vez: entran solo los que no se pisan."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s, duracion=45)
    salidas = _carrera([_intento(sv, ana, hora) for hora in ("9:00", "9:15", "9:30", "9:45", "10:00", "10:15")])

    assert set(salidas) <= {"reservó", "ocupado"}
    with sesion() as s:
        guardadas = s.scalars(select(Reserva).order_by(Reserva.inicio)).all()
        assert len(guardadas) == salidas.count("reservó") >= 1
        for una, otra in zip(guardadas, guardadas[1:]):
            assert una.fin <= otra.inicio
        assert s.scalar(select(func.count()).select_from(Bloque)) == 9 * len(guardadas)


def test_un_pago_tardio_y_otra_persona_a_la_vez_no_se_traban():
    """Mientras la reserva vencida vuelve a tomar su lugar, otra persona quiere ese horario: espera y le toca «ocupado».

    Con SQLite pasa siempre (escribe de a uno). En Postgres es lo que cuida el orden «primero la fila de la reserva,
    después los bloques»: sin eso las dos transacciones se quedan esperándose y la base corta una con un error.
    """
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        tarde = AHORA + timedelta(hours=1)

        ocupar_bloques(s, vieja, ahora=tarde)  # el pago tardío, todavía sin guardar
        with ThreadPoolExecutor(max_workers=1) as hilo:
            otra = hilo.submit(_intento(sv, ana, "9:00", ahora=tarde))
            time.sleep(0.5)  # la otra ya llegó y está esperando
            vieja.estado = "confirmada"  # confirmada después de ocupar: el orden que las podía trabar
            s.commit()
            assert otra.result(timeout=30) == "ocupado"
        s.expire_all()
        assert s.get(Reserva, vieja.id).estado == "confirmada"
        assert len(_bloques(s)) == 6 and _bloques(s) == _bloques(s, vieja.id)


def test_volver_a_ocupar_no_frena_a_quien_guarda_algo_de_esa_reserva():
    """Mientras una reserva vuelve a tomar sus bloques, otra transacción puede apuntarle (guardar su pago) sin esperar.

    En Postgres, guardar una fila que apunta a una reserva pide sobre ella el bloqueo más liviano que hay (KEY SHARE).
    El que toma ocupar_bloques() es el de cualquier UPDATE y lo deja pasar; con uno más fuerte, acá saltaría un error
    en vez de quedarse esperando (NOWAIT). SQLite no bloquea por fila: pasa siempre.
    """
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        ocupar_bloques(s, vieja, ahora=AHORA + timedelta(hours=1))  # el pago tardío, todavía sin guardar
        with sesion() as otra:
            como_un_pago = select(Reserva.id).where(Reserva.id == vieja.id).with_for_update(
                read=True, key_share=True, nowait=True)
            assert otra.scalar(como_un_pago) == vieja.id
