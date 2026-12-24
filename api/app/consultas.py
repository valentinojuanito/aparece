"""Consultas base por rubro, las mismas del kit de diagnóstico.

{zona} se reemplaza por la zona real: «el centro de La Plata», «Palermo», «Pinamar».
Las consultas 11 y 12 son sobre el local y sirven para medir la exactitud de los datos.
"""

RUBROS: dict[str, dict] = {
    "gastronomia": {
        "nombre": "Gastronomía",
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
