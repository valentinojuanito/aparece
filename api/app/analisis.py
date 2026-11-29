"""Lectura de cada respuesta: qué negocios nombra, en qué orden, si aparece el local y qué fuentes cita."""

import json
import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import urlparse

import anthropic

from .config import Config

# Palabras que no alcanzan para identificar a un negocio.
GENERICAS = {
    "restaurante", "resto", "restaurant", "bar", "cafe", "cafeteria", "pizzeria", "pizza", "parrilla",
    "heladeria", "panaderia", "cerveceria", "bodegon", "cantina", "trattoria", "bistro", "sushi", "grill",
    "burger", "hamburgueseria", "empanadas", "local", "tienda", "boutique", "store", "shop", "showroom",
    "hotel", "hosteria", "posada", "hostel", "cabanas", "apart", "spa", "estudio", "juridico", "abogados",
    "asociados", "odontologia", "odontologica", "odontologico", "odontologicas", "odontologicos", "odontologo",
    "odontologa", "dental", "dentista", "consultorio", "consultorios", "clinica", "centro", "estetica", "esteticas",
    "medicina", "dra", "dr", "studio", "belleza", "beauty", "aesthetic",
    "la", "el", "los", "las", "de", "del", "en", "y", "e", "and",
}

ENCABEZADOS = {
    "opciones", "recomendaciones", "resumen", "consejo", "consejos", "tip", "tips", "nota", "importante",
    "fuentes", "zona", "precio", "precios", "horario", "horarios", "direccion", "ubicacion",
}


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9ñ ]+", " ", texto.lower())
    return re.sub(r"\s+", " ", texto).strip()


def _significativas(texto: str) -> list[str]:
    return [t for t in normalizar(texto).split() if t not in GENERICAS and len(t) > 1]


# ---------- Extracción de negocios ----------

_PATRONES = [
    re.compile(r"^\s*(?:\d+[.)]|[-*•])\s*\*\*(.+?)\*\*"),  # 1. **Nombre**  /  - **Nombre**
    re.compile(r"^\s*\*\*(.+?)\*\*"),  # **Nombre**: ...
    re.compile(r"^\s*(?:\d+[.)]|[-*•])\s*([^:–—\-(]{2,60}?)\s*(?:[:–—]|\s-\s|\()"),  # 1. Nombre: ... / 1. Nombre – ...
    re.compile(r"^#{2,4}\s*(?:\d+[.)]\s*)?(.+)$"),  # ### 1. Nombre
]


def _limpiar_nombre(nombre: str) -> str:
    nombre = re.sub(r"\[(.+?)\]\(.+?\)", r"\1", nombre)  # [texto](url)
    nombre = nombre.strip(" *_`:;,.–—-")
    nombre = re.sub(r"\s*\(.*?\)\s*$", "", nombre)
    return nombre.strip()


def extraer_heuristico(texto: str) -> list[str]:
    """Saca nombres de negocios de listas numeradas, viñetas y negritas, en orden."""
    nombres: list[str] = []
    for linea in texto.splitlines():
        for patron in _PATRONES:
            m = patron.match(linea)
            if m:
                nombre = _limpiar_nombre(m.group(1))
                clave = normalizar(nombre)
                if 2 <= len(nombre) <= 60 and clave and clave not in ENCABEZADOS and not clave.startswith("http"):
                    if clave not in {normalizar(n) for n in nombres}:
                        nombres.append(nombre)
                break
    return nombres


_ESQUEMA_NEGOCIOS = {
    "type": "object",
    "properties": {
        "negocios": {
            "type": "array",
            "items": {"type": "object", "properties": {"nombre": {"type": "string"}}, "required": ["nombre"],
                      "additionalProperties": False},
        }
    },
    "required": ["negocios"],
    "additionalProperties": False,
}


async def extraer_con_ia(texto: str, cfg: Config) -> list[str]:
    """Pide a Claude la lista de negocios recomendados, en el orden en que aparecen."""
    cliente = anthropic.AsyncAnthropic(api_key=cfg.anthropic_api_key)
    r = await cliente.messages.create(
        model=cfg.claude_modelo_extraccion,
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": (
                "Esta es la respuesta de un asistente de IA a alguien que busca un lugar.\n\n<respuesta>\n"
                f"{texto}\n</respuesta>\n\n"
                "Listá los negocios (locales, restaurantes, tiendas, hoteles o estudios) que recomienda o nombra, "
                "en el orden en que aparecen. No incluyas sitios web, apps, guías, barrios ni categorías."
            ),
        }],
        extra_body={"output_config": {"format": {"type": "json_schema", "schema": _ESQUEMA_NEGOCIOS}}},
    )
    datos = json.loads("".join(b.text for b in r.content if b.type == "text"))
    return [n["nombre"].strip() for n in datos.get("negocios", []) if n.get("nombre", "").strip()]


async def extraer_negocios(texto: str, cfg: Config) -> list[str]:
    if not texto:
        return []
    if cfg.ia_disponible:
        try:
            return await extraer_con_ia(texto, cfg)
        except Exception:  # si falla la IA, se usa el método simple
            pass
    return extraer_heuristico(texto)


# ---------- Búsqueda del local ----------

def es_el_mismo(local: str, candidato: str, zona: str = "") -> bool:
    a, b = normalizar(local), normalizar(candidato)
    if not a or not b:
        return False
    if a == b:
        return True
    # Se comparan las palabras propias del nombre: ni el rubro ni la zona distinguen a un negocio
    # («Consultorio Odontológico Caballito» y «Centro Odontológico Caballito» son otros).
    lugar = set(_significativas(zona))
    pa = [t for t in _significativas(local) if t not in lugar]
    pb = [t for t in _significativas(candidato) if t not in lugar]
    if not pa or not pb:
        return SequenceMatcher(None, a, b).ratio() >= 0.95  # sin palabras propias, solo si es casi idéntico
    if SequenceMatcher(None, " ".join(pa), " ".join(pb)).ratio() >= 0.85:  # errores de tipeo
        return True
    sa, sb = set(pa), set(pb)
    # «La Esquina» y «Pizzería La Esquina» son el mismo local (solo cambia el rubro).
    if sa == sb:
        return True
    # El candidato es una forma corta del local («La Esquina» por «La Esquina de Juan»). Una palabra corta no alcanza.
    # Si el candidato tiene palabras distintivas de más («Posada del Bosque Encantado»), es otro negocio.
    return sb < sa and sum(len(t) for t in sb) >= 5


def buscar_local(local: str, negocios: list[str], texto: str, zona: str = "") -> tuple[bool, int | None]:
    """Devuelve si aparece el local y en qué posición de la lista (None si solo se lo menciona)."""
    for i, nombre in enumerate(negocios, start=1):
        if es_el_mismo(local, nombre, zona):
            return True, i
    nombre = normalizar(local)
    if nombre and f" {nombre} " in f" {normalizar(texto)} ":
        return True, None
    return False, None


# ---------- Fuentes ----------

_TIPOS_FUENTE = [
    (("google.com/maps", "maps.google", "goo.gl/maps", "maps.app.goo.gl", "google maps"), "Ficha de Google"),
    (("tripadvisor",), "Tripadvisor"),
    (("instagram",), "Instagram"),
    (("facebook",), "Facebook"),
    (("booking",), "Booking"),
    (("pedidosya", "rappi"), "Apps de delivery"),
    (("guiaoleo", "timeout", "lanacion", "clarin", "infobae", "pagina12", "eldia", "0221", "perfil", "cronista"),
     "Guías y medios"),
    (("mercadolibre",), "Mercado Libre"),
    (("linkedin",), "LinkedIn"),
    (("calp.org.ar", "cpacf.org.ar", "colproba", "colegiodeabogados", "colegioabogados"), "Colegio de Abogados"),
    (("paginasamarillas", "guiadeabogados", "abogados.com.ar", "doctoralia", "topdoctors"), "Directorios"),
]


def dominio(fuente: dict) -> str:
    url, titulo = fuente.get("url", ""), fuente.get("titulo", "")
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if "vertexaisearch" in host or not host:  # redirecciones de Gemini: el título trae el dominio
        return titulo.lower().removeprefix("www.") or host
    if host in ("google.com", "google.com.ar") and "/maps" in url:
        return "google.com/maps"
    return host


def tipo_de_fuente(dom: str, local: str = "") -> str:
    for claves, tipo in _TIPOS_FUENTE:
        if any(c in dom for c in claves):
            return tipo
    if local and any(t in normalizar(dom) for t in _significativas(local) if len(t) > 3):
        return "Web del local"
    return "Otros sitios"


# ---------- Exactitud de los datos ----------

_ESQUEMA_DATOS = {
    "type": "object",
    "properties": {
        "veredicto": {"type": "string", "enum": ["correctos", "un_error", "varios_errores", "no_lo_conoce"]},
        "detalle": {"type": "string"},
    },
    "required": ["veredicto", "detalle"],
    "additionalProperties": False,
}


async def juzgar_datos_con_ia(local: str, rubro: str, direccion: str | None, horario: str | None,
                              respuestas: list[str], cfg: Config, apariciones: int = 0) -> tuple[str, str]:
    cliente = anthropic.AsyncAnthropic(api_key=cfg.anthropic_api_key)
    reales = f"Dirección: {direccion or 'no informada'}. Horario: {horario or 'no informado'}. Rubro: {rubro}."
    contexto = (f"Además, la IA nombró a «{local}» en {apariciones} recomendaciones de la zona: sabe que existe. "
                if apariciones else "")
    r = await cliente.messages.create(
        model=cfg.claude_modelo_extraccion,
        max_tokens=600,
        messages=[{
            "role": "user",
            "content": (
                f"Datos reales del local «{local}»: {reales}\n\nRespuestas de asistentes de IA a preguntas directas "
                "sobre ese local:\n" + "\n---\n".join(respuestas)
                + f"\n\n{contexto}Compará la dirección, el horario y el rubro que dan las respuestas con los datos "
                "reales. Si una respuesta dice que no tiene información pero otra da datos, juzgá con la que da datos. "
                "Veredicto: «correctos» si todo coincide; «un_error» si hay un dato mal o que falta; «varios_errores» "
                "si hay más de uno; «no_lo_conoce» solo si ninguna respuesta da datos del local. "
                "En «detalle», una oración en castellano rioplatense con lo que está mal o bien. Si la IA nombró al "
                "local en recomendaciones, no digas que no lo conoce: decí que no da sus datos."
            ),
        }],
        extra_body={"output_config": {"format": {"type": "json_schema", "schema": _ESQUEMA_DATOS}}},
    )
    datos = json.loads("".join(b.text for b in r.content if b.type == "text"))
    return datos["veredicto"], datos["detalle"]


NO_SABE = re.compile(
    r"no (encontre|encuentro|tengo (datos|informacion)|dispongo|conozco|pude encontrar|hay (datos|informacion))"
    r"|sin informacion|no cuento con informacion")


def _dato_en(dato: str, texto: str) -> bool:
    """El dato real aparece en la respuesta: todos sus números (calle, altura, horas) o, si no tiene, el texto."""
    def sin_ceros(n: str) -> str:  # «09» y «9» son la misma hora
        return n.lstrip("0") or "0"

    numeros = re.findall(r"\d+", dato)
    if numeros:
        en_texto = {sin_ceros(n) for n in re.findall(r"\d+", texto)}
        return all(sin_ceros(n) in en_texto for n in numeros)
    return normalizar(dato) in texto


def juzgar_datos_simple(local: str, direccion: str | None, horario: str | None,
                        respuestas: list[str], apariciones: int = 0) -> tuple[str | None, str]:
    """Versión sin IA: busca la dirección y el horario reales en las respuestas que sí dan datos del local."""
    textos = [normalizar(t) for t in respuestas if t]
    utiles = [t for t in textos if not NO_SABE.search(t)]
    if not utiles:
        if apariciones:
            return "no_lo_conoce", (f"Lo nombra en {apariciones} recomendaciones, pero cuando le preguntan directamente "
                                    "no da la dirección ni el horario.")
        return "no_lo_conoce", "La IA no tiene información confiable del local."
    if not direccion and not horario:
        return None, "Cargá la dirección y el horario reales para medir la exactitud."
    errores = []
    if direccion and not any(_dato_en(direccion, t) for t in utiles):
        errores.append("la dirección")
    if horario and not any(_dato_en(horario, t) for t in utiles):
        errores.append("el horario")
    if not errores:
        return "correctos", "La dirección y el horario que da la IA coinciden con los reales."
    if len(errores) == 1:
        return "un_error", f"La IA da mal {errores[0]}."
    return "varios_errores", "La IA da mal la dirección y el horario."
