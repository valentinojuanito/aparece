// Controla el sistema de diseño de las pantallas de reservas (app/reservar/_lib/diseno.css):
//  1. Que cada par de texto y fondo tenga contraste 4,5:1 como mínimo (WCAG AA), y los bordes de lo que se toca, 3:1.
//  2. Que en las pantallas del módulo no haya letra de menos de 13 px.
//  3. Que el acento (--r-acento) no se use para texto: es solo decorativo.
//  4. Que las pantallas no usen grises de Tailwind que no llegan a 4,5:1 sobre blanco (slate-400 y más claros).
//
// Uso (desde web/): node scripts/contraste.mjs. Sale con 1 si algo no cumple. No necesita nada instalado.
import { readFile, readdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CSS = path.join(WEB, "app/reservar/_lib/diseno.css");
const CARPETAS = ["app/reservar", "app/turnos", "app/admin/reservas"].map((c) => path.join(WEB, c));

const css = await readFile(CSS, "utf8");
const colores = Object.fromEntries([...css.matchAll(/--r-([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [m[1], m[2]]));
colores.blanco = "#ffffff";

// [texto, fondo, mínimo]
const PARES = [
  ...["fondo", "tarjeta", "marca-suave", "neutro-fondo", "ocupado-fondo"].flatMap((f) => [["texto", f, 4.5], ["texto-2", f, 4.5]]),
  ["marca", "tarjeta", 4.5],
  ["marca", "fondo", 4.5],
  ["marca", "marca-suave", 4.5],
  ["blanco", "marca", 4.5],
  ["blanco", "marca-hover", 4.5],
  ["blanco", "error", 4.5],
  ["ok", "ok-fondo", 4.5],
  ["ok", "tarjeta", 4.5],
  ["sena", "sena-fondo", 4.5],
  ["sena", "tarjeta", 4.5],
  ["error", "error-fondo", 4.5],
  ["error", "tarjeta", 4.5],
  ["neutro", "neutro-fondo", 4.5],
  ["neutro", "tarjeta", 4.5],
  ["marca", "sena-fondo", 4.5],
  ["ocupado", "ocupado-fondo", 4.5],
  ["ocupado", "tarjeta", 4.5],
  ["marca", "ocupado-fondo", 4.5],
  // Lo que no es texto pero hay que ver (WCAG 1.4.11): el borde de campos y píldoras.
  ["borde-campo", "tarjeta", 3],
  ["borde-campo", "fondo", 3],
];

function luminancia(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contraste(a, b) {
  const [l1, l2] = [luminancia(a), luminancia(b)].sort((x, y) => y - x);
  return (l1 + 0.05) / (l2 + 0.05);
}

const fallas = [];
for (const [texto, fondo, minimo] of PARES) {
  if (!colores[texto] || !colores[fondo]) {
    fallas.push(`falta el color --r-${!colores[texto] ? texto : fondo} en diseno.css`);
    continue;
  }
  const c = contraste(colores[texto], colores[fondo]);
  const linea = `${texto} (${colores[texto]}) sobre ${fondo} (${colores[fondo]}): ${c.toFixed(2)}:1`;
  if (c < minimo) fallas.push(`${linea}, pide ${minimo}:1`);
  else console.log(`✔ ${linea}`);
}

async function archivos(carpeta) {
  const salida = [];
  for (const e of await readdir(carpeta, { withFileTypes: true })) {
    const p = path.join(carpeta, e.name);
    if (e.isDirectory()) salida.push(...(await archivos(p)));
    else if (/\.(tsx?|css)$/.test(e.name)) salida.push(p);
  }
  return salida;
}

for (const archivo of (await Promise.all(CARPETAS.map(archivos))).flat()) {
  const corto = path.relative(WEB, archivo);
  const lineas = (await readFile(archivo, "utf8")).split("\n");
  lineas.forEach((linea, i) => {
    const donde = `${corto}:${i + 1}`;
    for (const m of linea.matchAll(/text-\[(\d+(?:\.\d+)?)px\]/g)) {
      if (Number(m[1]) < 13) fallas.push(`${donde}: letra de ${m[1]} px (el mínimo es 13)`);
    }
    if (/(?:^|[\s"'`])text-xs(?:[\s"'`]|$)/.test(linea)) fallas.push(`${donde}: text-xs es de 12 px (el mínimo es 13)`);
    if (/font-size:\s*(\d+(?:\.\d+)?)px/.test(linea)) {
      const px = Number(linea.match(/font-size:\s*(\d+(?:\.\d+)?)px/)[1]);
      if (px < 13) fallas.push(`${donde}: font-size de ${px} px (el mínimo es 13)`);
    }
    if (/text-\(--r-acento\)|color:\s*var\(--r-acento\)/.test(linea)) fallas.push(`${donde}: el acento no va en texto`);
    if (/text-(slate|gray|zinc|neutral|stone)-(50|100|200|300|400)\b/.test(linea)) {
      fallas.push(`${donde}: ${linea.match(/text-(slate|gray|zinc|neutral|stone)-\d+/)[0]} no llega a 4,5:1 sobre blanco`);
    }
  });
}

if (fallas.length) {
  console.error(`\n✘ ${fallas.length} cosa(s) para arreglar:\n- ${fallas.join("\n- ")}`);
  process.exit(1);
}
console.log("\nContraste y tamaños: todo bien.");
