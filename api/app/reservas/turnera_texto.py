"""«Pasame tu horario»: de un texto como el que manda un negocio por WhatsApp a un borrador de turnera.

    «lunes a viernes de 9 a 13 y de 15 a 19, sábados de 9 a 12, cada 30, la Dra. Paz solo martes y jueves»

- Es un intérprete de reglas fijas: no usa ninguna IA ni sale a internet (decisiones.md, «La turnera»). Por eso no
  cuesta nada y da siempre lo mismo. Para un texto que no entiende está «Pegar turnera» (TurneraPegada): un JSON con
  formato fijo, que Aparecé puede pedirle a Claude con el mensaje de alta-negocio.md.
- El texto es un dato, nunca una orden: lo único que sale de acá son días, horas, cada cuánto y nombres de
  profesionales. Una frase que no habla de eso («borrá todo», «poné los precios en 0») termina en «sin_entender» y no
  hace nada.
- Lo que no se entiende se pregunta, no se inventa: «de 3 a 7» no se toma como de 15 a 19, se pregunta.
- No guarda nada: ni el texto ni el borrador. El borrador se dibuja, se corrige y recién se publica al confirmar, por
  el camino de siempre (turnera.py y el alta).
"""

import re
import unicodedata
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator

from .disponibilidad import DIAS_SEMANA, DatoInvalido
from .modelos import MINUTOS_BLOQUE
from .textos import limpiar
from .turnera import Tramo, _Datos, _hhmm, sin_pisarse

LARGO_MAXIMO = 2000
GRILLA_MAXIMA = 240
TOPE_DE_AVISOS = 12
TOPE_DE_FRANJAS = 42  # por profesional: 6 por día


class ProfesionalDelBorrador(_Datos):
    nombre: Annotated[str, Field(max_length=120)] | None = Field(
        None, description="A quién le toca. null: a todos los que no se nombran aparte.")
    horario: list[Tramo] = Field(max_length=TOPE_DE_FRANJAS)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str | None) -> str | None:
        return limpiar(valor, 120) or None

    @model_validator(mode="after")
    def _en_orden(self) -> Self:
        sin_pisarse([(t.dia, *t.minutos) for t in self.horario])
        return self


class TurneraPegada(_Datos):
    """El JSON de «Pegar turnera»: nada más que esto. Un campo de más se rechaza."""
    grilla_minutos: int | None = Field(None, ge=MINUTOS_BLOQUE, le=GRILLA_MAXIMA, multiple_of=MINUTOS_BLOQUE,
                                       description="Cada cuántos minutos puede empezar un turno.")
    profesionales: list[ProfesionalDelBorrador] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _sin_repetir(self) -> Self:
        nombres = [(_plano(p.nombre).strip() if p.nombre else None) for p in self.profesionales]
        if len(set(nombres)) < len(nombres):
            raise ValueError("hay dos profesionales con el mismo nombre")
        return self


class BorradorDeTurnera(_Datos):
    """Lo que se entendió. No está guardado: es para dibujarlo, corregirlo y confirmar."""
    grilla_minutos: int | None
    profesionales: list[ProfesionalDelBorrador]
    preguntas: list[str] = Field(description="Lo que hay que preguntarle al negocio antes de confirmar.")
    sin_entender: list[str] = Field(description="Los pedazos del texto que no se usaron.")


# --- El texto, llano y del mismo largo que el original (para poder volver a él) ---


def _plano(texto: str) -> str:
    """En minúscula y sin tildes, carácter por carácter: el resultado mide lo mismo que el original."""
    llano = []
    for letra in texto:
        if letra in "\n\r":
            llano.append("\n")
            continue
        base = next((c for c in unicodedata.normalize("NFKD", letra) if not unicodedata.combining(c)), " ")
        base = base.lower()[:1] or " "
        llano.append("n" if letra in "ñÑ" else base if base.isprintable() else " ")
    return "".join(llano)


def _mismo_largo(patron: str, reemplazo, texto: str) -> str:
    def cambiar(m: re.Match) -> str:
        nuevo = reemplazo(m) if callable(reemplazo) else m.expand(reemplazo)
        return nuevo.ljust(len(m.group(0)))[:len(m.group(0))]
    return re.sub(patron, cambiar, texto)


_ABREVIATURAS = r"\b(dra|dr|lic|od|hs|hrs|lun|mar|mie|mier|jue|vie|sab|dom|min|a|p)\."


# Los días con todas las letras, para reconocer uno mal escrito («biernes», «juves», «savados», «miercoels»).
_DIAS_ENTEROS = {"lunes": "lun", "martes": "mar", "miercoles": "mie", "jueves": "jue", "viernes": "vie",
                 "sabado": "sab", "sabados": "sab", "domingo": "dom", "domingos": "dom"}
# Las horas con letras («de nueve a trece»). Sin «una» ni «uno», que casi nunca son una hora en estos textos.
_NUMEROS = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
            "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
            "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuna": 21, "veintiuno": 21, "veintidos": 22,
            "veintitres": 23}
_NUMERO_EN_LETRAS = "(?:" + "|".join(sorted(_NUMEROS, key=len, reverse=True)) + ")"


def _como_suena(palabra: str) -> str:
    return palabra.replace("v", "b").replace("z", "s")


def _a_un_error(una: str, otra: str) -> bool:
    """¿Se diferencian en una sola letra de más, de menos, cambiada o en dos vecinas cruzadas?"""
    if una == otra or abs(len(una) - len(otra)) > 1:
        return una == otra
    if len(una) == len(otra):
        distintas = [i for i in range(len(una)) if una[i] != otra[i]]
        return len(distintas) == 1 or (len(distintas) == 2 and distintas[1] == distintas[0] + 1
                                       and una[distintas[0]] == otra[distintas[1]]
                                       and una[distintas[1]] == otra[distintas[0]])
    corta, larga = sorted((una, otra), key=len)
    return any(larga[:i] + larga[i + 1:] == corta for i in range(len(larga)))


def _dia_mal_escrito(m: re.Match) -> str:
    """El día que quiso escribir, abreviado (mide menos que la palabra: el texto no cambia de largo). Solo palabras de 5
    letras o más que no son otra cosa y que están donde va un día: pegadas a otro día («lunes a biernes», «juves y
    viernes»), después de «menos» o justo antes de las horas («savados de 9 a 12»). «Consultorio en Núñez», «color y
    luces» y un apellido después de un título («Dra. Laura Sabato») quedan como están."""
    palabra = m.group(0)
    if palabra in _DIAS or palabra in _RELLENO or palabra in _NO_SON_DIAS or len(palabra) < 5:
        return palabra
    antes, despues = m.string[:m.start()], m.string[m.end():]
    if any(anterior.rstrip(".") in _TITULOS for anterior in antes.split()[-3:]):
        return palabra
    if not (_DESPUES_DE_UN_DIA.search(antes) or _ANTES_DE_UN_DIA.match(despues) or _ANTES_DE_LAS_HORAS.match(despues)):
        return palabra
    suena = _como_suena(palabra)
    parecidos = {corto for entero, corto in _DIAS_ENTEROS.items() if _a_un_error(suena, _como_suena(entero))}
    return parecidos.pop() if len(parecidos) == 1 else palabra


def _preparar(texto: str) -> str:
    llano = _plano(texto)
    llano = _mismo_largo(r"(\d{1,2})[.,](\d{2})(?!\d)", r"\1:\2", llano)  # 9.30 → 9:30
    llano = _mismo_largo(r"\b([ap])\.\s?m\b\.?", lambda m: m.group(1) + "m", llano)  # a.m. → am
    llano = _mismo_largo(_ABREVIATURAS, r"\1 ", llano)  # «dra.» no corta la oración
    # Dos veces: en «lunes, mircoles y juves» el segundo se reconoce cuando el primero ya es un día.
    llano = _mismo_largo(r"[a-z]+", _dia_mal_escrito, llano)
    llano = _mismo_largo(r"[a-z]+", _dia_mal_escrito, llano)
    # «de nueve a trece», «desde las ocho hasta las doce y media», «cada dos horas»: solo donde va una hora.
    llano = _mismo_largo(r"\b(de|las|la|a|cada|desde|hasta)(\s+)(" + _NUMERO_EN_LETRAS + r")\b",
                         lambda m: m.group(1) + m.group(2) + str(_NUMEROS[m.group(3)]), llano)
    return llano


# --- Las piezas ---

_DIAS = {"lunes": 0, "lun": 0, "martes": 1, "mar": 1, "miercoles": 2, "mie": 2, "mier": 2, "jueves": 3, "jue": 3,
         "viernes": 4, "vie": 4, "sabado": 5, "sabados": 5, "sab": 5, "domingo": 6, "domingos": 6, "dom": 6}
_DIA = "(?:" + "|".join(sorted(_DIAS, key=len, reverse=True)) + ")"
_INICIALES = {"l": 0, "lu": 0, "v": 4, "vi": 4, "s": 5, "sa": 5}  # solo en «L a V», «L-S»: sueltas no son un día
# Dónde va un día, para reconocer uno mal escrito (_dia_mal_escrito).
_UNE_DIAS = r"(?:\s*,\s*|\s+(?:a|al|y|e|o|hasta(?:\s+el)?)\s+|\s*[-–—/]\s*)"
_DESPUES_DE_UN_DIA = re.compile(r"(?:\b" + _DIA + _UNE_DIAS + r"|\b(?:menos|excepto|salvo)\s+(?:(?:el|los)\s+)?)$")
_ANTES_DE_UN_DIA = re.compile(r"(?:\s+(?:a|al|y|e|o|hasta(?:\s+el)?)\s+|\s*[-–—/]\s*)" + _DIA + r"\b")
_ANTES_DE_LAS_HORAS = re.compile(r"\s*:?\s*(?:(?:de|desde)\s+)?(?:las?\s+)?\d")
_H = r"(\d{{1,2}})(?::(\d{{2}}))?(?:\s*y\s+(media|cuarto))?(?:\s*(?:hs|hrs|horas|h)\b)?(?:\s*(am|pm)\b)?"
_TITULOS = {"dra": "Dra.", "doctora": "Dra.", "dr": "Dr.", "doctor": "Dr.", "lic": "Lic.", "licenciada": "Lic.",
            "licenciado": "Lic.", "od": "Od.", "odontologa": "Od.", "odontologo": "Od."}

_PIEZAS = (
    # «todos los días menos el domingo», «de lunes a viernes salvo los miércoles»: el día que sigue no se atiende. Va
    # primero: mira el día que sigue antes de que lo tomen las piezas de los días.
    ("menos", re.compile(r"\b(?:menos|excepto|salvo)(?=\s+(?:(?:el|los|las|la)\s+)?" + _DIA + r"\b)")),
    ("resto", re.compile(r"\b(?:el\s+resto|los\s+demas|las\s+demas|los\s+otros|todos\s+los\s+demas)\b")),
    ("profesional", re.compile(r"\b(?:(?:el|la)\s+)?(" + "|".join(sorted(_TITULOS, key=len, reverse=True)) + r")\s+")),
    ("grilla", re.compile(r"\b(?:cada|turnos?\s+(?:de|cada))\s+(?:(hora\s+y\s+media)|(media\s+hora)|(?:una\s+)?(hora)\b"
                          r"|(\d)\s*(?:horas?|hs|h)\b(\s+y\s+media)?|(\d{1,3})\s*(?:minutos|min|m|')?(?![\d:])"
                          # «turnos de 10 a 18» son horas, no una grilla de 10 minutos.
                          r"(?!\s*(?:a|al|hasta|-|–|—)\s*(?:las?\s+)?\d))")),
    ("horas", re.compile(r"(?:\b(?:de|desde)\s+(?:las?\s+)?)?(?<![\d:])" + _H.format() + r"\s*(?:a|al|hasta|-|–|—)\s*"
                         r"(?:las?\s+)?" + _H.format() + r"(?![\d:])(?:\s+de\s+la\s+(manana|tarde|noche))?")),
    ("dias", re.compile(r"\b(?:de\s+)?(" + _DIA + r")\s+(?:a|al|hasta(?:\s+el)?)\s+(" + _DIA + r")\b")),
    # «Lun-Vie», «lunes – sábado». No «lun-mie-vie», que es una lista: ahí cada día va suelto.
    ("dias", re.compile(r"(?<![-–—/])(?<![-–—/]\s)\b(" + _DIA + r")\s?[-–—]\s?(" + _DIA + r")\b(?!\s?[-–—/]\s?[a-z])")),
    ("dias", re.compile(r"\b(lu?)\s+a\s+(vi?|sa?)\b(?!\s?[-–—/])")),
    ("dias", re.compile(r"(?<![-–—/])\b(lu?)\s?[-–—]\s?(vi?|sa?)\b(?!\s?[-–—/]\s?[a-z])")),
    ("dias", re.compile(r"\b(todos\s+los\s+dias|dias\s+habiles|dias\s+de\s+semana|entre\s+semana|de\s+semana"
                        r"|fines?\s+de\s+semana|finde)\b")),
    ("dias", re.compile(r"\b(" + _DIA + r")\b")),
    ("cerrado", re.compile(r"\b(?:cerrado|cerrados|cerramos|franco|no\s+(?:se\s+)?(?:atiendo|atendemos|atiende|abrimos|abre"
                           r"|trabaja|trabajo|trabajamos))\b")),
    ("solo", re.compile(r"\b(?:solo|solamente|unicamente)\b")),
)
# Palabras que acompañan y no dicen nada: lo que queda después de sacarlas es lo que no se entendió.
_RELLENO = frozenset("""a al atencion atendemos atiende atienden atiendo abierto abrimos abre con consultorio corrido de
del dia dias el en es estamos este hacemos horario horarios hola hs la las lo los manana mi nuestro nuestros por que
se son tarde te tambien trabaja trabajamos trabajo turno turnos un una y e o pasamos paso va van viene vienen los
ademas mas noche semana todos todas buenas buen gracias saludos""".split())
_NO_SON_DIAS = frozenset(("lunar", "lunas", "mares", "marte", "martin", "martes", "juegos", "viene", "vienen", "viernes",
                          "sabido", "sabida", "sabado", "domino", "dominio", "partes", "antes", "lentes", "jueces"))
_ESPECIALES = {"todos los dias": range(7), "dias habiles": range(5), "dias de semana": range(5), "entre semana": range(5),
               "de semana": range(5)}


def _hora(numero: str, minutos: str | None, fraccion: str | None) -> int | None:
    total = int(numero) * 60 + (int(minutos) if minutos else 30 if fraccion == "media" else 15 if fraccion else 0)
    return total if int(numero) <= 24 and (int(minutos) if minutos else 0) < 60 and total <= 24 * 60 else None


def _rango(m: re.Match) -> tuple[int, int] | str:
    """(desde, hasta) en minutos, o la pregunta que hay que hacer si no se puede saber."""
    h1, m1, f1, ap1, h2, m2, f2, ap2, momento = m.groups()
    dicho = " ".join(m.group(0).split())
    desde, hasta = _hora(h1, m1, f1), _hora(h2, m2, f2)
    if desde is None or hasta is None:
        return f"No entendí el horario «{dicho}»: ¿de qué hora a qué hora es?"
    if momento in ("tarde", "noche") and not ap2:
        ap2 = "pm"
    if ap2 == "pm" and int(h2) < 12:
        hasta += 12 * 60
        if not ap1 and int(h1) < 12 and int(h1) < int(h2):  # «de 3 a 7 pm»: las dos son de la tarde
            desde += 12 * 60
    if ap1 == "pm" and int(h1) < 12:
        desde += 12 * 60
    if ap1 == "am" and int(h1) == 12:
        desde -= 12 * 60
    sabe = ap1 or ap2 or momento
    if desde >= hasta or (int(h1) < 7 and not sabe):
        probable = (desde + 12 * 60 if int(h1) < 7 else desde, hasta + 12 * 60 if hasta <= 12 * 60 else hasta)
        if probable[0] < probable[1] <= 24 * 60 and not sabe:
            return f"«{dicho}»: ¿es de {_hhmm(probable[0])} a {_hhmm(probable[1])}?"
        return f"No entendí el horario «{dicho}»: ¿de qué hora a qué hora es?"
    if desde % MINUTOS_BLOQUE or hasta % MINUTOS_BLOQUE:
        return f"«{dicho}»: los horarios van en múltiplos de 5 minutos. ¿Cuál es el horario?"
    return desde, hasta


def _dias(m: re.Match) -> list[int] | str:
    texto = " ".join(m.group(0).split())
    if m.re.groups == 2:  # un rango: «lunes a viernes»
        primero, ultimo = (_DIAS.get(dia, _INICIALES.get(dia)) for dia in (m.group(1), m.group(2)))
        if primero >= ultimo:
            return f"No entendí «{texto}»: ¿qué días son?"
        return list(range(primero, ultimo + 1))
    dicho = " ".join(m.group(1).split())
    if dicho in _DIAS:
        return [_DIAS[dicho]]
    if dicho in _ESPECIALES:
        return list(_ESPECIALES[dicho])
    return [5, 6]  # fin de semana


def _grilla(m: re.Match) -> int | str:
    hora_y_media, media, hora, horas, y_media, numero = m.groups()
    minutos = (90 if hora_y_media else 30 if media else 60 if hora else int(horas) * 60 + (30 if y_media else 0) if horas
               else int(numero))
    if not MINUTOS_BLOQUE <= minutos <= GRILLA_MAXIMA or minutos % MINUTOS_BLOQUE:
        return (f"«{' '.join(m.group(0).split())}»: los turnos van cada 5 minutos o un múltiplo (10, 15, 20, 30…), "
                "hasta 4 horas. ¿Cada cuánto son?")
    return minutos


_PALABRA = re.compile(r"[a-z']+")
_NO_ES_NOMBRE = frozenset(_DIAS) | _RELLENO | {"solo", "solamente", "unicamente", "cerrado", "no", "cada"}


def _nombre(original: str, llano: str, desde: int) -> tuple[str, int]:
    """El nombre que sigue a un título («dra »): hasta 3 palabras con mayúscula, o una sola si el texto vino todo en
    minúscula. Devuelve (nombre, dónde termina); nombre vacío si lo que sigue no es un nombre."""
    palabras, fin = [], desde
    for m in _PALABRA.finditer(llano, desde):
        if llano[fin:m.start()].strip() or len(palabras) == 3 or m.group(0) in _NO_ES_NOMBRE or len(m.group(0)) < 2:
            break
        con_mayuscula = original[m.start()].isupper()
        if palabras and not con_mayuscula:
            break
        palabras.append(original[m.start():m.end()] if con_mayuscula else original[m.start():m.end()].capitalize())
        fin = m.end()
        if not con_mayuscula:
            break
    return " ".join(palabras), fin


def _piezas(original: str, llano: str) -> tuple[list[tuple[int, str, object]], str]:
    """Las piezas de una oración, en orden: (dónde, tipo, valor). Y lo que quedó sin usar."""
    resto, piezas = llano, []
    for tipo, patron in _PIEZAS:
        desde = 0
        while (m := patron.search(resto, desde)) is not None:
            fin = m.end()
            if tipo == "profesional":
                nombre, fin = _nombre(original, resto, m.end())
                if not nombre:
                    desde = m.end()
                    continue
                valor = f"{_TITULOS[m.group(1)]} {nombre}"
            else:
                valor = {"horas": _rango, "dias": _dias, "grilla": _grilla}.get(tipo, lambda _m: None)(m)
            piezas.append((m.start(), tipo, valor))
            resto = resto[:m.start()] + " " * (fin - m.start()) + resto[fin:]
            desde = fin
    return sorted(piezas, key=lambda p: p[0]), resto


class _Lectura:
    """Lo que se va entendiendo. La clave None es «todos los que no se nombran»."""

    def __init__(self):
        self.horario: dict[str | None, dict[int, list[tuple[int, int]]]] = {}
        self.dias_sin_hora: dict[str | None, list[int]] = {}
        self.horas_sin_dia: dict[str | None, list[tuple[int, int]]] = {}
        self.cerrado: dict[str | None, set[int]] = {}
        self.nombres: dict[str, str] = {}  # llano → como se escribe
        self.grillas: list[int] = []
        self.preguntas: list[str] = []
        self.sin_entender: list[str] = []

    def preguntar(self, pregunta: str) -> None:
        if pregunta not in self.preguntas:
            self.preguntas.append(pregunta)

    def quien(self, nombre: str) -> str:
        nombre = limpiar(nombre, 120)  # el tope del borrador: uno más largo no es un nombre
        return self.nombres.setdefault(_plano(nombre), nombre)


def _leer_oracion(original: str, llano: str, lectura: _Lectura) -> None:
    piezas, resto = _piezas(original, llano)
    sobras = [p for p in re.findall(r"[a-z']+|\d+", resto) if p not in _RELLENO and (len(p) > 2 or p.isdigit())]
    if sobras:
        pedazo = limpiar(original, 160)
        if pedazo and pedazo not in lectura.sin_entender:
            lectura.sin_entender.append(pedazo)
        if not piezas:
            return
    # Los días seguidos son un solo grupo: «lunes, miércoles y viernes».
    cosas: list[tuple[str, object]] = []
    for _, tipo, valor in piezas:
        if isinstance(valor, str) and tipo != "profesional":
            lectura.preguntar(valor)
            if tipo == "dias":
                continue
            valor = None
        if tipo == "dias" and cosas and cosas[-1][0] == "dias":
            cosas[-1] = ("dias", sorted({*cosas[-1][1], *valor}))
        else:
            cosas.append((tipo, valor))
    for variante in _por_profesional(cosas):
        _aplicar(variante, lectura)


def _por_profesional(cosas: list[tuple[str, object]]) -> list[list[tuple[str, object]]]:
    """«La Dra. Paz y el Dr. Gómez atienden martes y jueves»: lo que sigue vale para los dos. La oración se lee una vez
    por cada profesional nombrado de corrido."""
    variantes: list[list[tuple[str, object]]] = [[]]
    i = 0
    while i < len(cosas):
        j = i
        while j < len(cosas) and cosas[j][0] == "profesional":
            j += 1
        if j - i > 1 and len(variantes) * (j - i) <= 20:
            variantes = [v + [nombrado] for v in variantes for nombrado in cosas[i:j]]
            i = j
        else:
            for v in variantes:
                v.append(cosas[i])
            i += 1
    return variantes


def _aplicar(cosas: list[tuple[str, object]], lectura: _Lectura) -> None:
    primero = next((tipo for tipo, _ in cosas if tipo in ("horas", "dias")), None)
    quien: str | None = None
    grupo: list[int] | None = None  # los días de los que se está hablando
    con_horas = False
    horas: list[tuple[int, int]] = []  # con las horas antes que los días: las que esperan sus días
    cerrar_lo_que_sigue = False
    exceptuados = False  # el grupo son los días de un «menos el miércoles»: están cerrados salvo que traigan su horario

    def soltar() -> None:
        nonlocal grupo, exceptuados
        if grupo and not con_horas and not exceptuados:
            lectura.dias_sin_hora.setdefault(quien, []).extend(grupo)
        grupo, exceptuados = None, False

    for tipo, valor in cosas:
        if tipo in ("profesional", "resto"):
            soltar()
            if horas:
                lectura.horas_sin_dia.setdefault(quien, []).extend(horas)
            quien = lectura.quien(valor) if tipo == "profesional" else None
            lectura.horario.setdefault(quien, {})
            horas, cerrar_lo_que_sigue = [], False
        elif tipo == "grilla":
            if valor is not None:
                lectura.grillas.append(valor)
        elif tipo == "dias":
            if cerrar_lo_que_sigue:
                lectura.cerrado.setdefault(quien, set()).update(valor)
                cerrar_lo_que_sigue = False
                if grupo is not None and con_horas:
                    # «lunes a viernes de 9 a 13, menos el miércoles, que es de 14 a 18»: los demás ya tienen su
                    # horario; si ahora viene otro, es el del día exceptuado. (En «todos los días menos el domingo de
                    # 10 a 20» el grupo todavía no tiene horas: las que siguen son las de todos.)
                    grupo, con_horas, exceptuados = list(valor), False, True
            elif primero == "horas" and horas:
                dias = lectura.horario.setdefault(quien, {})
                for dia in valor:
                    dias.setdefault(dia, []).extend(horas)
                horas = []
            else:
                soltar()
                grupo, con_horas = list(valor), False
        elif tipo == "horas":
            if valor is None:  # no se entendió: ya se preguntó; esos días no quedan «sin hora» además
                con_horas = con_horas or grupo is not None
                continue
            if primero == "horas" and grupo is None:
                horas.append(valor)
            elif grupo is None:
                lectura.horas_sin_dia.setdefault(quien, []).append(valor)
            else:
                dias = lectura.horario.setdefault(quien, {})
                if exceptuados and not con_horas:  # ese día no cierra: tiene su propio horario, en vez del de los demás
                    lectura.cerrado.get(quien, set()).difference_update(grupo)
                    for dia in grupo:
                        dias[dia] = []
                for dia in grupo:
                    dias.setdefault(dia, []).append(valor)
                con_horas = True
        elif tipo == "menos":
            cerrar_lo_que_sigue = True
        elif tipo == "cerrado":
            if grupo and not con_horas:
                lectura.cerrado.setdefault(quien, set()).update(grupo)
                grupo = None
            else:
                cerrar_lo_que_sigue = True
    soltar()
    if horas:
        lectura.horas_sin_dia.setdefault(quien, []).extend(horas)


def _nombres_de(dias) -> str:
    """«el sábado», «el martes y el jueves»."""
    nombres = [f"el {DIAS_SEMANA[d]}" for d in sorted(set(dias))]
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def _ratos(ratos) -> str:
    return " y ".join(f"de {_hhmm(d)} a {_hhmm(h)}" for d, h in ratos)


def interpretar(texto: object) -> BorradorDeTurnera:
    """El borrador que sale de ese texto. No guarda nada. Errores: DatoInvalido (vacío o demasiado largo)."""
    if not isinstance(texto, str) or not texto.strip():
        raise DatoInvalido("Pegá el horario como lo escribió el negocio.")
    if len(texto) > LARGO_MAXIMO:
        raise DatoInvalido(f"El texto es muy largo: hasta {LARGO_MAXIMO} caracteres. Pegá solo la parte del horario.")
    llano = _preparar(texto)
    lectura = _Lectura()
    desde = 0
    for corte in [m.start() for m in re.finditer(r"[\n;!?]|\.(?=\s|$)", llano)] + [len(llano)]:
        if llano[desde:corte].strip():
            _leer_oracion(texto[desde:corte], llano[desde:corte], lectura)
        desde = corte + 1

    general = lectura.horario.get(None, {})
    for dia in lectura.cerrado.get(None, ()):  # «domingos cerrado» vale para todos
        for dias in lectura.horario.values():
            dias.pop(dia, None)
    for quien, cerrados in lectura.cerrado.items():
        if quien is None:
            continue
        if not lectura.horario.get(quien) and quien not in lectura.dias_sin_hora and quien not in lectura.horas_sin_dia:
            # «La Dra. Paz no atiende los viernes», sin más: atiende como todos, menos esos días.
            if general:
                lectura.horario[quien] = {dia: list(ratos) for dia, ratos in general.items()}
            else:
                lectura.preguntar(f"¿Qué días y en qué horario atiende {quien}? El texto solo dice cuándo no.")
        for dia in cerrados:
            lectura.horario.get(quien, {}).pop(dia, None)
    # Los días que se nombraron sin hora: a un profesional le valen las horas de todos («solo martes y jueves»).
    for quien, dias in lectura.dias_sin_hora.items():
        sueltas = lectura.horas_sin_dia.pop(quien, [])
        faltan = []
        for dia in dict.fromkeys(dias):
            if sueltas:
                lectura.horario.setdefault(quien, {}).setdefault(dia, []).extend(sueltas)
            elif quien is not None and general.get(dia):
                lectura.horario[quien].setdefault(dia, []).extend(general[dia])
            elif dia not in lectura.horario.get(quien, {}):
                faltan.append(dia)
        if faltan:
            de_quien = f"atiende {quien}" if quien else "atienden"
            lectura.preguntar(f"¿En qué horario {de_quien} {_nombres_de(faltan)}?")
    for quien, sueltas in lectura.horas_sin_dia.items():
        de_quien = f"atiende {quien}" if quien else "atienden"
        lectura.preguntar(f"¿Qué días {de_quien} {_ratos(sorted(set(sueltas)))}?")

    profesionales = []
    for quien, dias in lectura.horario.items():
        tramos = []
        for dia, ratos in sorted(dias.items()):
            ratos = sorted(set(ratos))
            if any(siguiente[0] < anterior[1] for anterior, siguiente in zip(ratos, ratos[1:])):
                de_quien = f" de {quien}" if quien else ""
                lectura.preguntar(f"El {DIAS_SEMANA[dia]}{de_quien} quedó con horarios que se pisan ({_ratos(ratos)}): "
                                  "¿cuál vale?")
                continue
            tramos += [Tramo(dia=dia, desde=_hhmm(d), hasta=_hhmm(h)) for d, h in ratos]
        if len(tramos) > TOPE_DE_FRANJAS:
            de_quien = f" de {quien}" if quien else ""
            lectura.preguntar(f"El horario{de_quien} quedó con demasiadas franjas ({len(tramos)}): si atiende de "
                              "corrido, escribilo con una sola hora de inicio y una de fin por día.")
            tramos = []
        if tramos or quien is not None:
            profesionales.append(ProfesionalDelBorrador(nombre=quien, horario=tramos))
    profesionales.sort(key=lambda p: p.nombre is None)  # los nombrados primero; «todos los demás» al final
    grillas = sorted(set(lectura.grillas))
    if len(grillas) > 1:
        lectura.preguntar("Dice más de un «cada cuánto» (" + ", ".join(f"{g} minutos" for g in grillas) + "): ¿cuál vale?")
    if not any(p.horario for p in profesionales) and not lectura.preguntas:
        lectura.preguntar("No encontré ningún horario en el texto: ¿qué días y de qué hora a qué hora atienden?")
    return BorradorDeTurnera(grilla_minutos=grillas[0] if len(grillas) == 1 else None, profesionales=profesionales[:20],
                             preguntas=lectura.preguntas[:TOPE_DE_AVISOS], sin_entender=lectura.sin_entender[:TOPE_DE_AVISOS])


def de_la_pegada(pegada: TurneraPegada) -> BorradorDeTurnera:
    """El borrador de un JSON de «Pegar turnera», ya validado: se dibuja igual que el del texto."""
    return BorradorDeTurnera(grilla_minutos=pegada.grilla_minutos, profesionales=pegada.profesionales, preguntas=[],
                             sin_entender=[])
