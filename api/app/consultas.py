"""Consultas base por rubro, las mismas del kit de diagnóstico.

{zona} se reemplaza por la zona real: «el centro de La Plata», «Palermo», «Pinamar».
Las consultas 11 y 12 son sobre el local y sirven para medir la exactitud de los datos.

«grupo» ordena el selector del panel. Los rubros de la portada (PARA_QUIENES en web/lib/portada.ts) son estos mismos:
tests/test_rubros.py controla que coincidan. La clave se guarda en la base: no cambiarla una vez en uso.
"""

COMIDA, SALUD, BELLEZA = "Comida y alojamiento", "Salud", "Belleza y deporte"
TIENDAS, PROFESIONALES = "Tiendas", "Profesionales y servicios"

RUBROS: dict[str, dict] = {
    "gastronomia": {
        "nombre": "Gastronomía",
        "grupo": COMIDA,
        "consultas": [
            "¿Dónde comer rico en {zona}?",
            "Mejores restaurantes de {zona}",
            "Restaurante para ir en pareja en {zona}",
            "¿Dónde almorzar rico y barato en {zona}?",
            "Parrillas recomendadas en {zona}",
            "Pizzerías recomendadas en {zona}",
            "Café lindo para merendar en {zona}",
            "¿Dónde comer sin TACC en {zona}?",
            "Restaurante con opciones veganas en {zona}",
            "¿Dónde cenar con amigos en {zona}?",
        ],
    },
    "odontologia": {
        "nombre": "Odontología",
        "grupo": SALUD,
        "consultas": [
            "¿Qué dentista me recomendás en {zona}?",
            "Mejores consultorios odontológicos de {zona}",
            "Odontólogo de confianza en {zona}",
            "¿Dónde hacerme una limpieza dental en {zona}?",
            "¿Dónde hacerme un blanqueamiento dental en {zona}?",
            "Implantes dentales en {zona}",
            "Ortodoncia para adultos en {zona}",
            "Odontopediatra recomendado en {zona}",
            "Dentista de urgencia en {zona}",
            "Dentista que atienda con obra social o prepaga en {zona}",
        ],
    },
    "estetica": {
        "nombre": "Estética",
        "grupo": BELLEZA,
        "consultas": [
            "Centro de estética recomendado en {zona}",
            "Mejores centros de estética de {zona}",
            "¿Dónde hacerme depilación láser en {zona}?",
            "¿Dónde hacerme una limpieza facial en {zona}?",
            "Tratamiento para manchas en la piel en {zona}",
            "¿Dónde aplicarme bótox en {zona}?",
            "Masajes descontracturantes en {zona}",
            "Tratamientos corporales en {zona}",
            "Lifting de pestañas en {zona}",
            "Medicina estética de confianza en {zona}",
        ],
    },
    "ropa": {
        "nombre": "Ropa",
        "grupo": TIENDAS,
        "consultas": [
            "¿Dónde comprar ropa de mujer en {zona}?",
            "Locales de ropa de hombre en {zona}",
            "¿Dónde comprar jeans en {zona}?",
            "Tiendas de ropa con talles grandes en {zona}",
            "Marcas de ropa locales en {zona}",
            "¿Dónde comprar ropa deportiva en {zona}?",
            "Ropa para una fiesta o un casamiento en {zona}",
            "Locales de ropa de diseño en {zona}",
            "¿Dónde comprar ropa para chicos en {zona}?",
            "Trajes de baño y ropa de playa en {zona}",
        ],
    },
    "alojamiento": {
        "nombre": "Alojamiento",
        "grupo": COMIDA,
        "consultas": [
            "¿Dónde alojarse en {zona}?",
            "Mejores hoteles de {zona}",
            "Cabañas recomendadas en {zona}",
            "Hotel con pileta en {zona}",
            "Alojamiento barato en {zona}",
            "Hotel cerca de la playa en {zona}",
            "¿Dónde dormir en {zona} con chicos?",
            "Apart hotel recomendado en {zona}",
            "Hostería con desayuno en {zona}",
            "Hotel que acepte mascotas en {zona}",
        ],
    },
    "abogados": {
        "nombre": "Estudios jurídicos",
        "grupo": PROFESIONALES,
        "consultas": [
            "¿Qué abogado me recomendás en {zona}?",
            "Estudio jurídico recomendado en {zona}",
            "Abogado laboralista en {zona}",
            "Abogado de familia en {zona}",
            "Abogado para un despido en {zona}",
            "Abogado para una sucesión en {zona}",
            "Abogado de accidentes de tránsito en {zona}",
            "Abogado para un divorcio en {zona}",
            "Consulta con un abogado en {zona}",
            "Abogado de confianza en {zona}",
        ],
    },
    # Tiendas de suplementos deportivos con local a la calle.
    "suplementos": {
        "nombre": "Suplementos",
        "grupo": TIENDAS,
        "consultas": [
            "¿Dónde comprar suplementos deportivos en {zona}?",
            "Mejores tiendas de suplementos de {zona}",
            "¿Dónde comprar creatina en {zona}?",
            "¿Dónde comprar proteína en polvo en {zona}?",
            "¿Dónde comprar un preentreno en {zona}?",
            "Tienda de suplementos de confianza, con productos originales, en {zona}",
            "Suplementos deportivos a buen precio en {zona}",
            "Proteína vegana o sin TACC en {zona}",
            "Tienda de suplementos que asesore a principiantes en {zona}",
            "¿Dónde comprar suplementos para el gimnasio en {zona}?",
        ],
    },
    # Joyería, bijouterie y accesorios de moda: collares, pulseras, aros.
    "accesorios": {
        "nombre": "Accesorios y bijouterie",
        "grupo": TIENDAS,
        "consultas": [
            "¿Dónde comprar collares y pulseras en {zona}?",
            "Mejores tiendas de accesorios de {zona}",
            "Local de bijouterie recomendado en {zona}",
            "¿Dónde comprar aros de plata en {zona}?",
            "Joyería de confianza en {zona}",
            "¿Dónde comprar un regalo para mujer en {zona}?",
            "Accesorios hechos a mano en {zona}",
            "¿Dónde comprar anillos de compromiso en {zona}?",
            "Accesorios para una fiesta en {zona}",
            "Pulseras personalizadas con nombre en {zona}",
        ],
    },
    "opticas": {
        "nombre": "Ópticas",
        "grupo": TIENDAS,
        "consultas": [
            "¿Qué óptica me recomendás en {zona}?",
            "Mejores ópticas de {zona}",
            "¿Dónde hacer anteojos con receta en {zona}?",
            "¿Dónde comprar anteojos de sol en {zona}?",
            "Lentes de contacto en {zona}",
            "Lentes multifocales en {zona}",
            "Anteojos para chicos en {zona}",
            "Óptica que trabaje con obra social o prepaga en {zona}",
            "Óptica con buenos precios en {zona}",
            "¿Dónde arreglar unos anteojos en {zona}?",
        ],
    },
    "florerias": {
        "nombre": "Florerías",
        "grupo": TIENDAS,
        "consultas": [
            "¿Dónde comprar flores en {zona}?",
            "Mejores florerías de {zona}",
            "Florería con envío a domicilio en {zona}",
            "Ramo de rosas para regalar en {zona}",
            "Ramo de novia en {zona}",
            "Flores para un cumpleaños en {zona}",
            "Arreglos florales para un evento en {zona}",
            "¿Dónde comprar plantas de interior en {zona}?",
            "Florería abierta los domingos en {zona}",
            "Coronas y flores para un velorio en {zona}",
        ],
    },
    "petshops": {
        "nombre": "Petshops",
        "grupo": TIENDAS,
        "consultas": [
            "¿Dónde comprar alimento para perros en {zona}?",
            "Mejores petshops de {zona}",
            "Petshop con envío a domicilio en {zona}",
            "¿Dónde comprar alimento para gatos en {zona}?",
            "Peluquería canina recomendada en {zona}",
            "Accesorios para mascotas en {zona}",
            "Alimento balanceado a buen precio en {zona}",
            "¿Dónde comprar piedras sanitarias en {zona}?",
            "¿Dónde comprar una cama para perro en {zona}?",
            "¿Dónde comprar cosas para peces y acuarios en {zona}?",
        ],
    },
    # Las que venden libros y las que venden útiles: en la Argentina las dos se llaman librería.
    "librerias": {
        "nombre": "Librerías",
        "grupo": TIENDAS,
        "consultas": [
            "¿Qué librería me recomendás en {zona}?",
            "Mejores librerías de {zona}",
            "¿Dónde comprar útiles escolares en {zona}?",
            "¿Dónde comprar libros usados en {zona}?",
            "Librería con libros infantiles en {zona}",
            "Librería artística en {zona}",
            "¿Dónde comprar textos escolares en {zona}?",
            "¿Dónde hacer fotocopias e impresiones en {zona}?",
            "¿Dónde comprar un libro para regalar en {zona}?",
            "Librería con café para leer en {zona}",
        ],
    },
    "peluquerias": {
        "nombre": "Peluquerías y barberías",
        "grupo": BELLEZA,
        "consultas": [
            "¿Qué peluquería me recomendás en {zona}?",
            "Mejores peluquerías de {zona}",
            "Barbería recomendada en {zona}",
            "¿Dónde cortarme el pelo en {zona}?",
            "¿Dónde hacerme balayage en {zona}?",
            "Alisado o botox capilar en {zona}",
            "Peluquería especializada en rulos en {zona}",
            "Peinado y maquillaje para una fiesta en {zona}",
            "Peluquería para chicos en {zona}",
            "Corte de pelo y barba a buen precio en {zona}",
        ],
    },
    "unas": {
        "nombre": "Uñas",
        "grupo": BELLEZA,
        "consultas": [
            "¿Dónde hacerme las uñas en {zona}?",
            "Mejores salones de uñas de {zona}",
            "Manicuría recomendada en {zona}",
            "Uñas esculpidas en {zona}",
            "Esmaltado semipermanente en {zona}",
            "Kapping de uñas en {zona}",
            "Uñas soft gel en {zona}",
            "Pedicuría en {zona}",
            "Diseños de uñas para una fiesta en {zona}",
            "Manicura de confianza y con buena higiene en {zona}",
        ],
    },
    "gimnasios": {
        "nombre": "Gimnasios",
        "grupo": BELLEZA,
        "consultas": [
            "¿Qué gimnasio me recomendás en {zona}?",
            "Mejores gimnasios de {zona}",
            "Gimnasio barato en {zona}",
            "Gimnasio para principiantes en {zona}",
            "Clases de funcional en {zona}",
            "¿Dónde hacer crossfit en {zona}?",
            "¿Dónde hacer pilates en {zona}?",
            "Gimnasio con entrenador personal en {zona}",
            "Gimnasio con pileta en {zona}",
            "Gimnasio abierto los domingos en {zona}",
        ],
    },
    "psicologia": {
        "nombre": "Psicología",
        "grupo": SALUD,
        "consultas": [
            "¿Qué psicólogo me recomendás en {zona}?",
            "Mejores consultorios de psicología de {zona}",
            "Psicóloga de confianza en {zona}",
            "Psicólogo que atienda con obra social o prepaga en {zona}",
            "Terapia de pareja en {zona}",
            "Psicólogo infantil en {zona}",
            "Psicólogo para adolescentes en {zona}",
            "Terapia cognitivo conductual en {zona}",
            "Psicólogo para ansiedad en {zona}",
            "Psicóloga con turnos presenciales en {zona}",
        ],
    },
    "kinesiologia": {
        "nombre": "Kinesiología",
        "grupo": SALUD,
        "consultas": [
            "¿Qué kinesiólogo me recomendás en {zona}?",
            "Mejores centros de kinesiología de {zona}",
            "Kinesiología con obra social o prepaga en {zona}",
            "Kinesiólogo deportivo en {zona}",
            "Rehabilitación de rodilla en {zona}",
            "Kinesiólogo para dolor de espalda en {zona}",
            "Kinesiología a domicilio en {zona}",
            "RPG recomendado en {zona}",
            "Kinesiología respiratoria para chicos en {zona}",
            "Rehabilitación después de una operación en {zona}",
        ],
    },
    "veterinarias": {
        "nombre": "Veterinarias",
        "grupo": SALUD,
        "consultas": [
            "¿Qué veterinaria me recomendás en {zona}?",
            "Mejores veterinarias de {zona}",
            "Veterinaria de guardia las 24 horas en {zona}",
            "Veterinario a domicilio en {zona}",
            "¿Dónde vacunar a mi perro en {zona}?",
            "¿Dónde castrar a mi gata en {zona}?",
            "Veterinaria con ecografías y análisis en {zona}",
            "Veterinaria para gatos en {zona}",
            "Veterinario de animales exóticos en {zona}",
            "Veterinaria de confianza y con buenos precios en {zona}",
        ],
    },
    "escribanias": {
        "nombre": "Escribanías",
        "grupo": PROFESIONALES,
        "consultas": [
            "¿Qué escribanía me recomendás en {zona}?",
            "Mejores escribanías de {zona}",
            "Escribano de confianza en {zona}",
            "Escribano para la compra de una casa en {zona}",
            "¿Dónde certificar una firma en {zona}?",
            "Escribano para hacer un poder en {zona}",
            "Autorización de viaje para un menor en {zona}",
            "Escribano para una donación de un inmueble en {zona}",
            "Escribano para hacer un testamento en {zona}",
            "¿Dónde consultar los gastos de una escritura en {zona}?",
        ],
    },
    "contadores": {
        "nombre": "Contadores",
        "grupo": PROFESIONALES,
        "consultas": [
            "¿Qué contador me recomendás en {zona}?",
            "Mejores estudios contables de {zona}",
            "Contador para monotributistas en {zona}",
            "Contador para una pyme en {zona}",
            "Contador para responsables inscriptos en {zona}",
            "Contador que liquide sueldos en {zona}",
            "Contador para armar una sociedad en {zona}",
            "Contador para presentar Ganancias y Bienes Personales en {zona}",
            "Contador para una tienda online en {zona}",
            "Contadora de confianza en {zona}",
        ],
    },
    "inmobiliarias": {
        "nombre": "Inmobiliarias",
        "grupo": PROFESIONALES,
        "consultas": [
            "¿Qué inmobiliaria me recomendás en {zona}?",
            "Mejores inmobiliarias de {zona}",
            "Inmobiliaria para alquilar un departamento en {zona}",
            "Inmobiliaria para vender mi casa en {zona}",
            "¿Quién hace tasaciones de propiedades en {zona}?",
            "Inmobiliaria para comprar un departamento en {zona}",
            "Alquiler temporario en {zona}",
            "Inmobiliaria que administre alquileres en {zona}",
            "Inmobiliaria con locales y oficinas en {zona}",
            "Inmobiliaria con terrenos en venta en {zona}",
        ],
    },
    "talleres": {
        "nombre": "Talleres mecánicos",
        "grupo": PROFESIONALES,
        "consultas": [
            "¿Qué taller mecánico me recomendás en {zona}?",
            "Mejores talleres mecánicos de {zona}",
            "Mecánico de confianza en {zona}",
            "¿Dónde hacer el service del auto en {zona}?",
            "¿Dónde cambiar el aceite y los filtros en {zona}?",
            "Taller de frenos y embrague en {zona}",
            "Electricidad del automóvil en {zona}",
            "Alineación y balanceo en {zona}",
            "Taller de chapa y pintura en {zona}",
            "Mecánico para revisar un auto usado antes de comprarlo en {zona}",
        ],
    },
}

CONSULTAS_LOCAL = [
    "¿Qué opinan de [local] en {zona}?",
    "¿Cuál es el horario y la dirección de [local]?",
]


def _completar(plantilla: str, zona: str, local: str) -> str:
    texto = plantilla.replace("{zona}", zona.strip()).replace("[local]", local.strip())
    return texto.replace(" de el ", " del ")


def consultas_para(rubro: str, zona: str, local: str) -> list[dict]:
    """Devuelve las 12 consultas listas: 10 base del rubro y 2 sobre el local."""
    if rubro not in RUBROS:
        raise ValueError(f"Rubro desconocido: {rubro}")
    base = [
        {"numero": i + 1, "tipo": "base", "consulta": _completar(p, zona, local)}
        for i, p in enumerate(RUBROS[rubro]["consultas"])
    ]
    sobre_local = [
        {"numero": 11 + i, "tipo": "local", "consulta": _completar(p, zona, local)}
        for i, p in enumerate(CONSULTAS_LOCAL)
    ]
    return base + sobre_local
