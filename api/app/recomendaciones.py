"""Resumen para el dueño: quién aparece en su lugar, qué fuentes usa la IA y tres cosas para mejorar."""

from collections import Counter

from .analisis import dominio, es_el_mismo, tipo_de_fuente

# tipo de fuente -> (acción corta para el WhatsApp, explicación para el informe)
ACCIONES = {
    "Ficha de Google": ("completar la ficha de Google",
                        "Completar la ficha de Google: categoría, horarios, fotos, descripción y respuestas a las "
                        "reseñas. Es la fuente que más usa la IA para recomendar lugares cercanos."),
    "Tripadvisor": ("sumar reseñas en Tripadvisor",
                    "Pedir reseñas en Tripadvisor a los clientes contentos, con un QR en la mesa o en el ticket."),
    "Instagram": ("ordenar la bio de Instagram",
                  "Poner en la bio de Instagram el rubro, la dirección y el horario, escritos igual que en Google."),
    "Facebook": ("actualizar Facebook", "Actualizar la página de Facebook con los mismos datos que la ficha de Google."),
    "Guías y medios": ("aparecer en guías y medios locales",
                       "Escribirles a las guías y los medios locales que cita la IA para aparecer en sus notas."),
    "Booking": ("completar el perfil de Booking",
                "Completar el perfil en Booking con fotos, servicios y respuestas a las reseñas."),
    "Apps de delivery": ("revisar las apps de delivery",
                         "Revisar el perfil en las apps de delivery: nombre, categoría y fotos iguales a Google."),
    "Colegio de Abogados": ("revisar tus datos en el Colegio de Abogados",
                            "Revisar tus datos en el Colegio de Abogados: dirección, teléfono y especialidades "
                            "iguales a los de Google. La IA lo usa como fuente."),
    "Colegio de Escribanos": ("revisar tus datos en el Colegio de Escribanos",
                              "Revisar tus datos en el Colegio de Escribanos: dirección y teléfono iguales a los de "
                              "Google. La IA lo usa como fuente."),
    "Consejo de Ciencias Económicas": ("revisar tus datos en el Consejo de Ciencias Económicas",
                                       "Revisar tus datos en el Consejo Profesional de Ciencias Económicas: dirección "
                                       "y teléfono iguales a los de Google. La IA lo usa como fuente."),
    "Portales inmobiliarios": ("completar tu perfil en los portales inmobiliarios",
                               "Completar el perfil de la inmobiliaria en los portales que cita la IA: nombre, "
                               "dirección y teléfono iguales a Google."),
    "Directorios": ("revisar los directorios que cita la IA",
                    "Revisar los directorios que cita la IA y dejar nombre, dirección y teléfono iguales a Google."),
    "Web del local": ("sumar preguntas frecuentes a la web",
                      "Sumar a la web una página de preguntas frecuentes con dirección, horario y especialidades."),
}
ACCION_DATOS = ("unificar los datos en todos lados",
                "Unificar nombre, dirección, teléfono y horario en Google, Instagram y la web: hoy la IA da datos "
                "equivocados.")
ACCION_WEB = ("tener una página con tus datos",
              "Tener una web simple, o al menos una página, con dirección, horario, especialidades y preguntas "
              "frecuentes.")
# Ejemplos de lo que buscan los clientes de cada rubro, para el pedido de reseñas.
EJEMPLOS_RESENAS = {
    "gastronomia": "«sin TACC» o «para ir en pareja»",
    "odontologia": "«implantes» o «atención a chicos»",
    "estetica": "«depilación láser» o «limpieza facial»",
    "ropa": "«talles grandes» o «buena atención»",
    "alojamiento": "«cerca de la playa» o «con desayuno»",
    "abogados": "«despido» o «sucesión»",
    "suplementos": "«productos originales» o «buen asesoramiento»",
    "accesorios": "«collares» o «pulseras personalizadas»",
    "opticas": "«lentes multifocales» o «anteojos para chicos»",
    "florerias": "«ramos» o «envío a domicilio»",
    "petshops": "«alimento para perros» o «peluquería canina»",
    "librerias": "«útiles escolares» o «libros infantiles»",
    "peluquerias": "«corte» o «color»",
    "unas": "«semipermanente» o «uñas esculpidas»",
    "gimnasios": "«funcional» o «buenos profesores»",
    "veterinarias": "«gatos» o «atención a domicilio»",
    "escribanias": "«escritura» o «certificación de firmas»",
    "contadores": "«monotributo» o «sueldos»",
    "inmobiliarias": "«alquiler» o «tasación»",
    "talleres": "«frenos» o «service»",
    # En salud no se pide que la reseña cuente por qué fue la persona: solo cómo la atendieron.
    "psicologia": "«buena atención» o «puntualidad»",
    "kinesiologia": "«buena atención» o «turnos en horario»",
}


def accion_resenas(rubro: str | None) -> tuple[str, str]:
    ejemplos = EJEMPLOS_RESENAS.get(rubro or "", EJEMPLOS_RESENAS["gastronomia"])
    return ("pedir reseñas recientes en Google",
            f"Pedir reseñas recientes en Google que nombren lo que buscan los clientes (por ejemplo, {ejemplos}).")


def competidores(local: str, respuestas: list[dict], maximo: int = 5, zona: str = "") -> list[dict]:
    """Negocios que aparecen en las respuestas base en lugar del local, ordenados por cantidad de respuestas."""
    conteo: Counter[str] = Counter()
    nombres: dict[str, str] = {}
    for r in respuestas:
        if r["tipo"] != "base":
            continue
        vistos: set[str] = set()
        for nombre in r.get("negocios", []):
            clave = nombre.lower()
            if es_el_mismo(local, nombre, zona) or clave in vistos:
                continue
            vistos.add(clave)
            conteo[clave] += 1
            nombres.setdefault(clave, nombre)
    return [{"nombre": nombres[c], "veces": n} for c, n in conteo.most_common(maximo)]


def fuentes(local: str, respuestas: list[dict], maximo: int = 6) -> list[dict]:
    """Dominios que cita la IA, contados una vez por respuesta."""
    conteo: Counter[str] = Counter()
    for r in respuestas:
        for dom in {dominio(f) for f in r.get("fuentes", [])}:
            if dom:
                conteo[dom] += 1
    return [{"dominio": d, "tipo": tipo_de_fuente(d, local), "veces": n} for d, n in conteo.most_common(maximo)]


def acciones(fuentes_citadas: list[dict], datos: str | None, apariciones: int,
             rubro: str | None = None) -> list[dict]:
    candidatas: list[tuple[str, str]] = []
    if datos in ("un_error", "varios_errores"):
        candidatas.append(ACCION_DATOS)
    if apariciones == 0 or datos == "no_lo_conoce":
        candidatas.append(ACCIONES["Ficha de Google"])
    for f in fuentes_citadas:
        if f["tipo"] in ACCIONES:
            candidatas.append(ACCIONES[f["tipo"]])
    if not any(f["tipo"] == "Web del local" for f in fuentes_citadas):
        candidatas.append(ACCION_WEB)
    candidatas.append(accion_resenas(rubro))
    unicas = list(dict.fromkeys(candidatas))[:3]
    return [{"corto": corto, "detalle": detalle} for corto, detalle in unicas]


def mensaje_whatsapp(local: str, apariciones: int, respuestas: int, competidores_: list[dict],
                     acciones_: list[dict], firma: str) -> str:
    rivales = [c["nombre"] for c in competidores_[:2]]
    en_tu_lugar = " y ".join(rivales) if rivales else "otros locales de la zona"
    pasos = "; ".join(f"{i}) {a['corto']}" for i, a in enumerate(acciones_, start=1))
    return (
        f"Hola, te paso el diagnóstico de {local}. En resumen: aparecés en {apariciones} de {respuestas} "
        f"respuestas. En tu lugar aparecen {en_tu_lugar}. Lo que más te sumaría: {pasos}. "
        f"¿Lo vemos 15 minutos esta semana?\n\n{firma}"
    )
