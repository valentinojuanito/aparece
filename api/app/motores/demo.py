"""Motor simulado para mostrar la demo sin claves de API.

Las respuestas son inventadas pero estables: la misma consulta da siempre la misma respuesta.
Los nombres de negocios son ficticios. Cada respuesta dice que es simulada.
"""

import hashlib

from .base import Contexto, RespuestaMotor

NEGOCIOS = {
    "gastronomia": [
        "Bodegón Don Ramón", "Pizzería La Esquina", "Café del Bosque", "Parrilla El Fogón", "Sushi Kaze",
        "Cantina Rossi", "Verde Bistró", "La Tostadora", "Empanadas del Sur", "Trattoria Nonna Pia",
    ],
    "odontologia": [
        "Consultorio Sonríe", "Clínica Dental del Parque", "Odontología Integral Sur", "Dental Studio Norte",
        "Centro Odontológico Plaza", "Ortodoncia Arcoíris", "Odontología Familiar Las Lomas", "Implantes Centro",
    ],
    "estetica": [
        "Estética Lumière", "Centro Piel Sana", "Spa Urbano Calma", "Clínica Estética Aura",
        "Depilación Láser Seda", "Estética Integral Nácar", "Dermo Vital", "Gabinete Brillo",
    ],
    "ropa": [
        "Tienda Alma", "Indigo Jeans", "Boutique Lila", "Urbano Hombre", "Talles Reales",
        "Sport Center 7", "Atelier Mora", "Mini Moda", "Playa Linda Swim", "Ropería Central",
    ],
    "alojamiento": [
        "Hotel Del Mar", "Cabañas Los Pinos", "Apart Médanos", "Hostería La Gaviota", "Hotel Arena Blanca",
        "Posada del Bosque", "Hotel Costa Azul", "Cabañas El Refugio",
    ],
    "abogados": [
        "Estudio Fernández y Asociados", "Estudio Jurídico Paz", "Estudio Ruiz Laboral", "Abogados Del Valle",
        "Estudio Gómez Familia", "Estudio Iturria", "Estudio Lagos", "Estudio Benítez",
    ],
    "suplementos": [
        "Suplementos El Galpón", "Punto Proteico", "Tienda Fit Roble", "Nutrición Deportiva Cumbre",
        "Suplementos Barra Libre", "Almacén Fit Aurora", "Fuerza Sur Suplementos", "Dietética La Espiga",
    ],
}

FUENTES = {
    "gastronomia": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.tripadvisor.com.ar/Restaurants", "Tripadvisor"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.guiaoleo.com.ar/", "Guía Oleo"),
        ("https://www.eldia.com/", "Diario El Día"),
    ],
    "odontologia": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.doctoralia.com.ar/", "Doctoralia"),
        ("https://www.instagram.com/", "Instagram"),
    ],
    "estetica": [
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.doctoralia.com.ar/", "Doctoralia"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "ropa": [
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.lanacion.com.ar/", "La Nación"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "alojamiento": [
        ("https://www.booking.com/", "Booking.com"),
        ("https://www.tripadvisor.com.ar/Hotels", "Tripadvisor"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.pinamar.gob.ar/", "Turismo Pinamar"),
    ],
    "abogados": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.calp.org.ar/", "Colegio de Abogados"),
        ("https://www.linkedin.com/", "LinkedIn"),
    ],
    "suplementos": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.mercadolibre.com.ar/", "Mercado Libre"),
        ("https://www.facebook.com/", "Facebook"),
    ],
}

FRASES = [
    "muy recomendado por la atención",
    "buena relación precio y calidad",
    "ambiente cálido y buenas reseñas",
    "uno de los más mencionados de la zona",
    "ideal para ir en grupo",
    "abre todos los días",
    "con muy buenas calificaciones",
]
# Para los rubros donde «ideal para ir en grupo» no tiene sentido.
FRASES_POR_RUBRO = {
    "suplementos": [
        "muy recomendado por la atención",
        "buena relación precio y calidad",
        "uno de los más mencionados de la zona",
        "trabaja varias marcas y tiene buenas reseñas",
        "asesoran a quienes recién empiezan",
        "tiene local a la calle y hace envíos",
        "con muy buenas calificaciones",
    ],
}


def _numero(*partes: str) -> int:
    return int(hashlib.sha256("|".join(partes).encode()).hexdigest(), 16)


class DemoMotor:
    def __init__(self, motor_id: str = "demo"):
        self.id = motor_id

    async def preguntar(self, consulta: str, ctx: Contexto) -> RespuestaMotor:
        if ctx.local.lower() in consulta.lower():
            return self._sobre_el_local(consulta, ctx)
        return self._lista(consulta, ctx)

    def _lista(self, consulta: str, ctx: Contexto) -> RespuestaMotor:
        n = _numero(self.id, consulta, ctx.local, str(ctx.corrida))
        pool = NEGOCIOS.get(ctx.rubro, NEGOCIOS["gastronomia"])
        largo = 4 + n % 3
        inicio = (n // 7) % len(pool)
        nombres = [pool[(inicio + i) % len(pool)] for i in range(largo)]
        # El local aparece en un tercio de las respuestas, y un poco más en cada medición mensual simulada.
        if n % 100 < min(85, 35 + 12 * ctx.corrida):
            nombres.insert((n // 100) % 5, ctx.local)
            nombres = nombres[:largo]
        lineas = [f"Estas son algunas opciones en {ctx.zona}:", ""]
        frases = FRASES_POR_RUBRO.get(ctx.rubro, FRASES)
        for i, nombre in enumerate(nombres, start=1):
            lineas.append(f"{i}. **{nombre}**: {frases[(n // (i + 3)) % len(frases)]}.")
        lineas += ["", "_Respuesta simulada (modo demo)._"]
        fuentes_pool = FUENTES.get(ctx.rubro, FUENTES["gastronomia"])
        fuentes = [
            {"url": url, "titulo": titulo}
            for j, (url, titulo) in enumerate(fuentes_pool)
            if (n >> j) % 2 == 0 or j == 0
        ]
        return RespuestaMotor(texto="\n".join(lineas), fuentes=fuentes)

    def _sobre_el_local(self, consulta: str, ctx: Contexto) -> RespuestaMotor:
        n = _numero(self.id, ctx.local)
        conoce = n % 100 < 60
        if not conoce:
            return RespuestaMotor(
                texto=f"No encontré información confiable sobre {ctx.local}. "
                "Te recomiendo buscar su ficha en Google Maps.\n\n_Respuesta simulada (modo demo)._"
            )
        if "horario" in consulta.lower():
            direccion = ctx.direccion or "una dirección que no pude confirmar"
            horario = ctx.horario or "de martes a domingo"
            if n % 5 == 0:
                horario = "de lunes a viernes de 9 a 18"  # dato equivocado a propósito, para la demo
            texto = f"{ctx.local} está en {direccion}. Según su ficha, abre {horario}."
        else:
            texto = (
                f"{ctx.local} tiene buenas reseñas en {ctx.zona}: destacan la atención y los precios. "
                "Algunos comentarios mencionan demoras en horarios pico."
            )
        return RespuestaMotor(
            texto=texto + "\n\n_Respuesta simulada (modo demo)._",
            fuentes=[{"url": "https://www.google.com/maps", "titulo": "Google Maps"}],
        )
