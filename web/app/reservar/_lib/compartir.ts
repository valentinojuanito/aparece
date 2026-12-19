// Lo que arma /reservar/compartir: los links con su via, el QR, el cartel y la imagen para historia.
// Todo en el navegador. El QR lo genera la librería «qrcode» (versión fija en package.json; ver decisiones.md, día 6).
import QRCode from "qrcode";
import type { Via } from "./api";

// La dirección pública de la web, fija al compilar. Es la que va adentro del QR: un QR impreso no se puede cambiar,
// así que tiene que ser la definitiva (el dominio propio), nunca la de prueba de Render.
const WEB_PUBLICA = (process.env.NEXT_PUBLIC_RESERVAS_WEB_PUBLICA ?? "").trim().replace(/\/+$/, "");

export type Destino = {
  base: string;
  // true si no es la dirección definitiva: falta la variable, no es https o es de onrender.com.
  deprueba: boolean;
};

export function destinoDeLosLinks(origenDeLaPagina: string): Destino {
  let url: URL | null = null;
  try {
    url = WEB_PUBLICA ? new URL(WEB_PUBLICA) : null;
  } catch {
    url = null;
  }
  if (!url) return { base: origenDeLaPagina.replace(/\/+$/, ""), deprueba: true };
  const deprueba = url.protocol !== "https:" || url.hostname === "onrender.com" || url.hostname.endsWith(".onrender.com");
  return { base: `${url.origin}${url.pathname.replace(/\/+$/, "")}`, deprueba };
}

export const linkConVia = (base: string, negocioId: string, via: Via) =>
  `${base}/reservar/?n=${encodeURIComponent(negocioId)}&via=${via}`;

// Para el cartel y la historia: el link escrito, sin «https://», por si la cámara no lee el QR.
export const linkParaLeer = (link: string) => link.replace(/^https?:\/\//, "");

// El texto del cartel y de la historia. Si ningún servicio pide seña, no se habla de seña: no es algo que el negocio
// haya cargado.
export const textoDelCartel = (pideSena: boolean) =>
  pideSena ? "Reservá tu turno y dejá la seña desde el celu" : "Reservá tu turno desde el celu";

export const mensajeDeWhatsapp = (nombre: string, link: string) =>
  `¡Hola! Ya podés reservar tu turno en ${nombre} desde el celu: ${link}`;

// Corrección de errores Q (hasta ~25% del código dañado): un cartel de mostrador se raya, se dobla o se mancha. El link
// es corto, así que el QR sigue siendo fácil de leer. Margen blanco de 4 módulos, el que pide el estándar.
const OPCIONES = { errorCorrectionLevel: "Q", margin: 4, color: { dark: "#000000", light: "#ffffff" } } as const;

export const qrEnSvg = (link: string) => QRCode.toString(link, { ...OPCIONES, type: "svg" });

// PNG en alta resolución: 2048 px de lado, para imprimir grande sin que se vea borroso.
export const qrEnPng = (link: string, lado = 2048) => QRCode.toDataURL(link, { ...OPCIONES, width: lado });

export function descargar(nombre: string, href: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = nombre;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

// --- Imagen para historia de Instagram: 1080 × 1920 ---

const ANCHO = 1080;
const ALTO = 1920;
// Los colores del sistema de diseño (diseno.css): marca, fondo, borde y el acento decorativo.
const MARCA = "#5b21b6";
const FONDO = "#f7f5fb";
const BORDE = "#e7e3f0";
const ACENTO = "#ff6b4a";
const FUENTE = '"Encode Sans Variable", ui-sans-serif, system-ui, sans-serif';

function renglones(ctx: CanvasRenderingContext2D, texto: string, ancho: number): string[] {
  const palabras = texto.split(/\s+/).filter(Boolean);
  const lineas: string[] = [];
  let actual = "";
  for (const palabra of palabras) {
    const probar = actual ? `${actual} ${palabra}` : palabra;
    if (ctx.measureText(probar).width <= ancho || !actual) actual = probar;
    else {
      lineas.push(actual);
      actual = palabra;
    }
  }
  if (actual) lineas.push(actual);
  return lineas;
}

// El tamaño de letra más grande (de «desde» para abajo) con el que el texto entra en «maxLineas» renglones.
function ajustar(ctx: CanvasRenderingContext2D, texto: string, peso: number, desde: number, ancho: number, maxLineas: number) {
  for (let tam = desde; tam >= 28; tam -= 4) {
    ctx.font = `${peso} ${tam}px ${FUENTE}`;
    const lineas = renglones(ctx, texto, ancho);
    if (lineas.length <= maxLineas && lineas.every((l) => ctx.measureText(l).width <= ancho)) return { tam, lineas };
  }
  ctx.font = `${peso} 28px ${FUENTE}`;
  return { tam: 28, lineas: renglones(ctx, texto, ancho) };
}

export async function imagenParaHistoria(datos: {
  nombre: string;
  texto: string;
  link: string;
  demo: boolean;
  deprueba: boolean;
}): Promise<string> {
  try {
    await Promise.all([document.fonts.load(`700 80px ${FUENTE}`), document.fonts.load(`500 40px ${FUENTE}`)]);
  } catch {
    // sin la fuente, sale con la del sistema
  }
  const lienzo = document.createElement("canvas");
  lienzo.width = ANCHO;
  lienzo.height = ALTO;
  const ctx = lienzo.getContext("2d");
  if (!ctx) throw new Error("Este navegador no puede armar la imagen.");
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  const margen = 96;
  const util = ANCHO - 2 * margen;

  // Fondo claro, con una banda de marca arriba (el nombre y el texto en blanco) y el QR en una tarjeta blanca.
  ctx.fillStyle = FONDO;
  ctx.fillRect(0, 0, ANCHO, ALTO);

  const titulo = ajustar(ctx, datos.nombre, 700, 92, util, 3);
  const sub = ajustar(ctx, datos.texto, 500, 52, util, 3);
  const escrito = ajustar(ctx, linkParaLeer(datos.link), 600, 40, util, 2);
  const altoTitulo = titulo.lineas.length * titulo.tam * 1.15;
  const altoSub = sub.lineas.length * sub.tam * 1.25;
  const altoLink = escrito.lineas.length * escrito.tam * 1.3;
  // Arriba, lugar para la franja de prueba; abajo, para la del demo. El QR toma lo que queda (entre 560 y 760).
  const arriba = datos.deprueba ? 120 : 0;
  const abajo = datos.demo ? 200 : 110;
  const altoBanda = 150 + altoTitulo + 28 + altoSub + 90;
  const lado = Math.max(560, Math.min(760, ALTO - arriba - altoBanda - 14 - 80 - 40 - 60 - altoLink - abajo));

  ctx.fillStyle = MARCA;
  ctx.fillRect(0, arriba, ANCHO, altoBanda);
  // El acento, solo decorativo: una línea al pie de la banda.
  ctx.fillStyle = ACENTO;
  ctx.fillRect(0, arriba + altoBanda, ANCHO, 14);

  let y = arriba + 150;
  ctx.fillStyle = "#ffffff";
  ctx.font = `700 ${titulo.tam}px ${FUENTE}`;
  for (const linea of titulo.lineas) {
    y += titulo.tam;
    ctx.fillText(linea, ANCHO / 2, y);
    y += titulo.tam * 0.15;
  }
  y += 28;
  ctx.font = `500 ${sub.tam}px ${FUENTE}`;
  for (const linea of sub.lineas) {
    y += sub.tam;
    ctx.fillText(linea, ANCHO / 2, y);
    y += sub.tam * 0.25;
  }

  // El QR en una tarjeta blanca con borde: el margen blanco del propio QR queda adentro.
  const tarjeta = { x: (ANCHO - lado) / 2, y: arriba + altoBanda + 14 + 80 + 20 };
  ctx.fillStyle = "#ffffff";
  ctx.strokeStyle = BORDE;
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.roundRect(tarjeta.x - 20, tarjeta.y - 20, lado + 40, lado + 40, 40);
  ctx.fill();
  ctx.stroke();
  const qr = document.createElement("canvas");
  await QRCode.toCanvas(qr, datos.link, { ...OPCIONES, width: lado });
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(qr, tarjeta.x, tarjeta.y, lado, lado);

  y = tarjeta.y + lado + 20 + 60;
  ctx.fillStyle = MARCA;
  ctx.font = `600 ${escrito.tam}px ${FUENTE}`;
  for (const linea of escrito.lineas) {
    y += escrito.tam;
    ctx.fillText(linea, ANCHO / 2, y);
    y += escrito.tam * 0.3;
  }
  if (datos.demo) {
    // El aviso de demo en su propia franja, con letra tan grande como el link: nunca más chico.
    ctx.fillStyle = "#fef3c7";
    ctx.fillRect(0, ALTO - 160, ANCHO, 160);
    ctx.fillStyle = "#92400e";
    const aviso = ajustar(ctx, "Negocio de demostración: los datos son inventados.", 700, 40, util, 1);
    ctx.font = `700 ${aviso.tam}px ${FUENTE}`;
    ctx.fillText(aviso.lineas[0], ANCHO / 2, ALTO - 66);
  }
  if (datos.deprueba) {
    // Una franja roja arriba, fuera del QR: que nadie la publique pensando que es la definitiva.
    ctx.fillStyle = "#b91c1c";
    ctx.fillRect(0, 0, ANCHO, 120);
    ctx.fillStyle = "#ffffff";
    ctx.font = `700 42px ${FUENTE}`;
    ctx.fillText("DIRECCIÓN DE PRUEBA: NO LA PUBLIQUES", ANCHO / 2, 78);
  }
  return lienzo.toDataURL("image/png");
}
