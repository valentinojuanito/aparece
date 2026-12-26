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
    "accesorios": [
        "Lumbre Joyas", "Bijou La Trenza", "Accesorios Mandarina", "Joyería Los Tilos", "Nácar Bijouterie",
        "Taller Orfebre Quimey", "Aros y Lunas", "Joyas Tamarisco",
    ],
    "opticas": [
        "Óptica Miralejos", "Óptica Los Tilos", "Visión Diagonal", "Óptica Faro Norte", "Lentes Bruma",
        "Óptica Pupila", "Óptica La Lupa", "Óptica del Pasaje",
    ],
    "florerias": [
        "Florería La Magnolia", "Flores del Pasaje", "Florería Ceibo", "Jazmín Florería", "Ramos Mandarina",
        "Florería Los Aromos", "Vivero El Naranjo", "Pétalo Florería",
    ],
    "petshops": [
        "Petshop Huellitas", "Pet Shop Don Bigote", "Cuatro Patas Petshop", "Mascotas El Galpón",
        "Petshop La Cucha", "Hocico Petshop", "Rulo Mascotas", "Petshop Manada",
    ],
    "librerias": [
        "Librería El Pasaje", "Librería Tinta Azul", "Librería La Página", "Papelera Diagonal",
        "Librería Escolar Tilos", "El Señalador Libros", "Librería Marca Páginas", "Librería Cuaderno Rojo",
    ],
    "peluquerias": [
        "Peluquería Rulos", "Barbería Navaja", "Peluquería La Trenza", "Barbería Don Tijera",
        "Mechón Peluquería", "Barbería El Poste", "Peluquería Flequillo", "Raíz Peluquería",
    ],
    "unas": [
        "Uñas Mandarina", "Nails Coral", "Manicuría Esmalte", "Salón de Uñas Nácar", "Kapping Studio Tilo",
        "Uñas La Paleta", "Nails Lavanda", "Manicuría Punta Roja",
    ],
    "gimnasios": [
        "Gimnasio Atlas", "Gimnasio El Galpón", "Funcional Diagonal", "Pilates Los Tilos",
        "Gimnasio Fuerza Sur", "Box Quebracho", "Gimnasio La Barra", "Pilates Junco",
    ],
    "psicologia": [
        "Lic. Ana Quiroga", "Consultorio Psicológico Tilos", "Lic. Martín Peralta", "Espacio Psi Diagonal",
        "Lic. Julia Arrieta", "Centro de Psicología Umbral", "Lic. Pablo Escudero",
        "Consultorio Ágora Psicología",
    ],
    "kinesiologia": [
        "Kinesiología Los Tilos", "Centro Kinésico Movimiento", "Lic. Diego Salvatierra",
        "Kinesiología Deportiva Sur", "Lic. Carla Montero", "Kinesiología Andar",
        "Centro de Rehabilitación Junco", "Kinesiología Plaza Alta",
    ],
    "veterinarias": [
        "Veterinaria Huellas", "Veterinaria Don Bigote", "Clínica Veterinaria Tilos", "Veterinaria La Cucha",
        "Veterinaria El Arca", "Veterinaria Hocico", "Centro Veterinario Sur", "Veterinaria Patitas",
    ],
    "escribanias": [
        "Escribanía Quiroga", "Escribanía Arrieta y Asociados", "Escribanía Los Tilos",
        "Escribanía Salvatierra", "Escribanía Peralta", "Estudio Notarial Montero", "Escribanía Escudero",
        "Escribanía Diagonal",
    ],
    "contadores": [
        "Estudio Contable Quiroga", "Estudio Contable Diagonal", "Contadora Julia Arrieta",
        "Estudio Peralta y Asociados", "Contadores Los Tilos", "Estudio Contable Salvatierra",
        "Contador Pablo Escudero", "Estudio Contable Montero",
    ],
    "inmobiliarias": [
        "Inmobiliaria Los Tilos", "Quiroga Propiedades", "Inmobiliaria Diagonal", "Arrieta Propiedades",
        "Inmobiliaria Plaza Alta", "Peralta Negocios Inmobiliarios", "Inmobiliaria La Llave",
        "Salvatierra Propiedades",
    ],
    "talleres": [
        "Taller Mecánico Quiroga", "Taller Don Tuerca", "Mecánica Los Tilos", "Taller La Biela",
        "Taller El Pistón", "Mecánica Integral Diagonal", "Taller Peralta", "Lubricentro El Galpón",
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
    "accesorios": [
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.facebook.com/", "Facebook"),
        ("https://www.mercadolibre.com.ar/", "Mercado Libre"),
    ],
    "opticas": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "florerias": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "petshops": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.mercadolibre.com.ar/", "Mercado Libre"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "librerias": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.eldia.com/", "Diario El Día"),
    ],
    "peluquerias": [
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "unas": [
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "gimnasios": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "psicologia": [
        ("https://www.doctoralia.com.ar/", "Doctoralia"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
    ],
    "kinesiologia": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.doctoralia.com.ar/", "Doctoralia"),
        ("https://www.instagram.com/", "Instagram"),
    ],
    "veterinarias": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.instagram.com/", "Instagram"),
        ("https://www.facebook.com/", "Facebook"),
    ],
    "escribanias": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.colescba.org.ar/", "Colegio de Escribanos"),
        ("https://www.linkedin.com/", "LinkedIn"),
    ],
    "contadores": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.cpba.com.ar/", "Consejo Profesional de Ciencias Económicas"),
        ("https://www.linkedin.com/", "LinkedIn"),
    ],
    "inmobiliarias": [
        ("https://www.zonaprop.com.ar/", "Zonaprop"),
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.argenprop.com/", "Argenprop"),
        ("https://www.instagram.com/", "Instagram"),
    ],
    "talleres": [
        ("https://www.google.com/maps", "Google Maps"),
        ("https://www.facebook.com/", "Facebook"),
        ("https://www.instagram.com/", "Instagram"),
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
# Para los rubros donde «ideal para ir en grupo» no tiene sentido: los que atienden y los que venden.
_DE_SERVICIO = [
    "muy recomendado por la atención",
    "responden rápido las consultas",
    "uno de los más mencionados de la zona",
    "con buenas reseñas por el trato",
    "explican todo con claridad",
    "atienden con turno",
    "con muy buenas calificaciones",
]
_DE_TIENDA = [
    "muy recomendado por la atención",
    "buena relación precio y calidad",
    "uno de los más mencionados de la zona",
    "tiene variedad y buenas reseñas",
    "ayudan a elegir",
    "tiene local a la calle y hace envíos",
    "con muy buenas calificaciones",
]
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
    **dict.fromkeys(("accesorios", "opticas", "florerias", "petshops", "librerias"), _DE_TIENDA),
    **dict.fromkeys(("peluquerias", "unas", "gimnasios", "psicologia", "kinesiologia", "veterinarias", "escribanias",
                     "contadores", "inmobiliarias", "talleres"), _DE_SERVICIO),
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
