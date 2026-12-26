"""Comparar nombres de negocios: ¿«Dra. S. Leban» es «Odontología Sofía Leban»?

Decir «aparecés» de más es el error más caro, así que ante la duda dos nombres son negocios distintos.
"""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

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
    "doctor", "doctora", "lic", "od", "asoc", "cia", "fonda", "rotiseria", "confiteria", "comedor", "asador",
    "pastas", "gabinete", "instituto", "complejo", "atelier", "suplementos", "suplemento", "suples",
}
ARTICULOS = {"la", "el", "los", "las", "de", "del", "en", "y", "e", "and"}
# Palabras que dicen a qué se dedica el negocio y que muchos llevan en el nombre: «Fitness», «Nails», «Moda». Son
# parte del nombre («Punto Fit» no es «Punto Proteico»), pero una sola no alcanza para decir que dos negocios son el
# mismo: «Suplementos Fitness City Bell» no es «Fitness Lumen Protein».
DE_RUBRO = {
    "fitness", "fit", "sport", "sports", "gym", "nutrition", "nutricion", "nutri", "protein", "proteina", "proteinas",
    "proteico", "proteica", "suplementacion", "supplements", "supplement", "deportes", "deportivo", "deportiva",
    "nails", "lashes", "hair", "peluqueria", "barberia", "barber", "depilacion", "laser", "skin", "makeup",
    "moda", "modas", "indumentaria", "fashion", "jeans", "denim", "outlet", "calzados", "calzado",
    "legal", "legales", "consultores", "gourmet", "delivery", "express", "market", "salud", "natural", "naturales",
    "implantes", "ortodoncia", "suites", "resort", "pilates", "yoga", "crossfit", "training", "wellness", "dietetica",
    "farmacia", "almacen", "cocina", "unas", "pestanas", "cejas", "masajes", "abogado", "abogada", "juridica", "lodge",
}
# Oficios y tipos de tienda, con las distintas formas de decir lo mismo: «Gimnasio Atlas» y «Atlas Gym», «Escribanía
# Quiroga» y «Quiroga Escribanos». Al comparar, todas valen por la primera. Son parte del nombre («Librería Atlántida»
# no es «Veterinaria Atlántida»), pero nunca alcanzan solas: «Escribanía Palermo» no es «Escribanía Quiroga».
# Un rubro nuevo que se pone en el nombre del negocio va acá. Solo cuentan si el local es de uno de estos oficios: en
# «Café La Joya», «Hotel El Taller» o «Dra. Contador» son un nombre como cualquier otro (`_con_oficio`).
OFICIOS = {
    "escribania": {"escribanias", "escribano", "escribana", "escribanos", "notarial", "notaria", "notario", "esc"},
    "joyeria": {"joyerias", "joyas", "joya", "bijou", "bijouterie", "bijuteria", "accesorios", "orfebre", "orfebreria"},
    "peluqueria": {"peluquerias", "peluquero", "peluquera", "peluqueros", "coiffeur", "estilistas", "hair"},
    "barberia": {"barberias", "barbero", "barberos", "barber", "barbershop"},
    "unas": {"nails", "manicuria", "manicura", "manicuras"},
    "gimnasio": {"gimnasios", "gym"},
    "pilates": set(), "yoga": set(), "crossfit": set(),
    "veterinaria": {"veterinarias", "veterinario", "veterinarios", "vet"},
    "contador": {"contadora", "contadores", "contadoras", "contable", "contables", "cdor", "cdra"},
    "inmobiliaria": {"inmobiliarias", "inmobiliario", "inmobiliarios", "propiedades"},
    "psicologia": {"psicologo", "psicologa", "psicologos", "psicologas", "psicologico", "psicologicos", "psicoterapia",
                   "psic"},
    "kinesiologia": {"kinesiologo", "kinesiologa", "kinesiologos", "kinesiologas", "kinesiologico", "kinesico", "kinesio", "kine",
                     "fisioterapia", "rehabilitacion", "klgo", "klga"},
    "taller": {"talleres", "mecanico", "mecanicos", "mecanica", "automotor", "automotores", "lubricentro"},
    "optica": {"opticas", "optico", "opticos"},
    "floreria": {"florerias", "florista", "floristas", "floristeria"},
    "petshop": {"petshops", "pet", "mascotas"},
    "libreria": {"librerias", "libros", "papelera", "papeleria"},
}
_OFICIO_DE = {p: oficio for oficio, formas in OFICIOS.items() for p in {oficio, *formas}}
# En inglés, el oficio puede ser el nombre entero: hay salones que se llaman «Nails», no que se llamen «Uñas».
OFICIOS_EN_INGLES = {"nails", "hair", "gym", "barber", "barbershop", "coiffeur"}
# Todo lo que en un nombre dice qué tipo de negocio es.
PALABRAS_DE_RUBRO = GENERICAS | (set(_OFICIO_DE) - {"esc", "vet", "pet"})
# Acompañan al oficio y tampoco distinguen: «Kinesiología Integral Flores» no es «Kinesiología Integral Andar».
_ACOMPANAN = {"integral", "integrales", "profesional", "profesionales", "general", "infantil", "artistica", "escolar",
              "canina", "clinico", "servicios", "servicio", "negocios", "publico", "publicos", "salon", "autos",
              "perro", "perros", "gato", "gatos", "cachorro", "cachorros", "flores", "ramos", "lentes", "anteojos"}
TITULOS = {"dr", "dra", "doctor", "doctora", "lic", "od"}
# Lo que viene después es el nombre, aunque sea la palabra de un oficio: «La Joya», «El Taller», «Dra. Contador».
_ANTES_DE_UN_NOMBRE = {"la", "el", "los", "las", "dr", "dra", "don", "dona"}
_GENERO = {"dr": "m", "doctor": "m", "odontologo": "m", "dra": "f", "doctora": "f", "odontologa": "f"}
# Dicen dónde queda, no cómo se llama: «Odontología Integral Sur» y «… Norte» son dos consultorios.
ORIENTACIONES = {"norte", "sur", "este", "oeste"}
# Abreviaturas que llevan punto y no cierran una oración.
ABREVIATURAS = {
    "dr", "dra", "sr", "sra", "lic", "od", "est", "clin", "asoc", "av", "avda", "sta", "sto", "cia", "hnos", "bod",
    "rest", "cons", "odont", "pizz", "ing", "arq", "prof", "tel", "nro", "ej", "co",
    "esc", "cdor", "cdra", "psic", "klgo", "klga",
}
# Un café y una posada con el mismo nombre no son el mismo negocio.
_SECTORES = {
    "comida": {"restaurante", "resto", "restaurant", "bar", "cafe", "cafeteria", "pizzeria", "pizza", "parrilla",
               "heladeria", "panaderia", "cerveceria", "bodegon", "cantina", "trattoria", "bistro", "sushi", "grill",
               "burger", "hamburgueseria", "empanadas", "fonda", "rotiseria", "confiteria", "comedor", "asador",
               "pastas"},
    "alojamiento": {"hotel", "hosteria", "posada", "hostel", "cabanas", "apart", "complejo"},
    "dental": {"odontologia", "odontologica", "odontologico", "odontologicas", "odontologicos", "odontologo",
               "odontologa", "dental", "dentista"},
    "estetica": {"estetica", "esteticas", "belleza", "beauty", "aesthetic", "spa"},
    "abogados": {"juridico", "abogados"},
    "ropa": {"tienda", "boutique", "store", "shop", "showroom", "atelier"},
}
_SECTOR_DE = {palabra: sector for sector, palabras in _SECTORES.items() for palabra in palabras}
# Dentro del mismo sector, el tipo de negocio también distingue: «Pizzería Roma» y «Heladería Roma», «Hotel del Mar»
# y «Hostería del Mar». Las palabras de un mismo grupo se usan una por otra («Bar Tilo», «Café Tilo»); las que no
# están en ningún grupo («restaurante», «centro», «estudio») sirven para cualquiera.
_TIPOS = [
    {"cafe", "cafeteria", "bar", "confiteria", "cerveceria"}, {"pizzeria", "pizza"}, {"heladeria"}, {"panaderia"},
    {"sushi"}, {"burger", "hamburgueseria"}, {"parrilla", "grill", "asador"}, {"empanadas", "rotiseria", "pastas"},
    {"hotel", "apart"}, {"hosteria"}, {"posada"}, {"hostel"}, {"cabanas", "complejo"},
]
_TIPO_DE = {palabra: i for i, palabras in enumerate(_TIPOS) for palabra in palabras}
_ABREVIABLES = [g for g in GENERICAS if len(g) >= 5]
# Letras que se confunden al escribir un nombre de oído.
_CONFUNDIBLES = [frozenset(par) for par in ("zs", "bv", "cs", "ck", "iy", "gj", "mn")]
# Nombres, apellidos y palabras que existen y se parecen a otro que también existe: «Silva» y «Silvia», «Marín» y
# «Martín», «García» y «Gracia», «Acosta» y «Costa». Entre dos de estos, una letra de diferencia no es un error de
# tipeo: son dos nombres, y dos negocios. Las variantes de un mismo nombre («Elena» y «Helena», «Cortés» y «Cortez»,
# «Giménez» y «Jiménez») no van acá. Sin tildes, como las deja normalizar().
_EXISTEN = frozenset("""
    acosta costa aires aries alana aldana amalia analia amora zamora arias farias avila davila bruma bruna campo ocampo
    campos ocampos candela canela carla carola castor castro celia celina coqueta croqueta coral corral cristian
    cristina cuarto cuatro daiana diana duran durand elias elisa melisa elina eliana ferro fierro garcia gracia greco
    grieco julia julian leone leonel lucia lucila macro marco macros marcos maira maria marian mariana mariani mariano
    marin marina marini marino mario marion marisa marita marta martin martina martini martino moreira morera oliva
    olivia oliveira olivera oliver oliveri pardo prado pereira perera romeo romero sabia savia salas salsa serra sierra
    silva silvia silvina silveira silvera simon simone terra tierra visita vista vital vitral
""".split())
_PALABRA = re.compile(r"[^\W\d_]+\.?|\d+")


@lru_cache(maxsize=8192)
def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9ñ ]+", " ", texto.lower())
    return re.sub(r"\s+", " ", texto).strip()


def significativas(texto: str) -> list[str]:
    return [t for t in normalizar(texto).split() if t not in GENERICAS and len(t) > 1]


@dataclass(frozen=True)
class _Nombre:
    propias: tuple[str, ...]  # las palabras que lo distinguen: ni el rubro ni la zona
    sectores: frozenset[str]
    tipos: frozenset[int]
    orientaciones: frozenset[str]
    iniciales: tuple[str, ...]  # «S.» en «Dra. S. Leban»
    titulo: bool  # lleva «Dr.», «Dra.» o «Lic.»
    oficios: frozenset[str]  # «escribania», «taller»: los de OFICIOS que lleva el nombre (también están en propias)
    genero: str  # «m» por «Dr.», «f» por «Dra.», vacío si no se sabe


@lru_cache(maxsize=4096)
def _leer(nombre: str, zona: str, con_oficio: bool = False) -> _Nombre:
    lugar = set(significativas(zona))
    propias, sectores, tipos, orientaciones, iniciales, titulo, genero = [], set(), set(), set(), [], False, ""
    oficios: set[str] = set()
    anterior = ""
    for m in _PALABRA.finditer(nombre):
        cruda = m.group()
        palabra = normalizar(cruda)
        if not palabra:
            continue
        de_nombre, anterior = anterior in _ANTES_DE_UN_NOMBRE, palabra
        if len(palabra) == 1:
            if palabra.isalpha() and palabra not in "yeao" and (cruda.endswith(".") or cruda[0].isupper()):
                iniciales.append(palabra)
        elif con_oficio and palabra in _OFICIO_DE and not de_nombre:
            oficio = _OFICIO_DE[palabra]
            if oficio not in oficios:  # «Taller Mecánico» dice el oficio dos veces
                oficios.add(oficio)
                propias.append(oficio)
        elif palabra in GENERICAS:
            titulo = titulo or palabra in TITULOS
            genero = genero or _GENERO.get(palabra, "")
            if palabra in _SECTOR_DE:
                sectores.add(_SECTOR_DE[palabra])
            if palabra in _TIPO_DE:
                tipos.add(_TIPO_DE[palabra])
        elif cruda.endswith(".") and len(palabra) <= 5 and any(g.startswith(palabra) for g in _ABREVIABLES):
            pass  # «Clín.», «Est.», «Bod.»: el rubro abreviado
        elif palabra in ORIENTACIONES:
            orientaciones.add(palabra)
        elif palabra not in lugar:
            propias.append(palabra)
    return _Nombre(tuple(propias), frozenset(sectores), frozenset(tipos), frozenset(orientaciones), tuple(iniciales),
                   titulo, frozenset(oficios), genero)


def _parecidas(x: str, y: str) -> bool:
    """La misma palabra con un error de tipeo: una letra de más o de menos, dos cruzadas, o una «z» por una «s»."""
    if x == y:
        return True
    if min(len(x), len(y)) < 5 or abs(len(x) - len(y)) > 1:
        return False
    if x.isdigit() or y.isdigit():
        return False  # un número con una cifra distinta es otro número: «Café 18100» no es «Café 18010»
    if x in _EXISTEN and y in _EXISTEN:
        return False  # dos nombres que existen: «Silva» no es «Silvia» mal escrito
    if len(x) == len(y):
        distintas = [i for i in range(len(x)) if x[i] != y[i]]
        if len(distintas) == 1:
            return frozenset((x[distintas[0]], y[distintas[0]])) in _CONFUNDIBLES
        return (len(distintas) == 2 and distintas[1] == distintas[0] + 1
                and x[distintas[0]] == y[distintas[1]] and x[distintas[1]] == y[distintas[0]])
    corta, larga = sorted((x, y), key=len)
    if larga == corta + "s":
        return False  # «El Tamarisco» y «Los Tamariscos» son dos nombres, no un error de tipeo
    if larga in (corta + "a", corta + "o"):
        return False  # «Daniel» y «Daniela», «Martín» y «Martina», «Ferrer» y «Ferrero»: otro nombre, no una errata
    return any(larga[:i] + larga[i + 1:] == corta for i in range(len(larga)))


def _emparejar(unas: tuple[str, ...], otras: tuple[str, ...]) -> list[int] | None:
    """A qué palabra de «otras» corresponde cada una de «unas», sin repetir. None si alguna queda sola."""
    usadas: list[int] = []
    for palabra in unas:
        i = next((i for i, otra in enumerate(otras) if i not in usadas and _parecidas(palabra, otra)), None)
        if i is None:
            return None
        usadas.append(i)
    return usadas


def _es_sigla(local: str, candidato: str) -> bool:
    """«COIP» por «Centro Odontológico Integral Platense»."""
    sigla = candidato.strip(" .*_")
    if not (3 <= len(sigla) <= 6 and sigla.isalpha() and sigla.isupper()):
        return False
    return normalizar(sigla) == "".join(p[0] for p in normalizar(local).split() if p not in ARTICULOS)


@lru_cache(maxsize=4096)
def _despegar(nombre: str, otro: str) -> str:
    """«FitnessLumen» por «Fitness Lumen»: si una palabra de `nombre` es dos o más palabras seguidas de `otro` escritas
    todo junto, se la separa igual que en `otro`. Lo demás queda como está. Con un título adelante no se toca: «Dra.
    Casanova» es un apellido, no «Casa Nova» sin el espacio."""
    palabras = normalizar(otro).split()
    if TITULOS & set(palabras) or TITULOS & set(normalizar(nombre).split()):
        return nombre
    juntas = {"".join(palabras[i:j]): " ".join(palabras[i:j])
              for i in range(len(palabras)) for j in range(i + 2, len(palabras) + 1)}

    def separar(m: re.Match) -> str:
        cruda = m.group()
        suelta = juntas.get(normalizar(cruda))
        return suelta if suelta and len(suelta) >= 7 else cruda

    return _PALABRA.sub(separar, nombre) if juntas else nombre


def _nucleo(nombre: str, zona: str) -> list[str]:
    """Las palabras del nombre, sin artículos ni zona y en orden alfabético: lo que se compara cuando ninguna palabra
    lo distingue."""
    lugar = set(significativas(zona))
    return sorted(p for p in normalizar(nombre).split() if p not in ARTICULOS and p not in lugar)


def _con_oficio(local: _Nombre) -> bool:
    """«Escribanía Quiroga» y «Atlas Gym» sí; «El Taller» y «La Joya» no (es el nombre), ni «Café Mascotas» o «Estética
    Nails Alba» (son un café y un centro de estética, y se comparan como siempre)."""
    return bool(local.oficios) and local.sectores <= {"ropa"}


def _otro_tipo(uno: _Nombre, otro: _Nombre) -> bool:
    """«Librería Tinta Azul» y «Café Tinta Azul», «Escribanía Peralta» y «Peralta Abogados»: uno dice su oficio y el
    otro, un tipo de negocio distinto. «Tienda» y «local» valen para cualquiera, y una peluquería puede ser estética."""
    if not uno.oficios or otro.oficios or uno.sectores or not otro.sectores:
        return False
    afines = {"ropa"} | ({"estetica"} if uno.oficios & {"peluqueria", "barberia", "unas", "pilates", "yoga"} else set())
    return not otro.sectores & afines


def _solo_oficio(n: _Nombre) -> bool:
    """«Escribanía Palermo», «Estudio Contable», «Pet Shop»: sacando la zona, solo dice a qué se dedica."""
    return bool(n.oficios) and all(p in n.oficios or p in _ACOMPANAN for p in n.propias)


def es_el_mismo(local: str, candidato: str, zona: str = "") -> bool:
    a, b = normalizar(local), normalizar(candidato)
    if not a or not b:
        return False
    if a == b or _es_sigla(local, candidato):
        return True
    # «FitnessLumen», como en un usuario de Instagram o en un link: las mismas palabras, sin el espacio.
    local, candidato = _despegar(local, candidato), _despegar(candidato, local)
    if normalizar(local) == normalizar(candidato):
        return True
    # Se comparan las palabras propias del nombre: ni el rubro ni la zona distinguen a un negocio
    # («Consultorio Odontológico Caballito» y «Centro Odontológico Caballito» son otros).
    la, lb = _leer(local, zona, True), _leer(candidato, zona, True)
    con_oficio = _con_oficio(la)
    if not con_oficio:
        la, lb = _leer(local, zona), _leer(candidato, zona)
    if la.sectores and lb.sectores and not la.sectores & lb.sectores:
        return False  # «Café del Bosque» y «Posada del Bosque»
    if la.tipos and lb.tipos and not la.tipos & lb.tipos:
        return False  # «Pizzería Roma» y «Heladería Roma»
    if lb.orientaciones and la.orientaciones != lb.orientaciones:
        return False  # «Odontología Integral Sur» no es «… Norte» ni «Odontología Integral» a secas
    if _otro_tipo(la, lb):
        return False
    if con_oficio and (_solo_oficio(la) or _solo_oficio(lb)):
        palabras_a, palabras_b = (sorted(p for p in x.split() if p not in ARTICULOS) for x in (a, b))
        if palabras_a == palabras_b or SequenceMatcher(None, a, b).ratio() >= 0.95:
            return True
        nucleo = _nucleo(local, zona)
        return nucleo == _nucleo(candidato, zona) and bool(OFICIOS_EN_INGLES & set(nucleo))
    if la.genero and lb.genero and la.genero != lb.genero:
        return False  # «Dr. Leban» y «Dra. Leban» son dos personas
    if not la.propias or not lb.propias:
        return SequenceMatcher(None, a, b).ratio() >= 0.95  # sin palabras propias, solo si es casi idéntico
    pares = _emparejar(lb.propias, la.propias)
    if pares is None:
        # El candidato tiene palabras de más («Posada del Bosque Encantado»): es otro negocio, salvo que el local
        # esté cargado con iniciales («Dr. J. Paz») y las palabras de más sean esos nombres.
        inverso = _emparejar(la.propias, lb.propias)
        if inverso is None:
            return False
        sobran = [p for i, p in enumerate(lb.propias) if i not in inverso]
        if "lic" in a.split() and len(la.propias) >= 2 and {_OFICIO_DE.get(p) for p in sobran} <= {"psicologia", "kinesiologia"}:
            return True  # «Lic. Ana Quiroga» y «Psicóloga Ana Quiroga»: mismo nombre y apellido
        if la.titulo and lb.titulo and len(la.propias) == 1 and len(sobran) == 1 and inverso == [len(lb.propias) - 1]:
            return True  # el local está cargado solo con el apellido («Dra. Leban») y la respuesta da el nombre entero
        if not la.iniciales or any(p in lb.oficios for p in sobran):
            return False
        return len(sobran) <= len(la.iniciales) and all(any(p.startswith(i) for i in la.iniciales) for p in sobran)
    # «Los Aromos» por «Florería Los Aromos»: solo falta el oficio. Los que ya estaban en DE_RUBRO siguen contando.
    faltan = [p for i, p in enumerate(la.propias)
              if i not in pares and not (con_oficio and not la.titulo and p in la.oficios and p not in DE_RUBRO)]
    seguidas = len(pares) >= 2 and all(y == x + 1 for x, y in zip(pares, pares[1:]))
    # Las palabras compartidas que distinguen al negocio: las del rubro no («Fitnes», mal escrita, tampoco).
    del_rubro = DE_RUBRO | (set(OFICIOS) | _ACOMPANAN if con_oficio else set())
    if con_oficio and lb.titulo and not (la.titulo or lb.oficios) and len(lb.propias) == 1:
        return False  # «Dr. Paz» puede ser un médico o un abogado: no alcanza para «Escribanía Paz»
    distintivas = [p for p, i in zip(lb.propias, pares) if p not in del_rubro and la.propias[i] not in del_rubro]
    if not distintivas and con_oficio:
        return sorted(la.propias) == sorted(lb.propias)  # «Sport Gym» y «Gimnasio Sport», pero no «Gimnasio Fit»
    if not distintivas and not seguidas:
        # Lo único que comparten es una palabra del rubro («Fitness», «Nails»): no alcanza, salvo que los dos nombres
        # digan lo mismo palabra por palabra. Dos seguidas sí son un nombre («Sport Nutrition» por «Sport Nutrition
        # Center»).
        return _nucleo(local, zona) == _nucleo(candidato, zona)
    if not faltan:
        return True  # «La Esquina» y «Pizzería La Esquina»: solo cambia el rubro
    if lb.iniciales and not any(p.startswith(i) for p in faltan for i in lb.iniciales):
        return False  # «Dra. M. Leban» no es «Sofía Leban»
    if la.titulo and len(la.propias) >= 2 and len(lb.propias) == 1 and not (lb.titulo or lb.sectores):
        return False  # «Pérez» a secas no alcanza para «Dr. Juan Pérez»: hace falta el título, el nombre o el rubro
    # El candidato es una forma corta del local («La Esquina» por «La Esquina de Juan»). Una palabra corta no
    # alcanza, salvo el apellido con el título adelante («Dr. Paz» por «Dr. Julián Paz»).
    if sum(len(p) for p in distintivas) >= 5 or (seguidas and sum(len(p) for p in lb.propias) >= 5):
        return True  # con una palabra propia de 5 letras o más, o con dos palabras seguidas del nombre
    return lb.titulo and pares == [len(la.propias) - 1]
