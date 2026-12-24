"""El adaptador de Google Calendar (agendas/google.py), contra un Google simulado (google_falso.py): qué horarios ofrece,
qué anota y qué no manda nunca. El contrato común a toda agenda está en test_puerta_de_agendas.py, que también lo corre
contra Google.

Ningún test sale a internet: sin el fixture «google», hablarle a Google hace fallar el test (conftest.py).
"""

import json
import logging
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.db import sesion
from app.reservas import cifrado, disponibilidad
from app.reservas.agendas import base, fuentes, google, google_api
from app.reservas.agendas.base import Conexion, HorarioTomado, QuePaso, TurnoDelPuente, Vinculo
from app.reservas.modelos import Negocio, Reserva, Servicio

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, bsas
from .google_falso import CONFIG, NOTAS_AJENAS, PRINCIPAL, TITULO_AJENO, dar_permiso

OTRO = "consultorio@group.calendar.google.com"
MIN = timedelta(minutes=1)
ANA = ("Anita Pérez", "+5491155550001", "anita.perez@example.com")


@pytest.fixture()
def c(google, monkeypatch):
    """Un consultorio con dos profesionales (lunes de 9 a 10) y «Consulta» de 30 minutos con seña, conectado a Google con
    un solo calendario para todos. El reloj, quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas")
        dra = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "10:00"),))
        dr = A.recurso(s, neg, "Dr. Luis", horario=((LUN, "9:00", "10:00"),))
        consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        s.commit()
        c = SimpleNamespace(id=neg.id, dra=dra.id, dr=dr.id, consulta=consulta.id, falso=google)
    c.agenda = fuentes.la("google")
    c.datos = dar_permiso(google)
    c.propio = c.datos["calendario"]
    c.conexion = Conexion(c.id, c.datos, (Vinculo(c.consulta, None, PRINCIPAL),))
    google.pedidos.clear()
    return c


def libres(c, conexion=None, desde=LUNES, hasta=LUNES) -> set:
    with sesion() as s:
        negocio, servicio = s.get(Negocio, c.id), s.get(Servicio, c.consulta)
    return {(h.recurso_id, h.inicio) for h in c.agenda.horarios_libres(negocio, servicio, desde, hasta,
                                                                      conexion=conexion or c.conexion, ahora=AHORA)}


def turno(c, hora="9:00", recurso=None, dia=LUNES, quien=ANA) -> TurnoDelPuente:
    """Una reserva retenida, con los datos de la persona en la base (que no tienen que salir de ahí)."""
    with sesion() as s:
        r = Reserva(negocio_id=c.id, servicio_id=c.consulta, recurso_id=recurso or c.dra, inicio=bsas(dia, hora),
                    fin=bsas(dia, hora) + 30 * MIN, buffer_minutos=0, estado="retenida", vence=AHORA + 15 * MIN,
                    sena=5000, cliente_nombre=quien[0], cliente_telefono=quien[1], cliente_email=quien[2])
        s.add(r)
        s.commit()
        return TurnoDelPuente.de(r)


def las_9(c, recurso=None):
    return (recurso or c.dra, bsas(LUNES, "9:00"))


def y_media(c, recurso=None):
    return (recurso or c.dra, bsas(LUNES, "9:30"))


# --- Qué se ofrece ---


def test_se_ofrece_lo_del_puente_menos_lo_ocupado_en_google(c):
    assert libres(c) == {las_9(c), y_media(c), las_9(c, c.dr), y_media(c, c.dr)}
    c.falso.ocupar(bsas(LUNES, "9:00"))
    assert libres(c) == {y_media(c), y_media(c, c.dr)}  # un solo calendario para todos: ocupa a los dos
    # Google dice que de 8 a 9 y de 10 a 20 no hay nada anotado, pero el negocio atiende de 9 a 10: nunca agrega.
    assert all(bsas(LUNES, "9:00") <= inicio < bsas(LUNES, "10:00") for _, inicio in libres(c))


def test_un_evento_que_termina_justo_cuando_empieza_el_turno_no_lo_ocupa(c):
    c.falso.ocupar(bsas(LUNES, "8:30"), 30)
    c.falso.ocupar(bsas(LUNES, "10:00"), 30)
    assert libres(c) == {las_9(c), y_media(c), las_9(c, c.dr), y_media(c, c.dr)}
    c.falso.ocupar(bsas(LUNES, "9:15"), 30)
    assert libres(c) == set()  # pisa un pedazo de los dos turnos


def test_un_evento_de_todo_el_dia_ocupa_el_dia_entero_salvo_que_este_marcado_disponible(c):
    c.falso.todo_el_dia(LUNES, libre=True)  # un cumpleaños: Google lo crea como «disponible»
    assert len(libres(c)) == 4
    c.falso.todo_el_dia(LUNES)  # «No atiendo»
    assert libres(c) == set()
    assert len(libres(c, desde=LUNES + timedelta(days=7), hasta=LUNES + timedelta(days=7))) == 4  # el lunes que sigue, no


def test_un_evento_de_todo_el_dia_se_cuenta_en_la_zona_del_calendario(c):
    """El «todo el día» de un calendario de Madrid termina a las 20 de Buenos Aires del día anterior al que parece."""
    c.falso.calendarios[PRINCIPAL].timeZone = "Europe/Madrid"
    c.falso.todo_el_dia(LUNES + timedelta(days=1))  # el martes de Madrid empieza el lunes a las 20 de acá
    assert len(libres(c)) == 4
    c.falso.todo_el_dia(LUNES)  # el lunes de Madrid va del domingo a las 20 al lunes a las 20 de acá
    assert libres(c) == set()


def test_un_evento_cargado_en_otra_zona_horaria_ocupa_a_su_hora_de_aca(c):
    """Las 7 de la mañana de Nueva York, en diciembre, son las 9 de Buenos Aires."""
    c.falso.ocupar(datetime.fromisoformat("2026-12-14T07:00:00-05:00"))
    assert libres(c) == {y_media(c), y_media(c, c.dr)}


def test_un_evento_que_se_repite_ocupa_cada_vez_y_sigue_el_cambio_de_hora_de_su_zona(c):
    """Todos los lunes a las 8 de Nueva York desde octubre: con su horario de verano eran las 9 de acá; en diciembre, las
    10. Y otro, todos los lunes a las 9:30 de acá, que ocupa este lunes y el que viene."""
    c.falso.ocupar(datetime.fromisoformat("2026-10-05T08:00:00-04:00"), calendario=PRINCIPAL,
                   start={"dateTime": "2026-10-05T08:00:00-04:00", "timeZone": "America/New_York"},
                   end={"dateTime": "2026-10-05T08:30:00-04:00", "timeZone": "America/New_York"},
                   recurrence=["RRULE:FREQ=WEEKLY;COUNT=20"])
    assert len(libres(c)) == 4  # en diciembre cae a las 10: fuera del horario
    c.falso.ocupar(bsas(LUNES, "9:30"), recurrence=["RRULE:FREQ=WEEKLY;COUNT=3"])
    siguiente = LUNES + timedelta(days=7)
    assert libres(c) == {las_9(c), las_9(c, c.dr)}
    assert libres(c, desde=siguiente, hasta=siguiente) == {(c.dra, bsas(siguiente, "9:00")), (c.dr, bsas(siguiente, "9:00"))}


def test_las_horas_de_google_se_leen_con_z_o_con_diferencia_horaria():
    assert google_api.instante("2026-12-14T12:00:00Z") == google_api.instante("2026-12-14T09:00:00-03:00") \
        == datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    assert google_api.instante("2026-12-14T09:00:00") is None and google_api.instante(None) is None  # sin zona no vale
    assert google_api.z(bsas(LUNES, "9:00")) == "2026-12-14T12:00:00Z"


def test_con_un_calendario_por_profesional_cada_uno_mira_el_suyo(c):
    por_profesional = Conexion(c.id, c.datos, (Vinculo(c.consulta, c.dra, PRINCIPAL), Vinculo(c.consulta, c.dr, OTRO)))
    c.falso.ocupar(bsas(LUNES, "9:00"), calendario=OTRO)
    assert libres(c, por_profesional) == {las_9(c), y_media(c), y_media(c, c.dr)}


def test_un_profesional_sin_calendario_elegido_no_se_ofrece(c):
    solo_la_dra = Conexion(c.id, c.datos, (Vinculo(c.consulta, c.dra, PRINCIPAL),))
    assert libres(c, solo_la_dra) == {las_9(c), y_media(c)}
    with pytest.raises(base.ErrorDeLaAgenda):
        c.agenda.apartar(turno(c, recurso=c.dr), conexion=solo_la_dra)
    assert c.falso.eventos_propios() == []


def test_si_un_calendario_no_se_pudo_leer_no_hay_lista_a_medias(c):
    dos = Conexion(c.id, c.datos, (Vinculo(c.consulta, c.dra, PRINCIPAL), Vinculo(c.consulta, c.dr, OTRO)))
    c.falso.borrar_calendario(OTRO)  # el dueño lo borró
    with pytest.raises(base.SinPermiso):
        libres(c, dos)
    c.falso.fallar("freebusy", 500)
    with pytest.raises(base.ErrorDeLaAgenda):
        libres(c)
    c.falso.volver()
    c.falso.fallar("listar", "red")
    with pytest.raises(base.ErrorDeLaAgenda):
        libres(c)


def test_un_turno_del_calendario_propio_ocupa_solo_a_su_profesional_y_uno_a_mano_a_todos(c):
    c.agenda.apartar(turno(c), conexion=c.conexion)
    assert libres(c) == {y_media(c), las_9(c, c.dr), y_media(c, c.dr)}
    # El dueño anota algo a mano en «Turnos de Aparecé»: no dice de quién es, así que ocupa a los dos.
    c.falso.ocupar(bsas(LUNES, "9:30"), calendario=c.propio)
    assert libres(c) == {las_9(c, c.dr)}


def test_el_rato_libre_despues_del_turno_tambien_se_mira_en_google(c):
    with sesion() as s:
        s.get(Servicio, c.consulta).buffer_minutos = 15
        s.commit()
    c.falso.ocupar(bsas(LUNES, "9:35"), 10)  # cae en el rato libre del turno de las 9
    assert las_9(c) not in libres(c)


# --- Qué se anota ---


def test_apartar_crea_turno_esperando_sena_y_confirmar_lo_pasa_a_turno_con_el_servicio(c):
    t = turno(c)
    apartado = c.agenda.apartar(t, conexion=c.conexion)
    (evento,) = c.falso.eventos_propios()
    assert evento["summary"] == "Turno (esperando seña)" and evento["status"] == "tentative"
    assert evento["start"]["dateTime"] == "2026-12-14T12:00:00Z" and evento["end"]["dateTime"] == "2026-12-14T12:30:00Z"
    assert c.agenda.confirmar(apartado, t, conexion=c.conexion) == apartado
    (evento,) = c.falso.eventos_propios()
    assert evento["summary"] == "Turno: Consulta" and evento["status"] == "confirmed"
    assert evento["id"] == apartado == google.id_del_evento(t.reserva_id)
    c.agenda.liberar(apartado, conexion=c.conexion)
    assert c.falso.eventos_propios() == [] and len(c.falso.eventos_propios(con_borrados=True)) == 1


def test_en_el_evento_van_solo_el_servicio_y_el_numero_de_reserva(c):
    """Regla 3: nada de la persona sale hacia Google, ni en el evento ni en ningún pedido. Y de Google no se lee ningún
    título ni ninguna nota."""
    c.falso.ocupar(bsas(LUNES, "9:30"))  # un evento del dueño, con el nombre y el teléfono de su paciente
    t = turno(c)
    apartado = c.agenda.apartar(t, conexion=c.conexion)
    c.agenda.confirmar(apartado, t, conexion=c.conexion)
    libres(c)
    c.agenda.cambios_desde(None, conexion=c.conexion)
    (evento,) = c.falso.eventos_propios()
    assert set(evento) == {"id", "summary", "description", "start", "end", "status", "transparency", "reminders",
                           "extendedProperties"}
    assert evento["extendedProperties"] == {"private": {"reserva": t.reserva_id, "recurso": c.dra, "libre": "0",
                                                        "estado": "firme"}}
    assert t.reserva_id in evento["description"] and evento["reminders"] == {"useDefault": False}
    todo = json.dumps([[p.ruta, p.query, p.cuerpo] for p in c.falso.pedidos], ensure_ascii=False)
    for dato in (*ANA, "Anita", "Pérez", "5491155550001", "attendees", "anita", "example.com"):
        assert dato not in todo, dato
    # Sin invitados y sin que Google le escriba a nadie.
    assert all(p.query.get("sendUpdates") == "none" for p in c.falso.pedidos
               if p.operacion in ("insertar", "cambiar", "borrar"))
    # De un evento se piden solo estos campos: ni «summary» ni «description» ni «attendees».
    for p in c.falso.pedidos:
        if p.operacion in ("listar", "leer"):
            assert "summary" not in p.query["fields"] and "description" not in p.query["fields"], p.query
            assert c.propio in p.ruta  # y nunca se listan los eventos de un calendario del dueño
    assert TITULO_AJENO not in todo and NOTAS_AJENAS not in todo


def test_los_permisos_que_se_piden_son_los_tres_mas_chicos():
    assert google_api.ALCANCES == ("https://www.googleapis.com/auth/calendar.freebusy",
                                   "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
                                   "https://www.googleapis.com/auth/calendar.app.created")


def test_con_esos_permisos_google_no_deja_tocar_un_evento_del_dueno(c):
    """El Google simulado responde como el de verdad con calendar.app.created: fuera del calendario propio, 403."""
    del_dueno = c.falso.ocupar(bsas(LUNES, "9:00"))
    with google_api.Sesion(c.datos["refresh_token"]) as g:
        for intento in (lambda: g.eventos(PRINCIPAL), lambda: g.borrar(PRINCIPAL, del_dueno),
                        lambda: g.insertar(PRINCIPAL, {"id": "abcde"})):
            with pytest.raises(base.SinPermiso):
                intento()
    assert c.falso.calendarios[PRINCIPAL].eventos[del_dueno]["status"] == "confirmed"


def test_repetir_un_pedido_no_duplica_el_evento(c):
    t = turno(c)
    ids = {c.agenda.apartar(t, conexion=c.conexion) for _ in range(3)}
    ids |= {c.agenda.confirmar(next(iter(ids)), t, conexion=c.conexion) for _ in range(2)}
    ids |= {c.agenda.confirmar(None, t, conexion=c.conexion), c.agenda.apartar(t, conexion=c.conexion)}
    assert len(ids) == 1 and len(c.falso.eventos_propios(con_borrados=True)) == 1
    assert c.falso.eventos_propios()[0]["summary"] == "Turno: Consulta"  # apartar de nuevo no lo vuelve a «esperando»


def test_si_se_corta_la_respuesta_al_crear_el_reintento_encuentra_el_mismo_evento(c):
    t = turno(c)
    c.falso.cortadas.add("insertar")  # Google lo creó, pero la respuesta no llegó
    assert c.agenda.apartar(t, conexion=c.conexion) == google.id_del_evento(t.reserva_id)
    assert len(c.falso.eventos_propios(con_borrados=True)) == 1 and c.falso.cuantas("insertar") == 2


def test_un_turno_que_se_solto_y_se_vuelve_a_anotar_usa_otro_id_y_queda_uno_solo(c):
    """Venció la seña (se borra el evento) y después se pagó con el horario libre: Google no deja reusar el id."""
    t = turno(c)
    primero = c.agenda.apartar(t, conexion=c.conexion)
    c.agenda.liberar(primero, conexion=c.conexion)
    c.agenda.liberar(primero, conexion=c.conexion)  # dos veces no es un error
    segundo = c.agenda.confirmar(None, t, conexion=c.conexion)
    assert segundo != primero and segundo.startswith(primero)
    assert c.agenda.confirmar(segundo, t, conexion=c.conexion) == c.agenda.confirmar(None, t, conexion=c.conexion) == segundo
    assert [e["id"] for e in c.falso.eventos_propios()] == [segundo]


def test_si_se_corta_la_respuesta_con_un_id_que_no_es_el_fijo_no_quedan_dos_eventos(c):
    """Con el id fijo ya usado se crea con uno al azar. Si esa respuesta se corta no se reintenta (crearía otro): es un
    error, y la vuelta que sigue encuentra el evento por el número de reserva."""
    t = turno(c)
    c.agenda.liberar(c.agenda.apartar(t, conexion=c.conexion), conexion=c.conexion)
    c.falso.despues["leer"] = lambda: c.falso.cortadas.add("insertar")  # se corta el insert que viene después de leer
    with pytest.raises(google_api.ErrorGoogle):
        c.agenda.confirmar(None, t, conexion=c.conexion)
    (creado,) = c.falso.eventos_propios()
    assert c.agenda.confirmar(None, t, conexion=c.conexion) == creado["id"]
    assert [e["id"] for e in c.falso.eventos_propios()] == [creado["id"]]


def test_un_evento_de_afuera_encima_de_un_turno_apartado_gana_al_confirmar(c):
    t = turno(c)
    apartado = c.agenda.apartar(t, conexion=c.conexion)
    c.falso.ocupar(bsas(LUNES, "9:00"))  # el dueño anota a alguien por teléfono mientras se espera la seña
    with pytest.raises(HorarioTomado):
        c.agenda.confirmar(apartado, t, conexion=c.conexion)
    assert c.falso.eventos_propios()[0]["summary"] == "Turno (esperando seña)"  # no quedó firme; lo suelta flujo.py


def test_si_alguien_anota_algo_mientras_se_crea_el_evento_el_turno_no_queda(c):
    t = turno(c)
    c.falso.despues["insertar"] = lambda: c.falso.ocupar(bsas(LUNES, "9:00"))
    with pytest.raises(HorarioTomado):
        c.agenda.apartar(t, conexion=c.conexion)
    assert c.falso.eventos_propios() == []


def test_dos_turnos_distintos_al_mismo_horario_el_segundo_no_entra(c):
    c.agenda.apartar(turno(c), conexion=c.conexion)
    for intento in (c.agenda.apartar, lambda t, conexion: c.agenda.confirmar(None, t, conexion=conexion)):
        with pytest.raises(HorarioTomado):
            intento(turno(c, quien=("Bea Gómez", "+5491155550002", None)), conexion=c.conexion)
    assert len(c.falso.eventos_propios()) == 1
    c.agenda.apartar(turno(c, recurso=c.dr), conexion=c.conexion)  # con el otro profesional, sí
    assert len(c.falso.eventos_propios()) == 2


def test_si_el_dueno_corrio_un_turno_sin_confirmar_vuelve_a_su_hora(c):
    """Antes de la seña manda el puente: no se crea un segundo evento, se corrige el que hay."""
    t = turno(c)
    apartado = c.agenda.apartar(t, conexion=c.conexion)
    c.falso.mover(apartado, bsas(LUNES, "15:00"))
    assert c.agenda.confirmar(apartado, t, conexion=c.conexion) == apartado
    (evento,) = c.falso.eventos_propios()
    assert evento["start"]["dateTime"] == "2026-12-14T12:00:00Z" and evento["summary"] == "Turno: Consulta"


# --- Cuando Google falla ---


def test_si_google_avisa_que_se_paso_el_limite_se_prueba_una_vez_mas(c, monkeypatch):
    esperas = []
    monkeypatch.setattr(google_api, "_dormir", esperas.append)
    c.falso.fallar("freebusy", (403, "rateLimitExceeded"), veces=1)
    assert len(libres(c)) == 4 and esperas == [1.0]
    c.falso.fallar("freebusy", 429, veces=1)
    assert len(libres(c)) == 4


def test_si_el_limite_sigue_se_frena_y_no_se_le_pide_nada_mas_por_un_rato(c, monkeypatch):
    reloj = SimpleNamespace(ahora=1000.0)
    monkeypatch.setattr(google_api.time, "monotonic", lambda: reloj.ahora)
    c.falso.fallar("freebusy", (403, "userRateLimitExceeded"))
    with pytest.raises(base.ErrorDeLaAgenda) as error:
        libres(c)
    assert not isinstance(error.value, base.SinPermiso)  # es pasajero: no hay que reconectar nada
    c.falso.volver()
    pedidos = c.falso.cuantas()
    with pytest.raises(base.ErrorDeLaAgenda):
        libres(c)  # nunca se ofrece sin haber podido mirar
    with pytest.raises(base.ErrorDeLaAgenda):
        c.agenda.apartar(turno(c), conexion=c.conexion)
    assert c.falso.cuantas() == pedidos and c.falso.eventos_propios() == []
    reloj.ahora += google_api.SEGUNDOS_DE_FRENO + 1
    assert len(libres(c)) == 4


def test_si_el_permiso_fue_revocado_es_sin_permiso_y_no_se_ofrece_ni_se_anota_nada(c):
    c.falso.revocar_permiso()
    for intento in (lambda: libres(c), lambda: c.agenda.apartar(turno(c), conexion=c.conexion),
                    lambda: c.agenda.cambios_desde(None, conexion=c.conexion),
                    lambda: c.agenda.liberar("apxxxxx", conexion=c.conexion)):
        google_api.olvidar()
        with pytest.raises(base.SinPermiso):
            intento()
    assert c.falso.eventos_propios() == []


@pytest.mark.parametrize("motivo", ["accessNotConfigured", "SERVICE_DISABLED"])
def test_un_403_del_proyecto_de_aparece_no_es_un_permiso_perdido(c, motivo):
    """Si la API de Calendar quedó apagada en el proyecto de Aparecé, conectar de nuevo no arregla nada: es una falla de
    Google como cualquier otra, no «el dueño quitó el permiso»."""
    c.falso.fallar("todo", (403, motivo))
    for intento in (lambda: libres(c), lambda: c.agenda.cambios_desde(None, conexion=c.conexion)):
        with pytest.raises(google_api.ErrorGoogle) as error:
            intento()
        assert not isinstance(error.value, base.SinPermiso)


def test_si_vence_el_access_token_se_pide_otro_y_se_sigue(c):
    libres(c)
    c.falso.vencer_access()  # Google lo dio por vencido antes de lo que dijo
    assert len(libres(c)) == 4
    assert c.falso.cuantas("token") == 1  # uno nuevo, con el permiso guardado


def test_el_access_token_se_reusa_y_no_se_guarda_en_la_conexion(c):
    for _ in range(3):
        libres(c)
    assert c.falso.cuantas("token") == 0  # sirve el que vino al dar el permiso
    google_api.olvidar()  # otro proceso, o un reinicio: se pide uno con el permiso guardado, una vez
    for _ in range(3):
        libres(c)
    assert c.falso.cuantas("token") == 1
    assert set(c.datos) == {"refresh_token", "calendario", "de"}


def test_si_borraron_el_calendario_de_aparece_hay_que_conectar_de_nuevo(c):
    c.falso.borrar_calendario(c.propio)
    for intento in (lambda: libres(c), lambda: c.agenda.apartar(turno(c), conexion=c.conexion),
                    lambda: c.agenda.cambios_desde(None, conexion=c.conexion)):
        with pytest.raises(base.SinPermiso):
            intento()


def test_un_error_de_google_no_lleva_tokens_ni_el_cuerpo_de_la_respuesta(c, caplog):
    c.falso.fallar("freebusy", (400, "un motivo con espacios y cosas raras: " + c.datos["refresh_token"]))
    with caplog.at_level(logging.DEBUG), pytest.raises(base.ErrorDeLaAgenda) as error:
        libres(c)
    assert str(error.value) == "Google respondió 400"
    c.falso.volver()
    c.falso.revocar_permiso()
    google_api.olvidar()
    with caplog.at_level(logging.DEBUG), pytest.raises(base.SinPermiso) as error:
        libres(c)
    assert str(error.value) == "Google respondió 400 (invalid_grant)"
    for secreto in (*c.falso.emitidos, CONFIG["GOOGLE_RESERVAS_CLIENT_SECRET"]):
        assert secreto not in caplog.text and secreto not in repr(error.value) and secreto not in repr(c.conexion)


def test_si_google_no_contesta_se_prueba_una_vez_mas_y_despues_es_un_error(c):
    c.falso.fallar("freebusy", "red", veces=1)
    assert len(libres(c)) == 4
    c.falso.fallar("freebusy", 503, veces=1)
    assert len(libres(c)) == 4
    c.falso.fallar("freebusy", "red")
    with pytest.raises(base.ErrorDeLaAgenda):
        libres(c)


def test_una_operacion_entera_tiene_un_tope_de_tiempo(c, monkeypatch):
    """base.SEGUNDOS_MAXIMOS: aunque cada pedido conteste, si entre todos pasan el tope se corta."""
    reloj = SimpleNamespace(ahora=1000.0)
    monkeypatch.setattr(google_api.time, "monotonic", lambda: reloj.ahora)
    c.falso.despues["freebusy"] = lambda: setattr(reloj, "ahora", reloj.ahora + base.SEGUNDOS_MAXIMOS)
    with pytest.raises(base.ErrorDeLaAgenda):
        libres(c)


# --- Qué cambió ---


def test_los_cambios_del_calendario_propio_borrado_y_movido(c):
    una, otra = turno(c), turno(c, "9:30")
    id_una = c.agenda.confirmar(None, una, conexion=c.conexion)
    id_otra = c.agenda.confirmar(None, otra, conexion=c.conexion)
    todo = c.agenda.cambios_desde(None, conexion=c.conexion)
    assert todo.completo and {(t.id_externo, t.inicio, t.reserva_id) for t in todo.turnos} == {
        (id_una, una.inicio, una.reserva_id), (id_otra, otra.inicio, otra.reserva_id)}
    assert c.agenda.cambios_desde(todo.cursor, conexion=c.conexion) == base.Cambios((), todo.cursor)
    c.falso.borrar(id_una)  # el dueño lo borra desde Google
    c.falso.mover(id_otra, bsas(LUNES, "11:00"))
    cambios = c.agenda.cambios_desde(todo.cursor, conexion=c.conexion)
    assert not cambios.completo and {(t.id_externo, t.que_paso, t.inicio) for t in cambios.turnos} == {
        (id_una, QuePaso.BORRADO, None), (id_otra, QuePaso.MOVIDO, bsas(LUNES, "11:00"))}
    assert c.agenda.cambios_desde(cambios.cursor, conexion=c.conexion).turnos == ()


def test_lo_que_cambia_en_un_calendario_del_dueno_se_nota_sin_leer_ningun_evento(c):
    todo = c.agenda.cambios_desde(None, conexion=c.conexion)
    assert not c.agenda.cambios_desde(todo.cursor, conexion=c.conexion).otros
    c.falso.ocupar(bsas(LUNES, "9:00"))
    cambios = c.agenda.cambios_desde(todo.cursor, conexion=c.conexion)
    assert cambios.otros and cambios.turnos == () and not cambios.completo
    assert not c.agenda.cambios_desde(cambios.cursor, conexion=c.conexion).otros
    assert TITULO_AJENO not in repr(cambios)


def test_si_google_ya_no_acepta_el_cursor_hay_que_leer_todo(c):
    cursor = c.agenda.cambios_desde(None, conexion=c.conexion).cursor
    c.falso.sync_minimo = 10_000
    with pytest.raises(base.CursorVencido):
        c.agenda.cambios_desde(cursor, conexion=c.conexion)
    assert c.agenda.cambios_desde(None, conexion=c.conexion).completo


def test_leer_todo_trae_los_turnos_de_ahora_en_adelante_con_todas_sus_paginas(c, monkeypatch):
    for n in range(5):
        c.agenda.confirmar(None, turno(c, "9:00", dia=LUNES + timedelta(days=7 * n)), conexion=c.conexion)
    c.falso.ocupar(bsas(date(2026, 12, 7), "9:00"), calendario=c.propio)  # uno de la semana pasada: no entra
    original = google_api.Sesion.eventos
    monkeypatch.setattr(google_api.Sesion, "eventos", lambda self, cal, **q: original(self, cal, **q | {"maxResults": "2"}))
    todo = c.agenda.cambios_desde(None, conexion=c.conexion)
    assert len(todo.turnos) == 5 and todo.cursor and len(todo.cursor) < 100


# --- Los avisos ---


def aviso(c, canal="canal-1", estado="exists", negocio=None, ficha=None):
    return {"x-goog-channel-id": canal, "x-goog-resource-state": estado, "x-goog-resource-id": "recurso-1",
            "x-goog-channel-token": ficha if ficha is not None else google.ficha_del_canal(negocio or c.id, canal)}


def test_un_aviso_con_la_ficha_de_ese_canal_dice_de_que_negocio_es(c):
    assert c.agenda.leer_aviso(aviso(c), b"", query={}, ahora=AHORA) == base.AvisoDeAgenda(c.id)
    assert c.agenda.leer_aviso(aviso(c), b"", query={}, ahora=AHORA) == base.AvisoDeAgenda(c.id)  # repetido: lo mismo
    assert c.agenda.leer_aviso(aviso(c, estado="sync"), b"", query={}, ahora=AHORA) is None  # el primero de cada canal
    assert c.agenda.leer_aviso(aviso(c, estado="not_exists"), b"", query={}, ahora=AHORA) == base.AvisoDeAgenda(c.id)


@pytest.mark.parametrize("falso", [
    {"ficha": ""}, {"ficha": "cualquiera"}, {"ficha": "x" * 32 + "." + "A" * 43},
    {"canal": "otro-canal", "ficha": "de-canal-1"},  # la ficha de un canal no sirve para otro
    {"negocio": "otro", "ficha": "de-este"},  # ni la de un negocio para otro
    {"canal": ""},
])
def test_un_aviso_falso_no_pasa(c, falso):
    if falso.get("ficha") == "de-canal-1":
        falso["ficha"] = google.ficha_del_canal(c.id, "canal-1")
    if falso.get("ficha") == "de-este":
        falso = {"ficha": "otro" + google.ficha_del_canal(c.id, "canal-1")[len(c.id):]}
    with pytest.raises(base.FirmaInvalida):
        c.agenda.leer_aviso(aviso(c, **falso), b"", query={}, ahora=AHORA)


def test_un_aviso_firmado_con_otra_clave_no_pasa(c, monkeypatch):
    bueno = aviso(c)
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", "otra-clave-larga-de-prueba-para-cifrar-0123456789")
    with pytest.raises(base.FirmaInvalida):
        c.agenda.leer_aviso(bueno, b"", query={}, ahora=AHORA)
    assert cifrado.hay_clave()


# --- Apagado ---


@pytest.mark.parametrize("variable", sorted(set(CONFIG) - {"ADMIN_CLAVE"}))
def test_sin_una_variable_google_no_esta_disponible_y_no_se_le_pide_nada(c, variable, monkeypatch):
    monkeypatch.delenv(variable)
    assert not c.agenda.disponible() and fuentes.disponibles() == ["propia"]
    pedidos = c.falso.cuantas()
    with pytest.raises(base.FaltaConfigurar) as error:
        libres(c)
    assert variable in str(error.value) and CONFIG[variable] not in str(error.value)
    with pytest.raises(base.NoSoportado):
        c.agenda.leer_aviso(aviso(c) if variable != "RESERVAS_CLAVE_CIFRADO" else {}, b"", query={}, ahora=AHORA)
    assert c.falso.cuantas() == pedidos


@pytest.mark.parametrize("vuelta", ["http://reservas.aparece.test/api/reservas/agendas/google/oauth/vuelta",
                                    "https://reservas.aparece.test/otra/ruta", "cualquier cosa"])
def test_una_direccion_de_vuelta_que_no_sirve_cuenta_como_que_falta(c, vuelta, monkeypatch):
    monkeypatch.setenv("GOOGLE_RESERVAS_REDIRECT_URI", vuelta)
    assert not c.agenda.disponible()


def test_con_las_variables_google_esta_disponible(c):
    assert c.agenda.disponible() and fuentes.disponibles() == ["propia", "google"]
    assert c.agenda.capacidades() == base.Capacidades(
        provisionales=True, avisos=True, profesionales=False,
        limites=base.Limites(dias_por_consulta=31, pedidos_por_minuto=600))
