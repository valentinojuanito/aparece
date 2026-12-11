import { WHATSAPP_NUMERO, type Oferta } from "./api";

// Lo que se muestra en la portada (/) y en el informe de ejemplo, sin llamar a la API.
// Si cambian los precios o las condiciones, cambian juntos acá, en la API (PRECIO_*, PROMO, PERMANENCIA_GESTION)
// y en el kit de venta.

/** WhatsApp de Aparecé: NEXT_PUBLIC_WHATSAPP_NUMERO o, si todavía no está cargado o no es un número, el de siempre. */
const WHATSAPP_POR_DEFECTO = "5492216065005";
export const WHATSAPP_PORTADA = /^\d{10,15}$/.test(WHATSAPP_NUMERO) ? WHATSAPP_NUMERO : WHATSAPP_POR_DEFECTO;

export const MENSAJE_DIAGNOSTICO = "Hola Valentino, quiero pedir el diagnóstico gratis de Aparecé para mi negocio";

export const OFERTA_PUBLICA: Oferta = {
  precio_medicion: "$45.000",
  precio_gestion: "$150.000",
  promo: "50% de descuento el primer mes para los primeros 10 clientes",
  permanencia_gestion: 3,
  contacto_whatsapp: WHATSAPP_PORTADA,
  firma: "Valentino, de Aparecé",
};

/** /informe/?id=ejemplo abre un informe hecho con los motores simulados (public/informe-ejemplo.json): no gasta API. */
export const ID_EJEMPLO = "ejemplo";

/** Precios fuera de Argentina, por plan. Se muestran debajo del precio en pesos en la portada y en el informe de ejemplo. */
export const PRECIOS_AFUERA: Record<string, { mes: string; primerMes: string }> = {
  Medición: { mes: "US$49 o €45", primerMes: "US$24,50 o €22,50" },
  Gestión: { mes: "US$149 o €139", primerMes: "US$74,50 o €69,50" },
};

export const NOTA_PRECIOS =
  "En Argentina, precios en pesos con ajuste por inflación cada 3 meses. Fuera de Argentina, en dólares o euros.";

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
    pregunta: "¿Cambian los precios?",
    respuesta:
      "En Argentina los precios son en pesos y se ajustan por inflación cada 3 meses. Fuera de Argentina se cobran en dólares o euros. El 50% de descuento del primer mes es para los primeros 10 clientes.",
  },
];
