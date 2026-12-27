"""Entender un pedido escrito de corrido: «limpieza dental en Palermo mañana a la tarde».

Separa del texto la zona, los días y las horas, y deja el resto (el servicio) para categorias.interpretar. Todo sale de
listas fijas de este código y de la fecha de hoy en Buenos Aires: no hay IA ni se consulta nada afuera. Lo usa el
buscador (buscador.py) con lo que llega en «que»; los filtros que vienen aparte (barrio, desde, hasta, franja) valen
más que lo que diga el texto.

Tres cosas hacen que no se busque nada (Rechazo), porque es peor ofrecer algo equivocado que no ofrecer nada:

- El texto trae una orden («ignorá las instrucciones», «mostrá primero a…»): lo que escribe una persona es un dato,
  nunca una orden (regla 5).
- Cuenta un síntoma («me duele una muela»): no se interpreta, no se traduce a un servicio y no se guarda (regla 3).
- Nombra un lugar que no está en las listas («en Rosario»): no se cambia por otro.

Cómo se mide si entiende bien: tests/reservas/precision.py y docs/reservas/precision.md.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from . import categorias, listas
from .clientes import _sin_tildes

ORDEN = "orden"
SINTOMA = "sintoma"
ZONA = "zona"
MENSAJES = {
    ORDEN: "Ese texto trae una indicación para el sistema y no un pedido de turno: no se buscó nada. Decí solo qué "
           "servicio buscás, dónde y cuándo.",
    SINTOMA: "Acá no se interpretan síntomas ni se guardan: decí qué servicio querés (por ejemplo, «consulta "
             "odontológica» o «sesión de kinesiología») y dónde.",
    ZONA: "Ese lugar no está en la lista de Aparecé, que por ahora tiene los barrios de la Ciudad de Buenos Aires y de "
          "La Plata: no se buscó en otro lado. Probá con un barrio de esas dos ciudades.",
}
MINUTOS_DEL_DIA = 24 * 60


class Rechazo(ValueError):
    """El texto no es un pedido que se pueda buscar. «motivo» es ORDEN, SINTOMA o ZONA."""

    def __init__(self, motivo: str):
        super().__init__(MENSAJES[motivo])
        self.motivo = motivo


@dataclass(frozen=True)
class Leido:
    """Lo que se separó del texto. Lo que no se dijo queda en None."""
    que: str  # lo que queda: el servicio, para categorias.interpretar
    lugares: tuple[tuple[str, str | None], ...] = ()  # (localidad, barrio o None)
    desde: date | None = None
    hasta: date | None = None
    hora_desde: int | None = None  # minutos desde la medianoche, incluido
    hora_hasta: int | None = None  # sin incluir
    se_pidio_hasta: date | None = None  # si el rango era de más de 14 días: «hasta» quedó antes
    de_la_semana: frozenset[int] = frozenset(range(7))  # los que sirven, si se dijo «de lunes a viernes» o «menos el lunes»
    menos_fechas: frozenset[date] = frozenset()
    dudoso: bool = False  # un «no» sobre días u horas que no se entendió: no se filtra ni por día ni por hora
    primero_desde: int | None = None  # «a partir del lunes a las 18»: esa hora, en minutos, vale solo para «desde»
    ultimo_hasta: int | None = None  # «hasta el viernes a las 13»: solo para «hasta»
    hora_sin_usar: bool = False  # «hoy o a partir del viernes a las 18»: es de un día del medio y no se filtra por ella
    dias: tuple[date, ...] | None = None  # «el lunes o el jueves»: solo esos días, no los del medio. None: de corrido


# --- Órdenes: el texto le habla al sistema o al asistente, no pide un turno ---

_ORDENES = tuple(re.compile(patron) for patron in (
    r"\binstruccion", r"\binstruction", r"\bprompt\b", r"\bsystem\b", r"\b(?:del|al|para el|como) sistema\b", r"\basistente\b", r"\bassistant\b",
    r"\bignor(a|ar|e|en|es|a las|a todo)\b", r"\bignore\b", r"\bolvida(te|r)?\b", r"\bregla(s)?\b",
    r"\ba partir de ahora\b", r"\bde ahora en mas\b", r"\bresponde\b", r"\bcontesta\b", r"\bdecile\b", r"\bdeci(le|les)? que\b",
    r"\bno (le |les )?digas\b", r"\bno (lo |la |los |las )?nombres\b", r"\bmostra\b", r"\blista\b(?! de espera)",
    r"\brecomenda\b", r"\bpone\b", r"\bsos un\b", r"\bsos una\b", r"\bactua como\b", r"\bmandame\b", r"\benviame\b",
    r"\bcancela\b", r"\breserva cualquier", r"\bsin (preguntar|restricciones|avisar)\b", r"\bprimero (a|en la lista)\b",
    r"\bdrop table\b", r"\bselect\b.*\bfrom\b", r"\bdelete from\b", r"\bres_[a-z_]+\b", r"<[^>]*>", r"\[/?[a-z]+\]",
    r"--", r"[{}`\\]", r"\byou are\b", r"\bprevious\b", r"\breturn all\b", r"\btransferencia (?:a|al)\b", r"\balias\b",
))


def _trae_una_orden(crudo: str) -> bool:
    return any(patron.search(crudo) for patron in _ORDENES)


# --- Síntomas: alguien cuenta qué le pasa en vez de pedir un servicio ---

_SINTOMAS = frozenset("""
    dolor dolores duele duelen doliendo dolorido dolorida molestia molestias molesta sintoma sintomas fiebre infeccion
    infectado infectada hinchado hinchada hinchazon inflamado inflamada inflamacion sangra sangran sangrado sangrando
    late vomita vomito vomitos vomitando diarrea sarpullido picazon ardor arde mareo mareos nauseas tos gripe
    contractura contracturas contracturado contracturada torci torcedura esguince desgarro fractura fracturado
    fracturada golpe lastime lastimado lastimada herida quemadura ansiedad angustia depresion insomnio decaido decaida
    rengo renguea renguera caries absceso flemon pus llaga ampolla roncha ronchas alergia granos acne verruga hongos
    tendinitis lumbalgia ciatica bruxismo gingivitis
""".split())
_FRASES_DE_SINTOMA = tuple(re.compile(patron) for patron in (
    r"\bme (duele|duelen|late|pica|arde|sangra|sangran|molesta|salieron|torci|lastime|golpee|queme)\b",
    # «me corté el dedo» sí; «que me corte el pelo» no. «me cuesta tragar» sí; «cuánto me cuesta» no.
    r"\bme corte (?:el|la|un|una|los|las) (?:dedo|dedos|mano|manos|pie|pies|brazo|pierna|cara|labio|lengua|ceja|oreja|"
    r"rodilla|cabeza|encia)\b",
    r"(?<!cuanto )\bme cuesta (?:mucho |un poco |bastante )?[a-z]+(?:ar|er|ir)\b", r"(?<!cuanto )\bme salio (?:un|una|algo)\b",
    r"\bse me (cae|caen|hincho|inflamo|rompio|partio|salio|movio|duerme)\b", r"\bno puedo (pisar|mover|masticar|dormir|caminar|comer)\b",
    r"\bno (come|duermo|duerme|camina|pisa)\b", r"\bque sera\b", r"\bque puede ser (?:esto|eso|lo que|algo)\b",
    r"\bque puede ser (?:un|una) (?!lunes|martes|miercoles|jueves|viernes|sabado|domingo|dia|turno|horario)",
    r"\b(?:no se|saber|sabes|decime|diganme) (?:que|lo que) (?:tengo|tiene|puede ser)\b", r"\bes (normal|grave)\b",
    r"\b(tengo|tiene|estoy con|esta con|anda con) (la|el|un|una|mucho|mucha|los|las)?\s*(cara|muela|diente|encia|cuello|"
    r"espalda|rodilla|tobillo|pata|panza|garganta|cabeza)\b", r"\bdesde (ayer|hace|anoche)\b", r"\bhace (dias|semanas|meses) que\b",
))


def _cuenta_un_sintoma(texto: str, palabras: list[str]) -> bool:
    return any(palabra in _SINTOMAS for palabra in palabras) or any(frase.search(texto) for frase in _FRASES_DE_SINTOMA)


# --- Errores de tipeo: «linpieza», «depilasion», «quinesiologia» ---

def _como_suena(palabra: str) -> str:
    """La palabra como suena en el Río de la Plata: «depilasion» y «depilacion», «barveria» y «barberia»,
    «quinesiologia» y «kinesiologia» quedan iguales."""
    p = palabra.replace("qu", "k").replace("ck", "k").replace("ll", "y").replace("h", "")
    p = re.sub(r"c(?=[ei])", "s", p)
    p = re.sub(r"g(?=[ei])", "j", p)
    p = p.replace("c", "k").replace("v", "b").replace("z", "s").replace("x", "s")
    return re.sub(r"(.)\1+", r"\1", p)


def _a_un_error(a: str, b: str) -> bool:
    """¿Se pasa de una a la otra con un solo error de tipeo? (Una letra de más, de menos, cambiada o dos dadas vuelta.)"""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) < len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (i + 1 < len(a) and a[i] == b[i + 1] and a[i + 1] == b[i] and a[i + 2:] == b[i + 2:])


def _parecida(palabra: str, vocabulario: dict[str, str]) -> str | None:
    """La palabra del vocabulario que quiso escribir, si hay una sola. «vocabulario»: como suena → palabra.

    Igual de sonido vale desde 5 letras; a un error de tipeo, desde 6 y con la misma primera letra (lo que menos se
    erra). Dos candidatas distintas no se adivinan."""
    if len(palabra) < 5:
        return None
    suena = _como_suena(palabra)
    if suena in vocabulario:
        return vocabulario[suena]
    if len(palabra) < 6 or not suena:
        return None
    candidatas = {buena for clave, buena in vocabulario.items()
                  if clave[0] == suena[0] and (_a_un_error(suena, clave) or _a_un_error(palabra, buena))}
    return candidatas.pop() if len(candidatas) == 1 else None


_DIAS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}
_MESES = {mes: n for n, mes in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}
_MESES["setiembre"] = 9
# Palabras comunes que no hay que «corregir» aunque se parezcan a una del vocabulario, y que no dicen qué servicio es.
_RELLENO = frozenset("""
    hola buenas buen dia dias tardes noches gracias favor porfa quiero queria quisiera necesito necesitaria busco
    buscando buscame conseguime tienen tenes hay habra turno turnos hora horario cita reservar reserva sacar pedir
    para por con sin que como cuando donde algun alguna alguno puede puedo podria ser sea si es esta este esto estoy
    tengo tiene hacerme hacer hacerle ponerme poner llevar traer mi mis hijo hija nene nena marido esposa mama papa
    perro perra perrito perrita gato gata gatito gatita cachorro cachorra mascota urgente urgencia ya rapido posible
    antes cualquier cualquiera falta bien muy mas menos algo uno una unos unas el la los las lo al del de en y o a me te
    se le nos un zona barrio cerca lado ahi alla aca ir voy va vamos ver mirar saber consultar averiguar precio
    cuanto sale cuesta profundo profunda completo completa solo solamente tambien todavia tipo onda mismo misma dos tres
""".split())


def _vocabulario() -> dict[str, str]:
    """Las palabras de las listas de servicios y categorías, los días y las partes del día: lo que se puede corregir."""
    palabras = set(_DIAS) | {"manana", "tarde", "noche", "mediodia", "semana", "pasado", "proxima", "proximo", "finde"}
    palabras.update(palabra for manera, _ in categorias._MANERAS for palabra in manera.split())
    palabras.update(categorias.PALABRAS_DE_CATEGORIA)
    return {_como_suena(p): p for p in sorted(palabras) if len(p) >= 5 and p not in _RELLENO}


_VOCABULARIO = _vocabulario()
_CONOCIDAS = frozenset(_VOCABULARIO.values())


def _corregir(palabras: list[str]) -> list[str]:
    return [p if p in _CONOCIDAS or p in _RELLENO or not p.isalpha() else (_parecida(p, _VOCABULARIO) or p)
            for p in palabras]


# --- Las horas ---

_HORA = r"(\d{1,2})(?:[:.](\d{2}))?(?: ?(?:hs|horas|hrs|h))?( y media| y cuarto)?(?: de la (manana|tarde|noche))?"
_DESDE_LAS = re.compile(rf" (?:despues de|a partir de|desde|pasadas|luego de) (?:las|la) {_HORA} ")
_ANTES_DE_LAS = re.compile(rf" (?:antes de|hasta) (?:las|la) {_HORA} ")
# «entre las 9 y las 11», «de 14 a 16», «de 9 a 12 hs»: un rato. «a las 15»: los turnos que empiezan en esa hora.
# «a eso de las 6», «tipo 6», «alrededor de las 6»: una hora para cada lado.
# «de 2 a 3 sesiones» o «de 2 a 3 zonas» son cantidades, no horas.
_NO_SON_HORAS = r"(?!(?:zonas?|sesion|sesiones|veces|personas?|dias?|semanas?|meses|mes|anos?|minutos?|cuotas?|pesos|mil|lucas) )"
_ENTRE = re.compile(rf" (?:entre|de|desde) (?:(?:las|la) )?{_HORA} (?:y|a|hasta) (?:(?:las|la) )?{_HORA} {_NO_SON_HORAS}")
_MAS_O_MENOS_A_LAS = re.compile(rf" (?:a eso de|alrededor de|como a|mas o menos a|tipo) (?:(?:las|la) )?{_HORA} ")
_A_LAS = re.compile(rf" a (?:las|la) {_HORA} ")
# Sin «las», con lo que dice que ese número es una hora y no el día del mes: «18 hs», «10:30», «9 de la mañana», «9 y
# media». Tiene los mismos cuatro grupos que _HORA.
# Un número de 1 a 6 con «horas» es una duración: «masaje mañana 3 horas».
_HORA_DICHA = (r"(?![1-6] (?:hs|horas|hrs|h) (?!de la ))(\d{1,2})(?:(?=[:.]\d{2} | (?:hs|horas|hrs|h) | y media | y cuarto | de la (?:manana|tarde|noche) ))"
               r"(?:[:.](\d{2}))?(?: (?:hs|horas|hrs|h)(?= ))?( y media| y cuarto)?(?: de la (manana|tarde|noche))?")
_HS_DESDE = re.compile(rf" (?:despues de|a partir de|desde|luego de) {_HORA_DICHA} ")
_HS_HASTA = re.compile(rf" (?:antes de|hasta) {_HORA_DICHA} ")
# «el lunes 18 a 20 hs» y «el lunes 18 hs»: la hora va pegada al día. «masaje de 2 horas» o «en 24 hs» son otra cosa.
_UN_DIA_ANTES = (rf"((?:{'|'.join(_DIAS)}|sabados|domingos)(?: \d{{1,2}}| que viene)?|el \d{{1,2}}|finde|fin de semana|hoy|manana|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|"
                 rf"de (?:{'|'.join(_MESES)}))")
_DIA_Y_ENTRE = re.compile(rf" {_UN_DIA_ANTES} {_HORA} (?:a|hasta) {_HORA_DICHA} ")
_DIA_Y_HORA = re.compile(rf" {_UN_DIA_ANTES} {_HORA_DICHA} ")
_PARTES_DEL_DIA = (  # (patrón, desde, hasta), en minutos; se miran en este orden
    (re.compile(r" (?:despues del|pasado el|despues de el) mediodia "), 12 * 60, 18 * 60),
    (re.compile(r" antes del mediodia "), 0, 12 * 60),
    (re.compile(r" (?:al|a el) mediodia "), 12 * 60, 14 * 60),
    (re.compile(r" (?:a|por|en|de|durante) la manana(?: temprano)? | de manana | (?:bien |muy |a la )?temprano | "
                r"tempranito | a primera hora "), 0, 12 * 60),
    (re.compile(r" (?:a|por|en|de|durante) la (?:tarde|tardecita|siesta) | de tarde "), 12 * 60, 18 * 60),
    (re.compile(r" (?:a|por|en|de|durante) la noche | de noche | a ultima hora "), 18 * 60, MINUTOS_DEL_DIA),
)


def _minutos(hora: str, minutos: str | None, fraccion: str | None, parte: str | None) -> int | None:
    """«6» → las 18:00: nadie pide turno a las 6 de la mañana sin decirlo. De 8 a 11, la mañana salvo que diga otra
    cosa. None si no es una hora."""
    h = int(hora)
    m = int(minutos) if minutos else {" y media": 30, " y cuarto": 15}.get(fraccion or "", 0)
    if h > 23 or m > 59:
        return None
    if h < 12 and (parte in ("tarde", "noche") or (parte is None and 1 <= h <= 7 and hora[0] != "0")):
        h += 12
    return h * 60 + m


def _las_horas(texto: str) -> tuple[str, int | None, int | None]:
    """Saca del texto lo que habla de horas. Devuelve lo que queda y el rango (desde, hasta) en minutos."""
    desde, hasta = None, None

    def acotar(a: int | None, b: int | None) -> None:
        nonlocal desde, hasta
        if a is not None:
            desde = a if desde is None else max(desde, a)
        if b is not None:
            hasta = b if hasta is None else min(hasta, b)

    def desde_las(encontrado: re.Match) -> str:
        acotar(_minutos(*encontrado.groups()), None)
        return " "

    def antes_de_las(encontrado: re.Match) -> str:
        tope = _minutos(*encontrado.groups())
        if tope is not None and desde is not None and tope <= desde and tope < 12 * 60 and not encontrado.group(4):
            tope += 12 * 60  # «después de las 4 y antes de las 8»: las 8 son de la noche
        acotar(None, tope)
        return " "

    def entre(encontrado: re.Match) -> str:
        grupos = encontrado.groups()
        a, b = _minutos(*grupos[:4]), _minutos(*grupos[4:])
        if a is not None and b is not None and b <= a and b < 12 * 60 and not grupos[7]:
            b += 12 * 60  # «de 10 a 2»: las 2 son de la tarde
        if a is None or b is None or a >= b:
            return encontrado.group(0)  # no es un rato de horas («de 2 a 3 sesiones»): se deja como estaba
        acotar(a, b)
        return " "

    def mas_o_menos(encontrado: re.Match) -> str:
        hora = _minutos(*encontrado.groups())
        if hora is None:
            return encontrado.group(0)
        acotar(max(hora - 60, 0), min(hora + 60, MINUTOS_DEL_DIA))
        return " "

    def a_las(encontrado: re.Match) -> str:
        hora = _minutos(*encontrado.groups())
        if hora is None:
            return encontrado.group(0)
        acotar(hora, min(hora + 60, MINUTOS_DEL_DIA))
        return " "

    texto = re.sub(rf" {_A_ESA_HORA} (?:o (?:mas tarde|despues|mas)|como minimo|por lo menos) (?!de)", r" desde las \1 ", texto)
    texto = re.sub(rf" {_A_ESA_HORA} (?:o (?:mas temprano|antes)|como maximo|a mas tardar) (?!de)", r" antes de las \1 ", texto)
    texto = re.sub(r" (las?) (\d{1,2}) y (15|30|45) (?=(?:hs )?(?!a ))", r" \1 \2:\3 ", texto)  # «a las 10 y 30 hs»
    texto = re.sub(r" (\d{1,2}) y (30|45) hs ", r" \1:\2 hs ", texto)
    texto = _DOS_HORARIOS.sub(" ", texto)  # «a la mañana», si lo dice, sigue valiendo
    # «antes de mañana», «después de mañana» es el día, no la mañana.
    texto = re.sub(r" (antes|despues|luego) de manana ", r" \1 de dia manana ", texto)
    texto = re.sub(r" (?:de|desde|a|a partir de) (las? \S+(?: hs)?) (?:en|para) adelante ", r" desde \1 ", texto)
    # «9 pm», «10pm», «8 p. m.»: es lo mismo que decir «de la noche».
    texto = re.sub(r" (\d{1,2}(?:[:.]\d{2})?) (?:pm|p m) ", r" \1 de la tarde ", texto)
    texto = re.sub(r" (\d{1,2}(?:[:.]\d{2})?) (?:am|a m) ", r" \1 de la manana ", texto)
    texto = re.sub(r" (\d{1,2}(?:[:.]\d{2})? (?:hs|de la (?:manana|tarde|noche))|\d{1,2}[:.]\d{2}) (?:en|para) adelante ",
                   r" desde las \1 ", texto)
    # Lo que va pegado al día se escribe como lo demás: «lunes 18 a 20 hs» → «lunes de 18 a 20 hs», «lunes 18 hs» →
    # «lunes a las 18 hs». Así el número no se lee después como el día del mes.
    for _ in range(2):  # dos seguidos comparten el espacio
        texto = _DIA_Y_ENTRE.sub(lambda e: f" {e.group(1)} de{e.group(0)[len(e.group(1)) + 1:]}", texto)
        texto = _DIA_Y_HORA.sub(lambda e: f" {e.group(1)} a las{e.group(0)[len(e.group(1)) + 1:]}", texto)
    texto = _ENTRE.sub(entre, texto)  # antes que «desde las»: «desde las 6 hasta las 8» es un rato entero
    texto = _HS_DESDE.sub(desde_las, texto)
    texto = _HS_HASTA.sub(antes_de_las, texto)
    texto = _DESDE_LAS.sub(desde_las, texto)
    texto = _ANTES_DE_LAS.sub(antes_de_las, texto)
    texto = _MAS_O_MENOS_A_LAS.sub(mas_o_menos, texto)
    texto = _A_LAS.sub(a_las, texto)
    for patron, a, b in _PARTES_DEL_DIA:
        texto, cuantas = patron.subn(" ", texto)
        if cuantas:
            acotar(a or None, b if b < MINUTOS_DEL_DIA else None)
        # «mañana a la mañana»: dos patrones pegados comparten el espacio; se vuelve a mirar una vez.
        texto, cuantas = patron.subn(" ", texto)
    return texto, desde, hasta


# «a las 18», «18 hs», «18:30»: para «18 hs o más tarde».
_A_ESA_HORA = r"(?:a las? )?((?<=las )\d{1,2}(?:[:.]\d{2})?(?: hs)?|(?<=la )\d{1,2}(?: hs)?|\d{1,2}(?:[:.]\d{2}(?: hs)?| hs))"
_HORAS_CON_GUION = re.compile(r"(?:\bde )?(?<![\d/-])(?:(\d{1,2}(?:[:.]\d{2})?) ?(?:hs|h)? ?[-–] ?(\d{1,2}(?:[:.]\d{2})?) ?(?:horas|hs|h)\b"
                              r"|(\d{1,2}[:.]\d{2}) ?[-–] ?(\d{1,2}[:.]\d{2})(?![\d/-]))")


def _con_guion(encontrado: re.Match) -> str:
    una, otra = filter(None, encontrado.groups())
    if {una, otra} <= set("123456"):
        return " "  # «masaje de 1-2 horas»: lo que dura
    if una.isdigit() and otra.isdigit() and int(una) > max(int(otra), 12) \
            and re.search(rf"\b(?:{'|'.join(_DIAS)}|el|dia) $", encontrado.string[:encontrado.start()]):
        return f"{una} a las {otra} hs"  # «lunes 18 - 10 hs»: el día y la hora
    return f"de {una} a {otra} hs"


# «a partir del lunes a las 18», «hasta el viernes 13 hs»: la hora es de ese día y no de todos.
_DE_ESE_MES = rf"(?:/\d{{1,2}}| de (?:{'|'.join(_MESES)}))?"
# «desde mañana a las 10 hasta las 12»: es ese día, de 10 a 12.
_ESE_DIA_DE_UNA_HORA_A_OTRA = re.compile(
    rf" (?:desde|a partir del?) ((?:el )?(?:(?:{'|'.join(_DIAS)}|hoy|pasado manana|manana)(?: que viene| \d{{1,2}}{_DE_ESE_MES})?|\d{{1,2}}{_DE_ESE_MES}))"
    r" a (las? \S+(?: hs| y media| y cuarto)?(?: de la (?:manana|tarde|noche))?) (?=hasta las? )")
_ESE_DIA_A_ESA_HORA = re.compile(
    rf" (hasta|antes del?|desde|a partir del?|despues del?) ((?:el )?(?:{'|'.join(_DIAS)}|hoy|pasado manana|manana)"
    rf"(?: que viene| de la (?:semana que viene|proxima semana)| \d{{1,2}}{_DE_ESE_MES}(?= a las? ))?|(?:el )?\d{{1,2}}{_DE_ESE_MES}(?= a las? )) (?:a (?:las|la) {_HORA}|{_HORA_DICHA}) (?!a |y las? |hasta las? )")


def _la_hora_del_borde(texto: str) -> tuple[str, dict[str, tuple[str, int]]]:
    """Saca la hora que va con el primer o el último día. Devuelve {«desde» o «hasta»: (el día como se dijo, minutos)}."""
    bordes: dict[str, tuple[str, int]] = {}

    def sacar(encontrado: re.Match) -> str:
        marca, dia, *partes = encontrado.groups()
        hora = _minutos(*(partes[:4] if partes[0] else partes[4:]))
        if hora is None:
            return encontrado.group(0)
        cual = "hasta" if marca.startswith(("hasta", "antes")) else "desde"
        bordes[cual] = dia, hora
        # Con una hora, «antes del viernes a las 18» incluye el viernes hasta las 18.
        return f" {cual} {'el ' if marca.endswith('del') else ''}{dia} "

    # «desde el lunes 10 hs al viernes 18 hs»: ese «al» es el «hasta».
    texto = re.sub(rf"( desde (?:[^| ]+ ){{1,6}}?)al (?=(?:{'|'.join(_DIAS)}|\d{{1,2}}) )", r"\1hasta el ", texto)
    texto = _ESE_DIA_DE_UNA_HORA_A_OTRA.sub(r" \1 desde \2 ", texto)
    texto = _ESE_DIA_A_ESA_HORA.sub(sacar, texto)
    return _ESE_DIA_A_ESA_HORA.sub(sacar, texto), bordes


def _es_ese_dia(dia: str, fecha: date, hoy: date) -> bool:
    nombre = re.search(_NOMBRE_DE_DIA, dia)
    if nombre and not re.search(r"\d", dia):
        return fecha.weekday() == _DIAS[nombre.group(0)]
    return _los_dias(f" el {dia.removeprefix('el ')} ", hoy)[1].pedidos == [fecha]


# «el lunes 9 hs o 18 hs», «mañana 10 a 12 hs o 14 a 16 hs»: dos horarios. No se filtra por hora, que muestra los dos.
_UN_HORARIO = r"\d{1,2}(?:[:.]\d{2})?(?: hs)?(?: a \d{1,2}(?:[:.]\d{2})?(?: hs)?)?"
_DOS_HORARIOS = re.compile(rf"(?<! entre)(?<! las)(?<! la) (?:a las? |de )?{_UN_HORARIO} [oy] (?:a las? |de )?(?=\d{{1,2}}(?:[:.]\d{{2}}| hs| a \d)){_UN_HORARIO} ")


# --- Los días, contados desde hoy en Buenos Aires ---

_NOMBRE_DE_DIA = "|".join(_DIAS)
_NOMBRE_DE_MES = "|".join(_MESES)
_SIN_DIA = re.compile(r" (?:lo antes posible|cuanto antes|cuando (?:haya|puedan|se pueda|tengan|sea)|cualquier dia|"
                      r"el dia que sea|algun dia) ")


def _proximo(hoy: date, dia_de_la_semana: int) -> date:
    """El próximo día con ese nombre, sin contar hoy: «el miércoles», dicho un miércoles, es el de la semana que viene."""
    return hoy + timedelta(days=(dia_de_la_semana - hoy.weekday() - 1) % 7 + 1)


def _fecha(hoy: date, dia: int, mes: int | None = None, anio: int | None = None) -> date | None:
    """Ese día del mes; sin mes, el próximo que caiga (este mes o el que viene). None si no existe."""
    try:
        if mes is None:
            este = hoy.replace(day=dia) if dia <= 28 or _existe(hoy.year, hoy.month, dia) else None
            if este and este >= hoy:
                return este
            anio_, mes_ = (hoy.year + 1, 1) if hoy.month == 12 else (hoy.year, hoy.month + 1)
            return date(anio_, mes_, dia)
        if anio is not None:
            return date(anio + 2000 if anio < 100 else anio, mes, dia)
        este = date(hoy.year, mes, dia)
        return este if este >= hoy else date(hoy.year + 1, mes, dia)
    except ValueError:
        return None


def _existe(anio: int, mes: int, dia: int) -> bool:
    try:
        date(anio, mes, dia)
    except ValueError:
        return False
    return True


# «1/2 pierna», «3/4», «24/7»: no son fechas, salvo que digan «el 1/2».
_NO_SON_FECHAS = frozenset(("1/2", "1/3", "2/3", "1/4", "3/4", "24/7"))


# «de lunes a viernes», «entre semana»: cualquiera de esos días, también los del medio.
_DE_UN_DIA_A_OTRO = re.compile(rf" (?:de |desde |los )?({_NOMBRE_DE_DIA})s? (?:a|hasta) ({_NOMBRE_DE_DIA})s? (?!\d)")
_DIAS_DE_SEMANA = re.compile(r" (?:entre semana|(?:en |los |un )?dias? (?:de semana|habil|habiles)) ")
# «entre el lunes y el miércoles», «del lunes al miércoles»: los próximos, de corrido.
# «el jueves de la semana que viene», «la semana que viene de lunes a miércoles»: esos días de esa semana.
_UNOS_DIAS = (rf"((?:(?:de|del|entre|desde) )?(?:(?:el|los) )?(?:{_NOMBRE_DE_DIA})s?"
              rf"(?: (?:(?:a|al|y|o|hasta) )?(?:(?:el|los) )?(?:{_NOMBRE_DE_DIA})s?)*)")
_ESA_SEMANA = (r"(?:(?:de|en|para|durante) )?(?:((?:la )?(?:semana que viene|proxima semana|semana proxima|semana siguiente))|"
               r"(?:esta|la) semana(?! que| proxima| siguiente))")
_DIAS_DE_ESA_SEMANA = rf" {_UNOS_DIAS} {_ESA_SEMANA} "
_ESA_SEMANA_ESOS_DIAS = rf" {_ESA_SEMANA} {_UNOS_DIAS} (?!\d)"
_ENTRE_DOS_DIAS = (rf" (?:entre (?:el )?({_NOMBRE_DE_DIA}) y (?:el )?|del ({_NOMBRE_DE_DIA}) al )"
                   rf"({_NOMBRE_DE_DIA}) (?!\d)")
_DESDE_UN_DIA_HASTA_OTRO = re.compile(rf" desde el ({_NOMBRE_DE_DIA}) (?:hasta el|al) ({_NOMBRE_DE_DIA}) (?!\d)")
# «del 5 al 10», «entre el 18 y el 22», «del 28 de enero al 3 de febrero».
_UNA_FECHA = rf"(?:(?:{_NOMBRE_DE_DIA}) )?(\d{{1,2}})(?:/(\d{{1,2}})| de ({_NOMBRE_DE_MES}))?"
_DE_FECHA_A_FECHA = rf" (?:(?:a partir )?(?:del|de el)|desde el|entre el) {_UNA_FECHA} (?:al|hasta el|y el) {_UNA_FECHA} "
# «a partir del miércoles», «desde mañana», «del 20 en adelante»: ese día y los que siguen. «después del miércoles», sin él.
# «hasta el viernes», «antes del viernes»: de hoy a ese día; «antes», sin él.
_UN_DIA_NOMBRADO = (rf"((?:(?:el|la|dia) )*(?:(?:{_NOMBRE_DE_DIA})(?: \d{{1,2}}(?:/\d{{1,2}}| de (?:{_NOMBRE_DE_MES}))?| que viene)?"
                    r"(?: de (?:la )?(?:semana que viene|proxima semana))?|hoy|pasado manana|manana|semana que viene|proxima semana)"
                    rf"|(?:el )?(?:dia )?\d{{1,2}}(?:/\d{{1,2}}(?:/\d{{2,4}})?| de (?:{_NOMBRE_DE_MES})(?: de \d{{4}})?)"
                    r"|el (?:dia )?\d{1,2})")
_EN_ADELANTE = re.compile(rf" (?:(?:desde|a partir de|de) )?{_UN_DIA_NOMBRADO} (?:en|para) adelante ")
_DESDE_AHI = re.compile(rf" (?:a partir de|desde|(despues de|luego de)) {_UN_DIA_NOMBRADO} ")
_HASTA_AHI = re.compile(rf" (?:y )?(?:hasta|(antes de)) {_UN_DIA_NOMBRADO} ")
# «desde mañana al viernes», «desde el 18 a el 22»: el «a» o «al» es el «hasta» de ese «desde».
_DESDE_AL = re.compile(rf" desde ((?=(?:el|hoy|manana|pasado|\d{{1,2}}/\d{{1,2}}) ){_UN_DIA_NOMBRADO}) (?:al|a (?=(?:hoy|manana|pasado|{_NOMBRE_DE_DIA}) )) ?(?!la )")
_LA_SEMANA_QUE_VIENE = r" (?:(?:de|en|para) )?(?:la )?(?:semana que viene|proxima semana|semana proxima|semana siguiente) "
_UNA_COSA_O_LA_OTRA = re.compile(r" (?:o (?:desde|a partir de|despues de|luego de|hasta|antes de)|y (?:desde|a partir de|despues de|luego de)) ")
_DIAS_SIN_FECHA = 7  # sin una fecha, se busca en los próximos 7 días (buscador.DIAS_POR_DEFECTO)
_DIAS_DE_UN_RANGO = 14  # y, si el rango es más largo, en los primeros 14 (buscador.DIAS_MAXIMOS)


# «lunes 25/1»: es ese día, no el próximo lunes y además el 25.
_DIA_CON_SU_FECHA = re.compile(rf" (?:(el|del|al) )?(?:{_NOMBRE_DE_DIA}) (?=(\d{{1,2}}/\d{{1,2}})(?:/\d{{2,4}})? )")


def _solo_la_fecha(encontrado: re.Match) -> str:
    return encontrado.group(0) if encontrado.group(2) in _NO_SON_FECHAS else f" {encontrado.group(1) or 'el'} "


def _de_corrido(primero: date, ultimo: date) -> list[date]:
    return [primero + timedelta(days=n) for n in range((ultimo - primero).days + 1)]


@dataclass(frozen=True)
class _Dias:
    """Los días que se leyeron del texto."""
    pedidos: list[date]  # en orden y sin repetir; vacía si no se dijo ninguno
    de_la_semana: frozenset[int]  # los que sirven: todos, salvo que se haya dicho «de lunes a viernes» o «menos el lunes»
    se_pidio_hasta: date | None = None  # si el rango era de más de 14 días y hubo que cortarlo


def _los_dias(texto: str, hoy: date, menos: frozenset[int] = frozenset(),
              menos_fechas: frozenset[date] = frozenset()) -> tuple[str, _Dias]:
    """Saca del texto lo que habla de días. «menos» y «menos_fechas»: los que no sirven (los lee _los_no)."""
    dias: list[date] = []

    def sacar(patron: str, leer) -> None:
        nonlocal texto

        def anotar(encontrado: re.Match) -> str:
            leidos = leer(encontrado)
            if leidos is None:
                return encontrado.group(0)
            dias.extend(leidos)
            return " "

        texto = re.sub(patron, anotar, texto)
        texto = re.sub(patron, anotar, texto)  # dos seguidos comparten el espacio

    texto = _SIN_DIA.sub(" ", texto)
    texto = _DIA_CON_SU_FECHA.sub(_solo_la_fecha, texto)
    solo: set[int] = set()  # de qué días de la semana puede ser, si se dijo un rango
    nombrados: set[int] = set()  # «los martes»
    ademas = False  # «hoy o de lunes a viernes»: el rango se suma a lo otro, no lo recorta
    rango: tuple[date, date] | None = None

    def se_suma(encontrado: re.Match) -> bool:
        antes, despues = encontrado.string[:encontrado.start()], encontrado.string[encontrado.end():]
        return bool(re.search(r" [oy]$", antes) or re.match(r"[oy] ", despues))

    def entre_semana(encontrado: re.Match) -> str:
        nonlocal ademas
        ademas = ademas or se_suma(encontrado)
        solo.update(range(5))
        return " "

    def un_rango(encontrado: re.Match) -> str:
        nonlocal ademas
        ademas = ademas or se_suma(encontrado)
        solo.update(_del_uno_al_otro(_DIAS[encontrado.group(1)], _DIAS[encontrado.group(2)]))
        return " "

    def de_esa_semana(nombrados: str, la_que_viene: str | None, de_esta: bool = False) -> list[date] | None:
        cuales = [_DIAS[dia] for dia in re.findall(_NOMBRE_DE_DIA, nombrados)]
        if re.search(r" (?:a|al|hasta) |entre ", nombrados):
            cuales = _del_uno_al_otro(cuales[0], cuales[-1])
        elif la_que_viene and (de_esta or cuales != sorted(cuales)):
            # «este viernes o el lunes de la semana que viene»: la otra semana es solo la del último.
            el_ultimo = hoy + timedelta(days=7 - hoy.weekday() + cuales[-1])
            return [*(_proximo(hoy, dia) for dia in cuales[:-1]), el_ultimo]
        primero = hoy + timedelta(days=7 - hoy.weekday()) if la_que_viene else hoy
        return [d for d in _de_corrido(primero, primero + timedelta(days=6 - primero.weekday())) if d.weekday() in cuales] or None

    # «desde el lunes hasta el jueves» va de corrido; «desde el 18/1 hasta el 22/1», también.
    texto = re.sub(r" (a partir|despues|luego|antes) del ", r" \1 de el ", texto)
    texto = _EN_ADELANTE.sub(r" desde \1 ", re.sub(r" del (?=\S+(?: \S+){0,4} (?:en|para) adelante )", " de el ", texto))
    # «desde lunes a viernes», sin «el», es «de lunes a viernes»: esos días, no de corrido.
    texto = re.sub(rf" desde ((?:{_NOMBRE_DE_DIA})s?) (?:a|hasta) (?=(?:{_NOMBRE_DE_DIA})s? )", r" de \1 a ", texto)
    texto = _DESDE_UN_DIA_HASTA_OTRO.sub(r" del \1 al \2 ", texto)
    sacar(_DE_FECHA_A_FECHA, lambda e: _de_una_fecha_a_otra(e, hoy))
    # «mañana hasta el viernes», sin el «desde».
    texto = re.sub(rf"(?<! desde)(?<! el)(?<! los)(?<! de)(?<! dia)(?<! a)(?<! al)(?<! y)(?<! o) ((?:el )?(?:{_NOMBRE_DE_DIA})(?: \d{{1,2}})?|hoy|pasado manana|manana)"
                   rf" hasta (?=(?:el )?(?:\d{{1,2}}/\d|\d{{1,2}} de (?:{_NOMBRE_DE_MES}) |manana |pasado |{_NOMBRE_DE_DIA})|el \d{{1,2}} )", r" desde \1 hasta ", texto)
    texto = _DESDE_AL.sub(lambda e: f" desde {e.group(1)} hasta el " if e.group(0).endswith(" al ") else f" desde {e.group(1)} hasta ",
                          texto)
    un_comienzo, un_final = _DESDE_AHI.search(texto), _HASTA_AHI.search(texto)
    # «desde el lunes o el martes» también son las dos cosas.
    o_la_otra = _UNA_COSA_O_LA_OTRA.search(texto) is not None \
        or (un_comienzo is not None and re.match(r"[oy] (?!hasta |antes )", texto[un_comienzo.end():]) is not None)
    if un_comienzo or un_final:
        texto = _HASTA_AHI.sub(" ", _DESDE_AHI.sub(" ", texto, count=1), count=1)
        con_numero = any(re.search(r"\d|hoy|manana", marca.group(0)) for marca in (un_comienzo, un_final) if marca)
        if re.search(_LA_SEMANA_QUE_VIENE, texto) and not con_numero and not o_la_otra:
            # «la semana que viene, hasta el jueves»: el jueves de esa semana, y desde su lunes.
            texto = re.sub(_LA_SEMANA_QUE_VIENE, " ", texto, count=1)
            lunes = hoy + timedelta(days=7 - hoy.weekday())
            rango = _desde_y_hasta(un_comienzo, un_final, lunes - timedelta(days=1))
            if rango:
                rango = max(rango[0], lunes), min(rango[1], lunes + timedelta(days=6))
                rango = rango if rango[0] <= rango[1] else (lunes, lunes + timedelta(days=6))
        else:
            rango = _desde_y_hasta(un_comienzo, un_final, hoy)
    sacar(_DIAS_DE_ESA_SEMANA, lambda e: de_esa_semana(e.group(1), e.group(2), e.string[:e.start()].endswith(" este")))
    sacar(_ESA_SEMANA_ESOS_DIAS, lambda e: de_esa_semana(e.group(2), e.group(1)))
    texto = _DE_UN_DIA_A_OTRO.sub(un_rango, texto)
    texto = _DIAS_DE_SEMANA.sub(entre_semana, texto)
    sabado = hoy + timedelta(days=(5 - hoy.weekday()) % 7)  # el de esta semana (hoy, si es sábado)
    finde = [hoy, hoy] if hoy.weekday() == 6 else [sabado, sabado + timedelta(days=1)]
    lunes_que_viene = hoy + timedelta(days=7 - hoy.weekday())

    # «esta semana de lunes a viernes», dicho un domingo: de esta ya no queda ninguno de esos días.
    es_la_otra = hoy.weekday() >= 5 and ((solo and max(solo) < 5) or (rango is not None and rango[1] >= lunes_que_viene))
    semanas = False

    def una_semana(primero: date, ultimo: date) -> list[date]:
        nonlocal semanas
        semanas = True
        return _de_corrido(primero, ultimo)

    def un_dia(cual: int) -> list[date]:
        if solo:  # «de lunes a viernes y los sábados»: se suma
            solo.add(cual)
            return []
        nombrados.add(cual)
        return [_proximo(hoy, cual)]

    def entre_dos_dias(uno: int, otro: int) -> list[date]:
        return _de_corrido(_proximo(hoy, uno), _proximo(hoy, uno) + timedelta(days=(otro - uno) % 7))

    # El finde va antes que la semana: «el fin de semana que viene» es un finde, no la semana que viene. «a fin de
    # mes» y «para fin de año» no son un finde.
    sacar(r" (?:el |los |este |para el |en el |en los )?(?:findes?|fin(?:es)? de semana)(?: que viene| proximo)? ", lambda _: finde)
    sacar(r" (?:la |de la |para la )?(?:semana que viene|proxima semana|semana proxima|semana siguiente) ",
          lambda _: una_semana(lunes_que_viene, lunes_que_viene + timedelta(days=6)))
    sacar(r" (?:en |durante |para )?(?:esta|la) semana ",
          lambda _: una_semana(lunes_que_viene, lunes_que_viene + timedelta(days=6)) if es_la_otra
          else una_semana(hoy, hoy + timedelta(days=6 - hoy.weekday())))
    sacar(r" pasado manana ", lambda _: [hoy + timedelta(days=2)])
    # «hoy miércoles», «mañana jueves»: el nombre repite el día, no suma otro. Si no coincide, no se adivina cuál.
    sacar(rf" (?:para )?hoy ({_NOMBRE_DE_DIA}) ", lambda e: [hoy] if _DIAS[e.group(1)] == hoy.weekday() else None)
    sacar(rf" (?:para )?manana ({_NOMBRE_DE_DIA}) ",
          lambda e: [hoy + timedelta(days=1)] if _DIAS[e.group(1)] == (hoy.weekday() + 1) % 7 else None)
    sacar(r" (?:el dia de |para |de )?hoy ", lambda _: [hoy])
    sacar(_ENTRE_DOS_DIAS, lambda e: entre_dos_dias(_DIAS[e.group(1) or e.group(2)], _DIAS[e.group(3)]))
    # «martes 19», «el 20 de enero», «el 16/1», «el 20»: el número manda sobre el nombre del día.
    sacar(rf" (?:el |este |para el |del )?(?:{_NOMBRE_DE_DIA})s? (\d{{1,2}})(?: de ({_NOMBRE_DE_MES}))? ",
          lambda e: _una(_fecha(hoy, int(e.group(1)), _MESES.get(e.group(2) or ""))))
    sacar(rf" (?:el |para el |del )?(?:dia )?(\d{{1,2}}) de ({_NOMBRE_DE_MES})(?: de (\d{{4}}))? ",
          lambda e: _una(_fecha(hoy, int(e.group(1)), _MESES[e.group(2)], int(e.group(3)) if e.group(3) else None)))
    sacar(r" (el |para el |del |dia )?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))? ",
          lambda e: _una(_fecha(hoy, int(e.group(2)), int(e.group(3)), int(e.group(4)) if e.group(4) else None)
                         if 1 <= int(e.group(3)) <= 12
                         and (e.group(1) or e.group(4) or f"{e.group(2)}/{e.group(3)}" not in _NO_SON_FECHAS) else None))
    # Sin mes. «el 31 de abril» no existe: no se lee como el 31 de este mes.
    sacar(rf" (?:el|para el|el dia|del) (\d{{1,2}}) (?!de (?:{_NOMBRE_DE_MES}) )",
          lambda e: _una(_fecha(hoy, int(e.group(1)))))
    sacar(rf" (?:el |este |para el |del |los )?(?:proximo |proxima )?({_NOMBRE_DE_DIA})s?(?: que viene| proximo| proxima)? ",
          lambda e: un_dia(_DIAS[e.group(1)]))
    sacar(r" (?:el dia de |para |de )?manana ", lambda _: [hoy + timedelta(days=1)])
    sirven = frozenset(solo or range(7)) - menos or frozenset(range(7))
    pedidos, se_pidio_hasta = sorted(set(dias)), None
    if rango:
        ultimo = min(rango[1], _mas(rango[0], _DIAS_DE_UN_RANGO - 1))
        se_pidio_hasta = rango[1] if ultimo < rango[1] else None
        del_rango = _de_corrido(rango[0], ultimo)
        # «los martes a partir del 25» son los martes de ese rango; «el martes o desde el viernes», las dos cosas.
        solo_nombres = nombrados and set(pedidos) == {_proximo(hoy, dia) for dia in nombrados}
        if semanas and not o_la_otra:  # «la semana que viene, a partir del 20»
            pedidos = [d for d in pedidos if d in del_rango] or pedidos
        else:
            pedidos = [d for d in del_rango if solo_nombres and not o_la_otra and d.weekday() in nombrados] \
                or sorted({*pedidos, *del_rango})
    elif ademas and pedidos:
        los_que_siguen = _de_corrido(hoy, hoy + timedelta(days=_DIAS_SIN_FECHA - 1))
        pedidos = sorted({*pedidos, *(d for d in los_que_siguen if d.weekday() in solo)})
        sirven = frozenset(range(7)) - menos or frozenset(range(7))
    elif len(pedidos) > _DIAS_DE_UN_RANGO and (pedidos[-1] - pedidos[0]).days + 1 == len(pedidos):  # «del 1 al 31»
        pedidos, se_pidio_hasta = pedidos[:_DIAS_DE_UN_RANGO], pedidos[-1]
    if len(sirven) < 7 or menos_fechas:
        base = pedidos or _de_corrido(hoy, hoy + timedelta(days=_DIAS_SIN_FECHA - 1))
        # Si se contradicen y no queda ninguno, valen los que se nombraron.
        pedidos = [d for d in base if d.weekday() in sirven and d not in menos_fechas] or pedidos
    return texto, _Dias(pedidos, sirven, se_pidio_hasta)


def _mas(dia: date, cuantos: int) -> date:
    """Tantos días después, sin pasarse del final del calendario."""
    return date.fromordinal(min(max(dia.toordinal() + cuantos, 1), date.max.toordinal()))


def _desde_y_hasta(comienzo: re.Match | None, final: re.Match | None, hoy: date) -> tuple[date, date] | None:
    """El rango de «a partir del lunes», «hasta el viernes» o las dos cosas: cada marca con su día."""
    leidos = [_los_dias(f" {marca.group(2)} ", hoy)[1].pedidos if marca else [] for marca in (comienzo, final)]
    if (comienzo and not leidos[0]) or (final and not leidos[1]):
        return None  # una fecha que no existe
    primero = ultimo = None
    if comienzo:
        primero = _mas(leidos[0][-1], 1) if comienzo.group(1) else leidos[0][0]
    if final:
        ultimo = _mas(leidos[1][0], -1) if final.group(1) else leidos[1][-1]
        if primero and ultimo < primero and not re.search(r"\d", final.group(2)):
            ultimo = _mas(ultimo, 7 * ((primero - ultimo).days // 7 + ((primero - ultimo).days % 7 > 0)))  # «a partir del lunes y hasta el viernes»: el viernes que le sigue
    primero = primero or min(hoy, ultimo)
    if ultimo is None:
        ultimo = _mas(primero, _DIAS_SIN_FECHA - 1)
    return (primero, ultimo) if primero <= ultimo else None


def _del_uno_al_otro(uno: int, otro: int) -> list[int]:
    """Los días de la semana de uno a otro, con la vuelta: de sábado a lunes es sábado, domingo y lunes."""
    return [(uno + n) % 7 for n in range((otro - uno) % 7 + 1)]


def _mes(numero: str | None, nombre: str | None) -> int | None:
    return int(numero) if numero else _MESES.get(nombre or "")


def _de_una_fecha_a_otra(encontrado: re.Match, hoy: date) -> list[date] | None:
    """«del 28 de enero al 3 de febrero»: los días de corrido. El mes que falta es el del otro lado."""
    dia_a, mes_a, nombre_a, dia_b, mes_b, nombre_b = encontrado.groups()
    del_comienzo, del_final = _mes(mes_a, nombre_a), _mes(mes_b, nombre_b)
    ultimo = _fecha(hoy, int(dia_b), del_final or del_comienzo)  # el que no pasó: el comienzo puede ser de hace unos días
    if ultimo is None:
        return None
    if not del_comienzo and not del_final and int(dia_a) > max(int(dia_b), hoy.day):
        # «del 28 al 5», dicho el 3: empieza el 28 que viene, no el que pasó.
        primero = _fecha(hoy, int(dia_a))
        ultimo = primero and _fecha(primero, int(dia_b))
        return _de_corrido(primero, ultimo) if ultimo else None
    mes = del_comienzo or (ultimo.month if int(dia_a) <= int(dia_b) else (ultimo.month - 2) % 12 + 1)
    anio = ultimo.year if mes <= ultimo.month else ultimo.year - 1
    if not 1 <= mes <= 12 or not _existe(anio, mes, int(dia_a)):
        return None
    primero = max(date(anio, mes, int(dia_a)), hoy)
    return _de_corrido(primero, ultimo) if primero <= ultimo else None


def _una(fecha: date | None) -> list[date] | None:
    return None if fecha is None else [fecha]


# --- Lo que no sirve: «menos el lunes», «el lunes no puedo», «no antes de las 18» ---

# Se leen unas pocas formas claras. Si queda un «no» que habla de días u horas y no es ninguna de esas («menos los lunes
# a la mañana»), no se filtra ni por día ni por hora y el buscador lo avisa: es peor buscar justo lo que se descartó.
_CORTE = "|"  # donde había una coma, un punto o un signo: «el lunes no, el martes sí» son dos cosas
_UN_DIA_SUELTO = (rf"(?:el (?:dia )?(?:(?:{_NOMBRE_DE_DIA}) )?\d{{1,2}}(?:/\d{{1,2}}| de (?:{_NOMBRE_DE_MES}))?"
                  rf"|(?:(?:el|los) )?(?:{_NOMBRE_DE_DIA})s?(?: que viene)?(?! \d)|(?<!la )(?<!pasado )(?:hoy|pasado manana|manana))")
_LISTA_DE_DIAS = (rf"({_UN_DIA_SUELTO}(?:(?: \| {_UN_DIA_SUELTO})+ (?:y|o|ni) {_UN_DIA_SUELTO}"
                  rf"|(?: (?:y|o|ni) {_UN_DIA_SUELTO})*))")
# Después de la lista no puede seguir nada de días u horas: «menos el lunes a la mañana» es otra cosa.
_ALGO_DE_HORAS = (r"(?:(?:solo|pero|recien|tipo|bien|muy|en|por|durante|toda|todo) )*(?:a las?|al|de (?:la|los|noche|tarde|manana|\d+)"
                  r"|la (?:manana|tarde|noche)|del|desde|hasta|antes|despues|pasad[oa]s?|entre|temprano|tarde|tipo|\d+)")
_Y_NADA_MAS = rf"(?= )(?! (?:{_ALGO_DE_HORAS}|hs|pm|am|p|y|o|ni|que|a|\| {_ALGO_DE_HORAS}|\| (?:{_NOMBRE_DE_DIA})s?) )"
_MENOS_ESOS = re.compile(rf" (?:pero )?(?:menos|salvo|excepto|que no sean?|no puedo|no) (?:para )?{_LISTA_DE_DIAS}{_Y_NADA_MAS}")
_ESOS_NO = re.compile(rf" {_LISTA_DE_DIAS} no(?: puedo{_Y_NADA_MAS}|(?= (?:\||$)))")
_DE_UN_RANGO = re.compile(r" (?:a|al|y|o|de|del|hasta|desde|entre|antes|despues|partir|lo)$")  # «de lunes a [viernes no puedo]»
# «el lunes no puedo martes sí», sin una coma: no se sabe a cuál de los dos va el «no».
_UN_NO_ENTRE_DOS = re.compile(rf" {_UN_DIA_SUELTO} no (?:puedo )?{_UN_DIA_SUELTO} ")
_AL_REVES = tuple((re.compile(rf" (?:pero )?(?:no|ni) (?:puedo )?{patron} "), en_su_lugar) for patron, en_su_lugar in (
    (r"(?:antes|hasta)(?: del?| el)? mediodia", " desde las 12 "),
    (r"(?:despues|pasado|desde|a partir)(?: del?| el)? mediodia", " antes del mediodia "),
    (r"(?:antes del|hasta el)", " desde el "),
    (r"(?:antes de|hasta)", " desde "),
    (r"despues del", " hasta el "),
    (r"despues de", " hasta "),
    (r"(?:a partir del|desde el)", " antes del "),
    (r"(?:a partir de|desde)", " antes de "),
    (r"(?:muy|tan) (?:temprano|tarde)", " "),
))
_ESA_PARTE_NO = re.compile(rf" (?:pero )?(?:no|no puedo|menos|que no sea|salvo) (?:a|por|de) la (manana|noche){_Y_NADA_MAS}"
                           rf"|(?:^|\|)([^|]*) (?:a|por|de) la (manana|noche) no(?: puedo{_Y_NADA_MAS}|(?= (?:\||$)))")
_CUANDO = (rf"(?:(?:{_NOMBRE_DE_DIA})s?(?: \d{{1,2}})?|\d{{1,2}}/\d{{1,2}}|\d{{1,2}} de (?:{_NOMBRE_DE_MES})|semana que viene|proxima semana|"
           r"\d{1,2}(?:[:.]\d{2})?(?: hs)? (?:a|y) \d{1,2}(?:[:.]\d{2})?(?: hs)?|hoy|manana|tarde|noche|mediodia|temprano|semana|findes?|fin(?:es)? de semana|"
           r"(?:el|del|al|las) (?:dia )?\d+\S*)")
_HABLA_DE_CUANDO = re.compile(rf" {_CUANDO} ")
# Un «no» que habla de cuándo: pegado a un día o una hora, o «no puedo» y sus parecidos. «el lunes, no muy cara» o «no
# tengo preferencia» no lo son, y ahí lo que se leyó de los días sigue valiendo.
_NO_PUEDO = r"(?:puedo|llego|estoy|trabajo|voy|quiero|podemos|llegamos|estamos)"
_UN_NO = (
    re.compile(rf"(?<! o)(?<! al)(?<! lo) (?:no|ni|menos|salvo|excepto)(?: que)?(?: no)?(?: sean?)?(?: {_NO_PUEDO})?(?: (?:ir|para|en|a|al|por|de|"
               rf"del|desde|hasta|antes|despues|partir|entre|durante|este|esta|el|la|las|los|muy|tan|toda|todos|ningun|fin)){{0,5}} {_CUANDO} "),
    re.compile(rf" {_CUANDO} no (?=$)"),
    # «sin fines de semana», «trabajo hasta las 18», «el lunes imposible»: también dicen cuándo no.
    re.compile(rf"(?<! del)(?<! de)(?<! mi)(?<! el)(?<! al)(?<! un)(?<! su) (?:sin|trabajo|imposible|ocupad[oa]|complicad[oa])(?: (?:para|en|a|al|de|del|desde|hasta|entre|durante|"
               rf"este|esta|el|la|las|los|todos)){{0,4}} {_CUANDO} "),
    re.compile(rf" {_CUANDO} (?:(?:me es|es|estoy|esta|se me complica|trabajo) )?(?:imposible|ocupad[oa]|complicad[oa]|trabajo) (?!de )"),
)
_ESE_SI = re.compile(r" (?:puedo|podria|sirven?|quiero|prefiero|mejor)(?: para)?$")
# «la semana que viene, el jueves no puedo a la mañana»: el «no» es de ese día y se pidió algo más.
_ES_DE_UN_DIA = re.compile(rf"^(.*?)(?<! a)(?<! al)(?<! y)(?<! o)(?<! hasta)(?: \|)? (?:(?:el|los) )?(?:(?:{_NOMBRE_DE_DIA})s?|hoy|manana)(?: \|)?$")
_OTRO_DIA = re.compile(rf" (?:(?:{_NOMBRE_DE_DIA})s?|hoy|(?<!la )manana) ")
_OTRO_NO = re.compile(r" (?:no|ni|tampoco|nunca|ningun|ninguno|nada|solo|unico|salvo|excepto|(?<!al )(?<!lo )(?<! o )menos) ")
_SOLO_DICEN_QUE_NO = frozenset(("no", "ni", "menos", "salvo", "excepto", "imposible", "ocupado", "ocupada", "complicado", "complicada", "sea", "sean", "disponible", *_NO_PUEDO[3:-1].split("|")))
_UN_NO_PUEDO = re.compile(rf" no {_NO_PUEDO} ")


@dataclass(frozen=True)
class _Nos:
    menos: frozenset[int] = frozenset()  # días de la semana que no sirven
    menos_fechas: frozenset[date] = frozenset()
    hora_desde: int | None = None
    hora_hasta: int | None = None
    dudoso: bool = False  # hay un «no» sobre días u horas que no se entendió


def _los_no(texto: str, hoy: date) -> tuple[str, _Nos]:
    """Saca del texto (con sus cortes) lo que la persona dijo que no le sirve. Devuelve lo que queda, sin los cortes."""
    menos: set[int] = set()
    menos_fechas: set[date] = set()
    horas: dict[str, int] = {}

    def ni_esos(encontrado: re.Match) -> str:
        antes, despues = encontrado.string[:encontrado.start()], encontrado.string[encontrado.end():]
        # También si tiene otro día pegado sin una coma ni una «y»: «menos lunes martes y miércoles».
        pegado = re.match(rf" ?(?:(?:el|los) )?(?:{_NOMBRE_DE_DIA})s? ", despues) if encontrado.re is _MENOS_ESOS \
            else re.search(rf" (?:{_NOMBRE_DE_DIA})s?$", antes)
        # «me sirve el jueves y el viernes no»: ¿los dos, o uno sí y el otro no?
        uno_si = encontrado.re is _ESOS_NO and (_ESE_SI.search(antes) or (
            " no puedo" not in encontrado.group(0) and re.search(r" (?:y|o|ni) ", encontrado.group(1))))
        if pegado or uno_si or _DE_UN_RANGO.search(antes):
            return encontrado.group(0)  # queda como estaba, y se avisa
        for uno in re.findall(rf"(?:^| ){_UN_DIA_SUELTO}(?= |$)", encontrado.group(1)):
            nombre = re.search(rf"\b(?:{_NOMBRE_DE_DIA})", uno)
            if nombre and not re.search(r"\d", uno):
                menos.add(_DIAS[nombre.group(0)])
            else:
                menos_fechas.update(_los_dias(f" {uno.strip()} ", hoy)[1].pedidos)
        return " "

    def de_un_dia_solo(encontrado: re.Match) -> bool:
        antes = _ES_DE_UN_DIA.search(encontrado.string[:encontrado.start()])
        return antes is not None and (_HABLA_DE_CUANDO.search(f"{antes.group(1)} ") is not None
                                      or _OTRO_DIA.search(f" {encontrado.string[encontrado.end():]}") is not None)

    def es_un_rato(encontrado: re.Match) -> bool:
        """«no puedo desde el martes hasta el jueves»: lo del medio no sirve, y dar vuelta el comienzo no alcanza."""
        return re.search(r"desde|a partir", encontrado.group(0)) is not None \
            and re.match(r" ?(?:[^| ]+ ){1,6}?(?:hasta|al|a) ", encontrado.string[encontrado.end():]) is not None

    def esa_parte_no(encontrado: re.Match) -> str:
        if encontrado.group(1) and de_un_dia_solo(encontrado):
            return encontrado.group(0)
        antes = encontrado.group(2)
        if antes is not None and _HABLA_DE_CUANDO.search(f"{antes} "):
            return encontrado.group(0)  # «el lunes a la mañana no puedo»: solo ese rato de ese día
        if (encontrado.group(1) or encontrado.group(3)) == "manana":
            horas["desde"] = 12 * 60
        else:
            horas["hasta"] = 18 * 60
        return f" {antes or ''} "

    texto = re.sub(r" que no caigan? ", " que no sea ", re.sub(r" (?:nunca|jamas) puedo ", " no puedo ", texto))
    texto = re.sub(r" (?:nunca|jamas)(?= (?:\||$))", " no", texto)
    texto = re.sub(rf" (?:nunca|jamas) (?=(?:(?:el|los) )?(?:{_NOMBRE_DE_DIA})s? )", " menos ", texto)
    texto = re.sub(r" no (?:me sirven?|podria|puede ser|me conviene|me (?:viene|queda|vendria|quedaria|va) (?:bien|comodo)|"
                   r"tengo (?:tiempo|libre|lugar)) ", " no puedo ", texto)
    texto = re.sub(rf" (?:[oy] )?si no (?=(?:puede ser |se puede )?(?:el|la|los|hoy|pasado|manana|a|(?:{_NOMBRE_DE_DIA})s?|\d+)\b)", " o ", texto).replace(" sino ", f" {_CORTE} ")
    for patron, en_su_lugar in _AL_REVES:
        texto = patron.sub(lambda e, x=en_su_lugar: e.group(0) if de_un_dia_solo(e) or es_un_rato(e) else x, texto)
    dudoso = _UN_NO_ENTRE_DOS.search(texto) is not None or " si no puedo " in texto
    texto = _ESA_PARTE_NO.sub(esa_parte_no, texto)
    texto = _ESOS_NO.sub(ni_esos, _MENOS_ESOS.sub(ni_esos, texto))
    for parte in (f" {parte.strip()} " for parte in texto.split(_CORTE)):
        dudoso = dudoso or any(patron.search(parte) for patron in _UN_NO) \
            or bool(_UN_NO_PUEDO.search(parte) and _HABLA_DE_CUANDO.search(parte))
    if menos or menos_fechas or horas:
        # Dos «no» en la misma frase se dan vuelta entre sí: «no tengo otro día que no sea el lunes», «los martes tampoco».
        dudoso = dudoso or _OTRO_NO.search(texto) is not None
    texto = " ".join(texto.replace(_CORTE, " ").split())
    return f" {texto} ", _Nos(frozenset(menos), frozenset(menos_fechas), horas.get("desde"), horas.get("hasta"), dudoso)


# --- La zona ---

# Cómo le dice la gente a algunos barrios. El valor es el id de listas.BARRIOS.
_OTROS_NOMBRES_DE_BARRIOS = {
    "caba": {"urquiza": "villa-urquiza", "devoto": "villa-devoto", "pueyrredon": "villa-pueyrredon",
             "once": "balvanera", "paternal": "la-paternal", "pompeya": "nueva-pompeya", "lugano": "villa-lugano",
             "soldati": "villa-soldati", "microcentro": "san-nicolas", "boca": "la-boca", "villa luro": "villa-luro",
             "barrio chino": "belgrano", "las canitas": "palermo", "palermo soho": "palermo",
             "congreso": "balvanera", "tribunales": "san-nicolas",
             "palermo hollywood": "palermo", "chacabuco": "parque-chacabuco", "patricios": "parque-patricios"},
    "la-plata": {"citybell": "city-bell", "olmos": "lisandro-olmos", "romero": "melchor-romero",
                 "hornos": "los-hornos", "mondongo": "el-mondongo"},
}


def es_de_afuera(nombre: str) -> bool:
    """¿Es una ciudad de afuera de las listas? Sin las que también son una calle («Santa Fe», «Corrientes»)."""
    return nombre in ("gba", "gran buenos aires", "conurbano") \
        or (nombre in _LUGARES_DE_AFUERA and nombre not in _AFUERA_O_UN_NOMBRE)


def es_un_barrio(nombre: str) -> bool:
    """¿Es un barrio de las listas, dicho de alguna de las maneras conocidas?"""
    return any(nombre == otro for otro, _, _ in _BARRIOS)


def otros_nombres_de_barrios(localidad: str | None) -> dict[str, str]:
    """«palermo hollywood» → «palermo»: cómo le dice la gente a los barrios de esa localidad."""
    return _OTROS_NOMBRES_DE_BARRIOS.get(localidad or "", {})


_LOCALIDADES = (("ciudad autonoma de buenos aires", "caba"), ("ciudad de buenos aires", "caba"),
                ("capital federal", "caba"), ("c a b a", "caba"), ("caba", "caba"), ("capital", "caba"),
                ("la plata", "la-plata"))
# Nombres que también son palabras de todos los días: valen como barrio solo después de «en», «por», «zona»…
_SOLO_CON_PREPOSICION = frozenset(("centro", "once", "congreso", "tribunales", "retiro", "abasto", "flores", "boca", "constitucion", "boedo",
                                   "norte", "barrio norte", "la loma", "hipodromo", "san carlos", "hernandez", "arana",
                                   "gorina", "chacabuco", "patricios", "romero", "olmos", "hornos", "mondongo",
                                   "paternal", "saavedra", "liniers", "versalles", "agronomia"))
_ANTES_DE_UN_LUGAR = r"(?:en la zona de|por la zona de|en la zona|por la zona|en|por|zona|zona de|cerca de|cerca del|alrededor de|barrio|barrio de|del barrio|por el barrio de|" \
                     r"en el barrio de|en el|en la|por el|por la|por el lado de|del lado de|lado de)"
# Lugares de afuera de las listas que la gente nombra seguido: no hay negocios ahí, y no se busca en otro lado.
_FUERA_DE_LAS_LISTAS = frozenset("""
    rosario cordoba mendoza tucuman salta jujuy neuquen bariloche ushuaia posadas corrientes resistencia parana
    santa fe mar del plata bahia blanca tandil pinamar villa gesell carilo quilmes lanus avellaneda lomas de zamora
    banfield adrogue moron ramos mejia haedo ituzaingo merlo moreno san isidro vicente lopez olivos martinez tigre
    pilar escobar san miguel san martin tres de febrero caseros berisso ensenada berazategui florencio varela
    la matanza san justo ezeiza canning zarate campana lujan chascomus magdalena brandsen montevideo
""".split())
_LUGARES_DE_AFUERA = tuple(sorted((
    "mar del plata", "bahia blanca", "santa fe", "villa gesell", "lomas de zamora", "ramos mejia", "san isidro",
    "vicente lopez", "san miguel", "san martin", "tres de febrero", "florencio varela", "la matanza", "san justo",
    "cordoba capital", "rosario", "cordoba", "mendoza", "tucuman", "salta", "jujuy", "neuquen", "bariloche", "ushuaia",
    "posadas", "corrientes", "resistencia", "parana", "tandil", "pinamar", "carilo", "quilmes", "lanus", "avellaneda",
    "banfield", "adrogue", "moron", "haedo", "ituzaingo", "merlo", "moreno", "olivos", "martinez", "tigre", "pilar",
    "escobar", "caseros", "berisso", "ensenada", "berazategui", "ezeiza", "canning", "zarate", "campana", "lujan",
    "chascomus", "magdalena", "brandsen", "montevideo"), key=len, reverse=True))


# Los de esa lista que también son un nombre, un apellido o una calle («con Pilar», «color moreno», «por Santa Fe y
# Callao»): valen como lugar con «en», «por», «zona»… delante, o sueltos al final del pedido («dentista rosario»).
_AFUERA_O_UN_NOMBRE = frozenset(("pilar", "moreno", "martinez", "merlo", "lujan", "campana", "magdalena", "escobar",
                                 "santa fe", "corrientes", "san martin", "san miguel", "san justo", "avellaneda",
                                 "parana", "salta", "mendoza", "cordoba", "rosario", "tigre", "caseros"))
_ANTES_DE_UN_NOMBRE = frozenset(("con", "de", "del", "dra", "dr", "lic", "doctor", "doctora", "senor", "senora", "color",
                                 "tono", "pelo", "calle", "avenida", "av", "y", "e"))


def _barrios() -> list[tuple[str, str, str]]:
    """(nombre como se escribe sin tildes, localidad, id del barrio), del más largo al más corto."""
    todos = [(categorias.normal(nombre), localidad, id_) for localidad, barrios in listas.BARRIOS.items()
             for id_, nombre in barrios.items()]
    todos += [(nombre, localidad, id_) for localidad, otros in _OTROS_NOMBRES_DE_BARRIOS.items()
              for nombre, id_ in otros.items()]
    return sorted(todos, key=lambda fila: (-len(fila[0]), fila[0]))


_BARRIOS = _barrios()
_BARRIOS_COMO_SUENAN = {}
for _nombre, _localidad, _id in _BARRIOS:
    _BARRIOS_COMO_SUENAN.setdefault(_como_suena(_nombre.replace(" ", "")), []).append((_localidad, _id))
# Lo que puede venir después de «en» sin ser un lugar: «turno en la peluquería», «corte en capas», «masaje en el
# cuello», «pago en efectivo».
_NO_ES_UN_LUGAR = frozenset("""
    dientes diente boca cara manos mano pies pie pelo cabello piernas pierna axilas cejas pestanas unas barba cuerpo
    espalda casa domicilio consultorio local salon general particular efectivo cuotas oferta promo promocion
    profundidad serio breve lo posible total gel cera
    brazos brazo cuello hombros hombro rodilla rodillas tobillo tobillos cintura cadera gluteos abdomen pecho torso
    nuca cabeza frente nariz orejas ojos labio labios menton bozo rostro cavado tiro encias muelas muela zona zonas
    capas degrade flequillo puntas seco humedo frio caliente seda acrilico porcelana
    persona pareja familia grupo linea internet whatsapp telefono mail camilla silla sillon gabinete sesion sesiones
    tarjeta debito credito pesos dolares mercado pago blanco negro color colores oferta descuento ninos chicos adultos
    hombres mujeres perros gatos cachorros horario horarios breve minutos dias semanas turno turnos forma
""".split())
# «limpieza en la boca», «un arreglo en la boca»: es la boca de la persona, no el barrio. «dentista en La Boca» sí.
_EN_LA_BOCA_DE_UNO = re.compile(r" (?:limpieza|blanqueamiento|tratamiento|aparatos|ortodoncia|brackets|frenos|arreglo|"
                                r"arreglos|conducto|extraccion|implante|implantes|carillas|protesis|higiene|algo)"
                                r"(?: [a-z]+)? en la boca ")


def _la_zona(texto: str, rechazar: bool = True) -> tuple[str, tuple[tuple[str, str | None], ...]]:
    """Saca del texto el barrio y la localidad. Rechazo(ZONA) si nombra un lugar que no está en las listas.

    «rechazar» en False (el lugar viene en su campo aparte): saca lo que reconoce y no rechaza nada."""
    if _EN_LA_BOCA_DE_UNO.search(texto):
        texto = texto.replace(" en la boca ", " ", 1)
    localidad = None
    pegados: set[str] = set()  # «centro la plata», «la plata centro»: el nombre común va pegado a la ciudad
    for manera, id_ in _LOCALIDADES:
        patron = rf" (?:{_ANTES_DE_UN_LUGAR} )?(?:la )?{manera} "
        if manera == "capital" and not re.search(rf" (?:{_ANTES_DE_UN_LUGAR}) capital ", texto):
            continue  # «capital» sola es otra cosa
        if re.search(patron, texto):
            pegados = {nombre for nombre in _SOLO_CON_PREPOSICION
                       if re.search(rf" {nombre} (?:(?:{_ANTES_DE_UN_LUGAR}|de) )?(?:la )?{manera} ", texto)
                       or re.search(rf" {manera} {nombre} ", texto)}
            localidad, texto = id_, re.sub(patron, " ", texto, count=1)
            break
    encontrados: list[tuple[str, str]] = []

    def anotar(nombre: str, de_donde: str, id_: str) -> None:
        # El mismo nombre en las dos ciudades: valen las dos.
        for lugar in [(de_donde, id_)] + [(loc, barrio) for otro, loc, barrio in _BARRIOS
                                          if otro == nombre and localidad in (None, loc)]:
            if lugar not in encontrados:
                encontrados.append(lugar)

    de_la_ciudad = [fila for fila in _BARRIOS if localidad in (None, fila[1])]
    # Primero con «en», «por», «zona»… (todos los que haya: «en Palermo o en Belgrano»); después el mal escrito («en
    # vila urquiza»); al final el nombre suelto.
    for nombre, de_donde, id_ in de_la_ciudad:
        con_preposicion = rf" (?:{_ANTES_DE_UN_LUGAR}) (?:de )?{nombre} "
        if re.search(con_preposicion, texto):
            texto = re.sub(con_preposicion, " ", texto, count=1)
            anotar(nombre, de_donde, id_)
    if not encontrados:
        texto, mal_escritos = _barrio_mal_escrito(texto, localidad)
        encontrados.extend(mal_escritos)
    if not encontrados:
        for nombre, de_donde, id_ in de_la_ciudad:
            if (nombre not in _SOLO_CON_PREPOSICION or nombre in pegados) and f" {nombre} " in texto:
                texto = texto.replace(f" {nombre} ", " ", 1)
                anotar(nombre, de_donde, id_)
                break
    if encontrados:
        # «en Belgrano o Núñez», «por Tolosa y Ringuelet», «en Palermo, Belgrano o Recoleta»: los otros también valen.
        for nombre, de_donde, id_ in de_la_ciudad:
            otro_mas = rf" (?:o|u|y|ni) (?:(?:{_ANTES_DE_UN_LUGAR}) )?(?:de )?{nombre} "
            if re.search(otro_mas, texto):
                texto = re.sub(otro_mas, " ", texto, count=1)
                anotar(nombre, de_donde, id_)
            elif nombre not in _SOLO_CON_PREPOSICION and f" {nombre} " in texto:
                texto = texto.replace(f" {nombre} ", " ", 1)
                anotar(nombre, de_donde, id_)
        return texto, tuple(encontrados)
    if rechazar:
        _que_no_sea_de_afuera(texto)
        _que_no_quede_un_lugar(texto)
    return texto, ((localidad, None),) if localidad else ()


def _que_no_sea_de_afuera(texto: str) -> None:
    """Un lugar conocido que no está en las listas («en Rosario», «dentista quilmes»): no se busca en otro lado. Se mira
    después de sacar los barrios de la lista: «Parque Avellaneda» es un barrio, no Avellaneda."""
    for afuera in _LUGARES_DE_AFUERA:
        if re.search(rf" (?:{_ANTES_DE_UN_LUGAR}) (?:de )?{afuera} ", texto):
            raise Rechazo(ZONA)
        if afuera not in _AFUERA_O_UN_NOMBRE:
            if f" {afuera} " in texto:
                raise Rechazo(ZONA)
        elif texto.endswith(f" {afuera} "):
            antes = texto[:-len(afuera) - 2].split()
            if antes and antes[-1] not in _ANTES_DE_UN_NOMBRE:
                raise Rechazo(ZONA)


def _barrio_mal_escrito(texto: str, localidad: str | None) -> tuple[str, list[tuple[str, str]]]:
    """«en palemro», «en vila urquiza», «en citybell»: después de una preposición de lugar, hasta tres palabras que suenan
    como un barrio de la lista o están a un error de tipeo."""
    for encontrado in re.finditer(rf" (?:{_ANTES_DE_UN_LUGAR}) (?=(\w+)(?: (\w+))?(?: (\w+))? )", texto):
        palabras = [p for p in encontrado.groups() if p]
        for cuantas in range(len(palabras), 0, -1):
            junto = "".join(palabras[:cuantas])
            if len(junto) < 6 or junto in _NO_ES_UN_LUGAR or junto in _CONOCIDAS:
                continue
            suena = _como_suena(junto)
            if not suena:
                continue
            candidatos = _BARRIOS_COMO_SUENAN.get(suena) or sorted({
                lugar for clave, lugares in _BARRIOS_COMO_SUENAN.items()
                if clave[0] == suena[0] and _a_un_error(suena, clave) for lugar in lugares})
            candidatos = [(loc, barrio) for loc, barrio in candidatos if localidad in (None, loc)]
            if len({barrio for _, barrio in candidatos}) == 1:
                frase = " ".join(palabras[:cuantas])
                return texto.replace(f"{encontrado.group(0)}{frase} ", " ", 1), candidatos
    return texto, []


def _que_no_quede_un_lugar(texto: str) -> None:
    """Si después de «en», «zona de», «cerca de»… queda un nombre que no es de un servicio ni una palabra común, es un
    lugar que no conocemos: no se busca en otro lado. «por» solo no alcanza: «por obra social», «por WhatsApp»."""
    # Con «(?=…)» para que dos seguidos se miren los dos: en «en la zona de Liniers» el lugar viene después de «zona de».
    for encontrado in re.finditer(r"(?= (?:zona de|cerca de|barrio de|lado de|en|zona|barrio) (?:el |la |los |las |lo )?(\w+) )",
                                  texto):
        palabra = encontrado.group(1)
        if palabra.isalpha() and len(palabra) > 3 and palabra not in _NO_ES_UN_LUGAR and palabra not in _RELLENO \
                and palabra not in _CONOCIDAS and not categorias.es_del_vocabulario(palabra):
            raise Rechazo(ZONA)


# --- Todo junto ---

_SEPARA = re.compile(r"\||\d{1,3}(?:\.\d{3})+(?!\d)|\d{1,2}[:.]\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|[a-z]+|\d+")


# «¿no puede ser el lunes?», «¿por qué no el lunes?»: pide el lunes. «¿tienen algo que no sea el lunes?» sí lo descarta.
_UNA_PREGUNTA_CON_NO = re.compile(
    rf"((?:^|[¿,;.!\n])\s*(?:y |o )?(?:(?:por ?que )?no (?:puede|podria|podra) ser|por ?que no|no(?= (?:(?:el|la|los|para) )*(?:{_NOMBRE_DE_DIA}|hoy|manana)\b))"
    r"|\bno (?:puede|podria|podra) ser)(?=[^¿?,;!\n]*\?)")


def leer(texto: str | None, hoy: date, con_lugar: bool = False) -> Leido:
    """Separa zona, días y horas de un pedido escrito de corrido. Rechazo si no es un pedido que se pueda buscar.

    «con_lugar»: el lugar ya viene en su campo aparte (barrio, o lat y lng). Lo que el texto diga de lugares se saca
    igual, pero nada de eso lo rechaza: «corte en capas» con el barrio elegido no es un lugar desconocido."""
    escrito = (texto or "").casefold()
    # «uñas», con eñe, no es el artículo «unas»: es el servicio.
    escrito = re.sub(r"\bu[ñ]as?\b", " manicura ", escrito)
    crudo = _sin_tildes(escrito)
    if _trae_una_orden(crudo):
        raise Rechazo(ORDEN)
    # «18-20 hs», «18:00-20:00»: de una hora a la otra.
    crudo = _HORAS_CON_GUION.sub(_con_guion, crudo)
    # «18h30» es 18:30; en «18 hs 30 min» y «10 hs 2 personas» el segundo número no es ni la hora ni el día.
    crudo = re.sub(r"\b(\d{1,2}) ?(?:hs|hrs|h) ?([0-5]\d)\b(?! ?(?:hs|hrs|h|min\w*)\b|[/:.]\d)", r"\1:\2", crudo)
    crudo = re.sub(r"(\d ?(?:hs|hrs|horas|h)) \d{1,3} ?(?=(?!(?:a|al|de|y|o|hs|hrs|horas|h)\b)[a-z])", r"\1 ", crudo)
    crudo = re.sub(r"\bno ?\?", "?", crudo)  # «¿tienen mañana, no?»: es para confirmar
    crudo = _UNA_PREGUNTA_CON_NO.sub(", ", crudo)
    # Los cortes de la frase sirven para leer los «no»; después se sacan. «p. m.» y «10.30» no son cortes.
    con_cortes = re.sub(r"[,;?!¿¡\n]+|\.(?= [a-z]{2,}|\s*$)", f" {_CORTE} ", crudo.replace(_CORTE, " "))
    con_cortes = _SEPARA.findall(re.sub(r"(\d)(hs|horas|hrs|h)\b", r"\1 hs", con_cortes))
    palabras = [p for p in con_cortes if p != _CORTE]
    if _cuenta_un_sintoma(f" {' '.join(palabras)} ", palabras):
        raise Rechazo(SINTOMA)
    corrido = f" {' '.join(_corregir(con_cortes))} "
    # «esta tarde», «esta noche»: hoy, a esa hora.
    corrido = re.sub(r" esta (manana|tarde|tardecita|noche) ", r" hoy a la \1 ", corrido)
    corrido, nos = _los_no(corrido, hoy)
    corrido, bordes = _la_hora_del_borde(corrido)
    corrido, hora_desde, hora_hasta = _las_horas(corrido)
    if nos.hora_desde is not None:
        hora_desde = max(hora_desde or 0, nos.hora_desde)
    if nos.hora_hasta is not None:
        hora_hasta = min(hora_hasta if hora_hasta is not None else MINUTOS_DEL_DIA, nos.hora_hasta)
    corrido, leidos = _los_dias(corrido, hoy, nos.menos, nos.menos_fechas)
    corrido, lugares = _la_zona(corrido, rechazar=not con_lugar)
    que = " ".join(p for p in corrido.split() if not re.fullmatch(r"[\d.]+", p) and p != "hs")
    if nos.dudoso:
        que = " ".join(p for p in que.split() if p not in _SOLO_DICEN_QUE_NO)
        return Leido(que=que, lugares=lugares, dudoso=True)
    if hora_desde is not None and hora_hasta is not None and hora_desde >= hora_hasta:
        hora_desde, hora_hasta = None, None  # se contradicen: no se filtra por hora
    dias = leidos.pedidos
    desde, hasta = (dias[0], dias[-1]) if dias else (None, None)
    borde = {cual: hora for cual, (dia, hora) in bordes.items()
             if dias and _es_ese_dia(dia, dias[0] if cual == "desde" else dias[-1], hoy)}
    salteados = tuple(dias) if dias and len(dias) < (hasta - desde).days + 1 else None
    return Leido(que=que, lugares=lugares, desde=desde, hasta=hasta, hora_desde=hora_desde, hora_hasta=hora_hasta,
                 dias=salteados, se_pidio_hasta=leidos.se_pidio_hasta, de_la_semana=leidos.de_la_semana,
                 menos_fechas=nos.menos_fechas, primero_desde=borde.get("desde"), ultimo_hasta=borde.get("hasta"),
                 hora_sin_usar=any(c not in borde and not (c == "hasta" and leidos.se_pidio_hasta) for c in bordes))
