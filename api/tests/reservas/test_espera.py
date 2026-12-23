"""Mejora 3: la lista de espera que rellena cancelaciones (espera.py).

Si no hay turno, la persona se anota (por un agente o por la web). Cuando un turno queda libre (una cancelación, una
retención que venció, un horario que el dueño libera o un día que vuelve a abrir) se le ofrece a la primera de la
lista: el turno queda retenido 20 minutos para ella, con el mecanismo de siempre (reservas.ocupar_bloques), y le llega
un mail con el link para tomarlo. Si no lo toma, pasa a la siguiente.

Lo que cuidan estos tests: el orden de llegada, la ventana, la oferta que vence, el pago que llega tarde, las carreras
(dos cancelaciones a la vez, quien reserva por otro lado, el pago que llega justo cuando vence), el interruptor
RESERVAS_SOLO_DEMO, el tope de 3, la baja, los negocios de prueba y desactivados y los bloqueos del dueño.
"""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import (accesos, avisos, bloqueos, disponibilidad, espera, mensajes, metricas, pagos_mp, reservas,
                          retencion, semilla)
from app.reservas.disponibilidad import DatoInvalido, NoExiste, armar_horario_id
from app.reservas.modelos import Bloque, Envio, Espera, Negocio, Pago, Reserva, Servicio

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, MAR, MARTES, bsas
from .mp_falso import conectar

WEB = "https://aparece.com.ar"
DEMO_EMAIL = "probador@ejemplo.com.ar"
ANA = ("Ana Pérez", "ana.perez@correo.com.ar", "11 5555-0001")
BEA = ("Bea Gómez", "bea.gomez@correo.com.ar", "11 5555-0002")
CARO = ("Caro Díaz", "caro.diaz@correo.com.ar", None)
OFERTA = timedelta(minutes=espera.MINUTOS_OFERTA)


@pytest.fixture()
def c(mp, resend, monkeypatch):
    """Un consultorio real que atiende los lunes de 9 a 10 (dos turnos de 30 minutos) y los martes de 9 a 9:30, con los
    mails andando y Mercado Pago conectado. «Control» no pide seña; «Consulta» pide $5.000. El lunes 14/12 está lleno:
    los dos turnos son de «Control», confirmados. El reloj, quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("RESERVAS_WEB_URL", WEB)
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", DEMO_EMAIL)
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas", email="turnos@sonrisas.com.ar", telefono="221 555-0000")
        dra = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "10:00"), (MAR, "9:00", "9:30")))
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        s.commit()
        datos = SimpleNamespace(id=neg.id, dra=dra.id, control=control.id, consulta=consulta.id, mp=mp, resend=resend)
    conectar(mp, datos.id, "123456789", ahora=AHORA)
    datos.nueve = llenar(datos, "9:00", "Uno Primero", "11 4444-0001")
    datos.nueve_y_media = llenar(datos, "9:30", "Dos Segundo", "11 4444-0002")
    return datos


def llenar(c, hora, nombre, telefono, servicio="control", dia=LUNES, ahora=AHORA):
    """Una reserva sin seña (confirmada) en ese horario. Devuelve su número."""
    horario = armar_horario_id(getattr(c, servicio), c.dra, bsas(dia, hora))
    return reservas.retener(horario, nombre, telefono, canal="web", ahora=ahora).reserva_id


def anotar(c, quien=ANA, servicio="control", desde=LUNES, hasta=LUNES, ahora=AHORA, canal="claude"):
    """Se anota y confirma con su código, sin gastar un mail. Devuelve la espera guardada (con su id y su llave)."""
    nombre, email, telefono = quien
    return anotar_en(c.id, getattr(c, servicio, servicio), nombre, email, telefono, desde, hasta, ahora=ahora,
                     canal=canal)


def anotar_en(negocio_id, servicio_id, nombre, email, telefono=None, desde=LUNES, hasta=LUNES, ahora=AHORA,
              canal="claude"):
    espera.anotar(negocio_id, servicio_id, desde.isoformat(), hasta.isoformat(), nombre, email, telefono, canal=canal,
                  ahora=ahora)
    codigo = accesos.nuevo()
    with sesion() as s:
        e = s.scalars(select(Espera).where(Espera.casilla == avisos.buzon(email), Espera.servicio_id == servicio_id)
                      .order_by(Espera.orden.desc()).limit(1)).one()
        accesos.guardar_de_espera(s, e.id, codigo, ahora + avisos.PLAZO_PARA_CONFIRMAR)
        s.commit()
    espera.confirmar_email(e.id, codigo, ahora=ahora)
    return SimpleNamespace(espera_id=e.id, llave=e.baja_llave, link_baja=mensajes.link_de_baja_de_espera(e.id, e.baja_llave))


def cancelar(c, reserva_id, ahora=AHORA):
    return reservas.cancelar_por_el_negocio(reserva_id, negocio_id=c.id, ahora=ahora)


def ofertas(espera_id=None):
    """Las reservas que nacieron de una oferta, en orden."""
    with sesion() as s:
        consulta = select(Reserva).where(Reserva.espera_id.is_not(None)).order_by(Reserva.creado, Reserva.id)
        if espera_id:
            consulta = consulta.where(Reserva.espera_id == espera_id)
        return s.scalars(consulta).all()


def estado(espera_id):
    with sesion() as s:
        return s.get(Espera, espera_id).estado


def codigo_del_mail(entregado):
    """(número de reserva, código) del link del mail de la oferta."""
    encontrado = re.search(r"/reservar/\?n=[A-Za-z0-9_-]+#o=([A-Za-z0-9]+)&c=([A-Za-z0-9_-]{32})", entregado.texto)
    assert encontrado, entregado.texto
    return encontrado.group(1), encontrado.group(2)


# --- Anotarse ---


def test_anotarse_guarda_solo_lo_que_hace_falta_y_no_devuelve_nada_de_lo_guardado(c):
    anotada = espera.anotar(c.id, c.control, LUNES.isoformat(), LUNES.isoformat(), *ANA, canal="claude", ahora=AHORA)
    assert set(anotada.model_dump()) == {
        "estado", "negocio", "servicio", "desde", "hasta", "minutos_para_tomarlo", "horas_para_confirmar", "email",
        "telefono", "avisa", "proximo_paso", "avisos"}
    assert anotada.estado == "pendiente" and anotada.horas_para_confirmar == 24
    assert anotada.desde == LUNES and anotada.hasta == LUNES
    assert anotada.email == "a***@correo.com.ar" and anotada.telefono.endswith("0001")
    assert anotada.minutos_para_tomarlo == 20
    with sesion() as s:
        [fila] = s.scalars(select(Espera)).all()
        assert (fila.estado, fila.pendiente_hasta) == ("pendiente", AHORA + timedelta(hours=24))
        assert (fila.negocio_id, fila.servicio_id, fila.origen) == (c.id, c.control, "claude")
        assert fila.desde == bsas(LUNES) and fila.hasta == bsas(MARTES)
        assert fila.nombre == "Ana Pérez" and fila.email == ANA[1] and fila.telefono == "+5491155550001"
        # Sin campos de texto libre: lo único que escribe la persona es nombre, email y teléfono.
        columnas = {columna.name for columna in Espera.__table__.columns}
        assert columnas == {"id", "creado", "negocio_id", "servicio_id", "desde", "hasta", "nombre", "email", "casilla",
                            "telefono", "estado", "pendiente_hasta", "confirmada", "orden", "origen", "baja_llave",
                            "datos_borrados"}


def test_el_email_es_obligatorio_y_el_telefono_no(c):
    sin_telefono = anotar(c, CARO)
    with sesion() as s:
        assert s.get(Espera, sin_telefono.espera_id).telefono == ""
    with pytest.raises(DatoInvalido, match="email"):
        anotar(c, ("Ana Pérez", None, "11 5555-0001"))
    with pytest.raises(DatoInvalido, match="email"):
        anotar(c, ("Ana Pérez", "", "11 5555-0001"))


def test_no_se_anota_si_hay_horarios_libres_en_esos_dias(c):
    """La lista es para cuando no hay turno: si hay, se reserva."""
    with pytest.raises(espera.HayHorarios, match="hay horarios libres"):
        anotar(c, desde=LUNES, hasta=MARTES)  # el martes a las 9 está libre
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Espera)) == 0


@pytest.mark.parametrize("desde, hasta, error", [
    (LUNES - timedelta(days=7), LUNES - timedelta(days=6), "ya pasaron"),
    (MARTES, LUNES, "anterior"),
    (LUNES + timedelta(days=60), LUNES + timedelta(days=61), "tan adelante"),
])
def test_la_ventana_tiene_que_ser_de_dias_que_se_pueden_reservar(c, desde, hasta, error):
    with pytest.raises(DatoInvalido, match=error):
        anotar(c, desde=desde, hasta=hasta)


def test_el_pedido_repetido_no_anota_dos_veces(c):
    primera = anotar(c)
    otra_vez = anotar(c)
    assert otra_vez.espera_id == primera.espera_id  # la única que hay (qué se responde: test_espera_segura.py)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Espera)) == 1


def test_tope_de_tres_esperas_activas_por_email_o_telefono(c):
    """Cuenta la casilla (sin mayúsculas, sin «+algo» y, en Gmail, sin puntos) y el teléfono, lo que coincida."""
    with sesion() as s:
        neg = s.get(Negocio, c.id)
        otros = [A.servicio(s, neg, f"Servicio {n}", 30).id for n in range(4)]
        s.commit()
    gmail = ("Ana Pérez", "ana.perez@gmail.com", None)
    for n, email in enumerate(("ana.perez@gmail.com", "AnaPerez+turnos@Gmail.com", "a.n.a.perez@googlemail.com")):
        espera.anotar(c.id, otros[n], LUNES.isoformat(), LUNES.isoformat(), gmail[0], email, None, canal="web",
                      ahora=AHORA)
    with pytest.raises(espera.LimiteDeEsperas, match="3"):
        espera.anotar(c.id, otros[3], LUNES.isoformat(), LUNES.isoformat(), gmail[0], "anaperez@gmail.com", None,
                      canal="web", ahora=AHORA)
    # Con otro email pero el mismo teléfono, lo mismo.
    for n in range(3):
        espera.anotar(c.id, otros[n], LUNES.isoformat(), LUNES.isoformat(), "Bea Gómez", f"bea{n}@correo.com.ar",
                      "11 5555-0002", canal="web", ahora=AHORA)
    with pytest.raises(espera.LimiteDeEsperas):
        espera.anotar(c.id, otros[3], LUNES.isoformat(), LUNES.isoformat(), "Bea Gómez", "otra@correo.com.ar",
                      "11 5555-0002", canal="web", ahora=AHORA)
    # Una que se da de baja deja lugar.
    with sesion() as s:
        una = s.scalars(select(Espera).where(Espera.casilla == "anaperez@gmail.com").limit(1)).one()
        llave, una_id = una.baja_llave, una.id
    espera.dar_de_baja(una_id, llave, ahora=AHORA)
    espera.anotar(c.id, otros[3], LUNES.isoformat(), LUNES.isoformat(), gmail[0], "anaperez@gmail.com", None,
                  canal="web", ahora=AHORA)


def test_vence_sola_al_terminar_la_ventana(c):
    anotada = anotar(c)
    cancelar(c, c.nueve, ahora=bsas(LUNES, "8:30"))  # a media hora del turno ya no se ofrece: no da el tiempo
    assert ofertas() == [] and estado(anotada.espera_id) == "activa"
    despues = bsas(MARTES, "0:01")
    # Pasados sus días ya no cuenta (ni para las ofertas ni para el tope), aunque la tarea todavía no haya corrido.
    assert espera.ofrecer(c.id, ahora=despues) == 0
    with sesion() as s:
        assert espera.recuperados(s, c.id, despues).esperando == 0
    assert espera.tarea_periodica(ahora=despues)["vencidas"] == 1
    assert estado(anotada.espera_id) == "vencida"


# --- La oferta ---


def test_el_turno_que_se_libera_se_le_ofrece_a_la_primera_de_la_lista(c):
    """Orden de llegada: Ana se anotó antes que Bea. El turno queda retenido 20 minutos para Ana con el mecanismo de
    siempre (los bloques de res_bloques son de su reserva) y el mail sale después del commit."""
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    momento = AHORA + timedelta(minutes=5)
    cancelar(c, c.nueve, ahora=momento)

    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and oferta.estado == "retenida"
    assert oferta.vence == momento + OFERTA and oferta.inicio == bsas(LUNES, "9:00")
    assert (oferta.cliente_nombre, oferta.cliente_email, oferta.origen) == ("Ana Pérez", ANA[1], "claude")
    assert estado(ana.espera_id) == "ofrecida" and estado(bea.espera_id) == "activa"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Bloque).where(Bloque.reserva_id == oferta.id)) == 6
        [envio] = s.scalars(select(Envio).where(Envio.tipo == "espera_oferta")).all()
        assert (envio.estado, envio.destinatario, envio.reserva_id, envio.caduca) == \
            ("pendiente", "persona", oferta.id, oferta.vence)
    # Mientras está ofrecido no lo ve nadie más.
    libres = disponibilidad.consultar_horarios(c.id, c.control, LUNES.isoformat(), LUNES.isoformat(), ahora=momento)
    assert libres.horarios == []

    assert c.resend.entregados == []  # nada salió adentro de la transacción
    avisos.despachar(ahora=momento)
    [mail] = [m for m in c.resend.entregados if m.para == ANA[1]]
    assert "Se liberó un turno" in mail.asunto and "9:00" in mail.texto and "Control" in mail.texto
    reserva_id, codigo = codigo_del_mail(mail)
    assert reserva_id == oferta.id
    assert f"{WEB}/reservar/espera/?e={ana.espera_id}#k=" in mail.texto  # cómo salir de la lista
    assert "20:25" in mail.texto  # hasta cuándo se lo guardan (hora de Argentina)


def test_a_quien_ya_no_le_puede_salir_un_mail_hoy_no_se_le_guarda_el_turno(c, monkeypatch):
    """El tope de mails por dirección (avisos.TOPE_POR_DIRECCION): si Ana ya lo gastó, el mail de la oferta no le
    saldría a tiempo. El turno no se le guarda 20 minutos sin que se entere: va a Bea, y Ana sigue en la lista."""
    monkeypatch.setattr(avisos, "TOPE_POR_DIRECCION", 1)
    horario = armar_horario_id(c.control, c.dra, bsas(MARTES, "9:00"))
    reservas.retener(horario, ANA[0], ANA[2], ANA[1], canal="web", ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    assert [m.para for m in c.resend.entregados if m.para == ANA[1]] == [ANA[1]]  # su confirmación: ya gastó el tope
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    cancelar(c, c.nueve, ahora=AHORA + timedelta(minutes=5))
    [oferta] = ofertas()
    assert oferta.espera_id == bea.espera_id and estado(ana.espera_id) == "activa"
    # Sin el tope gastado, lo que se libere es para Ana, que sigue primera.
    monkeypatch.setattr(avisos, "TOPE_POR_DIRECCION", 5)
    cancelar(c, c.nueve_y_media, ahora=AHORA + timedelta(minutes=6))
    assert [o.espera_id for o in ofertas()] == [bea.espera_id, ana.espera_id]


def test_el_aviso_muestra_la_politica_de_cancelacion_como_antes_de_pagar(c):
    from app.reservas import politica

    with sesion() as s:
        politica.guardar(s, c.id, politica.DatosDePolitica(horas_aviso=24, sena_descuenta=True, tolerancia_minutos=10),
                         AHORA)
        s.commit()
    anotada = anotar(c, servicio="consulta", desde=LUNES, hasta=LUNES)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    [oferta] = ofertas(anotada.espera_id)
    with sesion() as s:
        vigente = politica.de(s, c.id)
    assert vigente.cargada and "24 horas" in vigente.texto
    assert oferta.politica_texto == vigente.texto and oferta.politica_version == vigente.version
    [mail] = [m for m in c.resend.entregados if m.para == ANA[1]]
    assert vigente.texto in mail.texto and "$5.000" in mail.texto


def test_una_ventana_que_no_entra_no_recibe_la_oferta(c):
    """Bea espera el martes: lo que se libera el lunes no es para ella."""
    llenar(c, "9:00", "Tres Tercero", "11 4444-0003", dia=MARTES)  # se llena el martes para poder anotarse
    bea = anotar(c, BEA, desde=MARTES, hasta=MARTES)
    cancelar(c, c.nueve)
    assert ofertas() == [] and estado(bea.espera_id) == "activa"
    libres = disponibilidad.consultar_horarios(c.id, c.control, LUNES.isoformat(), LUNES.isoformat(), ahora=AHORA)
    assert [h.inicio.strftime("%H:%M") for h in libres.horarios] == ["09:00"]  # quedó libre para cualquiera


def test_muchas_esperas_a_las_que_no_les_sirve_no_tapan_a_la_que_viene_despues(c, monkeypatch):
    """La lista se lee entera, de a tandas: tres personas que esperan el martes no tapan a Ana, que llegó cuarta y
    espera el lunes."""
    monkeypatch.setattr(espera, "ESPERAS_POR_TANDA", 2)
    llenar(c, "9:00", "Tres Tercero", "11 4444-0003", dia=MARTES)
    del_martes = [anotar(c, (f"Persona {letra}", f"persona.{letra}@correo.com.ar", None), desde=MARTES, hasta=MARTES)
                  for letra in "abc"]
    ana = anotar(c)
    cancelar(c, c.nueve)
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and estado(ana.espera_id) == "ofrecida"
    assert {estado(e.espera_id) for e in del_martes} == {"activa"}


def test_otro_servicio_no_recibe_la_oferta(c):
    """La espera es de un servicio: lo que no entra en lo que dura ese servicio no se le ofrece."""
    with sesion() as s:
        largo = A.servicio(s, s.get(Negocio, c.id), "Tratamiento largo", 60).id
        s.commit()
    anotada = anotar_en(c.id, largo, *ANA)
    cancelar(c, c.nueve)  # se liberan 30 minutos: el de 60 no entra
    assert ofertas() == [] and estado(anotada.espera_id) == "activa"
    cancelar(c, c.nueve_y_media)  # ahora sí hay una hora entera
    [oferta] = ofertas()
    assert oferta.espera_id == anotada.espera_id and oferta.fin - oferta.inicio == timedelta(minutes=60)


def test_la_oferta_que_vence_pasa_a_la_siguiente(c):
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    momento = AHORA + timedelta(minutes=5)
    cancelar(c, c.nueve, ahora=momento)
    [de_ana] = ofertas()

    # A los 19 minutos todavía es de Ana.
    espera.tarea_periodica(ahora=momento + OFERTA - timedelta(minutes=1))
    assert [o.espera_id for o in ofertas()] == [ana.espera_id]

    vencio = momento + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=vencio)
    de_ana, de_bea = ofertas()
    assert de_ana.estado == "vencida" and de_bea.espera_id == bea.espera_id and de_bea.estado == "retenida"
    assert de_bea.vence == vencio + OFERTA
    # Ana sigue en la lista para otros turnos, pero ese no se le ofrece de nuevo.
    assert estado(ana.espera_id) == "activa" and estado(bea.espera_id) == "ofrecida"

    # Bea tampoco lo toma: no queda nadie, el turno vuelve a estar libre para cualquiera y no hay más ofertas.
    despues = vencio + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=despues)
    espera.tarea_periodica(ahora=despues + timedelta(minutes=2))
    assert len(ofertas()) == 2
    libres = disponibilidad.consultar_horarios(c.id, c.control, LUNES.isoformat(), LUNES.isoformat(), ahora=despues)
    assert [h.inicio.strftime("%H:%M") for h in libres.horarios] == ["09:00"]
    # Si se libera otro, a Ana (la primera) sí se le ofrece.
    cancelar(c, c.nueve_y_media, ahora=despues)
    assert [(o.espera_id, o.inicio) for o in ofertas()][-1] == (ana.espera_id, bsas(LUNES, "9:30"))


def test_una_retencion_comun_que_vence_tambien_se_ofrece(c):
    """Alguien empezó a reservar con seña y no pagó: cuando vence, el turno va a la lista."""
    cancelar(c, c.nueve)  # todavía no hay nadie en la lista: queda libre
    horario = armar_horario_id(c.consulta, c.dra, bsas(LUNES, "9:00"))
    retenida = pagos_mp.reservar(horario, "Tres Tercero", "11 4444-0003", canal="web", ahora=AHORA)
    assert retenida.estado == "retenida"
    ana = anotar(c)
    espera.tarea_periodica(ahora=AHORA + timedelta(minutes=10))
    assert ofertas() == []  # sigue retenida para quien está pagando
    espera.tarea_periodica(ahora=AHORA + timedelta(minutes=16))
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id
    with sesion() as s:
        assert s.get(Reserva, retenida.reserva_id).estado == "vencida"


# --- Tomar la oferta ---


def mail_de_oferta(c):
    """El último mail de «se liberó un turno» que salió."""
    return [m for m in c.resend.entregados if "liberó" in m.asunto][-1]


def tomar(c, mail=None, telefono=None, ahora=AHORA):
    reserva_id, codigo = codigo_del_mail(mail or mail_de_oferta(c))
    return pagos_mp.tomar_oferta(reserva_id, codigo, telefono, ahora=ahora), reserva_id, codigo


def test_sin_sena_la_oferta_se_toma_con_el_link_y_queda_confirmada_por_el_camino_de_siempre(c):
    ana = anotar(c)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    [oferta] = ofertas()
    momento = AHORA + timedelta(minutes=3)
    tomada, _, codigo = tomar(c, ahora=momento)

    assert tomada.estado == "confirmada" and tomada.reserva_id != oferta.id
    assert tomada.inicio == bsas(LUNES, "9:00") and tomada.cliente.nombre == "Ana Pérez"
    assert estado(ana.espera_id) == "reservo"
    with sesion() as s:
        nueva = s.get(Reserva, tomada.reserva_id)
        assert nueva.espera_id == ana.espera_id and nueva.confirmada_en == momento and nueva.origen == "claude"
        # Lo que la retenía dejó el lugar: los bloques son de la reserva confirmada.
        assert s.get(Reserva, oferta.id).estado == "vencida"
        assert {b.reserva_id for b in s.scalars(select(Bloque).where(Bloque.recurso_id == c.dra,
                                                                     Bloque.inicio == bsas(LUNES, "9:00")))} == {nueva.id}
        # Los avisos de un turno confirmado, como en cualquier reserva sin seña.
        assert {(e.tipo, e.destinatario) for e in s.scalars(select(Envio).where(Envio.reserva_id == nueva.id))} == \
            {("reserva_confirmada", "negocio"), ("reserva_confirmada", "persona")}
    # El mismo código del mail sirve para ver y cancelar el turno.
    assert reservas.ver_reserva(tomada.reserva_id, codigo=codigo, ahora=momento).estado == "confirmada"
    # Tocar dos veces no hace otra reserva.
    otra_vez, _, _ = tomar(c, ahora=momento + timedelta(seconds=5))
    assert otra_vez.reserva_id == tomada.reserva_id and otra_vez.ya_existia


def test_sin_telefono_la_oferta_lo_pide_al_tomarla(c):
    caro = anotar(c, CARO)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    with pytest.raises(DatoInvalido, match="teléfono"):
        tomar(c)
    assert estado(caro.espera_id) == "ofrecida"
    tomada, _, _ = tomar(c, telefono="11 5555-0003")
    assert tomada.estado == "confirmada" and tomada.cliente.telefono.endswith("0003")


def test_con_otro_codigo_no_se_toma_ni_se_sabe_nada(c):
    anotar(c)
    cancelar(c, c.nueve)
    [oferta] = ofertas()
    with pytest.raises(NoExiste):
        pagos_mp.tomar_oferta(oferta.id, "x" * 20 + "abcdefghijkl", None, ahora=AHORA)
    # Una reserva que no nació de una oferta no se toma por acá, aunque el código sea el suyo.
    with pytest.raises(NoExiste):
        pagos_mp.tomar_oferta(c.nueve_y_media, "Zx9" * 10 + "Qw", None, ahora=AHORA)
    assert ofertas()[0].estado == "retenida"


def test_con_sena_tomar_la_oferta_da_el_link_de_pago_y_solo_el_pago_confirma(c):
    ana = anotar(c, servicio="consulta")
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    momento = AHORA + timedelta(minutes=2)
    tomada, reserva_id, _ = tomar(c, ahora=momento)

    [oferta] = ofertas()
    assert tomada.reserva_id == oferta.id == reserva_id and tomada.estado == "retenida"
    assert tomada.falta_pagar_sena and tomada.link_pago and tomada.servicio.sena == 5000
    assert tomada.pago_hasta == (AHORA + OFERTA - reservas.MARGEN_DEL_LINK)
    assert estado(ana.espera_id) == "ofrecida"  # tomarla no la confirma
    # La preferencia se creó con el token del negocio y sin comisión (regla 1).
    [preferencia] = c.mp.preferencias.values()
    assert preferencia["cuerpo"]["external_reference"] == oferta.id and preferencia["cuerpo"]["marketplace_fee"] == 0
    assert preferencia["usuario"] == "123456789"  # la cuenta del negocio
    # Pedirlo de nuevo devuelve el mismo link.
    otra_vez, _, _ = tomar(c, ahora=momento + timedelta(seconds=10))
    assert otra_vez.link_pago == tomada.link_pago and len(c.mp.preferencias) == 1

    assert reservas.registrar_pago(oferta.id, "pago-1", monto=5000, pagado=momento, ahora=momento) == "confirmada"
    assert estado(ana.espera_id) == "reservo"
    with sesion() as s:
        assert s.get(Reserva, oferta.id).estado == "confirmada"


def test_ninguna_ruta_ni_tool_confirma_una_oferta_con_sena_sin_el_pago(c):
    """Aunque alguien mande el pedido de «tomar» mil veces: con seña, lo único que confirma es el pago verificado."""
    anotar(c, servicio="consulta")
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    for _ in range(3):
        tomada, reserva_id, _ = tomar(c)
        assert tomada.estado == "retenida"
    with sesion() as s:
        assert s.get(Reserva, reserva_id).confirmada_en is None
        assert s.scalar(select(func.count()).select_from(Pago).where(Pago.estado == "aprobado")) == 0


# --- Carreras ---


def test_pago_tardio_de_una_oferta_vencida_va_a_pago_sin_turno(c):
    """Ana no pagó a tiempo y el turno pasó a Bea. Si el pago de Ana entra después, no hay turno para ella: queda
    pago_sin_turno y se avisa al negocio para que devuelva, por el camino que ya existía."""
    ana, bea = anotar(c, servicio="consulta"), anotar(c, BEA, servicio="consulta", ahora=AHORA + timedelta(minutes=1))
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    tomar(c)  # Ana pidió el link de pago
    vencio = AHORA + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=vencio)
    de_ana, de_bea = ofertas()
    assert de_bea.espera_id == bea.espera_id

    tarde = vencio + timedelta(minutes=1)
    assert reservas.registrar_pago(de_ana.id, "pago-tarde", monto=5000, pagado=tarde, ahora=tarde) == "pago_sin_turno"
    with sesion() as s:
        assert s.get(Reserva, de_ana.id).estado == "vencida" and s.get(Reserva, de_bea.id).estado == "retenida"
        assert s.scalar(select(Pago.estado).where(Pago.mp_payment_id == "pago-tarde")) == "pago_sin_turno"
        assert s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == "pago_sin_turno")) == 1
    assert estado(ana.espera_id) == "activa"


def test_pago_tardio_con_el_turno_todavia_libre_confirma_y_cuenta_como_recuperado(c):
    """No había nadie más en la lista: el turno seguía libre y el pago que llega tarde lo confirma, como siempre."""
    ana = anotar(c, servicio="consulta")
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    tomar(c)
    vencio = AHORA + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=vencio)
    [oferta] = ofertas()
    assert oferta.estado == "vencida" and estado(ana.espera_id) == "activa"
    assert reservas.registrar_pago(oferta.id, "pago-tarde", monto=5000, pagado=vencio, ahora=vencio) == "confirmada"
    assert estado(ana.espera_id) == "reservo"


def test_el_pago_que_llega_justo_cuando_vence_no_deja_dos_duenos(c):
    """La oferta vence y, a la vez, entra el pago y corre la tarea que la pasa a la siguiente. Gane quien gane, el
    turno queda de una sola persona: o Ana confirmada (y Bea sigue esperando) o Bea con la oferta y Ana pago_sin_turno."""
    ana, bea = anotar(c, servicio="consulta"), anotar(c, BEA, servicio="consulta", ahora=AHORA + timedelta(minutes=1))
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    tomar(c)
    [de_ana] = ofertas()
    justo = AHORA + OFERTA + timedelta(milliseconds=1)
    barrera = threading.Barrier(2)

    def pagar():
        barrera.wait()
        return reservas.registrar_pago(de_ana.id, "pago-justo", monto=5000, pagado=AHORA + OFERTA - timedelta(minutes=3),
                                       ahora=justo)

    def pasar():
        barrera.wait()
        return espera.tarea_periodica(ahora=justo)

    with ThreadPoolExecutor(2) as hilos:
        pago, _ = [tarea.result() for tarea in (hilos.submit(pagar), hilos.submit(pasar))]
    espera.tarea_periodica(ahora=justo)
    with sesion() as s:
        vivos = s.scalars(select(Reserva).where(Reserva.inicio == bsas(LUNES, "9:00"), Reserva.recurso_id == c.dra,
                                                reservas._viva(justo))).all()
        duenos = {b.reserva_id for b in s.scalars(select(Bloque).where(Bloque.recurso_id == c.dra,
                                                                       Bloque.inicio == bsas(LUNES, "9:00")))}
    assert len(vivos) == 1 and duenos == {vivos[0].id}
    if pago == "confirmada":
        assert vivos[0].id == de_ana.id and estado(ana.espera_id) == "reservo" and estado(bea.espera_id) == "activa"
    else:
        assert pago == "pago_sin_turno" and vivos[0].espera_id == bea.espera_id


def test_dos_cancelaciones_a_la_vez_no_hacen_dos_ofertas_a_la_misma_persona(c):
    """Se liberan dos turnos en el mismo momento y hay una sola persona esperando: recibe una oferta, no dos."""
    ana = anotar(c)
    barrera = threading.Barrier(2)

    def cancelar_una(reserva_id):
        barrera.wait()
        cancelar(c, reserva_id)

    with ThreadPoolExecutor(2) as hilos:
        for tarea in [hilos.submit(cancelar_una, r) for r in (c.nueve, c.nueve_y_media)]:
            tarea.result()
    espera.tarea_periodica(ahora=AHORA)
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and estado(ana.espera_id) == "ofrecida"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == "espera_oferta")) == 1


def test_dos_cancelaciones_a_la_vez_con_dos_en_la_lista_dan_una_oferta_a_cada_una(c):
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    barrera = threading.Barrier(2)

    def cancelar_una(reserva_id):
        barrera.wait()
        cancelar(c, reserva_id)

    with ThreadPoolExecutor(2) as hilos:
        for tarea in [hilos.submit(cancelar_una, r) for r in (c.nueve, c.nueve_y_media)]:
            tarea.result()
    espera.tarea_periodica(ahora=AHORA)
    hechas = ofertas()
    assert sorted(o.espera_id for o in hechas) == sorted([ana.espera_id, bea.espera_id])
    assert {o.inicio for o in hechas} == {bsas(LUNES, "9:00"), bsas(LUNES, "9:30")}  # un turno distinto a cada una
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == "espera_oferta")) == 2


def test_quien_reserva_por_otro_lado_mientras_tiene_la_oferta_no_rompe_nada(c):
    """Ana tiene el turno de las 9:00 ofrecido y, por su cuenta, reserva el de las 9:30 que se liberó después. Se queda
    con el que reservó; la oferta sigue su plazo y, si no la toma, pasa a Bea."""
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    cancelar(c, c.nueve)
    [de_ana] = ofertas()
    with sesion() as s:  # se libera el de las 9:30 sin pasar por la lista (así Ana lo puede reservar directo)
        s.execute(Bloque.__table__.delete().where(Bloque.reserva_id == c.nueve_y_media))
        s.get(Reserva, c.nueve_y_media).estado = "cancelada"
        s.commit()
    propia = llenar(c, "9:30", ANA[0], ANA[2])
    with sesion() as s:
        assert s.get(Reserva, propia).estado == "confirmada" and s.get(Reserva, propia).espera_id is None
        assert s.get(Reserva, de_ana.id).estado == "retenida"
    # El horario ofrecido no se puede reservar por otro lado: es de la oferta hasta que vence.
    with pytest.raises(reservas.HorarioOcupado):
        llenar(c, "9:00", "Otra Persona", "11 4444-0009")
    espera.tarea_periodica(ahora=AHORA + OFERTA + timedelta(seconds=1))
    assert [o.espera_id for o in ofertas()] == [ana.espera_id, bea.espera_id]


def test_la_persona_puede_rechazar_la_oferta_y_pasa_a_la_siguiente_enseguida(c):
    """Con el código del mail se cancela, como cualquier reserva: el turno no espera los 20 minutos."""
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    reserva_id, codigo = codigo_del_mail(mail_de_oferta(c))
    reservas.cancelar(reserva_id, codigo=codigo, ahora=AHORA + timedelta(minutes=1))
    assert [o.espera_id for o in ofertas()] == [ana.espera_id, bea.espera_id]
    assert estado(ana.espera_id) == "activa" and estado(bea.espera_id) == "ofrecida"


# --- Los bloqueos del dueño ---


def test_lo_que_el_dueno_ocupo_no_se_ofrece_y_lo_que_libera_si(c):
    cancelar(c, c.nueve)  # sin nadie en la lista: queda libre
    ocupado = bloqueos.ocupar(c.id, dia=LUNES, hora="09:00", duracion_minutos=30, rotulo="telefono", ahora=AHORA)
    ana = anotar(c)  # con el horario ocupado por el dueño no hay turno: se puede anotar
    espera.tarea_periodica(ahora=AHORA)
    assert ofertas() == []  # ocupado por el dueño: no es de la lista

    bloqueos.liberar(ocupado.id, negocio_id=c.id)
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and oferta.inicio == bsas(LUNES, "9:00")


def test_un_dia_que_el_dueno_cerro_no_se_ofrece_y_cuando_lo_abre_si(c):
    cierre = bloqueos.cerrar(c.id, desde=LUNES, ahora=AHORA).cierre
    ana = anotar(c)
    cancelar(c, c.nueve)  # se cancela un turno de un día cerrado
    espera.tarea_periodica(ahora=AHORA)
    assert ofertas() == []

    bloqueos.abrir(cierre.id, negocio_id=c.id)
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id


def test_el_dueno_no_puede_ocupar_encima_de_una_oferta_y_el_mensaje_lo_explica(c):
    anotar(c)
    cancelar(c, c.nueve)
    with pytest.raises(reservas.HorarioOcupado, match="lista de espera"):
        bloqueos.ocupar(c.id, dia=LUNES, hora="09:00", duracion_minutos=30, ahora=AHORA)


# --- El interruptor, el demo, los de prueba y los desactivados ---


def test_con_el_interruptor_cerrado_un_negocio_real_no_tiene_lista_de_espera(c, monkeypatch):
    """RESERVAS_SOLO_DEMO en 1 (o sin la variable): nada de esto tiene efecto en un negocio real. No se anota nadie y,
    si alguien quedó anotado de antes, no se le retiene ningún turno ni se le manda nada."""
    de_antes = anotar(c)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    with pytest.raises(espera.SinListaDeEspera):
        anotar(c, BEA)
    cancelar(c, c.nueve)
    espera.tarea_periodica(ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    assert ofertas() == [] and estado(de_antes.espera_id) == "activa"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Espera)) == 1
        assert s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == "espera_oferta")) == 0
    assert [m for m in c.resend.entregados if "liberó" in m.asunto] == []
    libres = disponibilidad.consultar_horarios(c.id, c.control, LUNES.isoformat(), LUNES.isoformat(), ahora=AHORA)
    assert len(libres.horarios) == 1  # el turno quedó libre para cualquiera, como antes de esta mejora

    monkeypatch.delenv("RESERVAS_SOLO_DEMO")
    with pytest.raises(espera.SinListaDeEspera):
        anotar(c, BEA)


def test_sin_mails_configurados_tampoco_hay_lista(c, monkeypatch):
    monkeypatch.delenv("RESERVAS_MAIL_PROVEEDOR")
    with pytest.raises(espera.SinListaDeEspera):
        anotar(c)
    monkeypatch.setenv("RESERVAS_MAIL_PROVEEDOR", "resend")
    monkeypatch.delenv("RESERVAS_WEB_URL")  # sin la web, el mail no tendría link para tomar el turno
    with pytest.raises(espera.SinListaDeEspera):
        anotar(c)


@pytest.fixture()
def demo(c, monkeypatch):
    """El Consultorio Demo de la semilla, con el interruptor cerrado como en Render. Se llena el primer día con horarios."""
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
        neg = s.get(Negocio, "consultorio-demo")
        sin_sena = s.scalars(select(Servicio).where(Servicio.negocio_id == neg.id, Servicio.sena == 0,
                                                    Servicio.activo.is_(True)).order_by(Servicio.id)).first()
        servicio_id = sin_sena.id
    libres = disponibilidad.consultar_horarios("consultorio-demo", servicio_id, ahora=AHORA)
    dia = libres.horarios[0].inicio.date()
    del_dia = disponibilidad.consultar_horarios("consultorio-demo", servicio_id, dia.isoformat(), dia.isoformat(),
                                                ahora=AHORA).horarios
    hechas = []
    n = 0
    while del_dia:  # reservar uno saca también los que pisa: se pide de nuevo hasta que no quede ninguno
        n += 1
        hechas.append(reservas.retener(del_dia[0].horario_id, f"Prueba {'abcdefghij'[n % 10]}", f"11 4000-{n:04d}",
                                       canal="web", ahora=AHORA).reserva_id)
        del_dia = disponibilidad.consultar_horarios("consultorio-demo", servicio_id, dia.isoformat(), dia.isoformat(),
                                                    ahora=AHORA).horarios
    return SimpleNamespace(id="consultorio-demo", servicio=servicio_id, dia=dia, reservas=hechas, resend=c.resend)


def test_en_el_demo_la_oferta_sale_solo_al_mail_de_quien_prueba(demo):
    """Con el interruptor cerrado el demo anda entero, pero el mail va solo a RESERVAS_DEMO_EMAIL y no se promete."""
    ajena = espera.anotar(demo.id, demo.servicio, demo.dia.isoformat(), demo.dia.isoformat(), "Otra Persona",
                          "otra@correo.com.ar", None, canal="claude", ahora=AHORA)
    mia = espera.anotar(demo.id, demo.servicio, demo.dia.isoformat(), demo.dia.isoformat(), "Valen Prueba", DEMO_EMAIL,
                        None, canal="claude", ahora=AHORA + timedelta(minutes=1))
    anotar_en(demo.id, demo.servicio, "Otra Persona", "otra@correo.com.ar", desde=demo.dia, hasta=demo.dia)
    probador = anotar_en(demo.id, demo.servicio, "Valen Prueba", DEMO_EMAIL, desde=demo.dia, hasta=demo.dia,
                         ahora=AHORA + timedelta(minutes=1))
    # La respuesta es la misma con cualquier email: dice que es una prueba y no promete el mail.
    assert ajena.avisa is False and mia.avisa is False
    assert ajena.proximo_paso == mia.proximo_paso and "demostración" in mia.proximo_paso
    assert any("demostración" in aviso for aviso in mia.avisos)

    reservas.cancelar_por_el_negocio(demo.reservas[0], negocio_id=demo.id, ahora=AHORA + timedelta(minutes=2))
    avisos.despachar(ahora=AHORA + timedelta(minutes=2))
    # A la otra no se le retiene nada (el mail no le llegaría): la oferta va a quien prueba aunque llegó después.
    [oferta] = ofertas()
    assert oferta.espera_id == probador.espera_id
    [mail] = [m for m in demo.resend.entregados if "liberó" in m.asunto]
    assert mail.para == DEMO_EMAIL and mail.asunto.startswith("[Prueba]")


def test_en_el_demo_las_esperas_de_otros_no_tapan_a_la_de_quien_prueba(demo, monkeypatch):
    """En el demo se anota cualquiera: por muchas que haya antes, la de RESERVAS_DEMO_EMAIL recibe su oferta."""
    monkeypatch.setattr(espera, "ESPERAS_POR_TANDA", 2)
    for n in range(5):
        anotar_en(demo.id, demo.servicio, "Otra Persona", f"otra{n}@correo.com.ar", desde=demo.dia, hasta=demo.dia)
    mia = anotar_en(demo.id, demo.servicio, "Valen Prueba", DEMO_EMAIL.upper(), desde=demo.dia, hasta=demo.dia,
                    ahora=AHORA + timedelta(minutes=1))
    reservas.cancelar_por_el_negocio(demo.reservas[0], negocio_id=demo.id, ahora=AHORA + timedelta(minutes=2))
    [oferta] = ofertas()
    assert oferta.espera_id == mia.espera_id


def test_un_negocio_de_prueba_anda_igual_pero_no_cuenta_en_las_metricas(c):
    with sesion() as s:
        s.get(Negocio, c.id).prueba = True
        s.commit()
    anotar(c)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    tomar(c)
    reales = metricas.calcular(LUNES.isoformat(), LUNES.isoformat(), ahora=AHORA)
    assert reales.filas == [] and reales.totales[0].turnos_recuperados == 0 and reales.totales[0].esperas == 0
    con_prueba = metricas.calcular((LUNES - timedelta(days=1)).isoformat(), LUNES.isoformat(), incluir_demo=True,
                                   ahora=AHORA)
    de_prueba = next(t for t in con_prueba.totales if t.de_prueba)
    assert (de_prueba.esperas, de_prueba.ofertas_mandadas, de_prueba.turnos_recuperados) == (1, 1, 1)


def test_un_negocio_desactivado_no_anota_ni_ofrece(c):
    anotada = anotar(c)
    with sesion() as s:
        s.get(Negocio, c.id).activo = False
        s.commit()
    with pytest.raises(NoExiste, match="No existe ese negocio"):
        anotar(c, BEA)
    cancelar(c, c.nueve)
    espera.tarea_periodica(ahora=AHORA)
    assert ofertas() == []
    # La baja sigue andando: es de la persona.
    with sesion() as s:
        llave = s.get(Espera, anotada.espera_id).baja_llave
    assert espera.dar_de_baja(anotada.espera_id, llave, ahora=AHORA).en_la_lista is False


def test_un_servicio_con_sena_no_se_ofrece_si_el_negocio_no_puede_cobrarla(c):
    """Sin Mercado Pago conectado no se retiene un turno que nadie va a poder pagar."""
    ana = anotar(c, servicio="consulta")
    with sesion() as s:
        neg = s.get(Negocio, c.id)
        neg.mp_access_token_cifrado = neg.mp_refresh_token_cifrado = None
        s.commit()
    cancelar(c, c.nueve)
    assert ofertas() == [] and estado(ana.espera_id) == "activa"


# --- La baja ---


def test_la_baja_por_link_saca_de_la_lista_y_pide_la_llave(c):
    ana, bea = anotar(c), anotar(c, BEA, ahora=AHORA + timedelta(minutes=1))
    llave = ana.link_baja.split("#k=")[1]
    for mala in ("", "x" * 32, bea.link_baja.split("#k=")[1], None, 7):
        with pytest.raises(NoExiste) as error:
            espera.dar_de_baja(ana.espera_id, mala, ahora=AHORA)
        with pytest.raises(NoExiste) as no_existe:
            espera.dar_de_baja("noexiste", mala, ahora=AHORA)
        assert str(error.value) == str(no_existe.value)  # no dice si la espera existe
    assert espera.dar_de_baja(ana.espera_id, llave, ahora=AHORA).en_la_lista is False
    assert estado(ana.espera_id) == "baja"
    espera.dar_de_baja(ana.espera_id, llave, ahora=AHORA)  # repetirlo no es un error
    cancelar(c, c.nueve)
    assert [o.espera_id for o in ofertas()] == [bea.espera_id]  # la que se dio de baja ya no recibe nada


def test_darse_de_baja_con_una_oferta_en_curso_no_toca_el_turno(c):
    """La oferta sigue su plazo (si ya la está pagando, el pago la confirma); lo que no llega son ofertas nuevas."""
    ana = anotar(c)
    cancelar(c, c.nueve)
    espera.dar_de_baja(ana.espera_id, ana.link_baja.split("#k=")[1], ahora=AHORA)
    assert estado(ana.espera_id) == "baja" and ofertas()[0].estado == "retenida"
    espera.tarea_periodica(ahora=AHORA + OFERTA + timedelta(seconds=1))
    assert estado(ana.espera_id) == "baja" and ofertas()[0].estado == "vencida"
    cancelar(c, c.nueve_y_media, ahora=AHORA + OFERTA + timedelta(seconds=2))
    assert len(ofertas()) == 1


# --- Datos personales ---


def test_los_datos_de_la_espera_se_borran_a_los_12_meses(c):
    anotada = anotar(c)
    antes = bsas(MARTES) + timedelta(days=364)
    assert retencion.borrar_datos_viejos(ahora=antes) == 0
    despues = bsas(MARTES) + timedelta(days=367)
    retencion.borrar_datos_viejos(ahora=despues)
    with sesion() as s:
        fila = s.get(Espera, anotada.espera_id)
        assert (fila.nombre, fila.email, fila.casilla, fila.telefono, fila.baja_llave) == ("", "", "", "", "")
        assert fila.datos_borrados == despues and fila.servicio_id == c.control  # lo demás queda, para las métricas


def test_un_nombre_con_datos_de_salud_no_se_guarda(c):
    with pytest.raises(DatoInvalido):
        anotar(c, ("Ana dolor de muela", ANA[1], None))
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Espera)) == 0


# --- Métricas ---


def test_las_metricas_cuentan_esperas_ofertas_recuperados_y_pesos(c):
    anotar(c, servicio="consulta")
    anotar(c, BEA, ahora=AHORA + timedelta(minutes=1), canal="web")
    cancelar(c, c.nueve)  # a Ana, con seña
    cancelar(c, c.nueve_y_media)  # a Bea, sin seña... o a quien le toque
    avisos.despachar(ahora=AHORA)
    por_persona = {m.para: m for m in c.resend.entregados if "liberó" in m.asunto}
    de_ana, _, _ = tomar(c, por_persona[ANA[1]])
    reservas.registrar_pago(de_ana.reserva_id, "pago-1", monto=5000, pagado=AHORA, ahora=AHORA)
    # Bea no la toma: su oferta no cuenta como reserva ni como «vencida sin pagar».
    espera.tarea_periodica(ahora=AHORA + OFERTA + timedelta(seconds=1))

    dia = (LUNES - timedelta(days=1)).isoformat()  # todo pasó el domingo 13
    datos = metricas.calcular(dia, dia, ahora=AHORA + timedelta(hours=1))
    [total] = datos.totales
    assert (total.esperas, total.ofertas_mandadas, total.turnos_recuperados, total.senas_recuperadas_pesos) == \
        (2, 2, 1, 5000)
    por = {(f.canal, f.via): f for f in datos.filas}
    de_claude, de_la_web = por[("claude", "")], por[("web", "")]  # las esperas no tienen via
    assert (de_claude.esperas, de_claude.ofertas_mandadas, de_claude.turnos_recuperados) == (1, 1, 1)
    assert (de_la_web.esperas, de_la_web.ofertas_mandadas, de_la_web.turnos_recuperados) == (1, 1, 0)
    # La oferta que nadie tomó no ensucia el embudo: del domingo quedan las 2 reservas con que se llenó el lunes (por
    # la web) y la recuperada (claude), que es una reserva con seña como cualquier otra.
    assert (de_claude.reservas, de_claude.retenidas, de_claude.confirmadas, de_claude.senas_pesos) == (1, 1, 1, 5000)
    assert de_la_web.reservas == 0 and total.reservas == 3 and total.vencidas_sin_pagar == 0
    assert "turnos_recuperados" in metricas.a_csv(datos).splitlines()[0]


# --- Por dónde se anota: la tool anotar_espera y la página (punto B) ---


def test_ver_servicios_dice_si_el_negocio_tiene_lista_de_espera(c, monkeypatch):
    from app.reservas import catalogo

    assert catalogo.ver_servicios(c.id).lista_de_espera is True
    monkeypatch.delenv("RESERVAS_WEB_URL")  # sin la web no hay link para tomar el turno
    assert catalogo.ver_servicios(c.id).lista_de_espera is False
    monkeypatch.setenv("RESERVAS_WEB_URL", WEB)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")  # como en Render hoy: ningún negocio real tiene lista de espera
    assert catalogo.ver_servicios(c.id).lista_de_espera is False


def _pedido(c, quien=ANA, servicio="control", desde=LUNES, hasta=LUNES, **cambios):
    nombre, email, telefono = quien
    cuerpo = {"servicio_id": getattr(c, servicio), "desde": desde.isoformat(), "hasta": hasta.isoformat(),
              "nombre": nombre, "email": email} | ({"telefono": telefono} if telefono else {})
    return cuerpo | cambios


def test_por_la_pagina_se_anota_y_el_link_para_darse_de_baja_llega_por_mail(c, cliente):
    respuesta = cliente.post(f"/api/reservas/negocios/{c.id}/espera", json=_pedido(c))
    assert respuesta.status_code == 201, respuesta.text
    datos = respuesta.json()
    assert datos["estado"] == "pendiente" and datos["avisa"] is True
    assert datos["minutos_para_tomarlo"] == 20
    assert datos["email"] != ANA[1] and "@" in datos["email"]  # enmascarado
    assert "#k=" not in respuesta.text
    avisos.despachar(ahora=AHORA)
    [mail] = [m for m in c.resend.entregados if m.para == ANA[1]]
    encontrado = re.search(rf"{WEB}/reservar/espera/\?e=([0-9a-f]{{32}})#k=([\w-]{{20,}})", mail.texto)
    assert encontrado
    espera_id = encontrado.group(1)
    with sesion() as s:
        [guardada] = s.scalars(select(Espera)).all()
        assert guardada.id == espera_id and guardada.origen == "web"  # lo pone el código, no el pedido

    # La baja: con otra llave, 404 (igual que si no existiera); con la del link, sale. Es un POST: abrir el link no alcanza.
    baja = f"/api/reservas/espera/{espera_id}/baja"
    assert cliente.get(baja).status_code == 405
    assert cliente.post(baja, json={"llave": "x" * 32}).status_code == 404
    assert cliente.post(f"/api/reservas/espera/{'0' * 32}/baja", json={"llave": encontrado.group(2)}).status_code == 404
    assert estado(espera_id) == "pendiente"
    hecha = cliente.post(baja, json={"llave": encontrado.group(2)})
    assert hecha.status_code == 200 and hecha.json() == {"en_la_lista": False}
    assert estado(espera_id) == "baja"
    with sesion() as s:  # nunca confirmó: el email podía ser de otra persona
        assert s.get(Espera, espera_id).email == ""
    assert cliente.post(baja, json={"llave": encontrado.group(2)}).status_code == 200  # repetirlo no es un error


def test_por_la_pagina_cada_error_tiene_su_codigo_y_no_hay_campos_libres(c, cliente):
    ruta = f"/api/reservas/negocios/{c.id}/espera"
    assert cliente.post(ruta, json=_pedido(c, desde=MARTES, hasta=MARTES)).status_code == 409  # el martes hay horario
    sin_email = _pedido(c)
    del sin_email["email"]
    assert cliente.post(ruta, json=sin_email).status_code == 422
    assert cliente.post(ruta, json=_pedido(c, email="")).status_code == 422
    assert cliente.post("/api/reservas/negocios/no-existe/espera", json=_pedido(c)).status_code == 404
    assert cliente.post(ruta, json=_pedido(c, servicio_id="no-existe")).status_code == 404
    # Ningún campo de más: ni un motivo ni una nota. El error no repite lo que vino.
    con_motivo = cliente.post(ruta, json=_pedido(c, motivo="me duele una muela"))
    assert con_motivo.status_code == 422 and "muela" not in con_motivo.text
    assert cliente.post(ruta, json=_pedido(c, origen="claude")).status_code == 422
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Espera)) == 0


def test_por_la_pagina_el_tope_de_tres_esperas_es_un_409(c, cliente):
    for dia in range(3):
        fecha = LUNES + timedelta(days=7 * (dia + 1))  # los lunes siguientes: sin reservas, pero se llenan abajo
        for hora, n in (("9:00", 1), ("9:30", 2)):
            llenar(c, hora, f"Lleno {'abc'[dia]}", f"11 4444-1{dia}0{n}", dia=fecha)
        assert cliente.post(f"/api/reservas/negocios/{c.id}/espera",
                            json=_pedido(c, desde=fecha, hasta=fecha)).status_code == 201
    respuesta = cliente.post(f"/api/reservas/negocios/{c.id}/espera", json=_pedido(c))
    assert respuesta.status_code == 409 and "3 listas de espera" in respuesta.json()["detail"]


def test_por_la_pagina_se_toma_la_oferta_sin_sena_con_el_link_del_mail(c, cliente):
    anotada = anotar(c, CARO)  # no dejó teléfono
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    reserva_id, codigo = codigo_del_mail(mail_de_oferta(c))

    # La página la ve con el número y el código del link, como cualquier reserva.
    vista = cliente.post(f"/api/reservas/reservas/{reserva_id}/consulta", json={"codigo": codigo})
    assert vista.status_code == 200, vista.text
    assert vista.json()["oferta"] is True and vista.json()["estado"] == "retenida"
    assert vista.json()["politica"]["texto"]  # la política, igual que antes de reservar

    ruta = f"/api/reservas/reservas/{reserva_id}/oferta"
    assert cliente.post(ruta, json={"codigo": "x" * 32, "telefono": "11 5555-0003"}).status_code == 404
    assert cliente.post(ruta, json={"codigo": codigo}).status_code == 422  # falta el teléfono
    assert cliente.post(ruta, json={"codigo": codigo, "telefono": "11 5555-0003", "motivo": "x"}).status_code == 422
    tomada = cliente.post(ruta, json={"codigo": codigo, "telefono": "11 5555-0003"})
    assert tomada.status_code == 200, tomada.text
    assert tomada.json()["estado"] == "confirmada" and estado(anotada.espera_id) == "reservo"
    with sesion() as s:
        confirmada = s.get(Reserva, tomada.json()["reserva_id"])
        assert confirmada.espera_id == anotada.espera_id and confirmada.origen == "claude"


def test_por_la_pagina_la_oferta_con_sena_da_el_link_de_pago_y_no_confirma(c, cliente):
    anotada = anotar(c, servicio="consulta")
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    reserva_id, codigo = codigo_del_mail(mail_de_oferta(c))
    tomada = cliente.post(f"/api/reservas/reservas/{reserva_id}/oferta", json={"codigo": codigo})
    assert tomada.status_code == 200, tomada.text
    datos = tomada.json()
    assert datos["reserva_id"] == reserva_id and datos["estado"] == "retenida" and datos["link_pago"]
    assert datos["falta_pagar_sena"] is True and estado(anotada.espera_id) == "ofrecida"


def test_las_rutas_de_la_lista_de_espera_tienen_el_limite_por_ip_de_las_que_escriben(c, cliente, monkeypatch):
    from app.reservas import limites

    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "2")
    limites.arrancar()
    try:
        ruta = f"/api/reservas/espera/{'0' * 32}/baja"
        assert [cliente.post(ruta, json={"llave": "x" * 32}).status_code for _ in range(3)] == [404, 404, 429]
        assert cliente.post(f"/api/reservas/negocios/{c.id}/espera", json=_pedido(c)).status_code == 429
        assert cliente.post(f"/api/reservas/reservas/{'0' * 32}/oferta", json={"codigo": "x" * 32}).status_code == 429
    finally:
        monkeypatch.delenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO")
        limites.arrancar()


def test_anotar_espera_por_mcp_anota_con_el_canal_del_agente_y_sin_campos_de_mas(c):
    from mcp.types import Implementation

    from .test_mcp_reservas import con_cliente

    nombre, email, telefono = ANA
    argumentos = {"negocio_id": c.id, "servicio_id": c.control, "desde": LUNES.isoformat(), "hasta": LUNES.isoformat(),
                  "nombre": nombre, "email": email}

    async def pasos(cliente):
        tools = {t.name: t for t in (await cliente.list_tools()).tools}
        return {
            "tool": tools["anotar_espera"],
            "servicios": await cliente.call_tool("ver_servicios", {"negocio_id": c.id}),
            "con_motivo": await cliente.call_tool("anotar_espera", argumentos | {"motivo": "me duele una muela"}),
            "con_horarios": await cliente.call_tool("anotar_espera", argumentos | {"desde": MARTES.isoformat(),
                                                                                   "hasta": MARTES.isoformat()}),
            "anotada": await cliente.call_tool("anotar_espera", argumentos),
            "repetida": await cliente.call_tool("anotar_espera", argumentos),
        }

    r = con_cliente(pasos, client_info=Implementation(name="claude-ai", version="1"))
    tool = r["tool"]
    assert tool.annotations.read_only_hint is False and tool.annotations.destructive_hint is False
    assert set(tool.input_schema["required"]) == {"negocio_id", "servicio_id", "desde", "hasta", "nombre", "email"}
    assert set(tool.input_schema["properties"]) == set(tool.input_schema["required"]) | {"telefono"}
    assert r["servicios"].structured_content["lista_de_espera"] is True

    assert r["con_motivo"].is_error and "muela" not in r["con_motivo"].content[0].text
    assert "datos de salud" in r["con_motivo"].content[0].text
    assert r["con_horarios"].is_error and "hay horarios libres" in r["con_horarios"].content[0].text
    assert r["anotada"].is_error is False, r["anotada"].content[0].text
    datos = r["anotada"].structured_content
    assert datos["estado"] == "pendiente" and datos["horas_para_confirmar"] == 24
    assert "#k=" not in r["anotada"].content[0].text and "#c=" not in r["anotada"].content[0].text
    assert datos["telefono"] is None and email not in r["anotada"].content[0].text
    assert r["repetida"].structured_content == datos and not r["repetida"].is_error  # no dice que ya estaba
    with sesion() as s:
        [guardada] = s.scalars(select(Espera)).all()
        assert guardada.origen == "claude" and guardada.telefono == ""


def test_anotar_espera_por_mcp_en_un_negocio_sin_lista_de_espera_lo_dice_y_no_anota(c, monkeypatch):
    from .test_mcp_reservas import llamar

    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    nombre, email, _ = ANA
    respuesta = llamar("anotar_espera", {"negocio_id": c.id, "servicio_id": c.control, "desde": LUNES.isoformat(),
                                         "hasta": LUNES.isoformat(), "nombre": nombre, "email": email})
    assert respuesta.is_error and "todavía no tiene lista de espera" in respuesta.content[0].text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Espera)) == 0


def test_el_chequeo_de_render_espera_la_tool_nueva():
    import importlib.util
    from pathlib import Path

    ruta = Path(__file__).resolve().parents[2] / "scripts" / "chequeo_render.py"
    especificacion = importlib.util.spec_from_file_location("chequeo_render_para_espera", ruta)
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    assert "anotar_espera" in modulo.tools_de_este_codigo()


# --- La agenda del dueño (punto D) ---


def test_la_agenda_del_dueno_muestra_los_turnos_recuperados_solo_con_clave(c):
    from app.reservas import agenda

    antes = agenda.ver(c.id, con_clave=True, ahora=AHORA)
    assert antes.recuperados.model_dump() == {"dias": 30, "turnos": 0, "senas_pesos": 0, "esperando": 0}
    ana = anotar(c, servicio="consulta")
    anotar(c, BEA)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)

    # La oferta todavía sin tomar: el dueño la ve como un horario guardado para la lista, no como un turno recuperado.
    con_oferta = agenda.ver(c.id, con_clave=True, ahora=AHORA + timedelta(minutes=1))
    assert (con_oferta.recuperados.turnos, con_oferta.recuperados.esperando) == (0, 2)
    _, reserva_id, _ = tomar(c)
    pago = AHORA + timedelta(minutes=3)
    assert reservas.registrar_pago(reserva_id, "pago-1", monto=5000, pagado=pago, ahora=pago) == "confirmada"

    lunes = agenda.ver(c.id, con_clave=True, ahora=bsas(LUNES, "8:00"))
    assert lunes.recuperados.model_dump() == {"dias": 30, "turnos": 1, "senas_pesos": 5000, "esperando": 1}
    [recuperado] = [t for t in lunes.dias[0].turnos if t.de_la_lista_de_espera]
    assert (recuperado.hora, recuperado.estado, recuperado.sena_pagada) == ("09:00", "confirmada", True)
    assert estado(ana.espera_id) == "reservo"

    # Sin clave (el link de solo mirar del demo) no sale el número; tampoco cuenta el que después se cancela.
    assert agenda.ver(c.id, con_clave=False, ahora=bsas(LUNES, "8:00")).recuperados is None
    cancelar(c, reserva_id, ahora=bsas(LUNES, "8:01"))
    assert agenda.ver(c.id, con_clave=True, ahora=bsas(LUNES, "8:02")).recuperados.turnos == 0
