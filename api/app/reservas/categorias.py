"""La categoría de cada servicio y cómo pide la gente lo que busca (el buscador entre negocios, buscador.py).

Las dos listas son de este código: el negocio elige una categoría para cada servicio, pero no puede tocar los sinónimos
ni sumar una categoría. Así, lo que decide en qué búsquedas sale un servicio es un dato de una lista fija y el nombre
que el negocio le puso, nunca un texto suyo pensado para salir más (regla 5, y «nadie paga para salir primero»).

Sumar una categoría o una manera de pedir un servicio es agregar un renglón acá.
"""

import re
import unicodedata
from dataclasses import dataclass

from .clientes import _sin_tildes

# Las mismas palabras que res_negocios.rubro. «otro» es todo lo demás (también un rubro que no está en esta lista).
CATEGORIAS = {
    "odontologia": "Odontología",
    "estetica": "Estética",
    "kinesiologia": "Kinesiología",
    "nutricion": "Nutrición",
    "peluqueria": "Peluquería",
    "barberia": "Barbería",
    "veterinaria": "Veterinaria",
    "otro": "Otro",
}
OTRO = "otro"

# Cómo nombra la gente cada categoría. Sin tildes ni mayúsculas; alcanza con que una palabra empiece así.
_MANERAS_DE_LA_CATEGORIA = {
    "odontologia": ("odontolog", "dentist", "dental", "dientes", "muela"),
    "estetica": ("estetic", "cosmet", "cosmiatr", "belleza"),
    "kinesiologia": ("kinesio", "fisioterap", "fisiatr"),
    "nutricion": ("nutricion", "nutrision", "nutriolog"),  # no «nutri»: «baño nutritivo» es de peluquería
    "peluqueria": ("peluquer",),
    "barberia": ("barber",),
    "veterinaria": ("veterinari", "mascota"),
}

# Las que valen solo como palabra entera: «la nutri» es la nutricionista, pero «nutritivo» no nombra la categoría.
_PALABRAS_DE_LA_CATEGORIA = {"nutricion": ("nutri", "nutris")}


@dataclass(frozen=True)
class ServicioConocido:
    """Un servicio que la gente pide por su nombre: en qué categoría está, de qué maneras lo piden y qué palabras lo
    reconocen en el nombre que le puso el negocio (cualquiera de ellas alcanza).

    «tambien»: otras categorías donde se ofrece lo mismo. Un corte de pelo lo hace una peluquería y también una
    barbería: quien pide «corte de pelo» encuentra a las dos."""
    clave: str
    categoria: str
    maneras: tuple[str, ...]
    en_el_nombre: tuple[str, ...]
    tambien: tuple[str, ...] = ()


# La tabla de sinónimos. Chica a propósito: lo que no está acá se busca por las palabras del nombre del servicio. Las
# maneras más largas se miran primero («limpieza facial» antes que «limpieza»).
SERVICIOS_CONOCIDOS = (
    ServicioConocido("limpieza-dental", "odontologia",
                     ("limpieza dental", "limpieza de dientes", "limpieza bucal", "higiene dental", "profilaxis"),
                     ("limpieza", "profilaxis", "higiene")),
    ServicioConocido("blanqueamiento", "odontologia", ("blanqueamiento dental", "blanqueamiento", "blanquear"),
                     ("blanqueamiento",)),
    ServicioConocido("consulta-odontologica", "odontologia",
                     ("consulta odontologica", "consulta dental", "consulta con el dentista", "control dental"),
                     ("consulta", "control")),
    ServicioConocido("ortodoncia", "odontologia", ("ortodoncia", "brackets", "aparatos"), ("ortodoncia", "brackets")),
    ServicioConocido("limpieza-facial", "estetica", ("limpieza facial", "limpieza de cutis", "limpieza de cara"),
                     ("limpieza", "facial", "cutis")),
    ServicioConocido("depilacion-laser", "estetica",
                     ("depilacion laser", "depilacion definitiva", "laser"), ("laser", "definitiva")),
    ServicioConocido("depilacion", "estetica", ("depilacion", "depilarme", "depilar"), ("depilacion",),
                     tambien=("peluqueria",)),
    ServicioConocido("cejas", "estetica", ("perfilado de cejas", "cejas"), ("cejas",), tambien=("peluqueria",)),
    ServicioConocido("manos", "estetica", ("manicura", "manicuria", "esmaltado", "unas esculpidas", "unas de gel"),
                     ("manicur", "unas", "esmaltado"), tambien=("peluqueria",)),
    ServicioConocido("masajes", "estetica", ("masajes", "masaje"), ("masaje",), tambien=("kinesiologia",)),
    ServicioConocido("corte-de-pelo", "peluqueria", ("corte de pelo", "cortarme el pelo", "corte"), ("corte",),
                     tambien=("barberia",)),
    ServicioConocido("color", "peluqueria", ("tintura", "color", "mechas", "reflejos"),
                     ("tintura", "color", "mechas", "reflejos")),
    ServicioConocido("tratamiento-capilar", "peluqueria",
                     ("nutricion capilar", "tratamiento capilar", "bano de crema"),
                     ("nutricion", "capilar", "bano de crema"), tambien=("estetica", "barberia")),
    ServicioConocido("barba", "barberia", ("arreglo de barba", "barba", "afeitado"), ("barba", "afeitado"),
                     tambien=("peluqueria",)),
    ServicioConocido("sesion-de-kinesiologia", "kinesiologia",
                     ("sesion de kinesiologia", "sesion de kinesio", "rehabilitacion"), ("sesion", "rehabilitacion")),
    ServicioConocido("consulta-nutricional", "nutricion",
                     ("consulta nutricional", "consulta con nutricionista", "plan de alimentacion"),
                     ("consulta", "plan")),
    ServicioConocido("vacunacion", "veterinaria", ("vacunacion", "vacunas", "vacuna"), ("vacuna",)),
    ServicioConocido("consulta-veterinaria", "veterinaria", ("consulta veterinaria", "consulta con el veterinario"),
                     ("consulta", "control")),
)

# Todas las maneras, de la más larga a la más corta: «depilación láser» se reconoce antes que «depilación».
_MANERAS = sorted(((manera, conocido) for conocido in SERVICIOS_CONOCIDOS for manera in conocido.maneras),
                  key=lambda fila: (-len(fila[0]), fila[0]))

# Palabras que no dicen qué servicio es: no se buscan en el nombre.
_SUELTAS = frozenset(("de", "del", "la", "las", "el", "los", "un", "una", "unos", "unas", "en", "con", "para", "por", "y",
                      "o", "a", "al", "que", "me", "mi", "turno", "turnos", "quiero", "necesito", "busco", "sacar",
                      "reservar", "cerca", "hoy", "manana"))
# Con eñe son otra palabra: «uñas» no es el artículo «unas». Escritas así, se buscan en el nombre del servicio.
_CON_ENIE_SON_OTRA = frozenset(("una", "unas"))
_PALABRA = re.compile(r"[a-z0-9]+")


def normal(texto: str | None) -> str:
    """Minúsculas, sin tildes y sin signos: «Depilación láser» → «depilacion laser»."""
    return " ".join(_PALABRA.findall(_sin_tildes(texto or "").casefold()))


def de_la_lista(categoria: object) -> str | None:
    """La categoría como se guarda, si es de la lista o una manera conocida de nombrarla («dentista» → «odontologia»)."""
    texto = normal(categoria if isinstance(categoria, str) else "")
    if texto in CATEGORIAS:
        return texto
    return _categoria_nombrada(texto.split())[0] if texto else None


def _categoria_nombrada(palabras: list[str]) -> tuple[str | None, list[str]]:
    """La categoría que nombran esas palabras, y las palabras que quedan sin las que la nombraron."""
    for categoria, maneras in _MANERAS_DE_LA_CATEGORIA.items():
        suyas = [p for p in palabras if p == categoria or p in _PALABRAS_DE_LA_CATEGORIA.get(categoria, ())
                 or any(p.startswith(manera) for manera in maneras)]
        if suyas:
            return categoria, [p for p in palabras if p not in suyas]
    return None, palabras


def del_servicio(categoria_guardada: str | None, rubro_del_negocio: str | None) -> str:
    """La categoría de un servicio: la suya o, si no tiene, la del rubro de su negocio; «otro» si no es de la lista."""
    for candidata in (categoria_guardada, rubro_del_negocio):
        if candidata in CATEGORIAS:
            return candidata
    return OTRO


@dataclass(frozen=True)
class Pedido:
    """Lo que se entendió de «qué»: solo valores de las listas de este archivo y palabras sueltas para comparar."""
    categoria: str | None = None  # en qué categoría buscar; None: en todas
    tambien: tuple[str, ...] = ()  # otras categorías donde también se ofrece el servicio conocido
    conocido: ServicioConocido | None = None  # el renglón de la tabla de sinónimos que coincidió
    palabras: tuple[str, ...] = ()  # sin renglón: todas tienen que estar en el nombre del servicio
    demo: bool = False  # el texto dice «demo»: se busca solo entre los negocios de demostración

    def le_sirve(self, nombre_del_servicio: str | None) -> bool:
        """¿El nombre que el negocio le puso al servicio es lo que se pidió? (La categoría se mira aparte.)"""
        nombre = normal(nombre_del_servicio)
        if self.conocido is not None:
            return any(re.search(rf"\b{re.escape(palabra)}", nombre) for palabra in self.conocido.en_el_nombre)
        return all(re.search(rf"\b{re.escape(palabra)}", nombre) for palabra in self.palabras)


def interpretar(que: str | None, categoria: str | None = None) -> Pedido:
    """Qué se busca, a partir del texto de la persona y, si vino, de la categoría (ya de la lista).

    1. «demo» saca la búsqueda a los negocios de demostración y no cuenta como palabra.
    2. Si el texto usa una manera conocida de pedir un servicio, vale ese renglón: su categoría y las otras donde
       también se ofrece (con una categoría pedida a mano, solo esa, si es una de las del renglón) y sus palabras para
       reconocerlo. «limpieza dental» no trae una «Limpieza facial»; «corte de pelo» trae peluquerías y barberías.
    3. Si no, la categoría que nombre el texto («dentista») y, con las palabras que queden, el nombre del servicio.
    """
    palabras = normal(que).split()
    con_enie = _escritas_con_enie(que)
    demo = "demo" in palabras
    palabras = [p for p in palabras if p != "demo"]
    texto = " ".join(palabras)
    for manera, conocido in _MANERAS:
        if (not categoria or categoria in (conocido.categoria, *conocido.tambien)) \
                and re.search(rf"\b{re.escape(manera)}\b", texto):
            return Pedido(categoria=categoria or conocido.categoria, tambien=() if categoria else conocido.tambien,
                          conocido=conocido, demo=demo)
    nombrada, resto = _categoria_nombrada(palabras)
    return Pedido(categoria=categoria or nombrada, demo=demo,
                  palabras=tuple(p for p in resto if (p not in _SUELTAS or p in con_enie) and len(p) > 1))


def _escritas_con_enie(que: str | None) -> set[str]:
    """Las palabras de _CON_ENIE_SON_OTRA que el texto trae con eñe («uñas»), como quedan sin tildes («unas»)."""
    crudas = re.findall(r"\w+", unicodedata.normalize("NFC", que or "").casefold())
    return {normal(palabra) for palabra in crudas if "ñ" in palabra} & _CON_ENIE_SON_OTRA
