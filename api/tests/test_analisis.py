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
