// Prueba del codificador de QR de la portada (lib/qr.ts) contra dibujos de referencia (scripts/qr-esperados.json), hechos
// con una librería de QR aparte y leídos con un lector: si el nuestro dibuja lo mismo, el código se lee.
// Es .mjs a propósito: fuera del tsconfig, para no romper npm run build. No abre la red ni necesita compilar.
//
// Uso (desde web/, Node 22 o más nuevo):
//   node --experimental-strip-types scripts/probar-qr.mjs
import { readFile } from "node:fs/promises";

// El aviso de Node por importar un .ts sin "type": "module" no es de esta prueba.
process.removeAllListeners("warning");

const { qr, trazoQr } = await import("../lib/qr.ts");
const esperados = JSON.parse(await readFile(new URL("./qr-esperados.json", import.meta.url), "utf8"));

const fallas = [];
const controlar = (bien, falla) => bien || fallas.push(falla);
const enHexa = (matriz) =>
  matriz.map((fila) => BigInt(`0b${fila.map((v) => (v ? 1 : 0)).join("")}`).toString(16).padStart(Math.ceil(fila.length / 4), "0"));

for (const [texto, filas] of Object.entries(esperados)) {
  const matriz = qr(texto);
  const nombre = `«${texto.slice(0, 44)}»`;
  if (!matriz) {
    fallas.push(`${nombre}: no dibujó nada`);
    continue;
  }
  controlar(matriz.length === filas.length && matriz.every((f) => f.length === filas.length), `${nombre}: mide ${matriz.length} y tenía que medir ${filas.length}`);
  controlar(JSON.stringify(enHexa(matriz)) === JSON.stringify(filas), `${nombre}: el dibujo no es el de referencia`);

  // El trazo del SVG pinta exactamente los módulos oscuros: «M x y h largo v1 H x z» por cada tira horizontal.
  const pintados = matriz.map((f) => f.map(() => false));
  for (const [, x, y, largo] of trazoQr(matriz).matchAll(/M(\d+) (\d+)h(\d+)v1H\d+z/g)) {
    for (let i = 0; i < Number(largo); i++) pintados[Number(y)][Number(x) + i] = true;
  }
  controlar(JSON.stringify(pintados) === JSON.stringify(matriz), `${nombre}: el trazo del SVG no pinta los mismos módulos`);
}

// Más de 106 bytes no entra en lo que dibuja la portada (hasta la versión 6, corrección M): no hay QR, en vez de uno roto.
controlar(qr("x".repeat(106)) !== null, "106 bytes tenían que entrar");
controlar(qr("x".repeat(107)) === null, "107 bytes no tenían que entrar");
controlar(qr("ñ".repeat(54)) === null, "108 bytes en 54 letras no tenían que entrar: se cuentan bytes, no letras");

for (const falla of fallas) console.error(`✘ ${falla}`);
console.log(fallas.length ? `Fallaron ${fallas.length}` : `Los QR están bien (${Object.keys(esperados).length} dibujos de referencia)`);
process.exit(fallas.length ? 1 : 0);
