// Captura todo lo que el dueño de un consultorio ve en la demo, en un celular (390×844) y en una compu (1280×800), contra
// la API LOCAL de verdad y la build local, con los 4 negocios de demostración. De paso revisa cada pantalla: textos
// técnicos, montos sin punto de miles, scroll horizontal, toques de menos de 44 px y que un demo diga que es un demo. Si
// algo no cumple, lo lista y termina con error. Es .mjs a propósito: fuera del tsconfig, para no romper npm run build.
//
// Antes, en otra terminal (desde api/), con una base nueva para que las capturas salgan siempre parecidas:
//   export DATABASE_URL=sqlite:////tmp/capturas.db ADMIN_CLAVE=una-clave-inventada-de-32-caracteres-o-mas
//   python -m app.reservas.semilla
//   uvicorn app.main:app --port 8000
// Y en web/: npm run build (con NEXT_PUBLIC_RESERVAS_API_URL=http://localhost:8000, o sin definir).
// Después, desde web/, con la misma clave (inventada: abre solo esa API local):
//   CLAVE_PANEL=una-clave-inventada-de-32-caracteres-o-mas node scripts/capturas-demo.mjs
//
// Las capturas quedan en docs/reservas/capturas/ como NN-pantalla-celular.jpg y NN-pantalla-compu.jpg.
// Variables: API (http://localhost:8000), CAPTURAS (carpeta), SOLO (un texto: guarda solo las que lo tienen en el
// nombre; el recorrido se hace entero igual), PLAYWRIGHT y CHROMIUM como en probar-reservas.mjs.
//
// Casi nada está interceptado: las reservas, los bloqueos, los cierres y el alta se hacen de verdad en la base local. Hay
// dos cosas que no se pueden esperar en una corrida y se arman sobre la respuesta de la API: un turno que ya terminó (para
// «Vino» y «Faltó») y la API que tarda en despertar.
//
// Nunca contra la API de Render ni con un negocio real: hace reservas y un alta de verdad en la base que use la API.

import { access, mkdir, readFile, stat } from "node:fs/promises";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const aca = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(aca, "../out");
const API = (process.env.API ?? "http://localhost:8000").replace(/\/+$/, "");
const CLAVE = process.env.CLAVE_PANEL ?? "";
const CAPTURAS = path.resolve(process.env.CAPTURAS ?? path.join(aca, "../../docs/reservas/capturas"));
const WEB = "http://localhost:3000"; // el origen que la API acepta por defecto (CORS_ORIGINS)
const DEMO = "consultorio-demo";
const CELULAR = { width: 390, height: 844 };
const COMPU = { width: 1280, height: 800 };

if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(API)) {
  console.error(`API tiene que ser local (localhost o 127.0.0.1): ${API}`);
  process.exit(1);
}
if (!CLAVE) {
  console.error("Falta CLAVE_PANEL: la ADMIN_CLAVE (inventada) con la que levantaste la API local.");
  process.exit(1);
}

async function cargarPlaywright() {
  const pedir = createRequire(import.meta.url);
  if (process.env.PLAYWRIGHT) return pedir(process.env.PLAYWRIGHT);
  try {
    return await import("playwright");
  } catch {
    try {
      return pedir("playwright"); // instalado global (NODE_PATH)
    } catch {
      throw new Error("Falta Playwright: npm i --no-save playwright, o PLAYWRIGHT=/ruta/a/node_modules/playwright");
    }
  }
}

const TIPOS = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".txt": "text/plain",
  ".woff2": "font/woff2" };

// out/ como el Static Site de Render: lo que no existe responde 404 con out/404.html.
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
      const noEsta = await readFile(path.join(OUT, "404.html")).catch(() => "no está");
      respuesta.writeHead(404, { "content-type": "text/html" }).end(noEsta);
    }
  });
  return new Promise((listo, falla) => {
    servidor.once("error", falla);
    servidor.listen(3000, "localhost", () => listo(servidor));
  });
}

// --- La API, sin navegador: para dejar la agenda con turnos como los de un día cualquiera ---

async function api(ruta, { cuerpo, encabezados = {}, metodo } = {}) {
  const r = await fetch(`${API}/api/reservas${ruta}`, {
    method: metodo ?? (cuerpo === undefined ? "GET" : "POST"),
    headers: { ...(cuerpo === undefined ? {} : { "Content-Type": "application/json" }), ...encabezados },
    body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
  });
  if (!r.ok) throw new Error(`${ruta} respondió ${r.status}: ${(await r.text()).slice(0, 200)}`);
  return r.status === 204 ? null : r.json();
}

const horarios = async (servicio, desde) =>
  (await api(`/negocios/${DEMO}/horarios?servicio_id=${servicio}${desde ? `&desde=${desde}` : ""}`)).horarios;

let telefonos = 1000;
// Lo mismo que hace la página: el horario, los datos y de qué link llegó.
async function reservar(servicio, nombre, via, cual = 0) {
  const libres = await horarios(servicio);
  const { politica } = await api(`/negocios/${DEMO}/servicios`);
  return api("/reservas", { cuerpo: {
    horario_id: libres[Math.min(cual, libres.length - 1)].horario_id, nombre, telefono: `221 555-${++telefonos}`,
    via, politica_version: politica.version,
  } });
}

// Como un asistente: por /mcp, así en la agenda dice «Claude».
async function reservarPorClaude(servicio, nombre, cual) {
  const libres = await horarios(servicio);
  const r = await fetch(`${API}/mcp`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream", "User-Agent": "Claude-User" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "reservar", arguments: {
      horario_id: libres[Math.min(cual, libres.length - 1)].horario_id, nombre, telefono: `221 555-${++telefonos}` } } }),
  });
  const { result } = await r.json();
  if (!r.ok || result?.isError) throw new Error(`Claude no pudo reservar: ${JSON.stringify(result).slice(0, 200)}`);
}

// --- Capturar y revisar ---

const problemas = [];
let hechas = 0;

// Corre adentro de la página. Devuelve lo que no cumple, en castellano.
function revisar({ demo }) {
  const fallas = [];
  // Sin los links que se copian: ahí las direcciones van tal cual.
  const texto = document.body.innerText.replace(/\S*localhost:\d+\S*/g, "");
  for (const [que, forma] of [
    ["un texto técnico", /\b(undefined|null|NaN|slots?|recursos?|bloque(o|os|s)?|endpoint|token|MCP|JSON|CSV|uuid|error \d{3}|HTTP)\b|\[object/i],
    ["el nombre de una variable", /\b[A-Z]{2,}_[A-Z_]+\b/],
    ["un número interno", /\b[0-9a-f]{20,}\b/],
    ["un monto sin punto de miles", /\$\s?\d{4,}/],
    ["una fecha como la guarda la máquina", /\b20\d\d-\d\d-\d\d\b/],
  ]) {
    const m = forma.exec(texto);
    if (m) fallas.push(`${que}: «${texto.slice(Math.max(0, m.index - 30), m.index + 40).replace(/\s+/g, " ")}»`);
  }
  const ancho = document.documentElement;
  if (ancho.scrollWidth > ancho.clientWidth + 1) fallas.push(`scroll horizontal: ${ancho.scrollWidth} en ${ancho.clientWidth} px`);
  for (const e of document.querySelectorAll("button, a[href], summary, select, input:not([type=hidden])")) {
    const c = e.getBoundingClientRect();
    if (!c.width || !c.height) continue;
    // Una casilla se toca por su etiqueta, que es más grande.
    const toque = e.type === "checkbox" ? (e.closest("label")?.getBoundingClientRect() ?? c) : c;
    // El logo no lleva a ningún lado que haga falta en la charla, y un link adentro de un párrafo mide lo que el texto.
    if (toque.height < 43.5 && !e.closest("p, [data-logo]") && getComputedStyle(e).display !== "inline") {
      fallas.push(`se toca en ${Math.round(toque.height)} px: «${(e.innerText || e.getAttribute("aria-label") || e.type || "").slice(0, 40)}»`);
    }
    if (e.tagName === "BUTTON" && e.scrollWidth > e.clientWidth + 2) fallas.push(`botón cortado: «${e.innerText.slice(0, 40)}»`);
  }
  if (demo) {
    // Que se lea sin bajar, en lo que se ve ahora mismo.
    const sello = [...document.querySelectorAll("[role=note]")].find((e) => /demostraci[oó]n/i.test(e.innerText));
    const c = sello?.getBoundingClientRect();
    if (!c || c.bottom < 0 || c.top > window.innerHeight) fallas.push("no se ve que es de demostración");
  }
  return fallas;
}

// Una pantalla, dos tamaños: la misma página, para no hacer dos veces cada reserva. «ver» es lo que tiene que quedar a la
// vista; «entera», la página completa de arriba a abajo.
async function capturar(pagina, nombre, { demo = false, ver = null, entera = false } = {}) {
  for (const [tamano, cual] of [[CELULAR, "celular"], [COMPU, "compu"]]) {
    await pagina.setViewportSize(tamano);
    // Con «ver», queda debajo del aviso del demo, que está fijo arriba.
    if (ver) await ver.evaluate((e) => window.scrollTo({ top: e.getBoundingClientRect().top + window.scrollY - 90, behavior: "instant" }));
    else await pagina.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    // La página entera se saca con una ventana de ese alto: así lo que está fijo abajo queda abajo y no en el medio.
    if (entera) await pagina.setViewportSize({ ...tamano, height: await pagina.evaluate(() => document.documentElement.scrollHeight) });
    await pagina.waitForTimeout(250);
    for (const falla of await pagina.evaluate(revisar, { demo })) problemas.push(`${nombre} (${cual}): ${falla}`);
    if (process.env.SOLO && !nombre.includes(process.env.SOLO)) continue;
    await pagina.screenshot({ path: path.join(CAPTURAS, `${nombre}-${cual}.jpg`), type: "jpeg", quality: 60 });
    hechas += 1;
  }
  await pagina.setViewportSize(CELULAR);
}

const boton = (p, name, exact = true) => p.getByRole("button", { name, exact });

// --- El recorrido ---

// Lo que toca un paciente: del QR al turno confirmado.
async function reservarComoPaciente(contexto) {
  const p = await contexto.newPage();
  await p.goto(`${WEB}/reservar/?n=${DEMO}&via=qr`);
  await p.getByText("Preguntas frecuentes").waitFor({ timeout: 60_000 });
  await capturar(p, "01-reservar-elegir-servicio", { demo: true });
  await capturar(p, "02-pagina-del-negocio", { demo: true, entera: true });

  // Con seña simulada: la Consulta.
  await boton(p, /^Consulta/, false).click();
  const horario = p.getByRole("button", { name: /^\d{2}:\d{2},/ }).first();
  await horario.waitFor();
  await capturar(p, "03-reservar-elegir-horario", { demo: true });
  await horario.click();
  await p.getByLabel("Nombre y apellido").fill("Juana Prueba");
  await p.getByLabel("Teléfono (con característica)").fill(`221 555-${++telefonos}`);
  await capturar(p, "04-reservar-tus-datos", { demo: true });
  await capturar(p, "05-reservar-politica-antes-de-la-sena", { demo: true, ver: p.locator("form [data-politica]") });
  await boton(p, "Reservar el turno").click();
  await p.getByText("Seña simulada", { exact: true }).waitFor();
  await capturar(p, "06-turno-con-sena-simulada", { demo: true });

  // Sin seña: la Limpieza queda registrada en el momento.
  await p.goto(`${WEB}/reservar/?n=${DEMO}&via=qr`);
  await boton(p, /^Limpieza/, false).click();
  await horario.click();
  await p.getByLabel("Nombre y apellido").fill("Juana Prueba");
  await p.getByLabel("Teléfono (con característica)").fill(`221 555-${++telefonos}`);
  await boton(p, "Reservar el turno").click();
  await p.getByText("Reserva de prueba registrada").first().waitFor();
  await capturar(p, "07-turno-registrado", { demo: true });
  await capturar(p, "08-turno-registrado-entero", { demo: true, entera: true });

  // Un horario que se ocupa mientras la persona escribe sus datos.
  await p.goto(`${WEB}/reservar/?n=${DEMO}`);
  await boton(p, /^Blanqueamiento/, false).click();
  await horario.waitFor();
  const elegido = (await horarios("demo-blanqueamiento"))[0];
  await horario.click();
  await p.getByLabel("Nombre y apellido").fill("Juana Prueba");
  await p.getByLabel("Teléfono (con característica)").fill(`221 555-${++telefonos}`);
  const { politica } = await api(`/negocios/${DEMO}/servicios`);
  await api("/reservas", { cuerpo: { horario_id: elegido.horario_id, nombre: "Pedro Prueba", telefono: `221 555-${++telefonos}`,
    via: "instagram", politica_version: politica.version } });
  await boton(p, "Reservar el turno").click();
  await boton(p, "Elegir otro horario").waitFor();
  await capturar(p, "30-error-horario-recien-ocupado", { demo: true });
  await p.close();
}

async function losOtrosDemos(contexto) {
  const p = await contexto.newPage();
  for (const [numero, id] of [["09", "estetica-demo"], ["10", "dental-demo"], ["11", "sonrisas-demo"]]) {
    await p.goto(`${WEB}/reservar/?n=${id}`);
    await p.getByText("Preguntas frecuentes").waitFor();
    await capturar(p, `${numero}-pagina-de-${id}`, { demo: true });
  }
  await p.goto(`${WEB}/reservar/buscar/`);
  await p.getByLabel(/^¿Qué servicio buscás/).fill("limpieza dental demo");
  await boton(p, "Buscar turnos").click();
  await p.getByText("Sonrisas Belgrano Demo").first().waitFor();
  await capturar(p, "12-buscar-y-comparar", { entera: true });
  await p.close();
}

async function compartir(contexto) {
  const p = await contexto.newPage();
  await p.goto(`${WEB}/reservar/compartir/?n=${DEMO}`);
  await p.locator("[data-qr=pantalla]").waitFor();
  await p.locator("[data-qr=historia]").waitFor();
  await capturar(p, "13-compartir-qr", { demo: true });
  await capturar(p, "14-compartir-entera", { demo: true, entera: true });
  await p.close();
}

// Un día sin lugar: el dueño cerró esos días y la persona se anota en la lista de espera.
async function listaDeEspera(contexto, llave) {
  const p = await contexto.newPage();
  const { hoy, reservable_hasta } = await api(`/negocios/${DEMO}/horarios?servicio_id=demo-limpieza`);
  const { cierre } = await api(`/negocios/${DEMO}/agenda/cierres`, { cuerpo: { desde: hoy, hasta: reservable_hasta }, encabezados: { "X-Agenda": llave } });
  try {
    await p.goto(`${WEB}/reservar/?n=${DEMO}`);
    await boton(p, /^Limpieza/, false).click();
    await boton(p, "Avisame si se libera").waitFor();
    await capturar(p, "15-sin-horarios", { demo: true });
    await boton(p, "Avisame si se libera").click();
    await p.getByLabel("Nombre y apellido").fill("Juana Prueba");
    await p.getByLabel("Email").fill("juana@example.com");
    const formulario = p.getByRole("heading", { name: "Avisame si se libera" });
    await capturar(p, "16-lista-de-espera", { demo: true, ver: formulario });
    await boton(p, "Anotarme en la lista de espera").click();
    const anotada = p.locator("[data-espera]");
    await anotada.waitFor();
    await capturar(p, "17-lista-de-espera-anotada", { demo: true, ver: anotada });
  } finally {
    await api(`/negocios/${DEMO}/agenda/cierres/${cierre.id}/apertura`, { cuerpo: {}, encabezados: { "X-Agenda": llave } });
  }
  await p.close();
}

const llaveNueva = async () =>
  (await api(`/admin/negocios/${DEMO}/agenda/link`, { metodo: "POST", encabezados: { "X-Clave": CLAVE } })).llave;

async function laAgenda(contexto, llave) {
  const p = await contexto.newPage();
  p.on("dialog", (d) => void d.accept());
  // Un turno que ya terminó: no se puede reservar para atrás, así que se corre la hora del primero de hoy (o de mañana, si
  // hoy ya no queda) en lo que contesta la API. Todo lo demás es la agenda de verdad.
  let correr = false;
  let marcado = null;
  await p.route(`${API}/api/reservas/negocios/${DEMO}/agenda`, async (ruta) => {
    const respuesta = await ruta.fetch();
    const datos = await respuesta.json();
    if (correr) {
      const de = datos.dias.find((d) => d.turnos.some((t) => t.estado === "confirmada"));
      const t = de?.turnos.find((x) => x.estado === "confirmada");
      if (t) {
        de.turnos = de.turnos.filter((x) => x !== t);
        datos.dias[0].turnos.unshift({ ...t, dia: datos.dias[0].fecha, hora: "09:00", hora_fin: "09:45", termino: true,
          estado: marcado ?? "confirmada", se_puede_deshacer: !!marcado, se_puede_recordar: false, ejemplo_de_recordatorio: null });
      }
    }
    await ruta.fulfill({ response: respuesta, json: datos });
  });
  await p.route(`${API}/api/reservas/negocios/${DEMO}/agenda/reservas/*/asistencia`, async (ruta) => {
    if (ruta.request().method() !== "POST") return ruta.continue();
    marcado = ruta.request().postDataJSON().estado;
    await ruta.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": WEB }, body: "{}" });
  });

  await p.goto(`${WEB}/reservar/agenda/?n=${DEMO}#k=${llave}`);
  await boton(p, "Ocupar horario").waitFor();
  await capturar(p, "18-agenda-del-dueno", { demo: true });
  await capturar(p, "19-agenda-entera", { demo: true, entera: true });

  const recordar = p.getByRole("link", { name: "Recordar por WhatsApp" }).first();
  await recordar.waitFor();
  await capturar(p, "20-agenda-recordar", { demo: true, ver: p.locator("li").filter({ has: recordar }).first() });

  await boton(p, "Ocupar horario").click();
  const ocupar = p.getByRole("region", { name: "Ocupar horario" });
  await ocupar.getByRole("button", { name: "Mañana", exact: true }).click();
  await ocupar.getByRole("button", { name: "WhatsApp" }).click();
  await capturar(p, "21-agenda-ocupar-horario", { demo: true, ver: ocupar });
  const libre = ocupar.getByRole("button", { name: /^Ocupar a las/ });
  if (await libre.count()) {
    await libre.first().click();
    const listo = p.getByText(/^Listo: ocupaste/);
    await listo.waitFor();
    await capturar(p, "22-agenda-horario-ocupado", { demo: true, ver: listo });
  }

  await boton(p, "Cerrar días").click();
  const cerrar = p.getByRole("region", { name: "Cerrar días", exact: true });
  await cerrar.getByRole("button", { name: "Mañana", exact: true }).click();
  await capturar(p, "23-agenda-cerrar-el-dia", { demo: true, ver: cerrar });
  await boton(p, "Cerrar el día").click();
  const cerrado = p.getByText(/^Listo, cerrado/);
  await cerrado.waitFor();
  await capturar(p, "24-agenda-dia-cerrado", { demo: true, ver: cerrado });
  await boton(p, "Volver a abrir").first().click();
  await p.getByText("Listo: esos días vuelven a ofrecerse.").waitFor();

  const feriados = p.getByRole("region", { name: "Feriados" });
  await capturar(p, "25-agenda-feriados", { demo: true, ver: feriados });
  await feriados.getByRole("button", { name: "Abrir ese día" }).first().click();
  await p.getByText(/^Listo: ese feriado atendés/).waitFor();
  await capturar(p, "26-agenda-feriado-abierto", { demo: true, ver: p.getByText(/^Listo: ese feriado atendés/) });
  await feriados.getByRole("button", { name: "Cerrar ese día" }).first().click();
  await p.getByText(/^Listo, cerrado/).waitFor();

  correr = true;
  await p.reload();
  const terminado = p.locator("li").filter({ hasText: "09:00" }).filter({ hasText: "Confirmado" }).first();
  await terminado.waitFor();
  const acciones = terminado.getByText("¿Vino o faltó?", { exact: true });
  if (await acciones.count()) await acciones.click();
  await capturar(p, "27-agenda-vino-o-falto", { demo: true, ver: terminado });
  await terminado.getByRole("button", { name: "Vino", exact: true }).click();
  await p.getByText("Listo: quedó que vino.").waitFor();
  await capturar(p, "28-agenda-vino", { demo: true, ver: p.getByText("Listo: quedó que vino.") });
  await p.close();

  // Como la ve cualquiera, sin el link del dueño.
  const sinLink = await contexto.newPage();
  await sinLink.goto(`${WEB}/reservar/agenda/?n=${DEMO}`);
  await sinLink.getByText(/Actualizada a las/).waitFor();
  await capturar(sinLink, "29-agenda-sin-el-link", { demo: true });
  await sinLink.close();
}

async function elAlta(contexto) {
  const p = await contexto.newPage();
  await p.goto(`${WEB}/admin/reservas/alta/`);
  await p.getByLabel("Clave del panel").waitFor();
  await capturar(p, "40-alta-entrar");
  await p.getByLabel("Clave del panel").fill(CLAVE);
  await boton(p, "Entrar").click();
  await boton(p, "Dar de alta un negocio").click();
  await p.getByLabel("Nombre", { exact: true }).fill("Consultorio Dra. Pérez");
  await p.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value.startsWith("consultorio-dra-perez")));
  await p.getByLabel("Rubro").selectOption("odontologia");
  await p.getByLabel("Zona").fill("La Plata");
  await p.getByLabel("Mail del dueño").fill("duenio@example.com");
  await capturar(p, "41-alta-paso-1-negocio", { entera: true });
  await boton(p, "Seguir").click();
  const servicio = (n) => p.getByRole("group", { name: `Servicio ${n}` });
  await servicio(1).getByLabel("Nombre").fill("Consulta");
  await servicio(1).getByLabel("Precio").fill("25.000");
  await servicio(1).getByLabel("Seña").fill("5.000");
  await boton(p, "Agregar otro servicio").click();
  await servicio(2).getByLabel("Nombre").fill("Limpieza");
  await servicio(2).getByLabel("Precio").fill("35.000");
  await capturar(p, "42-alta-paso-2-servicios", { entera: true });
  await boton(p, "Seguir").click();
  for (const dia of ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"]) {
    await p.getByRole("checkbox", { name: new RegExp(`^${dia}`) }).check();
  }
  await capturar(p, "43-alta-paso-3-horario", { entera: true });
  await boton(p, "Dar de alta").click();
  await p.getByText("Su link de reservas").waitFor();
  await p.getByText(/\/reservar\/agenda\/\?n=/).waitFor();
  await capturar(p, "44-alta-listo");
  await capturar(p, "45-alta-listo-entera", { entera: true });
  await p.close();
}

async function losErrores(contexto, llaveVieja) {
  const p = await contexto.newPage();
  // El link privado que ya no vale: el del demo (se sigue viendo, y lo dice).
  await p.goto(`${WEB}/reservar/agenda/?n=${DEMO}#k=${llaveVieja}`);
  await p.getByText(/ya no anda/).waitFor();
  await capturar(p, "31-error-link-privado-vencido", { demo: true, ver: p.getByText(/ya no anda/) });
  // La API del plan gratis tarda en despertar: a los 3 segundos se avisa.
  await p.route(`${API}/api/reservas/**`, async (ruta) => {
    await new Promise((listo) => setTimeout(listo, 25_000));
    await ruta.continue().catch(() => {});
  });
  for (const [nombre, ruta] of [["32-despertando-la-agenda", `/reservar/agenda/?n=${DEMO}`], ["33-despertando-la-reserva", `/reservar/?n=${DEMO}`]]) {
    await p.goto(`${WEB}${ruta}`);
    await p.waitForTimeout(3600);
    await capturar(p, nombre);
  }
  await p.unrouteAll({ behavior: "ignoreErrors" });
  // El celular sin señal: con señal, la agenda sigue esperando un rato antes de decir que falló.
  const sinSenal = await contexto.newPage();
  await sinSenal.addInitScript(() => Object.defineProperty(navigator, "onLine", { get: () => false }));
  await sinSenal.route(`${API}/api/reservas/**`, (ruta) => ruta.abort());
  await sinSenal.goto(`${WEB}/reservar/agenda/?n=${DEMO}`);
  await sinSenal.getByText("No pudimos abrir la agenda").waitFor();
  await capturar(sinSenal, "34-error-sin-conexion");
  await sinSenal.close();
  await p.goto(`${WEB}/reservar/consultorio-demo/`);
  await p.getByRole("heading", { level: 1 }).waitFor();
  await capturar(p, "35-error-pagina-que-no-existe");
  await p.goto(`${WEB}/reservar/?n=consultorio-dmo`);
  await p.getByText("No pudimos abrir la página").waitFor();
  await capturar(p, "36-error-negocio-que-no-existe");
  await p.close();
}

async function comoNueva(llave) {
  const r = await fetch(`${API}/api/reservas/negocios/${DEMO}/agenda/demo/reinicio`, { method: "POST", headers: { "X-Agenda": llave } });
  if (!r.ok) throw new Error(`No se pudo dejar la demo como nueva: ${r.status}`);
}

async function reiniciar(contexto, llave) {
  const p = await contexto.newPage();
  p.on("dialog", (d) => void d.accept());
  await p.goto(`${WEB}/reservar/agenda/?n=${DEMO}#k=${llave}`);
  const seccion = p.getByRole("region", { name: "Reiniciar la demo" });
  await seccion.waitFor();
  await capturar(p, "50-agenda-boton-dejar-como-nueva", { demo: true, ver: seccion });
  await boton(p, "Dejar la demo como nueva").click();
  await p.getByText("Listo: la demo quedó como nueva.").waitFor();
  await capturar(p, "51-agenda-como-nueva", { demo: true });
  await p.close();
}

async function main() {
  const salud = await fetch(`${API}/api/reservas/salud`).catch((e) => ({ ok: false, status: e.message }));
  if (!salud.ok) throw new Error(`No responde la API en ${API} (${salud.status}). ¿Corriste uvicorn y la semilla?`);
  await access(path.join(OUT, "reservar", "agenda", "index.html")).catch(() => {
    throw new Error("Falta out/reservar/agenda: corré npm run build en web/.");
  });
  await mkdir(CAPTURAS, { recursive: true });
  const { chromium } = await cargarPlaywright();
  const servidor = await servir();
  const navegador = await chromium.launch({
    // En español también lo que dibuja el navegador: los campos de fecha y de hora.
    args: ["--lang=es-AR"],
    env: { ...process.env, LANGUAGE: "es_AR", LANG: "es_AR.UTF-8" },
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
  });
  const contexto = await navegador.newContext({
    viewport: CELULAR, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "es-AR",
    timezoneId: "America/Argentina/Buenos_Aires", reducedMotion: "reduce",
  });
  contexto.setDefaultTimeout(10_000);
  try {
    // Un día con movimiento: de Instagram, de Google, por Claude y uno que espera la seña.
    await comoNueva(await llaveNueva()); // si ya se había corrido, sin lo de la vez pasada
    await reservar("demo-limpieza", "Martín Prueba", "instagram");
    await reservarPorClaude("demo-limpieza", "Carla Prueba", 4);
    await reservar("demo-blanqueamiento", "Rocío Prueba", "google", 6);
    const llaveVieja = await llaveNueva();
    const llave = await llaveNueva(); // la anterior deja de andar
    await reservarComoPaciente(contexto);
    // Lo que no se pisa va a la vez. La lista de espera cierra todos los días del demo: recién después de la agenda.
    await Promise.all([
      losOtrosDemos(contexto),
      compartir(contexto),
      elAlta(contexto),
      losErrores(contexto, llaveVieja),
      laAgenda(contexto, llave).then(() => listaDeEspera(contexto, llave)),
    ]);
    await reiniciar(contexto, llave); // al final: borra todo lo de recién
  } catch (e) {
    for (const [i, p] of contexto.pages().entries()) {
      await p.screenshot({ path: path.join(CAPTURAS, `falla-${i}.png`), fullPage: true }).catch(() => {});
    }
    throw e;
  } finally {
    await navegador.close();
    servidor.closeAllConnections?.();
    servidor.close();
  }
  console.log(`${hechas} capturas en ${CAPTURAS}`);
  if (problemas.length) {
    console.error(`✘ ${problemas.length} cosas para arreglar:\n  ${problemas.sort().join("\n  ")}`);
    process.exitCode = 1;
  } else console.log("✔ Ninguna pantalla tiene textos técnicos, montos mal escritos, scroll horizontal ni toques chicos.");
}

main().catch((e) => {
  console.error(`✘ ${e.message}`);
  process.exit(1);
});
