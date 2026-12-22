"""El resumen semanal por mail al dueño: los lunes a las 9, apagado salvo con RESERVAS_RESUMEN_SEMANAL=1.

Sale una sola vez por semana, no lleva nada de las personas, respeta RESERVAS_SOLO_DEMO y se puede dejar de recibir
desde el mismo mail. Resend es siempre el simulado.
"""

import re
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import avisos, disponibilidad, semilla
from app.reservas.modelos import Envio, Negocio, Pago, Reserva

from . import ayudas as A
from .ayudas import LUNES, bsas

CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
DUENO = "turnos@sonrisas.com.ar"
DEMO_EMAIL = "probador@ejemplo.com.ar"
# El resumen del lunes 21 es de la semana del 14 al 20.
AHORA = bsas(LUNES + timedelta(days=7), "9:01")


@pytest.fixture()
def c(cliente, resend, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setattr(avisos, "_semana_anotada", None)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    monkeypatch.setenv("RESERVAS_RESUMEN_SEMANAL", "1")
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://web.ejemplo.com")
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", DEMO_EMAIL)
    cliente.resend = resend
    return cliente


def armar(id_="sonrisas", **datos):
    with sesion() as s:
        n = A.negocio(s, "Consultorio Sonrisas", id=id_, email=DUENO, creado=bsas(LUNES - timedelta(days=30)), **datos)
        A.recurso(s, n, id=f"{id_}-rec")
        A.servicio(s, n, id=f"{id_}-sv", sena=0)
        s.commit()
    return id_


def reservar(negocio, cuando, origen="web", via="link", sena=0, estado="confirmada", confirmada=True):
    """Una reserva hecha en ese momento, para un turno de dentro de unos días."""
    from app.reservas.modelos import Recurso, Servicio

    with sesion() as s:
        sv, rec = s.get(Servicio, f"{negocio}-sv"), s.get(Recurso, f"{negocio}-rec")
        r = A.reserva(sv, rec, cuando + timedelta(days=30), estado=estado, vence=cuando + timedelta(minutes=15))
        r.creado, r.origen, r.via, r.sena = cuando, origen, via, sena
        r.confirmada_en = cuando if confirmada else None
        r.cliente_nombre, r.cliente_telefono, r.cliente_email = "Juana Prueba", "+5491155551234", "juana@example.com"
        s.add(r)
        s.flush()
        if sena and confirmada:
            s.add(Pago(reserva_id=r.id, negocio_id=negocio, monto=sena, estado="aprobado", pagado=cuando))
        s.commit()
        return r.id


def marcar(negocio, dia, vino, falto):
    from app.reservas.modelos import Recurso, Servicio

    with sesion() as s:
        sv, rec = s.get(Servicio, f"{negocio}-sv"), s.get(Recurso, f"{negocio}-rec")
        for n, estado in enumerate(["asistio"] * vino + ["ausente"] * falto):
            r = A.reserva(sv, rec, bsas(dia, "9:00") + timedelta(minutes=30 * n), estado=estado)
            r.creado = bsas(dia - timedelta(days=20))
            s.add(r)
        s.commit()


def correr(ahora=AHORA):
    avisos.anotar_resumenes(ahora=ahora)
    avisos.despachar(ahora=ahora)


def envios():
    with sesion() as s:
        return [(e.negocio_id, e.estado) for e in s.scalars(
            select(Envio).where(Envio.tipo == "resumen_semanal").order_by(Envio.clave))]


def otra_vuelta(monkeypatch):
    """Como si otra copia de la API (o la misma, reiniciada) lo intentara: sin acordarse de que ya lo hizo."""
    monkeypatch.setattr(avisos, "_semana_anotada", None)


# --- Qué dice ---


def test_el_resumen_dice_los_numeros_de_la_semana_y_nada_de_las_personas(c):
    negocio = armar()
    martes = LUNES + timedelta(days=1)
    reservar(negocio, bsas(martes, "11:00"), origen="chatgpt", via="")
    reservar(negocio, bsas(martes, "22:30"), origen="claude", via="", sena=5000)            # de noche
    reservar(negocio, bsas(martes, "8:59"), via="qr", sena=5000)                            # antes de las 9
    reservar(negocio, bsas(martes, "19:00"), via="google")                                  # a las 19 ya cerró
    reservar(negocio, bsas(martes, "18:59"), via="instagram")
    reservar(negocio, bsas(LUNES + timedelta(days=5), "12:00"), estado="cancelada")         # sábado
    reservar(negocio, bsas(martes, "12:00"), sena=5000, estado="vencida", confirmada=False)  # no se pagó: no cuenta
    reservar(negocio, bsas(LUNES - timedelta(days=1), "23:59"))                             # la semana de antes
    reservar(negocio, bsas(LUNES + timedelta(days=7), "0:00"))                              # la que viene
    marcar(negocio, martes, vino=8, falto=2)
    with sesion() as s:  # uno el domingo a la noche y otro ya el lunes: cuenta el primero
        for r, cuando in zip(s.scalars(select(Reserva).limit(2)), (bsas(LUNES + timedelta(days=6), "23:59"), AHORA)):
            r.recordatorio_abierto = cuando
        s.commit()
    correr()
    mail, = c.resend.entregados
    assert mail.para == DUENO and mail.asunto == "Tu semana en Consultorio Sonrisas: 6 reservas"
    for renglon in ("Tu semana del 14/12 al 20/12", "Reservas: 6", "Por IA: 2", "Por tu link: 2", "Por el QR: 1",
                    "Por Google: 1", "Fuera del horario del mostrador: 4", "Señas cobradas: 2 ($10.000)",
                    "Recordatorios que abriste en WhatsApp: 1",
                    "Faltas: 20% (2 de 10 turnos marcados)"):
        assert renglon in mail.texto, renglon
    for cuerpo in (mail.texto, mail.html, mail.asunto):
        for dato in ("Juana", "Prueba", "5555", "example.com"):
            assert dato not in cuerpo, dato


def test_sin_marcados_suficientes_no_habla_de_faltas(c):
    negocio = armar()
    reservar(negocio, bsas(LUNES, "11:00"))
    marcar(negocio, LUNES, vino=6, falto=3)
    correr()
    assert "Faltas" not in c.resend.entregados[0].texto


def test_el_horario_del_mostrador_es_el_de_cada_negocio(c):
    negocio = armar(mostrador_desde=8 * 60, mostrador_hasta=20 * 60, mostrador_dias="012345")
    for dia, hora in ((0, "8:00"), (0, "19:59"), (5, "12:00"), (0, "7:59"), (0, "20:00"), (6, "12:00")):
        reservar(negocio, bsas(LUNES + timedelta(days=dia), hora))
    correr()
    assert "Fuera del horario del mostrador: 3" in c.resend.entregados[0].texto


def test_una_semana_sin_nada_no_manda_mail(c):
    armar()
    correr()
    assert c.resend.entregados == [] and envios() == [("sonrisas", "sin_efecto")]


# --- Cuándo sale ---


@pytest.mark.parametrize("valor", [None, "", "0", "si", "true"])
def test_con_la_variable_apagada_no_sale(c, monkeypatch, valor):
    if valor is None:
        monkeypatch.delenv("RESERVAS_RESUMEN_SEMANAL")
    else:
        monkeypatch.setenv("RESERVAS_RESUMEN_SEMANAL", valor)
    reservar(armar(), bsas(LUNES, "11:00"))
    correr()
    assert c.resend.entregados == [] and envios() == []


@pytest.mark.parametrize("dia, hora, sale", [(7, "8:59", False), (7, "9:00", True), (7, "23:59", True), (8, "9:00", False),
                                             (6, "9:00", False)])
def test_sale_los_lunes_desde_las_9_de_argentina(c, dia, hora, sale):
    reservar(armar(), bsas(LUNES, "11:00"))
    correr(bsas(LUNES + timedelta(days=dia), hora))
    assert len(c.resend.entregados) == sale


def test_dos_llamadas_la_misma_semana_mandan_uno(c, monkeypatch):
    reservar(armar(), bsas(LUNES, "11:00"))
    correr()
    correr(AHORA + timedelta(minutes=2))
    otra_vuelta(monkeypatch)
    correr(AHORA + timedelta(hours=3))
    assert len(c.resend.entregados) == 1 and envios() == [("sonrisas", "enviado")]
    reservar("sonrisas", bsas(LUNES + timedelta(days=8), "11:00"))
    correr(AHORA + timedelta(days=7))
    assert len(c.resend.entregados) == 2  # la semana que sigue sale el suyo


def test_dos_a_la_vez_mandan_uno(c):
    reservar(armar(), bsas(LUNES, "11:00"))
    juntos, fallas = threading.Barrier(4), []

    def uno():
        juntos.wait()
        try:
            avisos._anotar_resumenes(LUNES, AHORA)
        except Exception as error:  # noqa: BLE001
            fallas.append(error)

    hilos = [threading.Thread(target=uno) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    avisos.despachar(ahora=AHORA)
    assert not fallas and len(c.resend.entregados) == 1 and len(envios()) == 1


def test_si_se_apaga_antes_de_que_salga_no_sale(c, monkeypatch):
    reservar(armar(), bsas(LUNES, "11:00"))
    avisos.anotar_resumenes(ahora=AHORA)
    monkeypatch.setenv("RESERVAS_RESUMEN_SEMANAL", "0")
    avisos.despachar(ahora=AHORA)
    assert c.resend.entregados == [] and envios() == [("sonrisas", "sin_efecto")]


def test_un_negocio_dado_de_baja_no_lo_recibe(c):
    reservar(armar(activo=False), bsas(LUNES, "11:00"))
    correr()
    assert c.resend.entregados == [] and envios() == []


# --- A quién ---


def test_con_el_interruptor_cerrado_no_le_llega_a_un_negocio_real(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    for id_, prueba in (("sonrisas", False), ("de-un-amigo", True)):
        reservar(armar(id_, prueba=prueba), bsas(LUNES, "11:00"))
    correr()
    assert c.resend.entregados == []
    assert envios() == [("de-un-amigo", "sin_destino"), ("sonrisas", "sin_destino")]


def test_el_del_demo_va_solo_al_mail_de_prueba_y_lo_dice(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    with sesion() as s:
        semilla.sembrar(s)
        s.get(Negocio, "consultorio-demo").creado = bsas(LUNES)
        sv = s.scalar(select(A.Servicio).where(A.Servicio.negocio_id == "consultorio-demo"))
        rec = s.scalar(select(A.Recurso).where(A.Recurso.negocio_id == "consultorio-demo"))
        r = A.reserva(sv, rec, bsas(LUNES, "15:00"))
        r.creado = r.confirmada_en = bsas(LUNES, "11:00")
        r.origen, r.via = "web", "link"
        s.add(r)
        s.commit()
    correr()
    mail, = c.resend.entregados
    assert mail.para == DEMO_EMAIL and mail.asunto.startswith("[Prueba] ") and "negocio inventado" in mail.texto


# --- La baja ---


def _llave(mail):
    encontrado = re.search(r"https://web\.ejemplo\.com/reservar/resumen/\?n=([a-z0-9-]+)#k=([A-Za-z0-9_-]+)", mail.texto)
    assert encontrado, mail.texto
    assert f"/reservar/resumen/?n={encontrado[1]}#k={encontrado[2]}" in mail.html
    return encontrado[1], encontrado[2]


def test_el_dueno_se_da_de_baja_desde_el_mail_y_puede_volver(c, monkeypatch):
    reservar(armar(), bsas(LUNES, "11:00"))
    correr()
    negocio, llave = _llave(c.resend.entregados[0])
    ruta = f"/api/reservas/negocios/{negocio}/resumen"
    # Abrir el link no alcanza: los antivirus de correo los abren solos.
    assert c.get(ruta, params={"llave": llave}).status_code in (404, 405)
    for _ in range(2):  # dos toques no cambian nada
        r = c.post(ruta, json={"llave": llave, "recibir": False})
        assert r.status_code == 200 and r.json() == {"recibir": False}, r.text
    for dias in (8, 15):
        reservar("sonrisas", bsas(LUNES + timedelta(days=dias), "11:00"))
    correr(AHORA + timedelta(days=7))
    assert len(c.resend.entregados) == 1
    assert c.post(ruta, json={"llave": llave, "recibir": True}).json() == {"recibir": True}
    correr(AHORA + timedelta(days=14))
    assert len(c.resend.entregados) == 2 and _llave(c.resend.entregados[1]) == (negocio, llave)


def test_si_se_da_de_baja_antes_de_que_salga_no_sale(c):
    reservar(armar(), bsas(LUNES, "11:00"))
    avisos.anotar_resumenes(ahora=AHORA)
    with sesion() as s:
        s.get(Negocio, "sonrisas").resumen_baja = AHORA
        s.commit()
    avisos.despachar(ahora=AHORA)
    assert c.resend.entregados == [] and envios() == [("sonrisas", "sin_efecto")]


def test_la_baja_con_una_llave_que_no_es_da_404_y_no_dice_nada(c):
    reservar(armar(), bsas(LUNES, "11:00"))
    armar("otro")
    correr()
    _, llave = _llave(c.resend.entregados[0])
    respuestas = [c.post(f"/api/reservas/negocios/{negocio}/resumen", json={"llave": clave, "recibir": False})
                  for negocio, clave in (("sonrisas", "x" * 32), ("sonrisas", ""), ("otro", llave), ("no-existe", llave),
                                         ("sonrisas", "ñ" * 32))]
    assert [r.status_code for r in respuestas] == [404] * 5
    assert len({r.text for r in respuestas}) == 1
    with sesion() as s:
        assert set(s.scalars(select(Negocio.resumen_baja))) == {None}


def test_sin_la_direccion_de_la_web_no_sale_porque_no_habria_como_darse_de_baja(c, monkeypatch):
    monkeypatch.delenv("RESERVAS_WEB_URL")
    reservar(armar(), bsas(LUNES, "11:00"))
    correr()
    assert c.resend.entregados == [] and envios() == []


# --- El horario del mostrador, en el alta ---


def test_el_mostrador_se_carga_en_el_alta(c):
    from .test_alta import BASE, _crear, _para_editar, datos

    ficha = _crear(c)
    assert ficha["mostrador"] == {"desde": "09:00", "hasta": "19:00", "dias": [0, 1, 2, 3, 4]}
    otro = {"desde": "08:30", "hasta": "20:00", "dias": [0, 1, 2, 3, 4, 5]}
    ruta = f"{BASE}/{ficha['negocio_id']}"
    assert c.put(ruta, json=_para_editar(ficha, mostrador=otro), headers=PANEL).json()["mostrador"] == otro
    # Sin mandarlo (una pantalla vieja), queda como estaba.
    assert c.put(ruta, json=_para_editar(ficha), headers=PANEL).json()["mostrador"] == otro
    for malo in ({"desde": "19:00", "hasta": "9:00", "dias": [0]}, {"desde": "19:00", "hasta": "09:00", "dias": [0]},
                 {"desde": "09:00", "hasta": "19:00", "dias": []}, {"desde": "09:00", "hasta": "19:00", "dias": [7]},
                 {"desde": "09:00", "hasta": "19:00", "dias": [1, 1]}):
        assert c.post(BASE, json=datos(mostrador=malo), headers=PANEL).status_code == 422, malo
