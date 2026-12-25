"""La API REST para la web: buscar, ver servicios, reservar, ver y cancelar. El mismo motor y las mismas reglas que MCP."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import catalogo, disponibilidad, reservas, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Reserva

from . import ayudas as A
from .ayudas import JUE, JUEVES, MARTES, MIERCOLES, VIE, VIERNES, bsas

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
    """El tope de 5 turnos sin seña por delante, por teléfono y nombre en cada negocio: 409, como el de retenidas."""
    for hora in ("9:00", "10:00", "11:00", "12:00", "13:00"):
        assert reservar(demo, horario_id=horario("demo-limpieza", hora)).status_code == 201
    sexto = reservar(demo, horario_id=horario("demo-limpieza", "14:00"))
    assert sexto.status_code == 409
    # En el demo no se manda a llamar a un negocio inventado.
    assert sexto.json() == {"detail": "Ya hay 5 reservas de prueba por delante a ese nombre y ese teléfono en este "
                                      "negocio de demostración. Para hacer otra, cancelá alguna o esperá a que pasen."}
    assert len(guardadas()) == 5
    # El pedido repetido de una que ya existe sigue devolviéndola, y otro teléfono reserva sin problema.
    assert reservar(demo, horario_id=horario("demo-limpieza", "9:00")).status_code == 200
    de_otro = reservar(demo, horario_id=horario("demo-limpieza", "14:00"), nombre="Beto Gómez", telefono="11 5555-9999")
    assert de_otro.status_code == 201 and de_otro.json()["estado"] == "confirmada"


TEL_SIN_TURNOS = "11 5555-9999"
COD_DE_OTRO = "codigo-del-que-prueba-telefonos0"
HORAS_DE_KINE = ("9:00", "9:30", "10:00", "10:30", "11:00", "11:30")


@pytest.fixture()
def kine(demo):
    """Un negocio real (no el de demostración) con un servicio sin seña: jueves y viernes de 9 a 12."""
    with sesion() as s:
        neg = A.negocio(s, "Kinesiología de prueba", rubro="kinesiologia", zona="La Plata")
        lic = A.recurso(s, neg, "Lic. Uno", horario=(((JUE, VIE), "9:00", "12:00"),))
        sesion_kine = A.servicio(s, neg, "Sesión", 30, precio=10000)
        s.commit()
        return sesion_kine.id, lic.id


def en_kine(cliente, kine, dia, hora, **cambios):
    servicio_id, recurso_id = kine
    return reservar(cliente, horario_id=armar_horario_id(servicio_id, recurso_id, bsas(dia, hora)), **cambios)


def test_el_tope_sin_sena_no_le_confirma_a_otra_persona_que_ese_telefono_tiene_turnos(demo, kine):
    """Vera tiene sus 5 turnos. Quien solo sabe su teléfono pide un horario libre con otro nombre: reserva igual que con
    un teléfono sin turnos, y no lee nada de los turnos de Vera."""
    for hora in HORAS_DE_KINE[:5]:
        assert en_kine(demo, kine, JUEVES, hora, nombre="Vera Gómez").status_code == 201
    de_vera = en_kine(demo, kine, JUEVES, "11:30", nombre="Vera Gómez")
    assert de_vera.status_code == 409
    assert de_vera.json() == {"detail": "Ya hay 5 turnos por delante a ese nombre y ese teléfono en este negocio. "
                                        "Para sacar otro, cancelá alguno o comunicate con el negocio."}

    control = en_kine(demo, kine, JUEVES, "11:30", nombre="Otro Nombre", telefono=TEL_SIN_TURNOS, codigo=COD_DE_OTRO)
    assert control.status_code == 201
    numero = control.json()["reserva_id"]
    assert demo.post(f"/api/reservas/reservas/{numero}/cancelacion", json={"codigo": COD_DE_OTRO}).status_code == 200

    con_el_de_vera = en_kine(demo, kine, JUEVES, "11:30", nombre="Otro Nombre", codigo=COD_DE_OTRO)
    assert con_el_de_vera.status_code == 201 and "por delante" not in con_el_de_vera.text


def test_nadie_cuenta_los_turnos_de_un_telefono_ajeno_reservando_hasta_el_tope(demo, kine):
    """Vera tiene 2 turnos. Quien prueba reserva con su teléfono hasta que lo frenan y cancela las suyas con su código:
    le dejan hacer las mismas que con un teléfono sin turnos (si no, 5 menos las que entran serían los de Vera)."""
    for hora in HORAS_DE_KINE[:2]:
        assert en_kine(demo, kine, JUEVES, hora, nombre="Vera Gómez").status_code == 201

    def probar(telefono):
        estados, hechas = [], []
        for hora in HORAS_DE_KINE:
            respuesta = en_kine(demo, kine, VIERNES, hora, nombre="Otro Nombre", telefono=telefono, codigo=COD_DE_OTRO)
            estados.append(respuesta.status_code)
            if respuesta.status_code == 201:
                hechas.append(respuesta.json()["reserva_id"])
        for numero in hechas:
            assert demo.post(f"/api/reservas/reservas/{numero}/cancelacion",
                             json={"codigo": COD_DE_OTRO}).status_code == 200
        return estados

    assert probar(TEL) == probar(TEL_SIN_TURNOS) == [201] * 5 + [409]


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


def test_con_el_turno_terminado_el_codigo_da_410_y_el_telefono_404(demo, monkeypatch):
    """«El código venció» y «no existe» tienen códigos distintos: la página los separa sin comparar textos. El 410 solo
    lo recibe quien tiene el código de esa reserva, así que no le confirma nada a nadie más."""
    hecha = reservar(demo, horario_id=horario("demo-limpieza"), codigo=COD).json()  # miércoles de 9:00 a 9:45
    numero = hecha["reserva_id"]
    assert hecha["estado"] == "confirmada" and hecha["fin"] == "2026-12-16T09:45:00-03:00"
    vencido = {"detail": "Ese código venció cuando terminó el turno: ya no sirve para ver ni cancelar la reserva. Si "
                         "necesitás algo de ese turno, comunicate con el negocio."}

    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "9:44"))
    assert demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"codigo": COD}).status_code == 200

    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "9:45"))
    for ruta in ("consulta", "cancelacion"):
        con_codigo = demo.post(f"/api/reservas/reservas/{numero}/{ruta}", json={"codigo": COD})
        assert (con_codigo.status_code, con_codigo.json()) == (410, vencido)
        # Con un código que no es de esa reserva, el 404 de siempre: no dice ni que existe ni que terminó.
        con_otro = demo.post(f"/api/reservas/reservas/{numero}/{ruta}", json={"codigo": "x" * 32})
        assert (con_otro.status_code, con_otro.json()) == (404, {"detail": NO_ENCONTRADA_CON_CODIGO})
    con_telefono = demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"telefono": TEL})
    assert (con_telefono.status_code, con_telefono.json()) == (404, {"detail": NO_ENCONTRADA})
    assert guardadas()[0].estado == "confirmada"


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


@pytest.mark.parametrize("cambios", [{"nombre": "Juan DOlor de MUela"}, {"email": "ana@FIebre.com"},
                                     {"email": "ana.INFECCIoN@ejemplo.com"}],
                         ids=["nombre", "dominio_del_email", "usuario_del_email"])
def test_el_motivo_escrito_con_mayusculas_mezcladas_tampoco_se_guarda(demo, cambios):
    respuesta = reservar(demo, **cambios)

    assert respuesta.status_code == 422 and "datos de salud" in respuesta.json()["detail"]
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
    """Los mismos límites por IP que /mcp, en dos baldes: lo que escribe (reservar, cancelar), con
    RESERVAS_MCP_LLAMADAS_POR_MINUTO, y lo que lee (negocios, servicios, horarios, ver una reserva), con
    RESERVAS_MCP_LECTURAS_POR_MINUTO. Así la pantalla que espera el pago, que consulta seguido, no le gasta el balde a
    reservar."""
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "2")
    monkeypatch.setenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", "2")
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


def test_tres_pantallas_esperando_el_pago_no_le_cierran_reservar_a_otra_persona_de_la_misma_ip(demo):
    """Con los límites de fábrica: cada /turnos que espera la seña consulta la reserva 10 veces por minuto. Tres en la
    misma IP (el wifi de la sala de espera) son 30 lecturas, y la cuarta persona tiene que poder abrir /reservar."""
    numero = reservar(demo, codigo=COD).json()["reserva_id"]
    consultas = [demo.post(f"/api/reservas/reservas/{numero}/consulta", json={"codigo": COD}).status_code
                 for _ in range(30)]
    assert consultas == [200] * 30
    assert demo.get("/api/reservas/negocios/consultorio-demo/servicios").status_code == 200
    # Y esas lecturas no le gastaron nada al balde de escribir.
    assert reservar(demo, codigo=COD).status_code == 200


def test_las_lecturas_de_la_web_tienen_su_tope_y_es_el_de_las_tools_que_leen(base, monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", "3")
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as web:  # con las escrituras en su número de fábrica (30)
        assert [web.get("/api/reservas/negocios").status_code for _ in range(4)] == [200, 200, 200, 429]
        assert web.post("/api/reservas/reservas", json={"horario_id": "h", "nombre": "Ana", "telefono": TEL}) \
            .status_code == 422


@pytest.mark.parametrize("servicio", ["demo-limpieza", "demo-consulta"])
@pytest.mark.parametrize("inicio, dice, estado", [
    (datetime(1, 1, 1, tzinfo=timezone.utc), "Ese horario_id no es válido", 422),
    (datetime(1, 1, 1, 3, 54, tzinfo=timezone.utc), "Ese horario ya pasó", 409),  # como uno que se ocupó: se elige otro
    (datetime(9999, 12, 31, 23, 59, tzinfo=timezone.utc), "Ese día todavía no se puede reservar", 422),
], ids=["antes_del_anio_1_en_buenos_aires", "el_primer_minuto_del_anio_1", "el_ultimo_minuto_del_anio_9999"])
def test_un_horario_id_armado_con_una_fecha_del_borde_del_calendario_da_un_error_y_no_500(demo, servicio, inicio, dice,
                                                                                          estado):
    """El horario_id no es un secreto: cualquiera arma uno bien formado con la fecha que quiera. Con una que no existe
    en hora de Buenos Aires, o en los extremos del calendario, la respuesta es un error con texto y no se reserva."""
    from fastapi.testclient import TestClient

    web = TestClient(demo.app, raise_server_exceptions=False)  # para ver la respuesta y no la excepción del servidor
    respuesta = web.post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(servicio, "demo-dra-ana", inicio), "nombre": "Ana Pérez", "telefono": TEL})
    assert respuesta.status_code == estado, respuesta.text
    assert respuesta.json()["detail"].startswith(dice)
    assert guardadas() == []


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


# --- Ronda 3: tope de tamaño de los pedidos ---

_GRANDE = b'{"horario_id":"h1_x","telefono":"1","nombre":"' + b"a" * 200_000 + b'"}'


@pytest.mark.parametrize("ruta", ["/api/reservas/reservas", "/api/reservas/reservas/r_x/consulta",
                                  "/api/reservas/reservas/r_x/cancelacion"])
def test_un_pedido_de_mas_de_16_kb_da_413_sin_parsearse(demo, ruta):
    """Antes se leía y se parseaba entero (decenas de MB), antes del límite por IP: con pocos pedidos así, el proceso
    se quedaba sin memoria. /mcp y los avisos de Mercado Pago ya tenían tope."""
    respuesta = demo.post(ruta, content=_GRANDE, headers={"content-type": "application/json"})
    assert respuesta.status_code == 413
    assert "16 KB" in respuesta.json()["detail"]
    assert "aaaa" not in respuesta.text


def test_un_pedido_grande_sin_largo_declarado_se_corta_sin_leerlo_entero(demo):
    """Por ASGI directo, con un cuerpo en pedazos y sin content-length: se deja de leer al pasar el tope."""
    import asyncio

    from app.main import app

    leidos, respuesta = [0], {}

    async def recibir():
        leidos[0] += 1
        return {"type": "http.request", "body": b"a" * 4096, "more_body": leidos[0] < 1000}

    async def enviar(mensaje):
        if mensaje["type"] == "http.response.start":
            respuesta["estado"] = mensaje["status"]

    alcance = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
               "path": "/api/reservas/reservas", "raw_path": b"/api/reservas/reservas", "root_path": "",
               "query_string": b"", "headers": [(b"content-type", b"application/json"), (b"host", b"testserver")],
               "client": ("203.0.113.7", 1), "server": ("testserver", 80)}
    asyncio.run(app(alcance, recibir, enviar))

    assert respuesta["estado"] == 413
    assert leidos[0] <= 5  # 16 KB son 4 pedazos de 4 KB: no se leyeron los 4 MB


def test_un_pedido_normal_sigue_andando(demo):
    assert reservar(demo).status_code == 201
