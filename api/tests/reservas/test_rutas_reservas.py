"""La API REST para la web: buscar, ver servicios, reservar, ver y cancelar. El mismo motor y las mismas reglas que MCP."""

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import catalogo, disponibilidad, reservas, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Reserva

from .ayudas import MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")
TEL = "11 5555-1234"
COD = "codigo-de-la-web-para-ver-y-canc"  # el que genera el navegador al reservar (32 caracteres)
NO_ENCONTRADA = "No encontramos una reserva con ese número y ese teléfono."
NO_ENCONTRADA_CON_CODIGO = "No encontramos una reserva con ese número y ese código."


@pytest.fixture()
def demo(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    return cliente


def horario(servicio="demo-consulta", hora="9:00"):
    return armar_horario_id(servicio, "demo-dra-ana", bsas(MIERCOLES, hora))


def reservar(cliente, **cambios):
    return cliente.post("/api/reservas/reservas",
                        json={"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL} | cambios)


def guardadas():
    with sesion() as s:
        return s.scalars(select(Reserva).order_by(Reserva.creado)).all()


def test_buscar_y_ver_servicios_es_lo_mismo_que_las_tools(demo):
    respuesta = demo.get("/api/reservas/negocios", params={"texto": "Consultorio Demo"})
    assert respuesta.status_code == 200
    assert respuesta.json() == catalogo.buscar_negocios(texto="Consultorio Demo").model_dump(mode="json")
    assert [n["negocio_id"] for n in respuesta.json()["negocios"]] == ["consultorio-demo"]

    respuesta = demo.get("/api/reservas/negocios/consultorio-demo/servicios")
    assert respuesta.status_code == 200
    assert respuesta.json() == catalogo.ver_servicios("consultorio-demo").model_dump(mode="json")

    assert demo.get("/api/reservas/negocios/no-existe/servicios").status_code == 404
    assert demo.get("/api/reservas/negocios", params={"texto": "x" * 101}).status_code == 422


def test_reservar_ver_y_cancelar_desde_la_web(demo):
    respuesta = reservar(demo, email="ana@ejemplo.com", codigo=COD)
    assert respuesta.status_code == 201
    reserva = respuesta.json()
    assert reserva["estado"] == "retenida" and reserva["vence"] == "2026-12-15T10:15:00-03:00"
    assert reserva["cliente"]["telefono"] == "+549******1234" and "5491155551234" not in respuesta.text
    assert COD not in respuesta.text  # el código lo tiene el navegador; la API nunca lo devuelve
    assert [r.origen for r in guardadas()] == ["web"]

    numero = reserva["reserva_id"]
    vista = demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"codigo": COD})
    assert vista.status_code == 200 and vista.json()["reserva_id"] == numero and COD not in vista.text
    # Con el teléfono también se ve (hasta que termina el turno), pero no se cancela.
    vista = demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"telefono": "+54 9 11 5555-1234"})
    assert vista.status_code == 200 and vista.json()["reserva_id"] == numero
    con_telefono = demo.post(f"/api/reservas/reservas/{numero}/cancelacion", json={"telefono": TEL})
    assert con_telefono.status_code == 422 and "«codigo»" in con_telefono.json()["detail"]

    cancelada = demo.post(f"/api/reservas/reservas/{numero}/cancelacion", json={"codigo": COD})
    assert cancelada.status_code == 200 and cancelada.json()["estado"] == "cancelada"
    otra_vez = demo.post(f"/api/reservas/reservas/{numero}/cancelacion", json={"codigo": COD})
    assert otra_vez.status_code == 200 and "Esa reserva ya estaba cancelada: no cambió nada." in otra_vez.json()["avisos"]
    # El horario volvió a estar libre.
    libres = demo.get("/api/reservas/negocios/consultorio-demo/horarios",
                      params={"servicio_id": "demo-consulta", "desde": "2026-12-16", "hasta": "2026-12-16"}).json()
    assert horario() in [h["horario_id"] for h in libres["horarios"]]


def test_sin_sena_queda_confirmada_y_repetir_devuelve_200(demo):
    primera = reservar(demo, horario_id=horario("demo-limpieza"))
    segunda = reservar(demo, horario_id=horario("demo-limpieza"))
    assert (primera.status_code, segunda.status_code) == (201, 200)
    assert primera.json()["estado"] == "confirmada" and segunda.json()["ya_existia"] is True
    assert segunda.json()["reserva_id"] == primera.json()["reserva_id"] and len(guardadas()) == 1


def test_el_sexto_turno_sin_sena_del_mismo_telefono_da_409(demo):
    """El tope de 5 turnos sin seña por delante, por teléfono y por negocio: 409, como el tope de retenidas."""
    for hora in ("9:00", "10:00", "11:00", "12:00", "13:00"):
        assert reservar(demo, horario_id=horario("demo-limpieza", hora)).status_code == 201
    sexto = reservar(demo, horario_id=horario("demo-limpieza", "14:00"))
    assert sexto.status_code == 409
    # En el demo no se manda a llamar a un negocio inventado.
    assert sexto.json() == {"detail": "Ese teléfono ya tiene 5 reservas de prueba por delante en este negocio de "
                                      "demostración. Para hacer otra, cancelá alguna o esperá a que pasen."}
    assert len(guardadas()) == 5
    # El pedido repetido de una que ya existe sigue devolviéndola, y otro teléfono reserva sin problema.
    assert reservar(demo, horario_id=horario("demo-limpieza", "9:00")).status_code == 200
    de_otro = reservar(demo, horario_id=horario("demo-limpieza", "14:00"), nombre="Beto Gómez", telefono="11 5555-9999")
    assert de_otro.status_code == 201 and de_otro.json()["estado"] == "confirmada"


def test_los_errores_con_su_codigo_y_el_mismo_texto_que_por_mcp(demo):
    reservar(demo)
    ocupado = reservar(demo, nombre="Beto Gómez", telefono="11 5555-9999")
    assert ocupado.status_code == 409
    assert ocupado.json()["detail"] == "Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro."

    sin_caracteristica = reservar(demo, telefono="5555-1234", horario_id=horario(hora="9:30"))
    assert sin_caracteristica.status_code == 422 and "característica" in sin_caracteristica.json()["detail"]

    inventado = reservar(demo, horario_id="h1_inventado")
    assert inventado.status_code == 422

    numero = guardadas()[0].id
    ajeno = demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"telefono": "11 5555-9999"})
    no_existe = demo.post(f"/api/reservas/reservas/{'0' * 32}/consulta", json={"telefono": TEL})
    assert (ajeno.status_code, no_existe.status_code) == (404, 404)
    assert ajeno.json() == no_existe.json() == {"detail": NO_ENCONTRADA}
    for ruta in ("consulta", "cancelacion"):
        otro_codigo = demo.post(f"/api/reservas/reservas/{numero}/{ruta}", json={"codigo": "x" * 32})
        assert otro_codigo.status_code == 404 and otro_codigo.json() == {"detail": NO_ENCONTRADA_CON_CODIGO}
        mal_formado = demo.post(f"/api/reservas/reservas/{numero}/{ruta}", json={"codigo": "abc"})
        assert mal_formado.status_code == 422 and "32 letras" in mal_formado.json()["detail"]
    sin_nada = demo.post(f"/api/reservas/reservas/{numero}/consulta", json={})
    assert sin_nada.status_code == 422 and "teléfono" in sin_nada.json()["detail"]


@pytest.mark.parametrize("cambios", [
    {"nombre": "Juan Pérez lumbalgia"},
    {"nombre": "Ana Pérez hipertensa"},
    {"email": "juan.lumbalgia@ejemplo.com.ar"},
], ids=["nombre_con_un_cuadro_de_kinesiologia", "nombre_con_un_adjetivo", "email_con_un_cuadro_de_kinesiologia"])
def test_un_cuadro_de_kinesiologia_en_el_nombre_o_en_el_email_no_se_guarda(demo, cambios):
    """Regla 3, para los rubros que no son odontología: el filtro también conoce sus cuadros."""
    respuesta = reservar(demo, **cambios)

    assert respuesta.status_code == 422 and "datos de salud" in respuesta.json()["detail"]
    assert "lumbalgia" not in respuesta.text and "hipertensa" not in respuesta.text
    assert guardadas() == []


@pytest.mark.parametrize("cuerpo", [{}, {"codigo": None}, {"codigo": ""}, {"telefono": TEL},
                                    {"codigo": None, "telefono": TEL}])
def test_cancelar_desde_la_web_sin_codigo_no_cancela(demo, cuerpo):
    """Sin el código no se cancela: ni con el cuerpo vacío, ni con null, ni con el teléfono (aunque sea el correcto)."""
    numero = reservar(demo, horario_id=horario("demo-limpieza")).json()["reserva_id"]
    respuesta = demo.post(f"/api/reservas/reservas/{numero}/cancelacion", json=cuerpo)
    assert respuesta.status_code == 422
    assert guardadas()[0].estado == "confirmada"


def test_codigo_vale_dice_si_el_link_de_la_pagina_sirve(demo):
    """La web genera el código antes de mandar el pedido. Si el pedido vuelve como ya_existia (un reintento, o la misma
    reserva desde otra pestaña con otro código), el código nuevo no se registró: codigo_vale se lo dice a la página."""
    otro = "otro-codigo-de-la-web-0123456789"
    primera = reservar(demo, codigo=COD)
    assert (primera.status_code, primera.json()["codigo_vale"]) == (201, True)
    reintento = reservar(demo, codigo=COD)  # el mismo pedido otra vez (se cortó la respuesta)
    assert (reintento.status_code, reintento.json()["ya_existia"], reintento.json()["codigo_vale"]) == (200, True, True)
    otra_pestana = reservar(demo, codigo=otro)
    assert (otra_pestana.status_code, otra_pestana.json()["codigo_vale"]) == (200, False)
    sin_codigo = reservar(demo)
    assert (sin_codigo.status_code, sin_codigo.json()["codigo_vale"]) == (200, None)
    numero = primera.json()["reserva_id"]
    # El que vale abre la reserva; el otro, no (no quedó registrado).
    assert demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"codigo": COD}).status_code == 200
    assert demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"codigo": otro}).status_code == 404
    assert otro not in otra_pestana.text and COD not in primera.text


def test_tres_retenidas_por_telefono(demo):
    for hora in ("9:00", "9:30", "10:00"):
        assert reservar(demo, horario_id=horario(hora=hora)).status_code == 201
    cuarta = reservar(demo, horario_id=horario(hora="10:30"))
    assert cuarta.status_code == 409 and "3 reservas esperando" in cuarta.json()["detail"]


@pytest.mark.parametrize("ruta, cuerpo", [
    ("/api/reservas/reservas", {"horario_id": "h", "nombre": "Ana Pérez", "telefono": TEL, "motivo": "dolor de muela"}),
    ("/api/reservas/reservas", {"horario_id": "h", "nombre": "Ana Pérez", "telefono": TEL, "notas": "alergia"}),
    ("/api/reservas/reservas/abc/consulta", {"telefono": TEL, "sintomas": "fiebre"}),
    ("/api/reservas/reservas/abc/cancelacion", {"codigo": COD, "motivo": "fiebre"}),
])
def test_no_se_aceptan_campos_de_mas_ni_se_repiten(demo, ruta, cuerpo):
    if "horario_id" in cuerpo:
        cuerpo["horario_id"] = horario()
    respuesta = demo.post(ruta, json=cuerpo)
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"].startswith("No se acepta «") and "datos de salud" in respuesta.json()["detail"]
    for valor in ("muela", "alergia", "fiebre"):
        assert valor not in respuesta.text
    assert guardadas() == []


def test_el_limite_por_ip_frena_lo_que_escribe_y_lo_que_lee_en_baldes_separados(base, monkeypatch):
    """Día 4: el mismo límite por IP que /mcp (RESERVAS_MCP_LLAMADAS_POR_MINUTO), en dos baldes: lo que escribe
    (reservar, cancelar) y lo que lee (negocios, servicios, horarios, ver una reserva). Así la pantalla que espera el
    pago, que consulta seguido, no le gasta el balde a reservar."""
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "2")
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as web:  # un arranque nuevo, ya con el límite en 2
        escrituras = [web.post("/api/reservas/reservas", json={"horario_id": "h", "nombre": "Ana", "telefono": TEL})
                      for _ in range(3)]
        assert [r.status_code for r in escrituras] == [422, 422, 429]
        demasiados = escrituras[-1]
        assert int(demasiados.headers["retry-after"]) >= 1
        assert demasiados.json()["detail"].startswith("Llegaron muchos pedidos seguidos")
        assert web.post("/api/reservas/reservas/abc/cancelacion", json={"codigo": COD}).status_code == 429
        lecturas = [web.post("/api/reservas/reservas/abc/consulta", json={"telefono": TEL}).status_code,
                    web.get("/api/reservas/negocios").status_code,
                    web.get("/api/reservas/negocios").status_code]
        assert lecturas == [404, 200, 429]
        assert web.get("/api/reservas/negocios/x/servicios").status_code == 429
        assert web.get("/api/reservas/negocios/x/horarios", params={"servicio_id": "y"}).status_code == 429


def test_si_la_base_esta_ocupada_se_pide_reintentar(demo, monkeypatch):
    def ocupada(*_, **__):
        raise reservas.BaseOcupada("La base está ocupada en este momento: probá de nuevo en unos segundos.")

    monkeypatch.setattr(reservas, "retener", ocupada)
    respuesta = reservar(demo)
    assert respuesta.status_code == 503 and respuesta.headers["retry-after"] == "2"


def test_el_telefono_nunca_va_en_la_direccion(demo):
    esquema = demo.get("/openapi.json").json()
    for ruta, metodos in esquema["paths"].items():
        if not ruta.startswith("/api/reservas"):
            continue
        for metodo, detalle in metodos.items():
            nombres = {p["name"] for p in detalle.get("parameters", [])}
            assert "telefono" not in nombres, (metodo, ruta)


def test_los_telefonos_equivocados_cierran_la_reserva_para_todas_las_conexiones(demo):
    """Si contara por conexión, quien tiene un código ajeno probaría teléfonos cambiando de IP hasta adivinarlo."""
    from fastapi.testclient import TestClient

    codigo = reservar(demo).json()["reserva_id"]
    for n in range(5):
        otro = TestClient(demo.app, client=(f"200.1.1.{n}", 50000))  # la app ya arrancó con «demo»
        assert otro.post(f"/api/reservas/reservas/{codigo}/consulta", json={"telefono": f"11 5555-{9000 + n}"}) \
            .status_code == 404
    duena = TestClient(demo.app, client=("200.2.2.2", 50000))
    cerrada = duena.post(f"/api/reservas/reservas/{codigo}/consulta", json={"telefono": TEL})
    assert cerrada.status_code == 404 and cerrada.json() == {"detail": NO_ENCONTRADA}


def test_los_telefonos_equivocados_no_le_cierran_la_reserva_a_quien_tiene_el_codigo(demo):
    """Día 4: el camino del teléfono ya solo sirve para ver. Con el código, la dueña ve y cancela igual."""
    from fastapi.testclient import TestClient

    numero = reservar(demo, codigo=COD).json()["reserva_id"]
    for n in range(5):
        otro = TestClient(demo.app, client=(f"200.1.1.{n}", 50000))
        assert otro.post(f"/api/reservas/reservas/{numero}/consulta", json={"telefono": f"11 5555-{9000 + n}"}) \
            .status_code == 404
    duena = TestClient(demo.app, client=("200.2.2.2", 50000))
    assert duena.post(f"/api/reservas/reservas/{numero}/consulta", json={"codigo": COD}).status_code == 200
    cancelada = duena.post(f"/api/reservas/reservas/{numero}/cancelacion", json={"codigo": COD})
    assert cancelada.status_code == 200 and cancelada.json()["estado"] == "cancelada"


@pytest.mark.parametrize("ruta, cuerpo, falta", [
    ("/api/reservas/reservas", {"horario_id": "h", "nombre": "Ana Pérez", "motivo": "dolor de muela, embarazada"},
     "telefono"),
    ("/api/reservas/reservas", {"horario_id": "h", "nombre": "Ana Pérez", "telefono": 1155551234,
                                "sintomas": "fiebre"}, "telefono"),
    ("/api/reservas/reservas/abc/consulta", {"telefono": 1155551234, "sintomas": "fiebre y vómitos"}, "telefono"),
    ("/api/reservas/reservas/abc/cancelacion", {"motivo": "dolor de muela"}, "codigo"),
])
def test_un_pedido_mal_armado_no_repite_lo_que_se_mando(demo, ruta, cuerpo, falta):
    """El 422 de validación dice qué campo está mal, en castellano, sin devolver lo que vino (podría ser de salud)."""
    respuesta = demo.post(ruta, json=cuerpo)
    assert respuesta.status_code == 422
    detalle = respuesta.json()["detail"]
    assert isinstance(detalle, str) and f"«{falta}»" in detalle
    for valor in ("muela", "embarazada", "fiebre", "vómitos", "1155551234", "Ana"):
        assert valor not in respuesta.text
    assert guardadas() == []


def test_un_cuerpo_que_no_es_json_tambien_da_un_error_claro(demo):
    respuesta = demo.post("/api/reservas/reservas", content=b"motivo=dolor de muela",
                          headers={"content-type": "application/json"})
    assert respuesta.status_code == 422 and "muela" not in respuesta.text
    assert "JSON" in respuesta.json()["detail"]


@pytest.mark.parametrize("metodo, ruta, parametros", [
    ("post", "/api/reservas/reservas", {"motivo": "dolor de muela"}),
    ("post", "/api/reservas/reservas/abc/consulta", {"sintomas": "fiebre"}),
    ("get", "/api/reservas/negocios", {"texto": "demo", "sintomas": "fiebre"}),
    ("get", "/api/reservas/negocios/consultorio-demo/servicios", {"motivo": "muela"}),
    ("get", "/api/reservas/negocios/consultorio-demo/horarios", {"servicio_id": "demo-consulta", "notas": "fiebre"}),
])
def test_tampoco_se_aceptan_parametros_de_mas_en_la_direccion(demo, metodo, ruta, parametros):
    cuerpo = {}
    if metodo == "post":  # un cuerpo válido: lo único de más es lo de la dirección
        cuerpo = {"json": {"telefono": TEL} if ruta.endswith("/consulta")
                  else {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL}}
    respuesta = getattr(demo, metodo)(ruta, params=parametros, **cuerpo)
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"].startswith("No se acepta «") and "datos de salud" in respuesta.json()["detail"]
    assert "muela" not in respuesta.text and "fiebre" not in respuesta.text
    assert guardadas() == []


@pytest.mark.parametrize("metodo, ruta, parametros, cuerpo", [
    ("post", "/api/reservas/reservas", {}, {"dolor de muela, embarazada": "1"}),
    ("post", "/api/reservas/reservas", {}, {"embarazada": True}),
    ("post", "/api/reservas/reservas", {"embarazada de 12 semanas": "1"}, {}),
    ("get", "/api/reservas/negocios", {"fiebre_alta": "1"}, None),
    ("post", "/api/reservas/reservas", {}, {"dolorDeMuela": "1"}),
    ("get", "/api/reservas/negocios", {"tieneFiebre": "1"}, None),
])
def test_un_nombre_de_campo_que_lleva_el_dato_tampoco_se_repite(demo, metodo, ruta, parametros, cuerpo):
    """El nombre también es texto libre: «?embarazada de 12 semanas=1» lleva el dato en el nombre, no en el valor."""
    pedido = {"params": parametros}
    if cuerpo is not None:
        pedido["json"] = {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL, **cuerpo}
    respuesta = getattr(demo, metodo)(ruta, **pedido)
    assert respuesta.status_code == 422
    detalle = respuesta.json()["detail"]
    assert detalle.startswith("No se aceptan ") and "de más" in detalle and "datos de salud" in detalle, detalle
    for dato in ("embarazada", "dolor", "Dolor", "muela", "fiebre", "Fiebre", "semanas"):
        assert dato not in respuesta.text
    assert guardadas() == []


def test_los_nombres_de_campos_libres_comunes_si_se_nombran(demo):
    """«motivo» o «sintomas» no son el dato: nombrarlos ayuda a entender por qué no se acepta."""
    respuesta = demo.post("/api/reservas/reservas", json={"horario_id": horario(), "nombre": "Ana Pérez",
                                                          "telefono": TEL, "sintomas": "x", "motivo_consulta": "y"})
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"].startswith("No se acepta «motivo_consulta», «sintomas»: solo ")


def test_los_parametros_que_si_van_en_la_direccion_siguen_andando(demo):
    assert demo.get("/api/reservas/negocios", params={"rubro": "odontologia", "zona": "caba", "texto": "demo"}) \
        .status_code == 200
    assert demo.get("/api/reservas/negocios/consultorio-demo/horarios",
                    params={"servicio_id": "demo-consulta", "desde": "2026-12-16", "hasta": "2026-12-16"}) \
        .status_code == 200


@pytest.mark.parametrize("ruta, funcion", [
    ("/api/reservas/negocios", "app.reservas.catalogo.buscar_negocios"),
    ("/api/reservas/negocios/consultorio-demo/servicios", "app.reservas.catalogo.ver_servicios"),
    ("/api/reservas/negocios/consultorio-demo/horarios?servicio_id=demo-consulta",
     "app.reservas.rutas.consultar_horarios"),
])
def test_las_consultas_con_la_base_ocupada_dan_503_y_los_errores_nuestros_500(demo, monkeypatch, ruta, funcion):
    import sqlite3

    from sqlalchemy.exc import OperationalError

    def falla(codigo):
        def lanzar(*_, **__):
            error = sqlite3.OperationalError("database is locked")
            error.sqlite_errorcode, error.sqlite_errorname = codigo, "SQLITE_BUSY"
            raise OperationalError("SELECT …", {}, error)
        return lanzar

    monkeypatch.setattr(funcion, falla(5))
    respuesta = demo.get(ruta)
    assert respuesta.status_code == 503 and respuesta.headers["retry-after"] == "2"
    assert respuesta.json() == {"detail": "La base está ocupada en este momento: probá de nuevo en unos segundos."}
    monkeypatch.setattr(funcion, falla(1))
    respuesta = demo.get(ruta)
    assert respuesta.status_code == 500 and respuesta.json()["detail"].startswith("No pudimos completar el pedido")
