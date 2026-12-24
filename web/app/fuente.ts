// Encode Sans (Impallari Type, Rosario) con next/font: el archivo sale del paquete que ya estaba instalado y se sirve
// desde el sitio, sin pedirle nada a Google. Tiene dos ejes: peso, de 300 a 900, y ancho, de 100 a 125.
// El ancho se pide con font-variation-settings ("wdth"), no con font-stretch: con Turbopack, next/font no escribe el
// rango de ancho en el @font-face (ignora «declarations») y font-stretch quedaría clavado en 100%.
// Las letras que no usa el castellano (latin-ext) están en globals.css, que las baja solo si la página las tiene.
import localFont from "next/font/local";

export const encodeSans = localFont({
  src: "../node_modules/@fontsource-variable/encode-sans/files/encode-sans-latin-wdth-normal.woff2",
  weight: "300 900",
  style: "normal",
  display: "swap",
  variable: "--fuente-encode",
});
