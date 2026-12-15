"""ocupar_bloques: nunca dos reservas en el mismo horario del mismo recurso (decide el UNIQUE de res_bloques)."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import column, event, func, insert, select, table
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from app import db
from app.db import sesion
from app.reservas import reservas
from app.reservas.modelos import Bloque, EventoMP, Negocio, Pago, Reserva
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

        # Y cuando sí se pisa a una (la de Luis), las otras dos vencidas siguen como estaban.
        A.reservar(s, sv, luis, bsas(LUNES, "9:30"), ahora=AHORA + timedelta(hours=1))
        s.expire_all()
        assert [s.get(Reserva, vieja.id).estado for vieja in viejas] == ["retenida", "retenida", "vencida"]
        assert [len(_bloques(s, vieja.id)) for vieja in viejas] == [6, 6, 0]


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


def test_si_la_base_falla_con_otra_cosa_tambien_se_deshace_todo(monkeypatch):
    """Un error de la base que no es «ya existe» sale tal cual y no deja nada a medias, aunque quien llama guarde igual."""
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15)).id
        otra_tabla = table("res_no_existe", column("reserva_id"), column("recurso_id"), column("inicio"))
        monkeypatch.setattr(reservas, "insert", lambda _bloques: insert(otra_tabla))  # falla al guardar los bloques

        with pytest.raises(DBAPIError) as error:
            ocupar_bloques(s, A.reserva(sv, ana, bsas(LUNES, "9:00")), ahora=AHORA + timedelta(hours=1))
        assert not isinstance(error.value, IntegrityError)
        s.commit()
    with sesion() as s:
        # Ni quedó la reserva nueva sin bloques, ni la vencida perdió los suyos.
        assert s.scalars(select(Reserva.id)).all() == [vieja]
        assert s.get(Reserva, vieja).estado == "retenida" and len(_bloques(s, vieja)) == 6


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


def test_dos_avisos_del_mismo_pago_a_la_vez_no_se_traban():
    """Mercado Pago avisa más de una vez. Un aviso ya guardó el pago de la reserva y todavía no terminó; llega otro.

    Es el caso entero de lo que mira el test de arriba. En Postgres, guardar el pago deja tomada la clave de la
    reserva: con un bloqueo más fuerte en ocupar_bloques(), el segundo aviso esperaría al primero con el estado ya
    cambiado, el primero lo esperaría a él para cambiarlo, y la base cortaría uno con un error. SQLite escribe de a
    uno: el segundo espera su turno y pasa siempre.
    """
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        vieja = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        tarde = AHORA + timedelta(hours=1)

        def otro_aviso():
            with sesion() as s2:
                la_misma = s2.get(Reserva, vieja.id)
                la_misma.estado = "confirmada"
                ocupar_bloques(s2, la_misma, ahora=tarde)
                s2.commit()
                return "confirmó"

        s.add(Pago(reserva_id=vieja.id, negocio_id=vieja.negocio_id, monto=5000, estado="aprobado", mp_payment_id="mp-1"))
        s.flush()  # el primer aviso ya guardó el pago, todavía sin commit
        with ThreadPoolExecutor(max_workers=1) as hilo:
            otro = hilo.submit(otro_aviso)
            time.sleep(0.5)  # el otro ya llegó: en Postgres ya terminó; en SQLite espera su turno para escribir
            vieja.estado = "confirmada"
            ocupar_bloques(s, vieja, ahora=tarde)
            s.commit()
            assert otro.result(timeout=30) == "confirmó"
        s.expire_all()
        assert s.get(Reserva, vieja.id).estado == "confirmada"
        assert len(_bloques(s)) == 6 and _bloques(s) == _bloques(s, vieja.id)
        assert s.scalar(select(func.count()).select_from(Pago)) == 1


def test_las_vencidas_que_se_pisan_se_toman_en_orden_de_id():
    """Quien pisa dos retenidas vencidas las toma en orden de id: si la primera está tomada, espera sin tener la otra.

    En Postgres, dos reservas que pisan a las mismas dos y las toman en órdenes distintos se quedan esperándose y la
    base corta una con un error. Acá otra transacción tiene tomada la de id más chico: la reserva nueva tiene que
    quedarse esperando esa, sin haber tomado todavía la otra. SQLite no bloquea por fila: nadie espera y pasa siempre.
    """
    chico, grande = "a" * 12, "b" * 12

    def tomar(reserva_id, **como):
        return select(Reserva.id).where(Reserva.id == reserva_id).with_for_update(key_share=True, **como)

    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        largo = A.servicio(s, s.get(Negocio, sv.negocio_id), "Largo", duracion=60)
        # La de id más grande se guarda primero y va más temprano: sin el orden por id, sería la primera en tomarse.
        for reserva_id, hora in ((grande, "9:00"), (chico, "9:30")):
            vieja = A.reserva(sv, ana, bsas(LUNES, hora), estado="retenida", vence=AHORA + timedelta(minutes=15))
            vieja.id = reserva_id
            ocupar_bloques(s, vieja, ahora=AHORA)
            s.commit()

        with ThreadPoolExecutor(max_workers=1) as hilo, sesion() as otra:
            otra.scalar(tomar(chico))  # alguien tiene tomada la de id más chico
            nueva = hilo.submit(_intento(largo, ana, "9:00", ahora=AHORA + timedelta(hours=1)))
            time.sleep(0.5)  # la nueva ya llegó y está esperando
            with sesion() as tercera:
                assert tercera.scalar(tomar(grande, nowait=True)) == grande  # la otra sigue sin tomar
            otra.rollback()
            assert nueva.result(timeout=30) == "reservó"
        s.expire_all()
        assert [s.get(Reserva, reserva_id).estado for reserva_id in (chico, grande)] == ["vencida", "vencida"]
        assert len(_bloques(s)) == 12 and _bloques(s, chico) == [] and _bloques(s, grande) == []


def test_si_una_vencida_se_confirma_justo_antes_de_pisarla_no_se_pisa():
    """Entre mirar qué retenidas vencieron y pasarlas a «vencida», a una le llega el pago y se confirma: no se pisa.

    El test mete esa confirmación justo antes del UPDATE. Con SQLite entra (no bloquea por fila) y lo que la cuida es
    que el UPDATE vuelve a mirar el estado. En Postgres la fila ya está tomada: nadie la confirma en el medio.
    """
    with sesion() as s:
        sv, (ana,) = _consultorio(s)
        # A la primera la pisó la segunda, y después venció también la segunda. Ahora llega el pago de la primera.
        primera = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), ahora=AHORA - timedelta(hours=2),
                             estado="retenida", vence=AHORA - timedelta(hours=1))
        segunda = A.reservar(s, sv, ana, bsas(LUNES, "9:00"), estado="retenida", vence=AHORA + timedelta(minutes=15))
        en_el_medio = []

        def confirmar_la_segunda(_conexion, _cursor, sentencia, *_):
            if sentencia.startswith("UPDATE res_reservas") and not en_el_medio:
                en_el_medio.append("no la dejaron")
                with sesion() as otra:
                    try:
                        otra.scalar(select(Reserva.id).where(Reserva.id == segunda.id).with_for_update(nowait=True))
                    except OperationalError:
                        return
                    otra.get(Reserva, segunda.id).estado = "confirmada"
                    otra.commit()
                    en_el_medio[0] = "se confirmó"

        event.listen(db._engine, "before_cursor_execute", confirmar_la_segunda)
        try:
            ocupar_bloques(s, primera, ahora=AHORA + timedelta(hours=1))
            s.commit()
            ocupo = True
        except HorarioOcupado:
            ocupo = False
        finally:
            event.remove(db._engine, "before_cursor_execute", confirmar_la_segunda)
        s.expire_all()
        estado, suyos = s.get(Reserva, segunda.id).estado, len(_bloques(s, segunda.id))
        if en_el_medio == ["se confirmó"]:
            assert (ocupo, estado, suyos) == (False, "confirmada", 6)
        else:
            assert (ocupo, estado, suyos) == (True, "vencida", 0) and en_el_medio == ["no la dejaron"]
