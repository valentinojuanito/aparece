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
