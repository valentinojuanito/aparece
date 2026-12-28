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
_PALABRAS_DE_LA_CATEGORIA = {"nutricion": ("nutri", "nutris"), "kinesiologia": ("kine", "kinesio"),
                             "odontologia": ("odonto",), "veterinaria": ("vete", "veter"),
                             "peluqueria": ("pelu",)}

# Las palabras enteras con las que la gente nombra cada categoría: sirven para reconocer una mal escrita («dentsta»,
# «quinesiologo», «peluqeria») en pedido.py. No deciden nada solas: lo que decide son las maneras de arriba.
PALABRAS_DE_CATEGORIA = frozenset("""
    odontologia odontologo odontologa odontologos odontologico odontologica dentista dentistas dental
    estetica esteticista cosmetologa cosmetologia cosmiatra cosmiatria
    kinesiologia kinesiologo kinesiologa kinesiologos fisioterapia fisioterapeuta
    nutricion nutricionista nutricionistas
    peluqueria peluquero peluquera peluquerias barberia barbero barberias
    veterinaria veterinario veterinarias veterinarios
""".split())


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
    # Lo que coincide por una palabra pero seguro es otro servicio («Limpieza de cejas» para una facial): se muestra
    # aparte, como parecido. Cada fila es (otra cosa, lo pedido, si dijo): cuenta si el nombre dice algo de lo primero y
    # nada de lo segundo, y la persona no nombró lo primero. Lo tercero, si está, es lo que tuvo que decir: «manicura»
    # no es «Esmaltado de pies», pero «semipermanente» puede ser. Ante la duda, es lo pedido.
    otra_cosa: tuple[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]], ...] = ()


def _una_por_una(otras: tuple[str, ...], lo_pedido: tuple[str, ...], si_dijo: tuple[str, ...] = ()):
    """Una fila por palabra: si la persona nombró una («limpieza facial y de cejas»), las demás siguen siendo otra cosa."""
    return tuple(((otra,), lo_pedido, si_dijo) for otra in otras)


# Con una de estas, «Pedicura spa masaje incluido» es una pedicura; «Masaje de pies», no.
_DE_UNAS = ("manicur", "pedicur", "unas", "esmalt", "semi", "kapping", "capping", "belleza", "^manos", "^pies")


# La tabla de sinónimos. Chica a propósito: lo que no está acá se busca por las palabras del nombre del servicio. Las
# maneras más largas se miran primero («limpieza facial» antes que «limpieza»).
SERVICIOS_CONOCIDOS = (
    ServicioConocido("limpieza-dental", "odontologia",
                     ("limpieza dental", "limpieza de dientes", "limpieza bucal", "limpieza de boca", "higiene dental",
                      "higiene bucal", "profilaxis", "sarro", "destartraje", "tartrectomia"),
                     ("limpieza", "profilaxis", "higiene", "destartraje")),
    ServicioConocido("blanqueamiento", "odontologia",
                     ("blanqueamiento dental", "blanqueamiento", "blanquear", "blanquearme"), ("blanqueamiento",)),
    ServicioConocido("consulta-odontologica", "odontologia",
                     ("consulta odontologica", "consulta dental", "consulta con el dentista", "consulta con la dentista",
                      "consulta con el odontologo", "consulta con la odontologa", "control dental",
                      "control odontologico", "chequeo dental"),
                     ("consulta", "control")),
    ServicioConocido("ortodoncia", "odontologia", ("ortodoncia", "brackets", "aparatos", "alineadores"),
                     ("ortodoncia", "brackets", "alineadores")),
    ServicioConocido("endodoncia", "odontologia",
                     ("tratamiento de conducto", "tratamiento de conductos", "conducto", "conductos", "endodoncia"),
                     ("conducto", "endodoncia")),
    ServicioConocido("extraccion", "odontologia",
                     ("extraccion dental", "extraccion de muela", "extraccion de muelas", "extraccion", "exodoncia",
                      "sacarme una muela", "sacarme la muela", "sacarme las muelas", "sacar una muela",
                      "sacar la muela", "sacar las muelas", "sacarme un diente", "sacar un diente",
                      "muela de juicio", "muelas de juicio", "muela del juicio", "muelas del juicio"),
                     ("extraccion", "exodoncia")),
    ServicioConocido("implantes", "odontologia", ("implante dental", "implantes dentales", "implantes", "implante"),
                     ("implante",)),
    ServicioConocido("limpieza-facial", "estetica", ("limpieza facial", "limpieza de cutis", "limpieza de cara"),
                     ("limpieza", "facial", "cutis"),
                     otra_cosa=(*_una_por_una(("espalda", "corporal", "cejas", "pestana", "manos", "pies", "unas", "dental",
                                               "barba", "capilar"), ("facial", "cutis", "cara", "rostro")),
                                *_una_por_una(("relleno", "botox", "masaje", "depil", "lifting", "maquillaje"),
                                              ("limpieza", "higiene", "cutis", "^facial")))),
    ServicioConocido("depilacion-laser", "estetica",
                     ("depilacion laser", "depilacion definitiva", "laser"), ("laser", "definitiva"),
                     # «Láser espalda», «Láser cuerpo entero»: en una estética es depilación, salvo que diga otra cosa.
                     otra_cosa=_una_por_una(("tatuaje", "mancha", "cicatri", "estria", "rejuvenec", "hongo", "varic", "acne"),
                                            ("depil",), ("depil",))),
    ServicioConocido("depilacion", "estetica", ("depilacion", "depilarme", "depilar"), ("depilacion",),
                     tambien=("peluqueria",)),
    ServicioConocido("cejas", "estetica", ("perfilado de cejas", "lifting de cejas", "laminado de cejas", "cejas"),
                     ("cejas",), tambien=("peluqueria",)),
    # Sin «lifting» solo: también hay lifting de cejas, y ese es otro servicio.
    ServicioConocido("pestanas", "estetica",
                     ("lifting de pestanas", "extensiones de pestanas", "pestanas", "lashes"),
                     ("pestana", "lashes"), tambien=("peluqueria",)),
    ServicioConocido("manos", "estetica",
                     ("manicura", "manicuria", "manicure", "esmaltado semipermanente", "esmaltado", "semipermanente",
                      "semi permanente", "semi", "kapping", "capping", "unas esculpidas", "unas de gel",
                      "unas acrilicas", "unas semipermanentes", "hacerme las unas", "hacer las unas",
                      "arreglarme las unas", "hacerme las manos", "hacer las manos", "belleza de manos"),
                     ("manicur", "unas", "esmaltado", "semipermanente", "kapping", "capping", "manos"),
                     tambien=("peluqueria",),
                     otra_cosa=((("pies", "pedicur"), ("manos", "manicur"), ("manos", "manicur")),
                                *_una_por_una(("masaje", "reflexolog", "depil"), _DE_UNAS),
                                (("maquillaje", "delineado", "micropigment", "cejas", "pestanas", "labios"),
                                 ("manos", "manicur", "unas", "esmalt", "kapping", "capping"),
                                 ("manos", "manicur", "unas", "esmalt", "kapping", "capping")))),
    ServicioConocido("pies", "estetica",
                     ("pedicura", "pedicuria", "pedicure", "pedicuro", "hacerme los pies", "hacer los pies",
                      "belleza de pies"),
                     ("pedicur", "pies"), tambien=("peluqueria",),
                     otra_cosa=_una_por_una(("masaje", "reflexolog", "depil"), _DE_UNAS)),
    ServicioConocido("masajes", "estetica", ("masajes", "masaje"), ("masaje",), tambien=("kinesiologia",)),
    ServicioConocido("alisado", "peluqueria",
                     ("alisado", "alisarme", "keratina", "queratina", "botox capilar", "shock de keratina"),
                     ("alisado", "keratina", "queratina", "botox capilar")),
    ServicioConocido("corte-de-pelo", "peluqueria",
                     # Sin «cortarme» solo: «cortarme la barba» es de barbería.
                     ("corte de pelo", "corte de cabello", "cortarme el pelo", "cortar el pelo", "corte"),
                     ("corte",), tambien=("barberia",)),
    ServicioConocido("color", "peluqueria",
                     ("tintura", "color", "mechas", "reflejos", "balayage", "tenirme", "tenir", "tenido", "tinte",
                      "decoloracion"),
                     ("tintura", "color", "mechas", "reflejos", "balayage", "tinte", "decoloracion")),
    ServicioConocido("peinado", "peluqueria", ("peinado", "peinarme", "brushing"), ("peinado", "brushing")),
    ServicioConocido("tratamiento-capilar", "peluqueria",
                     ("nutricion capilar", "tratamiento capilar", "bano de crema"),
                     ("capilar", "bano de crema"), tambien=("estetica", "barberia"),
                     otra_cosa=_una_por_una(("implante", "trasplante", "injerto"),
                                            ("tratamiento", "nutricion", "hidratacion", "bano de crema"))),
    ServicioConocido("barba", "barberia",
                     ("arreglo de barba", "perfilado de barba", "corte y barba", "cortarme la barba",
                      "recortarme la barba", "barba", "afeitado", "afeitarme"),
                     ("barba", "afeitado"), tambien=("peluqueria",)),
    ServicioConocido("sesion-de-kinesiologia", "kinesiologia",
                     ("sesion de kinesiologia", "sesiones de kinesiologia", "sesion de kinesio", "sesiones de kinesio",
                      "sesion de kine", "sesiones de kine", "rehabilitacion"),
                     ("sesion", "rehabilitacion")),
    ServicioConocido("consulta-nutricional", "nutricion",
                     ("consulta nutricional", "consulta con nutricionista", "consulta con la nutricionista",
                      "consulta con el nutricionista", "plan de alimentacion", "plan alimentario"),
                     ("consulta", "plan")),
    ServicioConocido("peluqueria-canina", "veterinaria",
                     ("peluqueria canina", "peluqueria para perros", "bano y corte", "banar al perro",
                      "banar a la perra"),
                     ("peluqueria", "bano")),
    ServicioConocido("castracion", "veterinaria", ("castracion", "castrar", "esterilizacion"),
                     ("castracion", "esterilizacion")),
    ServicioConocido("vacunacion", "veterinaria",
                     ("vacunacion", "vacunas", "vacuna", "vacunar", "vacunarlo", "vacunarla", "antirrabica",
                      "sextuple", "quintuple", "triple felina"),
                     ("vacuna", "antirrabica")),
    ServicioConocido("consulta-veterinaria", "veterinaria",
                     ("consulta veterinaria", "consulta con el veterinario", "consulta con la veterinaria",
                      "control veterinario"),
                     ("consulta", "control")),
)

# Todas las maneras, de la más larga a la más corta: «depilación láser» se reconoce antes que «depilación».
_MANERAS = sorted(((manera, conocido) for conocido in SERVICIOS_CONOCIDOS for manera in conocido.maneras),
                  key=lambda fila: (-len(fila[0]), fila[0]))

_PALABRAS_DE_MANERAS = frozenset(palabra for manera, _ in _MANERAS for palabra in manera.split())
# Maneras de una sola palabra que también se usan fuera de su rubro («implante capilar», «extracción de puntos
# negros»): valen como ese servicio solo si el texto nombra el rubro («implante dental») o vino la categoría. Si no, se
# buscan como palabras en el nombre del servicio, en todos los rubros.
_PIDEN_SU_RUBRO = frozenset(("implante", "implantes", "extraccion"))
# A quién se lleva: con una de estas palabras el pedido es para una veterinaria, diga lo que diga el resto.
_MASCOTAS = frozenset(("perro", "perra", "perros", "perrito", "perrita", "gato", "gata", "gatos", "gatito", "gatita",
                       "cachorro", "cachorra", "cachorros", "mascota", "mascotas", "caniche", "michi"))
_PARA_UNA_MASCOTA = (  # (palabras que lo piden, renglón de la tabla)
    (("peluqueria", "peluquero", "peluquera", "pelu", "corte", "cortarle", "bano", "banar", "banarlo", "banarla"),
     "peluqueria-canina"),
    (("consulta", "control", "revision", "chequeo"), "consulta-veterinaria"),
)

# Palabras que no dicen qué servicio es: no se buscan en el nombre.
_SUELTAS = frozenset(("de", "del", "la", "las", "el", "los", "un", "una", "unos", "unas", "en", "con", "para", "por", "y",
                      "o", "a", "al", "que", "me", "mi", "turno", "turnos", "quiero", "necesito", "busco", "sacar",
                      "reservar", "cerca", "hoy", "manana",
                      # Cómo se pide, a quién se lleva y otras palabras que no nombran un servicio (pedido.py).
                      "hola", "buenas", "gracias", "favor", "porfa", "queria", "quisiera", "necesitaria", "buscando",
                      "buscame", "conseguime", "tienen", "tenes", "hay", "hora", "horario", "cita", "reserva", "pedir",
                      "hacerme", "hacer", "ponerme", "poner", "llevar", "traer", "mis", "hijo", "hija", "nene", "nena",
                      "urgente", "ya", "lo", "le", "se", "te", "si", "puede", "puedo", "ser", "es", "esta",
                      "este", "algun", "alguna", "zona", "barrio", "tengo", "como", "cuando", "donde", "sin", "muy",
                      "mas", "bien", "ir", "ver", "falta", "posible", "antes", "cualquier", "dia", "dias"))
# Con eñe son otra palabra: «uñas» no es el artículo «unas». Escritas así, se buscan en el nombre del servicio.
_CON_ENIE_SON_OTRA = frozenset(("una", "unas"))
_PALABRA = re.compile(r"[a-z0-9]+")
_UN_EXTRA = re.compile(r"\b(?:con|incluye)\b|[(\[:.|–—]|\s-\s*")
# Lo que se hace, a diferencia de dónde: «masaje facial» es otra cosa, y «radiofrecuencia y masaje facial» no es seguro.
_SE_HACEN = frozenset(("relleno", "botox", "masaje", "depil", "lifting", "maquillaje", "reflexolog"))
# «Limpieza (cejas)», «Láser: manchas»: después de una palabra que sola no dice qué es, el signo no suma un extra: aclara.
_SOLA_NO_DICE = re.compile(r"\s*\w+(?: profunda| premium| completa| express)?\s*")
_UNA_ACLARACION = re.compile(r"\s*[(\[:.|–—-]\s*(?:(?:de|en|para|la|las|el|los) )*(?!con\b|incluye\b|masaje|reflexolog|depil)")
_NO_DICE_QUE_ES = re.compile(  # «sin manchas ni cicatrices», «no se aplica en tatuajes»; «masaje incluido», «cejas de regalo»
    r"\b(?:sin|no|evita|apto|apta|excepto|salvo)\b(?: (?:apto|apta|deja|para|de|en|es|se|aplica|hace|sobre))* \w+"
    r"(?:(?:\s*,\s*|\s+(?:ni|y|o)\s+)\w+)*|"
    r"\b(?:post?[\s-]+|(?:despues|luego) de )(?:de |un |una )*\w+|"  # «Mesoterapia capilar post trasplante»
    r"\b\w+(?: de \w+)? (?:incluid[oa]s?|de regalo|gratis|de cortesia|sin cargo|opcional(?:es)?)\b")
_SEPARA = re.compile(r"[,;/+&]|\b(?:y|e|o|u|mas)\b")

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


def es_del_vocabulario(palabra: str) -> bool:
    """¿Esa palabra (sin tildes, en minúscula) nombra una categoría o es parte de una manera de pedir un servicio?"""
    return _categoria_nombrada([palabra])[0] is not None or palabra in _PALABRAS_DE_MANERAS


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
    dichas: tuple[str, ...] = ()  # con renglón: las palabras del pedido que nombran algo
    palabras: tuple[str, ...] = ()  # sin renglón: todas tienen que estar en el nombre del servicio
    demo: bool = False  # el texto dice «demo»: se busca solo entre los negocios de demostración

    def le_sirve(self, nombre_del_servicio: str | None) -> bool:
        """¿El nombre que el negocio le puso al servicio es lo que se pidió? (La categoría se mira aparte.)"""
        nombre = normal(nombre_del_servicio)
        if self.conocido is not None:
            return any(re.search(rf"\b{re.escape(palabra)}", nombre) for palabra in self.conocido.en_el_nombre)
        return all(re.search(rf"\b{re.escape(palabra)}", nombre) for palabra in self.palabras)

    def es_un_parecido(self, nombre_del_servicio: str | None) -> bool:
        """De los que le sirven: ¿seguro que es otro servicio? («Limpieza de cejas» para una facial). Ante la duda, no."""
        if self.conocido is None or not self.conocido.otra_cosa:
            return False
        # «Láser axilas (sin manchas)», «Láser rostro, no apto manchas»: lo que no es o para quién sirve no dice qué es.
        texto = _NO_DICE_QUE_ES.sub(" ", _sin_tildes(nombre_del_servicio or "").casefold())

        def dice(trozo: str, raices: tuple[str, ...]) -> bool:
            return any(trozo.strip().startswith(raiz[1:]) if raiz[0] == "^" else re.search(rf"\b{re.escape(raiz)}", trozo)
                       for raiz in raices)  # «^facial»: arranca así

        def nombro(raices: tuple[str, ...]) -> bool:
            return any(palabra.startswith(raices) or f"{palabra}s" in raices for palabra in self.dichas)  # «pie», «ceja»

        def es_otra(trozo: str) -> bool:
            return any(dice(trozo, otras) and not dice(trozo, lo_pedido) and not nombro(otras)
                       and (not si_dijo or nombro(si_dijo)) for otras, lo_pedido, si_dijo in self.conocido.otra_cosa)

        if not es_otra(texto):
            return False
        # «Radiofrecuencia y masaje facial»: arranca con otro tratamiento, que no está en ninguna lista. No es seguro.
        antes, *despues = _SEPARA.split(texto)
        todas = tuple(raiz for otras, lo_pedido, _ in self.conocido.otra_cosa for raiz in (*otras, *lo_pedido))
        if despues and re.search(r"\w{4}", antes) and not dice(antes, (*todas, *self.conocido.en_el_nombre)) and not any(
                dice(texto, otras) for otras, _, _ in self.conocido.otra_cosa if not set(otras) <= _SE_HACEN):
            return False
        # Lo pedido con algo más también es lo pedido: «Limpieza profunda con masaje de manos», «Kapping (masaje de
        # regalo)», «Esmaltado y cejas». Pero «Masaje de manos y pies» es un masaje: ahí «pies» solo dice dónde.
        adelante = _UN_EXTRA.split(texto)[0]
        if _SOLA_NO_DICE.fullmatch(adelante) and (aclara := _UNA_ACLARACION.match(texto, len(adelante.rstrip()))):
            if any(dice(texto[aclara.end():].split(" ")[0], otras) for otras, _, _ in self.conocido.otra_cosa):
                adelante = texto
        primero, *otros = _SEPARA.split(texto)
        nombran = tuple(raiz for raiz in self.conocido.en_el_nombre if raiz not in ("manos", "pies"))
        return not any(dice(trozo, raices) and not es_otra(trozo) for trozo, raices in (
            (adelante, self.conocido.en_el_nombre), (primero, self.conocido.en_el_nombre), *((otro, nombran) for otro in otros)))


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
    nombrada, resto = _categoria_nombrada(palabras)
    para_mascota = categoria in (None, "veterinaria") and any(p in _MASCOTAS for p in palabras)
    for manera, conocido in _MANERAS:
        if para_mascota and conocido.categoria != "veterinaria":
            continue  # «peluquería para mi perro» no es una peluquería de personas
        if manera in _PIDEN_SU_RUBRO and conocido.categoria not in (categoria, nombrada):
            continue
        if (not categoria or categoria in (conocido.categoria, *conocido.tambien)) \
                and re.search(rf"\b{re.escape(manera)}\b", texto):
            return Pedido(categoria=categoria or conocido.categoria, tambien=() if categoria else conocido.tambien,
                          conocido=conocido, demo=demo,
                          dichas=tuple(p for p in palabras if (p not in _SUELTAS or p in con_enie) and len(p) > 1))
    if para_mascota:
        for lo_piden, clave in _PARA_UNA_MASCOTA:
            if any(p in lo_piden for p in palabras):
                return Pedido(categoria="veterinaria", demo=demo,
                              conocido=next(c for c in SERVICIOS_CONOCIDOS if c.clave == clave))
        return Pedido(categoria="veterinaria", demo=demo,
                      palabras=tuple(p for p in _categoria_nombrada([p for p in palabras if p not in _MASCOTAS])[1]
                                     if p not in _SUELTAS and len(p) > 1))
    return Pedido(categoria=categoria or nombrada, demo=demo,
                  palabras=tuple(p for p in resto if (p not in _SUELTAS or p in con_enie) and len(p) > 1))


def _escritas_con_enie(que: str | None) -> set[str]:
    """Las palabras de _CON_ENIE_SON_OTRA que el texto trae con eñe («uñas»), como quedan sin tildes («unas»)."""
    crudas = re.findall(r"\w+", unicodedata.normalize("NFC", que or "").casefold())
    return {normal(palabra) for palabra in crudas if "ñ" in palabra} & _CON_ENIE_SON_OTRA
