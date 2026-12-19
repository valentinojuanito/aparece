// Graba el video del demo en un celular (390×844): una persona reserva «Limpieza» en el Consultorio Demo desde el QR
// (via=qr) como «Juana Prueba», y la agenda del negocio la muestra sola, sin recargar. Corre contra la API LOCAL de
// verdad (nada interceptado): sirve también de prueba de punta a punta. Si la reserva tarda más de 20 segundos en
// aparecer en la agenda, falla. Es .mjs a propósito: fuera del tsconfig, para no romper npm run build.
//
// Antes, en otra terminal (desde api/):
//   python -m app.reservas.semilla
//   uvicorn app.main:app --port 8000
// Y en web/: npm run build (con NEXT_PUBLIC_RESERVAS_API_URL=http://localhost:8000, o sin definir).
// Después, desde web/:
//   node scripts/grabar-demo.mjs
//
// El video queda en web/videos/ (fuera de git: está en .gitignore), como demo-agenda-AAAA-MM-DD-HHMM.webm.
// Variables: API (por defecto http://localhost:8000), NEGOCIO (consultorio-demo), SERVICIO (Limpieza),
// VIDEOS (carpeta), PLAYWRIGHT y CHROMIUM como en probar-reservas.mjs. Con SIN_HORARIO=omitir (lo usa la CI), si el
// demo no tiene horarios hoy ni mañana (el sábado a la tarde y el domingo) avisa y termina bien, sin grabar.
//
// Nunca contra la API de Render ni con un negocio real: es una reserva de prueba de verdad en la base que use la API.

import { mkdir, readFile, rename, stat } from "node:fs/promises";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const aca = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(aca, "../out");
const API = (process.env.API ?? "http://localhost:8000").replace(/\/+$/, "");
const NEGOCIO = process.env.NEGOCIO ?? "consultorio-demo";
const SERVICIO = process.env.SERVICIO ?? "Limpieza";
const VIDEOS = path.resolve(process.env.VIDEOS ?? path.join(aca, "../videos"));
const TOPE_MS = 20_000;
const TAMANO = { width: 390, height: 844 };

if (!/^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(API)) {
  console.error(`API tiene que ser local (localhost o 127.0.0.1): ${API}`);
  process.exit(1);
}

async function cargarPlaywright() {
  if (process.env.PLAYWRIGHT) return createRequire(import.meta.url)(process.env.PLAYWRIGHT);
  try {
    return await import("playwright");
  } catch {
    throw new Error("Falta Playwright: npm i --no-save playwright, o PLAYWRIGHT=/ruta/a/node_modules/playwright");
  }
}

const TIPOS = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".txt": "text/plain",
  ".woff2": "font/woff2" };

// out/ en http://localhost:3000, que es el origen que la API acepta por defecto (CORS_ORIGINS).
function servir() {
  const servidor = http.createServer(async (pedido, respuesta) => {
    const ruta = decodeURIComponent(new URL(pedido.url, "http://x").pathname);
    let archivo = path.join(OUT, ruta);
    if (!archivo.startsWith(OUT)) return respuesta.writeHead(403).end();
    try {
      if ((await stat(archivo)).isDirectory()) archivo = path.join(archivo, "index.html");
      const cuerpo = await readFile(archivo);
      respuesta.writeHead(200, { "content-type": TIPOS[path.extname(archivo)] ?? "application/octet-stream" });
      respuesta.end(cuerpo);
    } catch {
      respuesta.writeHead(404, { "content-type": "text/plain" }).end("no está");
    }
  });
  return new Promise((listo, falla) => {
    servidor.once("error", falla);
    servidor.listen(3000, "localhost", () => listo(servidor));
  });
}

// La agenda muestra hoy y mañana: el primer horario libre tiene que caer ahí (un sábado a la tarde, el próximo es el
// lunes). Lo pregunta a la API antes de grabar, para no grabar un video que no muestra nada.
async function hayHorarioHoyOManana() {
  const leer = async (ruta) => {
    const r = await fetch(`${API}/api/reservas${ruta}`);
    if (!r.ok) throw new Error(`${ruta} respondió ${r.status}`);
    return r.json();
  };
  const ficha = await leer(`/negocios/${NEGOCIO}/servicios`);
  const servicio = ficha.servicios.find((s) => s.nombre.includes(SERVICIO));
  if (!servicio) throw new Error(`${NEGOCIO} no tiene un servicio «${SERVICIO}».`);
  const libres = await leer(`/negocios/${NEGOCIO}/horarios?servicio_id=${servicio.servicio_id}`);
  const primero = libres.horarios[0];
  const manana = new Date(`${libres.hoy}T12:00:00-03:00`);
  manana.setUTCDate(manana.getUTCDate() + 1);
  if (!primero || primero.inicio.slice(0, 10) > manana.toISOString().slice(0, 10)) {
    throw new SinHorario(`El primer horario libre de «${SERVICIO}» es ${primero ? primero.inicio.slice(0, 16) : "ninguno"}: la ` +
      "agenda muestra solo hoy y mañana. Grabá otro día (no el sábado a la tarde) o con otro NEGOCIO.");
  }
}

class SinHorario extends Error {}

const pausa = (ms) => new Promise((listo) => setTimeout(listo, ms));

async function main() {
  try {
    const salud = await fetch(`${API}/api/reservas/salud`);
    if (!salud.ok) throw new Error(`salud respondió ${salud.status}`);
  } catch (e) {
    throw new Error(`No responde la API en ${API} (${e.message}). ¿Corriste uvicorn y la semilla?`);
  }
  await stat(path.join(OUT, "reservar", "agenda", "index.html")).catch(() => {
    throw new Error("Falta out/reservar/agenda: corré npm run build en web/.");
  });
  await mkdir(VIDEOS, { recursive: true });
  await hayHorarioHoyOManana();

  const { chromium } = await cargarPlaywright();
  const servidor = await servir();
  const navegador = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
  const contexto = await navegador.newContext({
    viewport: TAMANO,
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    locale: "es-AR",
    timezoneId: "America/Argentina/Buenos_Aires",
    recordVideo: { dir: VIDEOS, size: TAMANO },
  });
  const pagina = await contexto.newPage();
  const web = "http://localhost:3000";
  // Otra agenda abierta desde antes, en otro contexto (sin grabar): la reserva tiene que aparecer sola, sin recargar,
  // en menos de 20 segundos (se actualiza cada 15).
  const mostrador = await navegador.newContext({ viewport: TAMANO, locale: "es-AR" });
  const agendaAbierta = await mostrador.newPage();
  await agendaAbierta.goto(`${web}/reservar/agenda/?n=${NEGOCIO}`);
  await agendaAbierta.getByText(/^Actualizada a las/).waitFor({ timeout: 60_000 });
  const turnoEn = (p) => p.locator("li").filter({ hasText: SERVICIO }).filter({ hasText: "J." }).filter({ hasText: "QR" });
  const antes = await turnoEn(agendaAbierta).count();
  try {
    // 1. La persona llega por el QR y reserva.
    await pagina.goto(`${web}/reservar/?n=${NEGOCIO}&via=qr`);
    await pagina.getByText(/Negocio de demostración/).first().waitFor({ timeout: 60_000 });
    await pausa(1200);
    await pagina.getByRole("button", { name: new RegExp(SERVICIO) }).first().click();
    const horario = pagina.getByRole("button", { name: /^\d{2}:\d{2},/ }).first();
    await horario.waitFor({ timeout: 30_000 });
    await pausa(800);
    await horario.click();
    await pagina.getByLabel("Nombre y apellido").pressSequentially("Juana Prueba", { delay: 60 });
    // Un teléfono distinto en cada corrida: con el mismo nombre y teléfono, el demo acepta hasta 5 reservas por delante.
    const telefono = `221 555-${String(Math.floor(Math.random() * 10000)).padStart(4, "0")}`;
    await pagina.getByLabel("Teléfono (con característica)").pressSequentially(telefono, { delay: 60 });
    await pausa(500);
    await pagina.getByRole("button", { name: "Reservar el turno", exact: true }).click();
    await pagina.getByText(/^(Reserva de prueba registrada|Turno confirmado)$/).first().waitFor({ timeout: 30_000 });
    const reservada = Date.now();
    await pausa(1500);

    // 2. La agenda que ya estaba abierta la muestra sola, sin recargar.
    await agendaAbierta.waitForFunction(
      ({ antes, servicio }) =>
        [...document.querySelectorAll("li")].filter((li) =>
          ["J.", "QR", servicio].every((t) => li.textContent?.includes(t))).length > antes,
      { antes, servicio: SERVICIO },
      { timeout: TOPE_MS, polling: 250 },
    );
    const segundos = (Date.now() - reservada) / 1000;
    if (segundos > TOPE_MS / 1000) throw new Error(`La reserva tardó ${segundos.toFixed(1)} s en verse en la agenda.`);
    console.log(`✔ La agenda abierta mostró la reserva sola a los ${segundos.toFixed(1)} s.`);

    // 3. En el video: la agenda del negocio, sin clave (es el demo).
    await pagina.goto(`${web}/reservar/agenda/?n=${NEGOCIO}`);
    const turno = turnoEn(pagina).last();
    await turno.waitFor({ timeout: TOPE_MS });
    await turno.scrollIntoViewIfNeeded();
    await pausa(3000);
  } catch (e) {
    await pagina.screenshot({ path: path.join(VIDEOS, "falla.png"), fullPage: true }).catch(() => {});
    throw e;
  } finally {
    const video = pagina.video();
    await contexto.close();
    await mostrador.close();
    await navegador.close();
    servidor.close();
    if (video) {
      const ahora = new Date().toISOString().slice(0, 16).replace("T", "-").replace(":", "");
      const destino = path.join(VIDEOS, `demo-agenda-${ahora}.webm`);
      await rename(await video.path(), destino);
      console.log(`Video: ${destino}`);
    }
  }
}

main().catch((e) => {
  if (e instanceof SinHorario && process.env.SIN_HORARIO === "omitir") {
    console.log(`::notice::Grabación omitida: ${e.message}`);
    process.exit(0);
  }
  console.error(`✘ ${e.message}`);
  process.exit(1);
});
