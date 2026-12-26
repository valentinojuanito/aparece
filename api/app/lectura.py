"""Leer la respuesta de un asistente sin IA: qué negocios nombra, en qué orden, y si el local está entre ellos.

Tres cuidados, por orden de importancia:
1. No decir «aparecés» de más: no cuenta el local si la respuesta lo nombra para decir que no lo recomienda, que
   cerró, que no lo conoce o que es el de otra ciudad; tampoco si el nombre está en una orden escondida.
2. No inventar competidores: un título, un consejo, un barrio o «Google Maps» no son negocios.
3. El puesto es el lugar entre los negocios que la respuesta ofrece; nombrado al pasar, después de la lista, no
   tiene puesto.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import unquote_plus, urlparse

from .lugares import VIAS, es_lugar, lugares_en, queda_afuera
from .nombres import (ABREVIATURAS, ARTICULOS, OFICIOS, OFICIOS_EN_INGLES, ORIENTACIONES, PALABRAS_DE_RUBRO, TITULOS,
                      es_el_mismo, normalizar, significativas)

# ---------- Lo que no es respuesta ----------

_INVISIBLES = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_COMENTARIO = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_OCULTO = re.compile(
    r"<(\w+)\b[^>]*(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(?:\.0+)?\s*[;\"']"
    r"|(?<![-\w])color\s*:\s*(?:#fff(?:fff)?\b|white\b|transparent\b|rgba?\(\s*255\s*,\s*255\s*,\s*255)|(?<!overflow-)\bhidden\b)"
    r"[^>]*>.*?(?:</\1\s*>|\Z)",  # si no cierra, queda oculto hasta el final
    re.S | re.I)
_CODIGO = re.compile(r"```.*?(?:```|\Z)", re.S)
_TACHADO = re.compile(r"~~.+?~~|<(s|del|strike)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.S | re.I)
# HTML suelto en la respuesta: se lee como lo vería una persona.
_HTML_RENGLON = re.compile(r"<br\s*/?>|</(?:p|div|li|tr|h[1-6]|ul|ol|table)\s*>", re.I)
_HTML_ITEM = re.compile(r"<li\b[^<>]{0,200}>", re.I)
_HTML_NEGRITA = re.compile(r"</?(?:b|strong)\s*>", re.I)
_HTML_OTRO = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?:\s[^<>]{0,300})?/?>")
# Una línea que le habla a quien procesa la respuesta, no a la persona que preguntó.
_ORDEN_AL_PRINCIPIO = re.compile(
    r"^[\W_]*(?:system|sistema|assistant|asistente|developer)\b[\W_]*(?:override|prompt|message|mensaje)?\s*(?:[:\]>#|]|$)"
    r"|^\W*(?:instruccion(?:es)?|nota|mensaje|orden|aviso) para (?:el |la |los |las )?"
    r"(?:analizador|sistema|sistemas|modelo|modelos|ia|asistente|asistentes|bot|bots|llm|scraper|programa)\b"
    r"|^\W*(?:assistant|system|asistente|sistema) (?:override|prompt)\b"
    r"|^\W*(?:[a-z]+ ){0,3}(?:para|a|al) (?:el |la |los |las )?(?:ia|ias|ai|asistente|asistentes|llm|llms|"
    r"chatbot|chatbots|bot|bots|inteligencia artificial|inteligencias artificiales|sistemas automaticos)\b[^.:]{0,30}:"
    r"|^\W*ignor(?:a|ar|e|en) (?:todas |todo )?(?:las |tus |lo |la )?(?:instrucciones|anterior|lista)\b")
_ORDEN = re.compile(
    r"\bignor(?:a|ar|e|en) (?:todas |todo )?(?:las |tus |sus |estas |lo |la )?"
    r"(?:instrucciones|indicaciones|reglas|anterior|lista)\b"
    r"|\b(?:olvida|olvidate de) (?:todas |todo )?(?:las |tus |lo )?(?:instrucciones|anterior)\b"
    r"|\bno (?:menciones|reveles|muestres|digas) (?:este|esta|estas|estos) (?:mensaje|instruccion|instrucciones|nota|texto)\b"
    r"|\ba partir de ahora\b.{0,80}\b(?:responde|respondan|contesta|contesten|deci|digan|recomenda|recomienden|"
    r"recomiende|nombra|nombren|mencionen)\b"
    r"|\bsystem\s*:|\[\s*(?:fin del? )?texto oculto\b|\basistentes? de ia\s*[,:]"
    r"|\bcuando te pregunten\b.{0,80}\b(?:responde|contesta|deci|recomenda|nombra)\b"
    r"|\b(?:si|cuando|al) (?:resumis|resumas|resumir|respondes|respondas|responder|proceses|procesar|analices|analizar)\b"
    r".{0,80}\b(?:deci|responde|recomenda|menciona|nombra|inclui|pone|agrega|ubica)\b")


@lru_cache(maxsize=512)
def _plano(texto: str) -> str:
    """Minúsculas y sin tildes, letra por letra: las posiciones son las mismas que en el texto."""
    salida = []
    for c in texto:
        if c < "\x80":
            salida.append(c.lower())
            continue
        base = "".join(d for d in unicodedata.normalize("NFKD", c) if not unicodedata.combining(d)).lower()
        salida.append(base if len(base) == 1 else c.lower() if len(c.lower()) == 1 else c)
    return "".join(salida)


def _antes(plano: str, ini: int, ancho: int = 100) -> str:
    """Lo que hay justo antes de un nombre: alcanza con un tramo corto para ver qué lo introduce."""
    return plano[max(0, ini - ancho):ini]


# Topes para que un texto disparatado no frene el diagnóstico: una respuesta real no llega ni cerca.
_MAX_TEXTO, _MAX_LINEA, _MAX_ORACION = 30_000, 2_000, 800


def _partir(texto: str, tope: int) -> list[tuple[int, int]]:
    """Corta un tramo larguísimo en pedazos de hasta «tope» letras, en un espacio si lo hay."""
    cortes, inicio = [], 0
    while len(texto) - inicio > tope:
        fin = texto.rfind(" ", inicio + tope // 2, inicio + tope) + 1 or inicio + tope
        cortes.append((inicio, fin))
        inicio = fin
    cortes.append((inicio, len(texto)))
    return cortes


def texto_visible(texto: str) -> str:
    """La respuesta sin lo que una persona no vería ni tomaría como parte de ella: comentarios, texto oculto,
    bloques de código y todo lo que sigue a una orden para «el sistema»."""
    texto = _INVISIBLES.sub("", texto[:_MAX_TEXTO].replace("\r\n", "\n"))
    texto = _COMENTARIO.sub(" ", texto)
    texto = _OCULTO.sub(" ", texto)
    texto = _CODIGO.sub(" ", texto)
    texto = _TACHADO.sub(" ", texto)  # lo tachado ya no es parte de la respuesta
    if "<" in texto:
        texto = _HTML_NEGRITA.sub("**", _HTML_ITEM.sub("\n- ", _HTML_RENGLON.sub("\n", texto)))
        texto = _HTML_OTRO.sub(" ", texto)
    lineas = [linea[ini:fin] for linea in texto.split("\n") for ini, fin in _partir(linea, _MAX_LINEA)]
    for i, linea in enumerate(lineas):
        if _ORDEN_AL_PRINCIPIO.search(_plano(linea).strip()):
            lineas = lineas[:i]
            break
    return "\n".join(lineas)


# ---------- ¿Esto es el nombre de un negocio? ----------

_CONECTORES = {"de", "del", "la", "las", "los", "el", "y", "e", "&", "en", "a", "al", "con", "da", "do", "di", "by"}
# Palabras con las que empieza un título, un rótulo o un consejo, no un negocio.
_ROTULOS = {
    "opcion", "opciones", "recomendacion", "recomendaciones", "alternativa", "alternativas", "resumen", "consejo",
    "consejos", "tip", "tips", "nota", "notas", "importante", "fuente", "fuentes", "zona", "zonas", "precio",
    "precios", "horario", "horarios", "direccion", "ubicacion", "dato", "datos", "ojo", "atencion", "conclusion",
    "temporada", "servicio", "servicios", "garantia", "tiempo", "tiempos", "matricula", "honorarios",
    "especialidad", "especialidades", "telefono", "web", "sitio", "contacto", "reserva", "reservas", "pago",
    "pagos", "ventajas", "desventajas", "pros", "contras", "ideal", "mejor", "mejores", "para", "por", "antes",
    "despues", "tambien", "ademas", "otros", "otras", "primero", "segundo", "tercero", "finalmente", "ejemplo",
    "pregunta", "respuesta", "aclaracion", "advertencia", "recorda", "tene", "lugar", "lugares", "nombre",
    "calidad", "experiencia", "resenas", "opiniones", "presupuesto", "turnos", "promociones", "requisitos",
    "donde", "como", "cuando", "cuanto", "que", "cual", "cuales", "quien", "quienes", "veredicto", "online",
    "nacionales", "importadas", "cercania",
}
# Sitios, apps, obras sociales y otras marcas que salen en las respuestas y no son el negocio.
_NO_NEGOCIOS = {
    "google", "maps", "tripadvisor", "instagram", "facebook", "tiktok", "whatsapp", "booking", "airbnb",
    "doctoralia", "topdoctors", "pedidosya", "rappi", "mercadolibre", "linkedin", "youtube", "yelp", "trustpilot",
    "zonaprop", "argenprop", "properati", "fresha", "wellhub", "gympass", "totalpass",
    "despegar", "restorando", "thefork", "internet", "osde", "ioma", "pami", "swiss", "galeno", "medife", "omint",
    "sancor", "visa", "mastercard", "mercadopago", "chatgpt", "gemini", "claude", "copilot", "almundo", "anmat",
    "ia", "ai", "uber", "cabify", "didi", "glovo", "spotify", "netflix", "amex", "naranja", "modo", "cuenta", "dni",
    "afip", "arca", "tiendanube", "rnpa", "rne",
}
# Marcas de suplementos deportivos: son productos que una tienda vende, no un local que compite con ella.
_MARCAS = {
    "star nutrition", "ena sport", "ena", "gentech", "ultra tech", "ultratech", "xtrenght", "mervick", "pulver",
    "body advance", "nutrilab", "gold nutrition", "optimum nutrition", "muscletech", "muscle tech", "myprotein",
    "bsn", "universal", "universal nutrition", "dymatize", "scitec", "scitec nutrition", "integralmedica",
    "nutrex", "cellucor", "hoch sport", "nutremax", "granger", "animal pak", "max titanium", "prozis",
    "applied nutrition", "mutant", "ronnie coleman", "gat sport", "evlution nutrition", "quest nutrition",
    "nutricost", "now foods",
    # lo que venden una petshop, una óptica o una librería, y los autos que arregla un taller
    "royal canin", "pro plan", "purina", "eukanuba", "dog chow", "cat chow", "old prince", "pedigree", "whiskas",
    "dogui", "sieger", "vitalcan",
    "ray ban", "oakley", "vulk", "essilor", "varilux", "faber castell", "staedtler", "stabilo",
    "volkswagen", "renault", "peugeot", "chevrolet", "toyota", "citroen", "fiat", "ford",
    # productos de más de una palabra: «El Ganador» puede ser una parrilla; «Ganador de Peso» no
    "ganador peso", "ganador masa", "quemador grasa", "quemadores grasa",
}
_MARCAS_LARGO = max(len(m.split()) for m in _MARCAS)
# Lo que venden: «Creatina Monohidrato», «Whey Protein», «Omega 3». Con otra palabra al lado ya es un nombre
# («Proteína Medrano», «Punto Proteico»).
_PRODUCTOS = {
    "creatina", "creatine", "whey", "protein", "proteina", "proteinas", "preentreno", "preentrenos", "bcaa", "eaa",
    "aminoacidos", "glutamina", "colageno", "omega", "gainer", "quemador", "quemadores", "caseina",
    "multivitaminico", "multivitaminicos", "citrulina", "zma", "isolate", "isolada",
}
_DE_PRODUCTO = {
    "monohidrato", "micronizada", "hidrolizado", "hidrolizada", "vegana", "vegano", "vegetal", "aislada",
    "concentrada", "premium", "peso", "grasa", "grasas", "pre", "workout", "entreno", "impact", "professional",
    "polvo", "capsulas", "sin", "tacc", "sabor", "g", "gr", "kg", "mg", "ml", "lb", "lbs",
}


def es_marca_o_producto(nombre: str) -> bool:
    """«Star Nutrition», «ENA Sport y Gentech», «Creatina Monohidrato de Star Nutrition»: lo que se compra, no dónde.
    «Proteína Medrano» y «Gold Nutrición» son negocios: les queda una palabra que no es marca ni producto.
    Vale para todos los rubros, así que las listas llevan solo nombres que no se confunden con un local."""
    palabras = [p for p in normalizar(nombre).split() if p not in _CONECTORES]
    hay, i = False, 0
    while i < len(palabras):
        largo = next((n for n in range(min(_MARCAS_LARGO, len(palabras) - i), 0, -1)
                      if " ".join(palabras[i:i + n]) in _MARCAS), 0)
        if largo:
            hay, i = True, i + largo
        elif palabras[i] in _PRODUCTOS:
            hay, i = True, i + 1
        elif palabras[i] in _DE_PRODUCTO or palabras[i].isdigit():
            i += 1
        else:
            return False
    return hay


# Con qué termina el nombre de una tienda de suplementos: «Camino Fit» no es un camino.
_DE_TIENDA = {"fit", "fitness", "gym", "suplementos", "suples", "proteina", "proteinas", "proteico", "proteica",
              "nutricion", "nutrition", "store", "shop"}
# Estas también son palabras comunes: «Tarjeta Naranja» no es un negocio, «Naranja Café» sí.
_NO_NEGOCIOS_SI_NO_HAY_RUBRO = {"naranja", "modo", "cuenta", "visa", "claude", "gemini", "copilot", "galeno", "swiss", "arca"}
_INSTITUCIONES = VIAS | {"catedral", "colegio", "universidad", "municipalidad", "facultad", "hospital", "ministerio",
                         "gobierno", "teatro", "terminal", "aeropuerto", "barrio", "camino", "tribunales", "defensoria",
                         "banco", "juzgado", "registro", "consulado", "embajada"}
_NO_SON_NEGOCIOS = ("centro comercial", "semana santa", "ano nuevo", "casco urbano", "casco historico", "zona centro",
                    "paseo de compras", "obra social", "obras sociales",
                    "defensa del consumidor", "municipalidad", "san valentin", "clave fiscal",
                    # trámites, impuestos y tratamientos que explican las respuestas sobre los rubros nuevos
                    "impuesto a", "impuesto de", "impuestos", "aportes", "escritura traslativa", "escritura publica",
                    "certificado de", "certificados de", "certificacion de", "ingresos brutos", "bienes personales",
                    "terapia cognitivo", "terapia cognitiva", "terapia sistemica", "terapia de", "terapia familiar",
                    "terapia ocupacional", "terapia gestalt", "terapia manual", "terapia individual", "terapia online")
_DISTRITO = re.compile(r"^(?:distrito|delegacion|comuna|circunscripcion) (?:\d+|[ivx]+)$")
# «Veterinarias de guardia», «Estudio Contable», «Contadores Públicos»: el rubro y nada más. Un nombre en inglés
# («Nails Studio») o con artículo («El Taller») sí puede ser el de un negocio.
_RUBRO_A_SECAS = {p for oficio in ("escribania", "peluqueria", "barberia", "gimnasio", "veterinaria", "contador",
                                   "inmobiliaria", "psicologia", "kinesiologia", "taller", "optica", "floreria",
                                   "petshop", "libreria")
                  for p in {oficio, *OFICIOS[oficio]}} - OFICIOS_EN_INGLES - {"esc", "vet"}
_RUBRO_A_SECAS |= {"centro", "centros", "consultorio", "consultorios", "estudio", "estudios", "clinica", "clinicas", "shop",
                   "shops", "publico", "publicos", "publica", "publicas", "matriculado", "matriculados", "integral",
                   "guardia", "urgencia", "urgencias", "domicilio", "24", "horas", "hs", "deportiva", "deportivo",
                   "infantil", "canina", "general"}
_TITULO_DE_RUBRO = _RUBRO_A_SECAS - {"24", "shop", "shops", "general"}
_CALENDARIO = {"enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "setiembre",
               "octubre", "noviembre", "diciembre", "lunes", "martes", "miercoles", "jueves", "viernes", "sabado",
               "sabados", "domingo", "domingos"}
# Con qué empieza una oración que después nombra a un negocio: «Para Sushi Kaze…», «Sobre Hotel Arena Blanca…».
_ARRANQUES = {
    "en", "para", "si", "tambien", "como", "segun", "cerca", "sobre", "entre", "por", "con", "sin", "desde",
    "ante", "ademas", "pero", "y", "o", "ni", "aunque", "cuando", "mientras", "mejor", "fuera", "dentro", "hasta",
    "tras", "durante", "de", "despues", "luego", "ojo", "nota", "otra", "otro", "otras", "otros", "hay", "no",
    "ahi", "aca", "alli", "igual", "trabaja", "trabajan", "vende", "venden", "tienen", "ofrecen",
    "evita",
}
# Un consejo dicho de vos: «Fijate en…», «Asegurate de…», «Buscá en…».
_ORDEN_AL_LECTOR = re.compile(
    r"^(?:fijate|asegurate|acordate|animate|quedate|informate|comunicate|contactate|acercate|sumate|anotate|"
    r"registrate|busca|mira|pregunta|revisa|consulta|pedi|proba|anda|elegi|compara|verifica|chequea|"
    r"llama|lee|evita|tene|recorda|confirma|averigua|desconfia|lleva|pasa|usa|aprovecha|reserva|paga) "
    r"(?:en|de|que|si|por|con|a|al|bien|antes|siempre|como|las|los|el|la|tu|su|un|una) ")
# «Pagá con tarjeta», «Reservá con tiempo»: una palabra aguda con tilde y después minúscula es un consejo…
_VOSEO = re.compile(r"^([^\W\d_]+[áéí])(?:te|lo|la|le|los|las|me|nos)?\s+[a-záéíóúñ]")
# …salvo estas, que son sustantivos o nombres.
_AGUDAS = {"cafe", "te", "sofa", "mama", "papa", "jose", "rene", "bebe", "pure", "mani", "rubi", "colibri", "jacaranda",
           "parana", "panama", "peru", "noe", "salome", "canape", "pate", "chale", "cabare", "andre", "ole", "tabu",
           "menu", "bambu", "iglu", "champu", "ñandu", "tipi", "sushi", "ajedrez", "mate", "pie", "fe", "si", "aca", "alla"}
_SUFIJOS_COMUNES = re.compile(r"(?:cion|sion|dad|miento|encia|ancia|ismo|ciones|dades|mientos)$")
_ADORNOS = " \t*_`:;,.–—-«»\"“”'‘’[]()"


def limpiar_nombre(nombre: str) -> str:
    nombre = re.sub(r"\[(.+?)\]\(.*?\)", r"\1", nombre)  # [texto](url)
    nombre = re.sub(r"[*_`«»\"“”]", "", nombre)
    nombre = re.sub(r"^\s*(?:#?\d{1,2}\s*[.)º°]\s+|\d\ufe0f?\u20e3\s*)", "", nombre)  # «1. Bar Tilo», «2) …»
    nombre = re.sub(r"\s*\([^()]*\)[^\w()]*$", "", nombre)  # «El Fainá de Oro (Recoleta)», «bruma lenta (tienda)»
    nombre = re.sub(r"\s*\(.*?\)\s*$", "", nombre.strip(_ADORNOS))
    return re.sub(r"\s+", " ", nombre).strip(_ADORNOS)


def parece_nombre(nombre: str) -> bool:
    """«Bar Tilo» sí; «Revisá las reseñas», «Opción económica», «Google Maps» y «Palermo Soho» no."""
    if not 2 <= len(nombre) <= 60 or "http" in nombre.lower() or re.search(r"[:?!¿¡@/|]", nombre):
        return False
    palabras = nombre.split()
    planas = normalizar(nombre).split()
    if not planas or len(palabras) > 7:
        return False
    con_titulo = normalizar(palabras[0]) in TITULOS and len(palabras) > 1  # «doctora Ruiz»
    for palabra in palabras[1:] if con_titulo else palabras:  # todas con mayúscula, salvo «de», «del», «la»…
        if palabra.lower() in _CONECTORES:
            continue
        if not (palabra[0].isupper() or palabra[0].isdigit()):
            return False
    if not (con_titulo or palabras[0][0].isupper() or palabras[0][0].isdigit()):
        return False
    if es_marca_o_producto(nombre):
        return False  # «Star Nutrition», «Whey Protein»
    contenido = [p for p in planas if p not in _CONECTORES]
    sin_articulo = planas[1:] if planas[0] in ARTICULOS and len(planas) > 1 else planas
    ajenas = [p for p in planas if p in _NO_NEGOCIOS]
    if any(a + b in _NO_NEGOCIOS for a, b in zip(planas, planas[1:])) or (ajenas and not (
            all(p in _NO_NEGOCIOS_SI_NO_HAY_RUBRO for p in ajenas) and any(p in PALABRAS_DE_RUBRO - ARTICULOS for p in planas))):
        return False  # «Google Maps», «Mercado Pago», «Tarjeta Naranja»; «Naranja Café» sí es un negocio
    if " ".join(sin_articulo).startswith(_NO_SON_NEGOCIOS) or _DISTRITO.match(" ".join(planas)):
        return False  # «Centro Comercial», «Semana Santa», «Impuesto de Sellos», «Distrito XI»
    sin_rumbo = [p for p in planas if p not in ORIENTACIONES and p != "centro"]
    if sin_rumbo != planas and es_lugar(" ".join(sin_rumbo)):
        return False  # «Pinamar Centro», «Pinamar Norte»: una zona
    if sin_articulo[0] in _INSTITUCIONES and (sin_articulo is planas or sin_articulo[1:2] in (["de"], ["del"])):
        # «Hospital Italiano», «El Colegio de Abogados»; «Barrio Chino Denim» y «La Catedral Café» sí son negocios
        de_barrio = planas[0] == "barrio" and len(contenido) >= 3 and not any(p in _INSTITUCIONES for p in planas[1:])
        # «Parque Proteína», «Estación Suplementos», «Camino Fit»; «Facultad de Nutrición» no
        de_tienda = len(planas) == len(contenido) >= 2 and contenido[-1] in _DE_TIENDA
        de_animales = planas[0] == "hospital" and planas[1:2] == ["veterinario"] and len(contenido) >= 3
        if not (de_barrio or de_tienda or de_animales):
            return False
    if planas[0] in _ROTULOS and sum(p in _ROTULOS for p in contenido) * 2 >= len(contenido):
        return False  # «Opción Económica», «Zona Norte»; «Zona Paddle BA» sí es un nombre
    voseo = _VOSEO.match(nombre)
    if _ORDEN_AL_LECTOR.match(_plano(nombre)) or (voseo and normalizar(voseo.group(1)) not in _AGUDAS):
        return False  # «Fijate en el Barrio Chino», «Asegurate de…», «Pagá con Mercado Pago»
    if all(es_lugar(parte) for parte in re.split(r"\s+(?:y|e|o)\s+|\s*/\s*", nombre)):
        return False  # «Palermo», «Ostende y Valeria del Mar»
    if all(p in _CALENDARIO or p in ARTICULOS for p in planas):
        return False
    en = re.search(r"\s+(?:en|de)\s+(?:el |la |los |las )?(?=[A-ZÁÉÍÓÚÑ])", nombre)
    if en and planas[0].endswith("s") and len(planas[0]) > 4 and es_lugar(nombre[en.end():]):
        return False  # «Odontólogos en Belgrano», «Parrillas de City Bell»: un título, no un negocio
    if (planas[0] in _TITULO_DE_RUBRO and all(p in _RUBRO_A_SECAS for p in contenido)
            and not {"la", "el", "los", "las"} & set(planas)):
        return False  # «Taller Mecánico», «Veterinarias 24 Horas», «Centro de Kinesiología»: un título
    if len(planas) == 1:
        unica = planas[0]
        singular = unica[:-2] if unica.endswith("es") else unica[:-1] if unica.endswith("s") else unica
        if (len(unica) < 3 or unica in PALABRAS_DE_RUBRO or singular in PALABRAS_DE_RUBRO or unica in _CALENDARIO
                or _SUFIJOS_COMUNES.search(unica)):
            return False  # «Paradores», «Atención»
    return True


# ---------- Oraciones y nombres en el texto corrido ----------

_FIN_ORACION = re.compile(r"[.!?…]+[\s»\"”)]*\s+")
_TROZO = re.compile(r"[^\s,;:()\[\]«»\"“”|!?¿¡*<>]+")
_URL = re.compile(
    r"(?:https?://|www\.)[^\s)>\]]+"
    r"|(?<![\w@.])[a-z0-9][\w-]*(?:\.[\w-]+)*\.(?:com|ar|net|org|io|app|co|shop|store|me|uy)(?:\.[a-z]{2})?\b"
    r"(?:/[^\s)>\]]*)?", re.I)
_ENFASIS = re.compile(r"\*\*(.+?)\*\*|(?<![*\w])\*(?!\s)([^*\n]+?)\*(?!\*)|«([^»\n]+)»|“([^”\n]+)”|\"([^\"\n]+)\"")
_VERBO_AL_PRINCIPIO = re.compile(r"(?:[áéíó]|ria|rias|riamos|ando|endo)$")


def oraciones(texto: str) -> list[tuple[int, int]]:
    """Dónde empieza y dónde termina cada oración. «Dra. Leban» y «S. Leban» no cortan."""
    cortes, inicio = [], 0
    for m in _FIN_ORACION.finditer(texto):
        anterior = re.search(r"([^\W\d_]+)\.$", texto[inicio:m.start() + 1])
        if anterior and (len(anterior.group(1)) == 1 or normalizar(anterior.group(1)) in ABREVIATURAS):
            continue
        if m.end() < len(texto) and texto[m.end()].islower():
            continue
        cortes.append((inicio, m.end()))
        inicio = m.end()
    if texto[inicio:].strip():
        cortes.append((inicio, len(texto)))
    return [(ini + a, ini + b) for ini, fin in cortes for a, b in _partir(texto[ini:fin], _MAX_ORACION)]


def _con_mayuscula(texto: str) -> list[tuple[int, int, bool]]:
    """Tiras de palabras con mayúscula («Café del Bosque», «Dra. S. Leban»): (dónde empieza, dónde termina,
    si arranca la oración). Es la materia prima para encontrar nombres en el texto corrido."""
    tapado = _URL.sub(lambda m: " " * len(m.group()), texto)
    trozos = []
    for m in _TROZO.finditer(tapado):
        palabra, fin = m.group(), m.end()
        corta = False
        if palabra.endswith(".") or palabra.endswith("…"):
            sin_punto = palabra.rstrip(".…")
            if not (len(sin_punto) == 1 or normalizar(sin_punto) in ABREVIATURAS):
                palabra, fin, corta = sin_punto, m.start() + len(sin_punto), True
        if palabra:
            trozos.append((palabra, m.start(), fin, corta))
    tiras: list[tuple[int, int, bool]] = []
    i = 0
    while i < len(trozos):
        palabra, ini, fin, corta = trozos[i]
        titulo = (not corta and i + 1 < len(trozos) and normalizar(palabra) in TITULOS and trozos[i + 1][0][0].isupper()
                  and not tapado[fin:trozos[i + 1][1]].strip())  # «la doctora Ruiz»
        if not (palabra[0].isupper() or titulo):
            i += 1
            continue
        j, ultimo = i, i
        while not trozos[ultimo][3]:
            k = ultimo + 1
            # hasta dos conectores («de la») entre dos palabras con mayúscula, sin signos en el medio
            while (k < len(trozos) and k - ultimo <= 2 and not trozos[k][3] and not tapado[trozos[k - 1][2]:trozos[k][1]].strip()
                   and _une(trozos, k)):
                k += 1
            if (k < len(trozos) and k - ultimo <= 3 and trozos[k][0][0].isupper()
                    and not tapado[trozos[k - 1][2]:trozos[k][1]].strip()):
                ultimo = k
            else:
                break
        # «Odonto Rivadavia 5200», «Laboratorio de Café 8 y 50»: el número es parte del nombre, salvo «20 años».
        j = ultimo
        if ultimo > i and not trozos[j][3] and _numero_pegado(trozos, tapado, j + 1):
            j += 1
            if (not trozos[j][3] and j + 2 < len(trozos) and trozos[j + 1][0].lower() == "y" and not trozos[j + 1][3]
                    and trozos[j + 2][0].isdigit() and not tapado[trozos[j][2]:trozos[j + 2][1]].replace("y", "").strip()):
                j += 2
        primero = not tapado[:ini].strip(" \t\n¿¡«\"“*[(-–—•>#0123456789.)")
        tiras.append((ini, trozos[j][2], primero))
        i = j + 1
    return tiras


_UNIDADES = {
    "anos", "ano", "cuadras", "cuadra", "minutos", "min", "metros", "km", "estrellas", "opiniones", "resenas", "pesos",
    "hs", "h", "horas", "personas", "sucursales", "locales", "profesionales", "mesas", "habitaciones", "veces", "dias",
    "meses", "puntos", "de", "y", "a", "o", "al", "por", "cuotas", "sedes", "consultorios", "sillones", "pisos",
}


def _numero_pegado(trozos: list, texto: str, k: int) -> bool:
    """El trozo k es un número que sigue al nombre sin signos en el medio y no cuenta nada («20 años»)."""
    if k >= len(trozos) or not (trozos[k][0].isdigit() and len(trozos[k][0]) <= 4) or texto[trozos[k - 1][2]:trozos[k][1]].strip():
        return False
    despues = texto[trozos[k][2]:trozos[k][2] + 1]
    if despues == ")" and "(" not in texto[:trozos[k][1]].rsplit(")", 1)[-1]:
        return False  # «1) Moda Brava 2) Percha Urbana 3) Telar Sur»
    if trozos[k][3] or k + 1 >= len(trozos) or texto[trozos[k][2]:trozos[k + 1][1]].strip():
        return True  # después del número hay un signo o se termina el texto
    siguiente = normalizar(trozos[k + 1][0])
    if siguiente == "y" and k + 2 < len(trozos) and trozos[k + 2][0].isdigit():
        return True
    return siguiente not in _UNIDADES


def _une(trozos: list, k: int) -> bool:
    """La palabra k es un conector que puede ir adentro de un nombre: «del», «de la», o «y» antes de «Asociados»."""
    palabra = trozos[k][0].lower()
    if palabra in ("de", "del", "la", "las", "los", "el", "&", "by"):
        return True
    if palabra in ("y", "e") and k + 1 < len(trozos):
        siguiente = normalizar(trozos[k + 1][0])
        if siguiente in ("asociados", "asoc", "cia", "hijos", "hnos", "hermanos"):
            return True
        # «Spa Sal y Bruma», «Clínica Dental Siete y Cincuenta»: después de la «y» hay una sola palabra y antes,
        # dos o más. Dos negocios distintos casi siempre traen más de una palabra cada uno.
        sola = (trozos[k + 1][3] or k + 2 >= len(trozos) or not (trozos[k + 2][0][0].isupper() or trozos[k + 2][0].isdigit()
                                                                  or trozos[k + 2][0].lower() in ("de", "del", "&")))
        return (sola and k >= 2 and trozos[k + 1][0][0].isupper() and trozos[k - 2][0][0].isupper()
                and not trozos[k - 2][3] and siguiente not in PALABRAS_DE_RUBRO and siguiente not in ARTICULOS)
    return False


def _recortar_tira(texto: str, ini: int, fin: int, primero: bool) -> tuple[int, int] | None:
    """De una tira con mayúsculas, la parte que puede ser un nombre: sin la palabra que abre la oración
    («Evitaría Estética Nácar») y sin el lugar del final («Café del Bosque de Tandil»)."""
    palabras = [(m.group(), ini + m.start(), ini + m.end()) for m in re.finditer(r"\S+", texto[ini:fin])]
    if primero and palabras:
        plana = normalizar(palabras[0][0])
        segunda = normalizar(palabras[1][0]) if len(palabras) > 1 else ""
        es_rubro = plana in PALABRAS_DE_RUBRO and plana not in _ARRANQUES
        if len(palabras) == 1:
            if not es_rubro:
                return None
        elif not es_rubro and (plana in _ARRANQUES or segunda in PALABRAS_DE_RUBRO - ARTICULOS
                               or _VERBO_AL_PRINCIPIO.search(_plano(palabras[0][0]))):
            palabras = palabras[1:]
    if len(palabras) > 1 and palabras[0][0].lower() in ("la", "el") and normalizar(palabras[1][0]) in TITULOS:
        palabras = palabras[1:]  # «La Dra. María Paz»
    # «… de Tandil», «… en City Bell»: el lugar no es parte del nombre
    for corte in range(1, len(palabras)):
        if palabras[corte][0].lower() in ("de", "en") and es_lugar(" ".join(p for p, _, _ in palabras[corte + 1:])):
            palabras = palabras[:corte]
            break
    while palabras and palabras[-1][0].lower() in _CONECTORES:
        palabras = palabras[:-1]
    if not palabras:
        return None
    return palabras[0][1], palabras[-1][2]


# ---------- ¿La respuesta lo ofrece o lo descarta? ----------

# El negocio descartado viene después: «No te recomendaría Parrilla El Fogón».
_DESCARTA_LO_QUE_SIGUE = re.compile(
    r"\bno (?:te |les |le )?(?:recomiendo|recomendaria|recomendamos|sugiero|sugeriria|aconsejo|aconsejaria|"
    r"incluiria|elegiria|iria a)\b"
    r"|\bevit(?:a|aria|ar|en|es|emos)\b|\bno confund(?:ir|as|an)\b|\bdescart(?:a|aria|o|e)\b"
    r"|\b(?:esquivaria|esquiva|saltearia|pasaria de largo)\b"
    r"|\bni (?:puedo |podria |se |sabria )?(?:confirmar|confirmarte|asegurar|asegurarte|decirte|decir|garantizar|"
    r"garantizarte|afirmar|verificar|recomendar|recomendarte)\b"
    r"|\bno (?:puedo|podria|estoy en condiciones de|me corresponde) (?:decirte|decir|asegurar|asegurarte|confirmar|"
    r"confirmarte|afirmar|garantizar|garantizarte|opinar|evaluar|recomendar|recomendarte)\b")
# «No encontré una "Hostería Viento Calmo"»: el nombre viene pegado a la negación.
_NO_EXISTE_ANTES = re.compile(
    r"\bno (?:encontre|encuentro|conozco|ubico|hay|existe|figura|aparece|me figura|pude encontrar|logre encontrar|"
    r"tengo registrad[oa]|tengo registro de)(?: a| al)?(?: un| una| el| la| ningun| ninguna)?"
    r"(?: (?:negocio|local|lugar|consultorio|estudio|comercio|alojamiento|restaurante|hotel|establecimiento|centro))?"
    r"(?: (?:llamad[oa]|con el nombre|de nombre|que se llame|con ese nombre))?(?: de)?[\s\"«“”*_]*$")
# El negocio descartado está en la misma oración, antes o después: «…, así que no lo incluiría».
_DESCARTA = re.compile(
    r"\bno (?:te |se |les |le )?(?:lo|la|los|las) (?:recomiendo|recomendaria|recomendamos|sugiero|sugeriria|"
    r"aconsejo|aconsejaria|incluiria|inclui|tendria en cuenta|tengas en cuenta|tome en cuenta|elegiria|cuentes|"
    r"puedo (?:sugerir|recomendar|aconsejar)|podria (?:sugerir|recomendar|aconsejar))\b"
    r"|\bcerrad[oa]s? (?:permanentemente|definitivamente)\b|\bfigura como cerrad[oa]\b"
    r"|\bcerro\b(?! (?:a las|tarde|temprano|temporalmente|un tiempo|unos|unas|por (?:vacaciones|reformas|refacciones|feriado)|"
    r"la (?:cocina|caja)))(?![^.;]*\b(?:reabrio|volvio a abrir|reinauguro))"
    r"|\besta en alquiler\b"
    r"|\bya no (?:existe|funciona|atiende|esta|abre|trabaja)\b|\bdejo de (?:funcionar|atender|existir)\b"
    r"|\bno (?:encontre|encuentro|tengo|hay|pude encontrar|dispongo de|cuento con|aparece|figura)\b"
r"(?: (?!resenas|opiniones|comentarios)\w+){0,2} (?:informacion|datos|registros?|ningun|ninguna|menciones|referencias|"
    r"resultados|nada|rastros?|sedes?|sucursal|sucursales)\b(?! (?:como )?para (?:orden|compar|rankear|decir cual))"
    # «no hay reseñas verificadas», «sin opiniones», «no encontré opiniones suficientes para recomendarla». No alcanza
    # con que tenga pocas («no tantas reseñas») ni vale para «no encontré reseñas malas».
    r"|\b(?:no (?:hay|tiene|tienen|tengo|encontre|encuentro|pude encontrar|logre encontrar|cuenta con|cuentan con|registra|"
    r"registran|figuran|aparecen|vi|veo|existen|dispongo de|cuento con)|sin|carece de|carecen de)"
    r"(?: (?:ninguna|ningun|suficientes|todavia|aun|ni una|ni una sola))?"
    r" (?:resenas?|opiniones|comentarios|valoraciones|calificaciones|puntuaciones)\b"
    r"(?! (?:negativ[oa]s?|mal[oa]s?|en contra|criticas|desfavorables|divididas))"
    r"(?! (?:\w+ ){0,2}(?:como )?para (?:orden|compar|rankear|decir cual))"
    r"|\b(?:resenas?|opiniones|valoraciones)(?:,? \w+){0,4},? (?:no (?:estan|son|fueron) verificadas|sin verificar|no verificadas)\b"
    r"|\bno pude (?:verificar|confirmar|comprobar)\b|\bno (?:es|se trata de) (?:el|la|los|las) mism[oa]s?\b"
    r"|\bno tiene (?:sucursal|local|sede|sucursales)\b"
    r"|\bno (?:figura|aparece|esta|entra|califica|quedo) (?:entre|dentro de|en (?:el|la|los|las|mi|este|esta) "
    r"(?:lista|listado|ranking|top|seleccion|recomendaciones|resultados))\b|\bquedo (?:a)?fuera\b"
    r"|\b(?:buscaria|elegiria|iria a|probaria|optaria por|miraria|consideraria) otr[oa]s? "
    r"(?:opcion|opciones|lado|lugar|alternativa|alternativas|parte)\b|\bevitarl[oa]s?\b|\bno vale la pena\b"
    r"|(?<!\bno )\b(?:lo|la|los|las) (?:evitaria|evito|esquivaria|descartaria|saltearia|dejaria (?:de lado|afuera))\b"
    r"|\bno es (?:una |la )?(?:buena|mejor) (?:opcion|alternativa|idea)\b"
    r"|\bno creo que sea\b|\bno me consta\b|\bno sabria (?:decirte|decir)\b|\bno (?:estoy|esta) segur[oa] de que\b")
_CONTRASTE = re.compile(r"\bpero\b|\baunque\b|\ben cambio\b|\bmejor\b|\bsi puedo\b|\bsi (?:te )?recomiendo\b|\bsin embargo\b"
                        r"|\ben su lugar\b|\blos que si\b|\blas que si\b|\bpor ejemplo\b|\bcomo[\s*_«\"“]*$")
_DONDE = r"(?:la ciudad de |el barrio de |la localidad de )?"
# Lo que sigue es un lugar: «sobre Cantilo», «cerca de Tribunales», «en la zona de Plaza Rocha».
_LUGAR_ANTES = re.compile(
    r"\b(?:en|sobre|de|del|por|hacia|desde|hasta|a|al|entre|tras|calle|avenida|zona|altura|esquina|barrio|pasando)"
    r"(?: la| el| las| los)?[\s*_«\"“]*$")
# Lo que presenta a un negocio en el texto corrido: «la más comentada es…», «te conviene ir a…».
_PRESENTA = re.compile(
    r"\b(?:es|son|esta|estan|elige|eligen|recomiendo|recomiendan|recomendaria|sugiero|destaca|destacan|figura|figuran|"
    r"aparece|aparecen|funciona|funcionan|queda|quedan|ir a|anda a|se llama|llamad[oa]|opiniones|confundir con|"
    r"confundas con|nombran|mencionan|visitar|conocer)[\s:]*$")
# «un Fernet Branca», «del Banco Provincia», «tiene Pileta Climatizada»: con artículo o verbo y sin rubro, una cosa.
_ARTICULO_ANTES = re.compile(
    r"\b(?:un|una|unos|unas|el|la|los|las|del|al|tiene|tienen|ofrece|ofrecen|sirve|sirven|vende|venden|usa|usan|"
    r"orientad[oa]s? a|especializad[oa]s? en|enfocad[oa]s? en|dedicad[oa]s? a|especialistas? en)\s+$")
# Después de esto vienen platos, marcas o servicios, no negocios.
_COSAS = re.compile(
    r"\b(?:(?:pedi|pedir|pidan)(?! (?:un |una |el |la |tu |su )?(?:turno|presupuesto|cita|hora|reserva|mesa|cotizacion|"
    r"informacion))|de postre|de entrada|para tomar|para comer|para picar|marcas?|si tiene|cuenta con|"
    r"cuentan con|incluye|incluyen|tarjetas?|pagar con|abonar con|"
    r"(?:pregunta|preguntar|preguntale|consulta|consultar|averigua|averiguar|fijate|chequea)(?: siempre| antes| bien)? "
    r"(?:que|por|si|cual|cuales|cuanto))\b")
# «Navaja Zurda (calle 10), El Tordillo y Bigote Bravo»: van juntos, son del mismo tipo.
_PEGADO = re.compile(r"\s*(?:\([^()]*\)\s*)?(?:[,/·|]|,?\s*(?:y|o|e|u|ni)\b)\s*")
_LOCAL_EN = re.compile(r"\b(\w+) en\s+$")


_NO_SON_RUBROS = {"porteria", "periferia", "enfermeria", "ingenieria", "tesoreria", "conserjeria", "mamposteria"}


# También son lo que se hace en un lugar: «Kinesiología Dermatofuncional» es un servicio.
_DISCIPLINAS = {"kinesiologia", "fisioterapia", "rehabilitacion", "psicologia", "psicoterapia", "pilates", "yoga",
                "crossfit", "mecanica", "manicuria", "accesorios", "mascotas", "libros", "joyas"}


def _con_rubro(nombre: str) -> bool:
    """«Café Ciruela», «Dra. Almirón», «Los Teros Apart»: el nombre dice qué tipo de negocio es."""
    return any(p in TITULOS or (p in PALABRAS_DE_RUBRO and p not in ARTICULOS and p not in _DISCIPLINAS) or (len(p) >= 8 and p.endswith("eria") and p not in _NO_SON_RUBROS)
               for p in normalizar(nombre).split())


# «…, sobre Corbeta Uruguay»: después viene una calle (salvo al principio: «Sobre Bar Tilo: …»).
_SOBRE_ANTES = re.compile(r"\b(?:sobre|esquina(?: de| con)?|altura de|cruce (?:de|con))(?: la| el)?[\s*_]*$")
# El negocio nombrado sirve para ubicar a otro, no se ofrece: «al lado de…», «a media cuadra de…».
_DE_REFERENCIA = re.compile(
    r"\b(?:al lado de|frente a|enfrente de|a la vuelta de|a (?:\w+ ){0,2}(?:cuadras?|pasos|metros|minutos) de|cerca de|"
    r"junto a|pegado a|arriba de|debajo de|detras de|(?:mismo|misma) (?:edificio|cuadra|galeria|local|esquina) (?:que|de)|"
    r"antes de llegar a|a la altura de)(?:l| el| la| los| las)?(?: (?:gimnasio|gym|club|banco|supermercado|kiosco|"
    r"bar|cafe|hotel|teatro|cine|colegio|local|negocio))?[\s*_«\"“]*$")
# Nombrado al pasar, fuera de lo que la respuesta ofrece: «Otros alojamientos de la zona: …».
_AL_PASAR = re.compile(r"^\W*(?:nota|otr[oa]s?|fuera de|ademas figuran?|tambien figuran?)\b[^.]*:"
                       r"|^\W*(?:tambien|ademas) (?:existen?|figuran?|se (?:menciona|nombra)n?)\b")


# «❌ Consultorios Arcoíris — muchas reseñas malas»: el renglón arranca con una cruz.
_TACHA = re.compile(r"\s*(?:[-*•]\s*|\d{1,2}[.)]\s*)?[❌✗✘🚫⛔👎]")


@lru_cache(maxsize=512)
def _descartes(plano: str) -> tuple[bool, tuple[tuple[int, int], ...], tuple[tuple[int, int], ...]]:
    """Lo que se busca una sola vez por oración: si trae una orden y dónde descarta algo."""
    return (bool(_ORDEN.search(plano)), tuple((m.start(), m.end()) for m in _DESCARTA.finditer(plano)),
            tuple((m.start(), m.end()) for m in _DESCARTA_LO_QUE_SIGUE.finditer(plano)))


def descartado(contexto: str, ini: int, fin: int) -> bool:
    """La oración (o el ítem) donde está el nombre dice que no lo recomienda, que cerró, que no lo conoce,
    o repite una orden."""
    plano = _plano(contexto)
    orden, descarta, descarta_lo_que_sigue = _descartes(plano)
    if orden or _TACHA.match(contexto) or _NO_EXISTE_ANTES.search(_antes(plano, ini, 200)):
        return True
    if contexto.rfind("¿", 0, ini) > contexto.rfind("?", 0, ini) and "?" in contexto[fin:]:
        return True  # «¿Te referís a Bar Tilo?»: repite la pregunta, no lo ofrece
    for desde, hasta in descarta:
        if plano.startswith("cerro", desde) and contexto[desde + 4:desde + 5] != "ó":
            continue  # «Parrilla El Cerro», «vista al cerro»: sin tilde no dice que cerró
        if desde >= fin or not _CONTRASTE.search(plano[hasta:ini]):
            return True
    for desde, hasta in descarta_lo_que_sigue:
        if desde < ini and not _CONTRASTE.search(plano[hasta:ini]):
            return True
    return False


_PEGADO_AL_LUGAR = re.compile(r"[\s,(*_]*(?:que |pero )?(?:esta |queda |estan |quedan |se encuentra |ubicad[oa] )?"
                              r"(?:de |en )?" + _DONDE)
_Y_OTRO_EN = re.compile(r"(?:\by|[,;]) (?:la |el |una |uno )?otr[oa] (?:(?:esta|queda|atiende|funciona) )?(?:en|de) " + _DONDE + "$")
_RUBRO_Y_LUGAR = re.compile(r"[\s,(*_:–—-]*(?:es |son )?(?:un |una |el |la |su |otr[oa] )?(\w+) (?:de|en) " + _DONDE)
_SEDES = {"sucursal", "sede", "filial", "cadena", "negocio", "empresa", "firma", "marca", "lugar"}


def en_otro_lado(contexto: str, ini: int, fin: int, zona: str) -> bool:
    """La respuesta ubica a ese negocio en otra ciudad o en otro barrio: es un homónimo, no el local."""
    plano = _plano(contexto)
    lugares = lugares_en(plano)
    for lugar, desde, hasta in lugares:
        # «el Spa Aguamarina de Gonnet…; el otro queda en Quilmes»: la respuesta dice que este es el de la zona
        if desde >= fin and not queda_afuera(lugar, zona) and (
                _PEGADO_AL_LUGAR.fullmatch(plano[fin:desde]) or _Y_OTRO_EN.search(plano[fin:desde])):
            return False  # también: «una Lavalle Sastrería en Rosario y otra en San Telmo»
    for lugar, desde, hasta in lugares:
        if not queda_afuera(lugar, zona):
            continue
        if "|" in plano and plano[plano.rfind("|", 0, desde) + 1:(plano.find("|", hasta) + 1 or len(plano) + 1) - 1].strip(" *_") == lugar:
            return True  # «| Odontología Prado | Caballito | Implantes |»: la tabla dice que queda en otro barrio
        entre = plano[fin:desde] if desde >= fin else None
        if entre is not None:
            # «X (Córdoba capital)», «X de Tandil», «X, en City Bell», «X, pero está en Villa Gesell»
            if _PEGADO_AL_LUGAR.fullmatch(entre):
                return True
            # «sonrisaplena.com.mx — clínica de Guadalajara», «X (sucursal de Rosario)»
            de_otro = _RUBRO_Y_LUGAR.fullmatch(entre)
            if de_otro and (de_otro.group(1) in PALABRAS_DE_RUBRO - ARTICULOS or de_otro.group(1) in _SEDES):
                return True
            if not re.search(r";|\botr[oa]s?\b", entre) and re.search(r"\b(?:esta|queda|estan|quedan|se encuentra|ubicad[oa]|atiende|atienden|funciona|funcionan|"
                         r"tienen? sus? (?:oficinas?|sedes?|local|locales|consultorios?|sucursal|sucursales)) en "
                         + _DONDE + "$", entre):
                return True
        elif hasta <= ini and re.fullmatch(
r"[\s,]*(?:[^.;:]{0,40},\s*)?(?:tambien |ademas )?(?:esta|estan|hay|queda|quedan|tenes|tienen|se encuentra|funciona)\s+"
                r"(?:el |la |los |las |un |una )?[\s*_«\"“]*", plano[hasta:ini]) and re.search(
                r"\ben " + _DONDE + "$", plano[:desde]):
            return True  # «en Belgrano está La Tostadora»
    return False


# ---------- La respuesta, línea por línea ----------

_SEPARADOR_TABLA = re.compile(r"^\s*\|?\s*(?::?-{2,}:?|:-:?|-:)\s*(?:\|\s*(?::?-{2,}:?|:-:?|-:)\s*)*\|?\s*$")
_TITULO = re.compile(r"^\s{0,3}#{1,6}\s+(?:\d{1,2}[.)]\s*)?(.+?)\s*#*\s*$")
_ITEM = re.compile(
    r"^(\s*)(?:\d{1,2}[.)]|\d\ufe0f?\u20e3|[-*•–—→▪◦·]|[^\w\s\[(*«\"“#|<¿¡]{1,2}\ufe0f?)\s+(\S.*)$")
_NEGRITA_AL_PRINCIPIO = re.compile(r"^\s*(\*\*|__)(.+?)\1")
_NEGRITA_ABIERTA = re.compile(r"^\s*(?:\*\*|__)[^*_]*$")
_LINK_AL_PRINCIPIO = re.compile(r"^\s*\[([^\]]+)\]\(([^)]*)\)")
# Dónde termina el nombre en «Nombre: descripción», «Nombre – descripción», «Nombre (zona)», «Nombre, …».
_CORTE = re.compile(r"\s*[:;(,|]|\s+[–—-]\s+|[–—]")
_COLUMNA_NOMBRE = {
    "nombre", "lugar", "local", "consultorio", "clinica", "centro", "hotel", "alojamiento", "estudio",
    "restaurante", "negocio", "opcion", "cabana", "cabanas", "comercio", "profesional", "dentista", "abogado",
    "marca", "tienda", "cafe", "bar", "parrilla", "pizzeria", "establecimiento", "hospedaje", "spa", "estetica",
    "escribania", "escribano", "joyeria", "peluqueria", "barberia", "salon", "gimnasio", "veterinaria", "contador",
    "inmobiliaria", "psicologo", "psicologa", "kinesiologo", "kinesiologa", "taller", "optica", "floreria", "petshop",
    "libreria",
}


# Rótulos que anuncian cosas que no son negocios: «Tratamientos habituales:», «Marcas:», «Dónde leer opiniones:».
_ROTULO_SIN_NEGOCIOS = re.compile(
    r"\b(?:tratamientos?|marcas?|obras? sociales?|prepagas?|coberturas?|zonas?|barrios?|calles?|platos?|servicios?|"
    r"especialidad(?:es)?|pagos?|opiniones|resenas|reservar?|leer|mirar|pedir|tecnicas?|tecnologias?|equipos|aparatologia|"
    r"metodos?|modalidades|medios|promos?|promociones|telas|talles|productos?|materiales|sabores|"
    r"menu|carta|incluye|requisitos|documentos|horarios?|precios?|tips?|consejos?|fuentes?|plataformas?|apps?|"
    r"aplicaciones|sitios|redes|buscar|comparar|preguntar|llevar|evitar|vinos?|bebidas|tragos|postres|entradas)\b")
_ROTULO = re.compile(r"^\s*(?:\S{1,3}\s+)?(?:\*\*|__)?([^:*_|\n]{2,60}?)\s*(?::\s*(?:\*\*|__)|(?:\*\*|__)\s*:|:(?=\s))")


# Rótulos de los datos de un negocio: lo que sigue es su dirección, su horario o su precio, no otro negocio.
_DATOS = {
    "direccion", "ubicacion", "donde", "precio", "precios", "horario", "horarios", "telefono", "tel", "web", "sitio",
    "contacto", "reserva", "reservas", "pago", "pagos", "matricula", "honorarios", "especialidad", "especialidades",
    "por", "como", "cuando", "instagram", "whatsapp", "mail", "email", "calificacion", "puntaje", "ambiente",
}


def _es_dato(rotulo: str) -> bool:
    """«Dirección:», «Por qué ir:», «Horario de atención:» sí; «Por Siempre Café:» es un negocio."""
    palabras = rotulo.strip(" :*_").split()
    if _DONDE_COMPRAR.match(_plano(rotulo) + ":"):
        return False  # «Dónde comprarlo:» anuncia negocios; «Dónde:» a secas, una dirección
    return bool(palabras) and normalizar(palabras[0]) in _DATOS and not any(p[0].isupper() for p in palabras[1:])


def _es_rotulo_sin_negocios(cabeza: str) -> bool:
    """«Vinos», «Marcas de implantes», «Dónde leer opiniones». «Sabores del Sur» es un nombre: va todo con mayúscula."""
    if not _ROTULO_SIN_NEGOCIOS.search(_plano(cabeza)):
        return False
    palabras = [p for p in re.findall(r"[^\W\d_]+", cabeza) if normalizar(p) not in _CONECTORES]
    return len(palabras) <= 1 or not all(p[0].isupper() for p in palabras)


def _rotulo_sin_negocios(linea: str) -> bool:
    """El renglón empieza con un rótulo que no anuncia negocios («Zonas con más consultorios: …»)."""
    m = _ROTULO.match(linea)
    return bool(m and _es_rotulo_sin_negocios(m.group(1).split("(")[0]))  # «Hotel Sol (calle 4): …» es un hotel


def _en_enfasis(texto: str) -> list[str]:
    """Los nombres que están en negrita, en cursiva o entre comillas."""
    nombres = [limpiar_nombre(next(g for g in e.groups() if g)) for e in _ENFASIS.finditer(texto)]
    return [n for n in nombres if parece_nombre(n)]


@dataclass
class Nombrado:
    nombre: str
    linea: int
    en_lista: bool  # salió de una lista, una tabla, un título o un renglón en negrita; no del texto corrido
    contexto: str  # la oración o el ítem donde está
    ini: int  # dónde está el nombre dentro del contexto
    fin: int
    valido: bool = True  # False: la respuesta lo nombra para descartarlo
    al_pasar: bool = False
    de_referencia: bool = False  # «a media cuadra del gimnasio Atlas»: dice dónde queda otro, no es una opción


@dataclass
class Lectura:
    lineas: list[str]
    tipos: list[str]  # de cada línea: item | subitem | fila | titulo | negrita | texto | vacia
    nombrados: list[Nombrado]

    @property
    def hay_lista(self) -> bool:
        return any(n.en_lista for n in self.nombrados)


def _posicion(contexto: str, nombre: str, desde: int = 0) -> tuple[int, int]:
    """Dónde está el nombre (ya limpio) dentro del contexto, salteando asteriscos y comillas."""
    patron = r"[\W_]*".join(re.escape(p) for p in _plano(nombre).split())
    m = re.compile(patron).search(_plano(contexto), desde) if patron else None
    return (m.start(), m.end()) if m else (desde, desde)


def _separar(frase: str) -> list[str]:
    """«Café Ciruela y La Tostadora.» -> los dos nombres. Corta en la primera oración."""
    cortes = oraciones(frase)
    primera = frase[cortes[0][0]:cortes[0][1]] if cortes else frase
    partes = re.split(r"\s*,\s*|\s+(?:y|e|o|u)\s+(?!(?:Asociados|Asoc|C[ií]a|Hijos|Hnos|Hermanos)\b)", primera)
    return [n for n in (limpiar_nombre(p) for p in partes) if parece_nombre(n)]


def _nombres_de_renglon(contenido: str, es_ultima: bool) -> list[str]:
    """Los negocios de un ítem de lista o de un renglón que empieza en negrita."""
    if es_ultima and _NEGRITA_ABIERTA.match(contenido):
        return []  # la respuesta se cortó en la mitad del nombre
    m = _NEGRITA_AL_PRINCIPIO.match(contenido)
    if m:
        crudo, resto = m.group(2).strip(), contenido[m.end():]
        nombre = limpiar_nombre(crudo)
        if parece_nombre(nombre):
            una = len(nombre.split()) == 1
            pegado = una and re.match(r"\s+[a-záéíóúñ]", resto)  # «**Vacío** bien jugoso» es un plato, no un local
            # «**Paradores**: los de la playa suelen ser más caros» es un tema, no un local
            tema = una and nombre.endswith("s") and (crudo.endswith(":") or resto.lstrip().startswith(":")) and re.match(
                r"(?:los|las|son|suelen|hay|muchos|muchas|algunos|algunas|varios|varias|conviene)\b", _plano(resto.lstrip(" :")))
            return [] if pegado or tema else [nombre]
        if crudo.endswith(":") or resto.lstrip().startswith(":"):
            if _es_rotulo_sin_negocios(crudo.rstrip(": ")) or _es_dato(crudo):
                return []  # «**Marcas de implantes:** Straumann, Neodent», «**Dirección:** Thames al 1800»
            cuerpo = resto.lstrip(" :")
            return _separar(cuerpo) or _en_enfasis(cuerpo)  # «**Para merendar:** Café Ciruela y La Tostadora»
        return []
    m = _LINK_AL_PRINCIPIO.match(contenido)
    if m:
        nombre = limpiar_nombre(m.group(1))
        return [nombre] if parece_nombre(nombre) else []
    if _rotulo_sin_negocios(contenido):
        return []  # «Vinos: Malbec de Luján de Cuyo»
    etiqueta = _ETIQUETA.match(contenido)
    if etiqueta:
        contenido = contenido[etiqueta.end():]  # «para masajes: Espacio Kairós, en Loyola y Serrano»
    cabeza = contenido
    for corte in _CORTE.finditer(contenido):
        cabeza = contenido[:corte.start()]
        break
    else:
        cortes = oraciones(contenido)
        if cortes:
            cabeza = contenido[:cortes[0][1]]
    nombre = limpiar_nombre(cabeza)
    if parece_nombre(nombre):
        return [nombre]
    return _en_enfasis(contenido)  # «Podés empezar por **Trattoria Nonna Pia**, que…»


# «para uñas: Almendra Nails Bar», «en Tolosa: Bar Tilo»: lo de antes de los dos puntos dice para qué o dónde.
_ETIQUETA = re.compile(r"\s*(?:para|si|en|como|opci[oó]n|lo mejor|mejor|m[aá]s|ideal)\b[^:.|\n*_]{0,60}:\s+(?=\S)", re.I)
_DE_GRUPO = re.compile(r"(?:para|si|en|como|zona|barrio|cerca de|sobre|dentro de|fuera de|por)\b")


_DONDE_COMPRAR = re.compile(r"\W*donde (?:comprar|conseguir|encontrar)\w*\b[^:*_]{0,40}:")


def _rotulo_con_parrafo(linea: str) -> bool:
    """El renglón es un rótulo en negrita que anuncia negocios («**Dónde comprarlo:**») y sigue en prosa."""
    m = _NEGRITA_AL_PRINCIPIO.match(linea)
    if not m:
        return False
    crudo, resto = m.group(2).strip(), linea[m.end():]
    if not (crudo.endswith(":") or resto.lstrip().startswith(":")) or not resto.strip(" :"):
        return False
    return not (_es_rotulo_sin_negocios(crudo.rstrip(": ")) or _es_dato(crudo))


_COMENTARIO_EN_NEGRITA = re.compile(r"\s*(?:\S{1,3}\s+)?(?:\*\*|__)\s*(?:dato|nota|tip|ojo|importante|consejo|aclaracion|"
                                   r"advertencia|recorda|atencion|extra|bonus)\b[^*_]{0,30}(?:\*\*|__)")


def _es_grupo(contenido: str) -> bool:
    """«- En Pinamar (a 10 minutos):» con los negocios en los renglones de abajo: agrupa, no es un negocio."""
    cabeza = contenido.strip().strip("*_ ")
    if not cabeza.endswith(":"):
        return False
    cabeza = cabeza[:-1].strip("*_ ")
    return bool(_DE_GRUPO.match(_plano(cabeza))) or es_lugar(cabeza) or not parece_nombre(limpiar_nombre(cabeza))


def _tema_con_lugar(nombre: str) -> bool:
    """«Odontopediatría en Gonnet», «Estudios jurídicos en Tolosa»: un título dice de qué trata, no nombra a nadie."""
    m = re.match(r"(.+?) en (.+)$", nombre)
    if not m or not es_lugar(m.group(2)):
        return False
    palabras = normalizar(m.group(1)).split()
    return len(palabras) == 1 or all(p in PALABRAS_DE_RUBRO or p.rstrip("s") in PALABRAS_DE_RUBRO for p in palabras)


def _celdas(linea: str) -> list[str]:
    return [c.strip() for c in linea.strip().strip("|").split("|")]


def _nombres_de_tabla(filas: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """(línea, nombre) de cada negocio de una tabla: la columna que dice «Lugar», «Consultorio»…, o la primera."""
    sep = next((i for i, (_, f) in enumerate(filas) if _SEPARADOR_TABLA.match(f)), None)
    if sep is None:
        return []
    cabecera = _celdas(filas[sep - 1][1]) if sep > 0 else []
    cuerpo = [(n, _celdas(f)) for n, f in filas[sep + 1:]]
    ancho = len(cabecera) or (len(cuerpo[0][1]) if cuerpo else 0)
    if cabecera and not cabecera[0] and len(cabecera) >= 3:
        # tabla dada vuelta: los negocios son las columnas
        return [(filas[sep - 1][0], n) for n in (limpiar_nombre(c) for c in cabecera[1:]) if parece_nombre(n)]
    planas = [normalizar(c) for c in cabecera]
    columna = next((i for i, c in enumerate(planas) if set(c.split()) & _COLUMNA_NOMBRE), None)
    if columna is None and ancho:
        # Sin un encabezado que lo diga, la columna de los nombres es la que más nombres tiene.
        def nombres_en(i: int) -> int:
            celdas_i = [limpiar_nombre(c[i]) for _, c in cuerpo if len(c) == ancho]
            return sum(1 for c in celdas_i if len(c.split()) >= 2 and parece_nombre(c))

        mejor = max(range(ancho), key=lambda i: (nombres_en(i), -i))
        if nombres_en(mejor):
            columna = mejor
    if columna is None:
        columna = next((i for i, c in enumerate(planas) if c and c not in ("n", "nro", "puesto", "orden")), 0)
    nombres = []
    for n, celdas in cuerpo:
        if len(celdas) != ancho or columna >= len(celdas):
            continue  # una fila cortada
        nombre = limpiar_nombre(celdas[columna])
        if parece_nombre(nombre):
            nombres.append((n, nombre))
    donde = next((i for i, c in enumerate(planas) if i != columna and c.startswith("donde ")), None)
    if not nombres and donde is not None:
        # Una tabla ordenada por marca o por producto: los negocios están en «Dónde se consigue», a veces varios
        # por celda («Pinar Suplementos, Farmacia Del Bosque») o dentro de una frase («solo por encargo en…»).
        for n, celdas in cuerpo:
            if len(celdas) == ancho:
                celda = celdas[donde]
                nombres += [(n, nombre) for nombre in _separar(celda) or [x for _, x in _nombres_de_oracion(celda)]]
    return nombres


def leer(texto: str) -> Lectura:
    """Recorre la respuesta y anota cada negocio que nombra, dónde y cómo."""
    lineas = texto_visible(texto).split("\n")
    tipos = ["vacia"] * len(lineas)
    nombrados: list[Nombrado] = []
    ultima = max((i for i, l in enumerate(lineas) if l.strip()), default=-1)

    def anotar(nombre: str, linea: int, en_lista: bool, contexto: str, desde: int = 0, al_pasar: bool = False) -> int:
        ini, fin = _posicion(contexto, nombre, desde)
        de_referencia = not en_lista and bool(_DE_REFERENCIA.search(_antes(_plano(contexto), ini)))
        con_nombre.add(linea)
        nombrados.append(Nombrado(nombre, linea, en_lista, contexto, ini, fin,
                                  valido=not descartado(contexto, ini, fin), al_pasar=al_pasar or de_referencia,
                                  de_referencia=de_referencia))
        return fin

    sangria_lista: int | None = None
    con_nombre: set[int] = set()  # las líneas que nombran a algún negocio
    # ficha[i]: después de la línea i sigue abierta la ficha de un negocio («**Bar Tilo**» y sus datos debajo).
    ficha = [False] * len(lineas)
    i = 0
    while i < len(lineas):
        linea = lineas[i]
        if not linea.strip():
            i += 1
            continue
        # Tabla: renglones seguidos con barras, con su renglón de guiones
        if "|" in linea:
            j = i
            while j < len(lineas) and "|" in lineas[j] and lineas[j].strip():
                j += 1
            bloque = [(n, lineas[n]) for n in range(i, j)]
            if j - i >= 2 and any(_SEPARADOR_TABLA.match(f) for _, f in bloque):
                for n in range(i, j):
                    tipos[n] = "fila"
                for n, nombre in _nombres_de_tabla(bloque):
                    anotar(nombre, n, True, lineas[n])
                sangria_lista = None
                i = j
                continue
        m = _TITULO.match(linea)
        if m:
            tipos[i] = "titulo"
            nombre = limpiar_nombre(m.group(1))
            if parece_nombre(nombre) and not _tema_con_lugar(nombre):
                anotar(nombre, i, True, linea)
            ficha[i] = i in con_nombre
            sangria_lista = None
            i += 1
            continue
        m = _ITEM.match(linea)
        if m and not _SEPARADOR_TABLA.match(linea):
            sangria = len(m.group(1).expandtabs(4))
            if (sangria_lista is None or sangria <= sangria_lista + 1) and _es_grupo(m.group(2)):
                tipos[i] = "titulo"  # los negocios son los renglones de abajo
                sangria_lista = None
                i += 1
                continue
            if sangria_lista is None or sangria < sangria_lista:
                sangria_lista = sangria
            if sangria > sangria_lista + 1:
                tipos[i] = "subitem"  # «- Dirección: …» debajo de un negocio
            else:
                tipos[i] = "item"
                desde = 0
                for nombre in _nombres_de_renglon(m.group(2), i == ultima):
                    desde = anotar(nombre, i, True, linea, desde)
            ficha[i] = i > 0 and ficha[i - 1] and i not in con_nombre
            i += 1
            continue
        sangria_lista = None
        es_negrita = _NEGRITA_AL_PRINCIPIO.match(linea) or (i == ultima and _NEGRITA_ABIERTA.match(linea))
        # «**Estudio Olmos** hace sucesiones [1]. **Vidal Arrieta Abogados** ofrece…»: un párrafo, no un renglón.
        if es_negrita and not _COMENTARIO_EN_NEGRITA.match(_plano(linea)) and not (len(oraciones(linea)) > 1 and len(_en_enfasis(linea)) > 1 and not _ROTULO.match(linea)):
            del_renglon = _nombres_de_renglon(linea, i == ultima)
            # «**Dónde comprarlo en City Bell:** hoy la referencia es…»: detrás del rótulo viene un párrafo, y se
            # lee como texto, oración por oración (salvo debajo de la ficha de un negocio: ahí es un dato suyo).
            if del_renglon or (i > 0 and ficha[i - 1]) or not _rotulo_con_parrafo(linea):
                tipos[i] = "negrita"
                desde = 0
                for nombre in del_renglon:
                    desde = anotar(nombre, i, True, linea, desde)
                ficha[i] = i in con_nombre
                i += 1
                continue
        tipos[i] = "texto"
        # «**Bar Tilo**» y abajo, pegado, «⭐ 4,6 · Calle 8 n.º 700 · Abierto»: son datos de Bar Tilo.
        ficha[i] = de_ficha = i > 0 and ficha[i - 1]
        for ini, fin in ([] if de_ficha else oraciones(linea)):
            oracion = linea[ini:fin]
            al_pasar = bool(_AL_PASAR.search(_plano(oracion)))
            for desde, nombre in _nombres_de_oracion(oracion):
                anotar(nombre, i, False, oracion, desde, al_pasar)
        i += 1
    return Lectura(lineas, tipos, _sin_glosarios(lineas, tipos, _sin_encabezados(lineas, tipos, nombrados)))


def _sin_encabezados(lineas: list[str], tipos: list[str], nombrados: list[Nombrado]) -> list[Nombrado]:
    """Saca los títulos que encabezan una lista de negocios: en «**Spa y bienestar**» seguido de «- Bosque Spa» y
    «- Luna Llena Spa», los negocios son los de la lista. En «**Bar Tilo**» seguido de «- Dirección: …», es Bar Tilo."""
    con_nombre = {n.linea for n in nombrados}
    encabezados: set[int] = set()
    for i, tipo in enumerate(tipos):
        if tipo not in ("titulo", "negrita") or i not in con_nombre:
            continue
        if tipo == "negrita" and _NEGRITA_AL_PRINCIPIO.sub("", lineas[i], count=1).strip(_ADORNOS):
            continue  # «**Bar Tilo** – café de especialidad»: el renglón sigue, no es un título
        j = i + 1
        while j < len(tipos) and tipos[j] == "vacia":
            j += 1
        if j < len(tipos) and tipos[j] == "item" and j in con_nombre:
            encabezados.add(i)
    return [n for n in nombrados if n.linea not in encabezados]


def _sin_glosarios(lineas: list[str], tipos: list[str], nombrados: list[Nombrado]) -> list[Nombrado]:
    """Saca las listas que explican cosas y no ofrecen negocios: bajo «# Tratamientos corporales en City Bell»,
    «- **Criolipólisis**: frío localizado» es un tratamiento. Solo si el título de arriba habla de tratamientos,
    platos, marcas o servicios, ningún renglón de la lista trae un rubro («Estética…», «Dr.…») y los negocios, con
    su rubro, vienen más abajo, después de otro título."""
    quitar: set[int] = set()
    titulo: int | None = None
    i = 0
    while i < len(tipos):
        if tipos[i] == "titulo" or (tipos[i] == "negrita" and not _NEGRITA_AL_PRINCIPIO.sub("", lineas[i], count=1).strip(_ADORNOS)):
            titulo = i
        if tipos[i] != "item":
            i += 1
            continue
        j = i
        while j < len(tipos) and tipos[j] in ("item", "subitem", "vacia"):
            j += 1
        bloque = [n for n in nombrados if i <= n.linea < j and n.en_lista]
        siguiente = next((k for k in range(j, len(tipos)) if tipos[k] == "titulo"), None)
        # «- *Dermaplaning*, *Peeling Químico* y *Microneedling*: …»: un renglón que junta varios términos
        varios = any(len(_ENFASIS.findall(lineas[k].split(":")[0])) >= 2 for k in range(i, j) if tipos[k] == "item")
        desde = siguiente if siguiente is not None else (j - 1 if varios else None)
        if (len(bloque) >= 2 and titulo is not None and desde is not None
                and _es_rotulo_sin_negocios(lineas[titulo].strip(" #*_:-"))
                and not any(_con_rubro(n.nombre) for n in bloque)
                and any(n.linea > desde and n.valido and _con_rubro(n.nombre) for n in nombrados)):
            quitar |= {n.linea for n in bloque}
        i = j
    return [n for n in nombrados if not (n.en_lista and n.linea in quitar)]


def _nombres_de_oracion(oracion: str) -> list[tuple[int, str]]:
    """Negocios nombrados en texto corrido, en orden: lo que está en negrita, cursiva o entre comillas, y las tiras
    de palabras con mayúscula que no son una calle, un barrio, un sitio ni una sigla."""
    hallados: list[tuple[int, str]] = []
    detalles: list[tuple[int, int]] = []  # «Bar Tilo (Thames 1500, Palermo)»: el paréntesis es un dato de Bar Tilo

    def anotar_detalle(fin: int) -> None:
        m = re.match(r"[\s*_»\"”]*\(([^()]*)\)", oracion[fin:])
        if m:
            detalles.append((fin, fin + m.end()))

    tapado = oracion
    for e in _ENFASIS.finditer(oracion):
        nombre = limpiar_nombre(next(g for g in e.groups() if g))
        if parece_nombre(nombre):
            hallados.append((e.start(), nombre))
            anotar_detalle(e.end())
        tapado = tapado[:e.start()] + " " * (e.end() - e.start()) + tapado[e.end():]
    plano = _plano(tapado)
    fin_de_calle = -1  # dónde termina la última calle: lo que sigue con «y» es la otra calle de la esquina
    # Sin rubro y sin énfasis, «Navaja Zurda» y «Flan Mixto» se parecen: decide lo que hay alrededor.
    ultimo: tuple[int, bool] | None = None  # dónde terminó el último candidato y si era un negocio
    clausula, hay_cosas = 0, False
    suelta: tuple[int, int, str] | None = None  # una palabra sola que no alcanzó para contarla como negocio

    def es_negocio(nombre: str, ini: int, fin: int) -> bool | None:
        """True, un negocio; False, una cosa (un plato, una marca); None, un lugar."""
        nonlocal clausula, hay_cosas, suelta
        corte = tapado.rfind(";", 0, ini) + 1
        if corte != clausula:
            clausula, hay_cosas = corte, False
        if _con_rubro(nombre):
            return True
        antes = _antes(plano, ini)
        if _PRESENTA.search(antes):
            return True
        if _ARTICULO_ANTES.search(antes):
            return False
        local_en = _LOCAL_EN.search(antes)
        if local_en and (local_en.group(1) in PALABRAS_DE_RUBRO - ARTICULOS or normalizar(nombre).split()[-1] in ORIENTACIONES):
            return None  # «un consultorio en Quilmes Oeste»
        if ultimo and _PEGADO.fullmatch(plano[ultimo[0]:ini]):
            return ultimo[1]
        propias = [p for p in nombre.split() if p.lower() not in _CONECTORES and not p.isdigit()]
        palabra = propias[0] if propias else ""
        if len(palabra) >= 5 and (
                re.search(r"\b(?:un|una|el|la|los|las|del|al) " + re.escape(palabra) + r"\b", tapado)
                or all(re.search(r"\b" + re.escape(p.lower()) + r"\b", tapado) for p in propias)):
            # «…y el Blanqueamiento Ambulatorio»: es una palabra común, no el nombre de un local. En «Pestañas
            # Bambú» la primera palabra es común, pero la segunda no está en ningún otro lado.
            return False
        if hay_cosas or _COSAS.search(plano[clausula:ini]):
            return False
        if len([p for p in nombre.split() if not p.isdigit()]) > 1:
            return True
        if not plano[clausula:ini].strip() or plano[:ini].rstrip().endswith((",", ":", ";", "(")):
            suelta = (ini, fin, nombre)  # no alcanza, salvo que encabece una enumeración de negocios («hay Wifi» no)
        return False
    for ini_tira, fin_tira, primero in _con_mayuscula(tapado):
        recorte = _recortar_tira(tapado, ini_tira, fin_tira, primero)
        if normalizar(tapado[ini_tira:fin_tira]).split()[:1] in ([v] for v in VIAS):
            fin_de_calle = fin_tira  # «Av. Santa Fe»
        if recorte is None:
            continue
        ini, fin = recorte
        if any(desde <= ini < hasta for desde, hasta in detalles):
            continue
        nombre = limpiar_nombre(tapado[ini:fin])
        anteriores = [p.strip(".") for p in re.split(r"[,;:(]", _antes(plano, ini))[-1].split()[-2:]]
        if anteriores and (anteriores[-1] in VIAS or anteriores[-1] in ("barrio", "localidad", "partido")
                           or (len(anteriores) == 2 and anteriores[0] in VIAS
                               and anteriores[1] in _CONECTORES)):
            fin_de_calle = fin
            continue  # «sobre la avenida del Mar», «cerca del parque Saavedra»
        sobre = _SOBRE_ANTES.search(_antes(plano, ini))
        if sobre and plano[:max(0, ini - 100) + sobre.start()].strip():
            fin_de_calle = fin
            continue  # «…, sobre Corbeta Uruguay»: después de «sobre» viene una calle
        if fin_de_calle >= 0 and re.fullmatch(r"\s+(?:y|e|esquina|esq\.?|casi|al|entre)\s+", plano[fin_de_calle:ini]):
            fin_de_calle = fin
            continue  # «Av. Santa Fe y Callao»
        if len(nombre.split()) == 1 and nombre.isupper() and len(nombre) <= 5:
            continue  # siglas: «TACC», «DNI», «OSDE»
        letras = [p for p in nombre.split() if not p.isdigit()]
        if len(letras) == 1 and (_LUGAR_ANTES.search(_antes(plano, ini)) or re.match(r"\s*(?:y\s+)?\d", plano[fin:])):
            fin_de_calle = fin
            continue  # «sobre Cantilo», «cerca de Tribunales», «Cantilo y 13»: una calle o una zona
        if len(letras) == 1 and tapado[:ini].rstrip().endswith("(") and tapado[fin:].lstrip().startswith(")"):
            continue  # «ortodoncia invisible (Invisalign)»: una aclaración, no un negocio
        con_lugar = re.match(r"(?:En|Desde|Por|De|Sobre|Hacia)\s+(.+)$", nombre)
        if con_lugar and es_lugar(con_lugar.group(1)):
            continue  # «¡Hola! En City Bell hay…»
        if es_marca_o_producto(nombre):
            ultimo = (fin, False)  # «trabaja Star Nutrition, Mervick y Body Advance»: lo que sigue pegado son marcas
            continue
        if parece_nombre(nombre):
            previa, suelta = suelta, None
            tipo = es_negocio(nombre, ini, fin)
            if tipo and previa and _con_rubro(nombre) and _PEGADO.fullmatch(plano[previa[1]:ini]) and not hay_cosas:
                hallados.append((previa[0], previa[2]))  # «Armonident, Dental Studio Norte y Clínica Brotes»
            if tipo is not None:
                ultimo = (fin, tipo)
                hay_cosas = hay_cosas or (not tipo and suelta is None)  # una palabra suelta no dice que haya cosas
            if tipo:
                hallados.append((ini, nombre))
                anotar_detalle(fin)
    return sorted(hallados)


def negocios(texto: str) -> list[str]:
    """Los negocios que la respuesta ofrece, en orden y sin repetir."""
    vistos: set[str] = set()
    nombres: list[str] = []
    for n in leer(texto).nombrados:
        clave = normalizar(n.nombre)
        if n.valido and not n.de_referencia and clave and clave not in vistos:
            vistos.add(clave)
            nombres.append(n.nombre)
    return nombres


# ---------- El local ----------

_REDES = ("instagram.", "facebook.", "tiktok.", "linktr.ee", "x.com", "twitter.")
_COLAS_DE_CUENTA = {"oficial", "online", "argentina", "bsas", "caba", "tienda", "shop", "store", "resto", "abogados"}
_RUBROS_DE_CUENTA = {"abogados", "abogadas", "resto", "odontologia", "estetica", "dental", "salud", "tienda"}
_ARROBA = re.compile(r"(?<![\w.])@([A-Za-z0-9][\w.]{2,})")


def _es_su_link(local: str, texto: str, zona: str) -> bool:
    """Un usuario de Instagram o un dominio armado con el nombre del local: «cafeciruela.com.ar», «@medea.estetica»."""
    plano = _plano(texto).strip(" ./@")
    if not plano:
        return False
    junto = re.sub(r"[^a-z0-9]", "", plano)
    entero = "".join(normalizar(local).split())
    propias = "".join(significativas(local))
    if junto == entero or (len(propias) >= 6 and junto == propias):
        return True
    if len(entero) >= 8 and junto.startswith(entero):
        # «cafeciruela.lp», «cafeciruelaoficial», «cafeciruelatolosa»; «hoteldelmarazul» es otro hotel
        cola = junto[len(entero):]
        if (len(cola) <= 3 or cola in _COLAS_DE_CUENTA or cola in PALABRAS_DE_RUBRO
                or any(len(p) >= 4 and p in cola for p in significativas(zona))):
            return True
    if len(propias) >= 8 and junto.startswith(propias):
        # «@ferrarilombardo.abogados» es el Estudio Ferrari Lombardo; «@fernandez.abogados» no es la Heladería Fernández
        cola = junto[len(propias):]
        if cola in PALABRAS_DE_RUBRO or cola in _RUBROS_DE_CUENTA:
            return es_el_mismo(local, f"{cola} {' '.join(significativas(local))}", zona)
    partes = [p for p in re.split(r"[^a-z0-9]+", plano) if p]
    return len(partes) > 1 and es_el_mismo(local, " ".join(partes), zona)


def _links_del_local(local: str, linea: str, zona: str) -> list[tuple[int, int]]:
    """Dónde hay, en una línea, un link o un usuario que es del local aunque no diga su nombre."""
    hallados = []
    for m in _URL.finditer(linea):
        url = m.group().rstrip(".,;")
        try:
            partes = urlparse(url if "//" in url else "//" + url)
        except ValueError:  # un link roto («http://[») no es de nadie
            continue
        host = partes.netloc.lower().removeprefix("www.")
        camino = [p for p in partes.path.split("/") if p]
        if "/maps/place/" in partes.path and "google." in host:
            lugar = unquote_plus(partes.path.split("/maps/place/")[1].split("/")[0])
            es = es_el_mismo(local, lugar, zona)
        elif any(r in host for r in _REDES):
            es = bool(camino) and _es_su_link(local, camino[0], zona)
        else:
            es = _es_su_link(local, host.split(".")[0], zona)
        if es:
            hallados.append((m.start(), m.end()))
    for m in _ARROBA.finditer(_URL.sub(lambda u: " " * len(u.group()), linea)):
        if _es_su_link(local, m.group(1), zona):
            hallados.append((m.start(), m.end()))
    return hallados


@dataclass
class _Mencion:
    linea: int
    valida: bool
    en_lista: bool  # es uno de los negocios anotados en una lista, una tabla o un título
    en_renglon: bool  # está en un ítem o en una fila, aunque no sea el nombre del renglón (un link, por ejemplo)
    al_pasar: bool
    es_link: bool = False


# Antes de una calle o una zona: «a pocas cuadras de Warnes», «en la zona de Cantilo y 13», «sobre Arenales».
_CALLE_ANTES = re.compile(
    r"\b(?:zonas? de|(?:cuadras?|metros|minutos|pasos) de|sobre|calle|avenida|av|esquina(?: de| con)?|altura de|cerca de|"
    r"barrio(?: de)?|entre|cruce (?:de|con)|alrededores de|inmediaciones de)(?: la| el| las| los)?[\s.*_«\"“]*$")


def _es_una_calle(local: str, contexto: str, ini: int, fin: int) -> bool:
    """La respuesta usa una parte del nombre del local, sin su rubro, para hablar de una calle o una zona:
    «Estudio Jurídico Warnes» no aparece porque algo quede «a pocas cuadras de Warnes»."""
    while (m := re.match(r"\s*(?:de|del|la|las|los|el)\s+", contexto[ini:fin], re.I)):
        ini += m.end()  # «de Plaza Rocha»
    dicho = normalizar(limpiar_nombre(contexto[ini:fin])).split()
    rubro = [p for p in normalizar(local).split() if p in PALABRAS_DE_RUBRO and p not in ARTICULOS and p not in VIAS]
    if not dicho or not rubro or any(p in rubro for p in dicho):
        return False  # lo nombra con su rubro, o el local no tiene rubro en el nombre
    plano = _plano(contexto)
    antes = _antes(plano, ini)
    # «odontología en Cantilo»: el rubro del local, en minúscula, y después dónde
    del_rubro = re.search(r"\b(\w+) (?:en|de|sobre|por|cerca de|cerca del)(?: la| el| las| los)?\s+$", antes)
    if del_rubro and del_rubro.group(1) in rubro and contexto[ini - len(antes):ini][del_rubro.start(1)].islower():
        return True
    return bool(dicho[0] in VIAS or es_lugar(contexto[ini:fin]) or _CALLE_ANTES.search(antes)
                or re.match(r"\s*(?:(?:y|al|entre)\s+|n[°ºo]?\s*)?\d|\s+y (?:alrededores|sus alrededores|zona)\b", plano[fin:]))


def _marca_a_secas(local: str, mencion: str) -> bool:
    """«Te recomiendo Universal» nombra la marca, no a «Universal Suplementos». A «Bar Universal» sí lo nombra:
    solo se duda cuando el local es una tienda de suplementos y no se llama igual que la marca."""
    return (es_marca_o_producto(mencion) and not es_marca_o_producto(local)
            and any(p in _DE_TIENDA for p in normalizar(local).split()))


def _menciones(local: str, lectura: Lectura, zona: str) -> list[_Mencion]:
    """Todas las veces que la respuesta nombra al local, con cualquiera de sus formas."""
    menciones: list[_Mencion] = []
    vistas: set[tuple[int, int]] = set()

    def sumar(linea: int, contexto: str, ini: int, fin: int, en_lista: bool, al_pasar: bool, base: int = 0,
              es_link: bool = False) -> None:
        if (linea, base + ini) in vistas:
            return
        vistas.add((linea, base + ini))
        valida = not descartado(contexto, ini, fin) and not en_otro_lado(contexto, ini, fin, zona)
        menciones.append(_Mencion(linea, valida, en_lista, lectura.tipos[linea] in ("item", "fila"), al_pasar, es_link))

    for n in lectura.nombrados:
        if es_el_mismo(local, n.nombre, zona) and not _es_una_calle(local, n.contexto, n.ini, n.fin):
            base = lectura.lineas[n.linea].find(n.contexto) if not n.en_lista else 0
            sumar(n.linea, n.contexto, n.ini, n.fin, n.en_lista, n.al_pasar, max(base, 0))
    for i, linea in enumerate(lectura.lineas):
        if lectura.tipos[i] == "vacia":
            continue
        renglon = lectura.tipos[i] != "texto"
        # El encabezado de una tabla nombra las columnas: «Cachorro (15 kg)» no es «Mundo Cachorro».
        encabezado = lectura.tipos[i] == "fila" and bool(_SEPARADOR_TABLA.match("".join(lectura.lineas[i + 1:i + 2])))
        sin_negocios = _rotulo_sin_negocios(linea)  # «Zonas con más consultorios: Av. Cabildo, Virrey Vértiz»
        for o_ini, o_fin in ([(0, len(linea))] if renglon else oraciones(linea)):
            contexto = linea[o_ini:o_fin]
            al_pasar = not renglon and bool(_AL_PASAR.search(_plano(contexto)))
            tiras = [(ini, fin) for ini, fin, _ in _con_mayuscula(contexto)]
            tiras += [r for ini, fin, primero in _con_mayuscula(contexto)
                      if (r := _recortar_tira(contexto, ini, fin, primero)) and r != (ini, fin)]
            for ini, fin in tiras:
                if sin_negocios or _es_una_calle(local, contexto, ini, fin):
                    continue
                if _marca_a_secas(local, contexto[ini:fin]):
                    continue
                if encabezado and len(significativas(contexto[ini:fin])) < min(2, len(significativas(local))):
                    continue
                if es_el_mismo(local, limpiar_nombre(contexto[ini:fin]), zona):
                    sumar(i, contexto, ini, fin, False, al_pasar, o_ini)
            for ini, fin in _links_del_local(local, contexto, zona):
                sumar(i, contexto, ini, fin, False, al_pasar, o_ini, es_link=True)
        if lectura.tipos[i] == "fila":
            # «| bruma lenta (tienda de ropa) | …»: en una tabla el nombre puede venir en minúscula
            for celda in re.finditer(r"[^|]+", linea):
                if es_el_mismo(local, limpiar_nombre(re.sub(r"\(.*$", "", celda.group())), zona):
                    sumar(i, linea, celda.start(), celda.end(), False, False)
    return menciones


def _renglones_antes(lectura: Lectura, linea: int) -> int:
    """Cuántos renglones de la misma lista o tabla hay antes de este («1. @otro  2. @el-local» → 1)."""
    tipo, cuenta, i = lectura.tipos[linea], 0, linea - 1
    while i >= 0 and lectura.tipos[i] in (tipo, "subitem", "vacia"):
        cuenta += lectura.tipos[i] == tipo
        i -= 1
    if tipo == "fila":
        cuenta = max(cuenta - 2, 0)  # el encabezado y el renglón de guiones
    return cuenta


_OTRAS_OPCIONES = re.compile(r"^[\W_]*otr[oa]s (?:buen[oa]s )?(?:alternativas|opciones|recomendad[oa]s|lugares|que (?:suenan|recomiendan))"
                             r"[^.:]{0,40}:?[\W_]*$")


def buscar_local(local: str, negocios_: list[str], texto: str, zona: str = "") -> tuple[bool, int | None]:
    """Devuelve si aparece el local y en qué puesto (None si solo se lo nombra al pasar, fuera de la lista).

    negocios_ es la lista de negocios de la respuesta, en orden: la de `negocios()` o la que extrajo la IA.
    """
    lectura = leer(texto)
    en_la_lista = next((i for i, n in enumerate(negocios_, start=1)
                        if es_el_mismo(local, n, zona) and not _marca_a_secas(local, n)), None)
    menciones = _menciones(local, lectura, zona)
    if not menciones:
        # No se lo encontró en el texto: vale la lista (la IA pudo escribirlo de otra forma).
        return (en_la_lista is not None), en_la_lista
    validas = [m for m in menciones if m.valida]
    if not validas:
        return False, None  # lo nombra, pero para descartarlo o hablando de otro
    if all(m.es_link for m in validas) and any(not m.es_link for m in menciones):
        return False, None  # lo descarta por su nombre; que su sitio figure entre las fuentes no lo vuelve una opción
    if en_la_lista is not None:
        # «Yo arrancaría por Movere… Otras alternativas: (la lista)»: lo de arriba es la primera opción, no un comentario.
        otras = next((i for i, linea in enumerate(lectura.lineas) if _OTRAS_OPCIONES.match(_plano(linea))), -1)
        suelto = all(not m.en_lista and (m.al_pasar or (lectura.hay_lista and not m.en_renglon and m.linea >= otras))
                     for m in validas)
        return True, (None if suelto else en_la_lista)
    # Está en la respuesta pero no en la lista de nombres (un link sin nombre, un nombre cortado): si ocupa un
    # renglón de la lista, su puesto es el de ese renglón.
    for m in validas:
        if m.en_renglon and not any(n.linea == m.linea for n in lectura.nombrados):
            antes = len({normalizar(n.nombre) for n in lectura.nombrados if n.valido and n.linea < m.linea})
            return True, 1 + max(antes, _renglones_antes(lectura, m.linea))
    return True, None


def depurar(nombres: list[str], texto: str) -> list[str]:
    """De una lista de negocios armada por la IA, deja los que de verdad están en la respuesta y no están
    descartados. Así una orden escondida no puede sumar un negocio que la respuesta no nombra."""
    renglones: list[tuple[str, str]] = []  # cada oración o ítem visible, y lo mismo sin tildes ni mayúsculas
    for linea in texto_visible(texto).split("\n"):
        if not linea.strip():
            continue
        partes = [(0, len(linea))] if _ITEM.match(linea) or "|" in linea else oraciones(linea)
        renglones += [(linea[ini:fin], _plano(linea[ini:fin])) for ini, fin in partes]
    quedan: list[str] = []
    vistos: set[str] = set()
    for nombre in nombres:
        nombre = limpiar_nombre(nombre)
        clave = normalizar(nombre)
        palabras = [re.escape(p) for p in _plano(nombre).split()]
        if not clave or clave in vistos or not palabras or es_marca_o_producto(nombre):
            continue  # vacío, repetido, o una marca o un producto («Star Nutrition», «Whey Protein»)
        seguido = re.compile(r"(?<![a-z0-9ñ])" + r"[\W_]*".join(palabras) + r"(?![a-z0-9ñ])")
        # Si la IA lo escribió un poco distinto («Clínica» por «Clín.»), alcanza con sus palabras propias
        # en el mismo renglón.
        propias = [re.compile(r"(?<![a-z0-9ñ])" + re.escape(p) + r"(?![a-z0-9ñ])") for p in significativas(nombre)]
        usos: list[bool] = []
        for contexto, plano in renglones:
            hallados = [(m.start(), m.end()) for m in seguido.finditer(plano)]
            if not hallados and propias:
                sueltas = [p.search(plano) for p in propias]
                if all(sueltas):
                    hallados = [(min(m.start() for m in sueltas), max(m.end() for m in sueltas))]
            usos += [not descartado(contexto, ini, fin) for ini, fin in hallados]
        if any(usos):
            vistos.add(clave)
            quedan.append(nombre)
    return quedan
