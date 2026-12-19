"""Prueba de punta a punta del puente de reservas.

Uso, desde la carpeta api/ y con el entorno virtual activado:

    python scripts/prueba_reserva.py --local
        Todo en esta compu, con Mercado Pago y el mail simulados: buscar el negocio, ver horarios, reservar con
        seña, pagar en el Mercado Pago simulado, mandar el aviso firmado como lo manda Mercado Pago, esperar que se
        confirme, ver la reserva con el código del mail y cancelarla. Termina con «OK» o dice en qué paso falló.
        No lee api/.env ni usa ninguna clave de verdad.

    python scripts/prueba_reserva.py --url https://aparece-reservas-api.onrender.com --email vos@ejemplo.com
        Contra la API publicada: reserva el primer horario libre del primer servicio con seña, imprime el link
        de Mercado Pago y espera (hasta --minutos) a que pagues de verdad desde el celular. Este script nunca
        confirma nada por su cuenta: confirma la API, cuando verifica el pago con Mercado Pago (por su aviso o por
        la búsqueda de pagos cada 2 minutos). Si llegó el aviso, se ve en el log de Render.

Opciones del modo --url: --negocio (por defecto consultorio-demo), --nombre, --telefono, --email, --web (la URL de
la página, para imprimir el link de /turnos/) y --minutos (15).
"""

import argparse
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

CARPETA_API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CARPETA_API))

PASOS_LOCAL = ("arrancar la API", "conectar el Mercado Pago (simulado) del negocio", "buscar el negocio",
               "ver los servicios", "ver los horarios", "reservar con seña", "ver la reserva con el código de la web",
               "pagar la seña en el Mercado Pago simulado", "mandar el aviso firmado de Mercado Pago",
               "esperar la confirmación", "leer el mail de confirmación", "ver la reserva con el código del mail",
               "cancelar con el código del mail", "leer el mail de cancelación")


class Fallo(Exception):
    pass


def controlar(condicion: object, detalle: str) -> None:
    if not condicion:
        raise Fallo(detalle)


def codigo_nuevo() -> str:
    """Como el que genera la página web: 24 bytes al azar, en base64 para URL (32 caracteres)."""
    return secrets.token_urlsafe(24)


def _json(respuesta, esperado: tuple[int, ...] = (200,)) -> dict:
    if respuesta.status_code not in esperado:
        try:
            detalle = respuesta.json().get("detail")
        except ValueError:
            detalle = respuesta.text[:200]
        raise Fallo(f"{respuesta.request.method} {respuesta.request.url.path} respondió {respuesta.status_code}: {detalle}")
    return respuesta.json()


def primer_servicio_con_sena(cliente, negocio_id: str) -> dict:
    servicios = _json(cliente.get(f"/api/reservas/negocios/{negocio_id}/servicios"))
    con_sena = [s for s in servicios["servicios"] if s["pide_sena"] and s["se_puede_reservar"]]
    controlar(con_sena, "el negocio no tiene servicios con seña que se puedan reservar (¿conectó su Mercado Pago?). "
                        + " ".join(servicios["avisos"]))
    return con_sena[0]


def primer_horario(cliente, negocio_id: str, servicio_id: str) -> dict:
    desde = None
    for _ in range(5):  # hasta 5 tandas de días, como «ver más días» en la web
        datos = _json(cliente.get(f"/api/reservas/negocios/{negocio_id}/horarios",
                                  params={"servicio_id": servicio_id, **({"desde": desde} if desde else {})}))
        if datos["horarios"]:
            return datos["horarios"][0]
        if datos["hasta"] >= datos["reservable_hasta"]:
            break
        desde = _dia_siguiente(datos["hasta"])
    raise Fallo("no hay horarios libres para ese servicio")


def _dia_siguiente(fecha: str) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(fecha) + timedelta(days=1)).isoformat()


def reservar(cliente, horario_id: str, nombre: str, telefono: str, email: str | None, codigo: str) -> dict:
    reserva = _json(cliente.post("/api/reservas/reservas", json={
        "horario_id": horario_id, "nombre": nombre, "telefono": telefono, "email": email, "codigo": codigo}),
        (200, 201))
    controlar(reserva["codigo_vale"], "la API no registró el código para ver y cancelar")
    return reserva


def ver(cliente, reserva_id: str, codigo: str) -> dict:
    return _json(cliente.post(f"/api/reservas/reservas/{reserva_id}/consulta", json={"codigo": codigo}))


def esperar_confirmacion(cliente, reserva_id: str, codigo: str, *, minutos: float, cada: float,
                         avisar=lambda r: None) -> dict:
    """Consulta hasta que la reserva deja de esperar el pago. Solo mira: la confirma el aviso de Mercado Pago.

    Una vencida se sigue mirando hasta el tope: el aviso de un pago hecho a último momento puede llegar unos minutos
    tarde, y si el horario sigue libre la reserva se confirma igual."""
    hasta = time.monotonic() + minutos * 60
    while True:
        reserva = ver(cliente, reserva_id, codigo)
        avisar(reserva)
        resuelta = reserva["estado"] in ("confirmada", "cancelada", "asistio", "ausente") or reserva["pago_sin_turno"]
        if resuelta or time.monotonic() >= hasta:
            return reserva
        time.sleep(cada)


# --- Modo local ---


def _enchufe_libre() -> socket.socket:
    """Un socket ya tomado en un puerto libre de 127.0.0.1. Se le pasa a uvicorn tal cual: si se buscara un puerto
    libre y después se lo diera por número, otro programa podría tomarlo en el medio."""
    enchufe = socket.socket()
    enchufe.bind(("127.0.0.1", 0))
    return enchufe


def _preparar_entorno(carpeta: Path) -> None:
    """Variables propias, sin nada de api/.env ni del entorno: nunca se usa una clave de verdad."""
    import dotenv

    dotenv.load_dotenv = lambda *a, **k: False  # app.config lo llama al importarse
    for variable in [v for v in os.environ if v.startswith(("RESERVAS_", "MP_"))]:
        del os.environ[variable]
    from tests.reservas import mail_falso, mp_falso

    os.environ.update(mp_falso.CONFIG)
    os.environ.update(mail_falso.CONFIG)
    os.environ.update({
        "DATABASE_URL": f"sqlite:///{carpeta / 'prueba.db'}",
        "RESERVAS_DEMO_COBRA": "1",  # el negocio de demostración cobra la seña (en el Mercado Pago simulado)
        "RESERVAS_DEMO_EMAIL": EMAIL_LOCAL,  # los mails del demo solo van a esta dirección
        "RESERVAS_WEB_URL": "https://reservas.aparece.test",  # para que el mail traiga el link con el código
        "RENDER": "",
    })


EMAIL_LOCAL = "prueba@ejemplo.com.ar"


def modo_local() -> int:
    paso = 0

    def avanzar() -> None:
        nonlocal paso
        paso += 1
        print(f"{paso:2d}/{len(PASOS_LOCAL)}  {PASOS_LOCAL[paso - 1]}…", flush=True)

    with tempfile.TemporaryDirectory(prefix="prueba-reserva-") as carpeta:
        servidor = hilo = enchufe = None
        try:
            avanzar()
            _preparar_entorno(Path(carpeta))
            import httpx
            import uvicorn

            from app import db
            from app.main import app
            from app.reservas import mail, mp_api, semilla
            from tests.reservas.mail_falso import ResendFalso
            from tests.reservas.mp_falso import MercadoPagoFalso, firma

            mp = MercadoPagoFalso()
            mp_api.transporte = httpx.MockTransport(mp.atender)
            correo = ResendFalso()
            mail.transporte = httpx.MockTransport(correo.atender)
            enchufe = _enchufe_libre()
            puerto = enchufe.getsockname()[1]
            servidor = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
            hilo = threading.Thread(target=servidor.run, kwargs={"sockets": [enchufe]}, daemon=True)
            hilo.start()
            hasta = time.monotonic() + 20
            while not servidor.started:
                controlar(hilo.is_alive() and time.monotonic() < hasta, "la API no arrancó")
                time.sleep(0.05)
            with db.sesion() as s:
                semilla.sembrar(s)
                s.commit()
            cliente = httpx.Client(base_url=f"http://127.0.0.1:{puerto}", timeout=20)

            avanzar()
            clave = {"X-Clave": os.environ["ADMIN_CLAVE"]}
            conexion = _json(cliente.post(f"/api/reservas/admin/negocios/{semilla.NEGOCIO_ID}/mercadopago/conexion",
                                          headers=clave))
            code, state = mp.autorizar(conexion["link"], "777")
            vuelta = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
            controlar(vuelta.status_code == 200, f"la vuelta de Mercado Pago respondió {vuelta.status_code}")

            avanzar()
            encontrados = _json(cliente.get("/api/reservas/negocios", params={"rubro": "odontologia", "texto": "demo"}))
            controlar(any(n["negocio_id"] == semilla.NEGOCIO_ID for n in encontrados["negocios"]), "no aparece el negocio")

            avanzar()
            servicio = primer_servicio_con_sena(cliente, semilla.NEGOCIO_ID)

            avanzar()
            horario = primer_horario(cliente, semilla.NEGOCIO_ID, servicio["servicio_id"])

            avanzar()
            codigo_web = codigo_nuevo()
            reserva = reservar(cliente, horario["horario_id"], "Persona de Prueba", "221 555-0101", EMAIL_LOCAL,
                               codigo_web)
            controlar(reserva["estado"] == "retenida" and reserva["link_pago"], "la reserva no quedó esperando la seña")
            rid = reserva["reserva_id"]

            avanzar()
            controlar(ver(cliente, rid, codigo_web)["estado"] == "retenida", "con el código de la web no se ve")

            avanzar()
            pago = mp.nuevo_pago(cobrador="777", referencia=rid, monto=servicio["sena"])

            avanzar()
            pedido_id, ts = str(uuid.uuid4()), str(int(time.time()))
            cuerpo = json.dumps({"action": "payment.created", "api_version": "v1", "data": {"id": pago},
                                 "id": int(pago), "live_mode": True, "type": "payment", "user_id": 777}).encode()
            aviso = cliente.post("/api/reservas/mp/avisos?" + urlencode({"data.id": pago, "type": "payment"}),
                                 content=cuerpo, headers={"x-signature": firma(pago, pedido_id, ts),
                                                          "x-request-id": pedido_id,
                                                          "content-type": "application/json"})
            controlar(aviso.status_code == 200, f"el aviso respondió {aviso.status_code}")

            avanzar()
            final = esperar_confirmacion(cliente, rid, codigo_web, minutos=0.5, cada=0.3)
            controlar(final["estado"] == "confirmada" and final["sena_pagada"], f"quedó {final['estado']}")

            avanzar()
            confirmacion = _esperar_mail(correo, "tu turno del")
            encontrado = re.search(r"#r=([A-Za-z0-9_-]+)&c=([A-Za-z0-9_-]{32})", confirmacion.texto)
            controlar(encontrado and encontrado.group(1) == rid, "el mail no trae el link con el código")
            codigo_mail = encontrado.group(2)

            avanzar()
            controlar(ver(cliente, rid, codigo_mail)["estado"] == "confirmada", "con el código del mail no se ve")

            avanzar()
            cancelada = _json(cliente.post(f"/api/reservas/reservas/{rid}/cancelacion", json={"codigo": codigo_mail}))
            controlar(cancelada["estado"] == "cancelada", "no se canceló")

            avanzar()
            _esperar_mail(correo, "se canceló tu turno")
        except Fallo as error:
            print(f"\nFALLÓ en el paso {paso} ({PASOS_LOCAL[paso - 1]}): {error}")
            return 1
        except Exception as error:  # noqa: BLE001 — un error inesperado también dice en qué paso fue
            print(f"\nFALLÓ en el paso {paso} ({PASOS_LOCAL[paso - 1]}): {type(error).__name__}: {error}")
            return 1
        finally:
            if servidor is not None:
                servidor.should_exit = True
                hilo.join(10)
            if enchufe is not None:
                enchufe.close()
            try:
                from app import db

                if db._engine is not None:
                    db._engine.dispose()
            except Exception:  # noqa: BLE001
                pass
    print("\nOK (Mercado Pago y mail simulados)")
    return 0


def _esperar_mail(correo, asunto: str, segundos: float = 15):
    """Los mails salen en un hilo después del commit: se espera a que el Resend simulado reciba el del asunto."""
    hasta = time.monotonic() + segundos
    while time.monotonic() < hasta:
        for entregado in correo.a(EMAIL_LOCAL):
            if asunto in entregado.asunto.lower():
                return entregado
        time.sleep(0.1)
    raise Fallo(f"no llegó el mail ({asunto}…) a {EMAIL_LOCAL}")


# --- Modo URL ---


def modo_url(args, cliente=None) -> int:
    import httpx

    if not re.fullmatch(r"https://[^\s/]+/?", args.url):
        print("--url tiene que ser la dirección https de la API, sin ruta (por ejemplo https://algo.onrender.com).")
        return 1
    # El plan gratis de Render tarda cerca de un minuto en despertar.
    cliente = cliente or httpx.Client(base_url=args.url.rstrip("/"), timeout=90)
    try:
        print(f"Buscando servicios con seña en {args.negocio}…", flush=True)
        servicio = primer_servicio_con_sena(cliente, args.negocio)
        horario = primer_horario(cliente, args.negocio, servicio["servicio_id"])
        print(f"Reservando «{servicio['nombre']}» el {horario['dia_semana']} {horario['inicio'][:16]} "
              f"con {horario['recurso']['nombre']}…", flush=True)
        codigo = codigo_nuevo()
        reserva = reservar(cliente, horario["horario_id"], args.nombre, args.telefono, args.email, codigo)
    except Fallo as error:
        print(f"FALLÓ: {error}")
        return 1
    rid = reserva["reserva_id"]
    print(f"\nNúmero de reserva: {rid}")
    if args.web:
        print(f"Para verla o cancelarla: {args.web.rstrip('/')}/turnos/#r={rid}&c={codigo}")
    else:
        print(f"Código para verla o cancelarla: {codigo}")
    if not reserva["link_pago"]:
        print(f"\nNo hay link de pago. Lo que dice la API:\n{reserva['proximo_paso']}")
        return 1
    sena = f"{reserva['servicio']['sena']:,}".replace(",", ".")
    print(f"\nPagá la seña de ${sena} desde el celular, con este link:")
    print(reserva["link_pago"])
    print(f"El link cobra hasta las {reserva['pago_hasta'][11:16]}. Espero el aviso de Mercado Pago hasta "
          f"{args.minutos:g} minutos (Ctrl+C corta; la reserva queda como esté)…\n", flush=True)

    ultimo = None

    def avisar(r: dict) -> None:
        nonlocal ultimo
        if r["estado"] != ultimo:
            ultimo = r["estado"]
            print(f"  {time.strftime('%H:%M:%S')}  {r['estado']}", flush=True)

    try:
        final = esperar_confirmacion(cliente, rid, codigo, minutos=args.minutos, cada=5, avisar=avisar)
    except KeyboardInterrupt:
        print("\nCortado. La reserva queda como esté: mirala con el link de arriba.")
        return 2
    except (Fallo, httpx.HTTPError) as error:
        print(f"\nFALLÓ consultando la reserva: {error}")
        return 1
    if final["estado"] == "confirmada":
        print("\nOK: el pago se verificó con Mercado Pago y el turno quedó confirmado.")
        return 0
    print(f"\nNo se confirmó: la reserva está {final['estado']}.\n{final['proximo_paso']}")
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prueba de punta a punta del puente de reservas.")
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument("--local", action="store_true", help="todo en esta compu, con Mercado Pago y mail simulados")
    modo.add_argument("--url", help="la API publicada, por ejemplo https://aparece-reservas-api.onrender.com")
    parser.add_argument("--negocio", default="consultorio-demo")
    parser.add_argument("--nombre", default="Persona de Prueba")
    parser.add_argument("--telefono", default="221 555-0101")
    parser.add_argument("--email", default=None)
    parser.add_argument("--web", default=None, help="la URL de la página, para imprimir el link de /turnos/")
    parser.add_argument("--minutos", type=float, default=15)
    args = parser.parse_args(argv)
    return modo_local() if args.local else modo_url(args)


if __name__ == "__main__":
    sys.exit(main())
