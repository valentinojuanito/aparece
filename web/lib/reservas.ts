// Las reservas viven en otro servicio (el puente): la portada solo enlaza a su consultorio de demostración y a su
// política de privacidad, y dibuja el QR de ese mismo link.
import { qr, trazoQr } from "./qr";

/** Dirección pública del puente, fija al compilar (next.config.ts): RESERVAS_WEB_URL, la misma variable que en sus dos
 * servicios. Si falta o no es https, la portada no muestra nada de lo que depende de ella. */
function direccion(): string | null {
  try {
    const url = new URL((process.env.RESERVAS_WEB_URL ?? "").trim());
    return url.protocol === "https:" ? `${url.origin}${url.pathname.replace(/\/+$/, "")}` : null;
  } catch {
    return null;
  }
}

const WEB = direccion();

/** El Consultorio Demo, para probar una reserva como paciente. Es a donde lleva el QR de la portada. */
export const LINK_CONSULTORIO_DEMO = WEB && `${WEB}/reservar/?n=consultorio-demo`;
export const LINK_PRIVACIDAD_RESERVAS = WEB && `${WEB}/reservar/privacidad/`;

/** El QR del Consultorio Demo, listo para un <path> de SVG. Sin la dirección no hay QR: uno que no abre nada es peor
 * que ninguno. */
export const QR_CONSULTORIO_DEMO = (() => {
  const matriz = LINK_CONSULTORIO_DEMO ? qr(LINK_CONSULTORIO_DEMO) : null;
  // Sale en el registro de la compilación, en Render: si no, el QR faltaría sin que nada diga por qué.
  if (LINK_CONSULTORIO_DEMO && !matriz) console.warn("RESERVAS_WEB_URL es demasiado larga para el QR de la portada: no sale.");
  return matriz && { lado: matriz.length, trazo: trazoQr(matriz) };
})();
