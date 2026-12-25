// Prueba de la entrada al panel (/admin) ya compilada (out/) en un Chromium de verdad, con la API simulada: clave mala,
// frenado por intentos fallidos, sin conexión y clave buena. No abre la red.
//
// Uso (desde web/, después de npm run build): node scripts/probar-acceso.mjs
// Playwright no está en package.json: se usa el que haya instalado (npm i --no-save playwright, o PLAYWRIGHT=/ruta).

import { readFile, stat } from "node:fs/promises";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../out");
const TIPOS = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
const BUENA = "clave-buena-de-prueba";
const FRENADO = "Hubo demasiados intentos con una clave equivocada. Esperá 12 minutos y probá de nuevo.";

const { chromium } = process.env.PLAYWRIGHT ? createRequire(import.meta.url)(process.env.PLAYWRIGHT) : await import("playwright");

const servidor = http.createServer(async (pedido, respuesta) => {
  let archivo = path.join(OUT, decodeURIComponent(new URL(pedido.url, "http://x").pathname));
  if (!archivo.startsWith(OUT)) return respuesta.writeHead(403).end();
  try {
    if ((await stat(archivo)).isDirectory()) archivo = path.join(archivo, "index.html");
    const cuerpo = await readFile(archivo);
    respuesta.writeHead(200, { "content-type": TIPOS[path.extname(archivo)] ?? "application/octet-stream" }).end(cuerpo);
  } catch {
    respuesta.writeHead(404).end();
  }
});
await new Promise((listo) => servidor.listen(0, "127.0.0.1", listo));
const base = `http://127.0.0.1:${servidor.address().port}`;

const cierto = (bien, que) => {
  if (!bien) throw new Error(que);
};
const guardada = (pagina) => pagina.evaluate(() => Object.values(localStorage).join("|"));

const pruebas = [
  ["una clave mala dice «Clave incorrecta.» y no queda guardada", async ({ pagina, probar }) => {
    await probar("mala");
    await pagina.getByText("Clave incorrecta.", { exact: true }).waitFor();
    cierto((await guardada(pagina)) === "", "quedó guardada la clave mala");
  }],
  ["frenado, muestra cuánto hay que esperar y no dice que la clave está mal", async ({ pagina, api, probar }) => {
    api.acceso = [429, { detail: FRENADO }];
    await probar(BUENA);
    await pagina.getByText(FRENADO).waitFor();
    cierto((await pagina.getByText("Clave incorrecta").count()) === 0, "dice que la clave es incorrecta");
    cierto((await guardada(pagina)) === "", "quedó guardada una clave sin comprobar");
  }],
  ["frenado al abrir con la clave ya guardada: avisa, no la borra, y al volver a cargar entra", async ({ pagina, api, probar }) => {
    await probar(BUENA);
    await pagina.getByPlaceholder("Clave").waitFor({ state: "detached" });
    api.acceso = [429, { detail: FRENADO }];
    await pagina.reload();
    await pagina.getByText(FRENADO).waitFor();
    cierto((await guardada(pagina)) === BUENA, "se borró la clave guardada");
    api.acceso = null;
    await pagina.reload();
    await pagina.getByText("Cargando…").waitFor({ state: "detached" });
    cierto((await pagina.getByPlaceholder("Clave").count()) === 0, "no entró con la clave guardada");
  }],
  ["sin conexión no dice que la clave está mal", async ({ pagina, api, probar }) => {
    api.acceso = "cortado";
    await probar(BUENA);
    await pagina.getByText("No se pudo conectar con la API. Probá de nuevo en un minuto.").waitFor();
    cierto((await pagina.getByText("Clave incorrecta").count()) === 0, "dice que la clave es incorrecta");
  }],
];

const navegador = await chromium.launch();
let fallaron = 0;
for (const [nombre, hacer] of pruebas) {
  const contexto = await navegador.newContext({ viewport: { width: 390, height: 844 } });
  contexto.setDefaultTimeout(15000);
  const api = { acceso: null };
  await contexto.route((url) => !url.href.startsWith(base), (ruta) => {
    const pedido = ruta.request();
    const cabeceras = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };
    const responder = (status, cuerpo) => ruta.fulfill({ status, headers: cabeceras, contentType: "application/json", body: JSON.stringify(cuerpo) });
    if (pedido.method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: cabeceras });
    const camino = new URL(pedido.url()).pathname;
    if (camino === "/api/salud") return responder(200, { ok: true, modo: "demo", pide_clave: true });
    if (camino === "/api/acceso") {
      if (api.acceso === "cortado") return ruta.abort();
      if (api.acceso) return responder(...api.acceso);
      return pedido.headers()["x-clave"] === BUENA ? responder(200, { ok: true }) : responder(401, { detail: "Clave incorrecta" });
    }
    return responder(200, []);
  });
  const pagina = await contexto.newPage();
  const probar = async (clave) => {
    await pagina.getByPlaceholder("Clave").fill(clave);
    await pagina.getByRole("button", { name: "Entrar" }).click();
  };
  try {
    await pagina.goto(`${base}/admin/`);
    await hacer({ pagina, api, probar });
    console.log(`✔ ${nombre}`);
  } catch (error) {
    fallaron++;
    console.error(`✘ ${nombre}\n    ${error.message.split("\n")[0]}`);
  }
  await contexto.close();
}
await navegador.close();
servidor.close();
console.log(fallaron ? `Fallaron ${fallaron} de ${pruebas.length}` : `La entrada al panel está bien: ${pruebas.length} pruebas`);
process.exit(fallaron ? 1 : 0);
