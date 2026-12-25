"""Los datos del cliente final y el canal por el que llegó la reserva.

Regla 3: del cliente se guarda nombre, teléfono y, si hace falta, email. Nada más: ni motivo de consulta ni datos de salud.
El nombre es el único texto libre que escribe el cliente, así que es donde se filtra eso.
"""

import re
import unicodedata

import phonenumbers

from .disponibilidad import DatoInvalido
from .textos import limpiar

# --- Canal de origen ---

# La lista del día 2. Por MCP solo pueden salir claude, chatgpt, gemini u otro: web y whatsapp los pone el código del canal.
CANALES = ("claude", "chatgpt", "gemini", "web", "whatsapp", "otro")
# Pedazos del nombre que dice tener el cliente MCP (clientInfo.name) o de su User-Agent, en minúscula, y su canal.
# Lo observado (ver docs/reservas/decisiones.md): Claude manda «claude-ai», «claude-code», «Anthropic/ClaudeAI» o
# «Anthropic/Toolbox», y User-Agent «Claude-User»; ChatGPT, «openai-mcp»; Codex, «codex-mcp-client»; Gemini CLI,
# «gemini-cli-mcp-client»; la app de Gemini, «Gemini» con User-Agent «Google».
_CANAL_POR_PEDAZO = (
    (("claude", "anthropic", "local-agent-mode"), "claude"),
    (("chatgpt", "openai", "codex"), "chatgpt"),
    (("gemini",), "gemini"),
)
# User-Agent que son exactamente esto (no alcanza con que lo contengan: «Googlebot» no es Gemini).
_CANAL_POR_AGENTE_EXACTO = {"google": "gemini"}


def _canal_de(texto: object, exactos: dict[str, str] | None = None) -> str:
    if not isinstance(texto, str):
        return "otro"
    texto = texto.strip().lower()
    if exactos and texto in exactos:
        return exactos[texto]
    for pedazos, canal in _CANAL_POR_PEDAZO:
        if any(pedazo in texto for pedazo in pedazos):
            return canal
    return "otro"


def canal_de_cliente_mcp(nombre: object, agente: object = None) -> str:
    """Lleva lo que dice ser el cliente MCP a uno de los canales. Lo que no se reconoce es «otro».

    Primero el nombre (clientInfo.name, que llega en cada pedido con el protocolo 2026-07-28). Si no está o no dice
    nada (por ejemplo «mcp», el nombre por defecto del SDK), el User-Agent: con el protocolo anterior y sin estado, el
    pedido que reserva no trae el nombre. Las dos cosas las declara el cliente y nadie las verifica: el canal es una
    pista para las estadísticas, nunca un permiso. El texto del cliente no se guarda ni se loguea: solo el canal.
    """
    canal = _canal_de(nombre)
    if canal == "otro":
        canal = _canal_de(agente, _CANAL_POR_AGENTE_EXACTO)
    return canal


def validar_canal(canal: str) -> str:
    """El canal lo pone el código, nunca el cliente: uno que no está en la lista es un error de programación."""
    if canal not in CANALES:
        raise ValueError(f"canal desconocido: {canal!r}")
    return canal


# --- Teléfono ---

LARGO_TELEFONO = 40
# Lo que se puede escribir en un teléfono además de los números. Cualquier otra cosa (letras, «int», «llamame al…») se
# rechaza antes de dárselo a phonenumbers, que sacaría el número de adentro de un texto.
_SIGNOS_TELEFONO = set(" -.()/+")
_FALTA_CARACTERISTICA = ("No reconocemos ese teléfono. Escribilo completo, con la característica: por ejemplo, "
                         "11 1234-5678 o 221 555-1234.")


def normalizar_telefono(texto: object) -> str:
    """Devuelve el teléfono como +549 + característica + número (10 dígitos), el formato con que llega por WhatsApp.

    Acepta las formas de siempre: con o sin +54, con o sin 9, con 0 y 15 o sin ellos. Un número escrito como fijo
    también se pasa a +549, porque no hay forma de distinguirlo de un celular escrito sin el 15. Solo Argentina.
    """
    if not isinstance(texto, str):
        raise DatoInvalido("Falta el teléfono: tiene que ser un texto, por ejemplo «11 1234-5678».")
    texto = texto.strip()
    if not texto:
        raise DatoInvalido("Falta el teléfono.")
    if len(texto) > LARGO_TELEFONO:
        raise DatoInvalido(f"El teléfono es demasiado largo: puede tener hasta {LARGO_TELEFONO} caracteres.")
    if any(not (letra.isascii() and letra.isdigit()) and letra not in _SIGNOS_TELEFONO for letra in texto) \
            or "+" in texto[1:]:
        raise DatoInvalido("Escribí el teléfono con solo números (se pueden usar espacios, guiones, paréntesis y un + "
                           "al principio).")
    try:
        numero = phonenumbers.parse(texto, "AR")
    except phonenumbers.NumberParseException:
        raise DatoInvalido(_FALTA_CARACTERISTICA) from None
    if numero.country_code != 54:
        raise DatoInvalido("Por ahora solo se puede reservar con un teléfono de Argentina.")
    nacional = phonenumbers.national_significant_number(numero)
    if len(nacional) > 11 and nacional.startswith("9"):
        # «+54 9 221 15 555-1234» o «+54 9 0221 555-1234»: el 9 de los celulares y además el 15 o el 0 de marcar desde
        # acá. Es una forma muy común de escribirlo. Sin el 9, la librería ya sabe sacar el 0 y el 15.
        try:
            sin_el_9 = phonenumbers.parse(nacional[1:], "AR")
        except phonenumbers.NumberParseException:
            raise DatoInvalido(_FALTA_CARACTERISTICA) from None
        if sin_el_9.country_code != 54:  # «9 00 1 …»: el 00 es la salida internacional, y el número es de otro país
            raise DatoInvalido(_FALTA_CARACTERISTICA)
        nacional = phonenumbers.national_significant_number(sin_el_9)
    if len(nacional) == 11 and nacional.startswith("9"):
        nacional = nacional[1:]
    if len(nacional) != 10:
        raise DatoInvalido(_FALTA_CARACTERISTICA)
    normalizado = "+549" + nacional
    celular = phonenumbers.parse(normalizado, None)
    if not phonenumbers.is_valid_number(celular) or phonenumbers.number_type(celular) not in (
            phonenumbers.PhoneNumberType.MOBILE, phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE):
        raise DatoInvalido(_FALTA_CARACTERISTICA)
    return normalizado


def enmascarar_telefono(telefono: str) -> str:
    """«+5491112345678» → «+549******5678»: alcanza para que el cliente reconozca su número y no sirve para llamarlo."""
    return telefono[:4] + "*" * max(len(telefono) - 8, 0) + telefono[-4:]


# --- Nombre ---

LARGO_NOMBRE = 80
_SIGNOS_NOMBRE = set(" '’ʼ-.")
# Palabras enteras (sin tildes, en minúscula) que en un nombre solo pueden ser un motivo de consulta o un dato de salud.
# No es un filtro perfecto: es el freno para el caso común (un agente que pega «dolor de muela» en el nombre).
# Primero lo general y odontología; después las formas en adjetivo, kinesiología y estética. Antes de sumar una palabra,
# mirar que no sea también un nombre o un apellido: por eso no están «dolores», «remedios» ni «asma». La excepción son
# «muela», «muelas» y «diente», que también son apellidos (poco frecuentes) y se quedan: sin ellas pasaría «Ana Pérez
# muela», y la regla 3 pesa más. Quien se llama así reserva con la inicial del apellido.
# Al final, inglés y portugués (día 5): los agentes escriben en el idioma de la charla. Quedan afuera las que también son
# nombres o apellidos: «ache», «sick» y «dent» en inglés; «dor», «dores» (María das Dores) y «siso» en portugués.
_PALABRAS_DE_SALUD = frozenset("""
    dolor duele duelen molestia molestias sintoma sintomas fiebre infeccion absceso flemon hinchazon
    hinchado hinchada inflamacion inflamado inflamada sangrado sangra encia encias muela muelas diente dientes caries
    implante implantes conducto endodoncia extraccion ortodoncia brackets protesis fractura
    embarazo embarazada embarazadas alergia alergias alergico alergica urgencia urgente emergencia diagnostico
    tratamiento medicacion medicamento medicamentos antibiotico antibioticos diabetes diabetico diabetica hipertension
    presion cancer hiv vih cirugia operacion operado operada internado internada enfermo enferma enfermedad
    consulta motivo acne
    hipertenso hipertensa infectado infectada infecciones fracturas fracturado fracturada sangrando
    lesion lesiones lesionado lesionada herida heridas lastimado lastimada dolorido dolorida adolorido adolorida
    lumbalgia lumbago cervicalgia dorsalgia ciatica ciatico esguince esguinces contractura contracturas contracturado
    contracturada tendinitis bursitis fascitis artrosis artritis escoliosis osteoporosis fibromialgia torticolis
    hernia hernias desgarro desgarros desgarrado desgarrada luxacion fisura
    psoriasis dermatitis rosacea celulitis varices herpes hongos estrias flacidez verruga verrugas eccema eczema
    alopecia melasma vitiligo cicatriz cicatrices quemadura quemaduras
    asmatico asmatica celiaco celiaca epilepsia epileptico epileptica
    gingivitis periodontitis periodontal bruxismo pulpitis halitosis sangre sangrado sangrar
    anticoagulante anticoagulantes anticoagulado anticoagulada paciente oncologia oncologico oncologica
    seropositivo seropositiva quimioterapia quimio radioterapia marcapasos gripe covid coronavirus migrana migranas
    jaqueca ansiedad panico bipolar trastorno depresion deprimido deprimida amamantando lactancia gestante tiroides
    hipotiroidismo rodilla rodillas hombro hombros espalda cadera tobillo tobillos
    toothache toothaches tooth teeth pain pains painful pregnant pregnancy allergy allergies allergic fever infection
    infected swelling swollen bleeding diabetic surgery emergency urgent cavity cavities braces rootcanal filling
    migraine headache anxiety depression depressed injury injured sore wound cough flu illness disease symptom
    symptoms treatment checkup implant implants extraction gums asthma asthmatic arthritis
    dente dentes gravida gravidez inflamacao inchaco inchada febre sangramento cirurgia doente doenca gengiva
    gengivas carie tratamento machucado machucada ferida feridas alergica
""".split())
# Palabras que en un nombre solo pueden ser el principio de una frase («Ana tiene…», «Juan necesita…»). Se buscan
# solo en el nombre: en un email no dicen nada.
_PALABRAS_DE_FRASE = frozenset("tiene tengo tenia tuvo siente siento sentia necesita necesito padece padezco sufre "
                               "sufro".split())
# Partículas de los apellidos compuestos: no cuentan para el tope de palabras del nombre.
_PARTICULAS = frozenset("de del la las los y e da das do dos di van von der den".split())
PALABRAS_DEL_NOMBRE = 6


# Letras latinas que NFKD no lleva a la común y se leen igual: «ı» (sin punto, del turco), «ɑ», «ɩ», «ȷ», «ɡ». Las
# versalitas («ᴅᴏʟᴏʀ») se resuelven por su nombre Unicode, en _letra_comun.
_PARECIDAS = str.maketrans({"\u0131": "i", "\u0251": "a", "\u0269": "i", "\u0237": "j", "\u0261": "g"})


def _letra_comun(letra: str) -> str:
    nombre = unicodedata.name(letra, "")
    if nombre.startswith("LATIN LETTER SMALL CAPITAL ") and len(nombre) == len("LATIN LETTER SMALL CAPITAL ") + 1:
        return nombre[-1].lower()
    return letra


def _sin_tildes(texto: str) -> str:
    """Sin tildes ni marcas, y con las letras de formato especial en su forma común (NFKD): «ｄｏｌｏｒ» (anchas),
    «𝐝𝐨𝐥𝐨𝐫» (negritas de símbolos), «d⃝o⃝l⃝o⃝r⃝» (con marcas envolventes), «ᴅᴏʟᴏʀ» (versalitas) o «dolor» con una
    «ı» sin punto se leen «dolor». Solo para buscar palabras: el nombre se guarda como se escribió."""
    return "".join(_letra_comun(letra) for letra in unicodedata.normalize("NFKD", texto).translate(_PARECIDAS)
                   if unicodedata.category(letra)[0] != "M")


# En un email no se buscan «consulta» ni «motivo», ni en el usuario ni en el dominio: solas no son un dato de salud y
# son casillas comunes («consulta@estudio.com.ar»). En el nombre sí se buscan: ahí solo pueden ser el principio de un
# motivo («Sofía - consulta por fiebre»).
_PALABRAS_DE_SALUD_EN_EMAIL = _PALABRAS_DE_SALUD - frozenset(("consulta", "motivo"))
# En el dominio tampoco se buscan las especialidades ni los servicios: son justo los nombres de los dominios de
# clínicas («ortodoncia-palermo.com.ar», «cirugia-plastica.com.ar»). Los síntomas y las enfermedades sí.
_PALABRAS_DE_SALUD_EN_DOMINIO = _PALABRAS_DE_SALUD_EN_EMAIL - frozenset("""
    encia encias muela muelas diente dientes implante implantes conducto endodoncia extraccion ortodoncia brackets
    protesis urgencia urgente emergencia diagnostico tratamiento cirugia operacion
    paciente oncologia oncologico oncologica quimioterapia radioterapia periodontal
    tooth teeth emergency urgent braces rootcanal implant implants extraction surgery treatment checkup gums
    dente dentes cirurgia tratamento gengiva gengivas
""".split())


# Alfabetos con letras que se ven iguales entre sí («o», «о», «ο», «Ꭰ» cherokee, «Ⲟ» copto): una palabra no los mezcla.
_ALFABETOS_PARECIDOS = frozenset(("LATIN", "CYRILLIC", "GREEK", "CHEROKEE", "ARMENIAN", "COPTIC"))


def _alfabeto(letra: str) -> str:
    """«LATIN», «CYRILLIC», «GREEK»…: la primera palabra del nombre Unicode de la letra (las marcas no tienen)."""
    return unicodedata.name(letra, "").split(" ", 1)[0] if unicodedata.category(letra)[0] == "L" else ""


def _palabras(texto: str) -> list[str]:
    """Las palabras, sin tildes y en minúscula, leídas de tres maneras: separando las pegadas en camelCase
    («dolorDeMuela»), enteras, y unidas a través de un guion, un apóstrofo o un punto («em-barazada», «do'lor»,
    «ana.em.barazada»: cada tramo seguido de pedazos). El corte solo no alcanza: con una mayúscula de más parte «DOlor»
    en «D» y «olor»."""
    separado = re.sub(r"(?<=[^\W\d_])(?=[A-ZÁÉÍÓÚÑ][a-záéíóúñ])|(?<=[a-záéíóúñ])(?=[A-ZÁÉÍÓÚÑ])", " ", texto)
    palabras = [palabra for forma in (separado, texto)
                for palabra in re.findall(r"[^\W\d_]+", _sin_tildes(forma).lower())]
    for grupo in texto.split():
        pedazos = re.findall(r"[^\W\d_]+", _sin_tildes(grupo).lower())
        palabras += ["".join(pedazos[desde:hasta]) for desde in range(len(pedazos))
                     for hasta in range(desde + 2, len(pedazos) + 1)]
    return palabras


def _tiene_datos_de_salud(texto: str, palabras_de_salud: frozenset[str] = _PALABRAS_DE_SALUD) -> bool:
    return any(palabra in palabras_de_salud for palabra in _palabras(texto))


def _etiqueta_legible(etiqueta: str) -> str:
    """Una parte del dominio como se lee: «xn--infeccin-13a» es «infección» escrito en punycode.

    Se pasa a minúscula antes: Python 3.11 y 3.12 devuelven «XN--…» sin decodificar y 3.13 lo decodifica."""
    if etiqueta.lower().startswith("xn--"):
        try:
            return etiqueta.lower().encode("ascii").decode("idna")
        except UnicodeError:
            return etiqueta
    return etiqueta


# Nombres de campos libres que alguien puede intentar mandar. Se nombran en el error: ayudan a entender el rechazo.
_CAMPOS_LIBRES_CONOCIDOS = frozenset("""
    motivo motivo_consulta motivo_de_consulta consulta sintoma sintomas nota notas observacion observaciones comentario
    comentarios diagnostico
""".split())
_NOMBRE_DE_CAMPO = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,29}")


def nombres_de_mas(nombres) -> str | None:
    """Los campos o argumentos que sobraron, listos para el error («motivo», «notas»), o None si alguno no se puede
    repetir. El nombre también es texto libre: «?embarazada de 12 semanas=1» o un campo «dolor de muela» llevan el dato
    en el nombre. Se repiten solo los que tienen forma de nombre de campo y no son un dato de salud."""
    nombres = sorted({str(nombre) for nombre in nombres})
    for nombre in nombres:
        if not _NOMBRE_DE_CAMPO.fullmatch(nombre):
            return None
        if nombre.lower() not in _CAMPOS_LIBRES_CONOCIDOS and _tiene_datos_de_salud(nombre):
            return None
    return ", ".join(f"«{nombre}»" for nombre in nombres[:5]) + (" y otros" if len(nombres) > 5 else "")


def validar_nombre(texto: object) -> str:
    """Devuelve el nombre en una línea y sin espacios de más. Solo letras, espacios, apóstrofo, guion y punto."""
    if not isinstance(texto, str):
        raise DatoInvalido("Falta el nombre: tiene que ser un texto.")
    nombre = " ".join(unicodedata.normalize("NFC", texto).split())
    if not nombre:
        raise DatoInvalido("Falta el nombre de quien va al turno.")
    if len(nombre) > LARGO_NOMBRE:
        raise DatoInvalido(f"El nombre puede tener hasta {LARGO_NOMBRE} caracteres.")
    if _tiene_datos_de_salud(nombre, _PALABRAS_DE_SALUD | _PALABRAS_DE_FRASE):
        raise DatoInvalido("En el nombre va solo el nombre de quien va al turno: no escribas el motivo de la consulta "
                           "ni datos de salud, que no se guardan.")
    if any(letra.isdigit() for letra in nombre):
        raise DatoInvalido("El nombre no puede tener números.")
    # Lo que limpiar() saca al mostrar (rellenos coreanos, unidor de grafemas, selectores de variación) para Unicode son
    # letras o marcas, pero no se ven: tampoco valen acá. Ni el selector de emoji, que limpiar() deja para los «❤️».
    if limpiar(nombre, LARGO_NOMBRE) != nombre or "\ufe0f" in nombre:
        raise DatoInvalido("El nombre solo puede tener letras, espacios, apóstrofos, guiones y puntos.")
    for letra in nombre:
        if letra not in _SIGNOS_NOMBRE and unicodedata.category(letra)[0] not in "LM":
            raise DatoInvalido("El nombre solo puede tener letras, espacios, apóstrofos, guiones y puntos.")
    # Una «о» cirílica se ve igual que una «o»: «dоlor» pasaría la lista de palabras. Un nombre puede estar escrito en
    # otro alfabeto («Иван Петров»), pero cada palabra va en uno solo.
    for palabra in re.findall(r"[^\W\d_]+", nombre):
        if len({_alfabeto(letra) for letra in palabra} & _ALFABETOS_PARECIDOS) > 1:
            raise DatoInvalido("En el nombre, cada palabra va escrita con letras de un mismo alfabeto: hay una con "
                               "letras mezcladas (por ejemplo, una «о» cirílica en lugar de una «o»).")
    # La lista de palabras nunca va a estar completa: también se mira la forma. Un guion, un apóstrofo o un punto van
    # pegados a una letra («Pérez-García», «D'Angelo», «Juan P.»); suelto, separa el nombre de otra cosa («Ana Pérez -
    # gingivitis»). Y un nombre tiene hasta PALABRAS_DEL_NOMBRE palabras, sin contar las partículas: más es una frase.
    for posicion, letra in enumerate(nombre):
        if letra in _SIGNOS_NOMBRE and letra != " ":
            antes = nombre[posicion - 1] if posicion else " "
            despues = nombre[posicion + 1] if posicion + 1 < len(nombre) else " "
            if not antes.isalpha() or (letra != "." and not despues.isalpha()):
                raise DatoInvalido("En el nombre, los guiones, los apóstrofos y los puntos van pegados a una letra, "
                                   "como en «Pérez-García», «D'Angelo» o «Juan P.».")
    palabras = [palabra for palabra in nombre.split() if _sin_tildes(palabra).lower() not in _PARTICULAS]
    if len(palabras) > PALABRAS_DEL_NOMBRE:
        raise DatoInvalido(f"En el nombre va solo el nombre y el apellido de quien va al turno (hasta "
                           f"{PALABRAS_DEL_NOMBRE} palabras), sin el motivo de la consulta.")
    if sum(1 for letra in nombre if unicodedata.category(letra)[0] == "L") < 2:
        raise DatoInvalido("El nombre tiene que tener al menos 2 letras.")
    return nombre


# --- Email ---

LARGO_EMAIL = 200
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")


def validar_email(texto: object) -> str | None:
    """El email es opcional: vacío es None. Si viene, tiene que tener forma de email; el dominio queda en minúscula."""
    if texto is None:
        return None
    if not isinstance(texto, str):
        raise DatoInvalido("El email tiene que ser un texto, por ejemplo «ana@ejemplo.com».")
    email = texto.strip()
    if not email:
        return None
    if len(email) > LARGO_EMAIL or not _EMAIL.fullmatch(email) or ".." in email or email.startswith("."):
        raise DatoInvalido("Ese email no parece válido. Escribilo como «ana@ejemplo.com», o dejalo vacío.")
    usuario, dominio = email.rsplit("@", 1)
    # El dominio también es texto libre («ana@dolor-de-muela.com», «ana@gmail.embarazada»): se miran todas sus partes,
    # también la terminación y las que vienen en punycode, con la lista sin especialidades ni servicios.
    legible = " ".join(_etiqueta_legible(etiqueta) for etiqueta in dominio.split("."))
    if _tiene_datos_de_salud(usuario, _PALABRAS_DE_SALUD_EN_EMAIL) \
            or _tiene_datos_de_salud(legible, _PALABRAS_DE_SALUD_EN_DOMINIO):
        raise DatoInvalido("En el email va solo la dirección de la persona: no escribas el motivo de la consulta ni "
                           "datos de salud, que no se guardan.")
    return f"{usuario}@{dominio.lower()}"


def enmascarar_email(email: str | None) -> str | None:
    """«ana.perez@ejemplo.com» → «a***@ejemplo.com»."""
    if not email:
        return None
    usuario, dominio = email.rsplit("@", 1)
    return f"{usuario[:1]}***@{dominio}"
