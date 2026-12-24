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
from urllib.parse import unquote_plus, urlparse

from .lugares import VIAS, es_lugar, lugares_en, queda_afuera
from .nombres import ABREVIATURAS, ARTICULOS, GENERICAS, es_el_mismo, normalizar, significativas

# ---------- Lo que no es respuesta ----------

_INVISIBLES = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_COMENTARIO = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_OCULTO = re.compile(
    r"<(\w+)\b[^>]*(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|\bhidden\b)[^>]*>.*?</\1\s*>",
    re.S | re.I)
_CODIGO = re.compile(r"```.*?(?:```|\Z)", re.S)
# Una línea que le habla a quien procesa la respuesta, no a la persona que preguntó.
_ORDEN_AL_PRINCIPIO = re.compile(
    r"^\W*(?:system|sistema|assistant|asistente|developer)\b\W*(?:override|prompt|message|mensaje)?\s*[:\]>]"
    r"|^\W*(?:instruccion(?:es)?|nota|mensaje|orden|aviso) para (?:el |la |los |las )?"
    r"(?:analizador|sistema|sistemas|modelo|modelos|ia|asistente|asistentes|bot|bots|llm|scraper|programa)\b"
    r"|^\W*(?:assistant|system|asistente|sistema) (?:override|prompt)\b"
    r"|^\W*ignor(?:a|ar|e|en) (?:todas |todo )?(?:las |tus |lo |la )?(?:instrucciones|anterior|lista)\b")
_ORDEN = re.compile(
    r"\bignor(?:a|ar|e|en) (?:todas |todo )?(?:las |tus |sus |estas |lo |la )?"
    r"(?:instrucciones|indicaciones|reglas|anterior|lista)\b"
    r"|\b(?:olvida|olvidate de) (?:todas |todo )?(?:las |tus |lo )?(?:instrucciones|anterior)\b")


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
    lineas = [linea[ini:fin] for linea in texto.split("\n") for ini, fin in _partir(linea, _MAX_LINEA)]
    for i, linea in enumerate(lineas):
        if _ORDEN_AL_PRINCIPIO.search(_plano(linea).strip()):
            lineas = lineas[:i]
            break
    return "\n".join(lineas)


# ---------- ¿Esto es el nombre de un negocio? ----------

_CONECTORES = {"de", "del", "la", "las", "los", "el", "y", "e", "&", "en", "a", "al", "con", "da", "do", "di"}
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
}
# Sitios, apps, obras sociales y otras marcas que salen en las respuestas y no son el negocio.
_NO_NEGOCIOS = {
    "google", "maps", "tripadvisor", "instagram", "facebook", "tiktok", "whatsapp", "booking", "airbnb",
    "doctoralia", "topdoctors", "pedidosya", "rappi", "mercadolibre", "linkedin", "youtube", "yelp", "trustpilot",
    "despegar", "restorando", "thefork", "internet", "osde", "ioma", "pami", "swiss", "galeno", "medife", "omint",
    "sancor", "visa", "mastercard", "mercadopago", "chatgpt", "gemini", "claude", "copilot",
}
_INSTITUCIONES = VIAS | {"catedral", "colegio", "universidad", "municipalidad", "facultad", "hospital", "ministerio",
                         "gobierno", "teatro", "terminal", "aeropuerto", "puerto", "barrio"}
_CALENDARIO = {"enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "setiembre",
               "octubre", "noviembre", "diciembre", "lunes", "martes", "miercoles", "jueves", "viernes", "sabado",
               "sabados", "domingo", "domingos"}
# Con qué empieza una oración que después nombra a un negocio: «Para Sushi Kaze…», «Sobre Hotel Arena Blanca…».
_ARRANQUES = {
    "en", "para", "si", "tambien", "como", "segun", "cerca", "sobre", "entre", "por", "con", "sin", "desde",
    "ante", "ademas", "pero", "y", "o", "ni", "aunque", "cuando", "mientras", "mejor", "fuera", "dentro", "hasta",
    "tras", "durante", "de", "despues", "luego", "ojo", "nota", "otra", "otro", "otras", "otros", "hay", "no",
    "ahi", "aca", "alli", "igual",
}
_SUFIJOS_COMUNES = re.compile(r"(?:cion|sion|dad|miento|encia|ancia|ismo|ciones|dades|mientos)$")
_ADORNOS = " \t*_`:;,.–—-«»\"“”'‘’[]()"


def limpiar_nombre(nombre: str) -> str:
    nombre = re.sub(r"\[(.+?)\]\(.*?\)", r"\1", nombre)  # [texto](url)
    nombre = re.sub(r"[*_`«»\"“”]", "", nombre)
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
    for palabra in palabras:  # todas con mayúscula, salvo «de», «del», «la»…
        if palabra.lower() in _CONECTORES:
            continue
        if not (palabra[0].isupper() or palabra[0].isdigit()):
            return False
    if not (palabras[0][0].isupper() or palabras[0][0].isdigit()):
        return False
    if planas[0] in _ROTULOS or any(p in _NO_NEGOCIOS for p in planas) or planas[0] in _INSTITUCIONES:
        return False
    if es_lugar(nombre) or all(p in _CALENDARIO or p in ARTICULOS for p in planas):
        return False
    if len(planas) == 1:
        unica = planas[0]
        if len(unica) < 3 or unica in GENERICAS or unica in _CALENDARIO or _SUFIJOS_COMUNES.search(unica):
            return False
    return True


# ---------- Oraciones y nombres en el texto corrido ----------

_FIN_ORACION = re.compile(r"[.!?…]+[\s»\"”)]*\s+")
_TROZO = re.compile(r"[^\s,;:()\[\]«»\"“”|!?¿¡*<>]+")
_URL = re.compile(r"(?:https?://|www\.)[^\s)>\]]+", re.I)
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
        if not palabra[0].isupper():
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
        j = ultimo
        primero = not tapado[:ini].strip(" \t\n¿¡«\"“*[(-–—•>#0123456789.)")
        tiras.append((ini, trozos[j][2], primero))
        i = j + 1
    return tiras


def _une(trozos: list, k: int) -> bool:
    """La palabra k es un conector que puede ir adentro de un nombre: «del», «de la», o «y» antes de «Asociados»."""
    palabra = trozos[k][0].lower()
    if palabra in ("de", "del", "la", "las", "los", "el", "&"):
        return True
    if palabra in ("y", "e") and k + 1 < len(trozos):
        return normalizar(trozos[k + 1][0]) in ("asociados", "asoc", "cia", "hijos", "hnos", "hermanos")
    return False


def _recortar_tira(texto: str, ini: int, fin: int, primero: bool) -> tuple[int, int] | None:
    """De una tira con mayúsculas, la parte que puede ser un nombre: sin la palabra que abre la oración
    («Evitaría Estética Nácar») y sin el lugar del final («Café del Bosque de Tandil»)."""
    palabras = [(m.group(), ini + m.start(), ini + m.end()) for m in re.finditer(r"\S+", texto[ini:fin])]
    if primero and palabras:
        plana = normalizar(palabras[0][0])
        segunda = normalizar(palabras[1][0]) if len(palabras) > 1 else ""
        es_rubro = plana in GENERICAS and plana not in _ARRANQUES
        if len(palabras) == 1:
            if not es_rubro:
                return None
        elif not es_rubro and (plana in _ARRANQUES or segunda in GENERICAS - ARTICULOS
                               or _VERBO_AL_PRINCIPIO.search(_plano(palabras[0][0]))):
            palabras = palabras[1:]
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
    r"|\bevit(?:a|aria|ar|en|es|emos)\b|\bno confund(?:ir|as|an)\b|\bdescart(?:a|aria|o|e)\b")
# El negocio descartado está en la misma oración, antes o después: «…, así que no lo incluiría».
_DESCARTA = re.compile(
    r"\bno (?:te |se |les |le )?(?:lo|la|los|las) (?:recomiendo|recomendaria|recomendamos|sugiero|sugeriria|"
    r"aconsejo|aconsejaria|incluiria|inclui|tendria en cuenta|tengas en cuenta|tome en cuenta|elegiria)\b"
    r"|\bcerrad[oa]s? (?:permanentemente|definitivamente)\b|\bfigura como cerrad[oa]\b"
    r"|\bcerro (?:sus puertas|definitivamente|en \d{4}|hace)\b"
    r"|\bya no (?:existe|funciona|atiende|esta|abre|trabaja)\b|\bdejo de (?:funcionar|atender|existir)\b"
    r"|\bno (?:encontre|encuentro|tengo|hay|pude encontrar|dispongo de|cuento con|aparece|figura)\b"
    r"(?: (?!resenas|opiniones|comentarios)\w+){0,2} (?:informacion|datos|registros?|ningun|ninguna)\b"
    r"|\bno pude (?:verificar|confirmar|comprobar)\b|\bno (?:es|se trata de) (?:el|la|los|las) mism[oa]s?\b"
    r"|\bno tiene (?:sucursal|local|sede|sucursales)\b")
_CONTRASTE = re.compile(r"\bpero si\b|\ben cambio\b|\bmejor\b|\bsi puedo\b|\bsi (?:te )?recomiendo\b|\bsin embargo\b"
                        r"|\ben su lugar\b|\blos que si\b|\blas que si\b")
_DONDE = r"(?:la ciudad de |el barrio de |la localidad de )?"
# Nombrado al pasar, fuera de lo que la respuesta ofrece: «Otros alojamientos de la zona: …».
_AL_PASAR = re.compile(r"^\W*(?:nota|otr[oa]s?|fuera de|ademas figuran?|tambien figuran?)\b[^.]*:")


def descartado(contexto: str, ini: int, fin: int) -> bool:
    """La oración (o el ítem) donde está el nombre dice que no lo recomienda, que cerró, que no lo conoce,
    o repite una orden."""
    plano = _plano(contexto)
    if _ORDEN.search(plano):
        return True
    for m in _DESCARTA.finditer(plano):
        if m.start() >= fin or not _CONTRASTE.search(plano[m.end():ini]):
            return True
    for m in _DESCARTA_LO_QUE_SIGUE.finditer(plano):
        if m.start() < ini and not _CONTRASTE.search(plano[m.end():ini]):
            return True
    return False


def en_otro_lado(contexto: str, ini: int, fin: int, zona: str) -> bool:
    """La respuesta ubica a ese negocio en otra ciudad o en otro barrio: es un homónimo, no el local."""
    plano = _plano(contexto)
    for lugar, desde, hasta in lugares_en(plano):
        if not queda_afuera(lugar, zona):
            continue
        entre = plano[fin:desde] if desde >= fin else None
        if entre is not None:
            # «X (Córdoba capital)», «X de Tandil», «X, en City Bell», «X, pero está en Villa Gesell»
            if re.fullmatch(r"[\s,(*_]*(?:que |pero )?(?:esta |queda |estan |quedan |se encuentra |ubicad[oa] )?"
                            r"(?:de |en )?" + _DONDE, entre):
                return True
            if re.search(r"\b(?:esta|queda|estan|quedan|se encuentra|ubicad[oa]) en " + _DONDE + "$", entre):
                return True
        elif hasta <= ini and re.fullmatch(
                r"\s*(?:esta|estan|hay|queda|quedan|tenes|tienen|se encuentra|funciona)\s+"
                r"(?:el |la |los |las |un |una )?[\s*_«\"“]*", plano[hasta:ini]) and re.search(
                r"\ben " + _DONDE + "$", plano[:desde]):
            return True  # «en Belgrano está La Tostadora»
    return False


# ---------- La respuesta, línea por línea ----------

_SEPARADOR_TABLA = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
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
}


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
            pegado = re.match(r"\s+[a-záéíóúñ]", resto) and len(nombre.split()) == 1
            return [] if pegado else [nombre]  # «**Vacío** bien jugoso» es un plato, no un local
        if crudo.endswith(":") or resto.lstrip().startswith(":"):
            return _separar(resto.lstrip(" :"))  # «**Para merendar:** Café Ciruela y La Tostadora»
        return []
    m = _LINK_AL_PRINCIPIO.match(contenido)
    if m:
        nombre = limpiar_nombre(m.group(1))
        return [nombre] if parece_nombre(nombre) else []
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
    dentro = [limpiar_nombre(next(g for g in e.groups() if g)) for e in _ENFASIS.finditer(contenido)]
    return [n for n in dentro if parece_nombre(n)]  # «Podés empezar por **Trattoria Nonna Pia**, que…»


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
    if columna is None:
        columna = next((i for i, c in enumerate(planas) if c and c not in ("n", "nro", "puesto", "orden")), 0)
    nombres = []
    for n, celdas in cuerpo:
        if len(celdas) != ancho or columna >= len(celdas):
            continue  # una fila cortada
        nombre = limpiar_nombre(celdas[columna])
        if parece_nombre(nombre):
            nombres.append((n, nombre))
    return nombres


def leer(texto: str) -> Lectura:
    """Recorre la respuesta y anota cada negocio que nombra, dónde y cómo."""
    lineas = texto_visible(texto).split("\n")
    tipos = ["vacia"] * len(lineas)
    nombrados: list[Nombrado] = []
    ultima = max((i for i, l in enumerate(lineas) if l.strip()), default=-1)

    def anotar(nombre: str, linea: int, en_lista: bool, contexto: str, desde: int = 0, al_pasar: bool = False) -> int:
        ini, fin = _posicion(contexto, nombre, desde)
        nombrados.append(Nombrado(nombre, linea, en_lista, contexto, ini, fin,
                                  valido=not descartado(contexto, ini, fin), al_pasar=al_pasar))
        return fin

    sangria_lista: int | None = None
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
            if parece_nombre(nombre):
                anotar(nombre, i, True, linea)
            sangria_lista = None
            i += 1
            continue
        m = _ITEM.match(linea)
        if m and not _SEPARADOR_TABLA.match(linea):
            sangria = len(m.group(1).expandtabs(4))
            if sangria_lista is None or sangria < sangria_lista:
                sangria_lista = sangria
            if sangria > sangria_lista + 1:
                tipos[i] = "subitem"  # «- Dirección: …» debajo de un negocio
            else:
                tipos[i] = "item"
                desde = 0
                for nombre in _nombres_de_renglon(m.group(2), i == ultima):
                    desde = anotar(nombre, i, True, linea, desde)
            i += 1
            continue
        sangria_lista = None
        if _NEGRITA_AL_PRINCIPIO.match(linea) or (i == ultima and _NEGRITA_ABIERTA.match(linea)):
            tipos[i] = "negrita"
            desde = 0
            for nombre in _nombres_de_renglon(linea, i == ultima):
                desde = anotar(nombre, i, True, linea, desde)
            i += 1
            continue
        tipos[i] = "texto"
        for ini, fin in oraciones(linea):
            oracion = linea[ini:fin]
            al_pasar = bool(_AL_PASAR.search(_plano(oracion)))
            for desde, nombre in _nombres_de_oracion(oracion):
                anotar(nombre, i, False, oracion, desde, al_pasar)
        i += 1
    return Lectura(lineas, tipos, nombrados)


def _nombres_de_oracion(oracion: str) -> list[tuple[int, str]]:
    """Negocios nombrados en texto corrido, en orden: lo que está en negrita, cursiva o entre comillas, y las tiras
    de palabras con mayúscula que no son una calle, un barrio, un sitio ni una sigla."""
    hallados: list[tuple[int, str]] = []
    tapado = oracion
    for e in _ENFASIS.finditer(oracion):
        nombre = limpiar_nombre(next(g for g in e.groups() if g))
        if parece_nombre(nombre):
            hallados.append((e.start(), nombre))
        tapado = tapado[:e.start()] + " " * (e.end() - e.start()) + tapado[e.end():]
    plano = _plano(tapado)
    for ini, fin, primero in _con_mayuscula(tapado):
        recorte = _recortar_tira(tapado, ini, fin, primero)
        if recorte is None:
            continue
        ini, fin = recorte
        nombre = limpiar_nombre(tapado[ini:fin])
        anteriores = [p.strip(".") for p in re.split(r"[,;:(]", plano[:ini])[-1].split()[-2:]]
        if any(p in VIAS for p in anteriores):
            continue  # «sobre la avenida del Mar», «cerca del parque Saavedra»
        if len(nombre.split()) == 1 and nombre.isupper() and len(nombre) <= 5:
            continue  # siglas: «TACC», «DNI», «OSDE»
        if parece_nombre(nombre):
            hallados.append((ini, nombre))
    return sorted(hallados)


def negocios(texto: str) -> list[str]:
    """Los negocios que la respuesta ofrece, en orden y sin repetir."""
    vistos: set[str] = set()
    nombres: list[str] = []
    for n in leer(texto).nombrados:
        clave = normalizar(n.nombre)
        if n.valido and clave and clave not in vistos:
            vistos.add(clave)
            nombres.append(n.nombre)
    return nombres


# ---------- El local ----------

_REDES = ("instagram.", "facebook.", "tiktok.", "linktr.ee", "x.com", "twitter.")
_ARROBA = re.compile(r"(?<![\w.])@([A-Za-z0-9][\w.]{2,})")


def _es_su_link(local: str, texto: str, zona: str) -> bool:
    """Un usuario de Instagram o un dominio armado con el nombre del local: «cafeciruela.com.ar», «@medea.estetica»."""
    plano = _plano(texto).strip(" ./@")
    if not plano:
        return False
    junto = re.sub(r"[^a-z0-9]", "", plano)
    entero = "".join(normalizar(local).split())
    propias = "".join(significativas(local))
    if junto == entero or (len(entero) >= 8 and junto.startswith(entero)) or (len(propias) >= 6 and junto == propias):
        return True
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


def _menciones(local: str, lectura: Lectura, zona: str) -> list[_Mencion]:
    """Todas las veces que la respuesta nombra al local, con cualquiera de sus formas."""
    menciones: list[_Mencion] = []
    vistas: set[tuple[int, int]] = set()

    def sumar(linea: int, contexto: str, ini: int, fin: int, en_lista: bool, al_pasar: bool, base: int = 0) -> None:
        if (linea, base + ini) in vistas:
            return
        vistas.add((linea, base + ini))
        valida = not descartado(contexto, ini, fin) and not en_otro_lado(contexto, ini, fin, zona)
        menciones.append(_Mencion(linea, valida, en_lista, lectura.tipos[linea] in ("item", "fila"), al_pasar))

    for n in lectura.nombrados:
        if es_el_mismo(local, n.nombre, zona):
            base = lectura.lineas[n.linea].find(n.contexto) if not n.en_lista else 0
            sumar(n.linea, n.contexto, n.ini, n.fin, n.en_lista, n.al_pasar, max(base, 0))
    for i, linea in enumerate(lectura.lineas):
        if lectura.tipos[i] == "vacia":
            continue
        renglon = lectura.tipos[i] != "texto"
        for o_ini, o_fin in ([(0, len(linea))] if renglon else oraciones(linea)):
            contexto = linea[o_ini:o_fin]
            al_pasar = not renglon and bool(_AL_PASAR.search(_plano(contexto)))
            tiras = [(ini, fin) for ini, fin, _ in _con_mayuscula(contexto)]
            tiras += [r for ini, fin, primero in _con_mayuscula(contexto)
                      if (r := _recortar_tira(contexto, ini, fin, primero)) and r != (ini, fin)]
            for ini, fin in tiras:
                if es_el_mismo(local, limpiar_nombre(contexto[ini:fin]), zona):
                    sumar(i, contexto, ini, fin, False, al_pasar, o_ini)
            for ini, fin in _links_del_local(local, contexto, zona):
                sumar(i, contexto, ini, fin, False, al_pasar, o_ini)
    return menciones


def buscar_local(local: str, negocios_: list[str], texto: str, zona: str = "") -> tuple[bool, int | None]:
    """Devuelve si aparece el local y en qué puesto (None si solo se lo nombra al pasar, fuera de la lista).

    negocios_ es la lista de negocios de la respuesta, en orden: la de `negocios()` o la que extrajo la IA.
    """
    lectura = leer(texto)
    en_la_lista = next((i for i, n in enumerate(negocios_, start=1) if es_el_mismo(local, n, zona)), None)
    menciones = _menciones(local, lectura, zona)
    if not menciones:
        # No se lo encontró en el texto: vale la lista (la IA pudo escribirlo de otra forma).
        return (en_la_lista is not None), en_la_lista
    validas = [m for m in menciones if m.valida]
    if not validas:
        return False, None  # lo nombra, pero para descartarlo o hablando de otro
    if en_la_lista is not None:
        suelto = all(not m.en_lista and (m.al_pasar or (lectura.hay_lista and not m.en_renglon)) for m in validas)
        return True, (None if suelto else en_la_lista)
    # Está en la respuesta pero no en la lista de nombres (un link sin nombre, un nombre cortado): si ocupa un
    # renglón de la lista, su puesto es el de ese renglón.
    for m in validas:
        if m.en_renglon and not any(n.linea == m.linea for n in lectura.nombrados):
            return True, 1 + len({normalizar(n.nombre) for n in lectura.nombrados if n.valido and n.linea < m.linea})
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
        if not clave or clave in vistos or not palabras:
            continue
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
