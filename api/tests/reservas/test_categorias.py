"""La categoría de cada servicio y la tabla de sinónimos del buscador entre negocios (categorias.py)."""

import pytest
from sqlalchemy import create_engine, inspect, text

from app import db
from app.db import sesion
from app.reservas import alta, categorias
from app.reservas.categorias import Pedido, interpretar
from app.reservas.modelos import Servicio

from . import ayudas as A


def test_la_lista_de_categorias_es_fija_y_usa_las_palabras_del_rubro():
    assert list(categorias.CATEGORIAS) == ["odontologia", "estetica", "kinesiologia", "nutricion", "peluqueria",
                                           "barberia", "veterinaria", "otro"]


@pytest.mark.parametrize("guardada, rubro, esperada", [
    ("", "odontologia", "odontologia"),  # sin categoría propia: la del rubro de su negocio
    ("estetica", "odontologia", "estetica"),  # la suya gana
    ("", "gastronomia", "otro"),  # un rubro que no está en la lista
    ("inventada", "peluqueria", "peluqueria"),  # una que ya no está en la lista no se publica
    (None, None, "otro"),
])
def test_la_categoria_de_un_servicio(guardada, rubro, esperada):
    assert categorias.del_servicio(guardada, rubro) == esperada


@pytest.mark.parametrize("que, categoria, clave", [
    ("limpieza dental", "odontologia", "limpieza-dental"),
    ("Quiero una LIMPIEZA DE DIENTES", "odontologia", "limpieza-dental"),
    ("limpieza facial", "estetica", "limpieza-facial"),
    ("blanqueamiento", "odontologia", "blanqueamiento"),
    ("depilación láser", "estetica", "depilacion-laser"),
    ("depilación", "estetica", "depilacion"),
    ("corte de pelo", "peluqueria", "corte-de-pelo"),
])
def test_los_sinonimos_llevan_a_un_servicio_conocido_y_a_su_categoria(que, categoria, clave):
    pedido = interpretar(que)
    assert (pedido.categoria, pedido.conocido.clave) == (categoria, clave)


def test_limpieza_dental_no_trae_una_limpieza_facial():
    dental, facial = interpretar("limpieza dental"), interpretar("limpieza facial")
    assert dental.le_sirve("Limpieza") and dental.le_sirve("Profilaxis y pulido")
    assert dental.categoria == "odontologia" and facial.categoria == "estetica"
    assert facial.le_sirve("Limpieza facial profunda") and not facial.le_sirve("Perfilado de cejas")


def test_sin_sinonimo_se_busca_por_las_palabras_del_nombre_y_la_categoria_que_nombre_el_texto():
    pedido = interpretar("un turno con el dentista para unas carillas")
    assert (pedido.categoria, pedido.conocido, pedido.palabras) == ("odontologia", None, ("carillas",))
    assert pedido.le_sirve("Carillas de porcelana") and not pedido.le_sirve("Consulta")
    suelto = interpretar("limpieza")  # sola, no dice de qué: en cualquier categoría
    assert suelto.categoria is None and suelto.le_sirve("Limpieza facial") and suelto.le_sirve("Limpieza")
    assert interpretar("dentista").palabras == ()  # solo la categoría: sirve cualquier servicio de esa categoría


def test_unias_con_enie_no_es_el_articulo_unas():
    assert interpretar("uñas").palabras == ("unas",) and interpretar("uñas").le_sirve("Uñas esculpidas")
    assert interpretar("UÑAS francesas").palabras == ("unas", "francesas")
    assert interpretar("UÑAS semipermanentes").conocido.clave == "manos"  # desde puente-precision es una manera conocida
    assert interpretar("un\u0303as").palabras == ("unas",)  # la eñe escrita en dos partes
    assert interpretar("uñas esculpidas").conocido.clave == "manos"  # la manera conocida sigue valiendo
    # Sin eñe es el artículo, y no se busca en el nombre. «mañana» tampoco: no dice qué servicio es.
    assert interpretar("quiero unas extensiones").palabras == ("extensiones",)
    assert interpretar("unas mechas").conocido.clave == "color"
    assert interpretar("turno mañana para unas carillas").palabras == ("carillas",)


def test_un_servicio_conocido_puede_ofrecerse_en_mas_de_una_categoria():
    corte = interpretar("corte de pelo")
    assert (corte.categoria, corte.tambien) == ("peluqueria", ("barberia",))
    assert interpretar("barba").tambien == ("peluqueria",) and interpretar("limpieza dental").tambien == ()
    # Con la categoría pedida a mano, solo esa, si es una de las del renglón.
    en_barberia = interpretar("corte de pelo", "barberia")
    assert (en_barberia.categoria, en_barberia.tambien, en_barberia.conocido.clave) == ("barberia", (), "corte-de-pelo")
    assert en_barberia.le_sirve("Corte")
    # Si no es de las del renglón, se busca por las palabras del nombre, como cualquier texto.
    en_otra = interpretar("corte de pelo", "veterinaria")
    assert (en_otra.categoria, en_otra.conocido, en_otra.palabras) == ("veterinaria", None, ("corte", "pelo"))
    for conocido in categorias.SERVICIOS_CONOCIDOS:
        assert conocido.categoria not in conocido.tambien and set(conocido.tambien) <= set(categorias.CATEGORIAS)


def test_nutricion_capilar_es_de_peluqueria_y_no_de_nutricionistas():
    capilar = interpretar("nutrición capilar")
    assert (capilar.categoria, capilar.conocido.clave) == ("peluqueria", "tratamiento-capilar")
    assert capilar.le_sirve("Nutrición capilar") and capilar.le_sirve("Baño de crema")
    assert not capilar.le_sirve("Asesoría de nutrición")  # la de una estética no es un tratamiento capilar
    assert interpretar("baño nutritivo").categoria is None  # «nutri…» solo ya no nombra la categoría
    assert interpretar("turno con la nutricionista").categoria == "nutricion"
    # «la nutri», como dice la gente, sigue siendo la nutricionista (la palabra entera, no el comienzo de otra).
    for texto in ("turno con la nutri", "nutris", "una nutrisionista"):
        assert (interpretar(texto).categoria, interpretar(texto).palabras) == ("nutricion", ()), texto
    assert categorias.de_la_lista("nutri") == "nutricion"
    # Un tratamiento capilar también lo hacen estéticas y barberías.
    assert interpretar("tratamiento capilar").tambien == ("estetica", "barberia")
    assert interpretar("consulta nutricional").conocido.clave == "consulta-nutricional"
    assert categorias.de_la_lista("nutricionista") == "nutricion" and categorias.de_la_lista("Nutrición") == "nutricion"


def test_demo_no_es_una_palabra_del_servicio():
    pedido = interpretar("limpieza dental demo")
    assert pedido.demo and pedido.conocido.clave == "limpieza-dental"
    assert not interpretar("limpieza dental").demo
    assert not interpretar("demostración de maquillaje").demo  # «demo» adentro de otra palabra no cuenta


def test_la_categoria_pedida_a_mano_gana_y_entiende_como_la_nombra_la_gente():
    assert categorias.de_la_lista("Odontología") == "odontologia"
    assert categorias.de_la_lista("dentista") == "odontologia"
    assert categorias.de_la_lista("ferretería") is None
    pedido = interpretar("limpieza", "estetica")
    assert pedido.categoria == "estetica" and pedido.palabras == ("limpieza",)


def test_el_negocio_no_puede_tocar_los_sinonimos_ni_sumar_categorias(base):
    """Lo único que carga el negocio es una categoría de la lista para cada servicio."""
    with pytest.raises(ValueError, match="no es una categoría de la lista"):
        alta.ServicioDelAlta(nombre="Limpieza", duracion_minutos=30, precio=None, sena=0, categoria="los-mejores")
    assert alta.ServicioDelAlta(nombre="Limpieza", duracion_minutos=30, precio=None, sena=0).categoria is None
    assert not any("sinonimo" in campo or "palabras" in campo for campo in alta.ServicioDelAlta.model_fields)


def test_una_base_de_antes_recibe_la_columna_y_sus_servicios_siguen_con_la_del_rubro(tmp_path):
    """create_all no agrega columnas a una tabla que ya existe: la suma db._migrar, y correrla de nuevo no cambia nada."""
    motor = create_engine(f"sqlite:///{tmp_path / 'vieja.db'}")
    db.Base.metadata.create_all(motor)
    with motor.begin() as con:
        con.execute(text("ALTER TABLE res_servicios DROP COLUMN categoria"))
        con.execute(text("INSERT INTO res_negocios (id, nombre, rubro, zona, grilla_minutos, activo, demo, prueba, "
                         "direccion_publica, mostrador_desde, mostrador_hasta, mostrador_dias, matricula_verificada, "
                         "coberturas, fuente_agenda, creado) VALUES ('n1', 'Uno', 'estetica', 'CABA', 30, 1, 0, 0, 1, "
                         "540, 1140, '01234', 0, '', 'propia', '2026-12-01 00:00:00')"))
        con.execute(text("INSERT INTO res_servicios (id, negocio_id, nombre, duracion_minutos, buffer_minutos, sena, "
                         "activo, orden, creado) VALUES ('s1', 'n1', 'Limpieza facial', 60, 0, 0, 1, 0, "
                         "'2026-12-01 00:00:00')"))
    db._migrar_reservas(motor)
    db._migrar_reservas(motor)
    assert "categoria" in {c["name"] for c in inspect(motor).get_columns("res_servicios")}
    with motor.connect() as con:
        assert con.execute(text("SELECT categoria FROM res_servicios WHERE id = 's1'")).scalar() == ""
    motor.dispose()


def test_el_alta_guarda_la_categoria_de_cada_servicio(base):
    with sesion() as s:
        neg = A.negocio(s, "Estética Uno", rubro="estetica")
        A.servicio(s, neg, "Limpieza facial")
        A.servicio(s, neg, "Corte", categoria="peluqueria")
        s.commit()
        guardados = {sv.nombre: categorias.del_servicio(sv.categoria, neg.rubro)
                     for sv in s.query(Servicio).filter_by(negocio_id=neg.id)}
    assert guardados == {"Limpieza facial": "estetica", "Corte": "peluqueria"}


# --- Lo que encontró la revisión (`/code-review` alto, PR 38) ---

def test_un_pedido_para_una_mascota_no_trae_servicios_para_personas():
    for que, clave in (("peluquería para mi perro", "peluqueria-canina"), ("corte para el caniche", "peluqueria-canina"),
                       ("consulta para mi perro", "consulta-veterinaria"), ("vacuna para el gato", "vacunacion")):
        pedido = interpretar(que)
        assert (pedido.categoria, pedido.conocido.clave, pedido.tambien) == ("veterinaria", clave, ()), que
    # Sin un servicio que se reconozca: veterinarias, con lo que quede para comparar con el nombre.
    assert interpretar("turno para mi gata") == Pedido(categoria="veterinaria")
    assert interpretar("ecografía para mi perra") == Pedido(categoria="veterinaria", palabras=("ecografia",))
    # Con otra categoría pedida a mano, manda el campo.
    assert interpretar("corte para mi perro", "peluqueria").conocido.clave == "corte-de-pelo"
    # Y sin mascota, todo sigue igual.
    assert interpretar("peluquería").categoria == "peluqueria" and interpretar("corte de pelo").conocido.clave == "corte-de-pelo"


def test_una_palabra_sola_no_le_saca_el_pedido_a_otro_servicio():
    assert interpretar("quiero cortarme la barba").conocido.clave == "barba"
    assert interpretar("cortarme el pelo").conocido.clave == "corte-de-pelo"
    assert interpretar("lifting de cejas").conocido.clave == "cejas"
    assert interpretar("lifting de pestañas").conocido.clave == "pestanas"
    # «lifting» solo no dice de qué: se busca por el nombre, en todos los rubros.
    assert interpretar("lifting") == Pedido(palabras=("lifting",))
    assert not interpretar("lifting de pestañas").le_sirve("Lifting de cejas")


def test_implante_y_extraccion_son_de_dentista_solo_si_el_texto_lo_dice():
    for que in ("implante dental", "un implante con el dentista", "extracción de muela", "extracción dental"):
        assert interpretar(que).categoria == "odontologia" and interpretar(que).conocido is not None, que
    assert interpretar("implante", "odontologia").conocido.clave == "implantes"
    # Sin nombrar el rubro se busca por las palabras, en todos: un «Implante dental» aparece igual por su nombre.
    assert interpretar("implante capilar") == Pedido(palabras=("implante", "capilar"))
    assert interpretar("extracción de puntos negros") == Pedido(palabras=("extraccion", "puntos", "negros"))
    assert interpretar("un implante") == Pedido(palabras=("implante",)) and interpretar("un implante").le_sirve("Implante dental")


@pytest.mark.parametrize("que, justo, parecido", [
    ("limpieza facial", ("Limpieza facial profunda", "Limpieza de cutis", "Limpieza", "Limpieza profunda"),
     ("Limpieza de cejas", "Relleno facial", "Masaje facial")),
    ("depilación láser", ("Depilación láser", "Depilación definitiva", "Láser axilas", "Láser", "Láser cuerpo entero", "Láser espalda"), ("Borrado de tatuajes con láser",)),
    ("nutrición capilar", ("Tratamiento capilar", "Baño de crema"), ("Implante capilar",)),
    ("manicura", ("Uñas esculpidas", "Belleza de manos", "Kapping", "Semi manos", "Manos 45 min", "Esmaltado de manos y pies", "Uñas y cejas", "Manos express"),
     ("Masaje de manos", "Semipermanente pies", "Esmaltado de pies", "Uñas de los pies", "Maquillaje semipermanente")),
    ("hacerme las manos", ("Belleza de manos", "Manicura"), ("Masaje de manos", "Depilación de manos")),
    ("hacerme los pies", ("Pedicura", "Belleza de pies", "Pies completos"), ("Reflexología de pies",)),
    ("láser", ("Depilación láser", "Láser axilas", "Borrado de tatuajes con láser"), ()),
    ("depilación láser, tengo tatuajes", ("Depilación láser", "Láser axilas"), ("Láser para várices",)),
    ("uñas semipermanentes de pies", ("Esmaltado de pies", "Uñas de los pies", "Pedicura con esmaltado semipermanente"), ("Maquillaje semipermanente",)), ("hacerme las uñas y pestañas", ("Uñas esculpidas",), ()),
    ("limpieza de cutis", ("Limpieza 60 min", "Facial 60'", "Limpieza x3 sesiones", "Higiene de cutis", "Limpieza premium", "Limpieza de piel", "Limpieza con punta de diamante", "Facial hombre", "Facial profundo", "Limpieza profunda con masaje de manos", "Limpieza premium con masaje capilar", "Limpieza hombre", "Limpieza con extracción", "Limpieza y mascarilla"), ("Limpieza de cejas 60 min",)),
    ("esmaltado semipermanente y cejas", ("Esmaltado semipermanente", "Kapping", "Semipermanente pies"), ("Masaje de manos",)),
    ("limpieza facial para hombre", ("Limpieza facial hombre",), ("Depilación facial hombre",)), ("manicura para mujer", ("Kapping",), ("Maquillaje semipermanente mujer",)),
    ("depilación láser espalda", ("Láser espalda",), ("Borrado de tatuajes láser espalda",)), ("depilación láser de rostro", ("Láser rostro",), ("Láser para manchas en el rostro",)),
    ("limpieza facial profunda", ("Limpieza profunda",), ("Limpieza de cejas profunda", "Limpieza profunda de espalda")),
    ("manicura", ("Manos y pies", "Belleza de manos y pies"), ("Masaje de manos y pies", "Reflexología de manos y pies", "Depilación de manos y pies")),
    ("pedicura", ("Manos y pies", "Spa de manos y pies"), ("Masaje de manos y pies",)),
    ("depilación láser facial", ("Láser facial", "Depilación láser facial", "Láser CO2 facial para manchas"), ("Rejuvenecimiento facial láser",)),
    ("depilación láser manos", ("Láser manos",), ("Láser manchas en manos",)), ("depilación láser ingle", ("Láser ingle",), ("Láser várices ingle",)),
    ("depilación láser y manchas", ("Láser para manchas", "Láser axilas"), ("Láser para tatuajes",)),
    ("depilación láser", ("Láser axilas",), ("Eliminación definitiva de tatuajes", "Borrado de tatuajes con láser")),
    ("láser espalda", ("Láser espalda", "Borrado de tatuajes láser espalda"), ()),
    ("hacerme las manos y los pies", ("Manos y pies", "Belleza de manos con masaje"), ("Masaje de manos y pies",)),
    ("una limpieza facial re buena", ("Limpieza facial",), ("Relleno facial",)),
    ("manicura y masajes", ("Masaje de manos", "Manicura"), ("Reflexología de manos y pies",)),
    ("limpieza facial y masajes", ("Masaje facial", "Limpieza facial"), ("Limpieza de cejas",)),
    ("limpieza facial y de espalda", ("Limpieza de espalda", "Limpieza facial"), ("Limpieza de cejas",)),
    ("depilación láser hombre", ("Láser hombre",), ("Láser tatuajes hombre",)),
    ("kapping y pies", ("Kapping", "Esmaltado semipermanente"), ()),
    ("hacerme las unas y pestanas", ("Kapping", "Uñas esculpidas"), ()),
    ("manicura", ("Esmaltado semipermanente y perfilado de cejas",), ("Esmaltado de pies", "Maquillaje semipermanente de cejas y labios")),
    ("láser para manchas y cicatrices", ("Láser para manchas", "Láser para borrar tatuajes"), ()), ("borrar tatuajes con láser", ("Borrado de tatuaje con láser", "Láser para várices"), ()),
    ("láser para tatuajes", ("Láser para borrar tatuajes",), ()), ("limpieza facial con espátula", ("Limpieza facial",), ()),
    ("pedicura", ("Pedicuría", "Belleza de pies", "Semipermanente pies", "Esmaltado de pies", "Manos y pies", "Manicura y pies", "Kapping y pies", "Pies hombre", "Esmalte pies"), ("Masaje de pies",)),
    ("manicura", ("Manos en gel", "Arreglo de manos", "Manos y pies con masaje", "Pack manos + pies", "Manos y pies promo", "Parafina en manos"), ()),
    ("hacerme los pies", ("Arreglo de pies", "Pies en gel", "Podología: pies"), ("Masaje de pies",)),
    ("depilación láser", ("Láser para axilas (sin manchas)", "Láser y manchas", "Láser sin dolor para tatuajes"), ()),
    ("limpieza facial", ("Hidratación facial", "Tratamiento facial", "Limpieza con relleno", "Dermapen facial"), ("Botox facial", "Lifting facial")),
    ("manicura", ("Kapping (masaje de regalo)", "Semipermanente - masaje incluido", "Uñas gel (no pies)"), ("Masaje (manos)", "Reflexología - manos")),
    ("pedicura", ("Pies (masaje incluido)", "Pedicura spa masaje incluido"), ("Masaje spa de pies",)), ("manicura", ("Manicura spa masaje", "Uñas esculpidas masaje de regalo"), ()),
    ("tratamiento capilar", ("Tratamiento capilar post implante",), ("Implante capilar",)), ("depilación láser", ("Láser definitiva sin manchas ni cicatrices", "Láser axilas sin dolor ni manchas", "Láser sin manchas, cicatrices o estrías"), ()),
    ("limpieza facial", ("Facial antiage - masaje incluido", "Limpieza: con masaje"), ()),
    ("tratamiento capilar", ("Mesoterapia capilar post trasplante", "PRP capilar post-implante", "Lavado capilar después de un injerto"), ("Implante capilar", "Trasplante capilar")),
    ("limpieza facial", ("Radiofrecuencia y masaje facial", "Peeling y masaje facial", "Dermapen y botox facial", "Masaje y peeling facial", "Perfilado y limpieza de cejas"), ("Masaje facial", "Botox y masaje facial")),
    ("pedicura", ("Exfoliación y masaje de pies", "Spa de pies masaje", "Spa de pies masaje y exfoliación"), ("Masaje de pies y piernas",)),
    ("limpieza facial", ("Limpieza profunda (no incluye espalda)", "Limpieza no incluye cejas", "Peeling facial no incluye masaje", "Limpieza, cejas"), ("Limpieza de espalda", "Limpieza de cejas y pestañas")),
    ("depilación láser", ("Láser axilas no incluye manchas", "Láser axilas no trata manchas", "Láser axilas no se realiza sobre tatuajes", "Láser apto manchas"), ("Láser de manchas", "Láser manchas y cicatrices")),
    ("manicura", ("Spa de manos masaje e hidratación", "Spa manos masaje"), ("Masaje en las manos",)),
    ("limpieza facial", ("Masaje y facial", "Depilación + facial", "Masaje de espalda y facial"), ("Masaje facial y craneal",)),
    ("pedicura", ("Masaje y pies",), ("Masaje de espalda y pies",)), ("manicura", ("Masaje + manos",), ("Masaje de manos y pies",)),
    *((que, ("Uñas esculpidas", "Kapping", "Esmaltado de pies"), ("Maquillaje semipermanente", "Semipermanente cejas"))
      for que in ("hacerme las uñas", "hacerme las unas", "unas semipermanentes", "unas esculpidas", "unas de gel", "arreglarme las unas")),
    ("limpieza facial", ("✨ Facial masaje", "- Facial masaje", "* Facial masaje", "1. Facial masaje"), ("✨ Masaje facial", "1. Limpieza de cejas")),
    ("manicura", ("💅 Manos masaje",), ("💅 Masaje de manos",)), ("pedicura", ("2) Pies masaje",), ("• Masaje de pies",)),
    ("limpieza de cara y cuerpo", ("Limpieza corporal", "Limpieza facial"), ("Limpieza de cejas",)),
    ("limpieza facial y uñas", ("Limpieza de uñas",), ()), ("depilación láser, tengo un tattoo", ("Láser tatuajes",), ("Láser manchas",)),
    ("nutrición capilar", ("Cuidado capilar pre implante", "PRP capilar para implante", "PRP capilar post-implante"), ("Implante capilar", "Injerto capilar")),
    ("limpieza facial", ("Limpieza (masaje)", "Limpieza (cejas incluidas)", "Limpieza (con cejas)"), ("Limpieza (cejas)", "Limpieza - Espalda", "Limpieza profunda: espalda")),
    ("depilación láser", ("Láser axilas (manchas)",), ("Láser (tatuajes)", "Láser: manchas")),
    ("manicura", ("Semipermanente (manos y pies)",), ("Esmaltado (pies)", "Semipermanente (cejas)")),
    ("limpieza facial", ("Facial masaje incluido", "Limpieza profunda cejas de regalo", "Limpieza profunda masaje de manos gratis"), ("Masaje facial", "Limpieza de cejas")),
    ("depilación láser", ("Láser axilas excepto manchas", "Láser axilas no se aplica en tatuajes", "Láser piernas (no se hace sobre tatuajes)"), ("Láser tatuajes",)),
    ("limpieza facial", ("Facial masaje y mascarilla", "Facial premium masaje y máscara", "Facial masaje"), ("Masaje facial y craneal", "Depilación facial")),
    ("pedicura", ("Pies masaje incluido", "Pies masaje y exfoliación", "Masaje, pies", "Masaje con pedicura", "Masaje con pies en gel"), ("Masaje de pies",)), ("manicura", ("Manos masaje incluido",), ("Masaje de manos",)),
    ("depilación láser", ("Láser rostro (apto acné)", "Láser bozo - no apto manchas", "Láser piernas (no deja manchas)"), ("Borrado de tatuajes (láser)", "Eliminación de manchas - láser")),
    ("manicura y ceja", ("Semipermanente cejas",), ()), ("manicura y pie", ("Esmaltado de pies",), ()), ("limpieza facial y de ceja", ("Limpieza de cejas",), ()),
    ("semipermanente", ("Semipermanente pies", "Maquillaje semipermanente"), ()), ("uñas esculpidas", ("Uñas de los pies",), ("Masaje de manos",)),
    ("nutrición capilar", ("Botox capilar", "Shock capilar"), ("Trasplante capilar",)),
    ("pestañas", ("Lifting de pestañas", "Extensiones de pestañas"), ()),
    ("limpieza dental", ("Limpieza", "Profilaxis y pulido"), ()), ("corte de pelo", ("Corte", "Corte y barba"), ()),
])
def test_que_es_lo_pedido_y_que_solo_se_parece(que, justo, parecido):
    pedido = interpretar(que)
    assert all(pedido.le_sirve(nombre) for nombre in (*justo, *parecido))
    assert [n for n in justo if pedido.es_un_parecido(n)] == [] and [n for n in parecido if not pedido.es_un_parecido(n)] == []
