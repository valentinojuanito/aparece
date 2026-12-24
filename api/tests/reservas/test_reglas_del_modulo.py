"""Guardas de las «reglas que no se rompen» (api/app/reservas/CLAUDE.md).

Si una falla, leé la regla antes de tocar el test.
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import String, Text, UniqueConstraint

from app.db import Base
from app.reservas import modelos

CARPETA = Path(modelos.__file__).parent
TABLAS = {"res_negocios", "res_recursos", "res_servicios", "res_reglas", "res_excepciones", "res_reservas", "res_bloques",
          "res_pagos", "res_eventos_mp", "res_conexiones_mp", "res_avisos", "res_accesos", "res_envios", "res_contadores",
          "res_bloqueos", "res_politicas", "res_preguntas", "res_espera", "res_espera_codigos",
          "res_agenda_vinculos", "res_feriados_abiertos", "res_conexiones_agenda", "res_agenda_canales",
          "res_dias_sueltos", "res_cambios_turnera", "res_links_de_cambio"}


def _tablas_del_modulo() -> dict:
    return {m.local_table.name: m.local_table for m in modelos.Base.registry.mappers}


def test_regla_6_todas_las_tablas_empiezan_con_res():
    tablas = _tablas_del_modulo()
    assert set(tablas) == TABLAS
    # Y no dependen de tablas de otros módulos: se pueden llevar a otra base tal cual.
    for tabla in tablas.values():
        assert all(fk.column.table.name.startswith("res_") for fk in tabla.foreign_keys), tabla.name


def test_regla_6_las_clases_del_modulo_no_se_mezclan_con_las_del_resto():
    """Las tablas se crean junto con las demás, pero las clases van en una lista aparte.

    Cobros ya tiene una clase «Pago»: si las del módulo estuvieran en la misma lista, las relaciones de cobros dejarían
    de saber a cuál «Pago» se refieren y fallaría todo lo que toca esas tablas.
    """
    assert modelos.Base.metadata is Base.metadata  # db.iniciar() las crea como a las demás
    assert set(_tablas_del_modulo()) <= set(Base.metadata.tables)
    assert not [m.class_.__name__ for m in Base.registry.mappers if m.class_.__module__.startswith("app.reservas")]
    assert all(m.class_.__module__ == modelos.__name__ for m in modelos.Base.registry.mappers)


def test_regla_6_el_modulo_no_importa_al_resto_de_aparece():
    """De la app solo usa db (Base, sesion y ayudas). Nada de cobros, gestión ni diagnósticos."""
    for archivo in CARPETA.rglob("*.py"):
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.ImportFrom):
                afuera = nodo.level >= 2 or (nodo.level == 0 and (nodo.module or "").split(".")[0] == "app")
                if afuera:
                    modulo = nodo.module or ""
                    permitido = modulo.removeprefix("app.") in ("db", "reservas") or modulo.startswith("app.reservas.")
                    assert permitido, f"{archivo.name} importa {'.' * nodo.level}{nodo.module}"
            elif isinstance(nodo, ast.Import):
                assert not any(n.name == "app" or n.name.startswith("app.") for n in nodo.names), archivo.name


def test_regla_6_el_servidor_mcp_no_le_cambia_el_logging_al_resto():
    """El SDK de MCP configura el logging de todo el proceso al crear el servidor: lo tiene que dejar en WARNING.

    Con INFO, httpx escribe la dirección entera de cada llamada saliente de la API. Se mira en un proceso aparte
    porque pytest arma su propio logging y taparía el cambio.
    """
    codigo = "import logging, app.reservas.mcp_server; print(logging.getLevelName(logging.getLogger().level))"
    salida = subprocess.run([sys.executable, "-c", codigo], cwd=CARPETA.parents[1], capture_output=True, text=True,
                            encoding="utf-8")
    assert salida.stdout.strip() == "WARNING", salida.stderr


def test_regla_2_los_bloques_tienen_el_unique():
    restricciones = [c for c in modelos.Bloque.__table__.constraints if isinstance(c, UniqueConstraint)]
    assert [(c.name, [col.name for col in c.columns]) for c in restricciones] == \
        [("uq_res_bloques_recurso_inicio", ["recurso_id", "inicio"])]


# Todas las columnas de texto del módulo. Las claves y los ids también son texto, por eso están.
TEXTOS = {
    "res_negocios": {"id", "nombre", "rubro", "zona", "direccion", "telefono", "email", "mp_user_id",
                     "mp_access_token_cifrado", "mp_refresh_token_cifrado",
                     # La huella (sha256) de la llave del link privado de la agenda, nunca la llave.
                     "agenda_huella",
                     # Los días que atiende el mostrador («01234») y la llave del link para dejar de recibir el resumen
                     # semanal, que solo sirve para eso (resumen.py).
                     "mostrador_dias", "resumen_llave",
                     # En qué está la turnera: borrador, para_revisar o aprobada (turnera.py).
                     "turnera_estado",
                     # La ficha (mejora 1): localidad, barrio y coberturas son ids de listas fijas (listas.py); la
                     # matrícula es un número con un formato acotado (ficha._MATRICULA). Nada de eso es texto libre.
                     "localidad", "barrio", "coberturas", "matricula",
                     # Puerta de agendas: qué agenda usa (un código de agendas/fuentes.py), con qué se entra (cifrado) y
                     # hasta dónde se leyeron sus cambios (lo da esa agenda).
                     "fuente_agenda", "agenda_conexion_cifrada", "agenda_cursor",
                     # Por qué están en pausa las reservas online: un código fijo (sin_permiso | sin_respuesta).
                     "agenda_pausa_motivo"},
    "res_recursos": {"id", "negocio_id", "tipo", "nombre"},
    "res_servicios": {"id", "negocio_id", "nombre", "descripcion", "categoria"},
    "res_reglas": {"id", "recurso_id"},
    # El rótulo de una ausencia es un código de una lista fija (ausencias.ROTULOS), nunca lo que escribió alguien.
    "res_excepciones": {"id", "negocio_id", "recurso_id", "tipo", "rotulo"},
    "res_feriados_abiertos": {"id", "negocio_id"},  # qué feriado abrió el dueño: solo la fecha
    "res_reservas": {"id", "negocio_id", "servicio_id", "recurso_id", "estado", "origen", "cliente_nombre",
                     "cliente_telefono", "cliente_email", "reprograma_de",
                     # Reprogramar: el número de la reserva que la reemplazó. Un id, no un texto.
                     "reemplazada_por",
                     # Día 6: via es un código de una lista fija (metricas.VIAS), nunca lo que mandó la persona.
                     "via",
                     # El nombre del servicio como estaba al reservar: lo cargó el negocio, no la persona.
                     "servicio_nombre",
                     # Mejora 1: el texto de la política de cancelación que la persona tuvo delante. Lo arma el código
                     # con tres datos (politica.frases): no lo escribe el negocio ni la persona.
                     "politica_texto",
                     # Mejora 3: el id de la espera de la que salió el turno (lista de espera). Un id, no texto.
                     "espera_id",
                     # Puerta de pagos: con qué proveedor se creó el cobro de la seña (un código de pagos/proveedores.py), su
                     # id allá y la clave con la que se pidió (la arma el código con el id de la reserva).
                     "proveedor_pago", "id_externo", "clave_idempotencia",
                     # Puerta de agendas: el id del turno en la agenda externa del negocio.
                     "id_externo_agenda"},
    # Puerta de agendas: qué servicio de allá es cada servicio de acá. Solo ids.
    "res_agenda_vinculos": {"id", "negocio_id", "servicio_id", "recurso_id", "id_externo"},
    # Google Calendar: el link para dar el permiso (el id es el nonce; fuente y resultado son códigos fijos) y los pedidos
    # de avisos (ids que da Google o que arma el código). Ningún texto libre, y nada de la persona.
    "res_conexiones_agenda": {"id", "negocio_id", "fuente", "resultado"},
    "res_agenda_canales": {"id", "negocio_id", "fuente", "calendario", "recurso"},
    # Mejora 3: la lista de espera. De la persona, lo mismo que en una reserva (nombre, email y teléfono) y nada más:
    # casilla es el email normalizado (para el tope de 3), estado y origen son códigos de listas fijas y baja_llave la
    # genera el código. No hay dónde escribir para qué quiere el turno.
    "res_espera": {"id", "negocio_id", "servicio_id", "nombre", "email", "casilla", "telefono", "estado", "origen",
                   "baja_llave"},
    "res_bloques": {"reserva_id", "bloqueo_id", "recurso_id"},
    # Lo que el negocio ocupa desde su agenda. El rótulo es un código de una lista fija (bloqueos.ROTULOS): no hay dónde
    # anotar el nombre ni el teléfono de quien reservó por fuera.
    "res_bloqueos": {"id", "negocio_id", "recurso_id", "rotulo"},
    "res_pagos": {"id", "reserva_id", "negocio_id", "estado", "mp_preference_id", "mp_payment_id", "link_pago",
                  "movido_de"},  # reprogramar: el número de la reserva para la que se pagó (un id)
    # Reprogramar: la huella (sha256) del link que el negocio le manda a la persona, nunca el link.
    "res_links_de_cambio": {"id", "negocio_id", "reserva_id", "huella"},
    "res_eventos_mp": {"id", "evento_id", "tipo", "accion", "recurso_mp_id", "mp_user_id", "resultado",
                       "proveedor"},  # puerta de pagos: quién lo mandó, un código fijo
    # Día 3: el id es el nonce del link de conexión; resultado y tipo son códigos fijos. Ningún texto libre.
    "res_conexiones_mp": {"id", "negocio_id", "resultado", "proveedor"},  # proveedor: puerta de pagos, un código fijo
    "res_avisos": {"id", "negocio_id", "tipo", "reserva_id", "mp_payment_id"},
    # Día 4: la huella (sha256) del código para ver y cancelar, nunca el código; origen es web o mail.
    "res_accesos": {"id", "reserva_id", "negocio_id", "huella", "origen"},
    # Día 4: la bandeja de salida. Tipo, destinatario, canal, estado y error son códigos fijos; la clave se arma con
    # ellos y un id; proveedor_id es el id que da Resend (un uuid). La dirección no se guarda acá (se lee al mandar)
    # y el texto del mail tampoco.
    "res_envios": {"id", "clave", "tipo", "destinatario", "canal", "negocio_id", "reserva_id", "aviso_id", "espera_id",
                   "estado", "error", "proveedor_id"},  # espera_id: un id, para los mails de la lista de espera
    # Seguridad de la lista de espera: la huella (sha256) del código del link de confirmación, nunca el código.
    "res_espera_codigos": {"id", "espera_id", "huella"},
    # Día 6: los contadores. Canal, via y paso son códigos de listas fijas: solo números, nada de la persona.
    "res_contadores": {"negocio_id", "canal", "via", "paso"},
    # Mejora 1: la política son números y un sí/no, sin texto.
    "res_politicas": {"id", "negocio_id"},
    # Mejora 1: las preguntas frecuentes del negocio para su página. Es texto que escribe el negocio sobre sí mismo
    # (decisión de Valentino, 20/12), con tope de largo, hasta 5 y sin links; no es de una persona ni de un turno, así
    # que no puede llevar un motivo de consulta. Hacia un agente sale siempre marcado como texto del negocio.
    "res_preguntas": {"id", "negocio_id", "pregunta", "respuesta"},
    # La turnera: un día suelto son una fecha y dos horas. El historial de cambios guarda quién (dueno o aparece), el
    # tipo (una lista fija), lo raro (códigos fijos) y dos textos que arma el código, nunca una persona: el resumen
    # («Dra. Paz: lunes de 9 a 13») y «antes», la foto en JSON de las reglas y los días sueltos de ese profesional para
    # poder deshacer. Ninguno habla de un turno ni de quien lo sacó.
    "res_dias_sueltos": {"id", "negocio_id", "recurso_id"},
    "res_cambios_turnera": {"id", "negocio_id", "quien", "tipo", "resumen", "antes", "raro"},
}
# Las únicas sin tope de largo: los tokens cifrados, el link de pago y la foto de una turnera (JSON de números y
# fechas que arma el código). Ninguna guarda texto escrito por una persona.
SIN_TOPE = {("res_negocios", "mp_access_token_cifrado"), ("res_negocios", "mp_refresh_token_cifrado"),
            ("res_negocios", "agenda_conexion_cifrada"), ("res_pagos", "link_pago"),
            ("res_cambios_turnera", "antes")}


def test_regla_3_del_cliente_solo_nombre_telefono_y_email():
    """Sin datos de salud: del cliente final se guardan tres datos y no hay ningún campo para escribir «algo más»."""
    columnas = modelos.Reserva.__table__.columns
    del_cliente = {c.name for c in columnas if c.name.startswith("cliente_")}
    assert del_cliente == {"cliente_nombre", "cliente_telefono", "cliente_email"}


def test_regla_3_no_aparecen_campos_de_texto_nuevos_sin_que_alguien_lo_decida():
    """Si esto falla es porque se sumó (o se sacó) una columna de texto en alguna tabla res_*.

    Antes de anotarla acá, leé la regla 3: nada de motivos de consulta, síntomas, notas ni observaciones,
    en ninguna tabla.
    """
    tablas = _tablas_del_modulo()
    de_texto = {nombre: {c.name for c in tabla.columns if isinstance(c.type, String)} for nombre, tabla in tablas.items()}
    assert de_texto == TEXTOS
    sin_tope = {(nombre, c.name) for nombre, tabla in tablas.items() for c in tabla.columns
                if isinstance(c.type, Text) or (isinstance(c.type, String) and not c.type.length)}
    assert sin_tope == SIN_TOPE


def test_regla_8_los_tokens_de_mercado_pago_solo_se_guardan_cifrados():
    columnas = {c.name for c in modelos.Negocio.__table__.columns if "token" in c.name}
    assert columnas == {"mp_access_token_cifrado", "mp_refresh_token_cifrado", "mp_token_vence"}


def _llamadas(archivo: str) -> list[ast.Call]:
    arbol = ast.parse((CARPETA / archivo).read_text(encoding="utf-8"))
    return [nodo for nodo in ast.walk(arbol) if isinstance(nodo, ast.Call)]


def _nombre(llamada: ast.Call) -> str:
    funcion = llamada.func
    return funcion.attr if isinstance(funcion, ast.Attribute) else getattr(funcion, "id", "")


def test_regla_1_ni_una_tool_ni_una_ruta_publica_confirman_sin_pago():
    """registrar_pago() lo llama solo el aviso de pago, después de consultar el pago a Mercado Pago, y confirmar() no
    lo llama nadie de la app: desde afuera se confirmaría una reserva sin cobrar la seña."""
    for archivo in ("mcp_server.py", "rutas.py"):
        prohibidas = {"confirmar", "registrar_pago", "procesar_pago", "_aplicar_pago", "publicar_por_id",
                      "guardar_link"}
        assert not [ll for ll in _llamadas(archivo) if _nombre(ll) in prohibidas], archivo


def test_cancelar_desde_afuera_siempre_lleva_el_codigo_de_quien_llama():
    """Desde una tool o una ruta pública, cancelar va siempre con el código para ver y cancelar que trae quien llama
    (cancelar sin código da DatoInvalido: no hay un «None es el negocio»)."""
    for archivo in ("mcp_server.py", "rutas.py"):
        cancelaciones = [ll for ll in _llamadas(archivo) if _nombre(ll) == "cancelar"]
        assert cancelaciones, archivo
        for llamada in cancelaciones:
            codigo = next((k.value for k in llamada.keywords if k.arg == "codigo"), None)
            assert codigo is not None, archivo
            assert not isinstance(codigo, ast.Constant), archivo  # ni None ni un código escrito a mano


def test_cancelar_sin_codigo_solo_desde_el_panel():
    """cancelar_por_el_negocio no pide código: la llave es ADMIN_CLAVE. Ninguna tool la llama, y en rutas.py solo una
    ruta del panel (admin_router, que pasa por _solo_admin)."""
    assert not [ll for ll in _llamadas("mcp_server.py") if _nombre(ll) == "cancelar_por_el_negocio"]
    arbol = ast.parse((CARPETA / "rutas.py").read_text(encoding="utf-8"))
    funciones = [f for f in ast.walk(arbol) if isinstance(f, ast.FunctionDef)
                 and any(isinstance(n, ast.Call) and _nombre(n) == "cancelar_por_el_negocio" for n in ast.walk(f))]
    assert sorted(f.name for f in funciones) == ["cancelar_como_negocio", "cancelar_desde_la_agenda"]
    _solo_panel_o_dueno(funciones, "cancelar_por_el_negocio")
    for otro in ("pagos_mp.py", "avisos.py", "accesos.py", "catalogo.py"):
        assert not [ll for ll in _llamadas(otro) if _nombre(ll) == "cancelar_por_el_negocio"], otro
    for otro in (CARPETA / "pagos").glob("*.py"):
        assert not [ll for ll in _llamadas(f"pagos/{otro.name}") if _nombre(ll) == "cancelar_por_el_negocio"], otro


def test_regla_1_un_solo_lugar_confirma_con_un_pago():
    """En todo el módulo, registrar_pago lo llama solo flujo._aplicar_pago, una vez, y reservas.confirmar() nadie: ningún
    adaptador de pago ni de agenda confirma por su cuenta.

    La otra llamada que se llama «confirmar» es la de la interfaz de agendas (deja firme el turno en la agenda externa):
    no toca ninguna reserva, y lo que la pide es flujo._pedir."""
    llamadas = [(archivo.relative_to(CARPETA).as_posix(), funcion.name, _nombre(nodo))
                for archivo in CARPETA.rglob("*.py")
                for funcion in ast.walk(ast.parse(archivo.read_text(encoding="utf-8")))
                if isinstance(funcion, ast.FunctionDef)
                for nodo in ast.walk(funcion)
                if isinstance(nodo, ast.Call) and _nombre(nodo) in ("registrar_pago", "confirmar")]
    assert sorted(llamadas) == [("agendas/flujo.py", "_pedir", "confirmar"),
                                ("pagos/flujo.py", "_aplicar_pago", "registrar_pago")]
    codigo = (CARPETA / "agendas/flujo.py").read_text(encoding="utf-8")
    assert codigo.count("confirmar(") == 1 + codigo.count("def antes_de_confirmar(") \
        and "agenda.confirmar(reserva.id_externo_agenda" in codigo


def test_regla_1_sin_pago_solo_se_confirma_una_reserva_sin_sena():
    """terminar_sin_sena confirma lo que ya quedó anotado en una agenda externa. La llama un solo lugar y nunca para una
    reserva con seña (test_puerta_de_agendas.py prueba que la rechaza)."""
    llamadas = [archivo.relative_to(CARPETA).as_posix() for archivo in CARPETA.rglob("*.py")
                for ll in _llamadas(archivo.relative_to(CARPETA).as_posix()) if _nombre(ll) == "terminar_sin_sena"]
    assert llamadas == ["agendas/flujo.py"]


def test_la_interfaz_de_agendas_no_sabe_de_ningun_sistema_y_la_simulada_no_esta_en_la_app():
    assert sorted(a.name for a in (CARPETA / "agendas").glob("*.py")) == [
        "__init__.py", "base.py", "conexion.py", "flujo.py", "fuentes.py", "google.py", "google_api.py",
        "google_conexion.py", "panel.py", "propia.py"]
    for archivo in ("agendas/base.py", "agendas/flujo.py", "agendas/panel.py", "agendas/conexion.py"):
        arbol = ast.parse((CARPETA / archivo).read_text(encoding="utf-8"))
        nombres = {a.name for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) for a in n.names}
        modulos = {n.module for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) and n.module}
        assert not nombres & {"propia", "Propia", "httpx", "google", "google_api", "google_conexion", "Google"}, archivo
        assert not any("google" in modulo for modulo in modulos), archivo
    # A Google le habla un solo archivo, y es el único del módulo de agendas que sale a la red.
    for archivo in (CARPETA / "agendas").glob("*.py"):
        importa_httpx = any(isinstance(n, ast.Import) and any(a.name == "httpx" for a in n.names)
                            for n in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))))
        assert importa_httpx == (archivo.name == "google_api.py"), archivo.name
    from app.reservas.agendas import fuentes

    assert list(fuentes.FUENTES) == ["propia", "google"]
    assert fuentes.disponibles() == ["propia"]  # sin las variables de Google, como antes de que existiera


def test_afuera_no_va_ningun_dato_de_la_persona():
    """Reglas 3 y 5: lo que recibe un adaptador de agenda para anotar un turno son ids y horas."""
    from dataclasses import fields

    from app.reservas.agendas.base import TurnoAfuera, TurnoDelPuente

    assert {f.name for f in fields(TurnoDelPuente)} == {
        "reserva_id", "negocio_id", "servicio_id", "recurso_id", "inicio", "fin", "ocupa_hasta"}
    assert {f.name for f in fields(TurnoAfuera)} == {"id_externo", "que_paso", "inicio", "reserva_id"}


def test_la_interfaz_de_pagos_no_sabe_de_ningun_proveedor():
    """base.py no importa nada de Mercado Pago (ni flujo.py, que habla solo por la interfaz)."""
    for archivo in ("pagos/base.py", "pagos/flujo.py"):
        importa = {n.module for n in ast.walk(ast.parse((CARPETA / archivo).read_text(encoding="utf-8")))
                   if isinstance(n, ast.ImportFrom)}
        nombres = {a.name for n in ast.walk(ast.parse((CARPETA / archivo).read_text(encoding="utf-8")))
                   if isinstance(n, ast.ImportFrom) for a in n.names}
        assert not {m for m in importa if "mercadopago" in m or m.endswith("mp_api")}, archivo
        assert not nombres & {"mercadopago", "mp_api", "ajustes_mp", "ConexionMP"}, archivo



@pytest.mark.parametrize("accion", ["marcar_asistencia", "deshacer_asistencia"])
def test_marcar_y_deshacer_la_asistencia_solo_desde_el_panel_o_la_agenda(accion):
    """Asistió o faltó lo marca (y lo deshace) el negocio: ninguna tool la llama, y en rutas.py solo la ruta del panel
    (día 6) y la de la agenda del dueño."""
    assert not [ll for ll in _llamadas("mcp_server.py") if _nombre(ll) == accion]
    arbol = ast.parse((CARPETA / "rutas.py").read_text(encoding="utf-8"))
    funciones = [f for f in ast.walk(arbol) if isinstance(f, ast.FunctionDef)
                 and any(isinstance(n, ast.Call) and _nombre(n) == accion for n in ast.walk(f))]
    assert sorted(f.name for f in funciones) == [accion, f"{accion}_desde_la_agenda"]
    _solo_panel_o_dueno(funciones, accion)


def test_recordar_solo_desde_la_agenda_del_dueno():
    """Es lo único que saca el teléfono de una persona: con la llave del dueño y por una reserva de su negocio."""
    assert not [ll for ll in _llamadas("mcp_server.py") if _nombre(ll) == "preparar"]
    arbol = ast.parse((CARPETA / "rutas.py").read_text(encoding="utf-8"))
    funciones = [f for f in ast.walk(arbol) if isinstance(f, ast.FunctionDef)
                 and any(isinstance(n, ast.Call) and _nombre(n) == "preparar" for n in ast.walk(f))]
    assert [f.name for f in funciones] == ["recordar_desde_la_agenda"]
    _solo_panel_o_dueno(funciones, "preparar")


def test_ver_el_telefono_solo_desde_la_agenda_del_dueno():
    """Con «Recordar», lo único que saca el teléfono de una persona: con la llave del dueño y por una reserva de su
    negocio. Ninguna tool, ninguna ruta del panel, y la lista de la agenda solo pregunta si el botón va."""
    usos = {}
    for archivo in sorted(CARPETA.rglob("*.py")):
        arbol = ast.parse(archivo.read_text(encoding="utf-8"))
        llamadas = sorted({ast.unparse(n.func) for n in ast.walk(arbol) if isinstance(n, ast.Call)
                           and ast.unparse(n.func).startswith("ver_telefono.")})
        if llamadas:
            usos[archivo.relative_to(CARPETA).as_posix()] = llamadas
    assert usos == {"agenda.py": ["ver_telefono.avisadas", "ver_telefono.se_puede"], "rutas.py": ["ver_telefono.ver"]}
    arbol = ast.parse((CARPETA / "rutas.py").read_text(encoding="utf-8"))
    funciones = [f for f in ast.walk(arbol) if isinstance(f, ast.FunctionDef)
                 and any(isinstance(n, ast.Call) and ast.unparse(n.func) == "ver_telefono.ver" for n in ast.walk(f))]
    assert [f.name for f in funciones] == ["ver_telefono_desde_la_agenda"]
    _solo_panel_o_dueno(funciones, "ver")
    assert "x_clave" not in ast.unparse(funciones[0])  # la clave del panel no entra en esa ruta


def test_los_mails_no_leen_el_telefono_de_la_persona():
    """mensajes.py arma todos los mails: no toca el teléfono de quien reservó (el negocio lo ve en su agenda)."""
    fuente = (CARPETA / "mensajes.py").read_text(encoding="utf-8")
    assert "cliente_telefono" not in fuente and "enmascarar_telefono" not in fuente
    from dataclasses import fields

    from app.reservas import mensajes

    assert [c.name for c in fields(mensajes.Turno) if "telefono" in c.name] == ["negocio_telefono"]


def _solo_panel_o_dueno(funciones, llamada: str) -> None:
    """Cada ruta que cancela sin código o marca la asistencia es del panel (admin_router, con ADMIN_CLAVE) o de la
    agenda del dueño: entonces pide su llave (_solo_el_dueno, antes de actuar) y pasa negocio_id, para que una reserva
    de otro negocio no exista para él."""
    for funcion in funciones:
        decoradores = [ast.unparse(d) for d in funcion.decorator_list]
        assert decoradores
        if all(d.startswith("admin_router.") for d in decoradores):
            continue
        assert all(d.startswith("router.post(\'/negocios/{negocio_id}/agenda/") for d in decoradores), decoradores
        llamadas = [n for n in ast.walk(funcion) if isinstance(n, ast.Call)]
        dueno = [n for n in llamadas if _nombre(n) == "_solo_el_dueno"]
        accion = [n for n in llamadas if _nombre(n) == llamada]
        assert len(dueno) == 1 and len(accion) == 1, funcion.name
        assert dueno[0].lineno < accion[0].lineno, funcion.name
        negocio = next((k.value for k in accion[0].keywords if k.arg == "negocio_id"), None)
        assert isinstance(negocio, ast.Name) and negocio.id == "negocio_id", funcion.name


def test_ocupar_cerrar_y_cambiar_el_link_solo_con_la_llave_del_dueno():
    """Lo de la agenda (día 8): cada ruta pide la llave antes de actuar y actúa solo sobre su negocio. Ninguna tool."""
    acciones = {"ocupar", "liberar", "cerrar", "abrir", "generar"}
    assert not [ll for ll in _llamadas("mcp_server.py") if _nombre(ll) in acciones]
    arbol = ast.parse((CARPETA / "rutas.py").read_text(encoding="utf-8"))
    vistas = set()
    for funcion in (f for f in ast.walk(arbol) if isinstance(f, ast.FunctionDef)):
        for llamada in [_nombre(n) for n in ast.walk(funcion) if isinstance(n, ast.Call)]:
            if llamada in acciones:
                _solo_panel_o_dueno([funcion], llamada)
                vistas.add((funcion.name, llamada))
    assert vistas == {("ocupar_desde_la_agenda", "ocupar"), ("liberar_desde_la_agenda", "liberar"),
                      ("cerrar_dias_desde_la_agenda", "cerrar"), ("abrir_dias_desde_la_agenda", "abrir"),
                      ("cambiar_mi_link", "generar"), ("sacar_link_de_la_agenda", "generar")}


def test_via_y_los_contadores_no_cambian_ninguna_reserva():
    """metricas.py y faltas.py solo leen y cuentan: no retiene, confirma, cancela ni marca nada (día 6, punto D)."""
    cambian = {"retener", "confirmar", "cancelar", "_cancelar", "cancelar_por_el_negocio", "registrar_pago",
               "marcar_asistencia", "deshacer_asistencia", "ocupar_bloques", "reservar", "vencer_retenidas", "update", "delete"}
    assert not [ll for ll in _llamadas("metricas.py") + _llamadas("faltas.py") if _nombre(ll) in cambian]
