// Mide la fluidez del inicio de la portada: baja parejo por todo el recorrido con la CPU cuatro veces más lenta y
// cuenta cuánto tarda cada cuadro. No es parte del CI (los tiempos dependen de la máquina): se corre a mano después
// de `npm run build`.
//
//   PLAYWRIGHT=/ruta/a/playwright node scripts/medir-fluidez.mjs
//
// Lo esperado: la mayoría de los cuadros en menos de 20 ms y ninguno de más de 100.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT || "playwright");
const SALIDA = path.join(import.meta.dirname, "..", "out");
const TIPOS = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".png": "image/png", ".svg": "image/svg+xml", ".json": "application/json" };

const servidor = http.createServer((pedido, respuesta) => {
  let archivo = path.join(SALIDA, decodeURIComponent(new URL(pedido.url, "http://x").pathname));
  if (!archivo.startsWith(SALIDA)) return respuesta.writeHead(403).end();
  if (fs.existsSync(archivo) && fs.statSync(archivo).isDirectory()) archivo = path.join(archivo, "index.html");
  if (!fs.existsSync(archivo)) return respuesta.writeHead(404).end();
  respuesta.writeHead(200, { "content-type": TIPOS[path.extname(archivo)] || "application/octet-stream" });
  fs.createReadStream(archivo).pipe(respuesta);
});
await new Promise((listo) => servidor.listen(0, "127.0.0.1", listo));
const base = `http://127.0.0.1:${servidor.address().port}/`;

const VISTAS = [
  { nombre: "compu 1280x800", opciones: { viewport: { width: 1280, height: 800 } }, con: "mouse" },
  { nombre: "celular 390x844", opciones: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 3 }, con: "touch" },
  { nombre: "celular 360x640", opciones: { viewport: { width: 360, height: 640 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 }, con: "touch" },
];
const FRENO = Number(process.env.FRENO || 4);
const VUELTAS = Number(process.env.VUELTAS || 3);

const navegador = await chromium.launch();
let bien = true;
for (const { nombre, opciones, con } of VISTAS) {
  const todos = [];
  for (let vuelta = 0; vuelta < VUELTAS; vuelta++) {
    const contexto = await navegador.newContext(opciones);
    const pagina = await contexto.newPage();
    await pagina.goto(base, { waitUntil: "networkidle" });
    await pagina.evaluate(() => document.fonts.ready);
    const cdp = await contexto.newCDPSession(pagina);
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: FRENO });
    const recorrido = await pagina.evaluate(() => document.querySelector(".p-ini").offsetHeight - window.innerHeight);
    // Se anota cada cuadro mientras dura la bajada.
    await pagina.evaluate(() => {
      window.cuadros = [];
      let antes = performance.now();
      const anotar = (ahora) => {
        window.cuadros.push(ahora - antes);
        antes = ahora;
        window.anotando = requestAnimationFrame(anotar);
      };
      window.anotando = requestAnimationFrame(anotar);
    });
    const { width: ancho, height: alto } = opciones.viewport;
    if (con === "mouse") {
      await cdp.send("Input.synthesizeScrollGesture", { x: ancho / 2, y: alto / 2, yDistance: -recorrido, speed: 500, gestureSourceType: "mouse" });
    } else {
      // Con el dedo: se apoya abajo, se arrastra parejo hacia arriba (unos 500 px por segundo) y se suelta, las veces
      // que haga falta. Al soltar, la página sigue un poco sola, como en un celular.
      const toque = (type, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: y === undefined ? [] : [{ x: ancho / 2, y }] });
      for (let pasada = 0; pasada < 12 && (await pagina.evaluate(() => window.scrollY)) < recorrido; pasada++) {
        await toque("touchStart", alto * 0.8);
        for (let y = alto * 0.8; y > alto * 0.25; y -= 8) {
          await toque("touchMove", y);
          await pagina.waitForTimeout(16);
        }
        await toque("touchEnd");
        await pagina.waitForTimeout(350);
      }
    }
    const { cuadros, llego } = await pagina.evaluate(() => {
      cancelAnimationFrame(window.anotando);
      return { cuadros: window.cuadros.slice(1), llego: window.scrollY };
    });
    if (llego < recorrido * 0.95) throw new Error(`${nombre}: la bajada quedó en ${llego} de ${recorrido} px`);
    todos.push(...cuadros);
    await contexto.close();
  }
  const orden = [...todos].sort((a, b) => a - b);
  const parte = (p) => orden[Math.min(orden.length - 1, Math.floor(orden.length * p))];
  const rapidos = todos.filter((c) => c < 20).length / todos.length;
  const peor = orden.at(-1);
  if (rapidos <= 0.5 || peor > 100) bien = false;
  console.log(`${nombre}, CPU ${FRENO} veces más lenta, ${VUELTAS} bajadas, ${todos.length} cuadros: ${(rapidos * 100).toFixed(1)}% en menos de 20 ms; ` +
    `mediana ${parte(0.5).toFixed(1)} ms, 95% en ${parte(0.95).toFixed(1)} ms o menos, el peor ${peor.toFixed(1)} ms`);
}
await navegador.close();
servidor.close();
if (!bien) {
  console.error("No llega: la mayoría de los cuadros tiene que tardar menos de 20 ms y ninguno más de 100.");
  process.exit(1);
}
