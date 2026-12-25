"""Controles de las pantallas de reprogramar del lado de la persona (rama puente-reprogramar), que corren con pytest:

- /turnos/cambiar/ (el link que el negocio manda por WhatsApp cuando él no puede atender): qué rutas arma, que la llave
  sale solo de lo que va después de «#», viaja solo en X-Cambio y no se guarda, y que abrir el link no cambia nada.
- «Cambiar el horario» en /turnos/: con el código de siempre, por la ruta de reprogramar_reserva.
- Los tipos y el ejemplo de la web son los de la API.

El recorrido en un navegador está en web/scripts/probar-reservas.mjs («Reprogramar: el paciente»).
"""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError

from app.reservas import reprogramar, reservas
from app.reservas.reprogramar import TurnoCambiado, TurnoParaCambiar
from app.reservas.reservas import ReservaPublica

WEB = Path(__file__).resolve().parents[3] / "web"
PANTALLAS = WEB / "app"
TURNOS = PANTALLAS / "turnos" / "page.tsx"
CAMBIAR = PANTALLAS / "turnos" / "cambiar" / "page.tsx"
# Elegir otro horario (lo usan las dos pantallas) y los horarios dibujados (los mismos de /reservar).
OTRO_HORARIO = PANTALLAS / "turnos" / "otro-horario.tsx"
GRILLA = PANTALLAS / "reservar" / "_lib" / "horarios.tsx"
API_TS = PANTALLAS / "reservar" / "_lib" / "api.ts"

pytestmark = pytest.mark.skipif(not TURNOS.exists(), reason="sin la carpeta web")

_LEE = r"""\.get\(\s*["'`]([^"'`]*)["'`]\s*\)"""


def _codigo(archivo: Path) -> str:
    """El archivo sin comentarios, para que una explicación no cuente como uso."""
    texto = archivo.read_text(encoding="utf-8")
    texto = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'])//.*$", r"\1", texto)


def _tipo(nombre: str) -> str:
    """El cuerpo de «export type Nombre = { … };» en _lib/api.ts."""
    return re.search(rf"export type {nombre} = \{{(.*?)\n\}};", _codigo(API_TS), flags=re.S).group(1)


def test_cambiar_manda_la_llave_solo_en_x_cambio_y_solo_a_los_cambios_de_ese_turno():
    codigo = _codigo(CAMBIAR)
    # Lo único que arma: las rutas del cambio de ese turno, y los links al turno nuevo y a reservar otro (de la web).
    assert set(re.findall(r"`(/[a-z/]+)", codigo)) == {"/negocios/", "/turnos/", "/reservar/"}
    assert "`/negocios/${encodeURIComponent(negocio)}/cambios/${encodeURIComponent(reserva)}${que}`" in codigo
    assert re.findall(r'rutaDe\(negocioId, reservaId(?:, "([a-z/]*)")?\)', codigo) == ["", "", "/cancelacion"]
    # Un solo lugar habla con la API, y siempre lleva la llave en X-Cambio: nunca en la dirección ni en el cuerpo.
    assert codigo.count("fetch(") == codigo.count("`${API_RESERVAS}/api/reservas${ruta}`") == 1
    assert codigo.count("X-Cambio") == 1 and 'const encabezados: Record<string, string> = { "X-Cambio": llave };' in codigo
    componente = codigo.split("function Cambiar() {")[1]
    con_llave = re.findall(r"pedir<\w+>\((.*?), llave[,)]", componente)
    assert con_llave == ["rutaDe(negocioId, reservaId)", "rutaDe(negocioId, reservaId)",
                         'rutaDe(negocioId, reservaId, "/cancelacion")']
    # Fuera de esos tres pedidos, la llave solo se mira para saber si está: no se arma nada con ella ni se le pasa a nadie.
    for linea in componente.splitlines():
        sin_pedidos = re.sub(r"pedir<\w+>\(rutaDe\([^)]*\), llave", "", linea)
        sin_mirar = re.sub(r"!+llave\b|\bllave === undefined|\[llave, setLlave\]|, llave, completo, intento\]", "", sin_pedidos)
        assert not re.search(r"\bllave\b", sin_mirar), linea
    assert "${llave" not in codigo and "apiReservas" not in codigo  # los horarios (sin llave) los pide otro-horario.tsx
    for otro in ("X-Agenda", "X-Clave", "x-clave"):
        assert otro not in codigo, otro
    # La llave sale solo de lo que va después de «#», con una forma fija, y no se guarda en ningún lado.
    assert "/^#t=([A-Za-z0-9_-]{43})$/.exec(window.location.hash)" in codigo and codigo.count("window.location") == 1
    for prohibido in ("Storage", "document.cookie", "history.", "location.search", "location.href", "console.",
                      "sendBeacon", "XMLHttpRequest", "dangerouslySetInnerHTML"):
        assert prohibido not in codigo, prohibido
    # De la dirección lee solo el negocio y el número de reserva, y los usa solo si tienen forma de id.
    assert set(re.findall(_LEE, codigo)) == {"n", "r"} and codigo.count("useSearchParams()") == 1
    assert "FORMA_ID.test(negocioId) && FORMA_ID.test(reservaId) && !!llave" in codigo
    layout = _codigo(CAMBIAR.parent / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout
    # Y /turnos/ sigue leyendo de la dirección solo el número de reserva.
    assert set(re.findall(_LEE, _codigo(TURNOS))) == {"r"}


def test_el_link_que_arma_la_api_es_el_que_lee_la_pagina(monkeypatch):
    """El mensaje de WhatsApp lleva …/turnos/cambiar/?n=NEGOCIO&r=RESERVA#t=LLAVE: lo mismo que la página sabe leer."""
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://web.ejemplo.com")
    llave = "Ab3-_" * 8 + "xyz"
    link = urlsplit(reprogramar._direccion_del_link("consultorio-demo", "a1b2c3", llave))
    assert link.path == "/turnos/cambiar/" and (CAMBIAR.parent.relative_to(PANTALLAS).as_posix() == "turnos/cambiar")
    assert parse_qs(link.query) == {"n": ["consultorio-demo"], "r": ["a1b2c3"]}
    forma = re.search(r"/\^#t=(.*?)\$/\.exec", _codigo(CAMBIAR)).group(1)
    assert forma == "([A-Za-z0-9_-]{%d})" % reprogramar._FORMA_DEL_LINK
    assert re.fullmatch(forma, link.fragment.removeprefix("t=")) and link.fragment.startswith("t=")
    assert reprogramar._tiene_forma(llave) and llave not in link.query


def test_abrir_el_link_no_cambia_ni_cancela_nada():
    """Los antivirus y las vistas previas de WhatsApp abren los links solos: al abrir, la página solo mira el turno."""
    codigo = _codigo(CAMBIAR)
    efectos = [e.split("\n  }, [")[0] for e in codigo.split("useEffect(")[1:]]
    assert len(efectos) == 2
    for efecto in efectos:
        assert not [p for p in ('"POST"', "cambiar(", "cancelar(", "setHecho({") if p in efecto], efecto
    assert "pedir<TurnoParaCambiar>(rutaDe(negocioId, reservaId), llave)" in efectos[1]
    # Cambiar y cancelar salen solo de un toque: el de confirmar de «Elegir otro horario» y el de «Sí, cancelar».
    assert codigo.count('"POST"') == 3 and codigo.count("alConfirmar={cambiar}") == 1  # el tipo de pedir() y los dos pedidos
    assert codigo.count("onClick={() => void cancelar()}") == 1 and codigo.count("cancelar()") == 2


def test_el_codigo_del_turno_nuevo_lo_arma_la_pagina_como_al_reservar():
    codigo, reservar = _codigo(CAMBIAR), _codigo(PANTALLAS / "reservar" / "page.tsx")
    # El mismo armado y la misma memoria para el reintento que /reservar: un código al azar por horario pedido.
    for pagina in (codigo, reservar):
        assert pagina.count("codigoDelPedido(horario.horario_id)") == 1
    assert "{\n        horario_id: horario.horario_id,\n        codigo,\n      }" in codigo
    # El código que arma la web es de los que la API acepta: 32 caracteres y al menos 12 distintos.
    api = _codigo(API_TS)
    assert "new Uint8Array(24)" in api and "if (new Set(codigo).size >= 12) return codigo;" in api
    from app.reservas import accesos

    assert accesos.MINIMO_DISTINTOS <= 12 and accesos.tiene_forma("Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4z")
    # Se guarda (como al reservar) solo si la API dice que quedó registrado; si no, no se muestra el link con el código.
    assert "if (nueva.codigo_vale) {\n        guardarReserva(nueva, codigo);" in codigo
    con_link, sin_link = codigo.split("{nueva.codigo_vale ? (")[1].split(") : (")[:2]
    assert "`/turnos/#r=${nueva.reserva_id}&c=${codigo}`" in con_link
    assert "codigo" not in sin_link.split("</div>")[0] and "el teléfono con el que reservaste" in sin_link


def test_elegir_otro_horario_no_ve_el_codigo_ni_la_llave_y_ofrece_solo_el_mismo_servicio():
    otro, grilla = _codigo(OTRO_HORARIO), _codigo(GRILLA)
    for pieza in (otro, grilla):
        for prohibido in ("fetch(", "X-Cambio", "llave", "codigo", "Storage", "location.", "document.cookie",
                          "dangerouslySetInnerHTML", "<textarea", "<input", "useSearchParams"):
            assert prohibido not in pieza, prohibido
    # Los horarios son los de siempre (el mismo motor que /reservar), del servicio del turno y nunca de otro.
    assert otro.count("apiReservas.") == 1 and "apiReservas.horarios(negocioId, servicioId, desde, hasta)" in otro
    assert "apiReservas" not in grilla
    assert "pedir<HorariosLibres>(" in _codigo(API_TS).split("horarios: (negocio: string, servicio: string")[1][:200]
    # Solo los días que deja el cambio: el tope sale de lo que dice la API, y el servidor lo vuelve a mirar.
    assert "menor(primera.reservable_hasta, sumarDias(primera.hoy, diasAdelante))" in otro
    assert "fechaDe(h.inicio) <= tope" in otro and "ultima.hasta < tope" in otro
    # /reservar y el cambio dibujan los horarios con la misma pieza.
    assert _codigo(PANTALLAS / "reservar" / "page.tsx").count("<GrillaDeHorarios") == 1 and otro.count("<GrillaDeHorarios") == 1
    # Antes de confirmar: de cuál a cuál, y que la seña pasa. Confirmar es un toque aparte.
    confirmar = otro.split('aria-label="Confirmar el cambio"')[1]
    assert confirmar.index("cuando(actual)") < confirmar.index("cuando(elegido)") < confirmar.index("Sí, cambiar el turno")
    assert "Tu seña pasa al turno nuevo: no hay que pagar de nuevo." in confirmar
    assert otro.count("alConfirmar(elegido)") == 1 and "alConfirmar(" not in otro.split("useEffect(")[1].split("}, [])")[0]


def test_turnos_cambia_el_horario_con_el_codigo_y_la_reserva_reemplazada_lleva_al_turno_nuevo():
    turnos, api = _codigo(TURNOS), _codigo(API_TS)
    # El cambio va por la ruta de reprogramar_reserva, con el código en el cuerpo (nunca en la dirección).
    assert "pedir<ReservaPublica>(`/reservas/${enc(reserva)}/cambio`, { codigo, horario_id })" in api
    assert turnos.count("apiReservas.cambiar(d.reserva_id, codigo, h.horario_id)") == 1
    # Se ofrece solo con el código y si la API dice hasta cuándo; ese límite es el de la API, no una cuenta de la página.
    assert 'const cambioHasta = codigo && d.estado === "confirmada" ? (d.cambio_hasta ?? null) : null;' in turnos
    assert "{codigo && cambioHasta && !preguntando && (" in turnos
    assert "Lo podés cambiar una sola vez, hasta el {cuandoEs(cambioHasta)}." in turnos
    dias = int(re.search(r"const DIAS_PARA_CAMBIAR = (\d+);", turnos).group(1))
    assert dias == reprogramar.DIAS_ADELANTE == TurnoParaCambiar.model_fields["dias_adelante"].default
    # El turno nuevo es otra reserva con el mismo código: la página pasa a mostrarla sin recargar y sin el código en la barra.
    pasar = turnos.split("function pasarAlTurnoNuevo(")[1].split("\n  }\n")[0]
    assert 'window.history.replaceState(window.history.state, "", `/turnos/?r=${id}`)' in pasar
    assert "codigoAlTurnoNuevo(reservaId, datos, codigo)" in pasar and "FORMA_ID.test(id)" in pasar
    assert not [p for p in ("location.assign", "location.reload", "fetch(", "${codigo") if p in pasar]
    assert turnos.count("window.location.hash") == 1 and "c=${" not in turnos
    # La que se pasó a otro horario no se muestra como cancelada: lleva al turno nuevo.
    reemplazada = turnos.split('case "cancelada":\n      if (d.reemplazada_por) {')[1].split("\n      }\n")[0]
    assert "Este turno se pasó a otro horario" in reemplazada and "Ver el turno nuevo" in reemplazada
    assert "Turno cancelado" not in reemplazada and "alVerElNuevo(nuevo)" in reemplazada
    assert 'd.reemplazada_por ? { tono: "marca", etiqueta: "Cambió de horario" }' in turnos
    assert "{d.reemplaza_a && <p className={texto}>Este turno reemplaza al que tenías antes.</p>}" in turnos
    # La página dice a su modo lo que la API le escribe a un agente cuando el horario se acaba de ocupar.
    assert reservas._NO_LIBRE.startswith(re.search(r'HORARIO_OCUPADO\s*=\s*"([^"]+)"', api).group(1))
    otro = _codigo(OTRO_HORARIO)
    assert "horarioRecienOcupado(e.message) ? RECIEN_OCUPADO : horarioYaPaso(e.message) ? YA_PASO : e.message" in otro
    assert 'YA_PASO = "Ese horario ya pasó o quedó muy cerca: tu turno quedó como estaba. Elegí otro."' in otro


def test_los_tipos_de_la_web_son_los_de_la_api():
    campos = set(re.findall(r"^\s+(\w+)\??:", _tipo("TurnoParaCambiar"), flags=re.M))
    assert campos == set(TurnoParaCambiar.model_fields)
    de_la_reserva = set(re.findall(r"^\s+(\w+)\??:", _tipo("ReservaPublica"), flags=re.M))
    assert {"reemplaza_a", "reemplazada_por", "cambio_hasta"} <= de_la_reserva <= set(ReservaPublica.model_fields)
    assert 'export type TurnoPorElLink = Omit<ReservaPublica, "cliente"> & { cliente: null };' in _codigo(API_TS)
    assert "export type TurnoCambiado = TurnoPorElLink & { codigo_vale: boolean };" in _codigo(API_TS)
    assert set(TurnoCambiado.model_fields) - set(ReservaPublica.model_fields) == {"codigo_vale"}


def test_la_respuesta_de_ejemplo_del_turno_para_cambiar_es_la_de_la_api():
    ejemplo = json.loads((WEB / "scripts" / "reservas-ejemplo.json").read_text(encoding="utf-8"))
    turno = ejemplo["turno_para_cambiar"]
    # Ida y vuelta por el modelo: ni un campo de más ni uno de menos, y con los mismos valores.
    assert TurnoParaCambiar.model_validate(turno).model_dump(mode="json") == turno
    # Es el turno de la reserva de ejemplo: el mismo negocio, servicio, profesional y horario.
    reserva = ejemplo["reserva"]
    assert (turno["negocio_id"], turno["negocio"], turno["reserva_id"]) == (
        reserva["negocio"]["id"], reserva["negocio"]["nombre"], reserva["reserva_id"])
    assert (turno["servicio_id"], turno["servicio"], turno["sena"]) == (
        reserva["servicio"]["id"], reserva["servicio"]["nombre"], reserva["servicio"]["sena"])
    assert (turno["profesional"], turno["inicio"], turno["dia_semana"]) == (
        reserva["recurso"]["nombre"], reserva["inicio"], reserva["dia_semana"])
    # Con el link del negocio la respuesta va sin los datos de la persona: el modelo no los acepta.
    assert TurnoCambiado.model_validate(reserva | {"cliente": None}).codigo_vale is True
    with pytest.raises(ValidationError):
        TurnoCambiado.model_validate(reserva)


def test_los_textos_no_piden_motivos_ni_prometen_plazos_de_devolucion():
    for archivo in (CAMBIAR, OTRO_HORARIO):
        codigo = _codigo(archivo)
        # Nada de motivos ni campos libres (regla 3): se elige un horario o se cancela, con botones.
        assert not [p for p in ("<textarea", "<input", "<select", "motivo", "Motivo") if p in codigo], archivo.name
    codigo = _codigo(CAMBIAR)
    # La seña la devuelve el negocio desde su Mercado Pago (regla 1), y la página no dice en cuánto tiempo.
    devolucion = codigo.split("const devolucion = turno.sena_pagada")[1].split(": null;")[0]
    assert "te va a devolver la seña de ${pesos(turno.sena)}" in devolucion
    assert "La devuelve el negocio, desde su Mercado Pago." in devolucion
    assert codigo.count("{devolucion && ") == 2  # antes de cancelar y después
    for plazo in ("hábiles", "horas", " días", "enseguida", "automátic", "en el acto", "de inmediato"):
        assert plazo not in codigo, plazo
    # Lo simulado se dice: el aviso de demostración va en las tres pantallas (ver, cambiado y cancelado).
    assert codigo.count("<Avisos demo={") == 3
    assert 'demo ? "De prueba" : "Confirmado"' in codigo
    # El 401 muestra lo que dice la API, que no cuenta si el turno existe.
    assert codigo.count("setLinkViejo(e.message)") == 3 and "texto={linkViejo}" in codigo
    assert reprogramar._LINK_VIEJO.startswith("Ese link ya no sirve")


# --- El lado del dueño, en su agenda ---

AGENDA = PANTALLAS / "reservar" / "agenda" / "page.tsx"


def test_avisar_por_whatsapp_es_un_formulario_como_recordar_y_la_llave_no_va_en_la_direccion():
    codigo = _codigo(AGENDA)
    formulario = codigo[codigo.index("function AvisarElCambio"):codigo.index("function SenasParaDevolver")]
    # La API contesta con la redirección a WhatsApp: la página no lee ni el teléfono ni el link de la persona.
    assert 'method="post"' in formulario and "/aviso-de-cambio`}" in formulario
    assert '<input type="hidden" name="llave" value={llave} />' in formulario
    assert 'target="_blank"' in formulario and 'rel="noopener noreferrer"' in formulario
    assert "fetch(" not in formulario and "llave}`" not in formulario and "?llave" not in formulario
    # De a un turno, confirmado y solo con el link del dueño: no hay un «avisar a todos».
    assert codigo.count("<AvisarElCambio") == 1
    assert '{llave && t.estado === "confirmada" && (\n        <AvisarElCambio' in codigo
    assert not re.search(r"avisar a todos|avisarles a todos|todos los turnos a la vez", codigo, re.I)


def test_la_sena_para_devolver_solo_se_marca_y_solo_con_el_link_del_dueno():
    codigo = _codigo(AGENDA)
    seccion = codigo[codigo.index("function SenasParaDevolver"):]
    seccion = seccion[:seccion.index("\n}\n")]
    # La agenda muestra el texto que arma la API y un botón para marcarla: no hay ningún pedido de plata desde acá.
    assert "{d.texto}" in seccion and "{d.por_que}" in seccion and "Ya la devolví" in seccion
    assert "La devolución la hacés vos, desde tu Mercado Pago; acá solo la marcás." in " ".join(seccion.split())
    assert "fetch(" not in seccion and "mercadopago" not in seccion.lower().replace("mercado pago", "")
    assert "`${rutaAgenda}/devoluciones/${encodeURIComponent(d.pago_id)}/hecha`" in codigo
    # Con la clave del panel (Aparecé) se ven, pero sin botón: marcarla es del dueño.
    assert re.search(r"alMarcar=\{\s*llave\s*\?", codigo)
    # Los campos son los de la API.
    campos = set(re.findall(r"(\w+): (?:string|number);", codigo[codigo.index("type Devolucion = {"):codigo.index(
        "function SenasParaDevolver")]))
    assert campos == set(reprogramar.Devolucion.model_fields)
