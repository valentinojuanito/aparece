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
_MENOS_ESA_PARTE = re.compile(r" (?:pero )?(?:no|no puedo|menos|que no sea|salvo) (?:a|por|de) la (manana|tarde|noche) "
                              r"| (?:a|por|de) la (manana|tarde|noche) no(?: puedo (?!antes |despues |hasta )| $)")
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
    if h < 12 and (parte in ("tarde", "noche") or (parte is None and 1 <= h <= 7)):
        h += 12
    return h * 60 + m


# Lo que se dice con «no» se da vuelta antes de leer nada: «no antes del viernes» es desde el viernes y «no después de
# las 18», hasta las 18. «El lunes no puedo» es «menos el lunes», pero «el lunes no puedo antes de las 18» es el lunes
# desde las 18, y «el viernes no muy temprano», el viernes.
_NO = r"(?: pero)? no (?:puedo |podria |puede ser |me sirve )?"
_NOMBRES_DE_DIA = rf"(?:(?:el|los) )?(?:{'|'.join(_DIAS)}|sabados|domingos)"
_CON_NO = (
    (re.compile(rf"{_NO}(?:antes|hasta)(?: del?| el)? mediodia "), " desde las 12 "),
    (re.compile(rf"{_NO}(?:despues|pasado|desde)(?: del?| el)? mediodia "), " antes del mediodia "),
    (re.compile(rf"{_NO}(?:antes del|hasta el) "), " desde el "),
    (re.compile(rf"{_NO}(?:antes de|hasta) "), " desde "),
    (re.compile(rf"{_NO}(?:despues del|a partir del|desde el) "), " hasta el "),
    (re.compile(rf"{_NO}(?:despues de|a partir de|desde) "), " hasta "),
    (re.compile(rf"{_NO}(?:muy |tan )(?:temprano|tarde) "), " "),
    (re.compile(rf" ({_NOMBRES_DE_DIA}(?:(?: (?:y|o|ni))? {_NOMBRES_DE_DIA})*|hoy|(?<!la )manana)"
                r" no(?: puedo| podria| me sirven?)? (?=$|(?!(?:antes|despues|a|por|de|hasta|desde|puedo|me|hay|tienen|tenes|"
                r"tiene|atienden|abren|importa) )(?<=puedo )|(?<=sirve )|(?<=sirven ))"), r" menos \1 "),
)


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

    for patron, en_su_lugar in _CON_NO:
        texto = patron.sub(en_su_lugar, texto)
    # «9 pm», «10pm», «8 p. m.»: es lo mismo que decir «de la noche».
    texto = re.sub(r" (\d{1,2}(?:[:.]\d{2})?) (?:pm|p m) ", r" \1 de la tarde ", texto)
    texto = re.sub(r" (\d{1,2}(?:[:.]\d{2})?) (?:am|a m) ", r" \1 de la manana ", texto)
    # Lo que va pegado al día se escribe como lo demás: «lunes 18 a 20 hs» → «lunes de 18 a 20 hs», «lunes 18 hs» →
    # «lunes a las 18 hs». Así el número no se lee después como el día del mes.
    texto = _DIA_Y_ENTRE.sub(lambda e: f" {e.group(1)} de{e.group(0)[len(e.group(1)) + 1:]}", texto)
    texto = _DIA_Y_HORA.sub(lambda e: f" {e.group(1)} a las{e.group(0)[len(e.group(1)) + 1:]}", texto)
    texto = _ENTRE.sub(entre, texto)  # antes que «desde las»: «desde las 6 hasta las 8» es un rato entero
    texto = _HS_DESDE.sub(desde_las, texto)
    texto = _HS_HASTA.sub(antes_de_las, texto)
    texto = _DESDE_LAS.sub(desde_las, texto)
    texto = _ANTES_DE_LAS.sub(antes_de_las, texto)
    texto = _MAS_O_MENOS_A_LAS.sub(mas_o_menos, texto)
    texto = _A_LAS.sub(a_las, texto)

    def menos_esa_parte(encontrado: re.Match) -> str:
        parte = encontrado.group(1) or encontrado.group(2)
        # Sin la tarde quedan dos ratos separados: no se filtra, que es mejor que buscar justo a la tarde.
        acotar(*{"manana": (12 * 60, None), "noche": (None, 18 * 60), "tarde": (None, None)}[parte])
        return " "

    texto = _MENOS_ESA_PARTE.sub(menos_esa_parte, texto)
    for patron, a, b in _PARTES_DEL_DIA:
        texto, cuantas = patron.subn(" ", texto)
        if cuantas:
            acotar(a or None, b if b < MINUTOS_DEL_DIA else None)
        # «mañana a la mañana»: dos patrones pegados comparten el espacio; se vuelve a mirar una vez.
        texto, cuantas = patron.subn(" ", texto)
    return texto, desde, hasta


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
# «menos el lunes», «salvo martes y jueves», «no puedo los viernes», «el lunes no puedo».
_NI_ESE_DIA = re.compile(
    rf" (?:pero )?(?:(?:menos|salvo|excepto|que no sean?|no puedo) (?:el |los )?|no (?:el |los ))(?:{_NOMBRE_DE_DIA})s?"
    rf"(?:(?: (?:y|o|ni))?(?: (?:el|los))? (?:{_NOMBRE_DE_DIA})s?)* (?!\d)")
# «menos hoy», «que no sea mañana».
_NI_HOY = re.compile(r" (?:pero )?(?:menos|salvo|excepto|que no sea|no puedo|no) (?:para )?(hoy|manana) ")
# «menos el 20», «salvo el lunes 18».
_NI_ESA_FECHA = re.compile(rf" (?:pero )?(?:menos|salvo|excepto|que no sea|no puedo|no) el (?:(?:{_NOMBRE_DE_DIA}) )?(\d{{1,2}})"
                           rf"(?:/(\d{{1,2}})| de ({_NOMBRE_DE_MES}))? ")
# «del 5 al 10», «entre el 18 y el 22», «del 28 de enero al 3 de febrero».
_UNA_FECHA = rf"(?:(?:{_NOMBRE_DE_DIA}) )?(\d{{1,2}})(?:/(\d{{1,2}})| de ({_NOMBRE_DE_MES}))?"
_DE_FECHA_A_FECHA = rf" (?:del|de el|desde el|entre el) {_UNA_FECHA} (?:al|hasta el|y el) {_UNA_FECHA} "
_UN_DIA_NOMBRADO = (rf"(?=(?:(?:el|la|dia) )*(?:{_NOMBRE_DE_DIA}|hoy|manana|pasado manana|semana que viene|proxima semana) "
                    r"|el (?:dia )?\d{1,2}[ /])")
# «a partir del miércoles», «desde mañana», «del 20 en adelante»: ese día y los que siguen. «después del miércoles», sin él.
_DE_AHI_EN_MAS = re.compile(rf" (?:a partir de|desde|(despues de|luego de)) {_UN_DIA_NOMBRADO}")
_EN_ADELANTE = re.compile(r" (?:en|para) adelante ")
# «hasta el viernes», «antes del viernes»: de hoy a ese día. «antes», sin él.
_HASTA_AHI = re.compile(rf" (?:hasta|(antes de)) {_UN_DIA_NOMBRADO}")
_DIAS_SIN_FECHA = 7  # sin una fecha, se busca en los próximos 7 días (buscador.DIAS_POR_DEFECTO)
_DIAS_DE_UN_RANGO = 14  # y, si el rango es más largo, en los primeros 14 (buscador.DIAS_MAXIMOS)


def _de_corrido(primero: date, ultimo: date) -> list[date]:
    return [primero + timedelta(days=n) for n in range((ultimo - primero).days + 1)]


def _los_dias(texto: str, hoy: date) -> tuple[str, list[date], date | None]:
    """Saca del texto lo que habla de días. Devuelve lo que queda, los días pedidos, en orden y sin repetir, y el último
    día que se pidió si el rango era más largo de lo que se busca y hubo que cortarlo."""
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
    solo: set[int] = set()  # de qué días de la semana puede ser, si se dijo un rango
    menos: set[int] = set()  # de cuáles no
    menos_fechas: set[date] = set()

    def un_rango(encontrado: re.Match) -> str:
        solo.update(_del_uno_al_otro(_DIAS[encontrado.group(1)], _DIAS[encontrado.group(2)]))
        return " "

    def ni_ese(encontrado: re.Match) -> str:
        menos.update(_DIAS[dia] for dia in re.findall(_NOMBRE_DE_DIA, encontrado.group(0)))
        return " "

    def ni_esa_fecha(encontrado: re.Match) -> str:
        fecha = _fecha(hoy, int(encontrado.group(1)), _mes(encontrado.group(2), encontrado.group(3)))
        if fecha is not None:
            menos_fechas.add(fecha)
        return " "

    un_rango_de_fechas = False

    def de_una_fecha_a_otra(encontrado: re.Match) -> list[date] | None:
        nonlocal un_rango_de_fechas
        leidos = _de_una_fecha_a_otra(encontrado, hoy)
        un_rango_de_fechas = un_rango_de_fechas or leidos is not None
        return leidos

    def ni_hoy(encontrado: re.Match) -> str:
        menos_fechas.add(hoy + timedelta(days=0 if encontrado.group(1) == "hoy" else 1))
        return " "

    def de_esa_semana(nombrados: str, la_que_viene: str | None) -> list[date] | None:
        cuales = [_DIAS[dia] for dia in re.findall(_NOMBRE_DE_DIA, nombrados)]
        if re.search(r" (?:a|al|hasta) |entre ", nombrados):
            cuales = _del_uno_al_otro(cuales[0], cuales[-1])
        primero = hoy + timedelta(days=7 - hoy.weekday()) if la_que_viene else hoy
        return [d for d in _de_corrido(primero, primero + timedelta(days=6 - primero.weekday())) if d.weekday() in cuales] or None

    texto = _NI_HOY.sub(ni_hoy, texto)
    texto = _DESDE_UN_DIA_HASTA_OTRO.sub(r" del \1 al \2 ", texto)
    texto = _NI_ESE_DIA.sub(ni_ese, _NI_ESA_FECHA.sub(ni_esa_fecha, texto))
    sacar(_DIAS_DE_ESA_SEMANA, lambda e: de_esa_semana(e.group(1), e.group(2)))
    sacar(_ESA_SEMANA_ESOS_DIAS, lambda e: de_esa_semana(e.group(2), e.group(1)))
    texto = _DE_UN_DIA_A_OTRO.sub(un_rango, texto)
    texto, de_semana = _DIAS_DE_SEMANA.subn(" ", texto)
    if de_semana:
        solo.update(range(5))
    sacar(_DE_FECHA_A_FECHA, de_una_fecha_a_otra)
    texto = re.sub(r" (a partir|despues|luego|antes) del ", r" \1 de el ", texto)
    de_ahi_en_mas, hasta_ahi = _DE_AHI_EN_MAS.search(texto), _HASTA_AHI.search(texto)
    texto = _HASTA_AHI.sub(" ", _DE_AHI_EN_MAS.sub(" ", texto))
    texto, en_adelante = _EN_ADELANTE.subn(" ", texto)
    sabado = hoy + timedelta(days=(5 - hoy.weekday()) % 7)  # el de esta semana (hoy, si es sábado)
    finde = [hoy, hoy] if hoy.weekday() == 6 else [sabado, sabado + timedelta(days=1)]
    lunes_que_viene = hoy + timedelta(days=7 - hoy.weekday())

    def un_dia(cual: int) -> list[date]:
        if solo:  # «de lunes a viernes y los sábados»: se suma
            solo.add(cual)
            return []
        return [_proximo(hoy, cual)]

    def entre_dos_dias(uno: int, otro: int) -> list[date]:
        return _de_corrido(_proximo(hoy, uno), _proximo(hoy, uno) + timedelta(days=(otro - uno) % 7))

    # El finde va antes que la semana: «el fin de semana que viene» es un finde, no la semana que viene. «a fin de
    # mes» y «para fin de año» no son un finde.
    sacar(r" (?:el |este |para el |en el )?(?:finde|fin de semana)(?: que viene| proximo)? ", lambda _: finde)
    sacar(r" (?:la |de la |para la )?(?:semana que viene|proxima semana|semana proxima|semana siguiente) ",
          lambda _: _de_corrido(lunes_que_viene, lunes_que_viene + timedelta(days=6)))
    sacar(r" (?:en |durante |para )?(?:esta|la) semana ",
          lambda _: _de_corrido(hoy, hoy + timedelta(days=6 - hoy.weekday())))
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
    pedidos = sorted(set(dias))
    if pedidos and (de_ahi_en_mas or en_adelante or hasta_ahi):
        primero, ultimo = pedidos[0], pedidos[-1]
        if de_ahi_en_mas and de_ahi_en_mas.group(1):
            primero = (ultimo if not hasta_ahi else primero) + timedelta(days=1)
        if hasta_ahi and hasta_ahi.group(1):
            ultimo -= timedelta(days=1)
        if not hasta_ahi:
            ultimo = primero + timedelta(days=_DIAS_SIN_FECHA - 1)
        elif not (de_ahi_en_mas or en_adelante):
            primero = hoy
        pedidos = _de_corrido(primero, ultimo) or pedidos
    if solo or menos or menos_fechas:
        base = pedidos or _de_corrido(hoy, hoy + timedelta(days=_DIAS_SIN_FECHA - 1))
        quedan = [d for d in base if (not solo or d.weekday() in solo) and d.weekday() not in menos and d not in menos_fechas]
        pedidos = quedan or pedidos  # si se contradicen y no queda ninguno, valen los que se nombraron
    if pedidos and (un_rango_de_fechas or de_ahi_en_mas or hasta_ahi) \
            and (pedidos[-1] - pedidos[0]).days >= _DIAS_DE_UN_RANGO:
        return texto, [d for d in pedidos if (d - pedidos[0]).days < _DIAS_DE_UN_RANGO], pedidos[-1]
    return texto, pedidos, None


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
    mes = del_comienzo or del_final or (ultimo.month if int(dia_a) <= int(dia_b) else (ultimo.month - 2) % 12 + 1)
    anio = ultimo.year if mes <= ultimo.month else ultimo.year - 1
    if not 1 <= mes <= 12 or not _existe(anio, mes, int(dia_a)):
        return None
    primero = max(date(anio, mes, int(dia_a)), hoy)
    return _de_corrido(primero, ultimo) if primero <= ultimo else None


def _una(fecha: date | None) -> list[date] | None:
    return None if fecha is None else [fecha]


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

_SEPARA = re.compile(r"\d{1,2}[:.]\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|[a-z]+|\d+")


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
    palabras = _SEPARA.findall(re.sub(r"(\d)(hs|horas|hrs|h)\b", r"\1 hs", crudo))
    if _cuenta_un_sintoma(f" {' '.join(palabras)} ", palabras):
        raise Rechazo(SINTOMA)
    corrido = f" {' '.join(_corregir(palabras))} "
    # «esta tarde», «esta noche»: hoy, a esa hora.
    corrido = re.sub(r" esta (manana|tarde|tardecita|noche) ", r" hoy a la \1 ", corrido)
    corrido, hora_desde, hora_hasta = _las_horas(corrido)
    corrido, dias, se_pidio_hasta = _los_dias(corrido, hoy)
    corrido, lugares = _la_zona(corrido, rechazar=not con_lugar)
    if hora_desde is not None and hora_hasta is not None and hora_desde >= hora_hasta:
        hora_desde, hora_hasta = None, None  # se contradicen: no se filtra por hora
    que = " ".join(p for p in corrido.split() if not p.isdigit() and p != "hs")
    desde, hasta = (dias[0], dias[-1]) if dias else (None, None)
    salteados = tuple(dias) if dias and len(dias) < (hasta - desde).days + 1 else None
    return Leido(que=que, lugares=lugares, desde=desde, hasta=hasta, hora_desde=hora_desde, hora_hasta=hora_hasta,
                 dias=salteados, se_pidio_hasta=se_pidio_hasta)
