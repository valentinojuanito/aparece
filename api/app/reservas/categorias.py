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
    # Si alguna palabra de «en_el_nombre» también es de otros servicios («limpieza» de cejas, relleno «facial»), qué
    # tiene que decir el nombre para ser justo lo pedido: todas las palabras de alguno de estos grupos. Lo que coincide
    # y no llega es un parecido: se muestra aparte y con su rótulo. Vacío: todo lo que coincide es lo pedido.
    lo_justo: tuple[tuple[str, ...], ...] = ()
    # Al revés, pares (otra cosa, salvo): con una de las primeras palabras en el nombre es un parecido, salvo que también
    # diga una de las segundas («Esmaltado de pies» para una manicura; no «Esmaltado de manos y pies»). Si la
    # persona nombró esa otra cosa («esmaltado de pies», «borrar tatuajes con láser»), el grupo no cuenta.
    otra_cosa: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()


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
                     lo_justo=(("limpieza",), ("higiene", "facial"), ("higiene", "cutis")),
                     otra_cosa=tuple(((raiz,), ("facial", "cutis", "cara", "rostro")) for raiz in (
                         "espalda", "corporal", "cejas", "pestana", "manos", "pies", "unas", "dental", "barba", "capilar"))),
    ServicioConocido("depilacion-laser", "estetica",
                     ("depilacion laser", "depilacion definitiva", "laser"), ("laser", "definitiva"),
                     # «Láser espalda», «Láser cuerpo entero»: en una estética es depilación, salvo que diga otra cosa.
                     otra_cosa=tuple(((raiz,), ("depil",)) for raiz in (
                         "tatuaje", "mancha", "cicatri", "estria", "rejuvenec", "hongo", "varic", "acne"))),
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
                     lo_justo=(("manicur",), ("unas",), ("esmalt",), ("semipermanente",), ("kapping",), ("capping",),
                               ("belleza", "manos"), ("spa", "manos"), ("semi", "manos")),
                     otra_cosa=((("pies", "pedicur"), ("manos", "manicur")), (("masaje", "reflexolog", "depil"), ()),
                                (("maquillaje", "delineado", "micropigment", "cejas", "pestanas", "labios"),
                                 ("manos", "manicur", "unas", "kapping", "capping")))),
    ServicioConocido("pies", "estetica",
                     ("pedicura", "pedicuria", "pedicure", "pedicuro", "hacerme los pies", "hacer los pies",
                      "belleza de pies"),
                     ("pedicur", "pies"), tambien=("peluqueria",), lo_justo=(("pedicur",), ("belleza", "pies"), ("esmalt", "pies"), ("semi", "pies"),
                               ("unas", "pies"), ("spa", "pies"), ("manicur", "pies"), ("kapping", "pies"), ("capping", "pies")),
                     otra_cosa=((("masaje", "reflexolog", "depil"), ()),)),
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
                     lo_justo=(("nutricion", "capilar"), ("tratamiento", "capilar"), ("hidratacion", "capilar"),
                               ("bano de crema",))),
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
_SEPARA = re.compile(r"[,;/+&]|\b(?:y|e|o|u|mas)\b")
# Lo que dura o de qué clase es: no dice que sea otro servicio.
_CUANTO = frozenset(("min", "mins", "minuto", "minutos", "h", "hs", "hora", "horas", "x", "sesion", "sesiones", "express", "expres",
                     "completo", "completa", "completos", "completas", "tradicional", "premium", "vip", "clasica", "clasico",
                     "simple", "basica", "basico", "comun", "full", "integral"))

_PARA_QUIEN = frozenset(("hombre", "hombres", "mujer", "mujeres", "nino", "ninos", "nina", "ninas", "adulto", "adultos", "caballero",
                         "caballeros", "dama", "damas", "masculino", "masculina", "femenino", "femenina", "unisex", "embarazada",
                         "embarazadas"))

# «Depilación láser espalda» no pide un «Borrado de tatuajes láser espalda».
_DONDE_DEL_CUERPO = frozenset(("espalda", "rostro", "cara", "pierna", "piernas", "axila", "axilas", "brazo", "brazos", "cuello",
                               "escote", "pecho", "abdomen", "bikini", "cavado", "bozo", "cuerpo", "entero", "corporal", "media",
                               "profunda", "profundo", "definitiva", "definitivo"))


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
        """De los que le sirven: ¿coincide el nombre, pero puede ser otro servicio? («Limpieza de cejas» para una facial)"""
        if self.conocido is None:
            return False
        nombre = normal(nombre_del_servicio)

        def dice(palabra: str) -> bool:
            return re.search(rf"\b{re.escape(palabra)}", nombre) is not None

        def lo_dice(dicha: str) -> bool:  # «masajes» también es un «Masaje de manos»
            if len(dicha) < 4:  # «re buena» no pide un «Relleno»
                return dicha in nombre.split()
            return dice(dicha) or (len(dicha) > 4 and dicha.endswith("s") and dice(dicha[:-1]))

        # Se llama como lo pidió. Una palabra sola no alcanza: «hacerme las manos» no es un «Masaje de manos», ni «láser
        # espalda» un «Borrado de tatuajes láser espalda».
        dicen_que = [p for p in self.dichas if p not in _DONDE_DEL_CUERPO | _CUANTO | _PARA_QUIEN | {"manos", "pies"}]
        if len(dicen_que) > 1 and all(map(lo_dice, self.dichas)):
            return False
        # Ante la duda es lo pedido, como siempre: solo se aparta lo que la persona no nombró de ninguna manera.
        if not _y_otra_cosa(nombre_del_servicio, self.conocido) and any(
                any(map(dice, otras)) and not any(map(dice, salvo)) and not any(p.startswith(otras) for p in self.dichas)
                for otras, salvo in self.conocido.otra_cosa):
            return True
        # Nombró algo más («limpieza facial y de cejas», «uñas de los pies») y el servicio lo dice: también lo pidió.
        suyas = {palabra for manera in self.conocido.maneras for palabra in manera.split()} | _CUANTO | _PARA_QUIEN | _DONDE_DEL_CUERPO
        suyas -= {raiz for otras, _ in self.conocido.otra_cosa for raiz in otras}
        if any(lo_dice(p) for p in self.dichas if p not in suyas and not p.startswith(self.conocido.en_el_nombre)):
            return False
        if not self.conocido.lo_justo:
            return False
        # Una sola palabra («Limpieza», «Limpieza premium 60 min», en una estética) no dice que sea otra cosa.
        nombran = [p for p in _PALABRA.findall(nombre) if p not in _SUELTAS | _CUANTO | _PARA_QUIEN | {"profundo", "profunda"} and p.isalpha()]
        solo_eso = len(nombran) == 1 or set(nombran) == {"manos", "pies"}
        return not solo_eso and not any(all(map(dice, grupo)) for grupo in self.conocido.lo_justo)


def _y_otra_cosa(texto: str | None, conocido: ServicioConocido) -> bool:
    """¿El nombre dice ese servicio y, separada, otra cosa? «Esmaltado y cejas» sí; «esmaltado de pies» es una sola."""
    otras = [raiz for grupo, _ in conocido.otra_cosa for raiz in grupo]

    def solo_ese(trozo: str) -> bool:
        return any(re.search(rf"\b{raiz}", trozo) for raiz in conocido.en_el_nombre) \
            and not any(re.search(rf"\b{raiz}", trozo) for raiz in otras)

    texto = _sin_tildes(texto or "").casefold()
    trozos = [normal(trozo) for trozo in _SEPARA.split(texto)]
    # «Limpieza profunda con masaje de manos» es lo de adelante; «Borrado de tatuajes con láser», también.
    return (len(trozos) > 1 and any(map(solo_ese, trozos))) or solo_ese(normal(re.split(r"\b(?:con|incluye)\b", texto)[0]))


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
