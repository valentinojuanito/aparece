// «Reservas con IA (beta)» en la portada. Las reservas viven en otro servicio (el puente): acá solo se enlaza.

/** Dirección pública del puente, fija al compilar (next.config.ts): RESERVAS_WEB_URL, la misma variable que en sus dos
 * servicios. Si falta o no es https, la portada no muestra los links que dependen de ella. */
function direccion(): string | null {
  try {
    const url = new URL((process.env.RESERVAS_WEB_URL ?? "").trim());
    return url.protocol === "https:" ? `${url.origin}${url.pathname.replace(/\/+$/, "")}` : null;
  } catch {
    return null;
  }
}

/** A dónde lleva «Pedí una demo»: un mailto: o un link https (por ejemplo, de WhatsApp) que se carga en Render. No hay
 * número ni mail escrito acá: si falta o es otra cosa, el botón no sale. */
function destinoDeLaDemo(): string | null {
  // Un asunto escrito con espacios («?subject=Demo de 10 minutos») vale igual: se codifican.
  const destino = (process.env.NEXT_PUBLIC_DEMO_URL ?? "").trim().replace(/\s+/g, "%20");
  if (/^(mailto:[^@]+@[^@?]+(\?.*)?|https:\/\/[^/]+.*)$/i.test(destino)) return destino;
  // Sale en el registro de la compilación, en Render: si no, el botón faltaría sin que nada diga por qué.
  if (destino) console.warn("NEXT_PUBLIC_DEMO_URL no empieza con mailto: o https://: el botón de la demo no sale.");
  return null;
}

const WEB = direccion();
export const LINK_CONSULTORIO_DEMO = WEB && `${WEB}/reservar/?n=consultorio-demo`;
export const LINK_PRIVACIDAD_RESERVAS = WEB && `${WEB}/reservar/privacidad/`;
export const LINK_PEDIR_DEMO = destinoDeLaDemo();

export const PASOS_RESERVAS = [
  {
    titulo: "Tus pacientes reservan desde Claude, un link o un QR.",
    detalle: "Ven tus horarios libres y eligen uno. En Claude, con el conector de Aparecé.",
  },
  {
    titulo: "Vos ves todo en tu agenda.",
    detalle: "La abrís en el celular con un link privado. Ahí también ocupás horarios y cerrás días.",
  },
  {
    // El cobro de señas no está activo para negocios reales: nada de la sección puede prometerlo.
    titulo: "Más adelante, la seña va a ir a tu Mercado Pago.",
    detalle:
      "En la beta, el cobro de señas todavía no está activo: lo vamos a activar con cada negocio. La plata nunca va a pasar por Aparecé.",
  },
];
