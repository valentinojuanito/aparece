"""Día 6: de dónde vino cada reserva (via), los contadores sin datos personales, las métricas del panel y la asistencia.

Nada de esto confirma, retiene ni cancela distinto que antes: via y los contadores son pistas para contar.
"""

import csv
import io
import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text

from app.db import sesion
from app.reservas import disponibilidad, metricas, pagos_mp, reservas, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Contador, Negocio, Pago, Reserva

from . import ayudas as A
from .ayudas import MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")
TEL = "11 5555-1234"
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}


@pytest.fixture()
def demo(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    return cliente


def horario(servicio="demo-consulta", hora="9:00", recurso="demo-dra-ana", dia=MIERCOLES):
    return armar_horario_id(servicio, recurso, bsas(dia, hora))


def reservar(cliente, **cambios):
    return cliente.post("/api/reservas/reservas",
                        json={"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL} | cambios)


def guardadas():
    with sesion() as s:
        return s.scalars(select(Reserva).order_by(Reserva.creado, Reserva.id)).all()


def contadores():
    with sesion() as s:
        return sorted((c.negocio_id, c.canal, c.via, c.paso, c.cantidad) for c in s.scalars(select(Contador)))


# --- A. via: de qué link vino la reserva ---


@pytest.mark.parametrize("enviado, guardado", [
    ("qr", "qr"), ("instagram", "instagram"), ("google", "google"), ("whatsapp_link", "whatsapp_link"), ("link", "link"), ("otro", "otro"),
    ("QR", "qr"), (" instagram ", "instagram"),
    ("tiktok", "otro"), ("<script>", "otro"), ("x" * 500, "otro"), ("dolor de muela", "otro"),
    (None, "link"), ("", "link"),
], ids=lambda v: repr(v)[:20])
def test_via_de_la_web_se_guarda_de_una_lista_fija(demo, enviado, guardado):
    cuerpo = {} if enviado is None else {"via": enviado}
    respuesta = reservar(demo, **cuerpo)
    assert respuesta.status_code == 201, respuesta.text
    assert [(r.origen, r.via) for r in guardadas()] == [("web", guardado)]
    # Lo que se mandó no vuelve en la respuesta ni se guarda en ningún otro lado.
    if enviado and enviado.strip().lower() not in metricas.VIAS:
        assert enviado not in respuesta.text


def test_via_no_es_un_permiso_ni_cambia_precio_ni_limites(demo):
    """Con via=qr o sin via: la misma seña, el mismo estado, el mismo vencimiento y el mismo tope de 3 retenidas."""
    vias = ["qr", None, "instagram", "whatsapp_link"]
    respuestas = []
    for n, via in enumerate(vias):
        cuerpo = {"horario_id": horario(hora=f"{9 + n}:00")} | ({} if via is None else {"via": via})
        respuestas.append(reservar(demo, **cuerpo))
    assert [r.status_code for r in respuestas] == [201, 201, 201, 409]  # el 4.º con seña del mismo teléfono: tope
    datos = [r.json() for r in respuestas[:3]]
    assert {d["estado"] for d in datos} == {"retenida"}
    assert {(d["servicio"]["sena"], d["servicio"]["precio"]) for d in datos} == {(5000, 25000)}
    assert {d["vence"] for d in datos} == {"2026-12-15T10:15:00-03:00"}
    assert "via" not in datos[0]  # la respuesta no cambió
    assert "Ese teléfono ya tiene 3 reservas" in respuestas[3].json()["detail"]


def test_via_no_confirma_ni_saltea_la_sena(demo):
    """Ningún valor de via confirma una reserva con seña: sigue retenida hasta el pago verificado de Mercado Pago."""
    for n, via in enumerate(["qr", "confirmada", "pagado", "admin"]):
        r = reservar(demo, horario_id=horario(hora=f"{9 + n}:00", recurso="demo-dr-luis"), via=via,
                     telefono=f"11 5555-{1000 + n}")
        assert r.status_code == 201 and r.json()["estado"] == "retenida" and r.json()["sena_pagada"] is False
    assert all(r.confirmada_en is None for r in guardadas())


def test_reserva_por_mcp_queda_sin_via(demo):
    publica = pagos_mp.reservar(horario("demo-limpieza"), "Ana Pérez", TEL, canal="claude")
    assert publica.estado == "confirmada"
    assert [(r.origen, r.via) for r in guardadas()] == [("claude", "")]


def test_via_es_solo_para_la_web():
    assert metricas.via_para("web", None) == "link"
    assert metricas.via_para("web", "qr") == "qr"
    for canal in ("claude", "chatgpt", "gemini", "whatsapp", "otro"):
        assert metricas.via_para(canal, "qr") == ""


def test_la_columna_via_no_usa_el_parametro_r(demo):
    """«r» es el número de reserva en /turnos: via tiene su propio nombre en la dirección y en el cuerpo."""
    assert reservar(demo, r="qr").status_code == 422
    assert [r.via for r in guardadas()] == []


# --- C. Contadores: solo números ---


def test_la_pagina_cuenta_una_visita_con_su_via(demo):
    for via in ("qr", "qr", "instagram", "cualquier-cosa"):
        assert demo.get("/api/reservas/negocios/consultorio-demo/servicios", params={"via": via}).status_code == 200
    # Sin via no cuenta: es la API leída por otro (un script, la página para compartir), no la página para reservar.
    assert demo.get("/api/reservas/negocios/consultorio-demo/servicios").status_code == 200
    # Un negocio que no existe no se cuenta.
    assert demo.get("/api/reservas/negocios/no-existe/servicios", params={"via": "qr"}).status_code == 404
    assert contadores() == [("consultorio-demo", "web", "instagram", "visita", 1),
                            ("consultorio-demo", "web", "otro", "visita", 1),
                            ("consultorio-demo", "web", "qr", "visita", 2)]


def test_el_contador_no_guarda_nada_de_la_persona(demo):
    demo.get("/api/reservas/negocios/consultorio-demo/servicios", params={"via": "Ana 1155551234"},
             headers={"User-Agent": "Mozilla/5.0 (Ana)"})
    with sesion() as s:
        filas = [dict(f._mapping) for f in s.execute(select(Contador.__table__))]
    assert len(filas) == 1
    assert set(filas[0]) == {"id", "fecha", "negocio_id", "canal", "via", "paso", "cantidad"}
    assert "Ana" not in repr(filas) and "1155551234" not in repr(filas) and "Mozilla" not in repr(filas)
    assert filas[0]["fecha"] == AHORA.astimezone(disponibilidad.ZONA_HORARIA).date()


def test_la_fecha_del_contador_es_la_de_argentina(demo):
    # 23:30 de Argentina del martes son las 2:30 UTC del miércoles: cuenta para el martes.
    metricas.contar("visita", "consultorio-demo", "web", "qr", ahora=bsas(MARTES, "23:30"))
    with sesion() as s:
        assert s.scalar(select(Contador.fecha)) == MARTES


def test_el_contador_suma_bien_con_20_pedidos_a_la_vez(demo):
    listos = threading.Barrier(20)
    errores = []

    def uno():
        try:
            listos.wait()
            metricas.contar("visita", "consultorio-demo", "web", "qr", ahora=AHORA)
        except Exception as error:  # noqa: BLE001
            errores.append(error)

    hilos = [threading.Thread(target=uno) for _ in range(20)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert not errores
    assert contadores() == [("consultorio-demo", "web", "qr", "visita", 20)]


def test_los_valores_del_contador_son_de_una_lista_fija(demo):
    with pytest.raises(ValueError):
        metricas.contar("reserva", "consultorio-demo", "web", "qr")
    with pytest.raises(ValueError):
        metricas.contar("visita", "consultorio-demo", "telegram", "qr")
    with pytest.raises(ValueError):
        metricas.contar("visita", "consultorio-demo", "web", "tiktok")


def test_si_el_contador_falla_la_pagina_y_la_reserva_siguen(demo, caplog):
    with sesion() as s:
        s.execute(text("DROP TABLE res_contadores"))
        s.commit()
    servicios = demo.get("/api/reservas/negocios/consultorio-demo/servicios", params={"via": "qr"})
    assert servicios.status_code == 200 and servicios.json()["negocio"]["id"] == "consultorio-demo"
    respuesta = reservar(demo, via="qr", horario_id=horario("demo-limpieza"))
    assert respuesta.status_code == 201 and respuesta.json()["estado"] == "confirmada"
    assert [r.via for r in guardadas()] == ["qr"]
    assert "Reservas: no se pudo contar" in caplog.text
    assert "Ana" not in caplog.text


def test_si_el_contador_falla_la_busqueda_del_agente_sigue(demo, monkeypatch):
    from .test_mcp_reservas import llamar

    def roto(*_, **__):
        raise RuntimeError("la base de los contadores no anda")

    monkeypatch.setattr(metricas, "_sumar", roto)
    resultado = llamar("ver_horarios", {"negocio_id": "consultorio-demo", "servicio_id": "demo-limpieza"})
    assert resultado.is_error is False and resultado.structured_content["horarios"]


def test_ver_horarios_por_mcp_cuenta_una_busqueda_con_su_canal(demo):
    from mcp.types import Implementation

    from .test_mcp_reservas import llamar

    argumentos = {"negocio_id": "consultorio-demo", "servicio_id": "demo-limpieza"}
    llamar("ver_horarios", argumentos, client_info=Implementation(name="claude-ai", version="1"))
    llamar("ver_horarios", argumentos, client_info=Implementation(name="claude-ai", version="1"))
    llamar("ver_horarios", argumentos, client_info=Implementation(name="openai-mcp", version="1"))
    # Un negocio que no existe no cuenta.
    llamar("ver_horarios", {"negocio_id": "no-existe", "servicio_id": "demo-limpieza"})
    assert contadores() == [("consultorio-demo", "chatgpt", "", "busqueda", 1),
                            ("consultorio-demo", "claude", "", "busqueda", 2)]


# --- C. Métricas en el panel ---


def _real(s, id_="estetica-real", **datos):
    """Un negocio real chico, abierto de lunes a viernes de 9 a 18, con un servicio con seña y otro sin seña."""
    n = A.negocio(s, nombre="Estética Real", id=id_, **datos)
    rec = A.recurso(s, n, horario=[((0, 1, 2, 3, 4), "9:00", "18:00")], id=f"{id_}-rec")
    A.servicio(s, n, nombre="Limpieza facial", duracion=30, id=f"{id_}-sin-sena")
    A.servicio(s, n, nombre="Peeling", duracion=30, sena=3000, id=f"{id_}-con-sena")
    return n, rec


def _reserva(s, negocio_id, recurso_id, servicio_id, inicio, creado, *, origen="web", via="link", estado="confirmada",
             sena=0, vence=None, confirmada_en=None, telefono="1155550000"):
    r = Reserva(negocio_id=negocio_id, servicio_id=servicio_id, recurso_id=recurso_id, inicio=inicio,
                fin=inicio + timedelta(minutes=30), estado=estado, vence=vence, origen=origen, via=via, sena=sena,
                cliente_nombre="Ana Pérez", cliente_telefono=telefono, creado=creado, confirmada_en=confirmada_en)
    s.add(r)
    s.flush()
    return r


@pytest.fixture()
def con_datos(demo):
    """Reservas armadas a mano en un negocio real, en uno de prueba y en el demo, más contadores."""
    lunes_10 = bsas(A.LUNES, "10:00")
    with sesion() as s:
        real, rec = _real(s)
        amigo, rec_amigo = _real(s, id_="amigo-prueba", prueba=True)
        s.commit()
        sin, con = "estetica-real-sin-sena", "estetica-real-con-sena"
        turno = bsas(MIERCOLES, "11:00")
        # Por el QR: una con seña que se pagó a los 6 minutos, una que venció sin pagar, una sin seña hecha un
        # domingo a las 23 (fuera de horario) que asistió, y una sin seña que faltó.
        pagada = _reserva(s, real.id, rec.id, con, turno, lunes_10, via="qr", estado="confirmada", sena=3000,
                          vence=lunes_10 + timedelta(minutes=15), confirmada_en=lunes_10 + timedelta(minutes=6))
        s.add(Pago(reserva_id=pagada.id, negocio_id=real.id, monto=3000, estado="aprobado", mp_payment_id="1",
                   pagado=lunes_10 + timedelta(minutes=5)))
        _reserva(s, real.id, rec.id, con, turno + timedelta(hours=1), lunes_10, via="qr", estado="vencida", sena=3000,
                 vence=lunes_10 + timedelta(minutes=15))
        domingo_23 = bsas(A.LUNES - timedelta(days=1), "23:00")
        _reserva(s, real.id, rec.id, sin, bsas(A.LUNES, "9:00"), domingo_23, via="qr", estado="asistio",
                 confirmada_en=domingo_23)
        _reserva(s, real.id, rec.id, sin, bsas(A.LUNES, "9:30"), lunes_10, via="qr", estado="ausente",
                 confirmada_en=lunes_10)
        # Por Instagram: una cancelada que había estado confirmada. Por Claude: una retenida con seña que se pagó a
        # los 10 minutos y una retenida todavía viva (después de las 18: fuera de horario).
        _reserva(s, real.id, rec.id, sin, turno + timedelta(hours=2), lunes_10, via="instagram", estado="cancelada",
                 confirmada_en=lunes_10)
        por_claude = _reserva(s, real.id, rec.id, con, turno + timedelta(hours=3), lunes_10, origen="claude", via="",
                              sena=3000, vence=lunes_10 + timedelta(minutes=15),
                              confirmada_en=lunes_10 + timedelta(minutes=10))
        s.add(Pago(reserva_id=por_claude.id, negocio_id=real.id, monto=3000, estado="aprobado", mp_payment_id="2",
                   pagado=lunes_10 + timedelta(minutes=9)))
        tarde = bsas(A.LUNES, "19:00")
        _reserva(s, real.id, rec.id, con, turno + timedelta(hours=4), tarde, origen="claude", via="", estado="retenida",
                 sena=3000, vence=AHORA + timedelta(minutes=10))
        # Del negocio de prueba y del demo: no tienen que aparecer salvo con incluir_demo.
        _reserva(s, amigo.id, rec_amigo.id, "amigo-prueba-sin-sena", turno, lunes_10, via="qr",
                 confirmada_en=lunes_10)
        _reserva(s, "consultorio-demo", "demo-dra-ana", "demo-limpieza", turno, lunes_10, via="qr",
                 confirmada_en=lunes_10)
        # Fuera del rango pedido: una de la semana anterior.
        _reserva(s, real.id, rec.id, sin, turno, lunes_10 - timedelta(days=7), via="qr", confirmada_en=lunes_10)
        s.commit()
    for _ in range(10):
        metricas.contar("visita", "estetica-real", "web", "qr", ahora=bsas(A.LUNES, "9:00"))
    metricas.contar("visita", "estetica-real", "web", "instagram", ahora=bsas(A.LUNES, "9:00"))
    metricas.contar("busqueda", "estetica-real", "claude", "", ahora=bsas(A.LUNES, "9:00"))
    metricas.contar("visita", "amigo-prueba", "web", "qr", ahora=bsas(A.LUNES, "9:00"))
    metricas.contar("visita", "consultorio-demo", "web", "qr", ahora=bsas(A.LUNES, "9:00"))
    return demo


def _metricas(cliente, **params):
    respuesta = cliente.get("/api/reservas/admin/metricas", params={"desde": "2026-12-13", "hasta": "2026-12-15"}
                            | params, headers=PANEL)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta


def _fila(datos, canal, via, de_prueba=False):
    return next(f for f in datos["filas"] if (f["canal"], f["via"], f["de_prueba"]) == (canal, via, de_prueba))


def test_metricas_por_canal_y_via(con_datos):
    datos = _metricas(con_datos).json()
    assert datos["desde"] == "2026-12-13" and datos["hasta"] == "2026-12-15"
    assert datos["incluye_demo_y_prueba"] is False
    assert [n["id"] for n in datos["negocios"]] == ["estetica-real"]
    assert [(f["canal"], f["via"]) for f in datos["filas"]] == [("claude", ""), ("web", "instagram"), ("web", "qr")]

    qr = _fila(datos, "web", "qr")
    assert qr == {
        "canal": "web", "via": "qr", "de_prueba": False, "visitas": 10, "busquedas": 0, "reservas": 4,
        "retenidas": 2, "confirmadas": 3, "vencidas_sin_pagar": 1, "canceladas": 0, "asistio": 1, "ausente": 1,
        "senas_cobradas": 1, "senas_pesos": 3000, "porcentaje_retenidas_confirmadas": 50.0,
        "minutos_promedio_retener_a_confirmar": 6.0, "fuera_de_horario": 1,
        # La lista de espera (mejora 3): acá nadie se anotó. Sus números se prueban en test_espera.py.
        "esperas": 0, "ofertas_mandadas": 0, "turnos_recuperados": 0, "senas_recuperadas_pesos": 0,
    }
    instagram = _fila(datos, "web", "instagram")
    assert (instagram["visitas"], instagram["reservas"], instagram["confirmadas"], instagram["canceladas"]) == (1, 1, 1, 1)
    assert instagram["porcentaje_retenidas_confirmadas"] is None  # sin retenidas no hay porcentaje
    claude = _fila(datos, "claude", "")
    assert (claude["busquedas"], claude["reservas"], claude["retenidas"], claude["confirmadas"]) == (1, 2, 2, 1)
    assert claude["porcentaje_retenidas_confirmadas"] == 50.0 and claude["minutos_promedio_retener_a_confirmar"] == 10.0
    assert claude["fuera_de_horario"] == 1 and claude["senas_pesos"] == 3000

    [total] = datos["totales"]
    assert total["canal"] == "total" and total["de_prueba"] is False
    assert (total["visitas"], total["busquedas"], total["reservas"], total["senas_pesos"]) == (11, 1, 7, 6000)
    assert total["porcentaje_retenidas_confirmadas"] == 50.0 and total["minutos_promedio_retener_a_confirmar"] == 8.0


def test_metricas_sin_el_demo_ni_los_de_prueba_por_defecto(con_datos):
    datos = _metricas(con_datos).json()
    assert all(not f["de_prueba"] for f in datos["filas"] + datos["totales"])
    assert sum(f["reservas"] for f in datos["filas"]) == 7
    # Pedido justo el demo, sin incluir_demo: vacío, y lo dice.
    solo_demo = _metricas(con_datos, negocio_id="consultorio-demo").json()
    assert solo_demo["filas"] == [] and any("incluir_demo=1" in a for a in solo_demo["avisos"])


def test_metricas_con_el_demo_lo_separan_y_lo_dicen(con_datos):
    datos = _metricas(con_datos, incluir_demo=1).json()
    assert datos["incluye_demo_y_prueba"] is True
    assert {(n["id"], n["de_prueba"]) for n in datos["negocios"]} == {
        ("estetica-real", False), ("amigo-prueba", True), ("consultorio-demo", True), ("estetica-demo", True),
        ("dental-demo", True), ("sonrisas-demo", True)}
    de_prueba = _fila(datos, "web", "qr", de_prueba=True)
    assert (de_prueba["visitas"], de_prueba["reservas"]) == (2, 2)
    # Lo real no cambia por mostrar lo de prueba: van en filas y totales aparte.
    assert _fila(datos, "web", "qr") == _fila(_metricas(con_datos).json(), "web", "qr")
    assert [t["de_prueba"] for t in datos["totales"]] == [False, True]
    assert any("de prueba" in a for a in datos["avisos"])


def test_metricas_de_un_negocio_y_fuera_de_rango(con_datos):
    datos = _metricas(con_datos, negocio_id="estetica-real", desde="2026-12-01", hasta="2026-12-31").json()
    assert sum(f["reservas"] for f in datos["filas"]) == 8  # suma la de la semana anterior
    vacio = _metricas(con_datos, desde="2026-12-16", hasta="2026-12-16").json()
    assert vacio["filas"] == [] and vacio["totales"][0]["reservas"] == 0
    assert con_datos.get("/api/reservas/admin/metricas", params={"negocio_id": "no-existe"},
                         headers=PANEL).status_code == 404


@pytest.mark.parametrize("params", [
    {"desde": "15/12/2026"}, {"desde": "2026-12-15", "hasta": "2026-12-01"}, {"desde": "2024-01-01", "hasta": "2026-12-15"},
    {"formato": "xlsx"}, {"motivo": "dolor"},
])
def test_metricas_con_parametros_que_no_valen_da_422(con_datos, params):
    respuesta = con_datos.get("/api/reservas/admin/metricas", params=params, headers=PANEL)
    assert respuesta.status_code == 422


def test_metricas_sin_fechas_son_los_ultimos_30_dias(con_datos):
    datos = con_datos.get("/api/reservas/admin/metricas", headers=PANEL).json()
    assert (datos["desde"], datos["hasta"]) == ("2026-11-16", "2026-12-15")


def test_el_csv_tiene_los_mismos_numeros_que_el_json(con_datos):
    for params in ({}, {"incluir_demo": 1}):
        datos = _metricas(con_datos, **params).json()
        respuesta = _metricas(con_datos, formato="csv", **params)
        assert respuesta.headers["content-type"].startswith("text/csv")
        assert "attachment" in respuesta.headers["content-disposition"]
        filas = list(csv.DictReader(io.StringIO(respuesta.text)))
        esperado = datos["filas"] + datos["totales"]
        assert len(filas) == len(esperado)
        for de_csv, de_json in zip(filas, esperado):
            assert list(de_csv) == list(de_json)
            for campo, valor in de_json.items():
                if isinstance(valor, bool):
                    assert de_csv[campo] == ("si" if valor else "no")
                elif valor is None:
                    assert de_csv[campo] == ""
                else:
                    assert de_csv[campo] == str(valor), campo


def test_el_csv_para_excel_en_castellano_tiene_los_mismos_numeros_que_el_json(con_datos):
    """formato=csv_ar: punto y coma entre columnas, coma decimal y BOM UTF-8, para que Excel en castellano lo abra en
    columnas y con los decimales bien. Mismas filas, columnas y totales que el JSON."""
    for params in ({}, {"incluir_demo": 1}):
        datos = _metricas(con_datos, **params).json()
        respuesta = _metricas(con_datos, formato="csv_ar", **params)
        assert respuesta.headers["content-type"].startswith("text/csv")
        assert respuesta.headers["content-type"].lower().endswith("charset=utf-8")
        disposicion = respuesta.headers["content-disposition"]
        assert "attachment" in disposicion and disposicion.endswith('.csv"')
        crudo = respuesta.content
        assert crudo.startswith(b"\xef\xbb\xbf")  # BOM UTF-8: sin él, Excel lee «Ã©» en lugar de «é»
        texto = crudo[3:].decode("utf-8")
        assert not texto.startswith("\ufeff")  # un solo BOM
        filas = list(csv.DictReader(io.StringIO(texto), delimiter=";"))
        esperado = datos["filas"] + datos["totales"]
        assert len(filas) == len(esperado)
        decimales = 0
        for de_csv, de_json in zip(filas, esperado):
            assert list(de_csv) == list(de_json)
            for campo, valor in de_json.items():
                if isinstance(valor, bool):
                    assert de_csv[campo] == ("si" if valor else "no")
                elif valor is None:
                    assert de_csv[campo] == ""
                elif isinstance(valor, float):
                    assert "." not in de_csv[campo] and "," in de_csv[campo], campo
                    assert float(de_csv[campo].replace(",", ".")) == valor, campo
                    decimales += 1
                else:
                    assert de_csv[campo] == str(valor), campo
        assert decimales > 0  # el ejemplo tiene porcentajes y promedios, para probar la coma
    # El csv de siempre no cambió: coma entre columnas, punto decimal y sin BOM.
    comun = _metricas(con_datos, formato="csv")
    assert not comun.content.startswith(b"\xef\xbb\xbf")
    assert comun.text.splitlines()[0].startswith("canal,via,de_prueba,")
    assert ",50.0," in comun.text


def test_metricas_piden_la_clave_como_el_resto_del_panel(con_datos, monkeypatch):
    ruta = "/api/reservas/admin/metricas"
    assert con_datos.get(ruta).status_code == 401
    assert con_datos.get(ruta, headers={"X-Clave": "otra"}).status_code == 401
    assert con_datos.get(ruta, params={"formato": "csv"}).status_code == 401
    assert con_datos.get(ruta, params={"formato": "csv_ar"}).status_code == 401
    monkeypatch.delenv("ADMIN_CLAVE")
    assert con_datos.get(ruta, headers=PANEL).status_code == 503
    monkeypatch.setenv("ADMIN_CLAVE", "corta")
    assert con_datos.get(ruta, headers={"X-Clave": "corta"}).status_code == 503


def test_la_reserva_guarda_cuando_se_confirmo(demo):
    """Sin seña, al reservar; con seña, cuando entra el pago verificado (registrar_pago), nunca antes."""
    sin = reservar(demo, horario_id=horario("demo-limpieza")).json()
    con = reservar(demo, horario_id=horario(hora="11:00")).json()
    with sesion() as s:
        assert s.get(Reserva, sin["reserva_id"]).confirmada_en == AHORA
        assert s.get(Reserva, con["reserva_id"]).confirmada_en is None
    pagado = AHORA + timedelta(minutes=4)
    assert reservas.registrar_pago(con["reserva_id"], "123", monto=5000, pagado=pagado,
                                   ahora=pagado + timedelta(minutes=1)) == "confirmada"
    with sesion() as s:
        assert s.get(Reserva, con["reserva_id"]).confirmada_en == pagado + timedelta(minutes=1)


# --- C. Asistencia: asistió o faltó, desde el panel ---


def _confirmada_que_ya_paso(demo):
    publica = reservar(demo, horario_id=horario("demo-limpieza")).json()  # miércoles 9:00 a 9:45
    return publica["reserva_id"]


def _asistencia(cliente, reserva_id, estado, **extra):
    return cliente.post(f"/api/reservas/admin/reservas/{reserva_id}/asistencia", json={"estado": estado} | extra,
                        headers=PANEL)


@pytest.mark.parametrize("estado", ["asistio", "ausente"])
def test_marcar_asistencia_despues_del_turno(demo, monkeypatch, estado):
    numero = _confirmada_que_ya_paso(demo)
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "9:45"))
    respuesta = _asistencia(demo, numero, estado)
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["estado"] == estado
    assert [r.estado for r in guardadas()] == [estado]
    # Marcar lo mismo otra vez es un reintento: no es un error.
    assert _asistencia(demo, numero, estado).status_code == 200
    # Cambiar de idea no: la máquina de estados va de confirmada a asistio o ausente, y ahí termina.
    otro = "ausente" if estado == "asistio" else "asistio"
    assert _asistencia(demo, numero, otro).status_code == 409


def test_marcar_asistencia_antes_de_que_termine_el_turno_da_error(demo, monkeypatch):
    numero = _confirmada_que_ya_paso(demo)
    for hora in ("10:00", "9:00", "9:44"):  # el martes antes, al empezar, y un minuto antes de terminar
        momento = bsas(MIERCOLES, hora) if hora != "10:00" else AHORA
        monkeypatch.setattr(disponibilidad, "_ahora", lambda m=momento: m)
        respuesta = _asistencia(demo, numero, "asistio")
        assert respuesta.status_code == 409 and "todavía no terminó" in respuesta.json()["detail"]
    assert [r.estado for r in guardadas()] == ["confirmada"]
    with pytest.raises(reservas.TransicionInvalida):
        reservas.marcar_asistencia(numero, "ausente", ahora=bsas(MIERCOLES, "9:30"))


def test_solo_se_marca_la_asistencia_de_una_confirmada(demo, monkeypatch):
    retenida = reservar(demo).json()["reserva_id"]  # con seña, sin pagar: vence
    cancelada = reservar(demo, horario_id=horario("demo-limpieza", "11:00")).json()["reserva_id"]
    demo.post(f"/api/reservas/admin/reservas/{cancelada}/cancelacion", headers=PANEL)
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "18:00"))
    for numero in (retenida, cancelada):
        assert _asistencia(demo, numero, "asistio").status_code == 409
    assert _asistencia(demo, "no-existe", "asistio").status_code == 404


@pytest.mark.parametrize("cuerpo", [{"estado": "confirmada"}, {"estado": "cancelada"}, {"estado": "vino tarde"}, {},
                                    {"estado": "asistio", "nota": "llegó con dolor"}])
def test_la_asistencia_es_solo_el_estado(demo, monkeypatch, cuerpo):
    numero = _confirmada_que_ya_paso(demo)
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "18:00"))
    respuesta = demo.post(f"/api/reservas/admin/reservas/{numero}/asistencia", json=cuerpo, headers=PANEL)
    assert respuesta.status_code == 422
    assert "dolor" not in respuesta.text
    assert [r.estado for r in guardadas()] == ["confirmada"]


def test_la_asistencia_pide_la_clave(demo, monkeypatch):
    numero = _confirmada_que_ya_paso(demo)
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "18:00"))
    ruta = f"/api/reservas/admin/reservas/{numero}/asistencia"
    assert demo.post(ruta, json={"estado": "asistio"}).status_code == 401
    monkeypatch.delenv("ADMIN_CLAVE")
    assert demo.post(ruta, json={"estado": "asistio"}, headers=PANEL).status_code == 503
    assert [r.estado for r in guardadas()] == ["confirmada"]


def test_las_metricas_cuentan_la_asistencia_marcada(demo, monkeypatch):
    numero = _confirmada_que_ya_paso(demo)
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "18:00"))
    _asistencia(demo, numero, "ausente")
    datos = demo.get("/api/reservas/admin/metricas", params={"desde": "2026-12-15", "hasta": "2026-12-16",
                                                             "incluir_demo": 1}, headers=PANEL).json()
    fila = _fila(datos, "web", "link", de_prueba=True)
    assert (fila["confirmadas"], fila["ausente"], fila["asistio"]) == (1, 1, 0)


# --- La migración: una base que ya tenía las tablas del día 5 ---


def test_la_migracion_agrega_las_columnas_nuevas_sin_tocar_lo_que_habia(tmp_path):
    from sqlalchemy import create_engine, inspect

    from app import db

    url = f"sqlite:///{tmp_path / 'vieja.db'}"
    motor = create_engine(url)
    with motor.begin() as con:
        con.execute(text("CREATE TABLE res_negocios (id VARCHAR(32) PRIMARY KEY, nombre VARCHAR(120))"))
        con.execute(text("CREATE TABLE res_reservas (id VARCHAR(32) PRIMARY KEY, origen VARCHAR(40))"))
        con.execute(text("INSERT INTO res_negocios VALUES ('viejo', 'Negocio viejo')"))
        con.execute(text("INSERT INTO res_reservas VALUES ('r1', 'claude')"))
    motor.dispose()
    db.iniciar(url)
    db.iniciar(url)  # dos veces: no cambia nada
    revisor = inspect(db._engine)
    assert {"via", "confirmada_en", "asistencia_marcada", "asistencia_deshecha"} <= {
        c["name"] for c in revisor.get_columns("res_reservas")}
    assert {"prueba", "faltas_de_cada_10", "mostrador_desde", "resumen_llave", "resumen_baja"} <= {c["name"] for c in revisor.get_columns("res_negocios")}
    with db._engine.connect() as con:
        assert con.execute(text("SELECT origen, via, confirmada_en FROM res_reservas")).one() == ("claude", "", None)
        assert con.execute(text("SELECT prueba FROM res_negocios")).scalar() in (0, False)
    db._engine.dispose()
