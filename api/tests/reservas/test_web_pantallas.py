"""Controles de las pantallas web del módulo (web/app/reservar y web/app/turnos) que corren con pytest.

- La pantalla de vuelta de Mercado Pago no lee de la dirección nada más que el número de reserva: así no puede
  confirmar por un «status=approved» que cualquiera escribe a mano. El recorrido en un navegador está en
  web/scripts/probar-reservas.mjs.
- Las respuestas de ejemplo que usa ese recorrido tienen exactamente los campos de los modelos de la API: si la API
  cambia, este test avisa que hay que cambiar el ejemplo (y seguramente la pantalla).
- Los avisos que la API escribe para agentes y la página no le muestra a la persona se reconocen por cómo empiezan:
  si la API cambia uno de esos textos, este test avisa que la lista de la web quedó vieja.
"""

import json
import re
from pathlib import Path

import pytest

from app.db import sesion
from app.reservas import catalogo, disponibilidad, pagina
from app.reservas import buscador
from app.reservas.catalogo import SIN_SENAS, ServiciosDelNegocio
from app.reservas.disponibilidad import AVISO_DEMO, HorariosLibres, consultar_horarios
from app.reservas.ficha import NOTA_DEL_TEXTO
from app.reservas.pagina import PaginaDelNegocio
from app.reservas.rutas import ReservaDeLaWeb

from . import ayudas as A
from .ayudas import AHORA, LUNES, VIERNES

WEB = Path(__file__).resolve().parents[3] / "web"
PANTALLAS = WEB / "app"
AGENDA = PANTALLAS / "reservar" / "agenda" / "page.tsx"
# «Mis horarios» (la turnera): se abre como la agenda, con el link del dueño o con la clave del panel.
HORARIOS = PANTALLAS / "reservar" / "agenda" / "horarios" / "page.tsx"
# «No atiendo» (las ausencias): se abre solo con el link del dueño; la clave del panel acá no entra.
AUSENCIAS = PANTALLAS / "reservar" / "agenda" / "ausencias" / "page.tsx"
# El paso de la dirección de onrender.com a la propia: manda la dirección entera a la nueva, sin decidir nada con ella. Tiene
# su propio test (test_la_mudanza_…) y por eso queda afuera de los que miran que las pantallas no la lean.
MUDANZA = PANTALLAS / "reservar" / "_lib" / "mudanza.tsx"
# El alta (día 8) vive en /admin/reservas/alta, afuera de las dos carpetas del módulo: la pidió ahí Valentino.
ALTA = sorted((PANTALLAS / "admin" / "reservas").rglob("*.ts*"))
MODULO = [*sorted((PANTALLAS / "reservar").rglob("*.ts*")), *sorted((PANTALLAS / "turnos").rglob("*.ts*"))]

pytestmark = pytest.mark.skipif(not (PANTALLAS / "turnos" / "page.tsx").exists(), reason="sin la carpeta web")


def _codigo(archivo: Path) -> str:
    """El archivo sin comentarios, para que una explicación no cuente como uso."""
    texto = archivo.read_text(encoding="utf-8")
    texto = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'])//.*$", r"\1", texto)


def test_las_pantallas_estan_dentro_del_modulo():
    assert {a.relative_to(PANTALLAS).parts[0] for a in MODULO} == {"reservar", "turnos"}
    assert (PANTALLAS / "reservar" / "page.tsx") in MODULO and (PANTALLAS / "turnos" / "page.tsx") in MODULO
    for archivo in MODULO:
        codigo = _codigo(archivo)
        # Regla 6: no usa el cliente ni los textos de la API de diagnósticos de Aparecé.
        assert "@/lib/" not in codigo, archivo
        assert "ADMIN_CLAVE" not in codigo, archivo
        # La clave del panel la mandan solo la agenda (día 7), que la pide para un negocio real y para actuar, y «Mis
        # horarios», que se abre igual (tiene su test más abajo).
        if archivo not in (AGENDA, HORARIOS):
            assert "x-clave" not in codigo.lower(), archivo


def test_la_agenda_manda_la_clave_solo_a_la_agenda_y_al_panel():
    codigo = _codigo(AGENDA)
    # Las únicas rutas que arma: la agenda del negocio, las del panel para marcar la asistencia o cancelar, y los links
    # a la página para compartir (de la web, sin clave ni llave), a «Mis horarios» y a «No atiendo» (con la llave
    # después de «#»).
    rutas = set(re.findall(r"`(/[a-z/]+)", codigo))
    assert rutas == {"/negocios/", "/admin/reservas/", "/reservar/compartir/", "/reservar/agenda/horarios/",
                     "/reservar/agenda/ausencias/"}, rutas
    assert "/reservar/agenda/horarios/?n=${encodeURIComponent(datos.negocio_id)}${llave ? `#k=${llave}` : \"\"}" in codigo
    # «No atiendo» es del dueño: el link lleva siempre su llave y se ofrece solo con ella (dentro de «para»).
    assert "const noAtiendo = `/reservar/agenda/ausencias/?n=${encodeURIComponent(datos.negocio_id)}#k=${llave}`;" in codigo
    assert codigo.count("{noAtiendo}") == 2 and "href={noAtiendo}" in codigo and "noAtiendo={noAtiendo}" in codigo
    assert "const para = llave && datos.con_clave ? datos.para_ocupar : null;" in codigo
    for uso in ("href={noAtiendo}", "noAtiendo={noAtiendo}"):  # los dos, adentro de un «{para && …»
        antes = codigo[:codigo.index(uso)]
        assert antes.rfind("{para && ") > antes.rfind("\n      )}\n"), uso
    assert codigo.count("`${API_RESERVAS}/api/reservas${ruta}`") == 1
    # «Hoy no llego» y lo que se elige para un turno que hay que mover salen por el mismo pedido, a la agenda de ese
    # negocio; elegir es del dueño: sin su link, la lista se ve y nada más.
    assert "`${rutaAgenda}/ausencias/hoy`" in codigo and "`${rutaAgenda}/reservas/${encodeURIComponent(t.reserva_id)}/ausencia`" in codigo
    assert "alElegir={llave ? resolver : undefined}" in codigo
    # Los paneles (ocupar, cerrar, «Hoy no llego») y la lista de los turnos que hay que mover no hablan con la API ni
    # ven la llave: los manda la página.
    for panel in ("ocupar.tsx", "hoy-no-llego.tsx", "ausencias/turnos.tsx"):
        paneles = _codigo(AGENDA.parent / panel)
        assert not [p for p in ("fetch(", "X-Agenda", "llave", "Storage", "location.") if p in paneles], panel
        assert "dangerouslySetInnerHTML" not in paneles and "<textarea" not in paneles, panel
    # La clave queda solo en la pestaña: nunca en localStorage ni en una cookie.
    assert "sessionStorage" in codigo and "localStorage" not in codigo and "document.cookie" not in codigo


def test_mis_horarios_manda_la_llave_o_la_clave_solo_a_la_turnera_de_ese_negocio():
    codigo = _codigo(HORARIOS)
    # Lo único que arma: las rutas de la agenda de ese negocio y, con la clave, la de aprobar su turnera.
    # Y el link para volver a la agenda, con la llave después de «#».
    assert set(re.findall(r"`(/[a-z/]+)", codigo)) == {"/negocios/", "/admin/negocios/", "/reservar/agenda/"}
    assert codigo.count("fetch(") == codigo.count("`${API_RESERVAS}/api/reservas${ruta}`") == 1
    # Nunca las dos en el mismo pedido, y con el link del dueño la clave no viaja.
    assert 'if (acceso.llave) encabezados["X-Agenda"] = acceso.llave;' in codigo
    assert 'else if (acceso.clave) encabezados["X-Clave"] = acceso.clave;' in codigo
    assert codigo.count("X-Agenda") == codigo.count("X-Clave") == 1
    # La llave sale solo de lo que va después de «#» y no se guarda; la clave, solo en la pestaña.
    assert "/^#k=([A-Za-z0-9_-]{43})$/.exec(window.location.hash)" in codigo
    assert "location.search" not in codigo and "location.href" not in codigo
    assert "localStorage" not in codigo and "document.cookie" not in codigo
    assert re.findall(r"sessionStorage\.setItem\(([^)]*)\)", codigo) == ["DE_LA_AGENDA, clave"]
    layout = _codigo(HORARIOS.parent / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout
    # Lo demás de la pantalla no habla con la API ni ve la llave: lo manda la página. Y nada de HTML sin limpiar.
    piezas = [HORARIOS.parent / "profesional.tsx", HORARIOS.parent / "ya-dados.tsx",
              PANTALLAS / "reservar" / "_lib" / "pasame.tsx", PANTALLAS / "reservar" / "_lib" / "semana.tsx",
              PANTALLAS / "reservar" / "_lib" / "csv-turnos.ts"]
    for pieza in piezas:
        texto = _codigo(pieza)
        assert not [p for p in ("fetch(", "X-Agenda", "X-Clave", "Storage", "location.") if p in texto], pieza.name
    for archivo in (HORARIOS, *piezas, *ALTA):
        assert "dangerouslySetInnerHTML" not in _codigo(archivo), archivo.name


def test_no_atiendo_manda_la_llave_solo_a_la_agenda_de_ese_negocio_y_no_tiene_campos_libres():
    codigo = _codigo(AUSENCIAS)
    # Lo único que arma: las rutas de la agenda de ese negocio y el link para volver a la agenda, con la llave después
    # de «#». Un solo pedido, siempre con la llave en X-Agenda; la clave del panel acá no existe.
    assert set(re.findall(r"`(/[a-z/]+)", codigo)) == {"/negocios/", "/reservar/agenda/"}
    assert codigo.count("fetch(") == codigo.count("`${API_RESERVAS}/api/reservas${ruta}`") == 1
    assert 'const encabezados: Record<string, string> = { "X-Agenda": llave };' in codigo
    assert codigo.count("X-Agenda") == 1 and "clave" not in codigo.lower()
    # Sin la llave no se pide nada: ni la lista.
    assert "if (!FORMA_ID.test(negocioId) || !llave) return;" in codigo
    # La llave sale solo de lo que va después de «#» y no se guarda en ningún lado.
    assert "/^#k=([A-Za-z0-9_-]{43})$/.exec(window.location.hash)" in codigo and codigo.count("window.location") == 1
    assert not [p for p in ("location.search", "location.href", "Storage", "document.cookie") if p in codigo]
    layout = _codigo(AUSENCIAS.parent / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout
    # Lo demás de la pantalla no habla con la API ni ve la llave: lo manda la página.
    piezas = [AUSENCIAS.parent / nombre for nombre in ("formulario.tsx", "lista.tsx", "turnos.tsx")]
    assert sorted(AUSENCIAS.parent.glob("*.ts*")) == sorted([AUSENCIAS, AUSENCIAS.parent / "layout.tsx", *piezas])
    for pieza in piezas:
        texto = _codigo(pieza)
        assert not [p for p in ("fetch(", "X-Agenda", "X-Clave", "llave", "Storage", "location.") if p in texto], pieza.name
    # Regla 3: ningún campo para escribir (ni un motivo, ni una nota). Solo fechas y horas; lo demás se elige.
    for archivo in (AUSENCIAS, *piezas, AGENDA.parent / "hoy-no-llego.tsx"):
        texto = _codigo(archivo)
        assert "dangerouslySetInnerHTML" not in texto and "<textarea" not in texto and "<select" not in texto, archivo.name
        assert set(re.findall(r'<input\s+type="(\w+)"', texto)) <= {"date", "time"}, archivo.name
        assert texto.count("<input") == len(re.findall(r'<input\s+type="(?:date|time)"', texto)), archivo.name
    # El resumen es el de la API, y antes de guardar se pide la vista: «Guardar» no existe sin ella.
    formulario = _codigo(AUSENCIAS.parent / "formulario.tsx")
    assert "{vista.resumen}" in formulario and "{a.resumen}" in _codigo(AUSENCIAS.parent / "lista.tsx")
    assert formulario.index("{vista ? (") < formulario.index('"Guardar"') < formulario.index("<form")
    assert "if (!vista) return;" in formulario


def test_el_rotulo_de_una_ausencia_lo_ve_solo_el_dueno():
    """El rótulo («Vacaciones», «Trámite»…) es de una lista fija que manda la API y se ve solo en «No atiendo», con el
    link del dueño: la web no lo escribe en ningún lado ni lo muestra en una pantalla pública."""
    from app.reservas.ausencias import ROTULOS

    del_dueno = PANTALLAS / "reservar" / "agenda"
    for archivo in MODULO:
        codigo = _codigo(archivo)
        if del_dueno not in archivo.parents:
            assert "rotulo" not in codigo.lower() and "rótulo" not in codigo.lower(), archivo
        # Ni los códigos ni los nombres de la lista están escritos en la web: llegan con la respuesta, solo al dueño.
        for nombre in (n for n in ROTULOS.values() if n != "Vacaciones"):
            assert nombre not in codigo, (archivo, nombre)
        assert not re.search(r"""["'`](?:%s)["'`]""" % "|".join(ROTULOS), codigo), archivo
    # En la agenda, que se puede abrir sin la llave (el demo) o con la clave del panel, no hay rótulo de ausencias: el
    # único que muestra es el de un horario ocupado (por dónde se dio), que es otra lista.
    for archivo in (AGENDA, AGENDA.parent / "hoy-no-llego.tsx", AUSENCIAS.parent / "turnos.tsx"):
        assert "rotulos" not in _codigo(archivo), archivo.name
    assert "a.rotulo" in _codigo(AUSENCIAS.parent / "lista.tsx")


def test_del_csv_de_turnos_ya_dados_salen_solo_cuatro_datos():
    """El lector corre en el navegador y de cada fila deja solo el día, la hora, la duración y el profesional: lo demás
    (el nombre, el teléfono, el motivo) no sale de ahí. El recorrido con un archivo de verdad está en
    web/scripts/probar-reservas.mjs y en web/scripts/probar-csv.mjs."""
    lector = _codigo(PANTALLAS / "reservar" / "_lib" / "csv-turnos.ts")
    assert "export type TurnoParaCargar = { dia: string; hora: string; duracion_minutos: number; recurso_id: string };" \
        in lector
    assert not [p for p in ("fetch(", "XMLHttpRequest", "sendBeacon", "Storage", "console.", "import ") if p in lector]
    # Lo que la pantalla manda es lo que devolvió el lector, tal cual.
    ya_dados = _codigo(HORARIOS.parent / "ya-dados.tsx")
    assert "leerCsv" in ya_dados and "TurnoParaCargar" in ya_dados


def test_el_alta_guarda_la_clave_solo_en_la_pestana_y_la_manda_solo_al_panel_de_reservas():
    assert (PANTALLAS / "admin" / "reservas" / "alta" / "page.tsx") in ALTA
    for archivo in ALTA:
        codigo = _codigo(archivo)
        if archivo.name == "primeros-pasos.tsx":  # guarda qué pasos se marcaron: tiene su propio test
            continue
        for prohibido in ("localStorage", "document.cookie", "@/lib/", "ADMIN_CLAVE", "location.search",
                          "location.href", "location.hash", "useSearchParams"):
            assert prohibido not in codigo, (archivo.name, prohibido)
        # Un solo lugar manda la clave, y siempre a /api/reservas/admin.
        cliente = archivo.name == "panel.ts"
        assert codigo.count("X-Clave") == codigo.count("fetch(") == (1 if cliente else 0), archivo
        if cliente:
            assert "`${API_RESERVAS}/api/reservas/admin${ruta}`" in codigo and "sessionStorage" in codigo
    # Afuera del layout del panel de diagnósticos, que guarda su clave en localStorage.
    assert not (PANTALLAS / "admin" / "layout.tsx").exists()
    layout = _codigo(PANTALLAS / "admin" / "reservas" / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout


def test_los_primeros_pasos_guardan_solo_lo_marcado_y_solo_en_el_navegador():
    [pasos] = [_codigo(a) for a in ALTA if a.name == "primeros-pasos.tsx"]
    assert not [p for p in ("fetch(", "pedir", "sessionStorage", "document.cookie", "clave", "llave", "ficha",
                            "window.location") if p in pasos]
    # Lo único que se guarda es la lista de pasos marcados, con el id del negocio.
    assert pasos.count("localStorage.setItem(") == 1
    assert "localStorage.setItem(donde(negocioId), JSON.stringify(nuevos))" in pasos
    listo = _codigo(PANTALLAS / "admin" / "reservas" / "alta" / "listo.tsx")
    assert "<PrimerosPasos negocioId={id} mpConectado={ficha.mp_conectado} />" in listo


def test_los_rubros_y_las_vias_de_la_web_son_los_de_la_api():
    from app.reservas import metricas

    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    rubros = re.search(r"RUBROS[^=]*=\s*\{(.*?)\}", api, flags=re.S).group(1)
    assert set(re.findall(r"(\w+):", rubros)) == set(catalogo.RUBROS)
    vias = re.search(r"VIAS\s*=\s*\[(.*?)\]", api, flags=re.S).group(1)
    assert tuple(re.findall(r'"(\w+)"', vias)) == metricas.VIAS


# Día 6: /reservar también lee «via» (de qué link llegó, de una lista fija: viaDeLaDireccion), solo para contar.
# Mejora 3: /reservar/espera/ lee «e», el número de la espera de la que se sale (la llave va después de «#»).
# Mejora 2 (buscador entre negocios): /reservar lee además «s», «h» y «d», el servicio, el horario y el día elegidos en
# /reservar/buscar. Son ids y una fecha, se leen con una forma fija y nunca llevan lo que escribió la persona.
# Reprogramar: /turnos/cambiar/ (el link que manda el negocio) lee además «n», el negocio. La llave va después de «#» y
# tiene su propio test en test_web_cambiar.py.
@pytest.mark.parametrize(("pantalla", "permitidos"), [("turnos", {"r", "n"}),
                                                      ("reservar", {"n", "via", "e", "s", "h", "d"})])
def test_de_la_direccion_solo_se_lee_el_numero(pantalla, permitidos):
    for archivo in sorted(set((PANTALLAS / pantalla).rglob("*.ts*")) - {MUDANZA}):
        codigo = _codigo(archivo)
        leidos = set(re.findall(r"""\.get\(\s*["'`]([^"'`]*)["'`]\s*\)""", codigo))
        assert leidos <= permitidos, (archivo, leidos)


def test_la_mudanza_solo_pasa_la_direccion_a_la_nueva_y_de_ella_lee_solo_el_numero():
    """Lo que agrega Mercado Pago (status=approved…) viaja como llegó, y lo ignora la pantalla de la dirección nueva."""
    codigo = MUDANZA.read_text(encoding="utf-8")
    assert set(re.findall(r"""\.get\(\s*["'`]([^"'`]*)["'`]\s*\)""", codigo)) == {"r"}
    # Va solo a la dirección que quedó fija al compilar, y solo desde onrender.com.
    assert re.findall(r"l\.replace\((.*)\);", codigo) == ["a+l.pathname+l.search+h"] and "location.href" not in codigo
    assert "onrender" in codigo and "fetch(" not in codigo and "setItem" not in codigo
    for prohibido in ("status", "collection", "payment", "approved", "preference_id"):
        assert prohibido not in codigo, prohibido


@pytest.mark.parametrize("archivo", [a for a in MODULO if a != MUDANZA], ids=lambda a: str(a.relative_to(PANTALLAS)))
def test_no_mira_lo_que_agrega_mercado_pago(archivo):
    codigo = _codigo(archivo)
    for prohibido in ("location.search", "location.href", "document.URL", "document.referrer", "URLSearchParams",
                      ".entries()", "searchParams.toString", "searchParams.forEach",
                      "collection_status", "collection_id", "payment_id", "payment_type", "preference_id",
                      "merchant_order_id", "external_reference", "approved"):
        assert prohibido not in codigo, (archivo.name, prohibido)
    # useSearchParams solo en las páginas que leen la dirección, una vez cada una. La de privacidad es fija: no lee nada.
    usos = codigo.count("useSearchParams()")
    lee_la_direccion = archivo.name == "page.tsx" and archivo.parent.name != "privacidad"
    assert usos == (1 if lee_la_direccion else 0), archivo


def test_el_fragmento_solo_se_lee_con_una_forma_fija():
    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    assert "/^#r=([A-Za-z0-9_-]{1,32})&c=([A-Za-z0-9_-]{32})$/" in api
    turnos = _codigo(PANTALLAS / "turnos" / "page.tsx")
    assert turnos.count("window.location.hash") == 1 and "leerFragmento(window.location.hash)" in turnos
    # Después de leer, la barra queda solo con el número: sin código y sin lo que agregó Mercado Pago.
    assert 'window.history.replaceState(window.history.state, "", `/turnos/?r=${id}`)' in turnos


def test_la_baja_del_resumen_no_guarda_la_llave_y_pide_un_toque():
    pagina = _codigo(PANTALLAS / "reservar" / "resumen" / "page.tsx")
    assert pagina.count("window.location.hash") == 1 and "/^#k=([A-Za-z0-9_-]{32})$/" in pagina
    assert not [p for p in ("Storage", "document.cookie", "fetch(", "location.href") if p in pagina]
    # Abrir el link no da de baja a nadie (los antivirus de correo los abren solos): solo el botón.
    assert pagina.count("apiReservas.resumenPorMail(") == 1 and pagina.count("onClick={() => void cambiar(") == 1
    assert "cambiar(" not in pagina.split("useEffect(")[1].split(";")[0]
    layout = _codigo(PANTALLAS / "reservar" / "resumen" / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout


def test_el_link_de_la_oferta_se_lee_con_una_forma_fija_y_el_codigo_no_queda_en_la_barra():
    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    assert "/^#o=([A-Za-z0-9_-]{1,32})&c=([A-Za-z0-9_-]{32})$/" in api
    reservar = _codigo(PANTALLAS / "reservar" / "page.tsx")
    assert reservar.count("window.location.hash") == 1 and "leerOferta(window.location.hash)" in reservar
    # Después de leer, el código queda solo en la pestaña y la barra con el número de la oferta.
    assert 'window.history.replaceState(window.history.state, "", `/reservar/?n=${negocioId}#o=${leida.reserva}`)' in reservar
    oferta = _codigo(PANTALLAS / "reservar" / "oferta.tsx")
    assert "window.location" not in oferta and "localStorage" not in oferta and "fetch(" not in oferta


def test_la_oferta_muestra_la_politica_antes_de_tomarla_y_no_confirma_nada():
    """Igual que antes de pagar: la política que quedó en la oferta va adentro del formulario, arriba del botón. La
    pantalla solo llama a la API: tomar la oferta no es confirmar, y lo que dice el estado lo dice la API."""
    oferta = _codigo(PANTALLAS / "reservar" / "oferta.tsx")
    formulario = oferta.split("<form ")[1].split("</form>")[0]
    assert formulario.index("d.politica.texto") < formulario.index('type="submit"')
    assert "dangerouslySetInnerHTML" not in oferta and "<textarea" not in oferta
    assert oferta.count("apiReservas.tomarOferta(") == 1
    # Abrir el link del mail no toma el turno (los antivirus de correo los abren solos): solo el botón.
    for efecto in oferta.split("useEffect(")[1:]:
        assert "tomarOferta(" not in efecto.split("\n  }, [")[0] and "cancelar(" not in efecto.split("\n  }, [")[0]


def test_anotarse_en_la_lista_de_espera_no_tiene_campos_libres_ni_guarda_los_datos():
    avisame = _codigo(PANTALLAS / "reservar" / "avisame.tsx")
    assert "<textarea" not in avisame and "dangerouslySetInnerHTML" not in avisame
    assert not [p for p in ("Storage", "document.cookie", "fetch(", "window.location") if p in avisame]
    assert avisame.count("apiReservas.anotarEspera(") == 1
    # Dice que falta confirmar y no muestra nada de una espera que ya estaba (ni el link para salir: va por mail).
    assert "Te mandamos un mail para confirmar" in avisame and "Hasta que no confirmes, no estás en la lista" in avisame
    assert not [p for p in ("link_baja", "ya_estaba", "espera_id") if p in avisame]


def test_los_links_de_la_lista_de_espera_no_guardan_nada_y_piden_un_toque():
    pagina = _codigo(PANTALLAS / "reservar" / "espera" / "page.tsx")
    assert pagina.count("window.location.hash") == 1 and "/^#([ck])=([A-Za-z0-9_-]{32})$/" in pagina
    assert not [p for p in ("Storage", "document.cookie", "fetch(", "location.href") if p in pagina]
    assert pagina.count("apiReservas.salirDeLaEspera(") == 1 and pagina.count("onClick={() => void salir()}") == 1
    assert pagina.count("apiReservas.confirmarEspera(") == 1
    assert pagina.count("onClick={() => void confirmar()}") == 1
    # Abrir el link no hace nada solo: el único efecto lee lo que va después de «#».
    [efecto] = pagina.split("useEffect(")[1:]
    efecto = efecto.split("\n  }, [")[0]
    assert "salir(" not in efecto and "confirmar" not in efecto and "apiReservas" not in efecto
    layout = _codigo(PANTALLAS / "reservar" / "espera" / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout


def test_las_respuestas_de_ejemplo_son_las_de_la_api():
    ejemplo = json.loads((WEB / "scripts" / "reservas-ejemplo.json").read_text(encoding="utf-8"))
    for clave, modelo in [("servicios", ServiciosDelNegocio), ("servicios_demo", ServiciosDelNegocio),
                          ("servicios_sin_senas", ServiciosDelNegocio), ("horarios", HorariosLibres),
                          ("reserva", ReservaDeLaWeb), ("pagina", PaginaDelNegocio),
                          ("pagina_demo", PaginaDelNegocio), ("buscar", buscador.TurnosEncontrados),
                          ("buscar_sin_resultados", buscador.TurnosEncontrados),
                          ("buscar_filtros", buscador.FiltrosDelBuscador)]:
        # Ida y vuelta por el modelo: ni un campo de más ni uno de menos, y con los mismos valores.
        assert modelo.model_validate(ejemplo[clave]).model_dump(mode="json") == ejemplo[clave], clave
    # El buscador de ejemplo: las listas son las de la API, el orden se explica con su texto y la primera opción es el
    # negocio de ejemplo con horarios de su lista (el link a /reservar lleva uno de esos, tal cual).
    assert ejemplo["buscar_filtros"] == buscador.filtros().model_dump(mode="json")
    assert ejemplo["buscar"]["orden"] == ejemplo["buscar_sin_resultados"]["orden"] == buscador.ORDEN
    primera = ejemplo["buscar"]["opciones"][0]
    assert (primera["negocio_id"], primera["servicio"]["id"]) == (ejemplo["servicios"]["negocio"]["id"],
                                                                 ejemplo["horarios"]["servicio"]["id"])
    assert all(h in ejemplo["horarios"]["horarios"] for h in primera["horarios"]) and len(primera["horarios"]) == 3
    assert AVISO_DEMO in ejemplo["buscar_sin_resultados"]["avisos"]
    # El aviso para agentes del ejemplo es, letra por letra, el que manda la API.
    assert ejemplo["servicios_sin_senas"]["avisos"] == [SIN_SENAS]
    assert ejemplo["servicios_demo"]["avisos"] == [AVISO_DEMO]
    # La página de ejemplo es la del mismo negocio, con la misma política, y lo que va en el <head> es lo que arma el
    # código con esa ficha: el título, la descripción y los datos estructurados no se escriben a mano.
    for clave, servicios in (("pagina", "servicios"), ("pagina_demo", "servicios_demo")):
        de_ejemplo = PaginaDelNegocio.model_validate(ejemplo[clave])
        assert ejemplo[clave]["ficha"]["negocio"] == ejemplo[servicios]["negocio"]
        assert ejemplo[clave]["ficha"]["politica"] == ejemplo[servicios]["politica"]
        assert de_ejemplo.titulo == pagina.titulo(de_ejemplo.ficha)
        assert de_ejemplo.descripcion == pagina.descripcion(de_ejemplo.ficha)
    real = PaginaDelNegocio.model_validate(ejemplo["pagina"])
    url = real.json_ld["@graph"][0]["url"]
    assert pagina.validar_url(url, real.ficha.negocio.id) == url
    assert real.indexable and real.json_ld == pagina.datos_estructurados(real.ficha, url)
    # Lo simulado se dice: el demo no se indexa ni lleva datos estructurados.
    assert ejemplo["pagina_demo"]["indexable"] is False and ejemplo["pagina_demo"]["json_ld"] is None
    assert ejemplo["pagina_demo"]["ficha"]["texto_del_negocio"]["nota"] == NOTA_DEL_TEXTO


def test_las_respuestas_de_ejemplo_de_no_atiendo_son_las_de_la_api():
    """Lo que contesta la API de mentira de «No atiendo» y «Hoy no llego» en web/scripts/probar-reservas.mjs sale de acá
    (el script le corre las fechas): los mismos campos que los modelos, los rótulos de la lista fija y los resúmenes
    que arma el código, letra por letra."""
    from datetime import date

    from app.reservas import ausencias

    ejemplo = json.loads((WEB / "scripts" / "reservas-ejemplo.json").read_text(encoding="utf-8"))
    for clave, modelo in [("ausencias", ausencias.Ausencias), ("ausencia_vista", ausencias.VistaPrevia),
                          ("hoy_no_llego", ausencias.HoyNoLlego)]:
        assert modelo.model_validate(ejemplo[clave]).model_dump(mode="json") == ejemplo[clave], clave
    todo, de_hoy = ejemplo["ausencias"], ejemplo["hoy_no_llego"]
    assert {r["id"]: r["nombre"] for r in todo["rotulos"]} == ausencias.ROTULOS
    hoy = date.fromisoformat(todo["hoy"])
    for a in (*todo["ausencias"], de_hoy["ausencia"]):
        assert a["resumen"] == ausencias.resumir(
            a["profesional"], date.fromisoformat(a["desde"]), date.fromisoformat(a["hasta"]), a["hora_desde"],
            a["hora_hasta"], a["repite_cada_dias"], a["repite_hasta"] and date.fromisoformat(a["repite_hasta"]), hoy), a
        assert a["rotulo"] is None or a["rotulo"] in ausencias.ROTULOS
        assert a["se_puede_acortar"] == bool(a["repite_cada_dias"] or (a["hora_desde"] is None and a["desde"] != a["hasta"]))
    assert ejemplo["ausencia_vista"]["resumen"] == todo["ausencias"][0]["resumen"]
    # De la persona, solo la inicial; y los pendientes son los que nadie dijo que se atienden igual.
    turnos = [*ejemplo["ausencia_vista"]["turnos"], *todo["pendientes"], *de_hoy["pendientes"], *de_hoy["turnos_de_hoy"]]
    assert all(re.fullmatch(r"[A-ZÁÉÍÓÚÑ]\.", t["inicial"]) for t in turnos)
    assert all(t["eleccion"] == "mover" for t in (*todo["pendientes"], *de_hoy["pendientes"]))
    # A quién se le puede pasar un turno es otro profesional del negocio, nunca el mismo.
    nombres = {p["recurso_id"]: p["nombre"] for p in todo["profesionales"]}
    for t in turnos:
        assert all(nombres.get(o["recurso_id"]) == o["nombre"] != t["profesional"] for o in t["otros"]), t


def test_el_buscador_no_reserva_no_guarda_nada_y_lo_que_se_escribe_no_va_en_la_direccion():
    """Mejora 2. /reservar/buscar muestra lo que devuelve la API y lleva a /reservar del negocio: no retiene, no reserva
    y no deja en ningún lado lo que escribió la persona ni su ubicación."""
    pagina = _codigo(PANTALLAS / "reservar" / "buscar" / "page.tsx")
    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    # Busca por POST, con los filtros en el cuerpo; de la dirección lee solo «via».
    assert pagina.count("apiReservas.buscar(") == 1 and 'pedir<TurnosEncontrados>("/buscar", { ...filtros, via })' in api
    assert set(re.findall(r"""\.get\(\s*["'`]([^"'`]*)["'`]\s*\)""", pagina)) == {"via"}
    assert not [p for p in ("Storage", "document.cookie", "fetch(", "window.location", "history.", "router.") if p in pagina]
    assert "<textarea" not in pagina and "dangerouslySetInnerHTML" not in pagina
    # No reserva ni anota nada por su cuenta: los horarios son links a /reservar, y la lista de espera es la de siempre.
    assert not [p for p in ("apiReservas.reservar(", "apiReservas.anotarEspera(", "apiReservas.horarios(") if p in pagina]
    assert pagina.count("<AvisameSiSeLibera") == 1 and "dias={{ desde: r.desde, hasta: r.hasta }}" in pagina
    # El link lleva solo ids y la fecha del horario, y /reservar los lee con una forma fija.
    enlace = api.split("export function linkParaReservar(")[1].split("\n}\n")[0]
    assert "h=${enc(horario.horario_id)}" in enlace and "d=${fechaDe(horario.inicio)}" in enlace
    assert "que" not in re.findall(r"(\w+)=\$", enlace) and re.findall(r"(\w+)=\$", enlace) == ["n", "s", "h", "d", "via"]
    reservar = _codigo(PANTALLAS / "reservar" / "page.tsx")
    for forma in ("FORMA_ID.test(servicioPedido)", "FORMA_HORARIO.test(horarioPedido)", "FORMA_FECHA.test(diaPedido)"):
        assert forma in reservar, forma
    # El horario elegido se busca, tal cual, entre los que devuelve la API ahora: nunca se reserva con el de la dirección.
    assert reservar.count("h.horario_id === horarioId") == 2 and "horario_id: horarioPedido" not in reservar
    # Cada resultado dice por qué va en ese lugar, lo simulado se dice y el campo libre avisa que no se guarda.
    assert "{o.por_que}" in pagina and "{r.orden}" in pagina and "Demostración" in pagina
    assert "lo que escribís acá no se guarda" in pagina and "no se guarda." in pagina.split("tu ubicación")[1][:200]
    # La ubicación sale redondeada del teléfono (unos 100 metros) y queda solo en la memoria de la página.
    assert pagina.count("Math.round(p.coords.latitude * 1000) / 1000") == 1
    layout = _codigo(PANTALLAS / "reservar" / "buscar" / "layout.tsx")
    assert "index: false" in layout and 'referrer: "no-referrer"' in layout


def test_la_pagina_muestra_la_politica_antes_de_pagar_y_manda_su_version():
    """Lo que promete la marca «politica-antes-de-pagar» del layout, que lee scripts/chequeo_render.py: la política va en
    el paso de los datos, adentro del formulario que se manda, y la reserva lleva la versión que se mostró."""
    layout = _codigo(PANTALLAS / "reservar" / "layout.tsx")
    assert '"politica-antes-de-pagar": "si"' in layout and "index: false" in layout
    reservar = _codigo(PANTALLAS / "reservar" / "page.tsx")
    formulario = reservar.split('<form id="datos-del-turno"')[1].split("</form>")[0]
    assert "<Politica politica={ficha.politica}" in formulario
    assert "politica_version: ficha.politica.version" in reservar
    # Las frases de la política y las preguntas del negocio van como texto: nada de HTML armado a mano con ellas.
    assert reservar.count("dangerouslySetInnerHTML") == 1 and "__html: jsonLd(pagina.json_ld)" in reservar
    # Los datos estructurados ya no se arman en la web: son los de la API, que no los manda para un demo ni de prueba.
    assert "schema.org" not in reservar and "@type" not in _codigo(PANTALLAS / "reservar" / "_lib" / "jsonld.ts")
    turnos = _codigo(PANTALLAS / "turnos" / "page.tsx")
    assert "d.politica.texto" in turnos and "dangerouslySetInnerHTML" not in turnos


def test_la_web_reconoce_los_avisos_que_la_api_escribe_para_agentes(base, monkeypatch):
    """La página no le muestra a la persona los avisos para agentes («…se_puede_reservar = false… No los ofrezcas…»,
    «Hay más horarios: pedilos de nuevo con desde = …»). Los reconoce por cómo empiezan, con AVISOS_PARA_AGENTES de
    _lib/api.ts: acá se compara esa lista con lo que la API manda de verdad, en los dos sentidos."""
    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    lista = re.search(r"AVISOS_PARA_AGENTES\s*=\s*\[(.*?)\]", api, flags=re.S)
    assert lista, "falta AVISOS_PARA_AGENTES en web/app/reservar/_lib/api.ts"
    comienzos = re.findall(r'"([^"]+)"', lista.group(1))

    # Un negocio real con un servicio con seña y sin Mercado Pago, y más horarios de los que entran en una respuesta.
    monkeypatch.setattr(disponibilidad, "TOPE_HORARIOS", 10)
    monkeypatch.setattr(disponibilidad, "TOPE_SIN_HASTA", 10)  # el corte es el mismo con o sin «hasta»
    with sesion() as s:
        neg = A.negocio(s)
        A.recurso(s, neg, "Dra. Ana", horario=((range(7), "9:00", "11:00"),))
        sv = A.servicio(s, neg, sena=5000)
        s.commit()
        negocio_id, servicio_id = neg.id, sv.id
    de_agentes = [*catalogo.ver_servicios(negocio_id).avisos,
                  *consultar_horarios(negocio_id, servicio_id, LUNES, VIERNES, ahora=AHORA).avisos]
    assert len(de_agentes) == 2 and de_agentes[0] == SIN_SENAS and de_agentes[1].startswith("Hay más horarios")

    for aviso in de_agentes:
        assert any(aviso.startswith(c) for c in comienzos), f"la web le mostraría a la persona: {aviso}"
    for comienzo in comienzos:
        assert any(a.startswith(comienzo) for a in de_agentes), f"la API ya no manda un aviso que empiece así: {comienzo}"
    # Y no se lleva puesto el que sí es para la persona.
    assert not any(AVISO_DEMO.startswith(c) for c in comienzos)


def test_la_web_reconoce_que_la_agenda_del_negocio_no_contesto():
    """Con una agenda externa caída la lista llega vacía: la página no puede decir «no quedan horarios» ni ofrecer la
    lista de espera. La reconoce por cómo empieza el aviso; los dos avisos de las agendas son para la persona."""
    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    comienzo = re.search(r'AGENDA_CAIDA\s*=\s*"([^"]+)"', api).group(1)
    assert disponibilidad.AVISO_AGENDA_CAIDA.startswith(comienzo)
    de_agentes = re.findall(r'"([^"]+)"', re.search(r"AVISOS_PARA_AGENTES\s*=\s*\[(.*?)\]", api, flags=re.S).group(1))
    for aviso in (disponibilidad.AVISO_AGENDA_CAIDA, disponibilidad.AVISO_SUJETO):
        assert not any(aviso.startswith(c) for c in de_agentes)
    assert not disponibilidad.AVISO_SUJETO.startswith(comienzo)


def test_la_web_reconoce_que_el_horario_se_acaba_de_ocupar():
    """La API le habla a un asistente («pedí los horarios de nuevo»); la página lo dice a su modo, al lado del botón."""
    from app.reservas import reservas

    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    comienzo = re.search(r'HORARIO_OCUPADO\s*=\s*"([^"]+)"', api).group(1)
    assert reservas._NO_LIBRE.startswith(comienzo)


def test_la_web_reconoce_que_el_horario_ya_paso_y_ofrece_elegir_otro():
    """Con la página abierta un rato, el horario elegido puede haber pasado o quedado muy cerca. La API contesta 409 con
    un texto para asistentes; la página lo reconoce por el comienzo, lo dice a su modo y muestra «Elegir otro horario»."""
    import inspect

    from app.reservas import reservas
    from app.reservas.disponibilidad import HorarioPasado

    api = _codigo(PANTALLAS / "reservar" / "_lib" / "api.ts")
    comienzos = re.findall(r'"([^"]+)"', re.search(r"HORARIO_PASADO\s*=\s*\[([^\]]+)\]", api).group(1))
    fuente = inspect.getsource(reservas)
    textos = re.findall(r'HorarioPasado\(f?"([^"]+)"', fuente)
    assert len(textos) == 3 == len(comienzos)
    assert all(any(texto.startswith(c) for c in comienzos) for texto in textos)
    assert issubclass(HorarioPasado, reservas.DatoInvalido)  # por MCP sigue siendo el mismo error con su texto
    pagina = _codigo(PANTALLAS / "reservar" / "page.tsx")
    assert "horarioYaPaso(err.message) ? YA_PASO : err.message" in pagina
    assert 'YA_PASO = "Ese horario ya pasó o quedó muy cerca. Elegí otro: tus datos quedan escritos."' in pagina
    assert "if (err.estado === 409 || err.estado === 404) {" in pagina  # con 409 aparece «Elegir otro horario»…
    # …y es el único botón: «Reservar» ese horario ya no sirve.
    assert "otroHorario && (fallaReserva === RECIEN_OCUPADO || fallaReserva === YA_PASO)" in pagina


def test_la_web_reconoce_la_sena_simulada_por_el_texto_de_la_api():
    """«Seña simulada» sale solo cuando la API dice que en el demo no se cobra (reservas.SENA_SIMULADA), no por que falte
    link_pago: un demo con Mercado Pago conectado y el link vencido también manda link_pago null (revisión del PR 7)."""
    from app.reservas import reservas

    turnos = _codigo(PANTALLAS / "turnos" / "page.tsx")
    assert f'"{reservas.SENA_SIMULADA}"' in turnos

