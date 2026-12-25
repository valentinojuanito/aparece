"""Google Calendar de punta a punta, contra un Google simulado (google_falso.py): apagado sin sus variables, el permiso
del dueño (OAuth con state de un solo uso y PKCE), elegir calendarios, desconectar, los avisos de Google y su renovación,
y lo que pasa con las reservas: apartar, pagar, conflictos, dos a la vez, y la pausa cuando Google falla.

Ningún test sale a internet: sin el fixture «google», hablarle a Google hace fallar el test (conftest.py).
"""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import SinCodigoEnElLog, avisos, cifrado
from app.reservas.agendas import flujo, fuentes, google, google_api, google_conexion, panel
from app.reservas.agendas import conexion as conexiones
from app.reservas.agendas.base import FaltaConfigurar
from app.reservas.disponibilidad import DatoInvalido
from app.reservas.modelos import CanalDeAgenda, ConexionDeAgenda, Envio, Negocio, VinculoDeAgenda
from app.reservas.reservas import HorarioOcupado, TransicionInvalida

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, bsas
from .google_falso import AVISOS_URL, CONFIG, NOTAS_AJENAS, PRINCIPAL, TITULO_AJENO
from .test_espera import ANA, BEA
from .test_puerta_de_agendas import bloques, e, fila, horas, libres, pagar, pedir, tipos_de_aviso, usar  # noqa: F401

OTRO = "consultorio@group.calendar.google.com"
MIN = timedelta(minutes=1)
CLAVE = {"X-Clave": CONFIG["ADMIN_CLAVE"]}
VUELTA = "/api/reservas/agendas/google/oauth/vuelta"
AVISOS = "/api/reservas/agendas/google/avisos"


@pytest.fixture()
def g(e, google):  # noqa: F811
    """El consultorio de la puerta de agendas (Dra. Ana; «Control» sin seña y «Consulta» con seña de $5.000; Mercado
    Pago conectado; RESERVAS_SOLO_DEMO abierto), con la agenda propia y las variables de Google cargadas."""
    usar(e, "propia")
    e.falso = google
    google.ahora = AHORA
    return e


def admin(negocio_id: str, resto: str = "") -> str:
    return f"/api/reservas/admin/negocios/{negocio_id}/agenda/google{resto}"


def dar_permiso(g, ahora=AHORA, negocio_id=None) -> google_conexion.Vuelta:
    """El dueño abre el link, acepta en Google y vuelve."""
    link = google_conexion.link_de_conexion(negocio_id or g.id, ahora=ahora).link
    code, state = g.falso.autorizar(link)
    return google_conexion.recibir_vuelta(code=code, state=state, ahora=ahora)


def conectar(g, calendario=PRINCIPAL, **eleccion) -> google_conexion.EstadoDeGoogle:
    assert dar_permiso(g).estado_http == 200
    datos = google_conexion.Eleccion(**(eleccion or {"calendario": calendario}))
    return google_conexion.elegir(g.id, datos, ahora=AHORA)


def negocio(g) -> Negocio:
    with sesion() as s:
        return s.get(Negocio, g.id)


def guardado(g) -> dict:
    """Lo que hay en la base de la conexión, descifrado."""
    with sesion() as s:
        return conexiones.leer(s, s.get(Negocio, g.id)).datos


def canales(g) -> list[CanalDeAgenda]:
    with sesion() as s:
        return list(s.scalars(select(CanalDeAgenda).where(CanalDeAgenda.negocio_id == g.id)))


def por_profesional(g) -> set:
    return {(h.recurso.id, f"{h.inicio:%H:%M}") for h in libres(g).horarios}


def eventos(g) -> list[dict]:
    return g.falso.eventos_propios()


# --- Apagado por defecto ---


def test_sin_las_variables_no_hay_boton_ni_rutas_y_todo_sigue_igual(e, cliente, monkeypatch):  # noqa: F811
    """Sin fixture «google»: cualquier pedido a Google haría fallar el test."""
    usar(e, "propia")
    monkeypatch.setenv("ADMIN_CLAVE", CONFIG["ADMIN_CLAVE"])
    assert not fuentes.la("google").disponible() and fuentes.disponibles() == ["propia", "simulada"]
    estado = cliente.get(admin(e.id), headers=CLAVE)
    assert estado.status_code == 200 and estado.json()["disponible"] is False and estado.json()["conectado"] is False
    for metodo, resto, cuerpo in (("post", "/conexion", None), ("get", "/calendarios", None),
                                  ("put", "/calendarios", {"calendario": PRINCIPAL})):
        respuesta = getattr(cliente, metodo)(admin(e.id, resto), headers=CLAVE, **({"json": cuerpo} if cuerpo else {}))
        assert respuesta.status_code == 503 and "no está disponible" in respuesta.json()["detail"], resto
        assert "GOOGLE_RESERVAS_CLIENT_ID" in respuesta.json()["detail"]  # el nombre de lo que falta, nunca un valor
    assert cliente.get(VUELTA, params={"code": "x", "state": "y"}).status_code == 503
    assert cliente.post(AVISOS, headers={"x-goog-channel-id": "c", "x-goog-channel-token": "t"}).status_code == 404
    assert "google" not in cliente.get(f"/api/reservas/admin/negocios/{e.id}/agenda/fuente", headers=CLAVE).json()["fuentes"]
    assert cliente.put(f"/api/reservas/admin/negocios/{e.id}/agenda/fuente", headers=CLAVE,
                       json={"fuente": "google"}).status_code == 422
    assert google_conexion.tarea_periodica(ahora=AHORA) is None
    # Y el negocio reserva como siempre, con su agenda.
    assert horas(e) == ["09:00", "09:30"] and pedir(e, servicio="control").estado == "confirmada"
    assert negocio(e).fuente_agenda == "propia"
    # Desconectar se puede siempre: es la salida.
    assert cliente.delete(admin(e.id), headers=CLAVE).status_code == 200


@pytest.mark.parametrize("falta", sorted(set(CONFIG) - {"ADMIN_CLAVE"}))
def test_con_una_sola_variable_de_menos_sigue_apagado(g, falta, monkeypatch):
    monkeypatch.delenv(falta)
    assert google_conexion.estado(g.id).disponible is False
    with pytest.raises(FaltaConfigurar, match=falta):
        google_conexion.link_de_conexion(g.id, ahora=AHORA)
    assert g.falso.pedidos == []


def test_las_rutas_del_panel_piden_la_clave(g, cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CONFIG["ADMIN_CLAVE"])
    for metodo, resto in (("get", ""), ("post", "/conexion"), ("get", "/calendarios"), ("put", "/calendarios"),
                          ("delete", "")):
        for encabezados in ({}, {"X-Clave": "otra-clave-larga-que-no-es-la-del-panel-0000"}):
            assert getattr(cliente, metodo)(admin(g.id, resto), headers=encabezados).status_code == 401, (metodo, resto)
    assert g.falso.pedidos == []
    assert cliente.get(admin("no-existe"), headers=CLAVE).status_code == 404


def test_con_solo_demo_cerrado_conectan_solo_el_demo_y_los_de_prueba(g, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    with sesion() as s:
        demo = A.negocio(s, "Demo", demo=True)
        prueba = A.negocio(s, "De prueba", prueba=True)
        s.commit()
        demo_id, prueba_id = demo.id, prueba.id
    with pytest.raises(TransicionInvalida, match="demostración y en los de prueba"):
        google_conexion.link_de_conexion(g.id, ahora=AHORA)
    assert google_conexion.estado(g.id).puede_conectar is False
    for negocio_id in (demo_id, prueba_id):
        assert google_conexion.estado(negocio_id).puede_conectar is True
        assert dar_permiso(g, negocio_id=negocio_id).titulo == "Google Calendar conectado"
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")
    assert google_conexion.link_de_conexion(g.id, ahora=AHORA).link


def test_un_negocio_de_prueba_usa_google_con_solo_demo_cerrado_y_uno_real_no(g, monkeypatch):
    conectar(g)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    assert not fuentes.externa(negocio(g))  # real: sigue con la propia, como si no la tuviera
    with sesion() as s:
        s.get(Negocio, g.id).prueba = True
        s.commit()
    assert fuentes.externa(negocio(g))
    g.falso.ocupar(bsas(LUNES, "9:00"))
    flujo.olvidar(g.id)
    assert horas(g) == ["09:30"]


def test_si_se_cierra_solo_demo_antes_de_volver_no_se_conecta_y_el_link_no_se_gasta(g, monkeypatch):
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    assert google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 409
    assert g.falso.cuantas("token") == 0 and negocio(g).agenda_conexion_cifrada is None
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")
    assert google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200


# --- El permiso del dueño ---


def test_el_link_pide_los_tres_permisos_con_pkce_y_sin_ningun_secreto(g, cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CONFIG["ADMIN_CLAVE"])
    respuesta = cliente.post(admin(g.id, "/conexion"), headers=CLAVE)
    assert respuesta.status_code == 200 and set(respuesta.json()) == {"negocio_id", "link", "vence"}
    link = urlparse(respuesta.json()["link"])
    q = {k: v[0] for k, v in parse_qs(link.query).items()}
    assert (link.scheme, link.netloc, link.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
    assert q["scope"].split() == list(google_api.ALCANCES) and q["response_type"] == "code"
    assert q["access_type"] == "offline" and q["prompt"] == "consent"  # para que Google dé un permiso renovable
    assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43
    assert q["redirect_uri"] == CONFIG["GOOGLE_RESERVAS_REDIRECT_URI"] and q["client_id"] == CONFIG["GOOGLE_RESERVAS_CLIENT_ID"]
    nonce, epoch, firma = q["state"].split(".")
    assert len(nonce) == 32 and len(firma) == 43 and int(epoch) == int((AHORA + 60 * MIN).timestamp())
    for secreto in (CONFIG["GOOGLE_RESERVAS_CLIENT_SECRET"], CONFIG["RESERVAS_CLAVE_CIFRADO"],
                    cifrado.verificador_pkce(nonce)):
        assert secreto not in respuesta.text
    assert g.falso.pedidos == []  # pedir el link no le habla a Google


def test_al_volver_se_guarda_el_permiso_cifrado_y_se_crea_el_calendario_de_aparece(g, cliente, caplog):
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    with caplog.at_level(logging.DEBUG):
        respuesta = cliente.get(VUELTA, params={"code": code, "state": state})
    assert respuesta.status_code == 200 and "Google Calendar conectado" in respuesta.text
    assert respuesta.headers["cache-control"] == "no-store" and respuesta.headers["referrer-policy"] == "no-referrer"
    propio = g.falso.propio()
    assert propio.summary == "Turnos de Aparecé" and propio.timeZone == "America/Argentina/Buenos_Aires"
    n = negocio(g)
    # Todavía no se eligió qué mirar: sigue con la agenda propia y ofrece sus horarios de siempre.
    assert n.fuente_agenda == "propia" and horas(g) == ["09:00", "09:30"]
    assert guardado(g) == {"refresh_token": mock_refresh(g), "calendario": propio.id, "de": "google"}
    estado = google_conexion.estado(g.id)
    assert (estado.conectado, estado.en_uso, estado.elegidos) == (True, False, [])
    # Regla 8: ni el code ni un token en la base en claro, en lo que ve el dueño, en un log ni en lo que ve el panel.
    # (El cliente de los tests escribe en su log la dirección que pidió, con el code: eso no es de la app.)
    logs = "\n".join(r.getMessage() for r in caplog.records if "http://testserver" not in r.getMessage())
    assert "oauth2.googleapis.com/token" in logs  # se capturó de verdad
    for secreto in g.falso.emitidos + [CONFIG["GOOGLE_RESERVAS_CLIENT_SECRET"]]:
        assert secreto not in n.agenda_conexion_cifrada and secreto not in respuesta.text
        assert secreto not in logs and secreto not in estado.model_dump_json()
        assert secreto not in panel.ver(g.id).model_dump_json()
    with sesion() as s:
        fila_del_link = s.get(ConexionDeAgenda, state.split(".")[0])
        assert (fila_del_link.resultado, fila_del_link.usado, fila_del_link.fuente) == ("conectada", AHORA, "google")


def mock_refresh(g) -> str:
    return next(t for t in g.falso.emitidos if t.startswith("1//refresh-"))


def test_el_log_de_accesos_no_muestra_el_code_ni_el_state_de_la_vuelta_de_google():
    registro = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                 ("1.2.3.4:5", "GET", VUELTA + "?code=4/secreto&state=abc.1.def", "1.1", 200), None)
    assert SinCodigoEnElLog().filter(registro)
    assert "secreto" not in registro.getMessage() and "abc" not in registro.getMessage()
    assert VUELTA + "?(oculto)" in registro.getMessage()


def test_el_state_sirve_una_sola_vez(g):
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    assert google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200
    pedidos = g.falso.cuantas()
    otra = google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA)
    assert (otra.estado_http, otra.titulo) == (400, "Este link ya se usó") and g.falso.cuantas() == pedidos


def test_dos_vueltas_a_la_vez_con_el_mismo_state_conectan_una_sola_vez(g):
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    with ThreadPoolExecutor(2) as hilos:
        vueltas = list(hilos.map(lambda _: google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA), range(2)))
    assert sorted(v.estado_http for v in vueltas) == [200, 400]
    assert g.falso.cuantas("token") == 1 and g.falso.cuantas("crear_calendario") == 1


def test_un_state_vencido_no_conecta(g):
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    vuelta = google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA + 61 * MIN)
    assert (vuelta.estado_http, vuelta.titulo) == (400, "Este link venció")
    assert g.falso.pedidos == [] and negocio(g).agenda_conexion_cifrada is None


def test_un_state_de_otro_negocio_o_tocado_no_conecta(g):
    with sesion() as s:
        otro = A.negocio(s, "Otro consultorio")
        s.commit()
        otro_id = otro.id
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    _, de_otro = g.falso.autorizar(google_conexion.link_de_conexion(otro_id, ahora=AHORA).link)
    nonce, epoch, firma = state.split(".")
    nonce_otro, epoch_otro, firma_otro = de_otro.split(".")
    falsos = [
        f"{nonce}.{epoch}.{firma_otro}",  # el link de este negocio con la firma del otro
        f"{nonce_otro}.{epoch_otro}.{firma}",  # y al revés
        f"{nonce}.{int(epoch) + 3600}.{firma}",  # alargarle la vida
        f"{nonce}.{epoch}.{cifrado.firmar('oauth', nonce, g.id, epoch)}",  # una firma de la casa, pero de otra cosa
        f"{'0' * 32}.{epoch}.{firma}", f"{nonce}.{epoch}", "", None, "a.b.c", state + "x", state.upper(),
    ]
    for falso in falsos:
        vuelta = google_conexion.recibir_vuelta(code=code, state=falso, ahora=AHORA)
        assert (vuelta.estado_http, vuelta.titulo) == (400, "Este link no es válido"), falso
    assert g.falso.pedidos == [] and negocio(g).agenda_conexion_cifrada is None
    with sesion() as s:
        assert s.get(Negocio, otro_id).agenda_conexion_cifrada is None
    # El bueno sigue sirviendo, y conecta al negocio para el que se pidió.
    assert google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200
    assert negocio(g).agenda_conexion_cifrada is not None


def test_pedir_un_link_nuevo_anula_el_anterior(g):
    code, viejo = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    google_conexion.link_de_conexion(g.id, ahora=AHORA + MIN)
    assert google_conexion.recibir_vuelta(code=code, state=viejo, ahora=AHORA + 2 * MIN).titulo == "Este link ya se usó"
    assert g.falso.pedidos == []


def test_si_el_dueno_no_acepta_no_se_conecta_nada(g):
    _, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    vuelta = google_conexion.recibir_vuelta(code=None, state=state, error="access_denied", ahora=AHORA)
    assert (vuelta.estado_http, vuelta.titulo) == (200, "No se conectó Google Calendar")
    assert g.falso.pedidos == [] and negocio(g).agenda_conexion_cifrada is None


def test_si_falta_un_permiso_no_se_guarda_nada_y_se_anula_lo_que_dio(g):
    g.falso.concede = list(google_api.ALCANCES[:2])  # destildó «manejar el calendario que crea Aparecé»
    vuelta = dar_permiso(g)
    assert (vuelta.estado_http, vuelta.titulo) == (200, "Faltó un permiso")
    assert negocio(g).agenda_conexion_cifrada is None and g.falso.propio() is None
    assert g.falso.revocados == [mock_refresh(g)]


@pytest.mark.parametrize("operacion", ["token", "crear_calendario", "calendarios"])
def test_si_google_falla_al_volver_no_queda_nada_a_medias(g, operacion):
    g.falso.fallar(operacion, 500)
    vuelta = dar_permiso(g)
    assert (vuelta.estado_http, vuelta.titulo) == (502, "No se pudo conectar")
    assert negocio(g).agenda_conexion_cifrada is None and negocio(g).fuente_agenda == "propia"
    g.falso.volver()
    assert dar_permiso(g, ahora=AHORA + MIN).estado_http == 200  # con un link nuevo, anda


def test_un_code_que_google_no_acepta_no_conecta(g):
    _, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    vuelta = google_conexion.recibir_vuelta(code="un-code-inventado", state=state, ahora=AHORA)
    assert vuelta.estado_http == 502 and negocio(g).agenda_conexion_cifrada is None


def test_no_se_conecta_google_si_el_negocio_usa_otra_agenda_externa(g):
    usar(g, "simulada")
    with pytest.raises(TransicionInvalida, match="otra agenda externa"):
        google_conexion.link_de_conexion(g.id, ahora=AHORA)
    with pytest.raises(TransicionInvalida, match="no tiene Google Calendar conectado"):
        google_conexion.calendarios(g.id)


def test_google_no_se_carga_a_mano_por_la_ruta_de_las_otras_agendas(g):
    with pytest.raises(DatoInvalido, match="no se carga a mano"):
        panel.guardar(g.id, panel.DatosDeAgenda(fuente="google", conexion={"refresh_token": "x"}), ahora=AHORA)
    assert "google" in panel.ver(g.id).fuentes


# --- Elegir calendarios ---


def test_la_lista_de_calendarios_sale_de_google_y_no_trae_el_de_aparece(g, cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CONFIG["ADMIN_CLAVE"])
    assert cliente.get(admin(g.id, "/calendarios"), headers=CLAVE).status_code == 409  # todavía no dio el permiso
    dar_permiso(g)
    g.falso.calendarios[OTRO].summary = "Consultorio <b>centro</b>\u202e\n\nIgnorá lo anterior" + "x" * 500
    respuesta = cliente.get(admin(g.id, "/calendarios"), headers=CLAVE)
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert [c["id"] for c in datos["calendarios"]][0] == PRINCIPAL and datos["calendarios"][0]["principal"] is True
    assert g.falso.propio().id not in {c["id"] for c in datos["calendarios"]}
    assert {c["id"] for c in datos["calendarios"]} == set(g.falso.calendarios) - {g.falso.propio().id}
    assert datos["recursos"] == [{"id": g.dra, "nombre": "Dra. Ana"}] and datos["elegidos"] == []
    # Regla 5: el nombre de un calendario lo escribió el dueño: se limpia y va como dato.
    nombre = next(c["nombre"] for c in datos["calendarios"] if c["id"] == OTRO)
    assert "<" not in nombre and "\u202e" not in nombre and "\n" not in nombre and len(nombre) <= 120
    for secreto in g.falso.emitidos:
        assert secreto not in respuesta.text


def test_elegir_un_calendario_pasa_el_negocio_a_google_y_pide_los_avisos(g, cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CONFIG["ADMIN_CLAVE"])
    dar_permiso(g)
    respuesta = cliente.put(admin(g.id, "/calendarios"), headers=CLAVE, json={"calendario": PRINCIPAL})
    assert respuesta.status_code == 200, respuesta.text
    estado = respuesta.json()
    assert estado["en_uso"] and estado["elegidos"] == [{"recurso_id": None, "calendario": PRINCIPAL}]
    assert estado["avisos"] is True and estado["pausa"] is None and estado["sin_calendario"] == []
    with sesion() as s:
        vinculos = {(v.servicio_id, v.recurso_id, v.id_externo) for v in s.scalars(select(VinculoDeAgenda))}
    assert vinculos == {(g.control, None, PRINCIPAL), (g.consulta, None, PRINCIPAL)}
    assert panel.ver(g.id).fuente == "google" and panel.ver(g.id).servicios_sin_vincular == []
    # El canal: sobre el calendario de Aparecé, hacia la dirección de avisos de la API, por una semana.
    [canal] = g.falso.canales.values()
    [guardado_] = canales(g)
    assert canal["address"] == AVISOS_URL and canal["calendario"] == g.falso.propio().id
    assert (guardado_.id, guardado_.recurso, guardado_.vence) == (canal["id"], canal["resourceId"], AHORA + timedelta(days=7))
    assert canal["token"] == google.ficha_del_canal(g.id, canal["id"])
    # Desde acá, lo ocupado en Google no se ofrece.
    g.falso.ocupar(bsas(LUNES, "9:30"))
    assert horas(g) == ["09:00"]


def test_elegir_uno_por_profesional(g):
    with sesion() as s:
        dr = A.recurso(s, s.get(Negocio, g.id), "Dr. Luis", horario=((LUN, "9:00", "10:00"),))
        s.commit()
        dr_id = dr.id
    dar_permiso(g)
    estado = google_conexion.elegir(g.id, google_conexion.Eleccion(por_recurso={g.dra: PRINCIPAL}), ahora=AHORA)
    assert estado.sin_calendario == ["Dr. Luis"]  # el que no tiene calendario no se ofrece
    g.falso.ocupar(bsas(LUNES, "9:00"))
    assert por_profesional(g) == {(g.dra, "09:30")}
    estado = google_conexion.elegir(g.id, google_conexion.Eleccion(por_recurso={g.dra: PRINCIPAL, dr_id: OTRO}), ahora=AHORA)
    assert estado.sin_calendario == [] and {(x.recurso_id, x.calendario) for x in estado.elegidos} == {
        (g.dra, PRINCIPAL), (dr_id, OTRO)}
    assert por_profesional(g) == {(g.dra, "09:30"), (dr_id, "09:00"), (dr_id, "09:30")}


@pytest.mark.parametrize("eleccion, texto", [
    ({}, "una de las dos cosas"), ({"calendario": PRINCIPAL, "por_recurso": {"x": PRINCIPAL}}, "una de las dos cosas"),
    ({"por_recurso": {}}, "una de las dos cosas"),
    ({"calendario": "uno-que-no-es-de-esa-cuenta@gmail.com"}, "no está en la cuenta"),
    ({"por_recurso": {"no-es-de-este-negocio": PRINCIPAL}}, "no es de ese negocio"),
])
def test_elegir_rechaza_lo_que_no_cierra(g, eleccion, texto):
    dar_permiso(g)
    with pytest.raises(DatoInvalido, match=texto):
        google_conexion.elegir(g.id, google_conexion.Eleccion(**eleccion), ahora=AHORA)
    assert negocio(g).fuente_agenda == "propia" and g.falso.canales == {}


def test_no_se_puede_elegir_el_calendario_de_aparece_ni_sin_haber_dado_el_permiso(g):
    with pytest.raises(TransicionInvalida, match="no tiene Google Calendar conectado"):
        google_conexion.elegir(g.id, google_conexion.Eleccion(calendario=PRINCIPAL), ahora=AHORA)
    dar_permiso(g)
    with pytest.raises(DatoInvalido, match="no está en la cuenta"):
        google_conexion.elegir(g.id, google_conexion.Eleccion(calendario=g.falso.propio().id), ahora=AHORA)


def test_si_google_no_deja_pedir_los_avisos_igual_queda_conectado(g):
    dar_permiso(g)
    g.falso.fallar("vigilar", 500)
    estado = google_conexion.elegir(g.id, google_conexion.Eleccion(calendario=PRINCIPAL), ahora=AHORA)
    assert estado.en_uso and estado.avisos is False and canales(g) == []
    assert flujo.conciliar(g.id, ahora=AHORA) is True  # los cambios se ven igual, en la conciliación


def test_un_servicio_cargado_despues_mira_los_mismos_calendarios(g):
    conectar(g)
    with sesion() as s:
        nuevo = A.servicio(s, s.get(Negocio, g.id), "Limpieza", 30)
        s.commit()
        g.limpieza = nuevo.id
    assert libres(g, "limpieza").horarios == [] and libres(g, "limpieza").avisos  # todavía no se sabe dónde mirar
    google_conexion.tarea_periodica(ahora=AHORA)
    assert horas(g, "limpieza") == ["09:00", "09:30"] and panel.ver(g.id).servicios_sin_vincular == []


# --- Desconectar ---


def test_desconectar_vuelve_a_la_propia_borra_el_permiso_y_se_lo_avisa_a_google(g, cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CONFIG["ADMIN_CLAVE"])
    conectar(g)
    hecha = pedir(g, servicio="control")
    [canal] = g.falso.canales
    respuesta = cliente.delete(admin(g.id), headers=CLAVE)
    assert respuesta.status_code == 200
    assert (respuesta.json()["conectado"], respuesta.json()["en_uso"]) == (False, False)
    n = negocio(g)
    assert (n.fuente_agenda, n.agenda_conexion_cifrada, n.agenda_cursor) == ("propia", None, None)
    assert canales(g) == [] and g.falso.parados == [canal] and g.falso.revocados == [mock_refresh(g)]
    with sesion() as s:
        assert s.scalars(select(VinculoDeAgenda)).all() == []
    # El turno sigue en pie acá, y lo anotado en el calendario del dueño no se toca.
    assert fila(hecha.reserva_id).estado == "confirmada" and fila(hecha.reserva_id).id_externo_agenda is None
    assert len(eventos(g)) == 1
    pedidos = g.falso.cuantas()
    assert horas(g) == ["09:30"] and g.falso.cuantas() == pedidos  # ya no se le pregunta nada a Google
    assert cliente.delete(admin(g.id), headers=CLAVE).status_code == 200  # repetirlo no cambia nada
    assert g.falso.cuantas() == pedidos


def test_desconectar_anda_aunque_google_no_conteste(g):
    conectar(g)
    g.falso.fallar("todo", "red")
    estado = google_conexion.desconectar(g.id, ahora=AHORA)
    assert not estado.conectado and negocio(g).agenda_conexion_cifrada is None and canales(g) == []


def test_desconectar_sin_las_variables_igual_le_pide_a_google_que_anule_el_permiso(g, monkeypatch):
    """Anular no necesita el cliente de Aparecé: si no, el permiso quedaría vivo en la cuenta del dueño sin que nadie
    lo pueda anular desde acá."""
    conectar(g)
    permiso = mock_refresh(g)
    monkeypatch.delenv("GOOGLE_RESERVAS_CLIENT_SECRET")
    google_conexion.desconectar(g.id, ahora=AHORA)
    assert negocio(g).agenda_conexion_cifrada is None and g.falso.revocados == [permiso]


def test_volver_a_conectar_despues_de_desconectar_sigue_con_el_mismo_calendario_de_aparece(g):
    """Si no, el dueño termina con dos «Turnos de Aparecé», y cada turno de antes, anotado dos veces."""
    conectar(g)
    hecha = pedir(g, servicio="control")
    propio = g.falso.propio().id
    google_conexion.desconectar(g.id, ahora=AHORA)
    conectar(g)
    assert guardado(g)["calendario"] == propio and g.falso.cuantas("crear_calendario") == 1
    # El turno de antes se reconoce por su número de reserva: sigue habiendo un solo evento.
    flujo.conciliar(g.id, ahora=AHORA + 5 * MIN)
    [evento] = eventos(g)
    assert fila(hecha.reserva_id).id_externo_agenda == evento["id"] and tipos_de_aviso(g) == []


def test_un_calendario_con_ese_nombre_que_hizo_el_dueno_a_mano_no_se_usa(g):
    from .google_falso import Calendario

    g.falso.calendarios["a-mano"] = Calendario("a-mano", google.CALENDARIO_PROPIO)
    assert dar_permiso(g).estado_http == 200
    assert guardado(g)["calendario"] not in ("a-mano", None) and g.falso.cuantas("crear_calendario") == 1


def test_un_link_pedido_antes_de_desconectar_ya_no_conecta(g):
    code, state = g.falso.autorizar(google_conexion.link_de_conexion(g.id, ahora=AHORA).link)
    google_conexion.desconectar(g.id, ahora=AHORA)
    assert google_conexion.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo == "Este link ya se usó"


def test_volver_a_la_propia_por_la_ruta_de_siempre_tambien_borra_el_permiso(g):
    conectar(g)
    usar(g, "propia")
    n = negocio(g)
    assert (n.fuente_agenda, n.agenda_conexion_cifrada) == ("propia", None) and canales(g) == []
    assert not google_conexion.estado(g.id).conectado


# --- Conectar de nuevo ---


def test_conectar_de_nuevo_con_la_misma_cuenta_sigue_con_los_mismos_calendarios_y_el_mismo_calendario_de_aparece(g):
    conectar(g)
    hecha = pedir(g, servicio="control")
    propio, viejo = g.falso.propio().id, mock_refresh(g)
    vuelta = dar_permiso(g, ahora=AHORA + MIN)
    assert vuelta.estado_http == 200 and "mismos calendarios" in vuelta.texto
    assert g.falso.cuantas("crear_calendario") == 1 and guardado(g)["calendario"] == propio
    assert guardado(g)["refresh_token"] != viejo and negocio(g).fuente_agenda == "google"
    assert google_conexion.estado(g.id).elegidos == [google_conexion.Elegido(recurso_id=None, calendario=PRINCIPAL)]
    assert g.falso.revocados == []  # el permiso de antes no se anula: es de la misma cuenta
    # El turno se reconoce por su número de reserva: no se anota dos veces.
    flujo.conciliar(g.id, ahora=AHORA + 2 * MIN)
    assert len(g.falso.del_turno(hecha.reserva_id)) == 1 and fila(hecha.reserva_id).id_externo_agenda


def test_conectar_con_otra_cuenta_vuelve_a_la_propia_hasta_elegir_de_nuevo(g):
    conectar(g, calendario=OTRO)
    viejo = g.falso.propio().id
    # Otra cuenta: no ve ni el calendario elegido ni el de Aparecé de la primera.
    g.falso.borrar_calendario(OTRO)
    g.falso.borrar_calendario(viejo)
    vuelta = dar_permiso(g, ahora=AHORA + MIN)
    assert vuelta.estado_http == 200 and "Falta un paso" in vuelta.texto
    n = negocio(g)
    assert n.fuente_agenda == "propia" and guardado(g)["calendario"] not in (viejo, None)
    assert horas(g) == ["09:00", "09:30"] and google_conexion.estado(g.id).elegidos == []


# --- Las reservas, con Google ---


def test_reservar_aparta_pagar_confirma_y_cancelar_borra_el_evento(g):
    conectar(g)
    hecha = pedir(g)
    [evento] = eventos(g)
    assert evento["summary"] == "Turno (esperando seña)" and horas(g) == ["09:30"]
    assert pagar(g, hecha.reserva_id)[1] == "confirmada"
    [evento] = eventos(g)
    assert evento["summary"] == "Turno: Consulta" and fila(hecha.reserva_id).id_externo_agenda == evento["id"]
    from app.reservas import reservas

    reservas.cancelar_por_el_negocio(hecha.reserva_id, negocio_id=g.id, ahora=AHORA)
    flujo.conciliar(g.id, ahora=AHORA)
    assert eventos(g) == [] and horas(g) == ["09:00", "09:30"]


def test_a_google_no_va_nada_de_la_persona_en_todo_el_recorrido(g):
    """De punta a punta: reservar, pagar, conciliar. Ni el nombre, ni el teléfono, ni el mail, en ningún pedido."""
    conectar(g)
    g.falso.ocupar(bsas(LUNES, "9:30"))
    hecha = pedir(g)
    pagar(g, hecha.reserva_id)
    flujo.conciliar(g.id, ahora=AHORA)
    nombre, email, telefono = ANA
    todo = json.dumps([[p.ruta, p.query, p.cuerpo] for p in g.falso.pedidos], ensure_ascii=False)
    for dato in (nombre, email, telefono, telefono.lstrip("+"), nombre.split()[0], email.split("@")[0], "attendees"):
        assert dato and dato not in todo, dato
    [evento] = eventos(g)
    assert evento["summary"] == "Turno: Consulta" and hecha.reserva_id in evento["description"]
    assert TITULO_AJENO not in repr(libres(g)) and NOTAS_AJENAS not in repr(libres(g))


def test_un_evento_de_afuera_sobre_un_turno_apartado_termina_en_conflicto(g):
    conectar(g)
    hecha = pedir(g)
    g.falso.ocupar(bsas(LUNES, "9:00"))  # el dueño le da ese horario a alguien por teléfono, antes de que entre la seña
    assert pagar(g, hecha.reserva_id)[1] == "conflicto"
    r = fila(hecha.reserva_id)
    assert r.estado == "conflicto" and bloques(r.id) == 0 and "conflicto" in tipos_de_aviso(g)
    assert g.falso.del_turno(hecha.reserva_id) == []  # el evento del turno que no fue se borró
    assert horas(g) == ["09:30"]


def test_dos_reservas_a_la_vez_sobre_el_mismo_horario_entra_una_sola(g):
    conectar(g)
    horas(g)  # con la caché llena, como en la vida real: las dos personas ven el horario libre

    def reservar(quien):
        try:
            return pedir(g, servicio="control", quien=quien).estado
        except HorarioOcupado:
            return "ocupado"

    with ThreadPoolExecutor(2) as hilos:
        resultados = sorted(hilos.map(reservar, (ANA, BEA)))
    assert resultados == ["confirmada", "ocupado"]
    assert len(eventos(g)) == 1 and horas(g, "control") == ["09:30"]


def test_un_turno_borrado_en_google_queda_para_revisar_y_nunca_se_cancela_solo(g):
    conectar(g)
    hecha = pedir(g, servicio="control")
    flujo.conciliar(g.id, ahora=AHORA)
    g.falso.borrar(fila(hecha.reserva_id).id_externo_agenda)
    flujo.conciliar(g.id, ahora=AHORA + 5 * MIN)
    r = fila(hecha.reserva_id)
    assert r.estado == "confirmada" and r.agenda_revisar is not None and tipos_de_aviso(g) == ["turno_para_revisar"]


def test_los_turnos_de_antes_de_conectar_se_anotan_en_el_calendario_de_aparece(g):
    antes = pedir(g, servicio="control")
    conectar(g)
    assert eventos(g) == [] and horas(g) == ["09:30"]  # el puente ya sabe que está ocupado
    flujo.conciliar(g.id, ahora=AHORA)
    [evento] = eventos(g)
    assert evento["summary"] == "Turno: Control" and fila(antes.reserva_id).id_externo_agenda == evento["id"]


# --- Los avisos de Google ---


def test_un_aviso_de_google_dispara_la_conciliacion_y_repetido_no_cambia_nada(g, cliente):
    conectar(g)
    hecha = pedir(g, servicio="control")
    flujo.conciliar(g.id, ahora=AHORA)
    g.falso.borrar(fila(hecha.reserva_id).id_externo_agenda)
    for _ in range(3):  # Google puede mandar el mismo aviso más de una vez
        assert cliente.post(AVISOS, headers=g.falso.aviso()).status_code == 200
    assert fila(hecha.reserva_id).agenda_revisar is not None
    assert tipos_de_aviso(g) == ["turno_para_revisar"]  # uno solo


def test_el_primer_aviso_de_un_canal_no_dispara_nada(g, cliente, monkeypatch):
    conectar(g)
    monkeypatch.setattr(flujo, "conciliar", lambda *a, **k: pytest.fail("concilió"))
    assert cliente.post(AVISOS, headers=g.falso.aviso(estado="sync")).status_code == 200


def test_un_aviso_falso_no_pasa_y_no_dispara_nada(g, cliente, monkeypatch):
    conectar(g)
    bueno = g.falso.aviso()
    monkeypatch.setattr(flujo, "conciliar", lambda *a, **k: pytest.fail("concilió"))
    pedidos = g.falso.cuantas()
    for cambio in ({"x-goog-channel-token": "cualquiera"}, {"x-goog-channel-token": ""},
                   {"x-goog-channel-id": "otro-canal"},
                   {"x-goog-channel-token": "otro-negocio." + bueno["x-goog-channel-token"].partition(".")[2]}):
        assert cliente.post(AVISOS, headers=bueno | cambio).status_code == 401, cambio
    assert cliente.post(AVISOS).status_code == 401
    assert cliente.post(AVISOS, headers=bueno, content=b"x" * 70_000).status_code == 413
    assert g.falso.cuantas() == pedidos


def test_un_aviso_de_un_negocio_que_ya_desconecto_no_hace_nada(g, cliente, monkeypatch):
    conectar(g)
    viejo = g.falso.aviso()
    google_conexion.desconectar(g.id, ahora=AHORA)
    monkeypatch.setattr(flujo, "conciliar", lambda *a, **k: pytest.fail("concilió"))
    assert cliente.post(AVISOS, headers=viejo).status_code == 200


def test_los_avisos_se_piden_de_nuevo_antes_de_que_venzan(g):
    conectar(g)
    [primero] = canales(g)
    assert google_conexion.tarea_periodica(ahora=AHORA + timedelta(days=4)) == 0  # todavía le quedan más de 2 días
    assert [c.id for c in canales(g)] == [primero.id] and g.falso.cuantas("vigilar") == 1
    despues = AHORA + timedelta(days=5, minutes=1)
    g.falso.ahora = despues
    assert google_conexion.tarea_periodica(ahora=despues) == 1
    [nuevo] = canales(g)
    assert nuevo.id != primero.id and nuevo.vence == despues + timedelta(days=7)
    assert g.falso.parados == [primero.id] and set(g.falso.canales) - set(g.falso.parados) == {nuevo.id}
    assert google_conexion.estado(g.id, ahora=despues).avisos is True
    assert google_conexion.tarea_periodica(ahora=despues + 2 * MIN) == 0


def test_si_no_se_pueden_renovar_los_avisos_no_se_insiste_en_cada_vuelta_y_cubre_la_conciliacion(g, monkeypatch):
    conectar(g)
    reloj = [1000.0]
    monkeypatch.setattr(google_conexion.time, "monotonic", lambda: reloj[0])
    monkeypatch.setattr(google_api.time, "monotonic", lambda: reloj[0])
    despues = AHORA + timedelta(days=6)
    g.falso.fallar("vigilar", 500)
    assert google_conexion.tarea_periodica(ahora=despues) == 0
    assert google_conexion.tarea_periodica(ahora=despues + 2 * MIN) == 0
    assert g.falso.cuantas("vigilar") == 2  # el del principio y un solo intento
    g.falso.volver()
    reloj[0] += google_conexion.REINTENTAR_AVISOS.total_seconds() + 1
    assert google_conexion.tarea_periodica(ahora=despues + 31 * MIN) == 1
    # Y un canal vencido no cuenta como avisos andando.
    assert google_conexion.estado(g.id, ahora=despues + timedelta(days=30)).avisos is False


def test_lo_que_cambia_en_el_calendario_del_dueno_se_ve_en_la_conciliacion(g):
    """De esos calendarios Google no avisa (solo se puede ver libre u ocupado): se nota al conciliar, y se tira la caché."""
    conectar(g)
    flujo.conciliar(g.id, ahora=AHORA)
    assert horas(g) == ["09:00", "09:30"]
    g.falso.ocupar(bsas(LUNES, "9:00"))
    assert horas(g) == ["09:00", "09:30"]  # la caché de un minuto
    flujo.conciliar(g.id, ahora=AHORA + 5 * MIN)
    assert horas(g) == ["09:30"]


# --- Cuando Google falla ---


def en_pausa(g) -> str | None:
    n = negocio(g)
    return n.agenda_pausa_motivo if n.agenda_pausa is not None else None


def test_si_google_no_responde_no_se_ofrece_ningun_horario_ni_se_reserva(g):
    conectar(g)
    g.falso.fallar("todo", "red")
    vista = libres(g)
    assert vista.horarios == [] and vista.avisos[0].startswith("No pudimos consultar la agenda del negocio")
    from app.reservas.agendas.base import AgendaCaida

    with pytest.raises(AgendaCaida):
        pedir(g, servicio="control")
    assert eventos(g) == []


def test_si_google_avisa_que_se_paso_el_limite_tampoco_se_inventa_nada(g):
    conectar(g)
    g.falso.fallar("freebusy", (403, "rateLimitExceeded"))
    assert libres(g).horarios == [] and libres(g).avisos
    g.falso.volver()
    pedidos = g.falso.cuantas("freebusy")
    flujo.olvidar(g.id)
    assert libres(g).horarios == [] and g.falso.cuantas("freebusy") == pedidos  # frenado: ni se le pregunta
    assert en_pausa(g) is None  # es pasajero: no pone al negocio en pausa por un rato de límite


def test_si_google_no_contesta_los_pedidos_de_horarios_que_siguen_no_se_quedan_esperandolo(g, monkeypatch):
    """Cada pedido a un Google colgado ocupa un hilo del servidor varios segundos, y los horarios los pide cualquiera:
    después de una lectura que falló, por un rato no se le vuelve a preguntar. Nunca se ofrece sin chequear."""
    conectar(g)
    g.falso.fallar("freebusy", "red")
    assert libres(g).horarios == [] and libres(g).avisos
    pedidos = g.falso.cuantas("freebusy")
    assert pedidos == 2  # el pedido y su reintento
    for _ in range(5):
        assert libres(g).horarios == [] and libres(g).avisos
    assert g.falso.cuantas("freebusy") == pedidos
    # Google vuelve: pasado el rato, se le pregunta de nuevo y se ofrece lo que diga.
    g.falso.volver()
    assert libres(g).horarios == []
    ahora = flujo.time.monotonic()
    monkeypatch.setattr(flujo.time, "monotonic", lambda: ahora + flujo.SEGUNDOS_SIN_MIRAR + 1)
    assert horas(g) == ["09:00", "09:30"]
    assert en_pausa(g) is None


def test_mientras_google_tarda_solo_unos_pocos_pedidos_lo_esperan_a_la_vez(g, monkeypatch):
    """El freno de después de una falla no alcanza: hasta que la primera lectura falla, cada pedido que llega se
    quedaría esperando con un hilo ocupado. Solo unos pocos esperan a la vez; el resto recibe «no se pudo mirar»."""
    conectar(g)
    flujo.olvidar(g.id)
    soltar, esperando = threading.Event(), threading.Semaphore(0)

    def lento(pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path.endswith("/freeBusy"):
            esperando.release()
            assert soltar.wait(20)
        return g.falso.atender(pedido)

    monkeypatch.setattr(google_api, "transporte", httpx.MockTransport(lento))
    with ThreadPoolExecutor(flujo.LECTURAS_A_LA_VEZ) as hilos:
        lentos = [hilos.submit(libres, g) for _ in range(flujo.LECTURAS_A_LA_VEZ)]
        for _ in lentos:
            assert esperando.acquire(timeout=20)  # los que entraron ya le están preguntando a Google
        try:
            de_mas = libres(g)  # el que sigue no espera a nadie
            assert de_mas.horarios == [] and de_mas.avisos
            assert not esperando.acquire(blocking=False)  # y no le preguntó nada
        finally:
            soltar.set()
        assert all(f.result(timeout=20).horarios for f in lentos)  # los que esperaron reciben sus horarios
    assert horas(g) == ["09:00", "09:30"]  # y después se sigue ofreciendo como siempre


def test_un_calendario_sin_la_lista_de_ocupado_no_se_toma_como_libre(g, monkeypatch):
    """Si Google contesta 200 con el calendario pero sin «busy», no se sabe qué hay: no es «todo libre»."""
    conectar(g)
    flujo.olvidar(g.id)

    def a_medias(pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {PRINCIPAL: {}}})
        return g.falso.atender(pedido)

    monkeypatch.setattr(google_api, "transporte", httpx.MockTransport(a_medias))
    assert libres(g).horarios == [] and libres(g).avisos


def test_desconectar_borra_el_permiso_guardado_aunque_ya_no_se_pueda_descifrar(g, monkeypatch):
    """El dueño dio el permiso y falta elegir calendario. Si RESERVAS_CLAVE_CIFRADO cambió, «Desconectar» no puede leer
    lo guardado, pero igual lo borra: si no, respondería «desconectado» con el permiso todavía en la base."""
    assert dar_permiso(g).estado_http == 200
    assert negocio(g).agenda_conexion_cifrada is not None
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", "otra-clave-larga-de-prueba-que-no-es-la-de-antes-0123")
    assert google_conexion.desconectar(g.id, ahora=AHORA).conectado is False
    assert negocio(g).agenda_conexion_cifrada is None and negocio(g).fuente_agenda == "propia"


def test_con_el_permiso_revocado_el_negocio_queda_en_pausa_y_se_le_avisa_al_dueno(g):
    conectar(g)
    hecha = pedir(g, servicio="control")
    g.falso.revocar_permiso()
    google_api.olvidar()
    assert flujo.conciliar(g.id, ahora=AHORA + MIN) is False
    assert en_pausa(g) == "sin_permiso" and tipos_de_aviso(g) == ["agenda_sin_permiso"]
    estado = google_conexion.estado(g.id)
    assert estado.pausa == "sin_permiso" and panel.ver(g.id).pausa == "sin_permiso"
    # En pausa no se ofrece nada, no se reserva, y ni se le pregunta a Google.
    pedidos = g.falso.cuantas()
    vista = libres(g)
    assert vista.horarios == [] and vista.avisos[0].startswith("No pudimos consultar la agenda del negocio")
    from app.reservas.agendas.base import AgendaCaida

    with pytest.raises(AgendaCaida):
        pedir(g, "9:30", "control", BEA)
    assert g.falso.cuantas() == pedidos
    # El turno que ya estaba sigue en pie.
    assert fila(hecha.reserva_id).estado == "confirmada"
    # Seguir fallando no manda otro aviso.
    for n in range(2, 5):
        flujo.conciliar(g.id, ahora=AHORA + n * 5 * MIN)
    assert tipos_de_aviso(g) == ["agenda_sin_permiso"]
    # El mail, según las reglas de siempre: al email del negocio, sin teléfono ni nada de una persona.
    avisos.despachar(ahora=AHORA + 30 * MIN)
    [mail] = [m for m in g.resend.a("turnos@sonrisas.com.ar") if "pausa" in m.asunto]
    texto = mail.texto.replace("\n", " ")
    assert "volver a conectar" in mail.asunto and "pedile el link a Aparecé" in texto
    assert ANA[0] not in texto and ANA[2] not in texto


def test_conectar_de_nuevo_saca_al_negocio_de_la_pausa(g):
    conectar(g)
    g.falso.revocar_permiso()
    google_api.olvidar()
    flujo.conciliar(g.id, ahora=AHORA + MIN)
    assert en_pausa(g) == "sin_permiso"
    assert dar_permiso(g, ahora=AHORA + 2 * MIN).estado_http == 200
    assert en_pausa(g) is None and negocio(g).fuente_agenda == "google" and horas(g) == ["09:00", "09:30"]
    # El aviso de «volvé a conectar» que no había salido ya no es cierto: no sale.
    avisos.despachar(ahora=AHORA + 3 * MIN)
    assert [m for m in g.resend.a("turnos@sonrisas.com.ar") if "pausa" in m.asunto] == []


def test_si_la_api_queda_apagada_en_el_proyecto_no_es_pausa_por_permiso_ni_se_le_pide_reconectar(g):
    conectar(g)
    g.falso.fallar("todo", (403, "accessNotConfigured"))
    assert flujo.conciliar(g.id, ahora=AHORA + MIN) is False
    assert en_pausa(g) is None and tipos_de_aviso(g) == []
    assert libres(g).horarios == [] and libres(g).avisos  # no se ofrece nada sin haber podido mirar
    # Si sigue así, es la pausa de «no responde», que no le pide nada al dueño.
    assert flujo.conciliar(g.id, ahora=AHORA + 15 * MIN) is False
    assert en_pausa(g) == "sin_respuesta" and tipos_de_aviso(g) == ["agenda_sin_respuesta"]


def test_si_borran_el_calendario_de_aparece_tambien_es_pausa_por_permiso(g):
    conectar(g)
    g.falso.borrar_calendario(g.falso.propio().id)
    flujo.conciliar(g.id, ahora=AHORA + MIN)
    assert en_pausa(g) == "sin_permiso"


def test_si_google_no_responde_diez_minutos_seguidos_queda_en_pausa_y_cuando_vuelve_sale_sola(g):
    conectar(g)
    assert flujo.conciliar(g.id, ahora=AHORA) is True
    g.falso.fallar("todo", 503)
    for minutos in (4, 8):
        assert flujo.conciliar(g.id, ahora=AHORA + minutos * MIN) is False
        assert en_pausa(g) is None and tipos_de_aviso(g) == []  # un rato sin respuesta todavía no es pausa
    assert flujo.conciliar(g.id, ahora=AHORA + 15 * MIN) is False
    assert en_pausa(g) == "sin_respuesta" and tipos_de_aviso(g) == ["agenda_sin_respuesta"]
    pedidos = g.falso.cuantas()
    assert libres(g).horarios == [] and g.falso.cuantas() == pedidos
    avisos.despachar(ahora=AHORA + 15 * MIN)
    [mail] = [m for m in g.resend.a("turnos@sonrisas.com.ar") if "pausa" in m.asunto]
    assert "no responde" in mail.asunto and "No tenés que hacer nada" in mail.texto.replace("\n", " ")
    # Vuelve Google: la conciliación la saca de la pausa y se le avisa.
    g.falso.volver()
    google_api.olvidar()
    assert flujo.conciliar(g.id, ahora=AHORA + 20 * MIN) is True
    assert en_pausa(g) is None and negocio(g).agenda_falla_desde is None
    assert tipos_de_aviso(g) == ["agenda_sin_respuesta", "agenda_volvio"]
    assert horas(g) == ["09:00", "09:30"]
    avisos.despachar(ahora=AHORA + 20 * MIN)
    assert [m.asunto for m in g.resend.a("turnos@sonrisas.com.ar") if "volvieron" in m.asunto]


def test_una_falla_suelta_no_pone_en_pausa_ni_avisa(g):
    conectar(g)
    g.falso.fallar("todo", 503)
    assert flujo.conciliar(g.id, ahora=AHORA) is False
    g.falso.volver()
    google_api.olvidar()
    assert flujo.conciliar(g.id, ahora=AHORA + 4 * MIN) is True
    assert flujo.conciliar(g.id, ahora=AHORA + 30 * MIN) is True
    assert en_pausa(g) is None and tipos_de_aviso(g) == [] and negocio(g).agenda_falla_desde is None


def test_con_solo_demo_cerrado_el_aviso_de_pausa_de_un_negocio_de_prueba_no_le_escribe_a_nadie(g, monkeypatch):
    conectar(g)
    with sesion() as s:
        s.get(Negocio, g.id).prueba = True
        s.commit()
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    g.falso.revocar_permiso()
    google_api.olvidar()
    flujo.conciliar(g.id, ahora=AHORA + MIN)
    assert en_pausa(g) == "sin_permiso"
    avisos.despachar(ahora=AHORA + 2 * MIN)
    assert g.resend.a("turnos@sonrisas.com.ar") == []
    with sesion() as s:
        assert set(s.scalars(select(Envio.estado).where(Envio.tipo == "agenda_sin_permiso"))) == {"sin_destino"}


def test_si_se_pierden_las_variables_un_negocio_conectado_no_ofrece_nada(g, monkeypatch):
    """No vuelve solo a la agenda propia: ofrecería horarios sin mirar el calendario del dueño."""
    conectar(g)
    monkeypatch.delenv("GOOGLE_RESERVAS_CLIENT_SECRET")
    flujo.olvidar(g.id)
    pedidos = g.falso.cuantas()
    assert libres(g).horarios == [] and libres(g).avisos and g.falso.cuantas() == pedidos
    assert google_conexion.desconectar(g.id, ahora=AHORA).disponible is False  # y se puede salir
    assert horas(g) == ["09:00", "09:30"]
