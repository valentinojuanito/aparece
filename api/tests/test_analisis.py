from app.analisis import buscar_local, dominio, es_el_mismo, extraer_heuristico, juzgar_datos_simple, tipo_de_fuente

RESPUESTA = """Estas son algunas opciones en el centro de La Plata:

1. **Bodegón Don Ramón**: cocina casera y porciones abundantes.
2. **Pizzería La Esquina** (calle 12): clásica.
3. Café del Bosque – ideal para merendar.
- **Verde Bistró**: opciones veganas.

**Consejo:** reservá los fines de semana.
"""


def test_extrae_en_orden():
    assert extraer_heuristico(RESPUESTA) == [
        "Bodegón Don Ramón", "Pizzería La Esquina", "Café del Bosque", "Verde Bistró",
    ]


def test_mismo_local_con_y_sin_rubro():
    assert es_el_mismo("La Esquina", "Pizzería La Esquina")
    assert es_el_mismo("pizzeria la esquina", "Pizzería La Esquina")
    assert es_el_mismo("Café del Bosque", "Cafe del Bosque")
    assert not es_el_mismo("Café del Bosque", "Posada del Bosque Encantado")
    assert not es_el_mismo("Bar", "Bar Diagonal")


def test_una_letra_de_diferencia_puede_ser_otro_negocio():
    # Dos nombres que existen no son uno mal escrito: decir «aparecés» por el otro es el peor error.
    otros = [
        ("Estética Marina", "Estética Mariana"), ("Estudio Jurídico García", "Estudio Jurídico Gracia"),
        ("Dr. Esteban Marín", "Dr. Esteban Martín"), ("Consultorio Dental Silva", "Consultorio Dental Silvia"),
        ("Parrilla Don Pardo", "Parrilla Don Prado"), ("Café Salas", "Café Salsa"), ("Posada Oliva", "Posada Olivia"),
        ("Bruna Indumentaria", "Bruma Indumentaria"), ("Castor Suplementos", "Castro Suplementos"),
        ("Consultorio Acosta", "Consultorio Costa"), ("Odontología Serra", "Odontología Sierra"),
        ("Estudio Romero", "Estudio Romeo"), ("Lic. Analía Ríos", "Lic. Amalia Ríos"),
        # Con una «a» o una «o» más al final es otro nombre: de varón y de mujer, o dos apellidos.
        ("Peluquería Adrián", "Peluquería Adriana"), ("Odontología Daniel Paz", "Odontología Daniela Paz"),
        ("Estudio Julián Rey", "Estudio Julia Rey"), ("Estudio Ferrer", "Estudio Ferrero"),
        ("Dr. Martín Vera", "Martina Vera"),
        # Un número con las cifras cambiadas es otro número.
        ("Estudio 54321", "Estudio 54312"),
        # El mismo nombre en otro rubro.
        ("Odontología Lumen", "Óptica Lumen"), ("Estética Renacer", "Gimnasio Renacer"),
    ]
    for uno, otro in otros:
        assert not es_el_mismo(uno, otro), f"{uno} / {otro}"
        assert not es_el_mismo(otro, uno), f"{otro} / {uno}"


def test_un_error_de_tipeo_sigue_siendo_el_mismo():
    mismos = [
        ("Estética Margarita Zambrano", "Estetica Margarita Zanbrano"), ("Estudio Jurídico Cortés", "Estudio Cortez"),
        ("Pizzería Belvedere", "Pizzeria Belvdere"), ("Dra. Mirta Ibarra", "Dra. Mirtha Ibarra"),
        ("Cabañas Aguaribay", "Cabañas Aguaribai"), ("Suplementos Kratos", "Suplementos Kraots"),
        ("Dr. Navarro", "Dr. Navaro"), ("Estética Helena", "Estética Elena"), ("Café Rossini", "Café Rosini"),
    ]
    for uno, otro in mismos:
        assert es_el_mismo(uno, otro), f"{uno} / {otro}"
        assert es_el_mismo(otro, uno), f"{otro} / {uno}"


def test_buscar_local():
    negocios = extraer_heuristico(RESPUESTA)
    assert buscar_local("La Esquina", negocios, RESPUESTA) == (True, 2)
    assert buscar_local("Sushi Kaze", negocios, RESPUESTA) == (False, None)
    texto = RESPUESTA + "\nTambién te puede gustar Cantina Rossi."
    assert buscar_local("Cantina Rossi", negocios, texto) == (True, None)


def test_fuentes():
    assert dominio({"url": "https://www.google.com/maps/place/x", "titulo": ""}) == "google.com/maps"
    assert dominio({"url": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc",
                    "titulo": "tripadvisor.com.ar"}) == "tripadvisor.com.ar"
    assert tipo_de_fuente("google.com/maps") == "Ficha de Google"
    assert tipo_de_fuente("tripadvisor.com.ar") == "Tripadvisor"
    assert tipo_de_fuente("labodegadonramon.com.ar", "Bodegón Don Ramón") == "Web del local"


def test_juzgar_datos_simple():
    texto = ["Don Ramón está en calle 12 nº 1234. Abre de 12 a 16."]
    assert juzgar_datos_simple("Don Ramón", "calle 12 nº 1234", "de 12 a 16", texto)[0] == "correctos"
    assert juzgar_datos_simple("Don Ramón", "calle 7 nº 50", "de 12 a 16", texto)[0] == "un_error"
    assert juzgar_datos_simple("Don Ramón", None, None, texto)[0] is None
    assert juzgar_datos_simple("Don Ramón", "x", "y", ["No encontré información confiable."])[0] == "no_lo_conoce"


def test_resenas_segun_el_rubro():
    from app.recomendaciones import acciones

    estudio = acciones([], "correctos", 3, "abogados")
    assert any("sucesión" in a["detalle"] for a in estudio)
    assert not any("TACC" in a["detalle"] for a in estudio)
    resto = acciones([], "correctos", 3, "gastronomia")
    assert any("TACC" in a["detalle"] for a in resto)


def test_fuentes_de_estudios_juridicos():
    from app.analisis import tipo_de_fuente

    assert tipo_de_fuente("calp.org.ar") == "Colegio de Abogados"
    assert tipo_de_fuente("cpacf.org.ar") == "Colegio de Abogados"


def test_datos_sin_contradicciones():
    # Una IA no sabe nada y otra da bien los datos: los datos son correctos, no «no lo conoce».
    respuestas = ["No encontré información confiable sobre ese estudio.", "Está en 12 nro. 1234 y abre de 9:00 a 18:00."]
    assert juzgar_datos_simple("Estudio Díaz", "calle 12 nº 1234", "de 09 a 18", respuestas)[0] == "correctos"
    # Ninguna da datos, pero la IA lo nombra en recomendaciones: el detalle no dice que no lo conoce.
    veredicto, detalle = juzgar_datos_simple("Estudio Díaz", "calle 12 nº 1234", None, ["No tengo información."], 4)
    assert veredicto == "no_lo_conoce" and "Lo nombra en 4 recomendaciones" in detalle
    assert juzgar_datos_simple("Estudio Díaz", "calle 7 nº 50", "de 9 a 18", respuestas)[0] == "un_error"


def test_nombres_genericos_de_salud_y_estetica():
    # Ni el rubro ni la zona distinguen: otro consultorio de la misma zona no es el local.
    assert not es_el_mismo("Odontología City Bell", "Clínica Dental City Bell", zona="City Bell")
    assert not es_el_mismo("Consultorio Odontológico Caballito", "Centro Odontológico Caballito", zona="Caballito")
    assert not es_el_mismo("Estética Palermo", "Spa Palermo", zona="Palermo")
    assert not es_el_mismo("Belgrano Studio Dental", "Consultorio Odontológico en Belgrano", zona="Belgrano")
    assert not es_el_mismo("Myos Consultorios Odontológicos", "Consultorio odontológico")
    # El mismo local, nombrado de otra forma.
    assert es_el_mismo("Estética Palermo", "Estetica Palermo", zona="Palermo")
    assert es_el_mismo("Odontología Sofía Leban", "Dra. Sofía Leban", zona="Gonnet")
    assert es_el_mismo("Odontología Sofía Leban", "Clínica Odontológica Sofía Leban")
    assert es_el_mismo("Medea Medicina Estética", "Medea")
    assert es_el_mismo("Pizzería La Esquna", "Pizzería La Esquina"), "un error de tipeo sigue siendo el mismo local"
    negocios = ["Centro Odontológico Caballito", "Armonident"]
    assert buscar_local("Consultorio Odontológico Caballito", negocios, "", zona="Caballito") == (False, None)
    assert tipo_de_fuente("doctoralia.com.ar") == "Directorios"


def test_una_palabra_del_rubro_no_alcanza_para_ser_el_mismo_local():
    """Visto en una corrida real: otra tienda que compartía «Fitness» con el local se contó como si fuera el local."""
    local, zona = "Fitness Lumen Protein", "City Bell"
    assert not es_el_mismo(local, "Suplementos Fitness City Bell", zona)
    assert not es_el_mismo(local, "Fitness Store", zona)
    assert not es_el_mismo(local, "Fitnes Store", zona), "mal escrita sigue siendo la palabra del rubro"
    assert not es_el_mismo(local, "Protein Fitness", zona), "dos del rubro salteadas tampoco"
    # Pasa en todos los rubros, no solo en suplementos.
    assert not es_el_mismo("Gym Roble Nutrition", "Nutrition Store")
    assert not es_el_mismo("Nails Studio Alba", "Nails Bar")
    assert not es_el_mismo("Implantes Dentales Roble", "Centro de Implantes Gonnet", "Gonnet")
    assert not es_el_mismo("Tilo Indumentaria", "Indumentaria Belgrano", "Belgrano")
    assert not es_el_mismo("Estudio Legal Ríos", "Estudio Legal")
    assert not es_el_mismo("Estética Laser", "Centro Laser")

    # Lo que tiene que seguir siendo el mismo local.
    assert es_el_mismo(local, "Fitness Lumen", zona)
    assert es_el_mismo(local, "Lumen", zona)
    assert es_el_mismo(local, "Tienda Fitness Lumen Protein", zona)
    assert es_el_mismo("Sport Nutrition Center", "Sport Nutrition"), "dos palabras seguidas del nombre sí alcanzan"
    assert es_el_mismo("Sport Nutrition", "Sport Nutrition City Bell", zona)
    assert es_el_mismo("Punto Fit", "Suplementos Punto Fit")
    assert es_el_mismo("Nails", "Nails Recoleta", "Recoleta"), "si la palabra del rubro es todo el nombre, vale"
    assert es_el_mismo("Sport Nutrition", "Nutrition Sport"), "las mismas palabras en otro orden"
    # Ante la duda, no: la respuesta le suma una palabra al nombre cargado.
    assert not es_el_mismo("Fitness Lumen", "Fitness Lumen Protein", zona)


def test_el_nombre_todo_junto_es_el_mismo_local():
    assert es_el_mismo("Fitness Lumen Protein", "FitnessLumen", "City Bell")
    assert es_el_mismo("Fitness Lumen Protein", "@fitnesslumen", "City Bell")
    assert es_el_mismo("Fitness Lumen Protein", "FitnessLumenProtein")
    assert es_el_mismo("La Tostadora del Mar", "LaTostadoraDelMar")
    assert es_el_mismo("Bar Tilo", "BarTilo")
    assert es_el_mismo("Casablanca", "Casa Blanca"), "también al revés: el local cargado todo junto"
    assert not es_el_mismo("Fitness Lumen Protein", "FitnessStore")
    assert not es_el_mismo("Fitness Lumen Protein", "LumenStudioPilates")
    assert not es_el_mismo("La Casa de Juan", "Lacasa"), "todo junto no vuelve suficiente a un nombre corto"
    assert not es_el_mismo("Estética Casa Nova", "Dra. Casanova"), "con un título adelante es un apellido"
