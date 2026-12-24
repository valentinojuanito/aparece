"""Día 6, punto A.4: los logs no llevan tokens, códigos, teléfonos, emails ni nombres.

Un recorrido entero por la API en memoria (REST y MCP), con los logs de todo el proceso anotados desde DEBUG (en Render
se ve WARNING y el log de accesos de uvicorn, así que es más estricto que producción): conectar Mercado Pago, reservar
con seña, pagar, el aviso firmado, los mails, ver con el código y con el teléfono, «Ver teléfono» del dueño, cancelar, y
los errores de un agente que manda datos mal escritos. Después se busca cada dato personal y cada secreto en lo que quedó escrito.
"""

import logging
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import pytest

from app.db import sesion
from app.reservas import avisos, disponibilidad, pagos_mp, semilla
from app.reservas.disponibilidad import armar_horario_id

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, bsas
from .mail_falso import CLAVE as CLAVE_DE_RESEND
from .mp_falso import CONFIG, conectar
from .test_mcp_reservas import llamar
from .test_mp_avisos import armar_aviso

NOMBRE = "Zoe Quiroga"
TELEFONO = "11 4444-7777"
EMAIL = "zoe.quiroga@correo.com.ar"
USUARIO = "123456789"
NEGOCIO_EMAIL = "turnos@sonrisas.com.ar"
_CODIGO_EN_EL_MAIL = re.compile(r"Código para ver y cancelar: ([A-Za-z0-9_-]{32})")


@pytest.fixture()
def c(mp, resend, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://reservas.aparece.test")
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", "probador@ejemplo.com.ar")
    with sesion() as s:
        semilla.sembrar(s)
        neg = A.negocio(s, "Consultorio Sonrisas", email=NEGOCIO_EMAIL, telefono="221 555-0000")
        ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
        consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        s.commit()
    return mp, resend, neg.id, armar_horario_id(consulta.id, ana.id, bsas(LUNES, "9:00")), \
        armar_horario_id(consulta.id, ana.id, bsas(LUNES, "10:00"))


def _escrito(caplog) -> str:
    """Todo lo que quedó en los logs: el mensaje armado y, si hay, el error con su traza. Menos el cliente MCP del
    test (mcp.client): hace de agente, no es la API, y en DEBUG escribe los argumentos que manda."""
    formato = logging.Formatter()
    return "\n".join(registro.getMessage() + "\n" + (formato.formatException(registro.exc_info)
                                                      if registro.exc_info else "")
                     for registro in caplog.records if not registro.name.startswith("mcp.client"))


def test_los_logs_de_un_recorrido_entero_no_llevan_datos_personales_ni_secretos(c, cliente, caplog):
    mp, resend, negocio_id, horario, otro_horario = c
    caplog.set_level(logging.DEBUG)  # todos los loggers, también los del SDK de MCP del servidor, httpx y uvicorn
    codigo_web = secrets.token_urlsafe(24)

    conectar(mp, negocio_id, USUARIO, ahora=AHORA)
    reserva = cliente.post("/api/reservas/reservas", json={
        "horario_id": horario, "nombre": NOMBRE, "telefono": TELEFONO, "email": EMAIL, "codigo": codigo_web})
    assert reserva.status_code == 201, reserva.text
    reserva_id = reserva.json()["reserva_id"]
    pago = mp.nuevo_pago(cobrador=USUARIO, referencia=reserva_id)
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA)
    assert cliente.post("/api/reservas/mp/avisos?" + urlencode(query), content=cuerpo,
                        headers=encabezados).status_code == 200
    avisos.despachar(ahora=AHORA + timedelta(minutes=1))
    [mail] = resend.a(EMAIL)
    [codigo_del_mail] = _CODIGO_EN_EL_MAIL.findall(mail.texto)

    for datos in ({"codigo": codigo_web}, {"codigo": codigo_del_mail}, {"telefono": TELEFONO},
                  {"codigo": codigo_del_mail[::-1]}, {"telefono": "11 4444-7778"}):
        cliente.post(f"/api/reservas/reservas/{reserva_id}/consulta", json=datos)
    # Lo que manda mal un agente: el teléfono en el nombre, un email roto, un código ajeno.
    llamar("reservar", {"horario_id": otro_horario, "nombre": f"{NOMBRE} {TELEFONO}", "telefono": TELEFONO})
    llamar("reservar", {"horario_id": otro_horario, "nombre": NOMBRE, "telefono": TELEFONO, "email": "zoe@@correo"})
    llamar("ver_reserva", {"reserva_id": reserva_id, "telefono": TELEFONO})
    llamar("cancelar_reserva", {"reserva_id": reserva_id, "codigo": codigo_web[::-1]})
    cliente.post("/api/reservas/reservas", json={"horario_id": otro_horario, "nombre": NOMBRE, "telefono": "x" * 50,
                                                 "email": EMAIL, "motivo": "dolor de muela"})
    # El dueño mira el teléfono de ese turno desde su agenda: sale en la respuesta y en ningún log.
    llave = cliente.post(f"/api/reservas/admin/negocios/{negocio_id}/agenda/link",
                         headers={"X-Clave": CONFIG["ADMIN_CLAVE"]}).json()["llave"]
    visto = cliente.post(f"/api/reservas/negocios/{negocio_id}/agenda/reservas/{reserva_id}/telefono",
                         headers={"X-Agenda": llave})
    assert visto.status_code == 200 and visto.json()["telefono"].endswith("44447777"), visto.text
    assert cliente.post(f"/api/reservas/reservas/{reserva_id}/cancelacion",
                        json={"codigo": codigo_del_mail}).status_code == 200
    avisos.despachar(ahora=AHORA + timedelta(minutes=2))
    pagos_mp.tarea_periodica(ahora=AHORA + timedelta(minutes=3))

    escrito = _escrito(caplog)
    assert "Reservas:" in escrito  # el recorrido dejó logs: el test mira algo
    personales = [NOMBRE, "Quiroga", TELEFONO, "44447777", "4444-7777", EMAIL, "zoe.quiroga", "zoe@@correo",
                  codigo_web, codigo_del_mail, NEGOCIO_EMAIL, "dolor de muela"]
    claves = [*mp.emitidos, CLAVE_DE_RESEND, llave, *(CONFIG[k] for k in (
        "MP_RESERVAS_CLIENT_SECRET", "MP_RESERVAS_WEBHOOK_SECRET", "RESERVAS_CLAVE_CIFRADO", "ADMIN_CLAVE"))]
    encontrados = [dato for dato in personales + claves if dato in escrito]
    assert encontrados == [], encontrados
