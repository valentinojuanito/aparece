"""Chequeo del puente de reservas publicado: solo lee, nunca reserva, cobra ni manda mails.

Uso, desde la carpeta api/ y con el entorno virtual activado:

    python scripts/chequeo_render.py --url https://aparece-reservas-api.onrender.com
    python scripts/chequeo_render.py --url https://aparece-reservas-api.onrender.com --web https://aparece-reservas.onrender.com

Mira GET /api/reservas/salud (la base, el commit, el interruptor RESERVAS_SOLO_DEMO, los mails, Mercado Pago y la
búsqueda de pagos), que el servidor MCP responda con las tools que tiene este código, que los dos demos se vean por
REST, que ver_servicios y ver_negocio del demo traigan la política de cancelación, que la agenda del demo se vea sin clave y
sin datos de las personas, y que el panel no abra sin clave. Con --web,
además, que las páginas carguen, que la API le deje llamar a la web (CORS), que las dos tengan la misma dirección pública
(RESERVAS_WEB_URL) y, si es un dominio propio, que la dirección nueva de la API responda.

Al final va la lista de habilitación: lo que tiene que estar antes de poner RESERVAS_SOLO_DEMO=0. Termina con una línea,
«Se puede habilitar: sí» o «no, faltan: …». Lo que no se puede leer desde afuera se confirma a mano, después de mirarlo:

    --plan-pago              miré en Render que el plan de la API no es el gratis
    --respaldo-restaurado    ya restauré un respaldo en una base aparte y tenía las reservas

El respaldo de menos de 7 días sale de api/respaldos/registro.json, que escribe respaldo.py en esta computadora.

Cada línea empieza con ✔ (bien), ✘ (mal, con qué mirar), ? (a confirmar a mano) o · (dato, ni bien ni mal). Termina
con 0 si no hubo ningún ✘ y con 1 si hubo alguno. Lo que falta de la lista de habilitación no cuenta mientras
RESERVAS_SOLO_DEMO siga cerrado, salvo dos cosas que cuentan siempre: un demo que cobra de verdad, y un negocio real
activo con una dirección pública que no es de aparece.com.ar. No necesita ninguna clave: no lee api/.env.

Render gratis se duerme: el primer pedido puede tardar un minuto. Si dice que la búsqueda de pagos no corrió, probá
de nuevo en 3 minutos.
"""

import argparse
import asyncio
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import respaldo  # noqa: E402  el de esta carpeta: solo se lee cuándo fue el último
from app.reservas import direccion  # noqa: E402  qué dirección de la API le toca a cada web

DEMO = "consultorio-demo"
ESTETICA = "estetica-demo"
DEMO_SERVICIO = "demo-consulta"
# La tarea periódica corre cada 2 minutos (RESERVAS_MP_MINUTOS_TAREA): más de esto es que no está corriendo.
MINUTOS_SIN_BUSCAR = 10
ESPERA = 90  # segundos: Render gratis tarda en despertarse
MCP_CABECERAS = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
INICIO = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                     "clientInfo": {"name": "chequeo_render", "version": "1"}}}


@dataclass
class Resultado:
    marca: str  # ✔, ✘, ? o ·
    texto: str
    punto: str = ""  # de la lista de habilitación, el nombre corto para la última línea
    cuenta: bool = True  # si es ✘, ¿el chequeo termina con 1?

    def __str__(self) -> str:
        return f"{self.marca} {self.texto}"


def tools_de_este_codigo() -> list[str]:
    """Los nombres de las tools que registra mcp_server.py, para comparar con las que publica la API."""
    from app.reservas.mcp_server import servidor

    return sorted(tool.name for tool in asyncio.run(servidor.list_tools()))


def _bien(texto: str) -> Resultado:
    return Resultado("✔", texto)


def _mal(texto: str) -> Resultado:
    return Resultado("✘", texto)


def _dato(texto: str) -> Resultado:
    return Resultado("·", texto)


def _si_no(valor: object) -> str:
    return "sí" if valor else "no"


def _pedir(cliente: httpx.Client, metodo: str, url: str, **opciones) -> httpx.Response | str:
    """La respuesta, o el texto del error de red (sin cortar el chequeo)."""
    try:
        return cliente.request(metodo, url, **opciones)
    except httpx.HTTPError as error:
        return f"no respondió ({type(error).__name__})"


def chequear_salud(cliente: httpx.Client, api: str) -> list[Resultado]:
    respuesta = _pedir(cliente, "GET", f"{api}/api/reservas/salud")
    if isinstance(respuesta, str) or respuesta.status_code != 200:
        estado = respuesta if isinstance(respuesta, str) else f"respondió {respuesta.status_code}"
        return [_mal(f"GET /api/reservas/salud {estado}: ¿la URL es la de la API y el deploy terminó?")]
    datos = respuesta.json()
    salida = [_bien("GET /api/reservas/salud responde")]
    salida.append(_bien("La base responde") if datos.get("base_responde")
                  else _mal("La base no responde: mirá DATABASE_URL y que Neon esté andando"))
    salida.append(_bien(f"Commit publicado: {datos['commit']}") if datos.get("commit")
                  else _mal("No dice el commit: Render carga RENDER_GIT_COMMIT solo; ¿es Render?"))
    salida.append(_dato("RESERVAS_SOLO_DEMO cerrado: solo el demo cobra seña y manda mails" if datos.get("solo_demo")
                        else "RESERVAS_SOLO_DEMO=0: todos los negocios cobran seña y mandan mails"))
    if datos.get("mails_configurados"):
        salida.append(_bien("Los mails están configurados"))
        salida.append(_dato("Remitente de prueba de Resend: los mails van solo a RESERVAS_DEMO_EMAIL"
                            if datos.get("remitente_de_prueba") else "Remitente con dominio propio"))
    else:
        salida.append(_mal("Los mails no están configurados: faltan RESERVAS_MAIL_* (ver deploy.md)"))
    salida.append(_bien("Mercado Pago está configurado") if datos.get("mp_configurado")
                  else _mal("A Mercado Pago le falta una variable: GET …/admin/negocios/…/mercadopago dice cuál"))
    salida.append(_dato(f"El demo cobra de verdad: {_si_no(datos.get('demo_cobra'))}; "
                        f"con Mercado Pago conectado: {_si_no(datos.get('demo_conectado'))}"))
    minutos = datos.get("minutos_desde_la_ultima_busqueda_de_pagos")
    if minutos is None:
        salida.append(_mal("La búsqueda de pagos todavía no corrió desde que arrancó: probá de nuevo en 3 minutos"))
    elif minutos > MINUTOS_SIN_BUSCAR:
        salida.append(_mal(f"La búsqueda de pagos no corre hace {minutos} minutos: mirá el log de Render"))
    else:
        salida.append(_bien(f"La búsqueda de pagos corrió hace {minutos} minutos"))
    return salida


def _rpc(cliente: httpx.Client, api: str, cuerpo: dict) -> dict | str:
    respuesta = _pedir(cliente, "POST", f"{api}/mcp", json=cuerpo, headers=MCP_CABECERAS)
    if isinstance(respuesta, str):
        return respuesta
    if respuesta.status_code == 421:
        return "respondió 421: RESERVAS_MCP_HOSTS no tiene el dominio de la API"
    if respuesta.status_code != 200:
        return f"respondió {respuesta.status_code}"
    try:
        return respuesta.json()
    except ValueError:
        return "no respondió JSON"


def chequear_mcp(cliente: httpx.Client, api: str, esperadas: list[str]) -> list[Resultado]:
    inicio = _rpc(cliente, api, INICIO)
    if isinstance(inicio, str) or inicio.get("result", {}).get("serverInfo", {}).get("name") != "aparece-reservas":
        return [_mal(f"/mcp {inicio if isinstance(inicio, str) else 'no se presenta como aparece-reservas'}")]
    salida = [_bien(f"/mcp responde (versión {inicio['result']['serverInfo'].get('version') or '?'})")]
    lista = _rpc(cliente, api, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    if isinstance(lista, str) or "result" not in lista:
        return salida + [_mal(f"tools/list {lista if isinstance(lista, str) else 'devolvió un error'}")]
    tools = lista["result"].get("tools", [])
    publicadas = sorted(tool["name"] for tool in tools)
    if publicadas == esperadas:
        salida.append(_bien(f"Las {len(esperadas)} tools son las de este código: {', '.join(esperadas)}"))
    else:
        faltan = sorted(set(esperadas) - set(publicadas))
        sobran = sorted(set(publicadas) - set(esperadas))
        salida.append(_mal("Las tools no son las de este código (¿el deploy es de otra rama o de otro commit?)"
                           + (f"; faltan: {', '.join(faltan)}" if faltan else "")
                           + (f"; sobran: {', '.join(sobran)}" if sobran else "")))
    # Quien se anota no prueba quién es: la respuesta no puede traer nada de una espera que ya estaba.
    de_mas = {"espera_id", "ya_estaba", "link_baja"} & {
        campo for tool in tools if tool["name"] == "anotar_espera"
        for campo in tool.get("outputSchema", {}).get("properties", {})}
    if "anotar_espera" in publicadas:
        salida.append(_bien("anotar_espera no devuelve el link de baja ni si la persona ya estaba") if not de_mas
                      else _mal(f"anotar_espera devuelve {', '.join(sorted(de_mas))}: ¿el deploy es de este código?"))
    return salida


def chequear_demo(cliente: httpx.Client, api: str) -> list[Resultado]:
    salida = []
    busqueda = _pedir(cliente, "GET", f"{api}/api/reservas/negocios", params={"texto": "demo"})
    encontrado = (not isinstance(busqueda, str) and busqueda.status_code == 200
                  and any(n.get("negocio_id") == DEMO for n in busqueda.json().get("negocios", [])))
    salida.append(_bien("buscar_negocios encuentra el Consultorio Demo") if encontrado
                  else _mal("buscar_negocios no encuentra el Consultorio Demo: ¿se cargó la semilla?"))
    estetica = (not isinstance(busqueda, str) and busqueda.status_code == 200
                and any(n.get("negocio_id") == ESTETICA for n in busqueda.json().get("negocios", [])))
    salida.append(_bien("buscar_negocios encuentra la Estética Demo") if estetica
                  else _mal("buscar_negocios no encuentra la Estética Demo: ¿corrió la semilla de este código?"))
    # El buscador entre negocios (buscar_turnos), sin via: no cuenta ninguna búsqueda. Tiene que comparar negocios de
    # demostración, todos marcados, cada opción con su por_que y horarios que salen de sus agendas.
    turnos = _pedir(cliente, "GET", f"{api}/api/reservas/buscar", params={"que": "limpieza dental demo", "limite": 10})
    opciones = [] if isinstance(turnos, str) or turnos.status_code != 200 else turnos.json().get("opciones", [])
    if isinstance(turnos, str) or turnos.status_code != 200:
        salida.append(_mal("buscar_turnos no responde: ¿el deploy es de este código?"))
    elif len({o.get("negocio_id") for o in opciones}) < 2:
        salida.append(_mal("buscar_turnos no encuentra dos consultorios de demostración para comparar: ¿corrió la "
                           "semilla de este código?"))
    elif not all(o.get("demo") is True and o.get("por_que") and o.get("horarios") for o in opciones) \
            or "paga para salir primero" not in turnos.json().get("orden", ""):
        salida.append(_mal("buscar_turnos trae opciones sin marcar como demo, sin por_que o sin horarios"))
    else:
        salida.append(_bien(f"buscar_turnos compara los consultorios de demostración: {len(opciones)} opciones, cada "
                            "una con su por_que"))
    servicios = _pedir(cliente, "GET", f"{api}/api/reservas/negocios/{DEMO}/servicios")  # sin via: no cuenta visitas
    if isinstance(servicios, str) or servicios.status_code != 200:
        salida.append(_mal("ver_servicios del demo no responde"))
    else:
        salida.append(_bien(f"ver_servicios del demo: {len(servicios.json().get('servicios', []))} servicios"))
        salida.append(_bien("ver_servicios del demo trae la política de cancelación") if _trae_politica(servicios.json())
                      else _mal("ver_servicios del demo no trae la política de cancelación: ¿el deploy es de este "
                                "código?"))
        # La lista de espera (anotar_espera): el demo siempre tiene la de prueba, abierto o cerrado el interruptor.
        salida.append(_bien("ver_servicios del demo tiene lista de espera (anotar_espera)")
                      if servicios.json().get("lista_de_espera") is True
                      else _mal("ver_servicios del demo no tiene lista de espera: ¿el deploy es de este código?"))
    # El link del mail que confirma el email de la lista de espera. Con GET no confirma nada: si la ruta existe responde
    # 405 (pide POST), y así este chequeo sigue sin escribir.
    confirmar = _pedir(cliente, "GET", f"{api}/api/reservas/espera/{'0' * 32}/confirmacion")
    salida.append(_bien("La lista de espera pide confirmar el email (y no se confirma con solo abrir el link)")
                  if not isinstance(confirmar, str) and confirmar.status_code == 405
                  else _mal("La lista de espera no pide confirmar el email: ¿el deploy es de este código?"))
    ficha = _pedir(cliente, "GET", f"{api}/api/reservas/negocios/{DEMO}/ficha")
    if isinstance(ficha, str) or ficha.status_code != 200 or not _trae_politica(ficha.json()) \
            or "asistencia" not in ficha.json():
        salida.append(_mal("ver_negocio del demo no responde con su ficha"))
    else:
        salida.append(_bien("ver_negocio del demo: la ficha, con su política y su asistencia"))
    horarios = _pedir(cliente, "GET", f"{api}/api/reservas/negocios/{DEMO}/horarios",
                      params={"servicio_id": DEMO_SERVICIO})
    if isinstance(horarios, str) or horarios.status_code != 200:
        salida.append(_mal("ver_horarios del demo no responde"))
    else:
        salida.append(_bien(f"ver_horarios del demo: {len(horarios.json().get('horarios', []))} horarios"))
    agenda = _pedir(cliente, "GET", f"{api}/api/reservas/negocios/{DEMO}/agenda")
    if isinstance(agenda, str) or agenda.status_code != 200:
        salida.append(_mal(f"La agenda del demo no se ve sin clave ({agenda if isinstance(agenda, str) else agenda.status_code})"))
    else:
        turnos = [t for dia in agenda.json().get("dias", []) for t in dia.get("turnos", [])]
        sin_datos = all(set(t) & {"telefono", "email", "nombre", "codigo"} == set() and t.get("reserva_id") is None
                        for t in turnos)
        salida.append(_bien(f"La agenda del demo se ve sin clave, sin datos de las personas ({len(turnos)} turnos hoy "
                            "y mañana)") if sin_datos
                      else _mal("La agenda del demo sin clave muestra datos de las personas o el número de reserva"))
    panel = _pedir(cliente, "GET", f"{api}/api/reservas/admin/avisos")
    if not isinstance(panel, str) and panel.status_code == 401:
        salida.append(_bien("El panel de reservas no abre sin clave (401)"))
    elif not isinstance(panel, str) and panel.status_code == 503:
        salida.append(_mal("El panel de reservas responde 503: ADMIN_CLAVE falta o tiene menos de 32 caracteres"))
    else:
        salida.append(_mal(f"El panel de reservas sin clave {panel if isinstance(panel, str) else 'respondió ' + str(panel.status_code)}: tendría que ser 401"))
    return salida


def _trae_politica(respuesta: dict) -> bool:
    """¿La respuesta trae la política como la lee una persona? Con su versión y su texto."""
    politica = respuesta.get("politica")
    return (isinstance(politica, dict) and isinstance(politica.get("version"), int)
            and isinstance(politica.get("texto"), str) and bool(politica["texto"].strip()))


def _la_web_muestra_la_politica(cliente_web: httpx.Client, web: str) -> bool | None:
    """¿La página de reservas publicada es la que muestra la política antes de reservar y de pagar? La marca queda
    adentro de la web al compilarla (web/app/reservar/layout.tsx). None si la página no se pudo leer."""
    respuesta = _pedir(cliente_web, "GET", f"{web}/reservar/?n={DEMO}")
    if isinstance(respuesta, str) or respuesta.status_code != 200:
        return None
    return re.search(r'<meta name="politica-antes-de-pagar" content="si"', respuesta.text) is not None


def _politica_a_la_vista(cliente: httpx.Client, api: str, web: str | None,
                         cliente_web: httpx.Client | None) -> tuple[str, str] | None:
    """Lo que la base no puede decir: que la política se muestre de verdad antes de pagar, por las tools y REST (el
    mismo dato) y en la página de reservas. None si se ve en los dos lados."""
    servicios = _pedir(cliente, "GET", f"{api}/api/reservas/negocios/{DEMO}/servicios")  # sin via: no cuenta visitas
    if isinstance(servicios, str) or servicios.status_code != 200 or not _trae_politica(servicios.json()):
        return "✘", "ver_servicios no trae la política de cancelación: los agentes no la pueden mostrar antes de pagar"
    lista = _rpc(cliente, api, {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}})
    tools = {} if isinstance(lista, str) else {t["name"]: t for t in lista.get("result", {}).get("tools", [])}
    if "politica" not in tools.get("ver_servicios", {}).get("outputSchema", {}).get("properties", {}) or \
            "politica_version" not in tools.get("reservar", {}).get("inputSchema", {}).get("properties", {}):
        return "✘", "Las tools de /mcp no muestran la política de cancelación antes de reservar"
    visible = _la_web_muestra_la_politica(cliente_web, web) if web and cliente_web else None
    if visible is None:
        return "a confirmar", ("Las reservas guardan la política y las tools la muestran; falta mirar que la página de "
                               "reservas la muestre antes de pagar: corré esto con --web")
    if not visible:
        return "✘", "La página de reservas publicada no muestra la política de cancelación antes de pagar"
    return None


def chequear_web(cliente_web: httpx.Client, cliente_api: httpx.Client, api: str, web: str) -> list[Resultado]:
    salida = []
    for camino in (f"/reservar/?n={DEMO}", "/turnos/", "/reservar/compartir/", f"/reservar/agenda/?n={DEMO}",
                   "/reservar/buscar/"):
        respuesta = _pedir(cliente_web, "GET", f"{web}{camino}")
        if not isinstance(respuesta, str) and respuesta.status_code == 200:
            salida.append(_bien(f"La web carga {camino}"))
        else:
            salida.append(_mal(f"La web no carga {camino} ({respuesta if isinstance(respuesta, str) else respuesta.status_code})"))
    partes = urlsplit(web)
    origen = f"{partes.scheme}://{partes.netloc}"
    respuesta = _pedir(cliente_api, "GET", f"{api}/api/reservas/negocios/{DEMO}/servicios", headers={"origin": origen})
    if not isinstance(respuesta, str) and respuesta.headers.get("access-control-allow-origin") == origen:
        salida.append(_bien(f"La API deja llamar a la web ({origen})"))
    else:
        salida.append(_mal(f"La API no deja llamar a la web: sumá {origen} a CORS_ORIGINS de la API (la de RESERVAS_WEB_URL va "
                           "sola)"))
    return salida + _misma_direccion(cliente_web, cliente_api, api, web)


PUNTOS = {"webhook": "el webhook de Mercado Pago", "remitente": "el remitente propio", "dominio": "el dominio propio",
          "dominio_aparece": "que la dirección pública sea de aparece.com.ar", "plan_render": "el plan de Render",
          "respaldo_reciente": "un respaldo de menos de 7 días",
          "respaldo_restaurado": "restaurar un respaldo", "politica": "la política de cancelación antes de pagar",
          "demo_simulado": "que el demo no cobre de verdad"}


def _meta_de_compartir(cliente_web: httpx.Client, web: str, nombre: str, forma: str) -> str:
    """Un dato que quedó adentro de la web al compilarla. Vacío si no se pudo leer."""
    respuesta = _pedir(cliente_web, "GET", f"{web}/reservar/compartir/")
    if isinstance(respuesta, str) or respuesta.status_code != 200:
        return ""
    encontrada = re.search(rf'<meta name="{nombre}" content="({forma})"', respuesta.text)
    return encontrada.group(1) if encontrada else ""


def _direccion_del_qr(cliente_web: httpx.Client, web: str) -> str:
    """«propia» o «prueba», según la RESERVAS_WEB_URL con la que se armó la web."""
    return _meta_de_compartir(cliente_web, web, "direccion-del-qr", "propia|prueba")


def _misma_direccion(cliente_web: httpx.Client, cliente_api: httpx.Client, api: str, web: str) -> list[Resultado]:
    """RESERVAS_WEB_URL está en dos servicios (la API y la web): tienen que decir lo mismo. La API no publica la suya, pero
    rechaza (422) la dirección de una página que no sea de ahí. Y con un dominio propio, los avisos de Mercado Pago van a la
    dirección nueva de la API: tiene que responder."""
    publica = _meta_de_compartir(cliente_web, web, "direccion-publica", r"https?://[^\"\s]+")
    declarada = bool(publica)
    publica = publica or web  # sin la variable, la web usa la dirección donde está abierta
    pagina = _pedir(cliente_api, "GET", f"{api}/api/reservas/negocios/{DEMO}/pagina",
                    params={"url": f"{publica}/reservar/?n={DEMO}"})
    estado = pagina if isinstance(pagina, str) else pagina.status_code
    if estado == 200 and not declarada and not direccion.es_de_prueba(web):
        salida = [_mal("La web no tiene RESERVAS_WEB_URL: los QR siguen siendo de prueba y los links viejos no pasan a "
                       f"{web}. Cargá la misma que en la API y volvé a armar la web")]
    elif estado == 200 and not declarada:
        salida = [_dato("La web no tiene RESERVAS_WEB_URL: los links y los QR de compartir usan la dirección donde está abierta")]
    elif estado == 200:
        salida = [_bien(f"La API acepta la dirección pública de la web ({publica})")]
    elif estado == 422:
        salida = [_mal(f"RESERVAS_WEB_URL no es la misma en la API y en la web ({'la web dice' if declarada else 'la web no la tiene y está en'} {publica}): cargá la misma en los "
                       "dos servicios")]
    else:
        salida = [_mal(f"No se pudo comparar la dirección pública de la API y de la web ({estado})")]
    nueva = direccion.api_url(publica)
    if estado == 200 and nueva and nueva != api:  # si la API tiene otra, los avisos no van ahí
        salud = _pedir(cliente_api, "GET", f"{nueva}/api/reservas/salud")
        responde = not isinstance(salud, str) and salud.status_code == 200
        salida.append(_bien(f"La API responde en su dirección nueva ({nueva})") if responde else
                      _mal(f"La API no responde en {nueva}, y ahí van los avisos de Mercado Pago: agregá ese dominio en "
                           "Render y su registro DNS, o volvé atrás RESERVAS_WEB_URL (deploy.md, «Pasar a aparece.com.ar»)"))
    return salida


def chequear_habilitacion(cliente: httpx.Client, api: str, web: str | None, cliente_web: httpx.Client | None, *,
                          plan_pago: bool = False, respaldo_restaurado: bool = False,
                          respaldos: Path = respaldo.CARPETA) -> list[Resultado]:
    """La lista que publica /salud, completada con lo que se ve desde esta computadora y lo confirmado a mano."""
    respuesta = _pedir(cliente, "GET", f"{api}/api/reservas/salud")
    datos = respuesta.json() if not isinstance(respuesta, str) and respuesta.status_code == 200 else {}
    lista = {p["clave"]: (p["marca"], p["texto"]) for p in datos.get("habilitacion", [])}
    apuran = {p["clave"] for p in datos.get("habilitacion", []) if p.get("apura")}
    if set(lista) != set(PUNTOS):
        return [_mal("No se pudo leer la lista de habilitación de /salud: ¿el deploy es de este código?")]
    if plan_pago:
        lista["plan_render"] = ("✔", "El plan de Render no es el gratis (confirmado a mano)")
    if respaldo_restaurado:
        lista["respaldo_restaurado"] = ("✔", "Ya se restauró un respaldo en una base aparte (confirmado a mano)")
    ultimo = respaldo.ultimo_respaldo(respaldos)
    if respaldo.es_reciente(ultimo):
        lista["respaldo_reciente"] = ("✔", f"Hay un respaldo del {ultimo:%d/%m/%Y} en esta computadora")
    else:
        lista["respaldo_reciente"] = ("✘", (f"El último respaldo es del {ultimo:%d/%m/%Y}" if ultimo else
                                            "No hay ningún respaldo en esta computadora") + ": corré scripts/respaldo.py")
    if lista["dominio"][0] == "✔":
        del_qr = _direccion_del_qr(cliente_web, web) if web and cliente_web else ""
        if del_qr == "prueba":
            lista["dominio"] = ("✘", "La dirección que va en el QR es de prueba (RESERVAS_WEB_URL en la web del puente)")
        elif del_qr != "propia":
            lista["dominio"] = ("a confirmar", "El dominio de la API es propio; falta mirar el que va en el QR: corré esto "
                                               "con --web")
    if lista["politica"][0] == "✔":
        lista["politica"] = _politica_a_la_vista(cliente, api, web, cliente_web) or lista["politica"]
    abierto = datos.get("solo_demo") is False
    return [Resultado("?" if marca == "a confirmar" else marca, texto, punto=PUNTOS[clave],
                      cuenta=abierto or clave == "demo_simulado" or clave in apuran)
            for clave, (marca, texto) in ((clave, lista[clave]) for clave in PUNTOS)]


def se_puede_habilitar(resultados: list[Resultado]) -> str:
    puntos = [r for r in resultados if r.punto]
    if not puntos:
        return "Se puede habilitar: no, no se pudo leer la lista."
    faltan = [r.punto + (" (a confirmar)" if r.marca == "?" else "") for r in puntos if r.marca != "✔"]
    return f"Se puede habilitar: no, faltan: {', '.join(faltan)}." if faltan else "Se puede habilitar: sí."


def chequear(api: str, web: str | None = None, *, cliente_api: httpx.Client | None = None,
             cliente_web: httpx.Client | None = None, esperadas: list[str] | None = None,
             **a_mano) -> list[Resultado]:
    """Todos los chequeos, en orden. Los clientes se pueden pasar (los tests usan la API en memoria)."""
    api, web = api.rstrip("/"), web.rstrip("/") if web else None
    cliente_api = cliente_api or httpx.Client(timeout=ESPERA, follow_redirects=True)
    resultados = chequear_salud(cliente_api, api)
    resultados += chequear_mcp(cliente_api, api, esperadas if esperadas is not None else tools_de_este_codigo())
    resultados += chequear_demo(cliente_api, api)
    if web:
        cliente_web = cliente_web or httpx.Client(timeout=ESPERA, follow_redirects=True)
        resultados += chequear_web(cliente_web, cliente_api, api, web)
    lista = chequear_habilitacion(cliente_api, api, web, cliente_web, **a_mano)
    if any(r.punto for r in lista):
        resultados.append(_dato("Lista de habilitación, para poner RESERVAS_SOLO_DEMO=0:"))
    return resultados + lista


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chequeo del puente de reservas publicado (solo lee).")
    parser.add_argument("--url", required=True, help="La URL de la API, por ejemplo https://aparece-reservas-api.onrender.com")
    parser.add_argument("--web", help="La URL de la web del puente, para chequear las páginas y CORS")
    parser.add_argument("--plan-pago", action="store_true", help="Ya miré en Render que el plan de la API no es el gratis")
    parser.add_argument("--respaldo-restaurado", action="store_true",
                        help="Ya restauré un respaldo en una base aparte y tenía las reservas")
    opciones = parser.parse_args(argumentos)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # la consola de Windows
    resultados = chequear(opciones.url, opciones.web, plan_pago=opciones.plan_pago,
                          respaldo_restaurado=opciones.respaldo_restaurado)
    for resultado in resultados:
        print(resultado)
    malos = sum(resultado.marca == "✘" and resultado.cuenta for resultado in resultados)
    print("Todo bien." if not malos else f"{malos} {'cosa' if malos == 1 else 'cosas'} para mirar.")
    print(se_puede_habilitar(resultados))
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(main())
