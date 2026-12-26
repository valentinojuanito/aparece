"""Plan Gestión: checklist mensual por cliente y textos listos para copiar, armados a partir del diagnóstico."""

import json

import anthropic

from .config import Config

# Tareas de cada mes, agrupadas por área. La clave se guarda en la base: no cambiarla una vez en uso.
CHECKLIST = [
    {"clave": "ficha_datos", "area": "Ficha de Google", "texto": "Revisar categoría, horario, teléfono y dirección"},
    {"clave": "ficha_fotos", "area": "Ficha de Google", "texto": "Subir 3 fotos nuevas"},
    {"clave": "ficha_novedad", "area": "Ficha de Google", "texto": "Publicar una novedad en la ficha"},
    {"clave": "resenas_responder", "area": "Reseñas", "texto": "Responder todas las reseñas nuevas"},
    {"clave": "resenas_pedir", "area": "Reseñas", "texto": "Pedir reseñas a clientes reales del mes (link o QR)"},
    {"clave": "web_datos", "area": "Web y preguntas frecuentes",
     "texto": "Dirección, horario y especialidades iguales a la ficha"},
    {"clave": "web_faq", "area": "Web y preguntas frecuentes", "texto": "Publicar o actualizar las 5 preguntas frecuentes"},
    {"clave": "directorios_revisar", "area": "Directorios locales",
     "texto": "Revisar los directorios y guías que cita la IA"},
    {"clave": "directorios_corregir", "area": "Directorios locales", "texto": "Corregir los datos que estén mal o falten"},
]
CLAVES = {t["clave"] for t in CHECKLIST}

# Hasta USD 0,03 por generación con Claude Sonnet (unos 2.500 tokens de entrada y 2.000 de salida).
COSTO_MAXIMO_USD = 0.03

ESQUEMA = {
    "type": "object",
    "properties": {
        "descripcion": {"type": "string"},
        "faqs": {"type": "array", "items": {
            "type": "object",
            "properties": {"pregunta": {"type": "string"}, "respuesta": {"type": "string"}},
            "required": ["pregunta", "respuesta"], "additionalProperties": False}},
        "resenas": {"type": "array", "items": {
            "type": "object",
            "properties": {"caso": {"type": "string"}, "texto": {"type": "string"}},
            "required": ["caso", "texto"], "additionalProperties": False}},
    },
    "required": ["descripcion", "faqs", "resenas"],
    "additionalProperties": False,
}


def _contexto(local: dict, resumen: dict, consultas: list[str]) -> str:
    competidores = ", ".join(c["nombre"] for c in resumen.get("competidores", [])[:3]) or "sin datos"
    fuentes = ", ".join(sorted({f["tipo"] for f in resumen.get("fuentes", [])})) or "sin datos"
    return (
        f"Negocio: {local['nombre']}. Rubro: {local['rubro_nombre']}. Zona: {local['zona']}.\n"
        f"Dirección: {local.get('direccion') or 'no informada'}. Horario: {local.get('horario') or 'no informado'}.\n"
        f"Lo que preguntan los clientes a la IA: {'; '.join(consultas[:10])}.\n"
        f"Quién aparece en su lugar: {competidores}. Fuentes que cita la IA: {fuentes}."
    )


def _pedido(local: dict, resumen: dict, consultas: list[str]) -> str:
    """El pedido que se le hace a la IA, con los cuidados del rubro si los tiene."""
    return (
        f"{_contexto(local, resumen, consultas)}\n\n"
        "Escribí, en castellano rioplatense y con voseo, textos listos para copiar y pegar:\n"
        "1. «descripcion»: descripción para la ficha de Google Maps, de hasta 700 caracteres. Que diga qué es, qué "
        "ofrece y dónde está, con las palabras que usan los clientes en sus preguntas. Sin links, sin precios, sin "
        "promociones y sin superlativos.\n"
        "2. «faqs»: exactamente 5 preguntas frecuentes para la web, con respuestas de 1 a 3 oraciones, basadas en lo "
        "que preguntan los clientes.\n"
        "3. «resenas»: 3 plantillas de respuesta a reseñas de Google: una positiva, una con un comentario mixto y una "
        "negativa. En «caso» poné cuál es. Cortas y cordiales; la negativa invita a seguir la charla por privado. "
        "Nunca menciones datos del cliente ni detalles de lo que contrató.\n\n"
        "No inventes datos: lo que no sepas (especialidades, servicios, años de trayectoria), dejalo como "
        "[completar: qué va]. Usá la dirección y el horario solo si están informados. No prometas resultados ni "
        "plazos de tratamientos."
        + (f" {CUIDADOS[local['rubro']]}" if local.get("rubro") in CUIDADOS else "")
    )


async def generar_con_ia(local: dict, resumen: dict, consultas: list[str], cfg: Config) -> dict:
    pedido = _pedido(local, resumen, consultas)
    cliente = anthropic.AsyncAnthropic(api_key=cfg.anthropic_api_key)
    r = await cliente.messages.create(
        model=cfg.claude_modelo_contenidos,
        max_tokens=3000,
        messages=[{"role": "user", "content": pedido}],
        extra_body={"output_config": {"format": {"type": "json_schema", "schema": ESQUEMA}}},
    )
    datos = json.loads("".join(b.text for b in r.content if b.type == "text"))
    return {"descripcion": datos["descripcion"][:750], "faqs": datos["faqs"][:5], "resenas": datos["resenas"][:3]}


# Cómo se nombra al negocio y qué suele preguntar su cliente, por rubro (para el borrador sin IA).
SINGULAR = {"gastronomia": "un local gastronómico", "odontologia": "un consultorio odontológico",
            "estetica": "un centro de estética", "ropa": "un local de ropa", "alojamiento": "un alojamiento",
            "abogados": "un estudio jurídico", "suplementos": "una tienda de suplementos deportivos",
            "accesorios": "una tienda de accesorios y bijouterie",
            "opticas": "una óptica",
            "florerias": "una florería",
            "petshops": "un petshop",
            "librerias": "una librería",
            "peluquerias": "un salón de peluquería",
            "unas": "un salón de uñas",
            "gimnasios": "un gimnasio",
            "psicologia": "un consultorio de psicología",
            "kinesiologia": "un consultorio de kinesiología",
            "veterinarias": "una veterinaria",
            "escribanias": "una escribanía",
            "contadores": "un estudio contable",
            "inmobiliarias": "una inmobiliaria",
            "talleres": "un taller mecánico"}
PREGUNTAS = {
    "gastronomia": ["¿Hay que reservar?", "¿Tienen opciones sin TACC o vegetarianas?", "¿Hacen delivery o take away?",
                    "¿Qué medios de pago aceptan?"],
    "odontologia": ["¿Atienden con obra social o prepaga?", "¿Cómo saco un turno?", "¿Atienden urgencias?",
                    "¿Atienden a chicos?"],
    "estetica": ["¿Qué tratamientos hacen?", "¿Cómo saco un turno?", "¿Cuántas sesiones hacen falta?",
                 "¿Qué medios de pago aceptan?"],
    "ropa": ["¿Qué talles tienen?", "¿Hacen envíos?", "¿Se pueden hacer cambios?", "¿Qué medios de pago aceptan?"],
    "alojamiento": ["¿El desayuno está incluido?", "¿Aceptan mascotas?", "¿Tienen estacionamiento?",
                    "¿Cómo se reserva?"],
    "abogados": ["¿En qué temas trabajan?", "¿Cómo pido una consulta?", "¿Cuánto cuesta la primera consulta?",
                 "¿Atienden por videollamada?"],
    "suplementos": ["¿Los productos son originales?", "¿Qué marcas trabajan?", "¿Hacen envíos?",
                    "¿Qué medios de pago aceptan?"],
    "accesorios": ["¿De qué materiales son?", "¿Hacen piezas personalizadas?",
                   "¿Hacen envíos?", "¿Se pueden hacer cambios?"],
    "opticas": ["¿Trabajan con obra social o prepaga?", "¿Cuánto tardan unos anteojos con receta?",
                "¿Tienen lentes de contacto?", "¿Hacen arreglos?"],
    "florerias": ["¿Hacen envíos a domicilio?", "¿Con cuánta anticipación hay que pedir?",
                  "¿Arman ramos a pedido?", "¿Trabajan para eventos?"],
    "petshops": ["¿Hacen envíos a domicilio?", "¿Qué marcas de alimento tienen?",
                 "¿Tienen peluquería canina?", "¿Qué medios de pago aceptan?"],
    "librerias": ["¿Qué tipo de libros o de útiles venden?", "¿Se puede encargar un libro?",
                  "¿Hacen fotocopias e impresiones?", "¿Hacen envíos?"],
    "peluquerias": ["¿Cómo saco un turno?", "¿Qué servicios hacen?",
                    "¿Atienden a chicos?", "¿Qué medios de pago aceptan?"],
    "unas": ["¿Cómo saco un turno?", "¿Qué servicios hacen?",
             "¿Cuánto dura cada turno?", "¿Qué medios de pago aceptan?"],
    "gimnasios": ["¿Qué clases tienen?", "¿Hay clase de prueba?",
                  "¿Cómo son los planes?", "¿Hace falta apto médico?"],
    "psicologia": ["¿Atienden con obra social o prepaga?", "¿Cómo pido un turno?",
                   "¿Atienden de manera presencial y online?", "¿A qué edades atienden?"],
    "kinesiologia": ["¿Atienden con obra social o prepaga?", "¿Hace falta una orden médica?",
                     "¿Cómo pido un turno?", "¿Atienden a domicilio?"],
    "veterinarias": ["¿Atienden urgencias?", "¿Hay que sacar turno?",
                     "¿Qué animales atienden?", "¿Van a domicilio?"],
    "escribanias": ["¿Qué trámites hacen?", "¿Cómo pido un turno?",
                    "¿Qué documentos hay que llevar?", "¿Cómo pido un presupuesto?"],
    "contadores": ["¿Trabajan con monotributistas y pymes?", "¿Cómo pido una consulta?",
                   "¿Atienden de manera online?", "¿Cómo son los honorarios?"],
    "inmobiliarias": ["¿En qué zonas trabajan?", "¿Hacen tasaciones?",
                      "¿Administran alquileres?", "¿Qué hace falta para alquilar?"],
    "talleres": ["¿Con qué marcas de autos trabajan?", "¿Hay que sacar turno?",
                 "¿Hacen presupuesto antes de empezar?", "¿Los trabajos tienen garantía?"],
}
# Lo que hay que completar a mano en la descripción, cuando el rubro no es de turnos ni de consultas.
COMPLETAR = {
    "suplementos": ("qué productos y marcas vende, sin prometer resultados físicos ni de salud",
                    "cómo se compra: en el local, por WhatsApp o con envío"),
    "accesorios": ("qué piezas y materiales vende", "cómo se compra: en el local, por WhatsApp o con envío"),
    "opticas": ("qué lentes, anteojos y arreglos hace", "si trabaja con obra social y cómo se hace un pedido"),
    "florerias": ("qué ramos, plantas y arreglos hace", "cómo se encarga y si hay envío"),
    "petshops": ("qué alimentos, accesorios y servicios tiene", "cómo se compra: en el local, por WhatsApp o con envío"),
    "librerias": ("qué libros o útiles vende", "cómo se compra o se encarga"),
    "gimnasios": ("qué clases y equipamiento tiene, sin prometer resultados físicos", "cómo son los planes y cómo se empieza"),
    "inmobiliarias": ("qué operaciones hace y en qué zonas", "cómo se pide una visita o una tasación"),
    "talleres": ("qué trabajos hace y con qué marcas", "cómo se pide un turno o un presupuesto"),
}
# Cuidados propios de un rubro, para el pedido a la IA.
CUIDADOS = {
    "suplementos": "Es una tienda de suplementos deportivos: no prometas resultados físicos ni de salud (bajar de "
                   "peso, ganar músculo, rendir más, curar o prevenir algo), no recomiendes dosis y no digas que un "
                   "producto reemplaza una comida o la consulta con un profesional. Contá qué vende, qué marcas "
                   "trabaja y cómo atiende.",
    "psicologia": "Es un consultorio de psicología: no prometas mejoras, curas ni plazos, no des consejos de salud ni "
                  "diagnósticos, y no pidas ni menciones motivos de consulta. En las respuestas a reseñas no confirmes "
                  "que la persona es paciente.",
    "kinesiologia": "Es un consultorio de kinesiología: no prometas curas, plazos ni que alguien va a dejar de tener "
                    "dolor, no indiques ejercicios ni tratamientos, y no pidas ni menciones motivos de consulta. En las "
                    "respuestas a reseñas no confirmes que la persona es paciente.",
    "veterinarias": "Es una veterinaria: no prometas curas, no indiques remedios ni dosis y no reemplaces la consulta "
                    "con un veterinario.",
    "opticas": "Es una óptica: no des consejos de salud visual ni reemplaces la consulta con un oftalmólogo.",
    "gimnasios": "Es un gimnasio: no prometas resultados físicos ni de salud (bajar de peso, ganar músculo) ni plazos.",
    "escribanias": "Es una escribanía: no des asesoramiento legal ni prometas plazos o costos de un trámite.",
    "contadores": "Es un estudio contable: no des asesoramiento impositivo ni prometas cuánto se va a pagar o ahorrar.",
    "inmobiliarias": "Es una inmobiliaria: no prometas precios, plazos de venta o de alquiler ni rentabilidad.",
}


def generar_borrador(local: dict, resumen: dict, consultas: list[str]) -> dict:
    """Sin clave de Claude: plantillas con los datos del diagnóstico y lugares marcados para completar."""
    nombre, zona, rubro = local["nombre"], local["zona"], local.get("rubro", "")
    direccion = local.get("direccion") or "[completar: dirección]"
    horario = local.get("horario") or "[completar: horario]"
    oferta, contacto = COMPLETAR.get(rubro, ("qué ofrece y en qué se especializa",
                                             "cómo se reserva o se pide una consulta"))
    descripcion = (
        f"{nombre} es {SINGULAR.get(rubro, 'un negocio')} en {zona}. [completar: {oferta}]. "
        f"Estamos en {direccion} y atendemos {horario}. [completar: {contacto}]."
    )
    faqs = [{"pregunta": "¿Dónde están y en qué horario atienden?",
             "respuesta": f"Estamos en {direccion}, en {zona}. Atendemos {horario}."}]
    faqs += [{"pregunta": p, "respuesta": "[completar: respuesta en 1 a 3 oraciones]."}
             for p in PREGUNTAS.get(rubro, ["[completar: pregunta frecuente]"] * 4)]
    resenas = [
        {"caso": "Positiva",
         "texto": f"¡Muchas gracias por tu reseña! Nos alegra mucho que te haya gustado. Te esperamos de nuevo en {nombre}."},
        {"caso": "Mixta",
         "texto": "Gracias por tomarte el tiempo de escribirnos. Tomamos nota de lo que nos contás para mejorar. "
                  "Si querés, escribinos por privado y lo charlamos."},
        {"caso": "Negativa",
         "texto": "Lamentamos que tu experiencia no haya sido buena. Queremos entender qué pasó para resolverlo: "
                  "escribinos por privado así lo vemos juntos."},
    ]
    return {"descripcion": descripcion, "faqs": faqs[:5], "resenas": resenas}
