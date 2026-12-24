import { WHATSAPP_NUMERO, type Oferta } from "./api";
import { precioAnual } from "./informe";

// Lo que se muestra en la portada (/) y en el informe de ejemplo, sin llamar a la API.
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

/** Mensaje para pedir el diagnóstico; con la red de origen si se conoce. */
export function mensajeDiagnostico(red?: string): string {
  return red
    ? `Hola Valentino, vengo de ${red} y quiero pedir el diagnóstico gratis de Aparecé para mi negocio`
    : MENSAJE_DIAGNOSTICO;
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
 * Se muestran debajo del precio en pesos en la portada y en el informe de ejemplo. */
export const PRECIOS_AFUERA: Record<string, { mes: string; primerMes: string; anio: string }> = {
  Medición: { mes: "US$29 o €27", primerMes: "US$14,50 o €13,50", anio: "US$290 o €270" },
  Gestión: { mes: "US$99 o €92", primerMes: "US$49,50 o €46", anio: "US$990 o €920" },
};

/** Rango de precios para el JSON-LD de la portada (mensual, en dólares). */
export const RANGO_PRECIOS = "USD 29 a 99";

export const NOTA_PRECIOS =
  "Todos los planes son mes a mes, sin mínimo: te das de baja avisando antes del próximo cobro. Pagando el año, 12 meses por el precio de 10 y con el precio fijo. En Argentina, precios en pesos. Fuera de Argentina, en dólares o euros. La garantía de devolución es solo para el plan Medición: para pedirla, escribinos por el mismo WhatsApp.";

const AFUERA_MEDICION = PRECIOS_AFUERA["Medición"];
const AFUERA_GESTION = PRECIOS_AFUERA["Gestión"];
const ANUAL_MEDICION = precioAnual(OFERTA_PUBLICA.precio_medicion);
const ANUAL_GESTION = precioAnual(OFERTA_PUBLICA.precio_gestion);

/** Hasta cuándo es gratis la beta de Reservas. */
export const BETA_GRATIS_HASTA = "31/3/2027";

/** Preguntas frecuentes de la portada. Las mismas van en el JSON-LD FAQPage: si cambian, cambian juntas. */
export const PREGUNTAS_FRECUENTES: { pregunta: string; respuesta: string }[] = [
  {
    pregunta: "¿Qué es el diagnóstico gratis?",
    respuesta:
      "Le hacemos a ChatGPT, Gemini y Claude las mismas preguntas que les haría un cliente que busca lo que vendés en tu zona. Te mandamos por WhatsApp un informe con tu puntaje, si te nombran, en qué puesto, si dan bien tus datos y a quién recomiendan en tu lugar. Es gratis y no te compromete a nada.",
  },
  {
    pregunta: "¿Qué necesitan de mí?",
    respuesta:
      "Solo el nombre de tu negocio y tu zona. Nunca te pedimos contraseñas. Si después contratás el plan Gestión, para tu ficha de Google te pedimos acceso de administrador, que podés quitar cuando quieras.",
  },
  {
    pregunta: "¿Garantizan que la IA me recomiende?",
    respuesta:
      "No. Nadie puede garantizar lo que responde una IA. Lo que hacemos es medir qué responde y ordenar tus datos reales (ficha de Google, reseñas, directorios) para mejorar las señales que suele usar para recomendar.",
  },
  {
    pregunta: "¿En qué se diferencia del SEO o de manejar redes?",
    respuesta:
      "El SEO apunta a salir en los resultados de Google y las redes, a tus seguidores. Nosotros miramos otra cosa: qué contestan ChatGPT, Gemini y Claude cuando alguien les pide una recomendación en tu zona. No armamos webs ni manejamos redes.",
  },
  {
    pregunta: "¿Para qué negocios sirve?",
    respuesta:
      "Para negocios locales que la gente busca cerca: restaurantes, consultorios, centros de estética, talleres y más. Trabajamos con negocios de habla hispana de cualquier país.",
  },
  {
    pregunta: "¿Qué es Reservas con IA?",
    respuesta: `Es una función para que te puedan reservar un turno desde Claude (con el conector de Aparecé), un link o un QR, y vos lo veas en tu agenda. Está en beta y es gratis hasta el ${BETA_GRATIS_HASTA}. El cobro de señas todavía no está activo: lo vamos a activar más adelante, con cada negocio.`,
  },
  {
    // Se arma con los precios de arriba: si cambian, esta respuesta cambia sola.
    pregunta: "¿Cuánto cuesta y cómo funciona la garantía?",
    respuesta: `El diagnóstico es gratis. En Argentina, el plan Medición sale ${OFERTA_PUBLICA.precio_medicion} por mes y el plan Gestión ${OFERTA_PUBLICA.precio_gestion} por mes; fuera de Argentina, ${AFUERA_MEDICION.mes} y ${AFUERA_GESTION.mes}. Los dos son mes a mes, sin mínimo. Si el primer informe del plan Medición no te sirve, nos escribís por WhatsApp y te devolvemos el primer mes.`,
  },
  {
    pregunta: "¿Puedo darme de baja cuando quiera? ¿Hay plan anual?",
    respuesta: `Sí. Los planes son mes a mes: nos escribís «baja» por WhatsApp antes del próximo cobro y no se cobra más. Si preferís pagar el año, son 12 meses por el precio de 10, con el precio fijo: ${ANUAL_MEDICION} Medición y ${ANUAL_GESTION} Gestión (afuera, ${AFUERA_MEDICION.anio} y ${AFUERA_GESTION.anio}). Si te vas antes, te devolvemos lo que no usaste.`,
  },
];
