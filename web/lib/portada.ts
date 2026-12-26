import { WHATSAPP_NUMERO, type Oferta } from "./api";
import { precioAnual } from "./informe";

// Lo que se muestra en la portada (/) y en el informe de ejemplo, sin llamar a la API.
// Los planes con precio son dos, Aparecer (en el código, «medicion») y Gestión. El tercero, Personalizado, se arma con
// cada negocio y no muestra precio (PLAN_PERSONALIZADO en lib/informe.ts). Las reservas van incluidas en todos.
// Si cambian los precios o las condiciones, cambian juntos acá, en la API (PRECIO_*, PROMO)
// y en el kit de venta.

/** WhatsApp de Aparecé: NEXT_PUBLIC_WHATSAPP_NUMERO o, si todavía no está cargado o no es un número, el de siempre. */
const WHATSAPP_POR_DEFECTO = "5492216065005";
export const WHATSAPP_PORTADA = /^\d{10,15}$/.test(WHATSAPP_NUMERO) ? WHATSAPP_NUMERO : WHATSAPP_POR_DEFECTO;

export const MENSAJE_DIAGNOSTICO = "Hola Valentino, quiero pedir el diagnóstico gratis de Aparecé para mi negocio";

/** Redes de Aparecé: van en el pie de la portada, en el JSON-LD (sameAs) y en /llms.txt. */
export const REDES: { nombre: string; url: string }[] = [
  { nombre: "TikTok", url: "https://www.tiktok.com/@valenntinodiaz" },
  { nombre: "YouTube", url: "https://www.youtube.com/channel/UCh5IhiC05iFUbjcihDZCuJA" },
];

/** ?r= en el link de la bio de cada red (aparece.com.ar/?r=tiktok): el WhatsApp dice de dónde viene la consulta. */
export const ORIGENES: Record<string, string> = {
  tiktok: "TikTok",
  tt: "TikTok",
  instagram: "Instagram",
  ig: "Instagram",
  youtube: "YouTube",
  yt: "YouTube",
  linkedin: "LinkedIn",
  li: "LinkedIn",
};

/** Lo que ya viene escrito en el WhatsApp de cada botón de la portada. Todos empiezan igual, para sumarles el origen. */
export const MENSAJES = {
  diagnostico: MENSAJE_DIAGNOSTICO,
  demo: "Hola Valentino, quiero pedir una demo de 10 minutos de Aparecé",
  escribir: "Hola Valentino, quiero saber más de Aparecé",
  probar: "Hola Valentino, quiero probar las reservas de Aparecé en mi negocio",
  /** «Elegir Aparecer» y «Elegir Gestión». */
  elegir: (plan: string) => `Hola Valentino, quiero arrancar con el plan ${plan}`,
  /** «Armar mi plan», el botón del plan Personalizado. */
  personalizado: "Hola Valentino, quiero armar un plan Personalizado para mi negocio",
  /** «Contanos qué necesitás», la franja de sistemas a medida. */
  sistema: "Hola Valentino, quiero consultar por un sistema a medida para mi negocio",
  /** «Contanos qué hacés», debajo de los rubros. */
  rubro: "Hola Valentino, quiero saber si Aparecé sirve para mi negocio",
};

/** «¿Para qué negocios sirve?»: los que dan turnos y los que no. Son rubros, no clientes, y son los mismos que
 * mide la API, con el mismo nombre (RUBROS en api/app/consultas.py; lo controla api/tests/test_rubros.py). Las reservas son
 * de turnos: nada puede dar a entender que Aparecé vende productos o que tiene carrito. */
export const PARA_QUIENES: { titulo: string; detalle: string; rubros: string[] }[] = [
  {
    titulo: "Si das turnos",
    detalle:
      "Tus clientes reservan solos y vos ves todo en tu agenda. También medimos si la IA te nombra cuando buscan en tu zona.",
    rubros: [
      "Odontología",
      "Psicología",
      "Kinesiología",
      "Veterinarias",
      "Estética",
      "Peluquerías y barberías",
      "Uñas",
      "Estudios jurídicos",
      "Escribanías",
      "Contadores",
      "Talleres mecánicos",
    ],
  },
  {
    titulo: "Si no das turnos",
    detalle:
      "Medimos si ChatGPT, Gemini y Claude te nombran cuando alguien busca lo que vendés en tu zona, y te decimos qué mejorar.",
    rubros: [
      "Gastronomía",
      "Ropa",
      "Accesorios y bijouterie",
      "Suplementos",
      "Librerías",
      "Ópticas",
      "Florerías",
      "Petshops",
      "Gimnasios",
      "Inmobiliarias",
      "Alojamiento",
    ],
  },
];

/** El mismo mensaje con la red de origen, si se conoce: «Hola Valentino, vengo de TikTok y quiero…». */
export function mensajeConOrigen(mensaje: string, red?: string): string {
  return red ? mensaje.replace(/^Hola Valentino, /, `Hola Valentino, vengo de ${red} y `) : mensaje;
}

/** Mensaje para pedir el diagnóstico; con la red de origen si se conoce. */
export function mensajeDiagnostico(red?: string): string {
  return mensajeConOrigen(MENSAJE_DIAGNOSTICO, red);
}

export const OFERTA_PUBLICA: Oferta = {
  precio_medicion: "$45.000",
  precio_gestion: "$150.000",
  promo: "50% de descuento el primer mes para los primeros 10 clientes, en el plan mensual",
  contacto_whatsapp: WHATSAPP_PORTADA,
  firma: "Valentino, de Aparecé",
};

/** /informe/?id=ejemplo abre un informe hecho con los motores simulados (public/informe-ejemplo.json): no gasta API. */
export const ID_EJEMPLO = "ejemplo";

/** Precios fuera de Argentina, por plan: por mes, primer mes con la promo y el año (12 meses por el precio de 10).
 * Se muestran en la nota de precios de la portada y debajo del precio en pesos en el informe de ejemplo.
 * La clave es la del plan en el código (Plan.clave): «Medición» es el plan que el cliente ve como «Aparecer». */
export const PRECIOS_AFUERA: Record<string, { mes: string; primerMes: string; anio: string }> = {
  Medición: { mes: "US$29 o €27", primerMes: "US$14,50 o €13,50", anio: "US$290 o €270" },
  Gestión: { mes: "US$99 o €92", primerMes: "US$49,50 o €46", anio: "US$990 o €920" },
};

/** Rango de precios para el JSON-LD de la portada (mensual, en dólares). */
export const RANGO_PRECIOS = "USD 29 a 99";

export const NOTA_PRECIOS =
  "Aparecer y Gestión son mes a mes, sin mínimo: te das de baja avisando antes del próximo cobro. Pagando el año, 12 meses por el precio de 10 y con el precio fijo. En Argentina, precios en pesos. Fuera de Argentina, en dólares o euros. La garantía de devolución es solo para el plan Aparecer: para pedirla, escribinos por el mismo WhatsApp. El plan Personalizado se arma y se presupuesta con cada negocio.";

const AFUERA_MEDICION = PRECIOS_AFUERA["Medición"];
const AFUERA_GESTION = PRECIOS_AFUERA["Gestión"];
const ANUAL_MEDICION = precioAnual(OFERTA_PUBLICA.precio_medicion);
const ANUAL_GESTION = precioAnual(OFERTA_PUBLICA.precio_gestion);

/** Lo que no es un plan: software a medida. Va aparte porque los planes se pagan por mes y esto se presupuesta una vez.
 * No lleva importes, plazos ni trabajos anteriores. El informe y el PDF no lo ofrecen. */
export const SISTEMA_A_MEDIDA = {
  titulo: "¿Necesitás un sistema a medida?",
  detalle:
    "Una integración, un panel o una herramienta para tu negocio. Lo hace Oblicua Labs, el estudio detrás de Aparecé. Es un proyecto aparte de los planes, con su propio presupuesto.",
};

/** Hasta cuándo son gratis las reservas, que están en beta. Después quedan incluidas en todos los planes. */
export const BETA_GRATIS_HASTA = "31 de marzo de 2027";

/** Las reservas en beta, como las cuenta la portada. El cobro de señas todavía no está activo: nada lo puede prometer.
 * El informe y el PDF lo repiten debajo de los planes, que ahora incluyen las reservas. */
export const RESERVAS_BETA = {
  titulo: `Reservas en beta: gratis hasta el ${BETA_GRATIS_HASTA}`,
  detalle:
    "Después quedan incluidas en todos los planes, sin costo extra. Las señas a tu Mercado Pago todavía no están activas en la beta.",
};

/** Lo que se suma por cada profesional, desde el cuarto. */
export const PRECIO_PROFESIONAL_EXTRA = "$15.000";

/** Qué se hace con la ficha de Google en cada plan: va arriba de la letra chica de los precios y en /llms.txt.
 * Nunca se pide la contraseña: se pide acceso de administrador. */
export const NOTA_FICHA =
  "En Aparecer ordenamos tu ficha de Google una sola vez, el primer mes: categoría, horario, teléfono, dirección y descripción. En Gestión la mantenemos al día todos los meses. Para eso pedimos acceso de administrador, nunca tu contraseña.";

/** La letra chica de los precios de la portada. Se arma con los precios de arriba: si cambian, cambia sola. */
export const NOTA_PLANES = `Mes a mes, sin permanencia. Pagando el año, 12 meses por el precio de 10: Aparecer ${ANUAL_MEDICION} y Gestión ${ANUAL_GESTION}. El descuento del primer mes es para el pago mensual. Desde el cuarto profesional, ${PRECIO_PROFESIONAL_EXTRA} por mes cada uno. Si el primer informe de Aparecer no te sirve, te devolvemos el primer mes. Fuera de Argentina: Aparecer ${AFUERA_MEDICION.mes} y Gestión ${AFUERA_GESTION.mes} por mes; pagando el año, ${AFUERA_MEDICION.anio} y ${AFUERA_GESTION.anio}. El plan Personalizado no tiene precio de lista: lo armamos con cada negocio.`;

/** Preguntas de la portada. Las mismas van en el JSON-LD FAQPage: si cambian, cambian juntas. */
export const PREGUNTAS_FRECUENTES: { pregunta: string; respuesta: string }[] = [
  {
    pregunta: "¿Mis clientes tienen que usar inteligencia artificial?",
    respuesta:
      "No. Con el link o el QR reservan desde cualquier celular, sin bajar nada ni crear una cuenta. La IA es una puerta más.",
  },
  {
    pregunta: "¿Sirve si no doy turnos?",
    respuesta:
      "Sí, con el plan Aparecer. Medimos si la IA te nombra cuando buscan lo que vendés en tu zona, te decimos qué mejorar y el primer mes te ordenamos la ficha de Google. Las reservas son para turnos: Aparecé no es una tienda online ni cobra tus productos.",
  },
  {
    pregunta: "¿Qué hago con los turnos que doy por teléfono?",
    respuesta: "Marcás ese horario como ocupado en tu agenda y deja de ofrecerse en todos lados.",
  },
  {
    pregunta: "¿Quién carga mis servicios y horarios?",
    respuesta:
      "Los cargamos con vos: servicios, duración, precio, profesionales y días. Después recibís un link privado a tu agenda.",
  },
  {
    // El cobro de señas no está activo para negocios reales: la respuesta lo dice.
    pregunta: "¿Cómo se cobran las señas?",
    respuesta:
      "La seña va directo a tu cuenta de Mercado Pago. Durante la beta, ese cobro todavía no está activo para negocios.",
  },
  {
    pregunta: "¿Qué datos guardan de mis clientes?",
    respuesta: "Nombre, teléfono y, si lo quiere dejar, mail. Nunca preguntamos el motivo de la consulta.",
  },
  {
    pregunta: "¿Hacen sistemas a medida?",
    respuesta:
      "Sí, aparte de los planes. Los hace Oblicua Labs, el estudio detrás de Aparecé, y cada proyecto tiene su propio presupuesto. El plan Personalizado es otra cosa: nos ocupamos todos los meses de tu ficha, tus reseñas y el contenido de tu web.",
  },
  {
    pregunta: "¿Garantizan que la IA me recomiende?",
    respuesta: "No. Medimos qué responde y ordenamos tus datos reales para mejorar tu visibilidad.",
  },
];
