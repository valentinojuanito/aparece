"""Los datos del cliente final: teléfono argentino, nombre sin datos de salud, email y canal de origen."""

import pytest

from app.reservas.clientes import (
    CANALES, canal_de_cliente_mcp, enmascarar_email, enmascarar_telefono, normalizar_telefono, validar_email,
    validar_nombre,
)
from app.reservas import clientes
from app.reservas.disponibilidad import DatoInvalido

# --- Teléfono (C) ---


@pytest.mark.parametrize("escrito", [
    "11 1234-5678",
    "011 15 1234-5678",
    "11-15-1234-5678",
    "(011) 15 1234 5678",
    "+54 9 11 1234 5678",
    "+54 11 1234 5678",
    "+54 (011) 15-1234-5678",
    "5491112345678",
    "541112345678",
    "0054 9 11 1234 5678",
    "1112345678",
    "  +5491112345678  ",
    "1.1.1234.5678",
])
def test_todas_las_formas_de_un_celular_de_caba_quedan_iguales(escrito):
    assert normalizar_telefono(escrito) == "+5491112345678"


@pytest.mark.parametrize("escrito, normalizado", [
    ("0351 15 512-3456", "+5493515123456"),  # Córdoba: característica de 3 cifras
    ("351 512 3456", "+5493515123456"),
    ("+54 9 351 512-3456", "+5493515123456"),
    ("0221 15 456 7890", "+5492214567890"),  # La Plata
    ("2214567890", "+5492214567890"),
    ("011 4567-8901", "+5491145678901"),  # escrito como fijo: también va con 9 (así llega por WhatsApp)
])
def test_otras_caracteristicas(escrito, normalizado):
    assert normalizar_telefono(escrito) == normalizado


@pytest.mark.parametrize("escrito, dice", [
    ("+598 99 123 456", "Argentina"),  # Uruguay
    ("+1 415 555 2671", "Argentina"),  # Estados Unidos
    ("15 1234-5678", "característica"),  # sin característica
    ("1234-5678", "característica"),
    ("0800 333 1234", "característica"),  # un 0800 no es un celular
    ("11 1234 567", "característica"),  # le falta un número
    ("+54 9 11 1234 5678 9", "característica"),  # le sobra uno
    ("11 1234-5678 int 22", "solo números"),
    ("llamame al 11 1234 5678", "solo números"),
    ("", "teléfono"),
    ("   ", "teléfono"),
    ("1" * 41, "largo"),
])
def test_telefonos_que_no_valen_dicen_por_que(escrito, dice):
    with pytest.raises(DatoInvalido) as error:
        normalizar_telefono(escrito)
    assert dice in str(error.value)


@pytest.mark.parametrize("valor", [None, 1155550000, ["11 1234 5678"]])
def test_un_telefono_que_no_es_texto_no_vale(valor):
    with pytest.raises(DatoInvalido):
        normalizar_telefono(valor)


def test_el_telefono_se_muestra_con_los_ultimos_4_digitos():
    assert enmascarar_telefono("+5491112345678") == "+549******5678"
    assert enmascarar_telefono("+5493515123456") == "+549******3456"


# --- Nombre (regla 3: ni motivo de consulta ni datos de salud) ---


@pytest.mark.parametrize("escrito, queda", [
    ("Ana Pérez", "Ana Pérez"),
    ("  María José   Fernández ", "María José Fernández"),
    ("Juan P.", "Juan P."),
    ("D'Angelo", "D'Angelo"),
    ("O’Neil Smith", "O’Neil Smith"),
    ("Ana-Lía Gómez", "Ana-Lía Gómez"),
    ("Dolores Ramírez", "Dolores Ramírez"),  # «Dolores» es un nombre, no un síntoma
    ("Ana\nPérez", "Ana Pérez"),
    ("Zoë Müller", "Zoë Müller"),
    # Nombres reales que se parecen a palabras de salud: tienen que pasar.
    ("María Dolores Pérez", "María Dolores Pérez"),
    ("Remedios Varo", "Remedios Varo"),
    ("Consuelo", "Consuelo"),
    ("Socorro Díaz", "Socorro Díaz"),
    ("Pilar Luz", "Pilar Luz"),
    ("Salud Gómez", "Salud Gómez"),
    ("Angustias Ruiz", "Angustias Ruiz"),
])
def test_nombres_que_valen(escrito, queda):
    assert validar_nombre(escrito) == queda


@pytest.mark.parametrize("escrito", [
    "Ana Pérez dolor de muela",
    "Juan, me duele una muela",
    "Carla (embarazada)",
    "Pedro urgencia",
    "Luis caries",
    "Marta implante",
    "Sofía - consulta por fiebre",
    "Tratamiento de conducto",
])
def test_un_nombre_con_datos_de_salud_no_vale(escrito):
    with pytest.raises(DatoInvalido) as error:
        validar_nombre(escrito)
    assert "salud" in str(error.value)


@pytest.mark.parametrize("escrito", [
    # Kinesiología.
    "Juan Pérez lumbalgia", "Ana Pérez esguince", "Ana Pérez contractura", "Luis tendinitis", "Marta hernia de disco",
    "Pedro desgarro", "Carla (lesionada)", "Luis lesionado", "Sofía - lesión de rodilla", "Marta ciática",
    "Juan artrosis", "Ana Tortícolis",
    # Estética y piel.
    "Ana Pérez psoriasis", "Carla celulitis", "Marta várices", "Sofía dermatitis", "Luis hongos", "Carla estrías",
    # Las formas en adjetivo de palabras que ya estaban (hipertensión, infección, fractura) y otros estados.
    "Ana Pérez hipertensa", "Juan hipertenso", "María infectada", "Luis infectado", "Ana Pérez fracturada",
    "Pedro fracturado", "Pedro asmático", "Marta celíaca", "Juan dolorido",
])
def test_un_nombre_con_un_cuadro_de_kinesiologia_o_de_estetica_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="salud"):
        validar_nombre(escrito)


@pytest.mark.parametrize("nombre", [
    "Hernán Hernández", "Celia Rosas", "Rosa Celis", "Lucía Garro", "Marta Contreras", "Juan Heredia",
    "Ana Herrera", "Luis Varela", "Carla Lombardi", "Pedro Esquivel", "Sofía Infante", "Bruno Vitale",
    "Julia Estrada", "Mario Alonso", "León Lezcano", "Asma Haddad", "Franco Fracchia", "Lucas Tello",
])
def test_los_apellidos_que_se_parecen_a_los_cuadros_nuevos_siguen_valiendo(nombre):
    """Se compara la palabra entera: «Garro» no es «desgarro» ni «Hernán» es «hernia». «Asma» es un nombre y por eso
    no está en la lista («asmático» sí)."""
    assert validar_nombre(nombre) == nombre
    usuario = ".".join(nombre.lower().translate(str.maketrans("áéíóú", "aeiou")).split())
    assert validar_email(f"{usuario}@ejemplo.com.ar") == f"{usuario}@ejemplo.com.ar"


@pytest.mark.parametrize("escrito", ["A", "", "   ", "Ana 2", "Ana_Pérez", "Ana <b>", "ana@mail.com", "@@@",
                                     "x" * 81, "Ana: llega tarde"])
def test_nombres_que_no_valen(escrito):
    with pytest.raises(DatoInvalido):
        validar_nombre(escrito)


@pytest.mark.parametrize("escrito", [
    "\u3164\u3164",  # rellenos coreanos: para Unicode son letras (Lo) y no se ven
    "\u115f\u1160",
    "\uffa0\uffa0",
    "Ana\u3164Pérez",
    "Ana\u034f Pérez",  # unidor de grafemas (Mn)
    "Ana" + "".join(chr(0xE0100 + byte) for byte in b"dolor de muela"),  # selectores de variación: un byte cada uno
    "Ana\ufe00\ufe0e Pérez",
    "Ana\ufe0f Pérez",  # el selector de emoji: en un nombre no hay emojis
], ids=["relleno_hangul", "rellenos_jamo", "relleno_hangul_angosto", "relleno_en_el_medio", "unidor_de_grafemas",
        "selectores_de_variacion", "selectores_de_variacion_cortos", "selector_de_emoji"])
def test_un_nombre_con_letras_que_no_se_ven_no_vale(escrito):
    """Para Unicode son letras o marcas, pero no se ven: el nombre quedaría vacío al mostrarlo, o con texto escondido
    guardado en la base."""
    with pytest.raises(DatoInvalido, match="solo puede tener letras"):
        validar_nombre(escrito)


# Ronda 3 de la revisión del día 5: la lista de palabras sola no alcanza. «Nombre Apellido - motivo» pasaba con
# cualquier cuadro que no estuviera en la lista. Ahora hay tres frenos: la forma (un guion, un apóstrofo o un punto
# van pegados a una letra), el largo (hasta 6 palabras, sin contar «de», «del», «la», «los», «y»…) y la lista, que
# suma lo dental más común y algunas palabras que solo aparecen en una frase («tiene», «necesita»).
@pytest.mark.parametrize("escrito", [
    "Ana Pérez - control", "Ana Pérez -control", "Ana Pérez- control", "- Ana Pérez", "Ana Pérez -",
    "Ana Pérez ' control", "Ana . Pérez", ". Ana", "Ana -- Pérez", "Ana Pérez-",
])
def test_un_nombre_con_un_guion_un_apostrofo_o_un_punto_suelto_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="pegados a una letra"):
        validar_nombre(escrito)


@pytest.mark.parametrize("escrito", [
    "Ana Pérez gingivitis", "Ana Pérez bruxismo", "Ana Pérez periodontitis", "Ana Pérez pulpitis",
    "Ana Pérez halitosis", "Ana Pérez toma anticoagulantes", "Ana Pérez paciente oncológica", "Ana Pérez seropositiva",
    "Ana Pérez quimioterapia", "Ana Pérez marcapasos", "Ana Pérez tiene gripe", "Ana Pérez covid positivo",
    "Ana Pérez migraña", "Ana Pérez ansiedad", "Ana Pérez ataques de pánico", "Ana Pérez trastorno bipolar",
    "Ana Pérez está amamantando", "Ana Pérez gestante", "Ana Pérez rodilla derecha", "Ana Pérez le sale sangre",
    "Ana Pérez necesita control", "Ana Pérez sufre de la espalda", "Ana Pérez dolorDeCadera",
])
def test_un_nombre_con_un_motivo_que_antes_no_estaba_en_la_lista_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="datos de salud"):
        validar_nombre(escrito)


@pytest.mark.parametrize("escrito", [
    "Ana Pérez se le salió un arreglo y le molesta",
    "Juan Pablo Gómez viene por un control anual",
    "Ana María Pérez García por la mañana temprano",
])
def test_un_nombre_que_es_una_frase_larga_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="hasta 6 palabras"):
        validar_nombre(escrito)


@pytest.mark.parametrize("nombre", [
    "María de los Ángeles Fernández de la Vega",
    "María del Carmen de los Santos Fernández de la Vega",
    "Juan Carlos José María Pérez García",
    "Ana Pérez-García", "Jean-Pierre O'Connor", "Ma. José Pérez", "J. P. Gómez", "J.P. Gómez", "Ana Lía D'Angelo",
    "Ludwig van Beethoven", "Hans von der Heide", "Pedro Da Silva Dos Santos", "María Paz y Figueroa",
    "Rodrigo Espada", "Gripo Lalo", "Mario Pacientino", "Tomás Sufrategui",
])
def test_los_nombres_largos_y_compuestos_de_verdad_siguen_valiendo(nombre):
    assert validar_nombre(nombre) == nombre


@pytest.mark.parametrize("email", ["ana+gingivitis@gmail.com", "ana.bruxismo@gmail.com", "anaperez@tengo-gripe.com",
                                   "ana.oncologica@gmail.com", "covid.ana@ejemplo.com"])
def test_un_email_con_un_motivo_que_antes_no_estaba_en_la_lista_no_vale(email):
    with pytest.raises(DatoInvalido):
        validar_email(email)


@pytest.mark.parametrize("email", ["ana@centro-oncologico.com.ar", "turnos@oncologia-laplata.com.ar",
                                   "ana@radioterapia.com.ar"])
def test_los_dominios_de_centros_oncologicos_siguen_valiendo(email):
    assert validar_email(email) == email


# Día 5, ronda 4: los agentes escriben en el idioma de la charla (turistas, pacientes de Brasil), y un motivo se puede
# disfrazar con letras que se ven igual (anchas, negritas de símbolos, cirílicas o con marcas encima).
@pytest.mark.parametrize("escrito", [
    "John Smith toothache", "Mary Jones pregnant", "John Smith tooth pain", "Mary Jones broken tooth",
    "John Smith fever", "Mary Jones migraine", "John Smith allergic", "Mary Jones swollen gums",
    "Ana Silva dor de dente", "Ana Silva grávida", "Ana Silva inflamação", "Ana Silva gengiva inchada",
    "Ana Silva febre", "João Souza cirurgia", "João Souza doente",
])
def test_un_nombre_con_un_motivo_en_ingles_o_portugues_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="datos de salud"):
        validar_nombre(escrito)


@pytest.mark.parametrize("email", ["john.toothache@gmail.com", "mary+pregnant@ejemplo.com", "ana.gravida@gmail.com",
                                   "john@fever-clinic.com"])
def test_un_email_con_un_motivo_en_ingles_o_portugues_no_vale(email):
    with pytest.raises(DatoInvalido):
        validar_email(email)


@pytest.mark.parametrize("nombre", [
    "John Smith", "Mary Jones", "Arthur Dent", "Sophie Payne", "Gray Bell", "Ana Silva", "João Gonçalves",
    "Maria das Dores Silva", "Dor Cohen", "Ana Siso", "Erwin Sick",
])
def test_los_nombres_en_ingles_y_portugues_siguen_valiendo(nombre):
    assert validar_nombre(nombre) == nombre


@pytest.mark.parametrize("email", ["turnos@dentist-palermo.com", "ana@implant-center.com.ar",
                                   "turnos@cirurgia-plastica.com.br", "ana@emergency-dental.com"])
def test_los_dominios_de_clinicas_en_ingles_o_portugues_siguen_valiendo(email):
    assert validar_email(email) == email


@pytest.mark.parametrize("escrito", [
    "Ana \uff44\uff4f\uff4c\uff4f\uff52",                                # letras anchas: «ｄｏｌｏｒ»
    "Ana P\u00e9rez \uff44\uff4f\uff4c\uff4f\uff52 \uff4d\uff55\uff45\uff4c\uff41",
    "Ana \U0001d41d\U0001d428\U0001d425\U0001d428\U0001d42b \U0001d426\U0001d42e\U0001d41e\U0001d425\U0001d41a",
    "Juan \U0001d627\U0001d62a\U0001d626\U0001d623\U0001d633\U0001d626",  # cursiva de símbolos: «fiebre»
    "Ana d\u20ddo\u20ddl\u20ddo\u20ddr\u20dd",                       # marcas envolventes entre las letras
])
def test_un_motivo_escrito_con_letras_de_formato_especial_no_vale(escrito):
    with pytest.raises(DatoInvalido):
        validar_nombre(escrito)


@pytest.mark.parametrize("escrito", [
    "Ana Pérez d\u043elor mu\u0435la",  # «о» y «е» cirílicas: se lee «dolor muela»
    "Ana P\u0435rez",                    # una «е» cirílica en el apellido
    "\u0391na Pérez",                    # una «Α» griega al principio
])
def test_una_palabra_con_letras_de_dos_alfabetos_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="alfabeto"):
        validar_nombre(escrito)


# Día 5, ronda 5: letras latinas que NFKD no cambia (versalitas, ı sin punto, ɑ) y alfabetos parecidos al latín.
@pytest.mark.parametrize("escrito", [
    "Ana \u1d07\u1d0d\u0299\u1d00\u0280\u1d00\u1d22\u1d00\u1d05\u1d00",  # ᴇᴍʙᴀʀᴀᴢᴀᴅᴀ: «embarazada»
    "Ana \u1d05\u1d0f\u029f\u1d0f\u0280",                                # ᴅᴏʟᴏʀ: «dolor»
    "Ana Pérez \u0131nfecc\u0131on",                                       # ı sin punto: «infeccion»
    "Ana \u0251bsceso",                                                     # ɑ latina: «absceso»
])
def test_un_motivo_escrito_con_letras_latinas_parecidas_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="datos de salud"):
        validar_nombre(escrito)


@pytest.mark.parametrize("escrito", ["Ana \u13a0olor", "Ana P\u0565rez", "Ana \u2c9eérez"])  # cherokee, armenio, copto
def test_una_palabra_con_letras_de_otro_alfabeto_parecido_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="alfabeto"):
        validar_nombre(escrito)


# Un guion, un apóstrofo o un punto dentro de una palabra no la esconde: también se lee unida.
@pytest.mark.parametrize("escrito", ["Ana Pérez em-barazada", "Ana Pérez inf.eccion", "Ana Pérez do'lor de mu'ela",
                                     "Ana Pérez Do-lor-De-Mue-la", "Ana Pérez fie-bre"])
def test_un_motivo_partido_por_un_signo_no_vale(escrito):
    with pytest.raises(DatoInvalido, match="datos de salud"):
        validar_nombre(escrito)


@pytest.mark.parametrize("email", ["ana.em.barazada@gmail.com", "ana.do-lor@gmail.com", "ana@fie-bre.com"])
def test_un_motivo_partido_por_un_signo_en_el_email_no_vale(email):
    with pytest.raises(DatoInvalido):
        validar_email(email)


@pytest.mark.parametrize("nombre", ["Yıldız Aydın", "Ana Pérez-García", "Jean-Pierre O'Connor", "Ma. José Pérez",
                                    "J.P. Gómez", "Ana Lía D'Angelo", "Mary-Kate Olsen", "Hayk Petrosyan"])
def test_los_nombres_con_signos_o_letras_de_otros_idiomas_siguen_valiendo(nombre):
    assert validar_nombre(nombre) == nombre


@pytest.mark.parametrize("email", ["juan.pablo@gmail.com", "ana.do@ejemplo.com", "mar.tin@gmail.com",
                                   "turnos@ortodoncia-palermo.com.ar"])
def test_los_emails_con_puntos_y_guiones_siguen_valiendo(email):
    assert validar_email(email) == email


@pytest.mark.parametrize("nombre", ["Иван Петров", "Νίκος Παπαδόπουλος", "Ana Иванова", "Zoë Müller", "Ñandú Pérez",
                                    "Łukasz Wałęsa", "Seo-yeon Kim"])
def test_los_nombres_en_otro_alfabeto_o_con_letras_especiales_siguen_valiendo(nombre):
    assert validar_nombre(nombre) == nombre


@pytest.mark.parametrize("valor", [None, 123, ["Ana"]])
def test_un_nombre_que_no_es_texto_no_vale(valor):
    with pytest.raises(DatoInvalido):
        validar_nombre(valor)


# --- Email (opcional) ---


@pytest.mark.parametrize("escrito, queda", [
    (None, None),
    ("", None),
    ("   ", None),
    ("ana@ejemplo.com", "ana@ejemplo.com"),
    ("  Ana.Perez+turnos@Ejemplo.COM.ar ", "Ana.Perez+turnos@ejemplo.com.ar"),
])
def test_emails_que_valen(escrito, queda):
    assert validar_email(escrito) == queda


@pytest.mark.parametrize("escrito", ["ana", "ana@", "@ejemplo.com", "ana@ejemplo", "ana @ejemplo.com",
                                     "ana@ejemplo.com <x>", "a" * 190 + "@ejemplo.com", 42])
def test_emails_que_no_valen(escrito):
    with pytest.raises(DatoInvalido):
        validar_email(escrito)


def test_un_email_con_datos_de_salud_no_vale():
    with pytest.raises(DatoInvalido, match="salud"):
        validar_email("dolor.de.muela@gmail.com")
    assert validar_email("consuelo.dolores@gmail.com") == "consuelo.dolores@gmail.com"


@pytest.mark.parametrize("email", [
    "juan.lumbalgia@ejemplo.com.ar", "ana_esguince@ejemplo.com.ar", "anaHipertensa@ejemplo.com.ar",
    "ana@contractura.com.ar", "ana@mi-psoriasis.com.ar", "ana@ejemplo.lesionada",
])
def test_un_email_con_un_cuadro_de_kinesiologia_o_de_estetica_no_vale(email):
    with pytest.raises(DatoInvalido, match="salud"):
        validar_email(email)


@pytest.mark.parametrize("email", [
    "ana@dolor-de-muela.urgencia", "ana@fiebre.com.ar", "ana@mi.embarazo.net",
    "ana@gmail.embarazada", "ana@hotmail.com.caries", "ana@ejemplo.dolor",  # también en la terminación
    "ana@" + "infección".encode("idna").decode() + ".com",  # y en punycode (xn--…), que es el texto con tildes
    "ana@" + "dolor-de-muela".upper() + ".COM",
    # las enfermedades y los estados también (no son nombres de clínicas)
    "ana@soy-diabetica.com.ar", "ana@vih-positivo.com.ar", "ana@cancer-de-mama.com", "ana@alergica.net",
    "ana@hipertension.com", "ana@internada.com", "juan@diabetes.org.ar",
    "ana@DolorDeMuela.com",  # y en camelCase
])
def test_el_dominio_del_email_tampoco_lleva_datos_de_salud(email):
    """El dominio es texto libre también: un agente podría dejar ahí el motivo de la consulta."""
    with pytest.raises(DatoInvalido, match="no escribas el motivo de la consulta"):
        validar_email(email)


def test_los_dominios_comunes_y_los_de_clinicas_valen():
    """En el dominio no se buscan las especialidades y los servicios (ortodoncia, implantes, urgencia, consulta): son
    justo los nombres de los dominios de clínicas. Los síntomas y las enfermedades sí."""
    for email in ("ana@clinicadental.com.ar", "ana@hospitalitaliano.org.ar", "ana@consultorios.com", "ana@salud.gob.ar",
                  "dra.lopez@ortodoncia-palermo.com.ar", "recepcion@centro-de-implantes.com.ar",
                  "ana@urgencia-dental.com.ar", "info@consulta-veterinaria.com", "turnos@cirugia-plastica.com.ar",
                  "info@diagnostico-por-imagenes.com.ar",
                  "ana@" + "extracción".encode("idna").decode() + ".com.ar", "ana@xn--no-es-punycode-valido.com"):
        assert validar_email(email) == email
    assert validar_email("ana@OrtodonciaPalermo.com") == "ana@ortodonciapalermo.com"  # el dominio queda en minúscula


def test_las_palabras_de_salud_pegadas_en_camelcase_tambien_cuentan():
    with pytest.raises(DatoInvalido, match="salud"):
        validar_email("anaDolorDeMuela@gmail.com")
    with pytest.raises(DatoInvalido, match="salud"):
        validar_nombre("Ana DolorDeMuela")
    assert validar_nombre("Ana McDonald") == "Ana McDonald"


@pytest.mark.parametrize("escrito", [
    "Juan DOlor de MUela",  # la tecla de mayúsculas una letra de más
    "Ana FIebre", "Ana EMbarazada", "Ana Perez INfeccion",
    "Ana INFECCIóN",  # todo en mayúscula menos la letra con tilde
    "ANA PEREZ OPERACIóN", "Ana SíNTOMAS", "ANA PEREZ CIRUGíA", "Juan lumbalgiA", "aNA fIEBRE",
])
def test_un_nombre_con_palabras_de_salud_en_mayusculas_mezcladas_no_vale(escrito):
    """El corte de camelCase parte «DOlor» en «D» y «olor»: la palabra se mira también entera."""
    with pytest.raises(DatoInvalido, match="salud"):
        validar_nombre(escrito)


@pytest.mark.parametrize("email", [
    "ana.INFECCIoN@gmail.com", "ana.FIebre@gmail.com", "ana@FIebre.com",
    "ana@XN--INFECCIN-13A.com",  # «infección» en punycode, en mayúscula: se pasa a minúscula y se lee «infección»
    "ana@xn--INFECCIN-13a.com",
])
def test_un_email_con_palabras_de_salud_en_mayusculas_mezcladas_no_vale(email):
    with pytest.raises(DatoInvalido, match="salud"):
        validar_email(email)


@pytest.mark.parametrize("etiqueta", ["xn--infeccin-13a", "XN--INFECCIN-13A", "xn--INFECCIN-13a", "Xn--InFeCcIn-13A"])
def test_el_punycode_se_lee_igual_en_mayuscula_y_en_todas_las_versiones_de_python(etiqueta):
    """Python 3.11 y 3.12 no decodifican «XN--…» (lo devuelven tal cual) y 3.13 sí: pasando a minúscula antes,
    todas leen lo mismo."""
    assert clientes._etiqueta_legible(etiqueta) == "infección"


@pytest.mark.parametrize("nombre", [
    "Ana McDonald", "Ana MacDolores", "DOLORES RAMÍREZ", "María DOlores Pérez", "ANA GARRO", "Lucía GArro",
    "Ana DeLuca", "HERNÁN HERNÁNDEZ", "AsMa Haddad", "Juan DiTella",
])
def test_los_nombres_con_mayusculas_raras_que_no_llevan_nada_de_salud_siguen_valiendo(nombre):
    assert validar_nombre(nombre) == nombre


@pytest.mark.parametrize("email", [
    "consulta@estudio.com.ar", "Consulta@estudio.com.ar", "motivo@ejemplo.com", "consulta.motivo@ejemplo.com",
    "info@motivo-digital.com.ar",
])
def test_una_casilla_de_consultas_vale_como_email(email):
    """«consulta» y «motivo» no son datos de salud por sí solas y son casillas comunes: en el email no se buscan, ni
    en la parte del usuario ni en el dominio. En el nombre sí («Sofía - consulta por fiebre»)."""
    assert validar_email(email) == email


@pytest.mark.parametrize("email", ["consulta.por.fiebre@ejemplo.com", "motivo-caries@ejemplo.com",
                                   "consulta@dolor-de-muela.com", "ana.muela@ejemplo.com"])
def test_una_casilla_de_consultas_con_un_dato_de_salud_sigue_sin_valer(email):
    with pytest.raises(DatoInvalido, match="salud"):
        validar_email(email)


@pytest.mark.parametrize("nombre", ["Sofía consulta", "Motivo Pérez", "Laura Muela", "Jesús Muelas", "Pedro Diente"])
def test_en_el_nombre_esas_palabras_se_siguen_buscando(nombre):
    """«muela», «muelas» y «diente» también son apellidos, pero en el nombre pesa más la regla 3: quien se llama así
    reserva con la inicial del apellido (está en «Límites conocidos» de decisiones.md)."""
    with pytest.raises(DatoInvalido, match="salud"):
        validar_nombre(nombre)


def test_el_email_se_muestra_enmascarado():
    assert enmascarar_email("ana.perez@ejemplo.com") == "a***@ejemplo.com"
    assert enmascarar_email(None) is None


# --- Canal de origen (B) ---


def test_la_lista_de_canales_es_la_del_pedido():
    assert CANALES == ("claude", "chatgpt", "gemini", "web", "whatsapp", "otro")


@pytest.mark.parametrize("nombre, canal", [
    ("claude-ai", "claude"),
    ("Claude Desktop", "claude"),
    ("claude-code", "claude"),
    ("Anthropic/ClaudeAI", "claude"),
    ("Anthropic/Toolbox", "claude"),
    ("local-agent-mode-reservas (via mcp-remote 0.16.5)", "claude"),
    ("openai-mcp", "chatgpt"),
    ("openai", "chatgpt"),
    ("codex-mcp-client", "chatgpt"),
    ("ChatGPT", "chatgpt"),
    ("gemini-cli-mcp-client", "gemini"),
    ("Gemini", "gemini"),
    ("mcp-inspector", "otro"),
    ("mcp", "otro"),  # el nombre por defecto del SDK de Python
    ("Google", "otro"),  # como nombre no dice nada: «Google» solo cuenta como User-Agent
    ("cursor-vscode", "otro"),
    ("", "otro"),
    (None, "otro"),
    (42, "otro"),
    ("whatsapp", "otro"),  # por MCP no entra WhatsApp ni la web: esos canales los pone el código
    ("web", "otro"),
])
def test_el_nombre_del_cliente_mcp_se_lleva_a_la_lista(nombre, canal):
    assert canal_de_cliente_mcp(nombre) == canal


@pytest.mark.parametrize("nombre, agente, canal", [
    (None, "Claude-User", "claude"),  # claude.ai por el protocolo anterior: el pedido no trae el nombre
    (None, "claude-code/2.1.345 (cli)", "claude"),
    (None, "openai-mcp/1.0.0", "chatgpt"),
    (None, "openai-mcp/1.0.0 (Codex)", "chatgpt"),
    (None, "Google", "gemini"),  # la app de Gemini
    (None, "Googlebot/2.1", "otro"),
    (None, "node", "otro"),
    (None, "python-httpx/0.28.1", "otro"),
    (None, None, "otro"),
    ("mcp", "Claude-User", "claude"),  # un nombre que no dice nada deja paso al User-Agent
    ("claude-ai", "openai-mcp/1.0.0", "claude"),  # si el nombre dice algo, manda el nombre
    ("mcp-inspector", "node", "otro"),
])
def test_si_el_nombre_no_alcanza_se_mira_el_user_agent(nombre, agente, canal):
    assert canal_de_cliente_mcp(nombre, agente) == canal
