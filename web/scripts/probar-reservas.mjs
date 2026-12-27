// Prueba de las pantallas del puente de reservas (/reservar y /turnos) en un Chromium de celular, con la API
// interceptada: no hace falta la API ni la red. Es .mjs a propósito: fuera del tsconfig, para no romper npm run build.
//
// Uso (desde web/, después de npm run build):
//   node scripts/probar-reservas.mjs
// Playwright no está en package.json: se usa el que haya instalado (npm i --no-save playwright, o PLAYWRIGHT=/ruta).
// Chromium: el de Playwright, o el de CHROMIUM=/ruta/al/ejecutable.
//
// Lo central: la pantalla de vuelta de Mercado Pago NUNCA confirma por lo que diga la dirección (status=approved…),
// solo por lo que contesta la API.
//
// Con SOLO=texto, solo las pruebas cuyo nombre lo incluye.
// Con PARTE=1/3 (2/3, 3/3), una parte de las pruebas: así se corren todas a la vez, en varias terminales.
// Con DETALLE=1, cada falla sale con el error entero.
// Con API_LOCAL=http://localhost:8000 y CLAVE_PANEL=(la ADMIN_CLAVE de esa API), corre además la prueba de punta a punta
// del alta contra la API local de verdad (nada interceptado): da de alta un negocio de prueba, ocupa un horario desde su
// agenda y mira que no salga en /reservar. Sin esas dos variables, la saltea y lo dice. Nunca contra Render.
// Con DOMINIO=https://reservas.aparece.com.ar, y después de compilar con RESERVAS_WEB_URL en esa misma dirección, corre solo
// las pruebas de esa compilación (las que dicen «dominio propio»): los QR sin aviso y los links viejos que redirigen.
// Con CAPTURAS=/carpeta, las pruebas de pantallas que no salen en el recorrido normal guardan una captura ahí.
// Con CAPTURAS_TURNERA=/carpeta, las pruebas de la turnera guardan sus capturas ahí, a 390×844 y densidad 2.
// Con CAPTURAS_AUSENCIAS=/carpeta, lo mismo las de «No atiendo» y «Hoy no llego» (docs/reservas/capturas-ausencias/).
// Con CAPTURAS_REPROGRAMAR=/carpeta, lo mismo con las de reprogramar (docs/reservas/capturas-reprogramar/).

import { createHash } from "node:crypto";
import { readFile, stat, writeFile } from "node:fs/promises";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const aca = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(aca, "../out");
const EJEMPLO = JSON.parse(await readFile(path.join(aca, "reservas-ejemplo.json"), "utf8"));

async function cargarPlaywright() {
  if (process.env.PLAYWRIGHT) return createRequire(import.meta.url)(process.env.PLAYWRIGHT);
  try {
    return await import("playwright");
  } catch {
    throw new Error("Falta Playwright: npm i --no-save playwright, o PLAYWRIGHT=/ruta/a/node_modules/playwright");
  }
}

// --- Servidor de out/ (como el Static Site de Render: /turnos/ sirve out/turnos/index.html) ---

const TIPOS = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".txt": "text/plain",
  ".woff2": "font/woff2" };

function servir(puerto = 0, donde = "127.0.0.1") {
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
      // Como el Static Site de Render: lo que no existe responde 404 con out/404.html (la página de Next).
      const noEsta = await readFile(path.join(OUT, "404.html")).catch(() => "no está");
      respuesta.writeHead(404, { "content-type": "text/html" }).end(noEsta);
    }
  });
  return new Promise((listo, falla) => {
    servidor.once("error", falla);
    servidor.listen(puerto, donde, () => listo(servidor));
  });
}

// --- API falsa ---

const iso = (ms) => {
  // Hora de Argentina con su desfase, como la manda la API.
  const d = new Date(ms - 3 * 3600 * 1000);
  return d.toISOString().slice(0, 19) + "-03:00";
};
const copia = (x) => JSON.parse(JSON.stringify(x));
const ahora = Date.now();
const MINUTO = 60 * 1000;
const CODIGO = "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4z";

async function capturar(pagina, nombre) {
  if (process.env.CAPTURAS) await pagina.screenshot({ path: path.join(process.env.CAPTURAS, nombre), fullPage: true, animations: "disabled" });
}

// Las capturas de la turnera (docs/reservas/capturas-turnera/): con CAPTURAS_TURNERA=/carpeta, a 390×844 y densidad 2.
// `entera: false` saca solo lo que se ve al abrir (con la barra de abajo en su lugar).
async function capturarTurnera(pagina, nombre, { entera = true } = {}) {
  if (!process.env.CAPTURAS_TURNERA) return;
  await pagina.waitForTimeout(400);
  await pagina.screenshot({ path: path.join(process.env.CAPTURAS_TURNERA, nombre), fullPage: entera, animations: "disabled" });
}

// Las de «No atiendo» y «Hoy no llego» (docs/reservas/capturas-ausencias/): con CAPTURAS_AUSENCIAS=/carpeta, igual.
// Sin `entera` saca lo que se ve en el celular; `ver` baja antes hasta ese elemento. La página entera se saca desde
// arriba: el cartel del demo queda fijo y, si no, sale pisando la mitad de la captura.
async function capturarAusencias(pagina, nombre, { entera = true, ver = null } = {}) {
  if (!process.env.CAPTURAS_AUSENCIAS) return;
  if (ver && !entera) await ver.evaluate((e) => window.scrollTo(0, e.getBoundingClientRect().top + window.scrollY - 80));
  else await pagina.evaluate(() => window.scrollTo(0, 0));
  await pagina.waitForTimeout(400);
  await pagina.screenshot({ path: path.join(process.env.CAPTURAS_AUSENCIAS, nombre), fullPage: entera, animations: "disabled" });
}

function reservaEn(estado, cambios = {}) {
  const r = copia(EJEMPLO.reserva);
  delete r.codigo_vale;
  r.estado = estado;
  r.inicio = iso(ahora + 5 * 24 * 60 * MINUTO);
  r.fin = iso(ahora + 5 * 24 * 60 * MINUTO + 45 * MINUTO);
  if (estado === "retenida") {
    r.vence = iso(ahora + 14 * MINUTO);
    r.pago_hasta = iso(ahora + 12 * MINUTO);
  } else {
    r.vence = null;
    r.pago_hasta = null;
    r.link_pago = null;
    r.falta_pagar_sena = false;
  }
  if (estado === "confirmada") {
    r.sena_pagada = true;
    r.proximo_paso = "Turno confirmado: la seña está paga.";
  }
  if (estado === "vencida") {
    r.falta_pagar_sena = false;
    r.proximo_paso = "La reserva venció porque la seña no se pagó a tiempo, y el horario quedó libre. Para ese turno " +
      "hay que reservar de nuevo.";
  }
  if (estado === "cancelada") r.proximo_paso = "La reserva está cancelada y el horario quedó libre.";
  return Object.assign(r, cambios);
}

// La presentación de cada negocio de ejemplo (GET …/pagina): la del real, con sus datos estructurados, y la del demo.
const PAGINAS = { [EJEMPLO.pagina.ficha.negocio.id]: EJEMPLO.pagina, [EJEMPLO.pagina_demo.ficha.negocio.id]: EJEMPLO.pagina_demo };

// Intercepta /api/reservas/** con un manejador por prueba; anota cada pedido. La presentación del negocio no pasa por
// el manejador: sale de PAGINAS (o 404) y sus pedidos quedan aparte, en pedidos.deLaPagina. Con sinPagina, da 404.
async function conApi(contexto, manejar, { sinPagina = false } = {}) {
  const pedidos = [];
  pedidos.deLaPagina = [];
  await contexto.route("**/api/reservas/**", async (ruta) => {
    const p = ruta.request();
    const url = new URL(p.url());
    const cuerpo = p.postData() ? JSON.parse(p.postData()) : null;
    const anotado = { metodo: p.method(), ruta: url.pathname, query: url.search, cuerpo };
    if (url.pathname.endsWith("/pagina")) {
      pedidos.deLaPagina.push({ ...anotado, url: url.searchParams.get("url") });
      const deEjemplo = sinPagina ? null : PAGINAS[url.pathname.split("/").at(-2)];
      return ruta.fulfill({ status: deEjemplo ? 200 : 404, contentType: "application/json",
        body: JSON.stringify(deEjemplo ?? { detail: "No existe ese negocio." }) });
    }
    pedidos.push(anotado);
    const r = await manejar(anotado);
    if (r === "cortar") return ruta.abort("connectionreset");
    const [estado, datos] = r;
    return ruta.fulfill({ status: estado, contentType: "application/json", body: JSON.stringify(datos) });
  });
  return pedidos;
}

// --- Pruebas ---

const pruebas = [];
const prueba = (nombre, fn) => pruebas.push({ nombre, fn });
function controlar(condicion, mensaje) {
  if (!condicion) throw new Error(mensaje);
}
// Un horario por su hora: el nombre accesible es «09:00, lunes 21/12» (y «, con …» si se eligió profesional).
const hora = (pagina, hh) => pagina.getByRole("button", { name: new RegExp(`^${hh},`) });
const sembrar = (contexto, reserva, codigo, vence = iso(ahora + 14 * MINUTO), extra = {}) =>
  contexto.addInitScript(
    ([id, c, v, fin, mas]) =>
      window.localStorage.setItem(
        "aparece-reservas",
        JSON.stringify({ reservas: { [id]: { codigo: c, fin, vence: v, ...mas } }, pedidos: {} }),
      ),
    [reserva, codigo, vence, iso(ahora + 6 * 24 * 60 * MINUTO), extra],
  );

prueba("la vuelta de Mercado Pago no confirma por la dirección", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO);
  const pedidos = await conApi(contexto, async (p) =>
    p.ruta.endsWith("/consulta") ? [200, reservaEn("retenida")] : [404, { detail: "no" }],
  );
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}&collection_id=1&collection_status=approved&payment_id=123&status=approved` +
    `&external_reference=${id}&payment_type=credit_card&merchant_order_id=9&preference_id=pref-1`);
  await pagina.getByText("Esperando el pago de la seña").waitFor();
  await pagina.waitForTimeout(500);
  const texto = await pagina.locator("body").innerText();
  controlar(!/confirmad/i.test(texto), "dice «confirmado» con la API en retenida");
  controlar(pedidos.length >= 1 && pedidos.every((p) => p.ruta.endsWith("/consulta")), "no consultó la API");
  controlar(pedidos[0].cuerpo?.codigo === CODIGO && Object.keys(pedidos[0].cuerpo).length === 1,
    "la consulta no fue solo con el código guardado");
  controlar(new URL(pagina.url()).search === `?r=${id}`, `quedaron parámetros en la barra: ${pagina.url()}`);
  // Volvió por la back_url (no reservó en esta visita): pagar es secundario y avisa que no pague dos veces.
  await pagina.getByText("Si ya pagaste, no lo pagues de nuevo").waitFor();
  controlar(await pagina.getByText("Todavía no pagué: ir a Mercado Pago").isVisible(), "falta el link de pago secundario");
});

prueba("retenida → vencida → confirmada: nunca dice «reservá de nuevo» mientras espera el aviso", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO, iso(ahora + 10 * 1000));
  const secuencia = [reservaEn("retenida"), reservaEn("vencida"), reservaEn("vencida"), reservaEn("confirmada")];
  let vuelta = 0;
  await conApi(contexto, async () => [200, secuencia[Math.min(vuelta++, secuencia.length - 1)]]);
  const pagina = await contexto.newPage();
  const vistos = [];
  await pagina.goto(`${base}/turnos/?r=${id}`);
  const limite = Date.now() + 40000;
  while (Date.now() < limite) {
    const texto = await pagina.locator("[role=status]").first().innerText().catch(() => "");
    vistos.push(texto);
    if (/Turno confirmado/.test(texto)) break;
    await pagina.waitForTimeout(400);
  }
  controlar(vistos.some((t) => /Turno confirmado/.test(t)), "no llegó a confirmada");
  controlar(vistos.some((t) => /Esperando el aviso de Mercado Pago/.test(t)), "no mostró la espera del aviso");
  controlar(!vistos.some((t) => /venció|reservar de nuevo/i.test(t)), "dijo «venció» dentro de la ventana");
});

prueba("sin link de pago (el demo), al vencer dice «La reserva venció» y no espera ningún aviso", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  // Reservada en este navegador sin link de pago (así la guarda /reservar en el demo), y vence en 3 segundos.
  await sembrar(contexto, id, CODIGO, iso(ahora + 3 * 1000), { conLink: false });
  const sinLink = { link_pago: null, pago_hasta: null };
  const secuencia = [reservaEn("retenida", sinLink), reservaEn("vencida")];
  let vuelta = 0;
  const pedidos = await conApi(contexto, async () => [200, secuencia[Math.min(vuelta++, secuencia.length - 1)]]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}`);
  await pagina.getByText("Falta pagar la seña").waitFor();
  await pagina.reload();  // como quien vuelve a la página después de que venció
  await pagina.getByText("La reserva venció", { exact: true }).waitFor();
  controlar(!(await pagina.getByText("Esperando el aviso de Mercado Pago").count()), "espera un aviso sin link de pago");
  const antes = pedidos.length;
  await pagina.waitForTimeout(1500);
  controlar(pedidos.length === antes, "sigue consultando");
});

prueba("sin código, pide el teléfono y no ofrece cancelar", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  const pedidos = await conApi(contexto, async (p) =>
    p.cuerpo?.telefono === "221 555-1234" ? [200, reservaEn("confirmada")] : [404, { detail: "No existe." }],
  );
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}&status=approved`);
  await pagina.getByText("poné el teléfono con el que reservaste").waitFor();
  controlar(pedidos.length === 0, "consultó sin código ni teléfono");
  // Arreglos del 18/12: dice qué reserva se está buscando, por si hay dos abiertas.
  controlar(await pagina.getByText(`Reserva número ${id}`).isVisible(), "no dice qué número de reserva consulta");
  await capturar(pagina, "26-turno-con-telefono.png");
  await pagina.getByLabel("Teléfono con el que reservaste").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Ver el turno" }).click();
  await pagina.getByText("Turno confirmado", { exact: true }).waitFor();
  controlar(JSON.stringify(pedidos[0].cuerpo) === JSON.stringify({ telefono: "221 555-1234" }), "no consultó con el teléfono");
  controlar(!(await pagina.getByRole("button", { name: "Cancelar el turno" }).count()), "ofrece cancelar sin código");
  const guardado = await pagina.evaluate(() => window.localStorage.getItem("aparece-reservas") ?? "");
  controlar(!guardado.includes("555"), "guardó el teléfono");
});

prueba("el link #r=&c= se lee, se limpia de la barra y sirve para cancelar", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  let estado = "confirmada";
  const pedidos = await conApi(contexto, async (p) => {
    if (p.cuerpo?.codigo !== CODIGO) return [404, { detail: "No existe." }];
    if (p.ruta.endsWith("/cancelacion")) estado = "cancelada";
    return [200, reservaEn(estado)];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByText("Turno confirmado", { exact: true }).waitFor();
  controlar(pagina.url() === `${base}/turnos/?r=${id}`, `el código quedó en la barra: ${pagina.url()}`);
  controlar(await pagina.getByText("Copiar el link").isVisible(), "no ofrece guardar el link");
  // Con el código, el teléfono del negocio sigue a mano para tocarlo (lo marcó la revisión del diseño).
  const tel = pagina.locator('a[href="tel:2215550000"]');
  controlar((await tel.count()) === 1 && (await tel.isVisible()), "no muestra el teléfono del negocio");
  await pagina.getByRole("button", { name: "Cancelar el turno" }).click();
  await pagina.getByRole("button", { name: "Sí, cancelar" }).click();
  await pagina.getByText("Turno cancelado", { exact: true }).waitFor();
  const cancelacion = pedidos.find((p) => p.ruta.endsWith("/cancelacion"));
  controlar(cancelacion && JSON.stringify(cancelacion.cuerpo) === JSON.stringify({ codigo: CODIGO }), "no canceló con el código");
  // Recargar: el código sigue en esta pestaña (sessionStorage), no en la dirección.
  await pagina.reload();
  await pagina.getByText("Turno cancelado", { exact: true }).waitFor();
});

prueba("reservar con seña: código nuevo, va a /turnos/ y el pago es la acción principal", async ({ contexto, base }) => {
  let codigoMandado = null;
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/reservas") && p.metodo === "POST") {
      codigoMandado = p.cuerpo.codigo;
      return [201, { ...reservaEn("retenida"), codigo_vale: true }];
    }
    if (p.ruta.endsWith("/consulta")) return [200, reservaEn("retenida")];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();

  // JSON-LD: el que manda la API, tal cual. Un negocio real con «</script>» en el nombre queda adentro del JSON y se
  // lee igual.
  await pagina.locator('script[type="application/ld+json"]').waitFor({ state: "attached" });
  const ld = await pagina.locator('script[type="application/ld+json"]').textContent();
  controlar(ld && !ld.includes("</"), "el JSON-LD no escapa «<»");
  controlar(JSON.stringify(JSON.parse(ld)) === JSON.stringify(EJEMPLO.pagina.json_ld), "el JSON-LD no es el de la API");
  const [datos, preguntas] = JSON.parse(ld)["@graph"];
  controlar(datos["@type"] === "Dentist" && datos.name === EJEMPLO.servicios.negocio.nombre, "JSON-LD con otro nombre o tipo");
  controlar(!/aggregateRating|"review"/.test(ld), "JSON-LD con puntajes o reseñas");
  controlar(datos.makesOffer.length === 2 && datos.makesOffer[0].price === 30000 && !("price" in datos.makesOffer[1]),
    "JSON-LD con precios inventados");
  controlar(datos.potentialAction["@type"] === "ReserveAction", "JSON-LD sin ReserveAction");
  controlar(preguntas["@type"] === "FAQPage" && preguntas.mainEntity.length === 2, "JSON-LD sin las preguntas frecuentes");
  controlar(!(await pagina.locator("b, i").count()), "un texto del negocio metió HTML en la página");

  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await pagina.getByRole("heading", { name: "Elegí el día y el horario" }).waitFor();
  const horarios = pedidos.find((p) => p.ruta.endsWith("/horarios"));
  controlar(horarios.query.includes(`servicio_id=${EJEMPLO.servicios.servicios[0].servicio_id}`), "pidió horarios de otro servicio");
  // Con dos profesionales: «Cualquiera» muestra cada hora una vez; con uno elegido, solo sus horarios.
  const horasVisibles = () => pagina.locator("section[aria-labelledby=paso-horario] .grid button").allInnerTexts();
  controlar(JSON.stringify(await horasVisibles()) === JSON.stringify(["09:00", "09:45"]), "«Cualquiera» repite horas");
  await pagina.getByRole("button", { name: "Dr. Luis" }).click();
  controlar(JSON.stringify(await horasVisibles()) === JSON.stringify(["09:00"]), "el filtro por profesional no anda");
  await pagina.getByRole("button", { name: /^mar/ }).click();
  await pagina.getByText("Con Dr. Luis no quedan horarios libres este día").waitFor();
  await pagina.getByRole("button", { name: "Cualquiera" }).click();
  await pagina.getByRole("button", { name: /^lun/ }).click();
  await hora(pagina, "09:00").click();
  await pagina.getByText("con Dra. Ana").waitFor();
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.waitForURL(/\/turnos\/\?r=/);
  await pagina.getByRole("button", { name: "Pagar la seña de $5.000 con Mercado Pago" }).waitFor();
  controlar(/^[A-Za-z0-9_-]{32}$/.test(codigoMandado ?? ""), "no mandó un código de 32 caracteres");
  const post = pedidos.find((p) => p.metodo === "POST" && p.ruta.endsWith("/reservas"));
  controlar(post.cuerpo.horario_id === EJEMPLO.horarios.horarios[0].horario_id, "reservó otro horario que el elegido");
  controlar(JSON.stringify(Object.keys(post.cuerpo).sort()) ===
    JSON.stringify(["codigo", "email", "horario_id", "nombre", "politica_version", "telefono", "via"]),
    "el pedido de reserva lleva campos de más");
  // La reserva lleva la versión de la política que la página mostró arriba del botón.
  controlar(post.cuerpo.politica_version === EJEMPLO.servicios.politica.version, "no mandó la versión de la política que mostró");
  // Y /turnos/ muestra la que quedó guardada en la reserva.
  await pagina.getByRole("heading", { name: "Política de cancelación con la que reservaste" }).waitFor();
  await pagina.getByText(EJEMPLO.reserva.politica.texto, { exact: true }).waitFor();
  // Sin «via» en la dirección, la reserva cuenta como llegada por el link común.
  controlar(post.cuerpo.via === "link", `mandó via=${post.cuerpo.via} sin via en la dirección`);
  controlar(pedidos.find((p) => p.ruta.endsWith("/servicios")).query === "?via=link", "la visita no se contó con via=link");
  const consulta = pedidos.find((p) => p.ruta.endsWith("/consulta"));
  controlar(consulta?.cuerpo?.codigo === codigoMandado, "/turnos/ no consultó con el código de la reserva");
  const guardado = JSON.parse(await pagina.evaluate(() => window.localStorage.getItem("aparece-reservas")));
  controlar(guardado.reservas[EJEMPLO.reserva.reserva_id]?.codigo === codigoMandado, "no guardó el código");
  controlar(!JSON.stringify(guardado).includes("555"), "guardó el teléfono");
});

prueba("el pago es la acción principal hasta que se toca, aunque /turnos/ se recargue", async ({ contexto, base }) => {
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/reservas")) return [201, { ...reservaEn("retenida"), codigo_vale: true }];
    return [200, reservaEn("retenida")];
  });
  // Mercado Pago, simulado: una página cualquiera en su dirección.
  await contexto.route("https://www.mercadopago.com.ar/**", (ruta) =>
    ruta.fulfill({ status: 200, contentType: "text/html", body: "<p>Mercado Pago (simulado)</p>" }));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").click();
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.waitForURL(/\/turnos\/\?r=/);
  await pagina.reload();
  const pagar = pagina.getByRole("button", { name: "Pagar la seña de $5.000 con Mercado Pago" });
  await pagar.waitFor();
  await pagar.click();
  await pagina.waitForURL(/mercadopago\.com\.ar/);
  await pagina.goBack();
  await pagina.getByText("Si ya pagaste, no lo pagues de nuevo").waitFor();
  controlar(!(await pagar.count()), "a la vuelta de Mercado Pago, pagar sigue siendo la acción principal");
});

prueba("si no hay respuesta, reintenta con el mismo código", async ({ contexto, base }) => {
  const codigos = [];
  let cortar = true;
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/reservas")) {
      codigos.push(p.cuerpo.codigo);
      if (cortar) {
        cortar = false;
        return "cortar";
      }
      return [200, { ...reservaEn("retenida"), ya_existia: true, codigo_vale: true }];
    }
    return [200, reservaEn("retenida")];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:45").click();
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.getByText("No sabemos si se hizo la reserva").waitFor();
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.waitForURL(/\/turnos\/\?r=/);
  controlar(codigos.length === 2 && codigos[0] === codigos[1], "el reintento no usó el mismo código");
});

prueba("si el horario se ocupa, se elige otro sin perder lo escrito", async ({ contexto, base }) => {
  const reservados = [];
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/reservas")) {
      reservados.push(p.cuerpo);
      if (reservados.length === 1) return [409, { detail: "Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro." }];
      return [200, { ...reservaEn("retenida"), codigo_vale: true }];
    }
    return [200, reservaEn("retenida")];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").click();
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByLabel("Email (opcional)").fill("ana@ejemplo.com");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.getByText("Ese horario ya no está libre. Elegí otro").waitFor();
  controlar(!(await pagina.getByRole("button", { name: /^Reservar/ }).count()), "sigue ofreciendo reservar el horario ocupado");
  // El error y su acción quedan a la vista, al lado del botón que se tocó (no abajo del formulario, tapados).
  const otro = pagina.getByRole("button", { name: "Elegir otro horario" });
  const caja = await otro.boundingBox();
  const alto = pagina.viewportSize()?.height ?? 844;
  controlar(caja && caja.y >= 0 && caja.y + caja.height <= alto, "«Elegir otro horario» queda fuera de la pantalla");
  await otro.click();
  await hora(pagina, "09:45").click();
  controlar(await pagina.getByLabel("Nombre y apellido").inputValue() === "Ana Pérez", "se perdió el nombre");
  controlar(await pagina.getByLabel("Teléfono (con característica)").inputValue() === "221 555-1234", "se perdió el teléfono");
  controlar(await pagina.getByLabel("Email (opcional)").inputValue() === "ana@ejemplo.com", "se perdió el email");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.waitForURL(/\/turnos\/\?r=/);
  controlar(reservados.length === 2 && reservados[1].horario_id !== reservados[0].horario_id, "no reservó el horario nuevo");
  controlar(reservados[1].codigo !== reservados[0].codigo, "usó el código del horario que se ocupó");
});

prueba("reserva hecha desde otro navegador: no guarda el código y muestra con el teléfono", async ({ contexto, base }) => {
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/reservas")) return [200, { ...reservaEn("retenida"), ya_existia: true, codigo_vale: false }];
    return p.cuerpo?.telefono ? [200, reservaEn("retenida")] : [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").click();
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.getByText("Esta reserva ya estaba hecha desde otro navegador").waitFor();
  const consulta = pedidos.find((p) => p.ruta.endsWith("/consulta"));
  controlar(JSON.stringify(consulta?.cuerpo) === JSON.stringify({ telefono: "221 555-1234" }), "no consultó con el teléfono");
  controlar(!(await pagina.getByText("Copiar el link").count()), "muestra un link con un código que no sirve");
  const guardado = await pagina.evaluate(() => window.localStorage.getItem("aparece-reservas") ?? "{}");
  controlar(!Object.keys(JSON.parse(guardado).reservas ?? {}).length, "guardó un código que no sirve");
});

prueba("negocio de demostración: lo dice y no lleva JSON-LD", async ({ contexto, base }) => {
  await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios_demo] : [404, { detail: "no" }]));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios_demo.negocio.id}`);
  await pagina.getByText(EJEMPLO.servicios_demo.avisos[0]).waitFor();
  controlar((await pagina.getByText(/Negocio de demostración/).count()) === 1, "el aviso de demostración sale repetido");
  // Lo simulado se dice: el título lo aclara, la página no se indexa y no hay datos que lo presenten como real.
  await pagina.waitForFunction((titulo) => document.title === titulo, EJEMPLO.pagina_demo.titulo);
  await pagina.getByRole("heading", { name: "Preguntas frecuentes" }).waitFor();
  controlar(!(await pagina.locator('script[type="application/ld+json"]').count()), "el demo lleva JSON-LD");
  controlar((await pagina.locator('meta[name="robots"]').count()) === 1, "quedaron dos etiquetas robots");
  controlar(/noindex/.test(await pagina.locator('meta[name="robots"]').getAttribute("content")), "el demo se puede indexar");
  // Sin política cargada, lo dice con la frase fija de la API: no inventa una.
  await pagina.getByText(EJEMPLO.servicios_demo.politica.texto, { exact: true }).waitFor();
});

prueba("la página del negocio le sirve de web: presentación, política y preguntas frecuentes antes de los horarios", async ({ contexto, base }) => {
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    return [404, { detail: "no" }];
  });
  const id = EJEMPLO.servicios.negocio.id;
  const f = EJEMPLO.pagina.ficha;
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${id}&via=qr`);
  await pagina.getByRole("heading", { name: "Preguntas frecuentes" }).waitFor();
  // El <head> de este negocio: título y descripción con nombre, rubro y barrio, y el link canónico sin «via».
  controlar(await pagina.title() === EJEMPLO.pagina.titulo, `el título quedó en «${await pagina.title()}»`);
  controlar(/Odontología en Tolosa, La Plata/.test(EJEMPLO.pagina.titulo), "el título de ejemplo no lleva rubro y barrio");
  controlar((await pagina.locator('meta[name="description"]').count()) === 1, "quedaron dos descripciones");
  controlar(await pagina.locator('meta[name="description"]').getAttribute("content") === EJEMPLO.pagina.descripcion, "la descripción no es la de la API");
  const canonica = await pagina.locator('link[rel="canonical"]').getAttribute("href");
  controlar(canonica === `${base}/reservar/?n=${id}`, `el link canónico quedó en ${canonica}`);
  controlar(pedidos.deLaPagina.length === 1 && pedidos.deLaPagina[0].url === canonica, "no pidió la presentación con su dirección pública");
  controlar(/noindex/.test(await pagina.locator('meta[name="robots"]').getAttribute("content")), "en el puente, /reservar no se indexa");
  controlar(await pagina.locator('meta[name="politica-antes-de-pagar"][content="si"]').count(), "falta la marca que lee chequeo_render.py");
  // La presentación: barrio en lugar de la zona, dirección (es pública), horario, matrícula, coberturas y política.
  const cabecera = await pagina.locator("header").first().innerText();
  controlar(cabecera.includes("Calle 7 1234, Tolosa, La Plata") && cabecera.includes("Odontología"), `la cabecera dice: ${cabecera}`);
  const atencion = await pagina.locator("section[aria-labelledby=sobre-atencion]").innerText();
  controlar(/Lunes\s+09:00 a 13:00 y 15:00 a 19:00/.test(atencion) && /Miércoles\s+09:00 a 13:00/.test(atencion), `el horario dice: ${atencion}`);
  controlar(atencion.includes("Matrícula verificada por Aparecé: MP 12345") && atencion.includes("Trabaja con: Particular, IOMA."), "faltan la matrícula o las coberturas");
  for (const frase of EJEMPLO.servicios.politica.frases) await pagina.getByText(frase, { exact: true }).waitFor();
  // Las preguntas son texto del negocio: lo que parece HTML o una orden se ve tal cual, como texto.
  const preguntas = pagina.locator("section[aria-labelledby=sobre-preguntas]");
  for (const p of f.texto_del_negocio.preguntas_frecuentes) {
    await preguntas.getByText(p.pregunta, { exact: true }).waitFor();
    await preguntas.getByText(p.respuesta, { exact: true }).waitFor();
  }
  controlar(!(await pagina.locator("i, b").count()), "una pregunta frecuente metió HTML en la página");
  controlar(!(await pagina.getByText(f.texto_del_negocio.nota).count()), "la nota para agentes se le mostró a la persona");
  await capturar(pagina, "50-pagina-del-negocio.png");
  // Todo eso va antes de los horarios: en el paso del horario ya no está, y la política vuelve arriba del botón.
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await pagina.getByRole("heading", { name: "Elegí el día y el horario" }).waitFor();
  controlar(!(await preguntas.count()), "las preguntas siguen en el paso del horario");
  await hora(pagina, "09:00").click();
  const formulario = pagina.locator("form#datos-del-turno");
  await formulario.getByText("Política de cancelación de este turno").waitFor();
  for (const frase of EJEMPLO.servicios.politica.frases) await formulario.getByText(frase, { exact: true }).waitFor();
  await capturar(pagina, "51-politica-antes-de-pagar.png");
  // Al salir de la página, el link canónico de este negocio no queda puesto en otra.
  await pagina.goto(`${base}/turnos/`);
  controlar(!(await pagina.locator('link[rel="canonical"]').count()), "el link canónico quedó en /turnos/");
});

prueba("si la presentación no llega, igual se reserva viendo la política", async ({ contexto, base }) => {
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    return [404, { detail: "no" }];
  }, { sinPagina: true });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
  await pagina.getByText(EJEMPLO.servicios.politica.frases[0], { exact: true }).waitFor();
  controlar(pedidos.deLaPagina.length === 1, "no pidió la presentación");
  controlar(!(await pagina.locator('script[type="application/ld+json"]').count()), "armó datos estructurados sin la API");
  controlar(!(await pagina.getByRole("heading", { name: "Preguntas frecuentes" }).count()), "mostró preguntas que no llegaron");
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").click();
  await pagina.locator("form#datos-del-turno").getByText(EJEMPLO.servicios.politica.frases[0], { exact: true }).waitFor();
});

prueba("si el negocio cambió su política, no reserva sin mostrar la nueva", async ({ contexto, base }) => {
  const nueva = { ...EJEMPLO.servicios.politica, version: 3, horas_aviso: 48,
    frases: ["Si cancelás con 48 horas o más de anticipación, te devuelven la seña; con menos, no."],
    texto: "Si cancelás con 48 horas o más de anticipación, te devuelven la seña; con menos, no." };
  let cambio = false;
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, cambio ? { ...EJEMPLO.servicios, politica: nueva } : EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/reservas") && p.metodo === "POST") {
      if (p.cuerpo.politica_version !== 3) {
        cambio = true;
        return [409, { detail: "El negocio cambió su política de cancelación desde que la viste. Volvé a pedir los servicios del negocio." }];
      }
      return [201, { ...reservaEn("retenida", { politica: { version: 3, texto: nueva.texto } }), codigo_vale: true }];
    }
    return [200, reservaEn("retenida", { politica: { version: 3, texto: nueva.texto } })];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").click();
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.getByText("El negocio cambió su política de cancelación y todavía no reservamos nada.", { exact: false }).waitFor();
  const formulario = pagina.locator("form#datos-del-turno");
  await formulario.getByText(nueva.frases[0], { exact: true }).waitFor();
  controlar(!(await formulario.getByText(EJEMPLO.servicios.politica.frases[0], { exact: true }).count()), "sigue mostrando la política vieja");
  // No es un horario ocupado: no ofrece elegir otro, y lo escrito sigue ahí. La visita no se contó de nuevo.
  controlar(!(await pagina.getByRole("button", { name: "Elegir otro horario" }).count()), "lo tomó como un horario ocupado");
  controlar(await pagina.getByLabel("Nombre y apellido").inputValue() === "Ana Pérez", "se perdió lo escrito");
  controlar(pedidos.filter((p) => p.ruta.endsWith("/servicios")).at(-1).query === "", "volvió a contar la visita");
  await pagina.getByRole("button", { name: "Reservar y pagar la seña" }).click();
  await pagina.waitForURL(/\/turnos\/\?r=/);
  const posts = pedidos.filter((p) => p.metodo === "POST" && p.ruta.endsWith("/reservas")).map((p) => p.cuerpo);
  controlar(posts.length === 2 && posts[0].politica_version === 2 && posts[1].politica_version === 3, "no reservó con la versión nueva");
  controlar(posts[0].codigo === posts[1].codigo, "cambió el código del pedido");
  await pagina.getByText(nueva.texto, { exact: true }).waitFor();
});

prueba("el pie de /reservar y de /turnos lleva a la privacidad, que dice lo que se guarda", async ({ contexto, base }) => {
  await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios_demo] : [404, { detail: "No existe." }]));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${EJEMPLO.reserva.reserva_id}`);
  controlar(await pagina.getByRole("link", { name: "Privacidad" }).isVisible(), "/turnos no tiene el link de privacidad");
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios_demo.negocio.id}`);
  await pagina.getByRole("link", { name: "Privacidad" }).click();
  await pagina.getByRole("heading", { name: "Privacidad de las reservas" }).waitFor();
  controlar(await pagina.getByText(/nada de salud/).isVisible(), "no dice que no pide datos de salud");
  controlar(await pagina.getByText(/no pasa por Aparecé/).isVisible(), "no dice que la seña va al negocio");
  controlar(await pagina.getByText(/se borran solos 12 meses después del turno/).isVisible(), "no dice cuándo se borran los datos");
  const robots = await pagina.locator('meta[name="robots"]').getAttribute("content");
  controlar(/noindex/.test(robots ?? ""), "la página de privacidad se indexa");
  await capturar(pagina, "40-privacidad.png");
});

prueba("una respuesta de horarios que llega tarde no pisa la del servicio elegido", async ({ contexto, base }) => {
  const control = EJEMPLO.servicios.servicios.find((s) => s.nombre === "Control");
  const deControl = copia(EJEMPLO.horarios);
  deControl.servicio = { ...deControl.servicio, id: control.servicio_id, nombre: "Control", sena: 0 };
  deControl.horarios = deControl.horarios
    .filter((h) => h.inicio.slice(11, 16) === "10:00")
    .map((h) => ({ ...h, horario_id: h.horario_id.replace(/^[^.]+/, "control") }));
  let soltarLimpieza;
  const limpiezaLista = new Promise((r) => (soltarLimpieza = r));
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios") && p.query.includes(control.servicio_id)) return [200, deControl];
    if (p.ruta.endsWith("/horarios")) {
      await limpiezaLista;  // la de Limpieza llega después de la de Control
      return [200, EJEMPLO.horarios];
    }
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await pagina.getByText("Buscando horarios…").waitFor();
  await pagina.getByRole("button", { name: "Cambiar el servicio" }).click();
  await pagina.getByRole("button", { name: /Control/ }).click();
  await hora(pagina, "10:00").waitFor();
  soltarLimpieza();
  await pagina.waitForTimeout(700);
  controlar(!(await hora(pagina, "09:00").count()), "quedaron horarios de Limpieza bajo Control");
  controlar(!(await pagina.getByText("Buscando horarios…").count()), "sigue diciendo «Buscando horarios…»");
  await hora(pagina, "10:00").click();
  await pagina.getByRole("heading", { name: "Tus datos" }).waitFor();
  controlar(await pagina.getByRole("button", { name: "Reservar el turno", exact: true }).isVisible(), "el paso 3 no es el de Control");
});

prueba("el formulario promete el mail solo si la API dice que sale", async ({ contexto, base }) => {
  const sinMails = { ...copia(EJEMPLO.servicios), avisa_por_mail: false };
  const demo = { ...copia(sinMails), negocio: { ...EJEMPLO.servicios.negocio, demo: true } };
  let ficha = EJEMPLO.servicios;
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, ficha];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  for (const [datos, esperado, prohibido] of [
    [EJEMPLO.servicios, "te llega la confirmación", "Guardá el link que te damos"],
    [sinMails, "Guardá el link que te damos al reservar", "te llega la confirmación"],
    [demo, "los mails le llegan solo al equipo de Aparecé", "te llega la confirmación"],
  ]) {
    ficha = datos;
    await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
    await pagina.getByRole("button", { name: /Limpieza/ }).click();
    await hora(pagina, "09:45").click();
    await pagina.getByText(esperado).waitFor();
    controlar(!(await pagina.getByText(prohibido).count()), `dice «${prohibido}»`);
  }
});

prueba("si el negocio dejó de cobrar, no dice «Falta pagar la seña» y no sigue consultando", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO);
  const aviso = "El negocio dejó de tomar señas con Mercado Pago, así que esta reserva ya no se puede confirmar: no " +
    "pagues el link de la seña.";
  const pedidos = await conApi(contexto, async () => [
    200, reservaEn("retenida", { link_pago: null, pago_hasta: null, sin_cobro: true, proximo_paso: aviso }),
  ]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}`);
  await pagina.getByText("Este turno ya no se puede confirmar").waitFor();
  controlar(!(await pagina.getByText("Falta pagar la seña").count()), "dice «Falta pagar la seña»");
  await capturar(pagina, "15-ya-no-se-puede-confirmar.png");
  const antes = pedidos.length;
  await pagina.waitForTimeout(1500);
  controlar(pedidos.length === antes, "sigue consultando");
});

prueba("si no se puede copiar el link, lo muestra para guardarlo", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO);
  await contexto.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: () => Promise.reject(new Error("no se deja")) },
      configurable: true,
    });
  });
  await conApi(contexto, async () => [200, reservaEn("confirmada")]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}`);
  await pagina.getByRole("button", { name: "Copiar el link" }).click();
  await pagina.getByText("No pudimos copiarlo").waitFor();
  const valor = await pagina.locator("input[readonly]").inputValue();
  controlar(valor.endsWith(`/turnos/#r=${id}&c=${CODIGO}`), `el link que muestra no sirve: ${valor}`);
  await capturar(pagina, "16-link-sin-portapapeles.png");
});

prueba("«Ver más días» con una semana sin horarios lo dice, y el siguiente trae los que siguen", async ({ contexto, base }) => {
  // La primera tanda trae días; la segunda (vacaciones) viene vacía; la tercera, con un día. Antes, la segunda no
  // cambiaba nada en la pantalla y parecía que no había más turnos.
  const vacia = { ...copia(EJEMPLO.horarios), desde: "2026-12-23", hasta: "2026-12-29", horarios: [] };
  const despues = copia(EJEMPLO.horarios);
  despues.desde = "2026-12-30";
  despues.hasta = "2027-01-05";
  despues.horarios = despues.horarios.slice(0, 1).map((h) => ({ ...h, inicio: "2026-12-30" + h.inicio.slice(10),
    fin: "2026-12-30" + h.fin.slice(10), dia_semana: "miércoles" }));
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios") && p.query.includes("desde=2026-12-23")) return [200, vacia];
    if (p.ruta.endsWith("/horarios") && p.query.includes("desde=2026-12-30")) return [200, despues];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").first().waitFor();
  await pagina.getByRole("button", { name: "Ver más días" }).click();
  await pagina.getByText(/^No hay horarios libres del .+ al .+\. Probá con los días que siguen\.$/).waitFor();
  await pagina.getByRole("button", { name: "Ver más días" }).click();
  await pagina.getByRole("button", { name: /^mié/ }).waitFor();
  controlar(!(await pagina.getByText(/^No hay horarios libres del/).count()), "el aviso de la semana vacía queda después de traer más días");
});

prueba("los avisos escritos para agentes no se le muestran a la persona", async ({ contexto, base }) => {
  // Un negocio real con un servicio con seña y sin Mercado Pago conectado: la API manda en «avisos» un texto para
  // agentes («…se_puede_reservar = false… No los ofrezcas…»). Con más horarios de los que entran, manda otro.
  const sinSenas = EJEMPLO.servicios_sin_senas;
  const control = sinSenas.servicios.find((s) => s.nombre === "Control");
  const paraLaPersona = "Hoy se puede reservar hasta el 2027-02-14: los días que siguen todavía no se ofrecen.";
  const horarios = copia(EJEMPLO.horarios);
  horarios.servicio = { ...horarios.servicio, id: control.servicio_id, nombre: "Control", sena: 0 };
  horarios.hay_mas = true;
  horarios.avisos = ["Hay más horarios: pedilos de nuevo con desde = 2026-12-23.", paraLaPersona];
  let ficha = sinSenas;
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, ficha];
    if (p.ruta.endsWith("/horarios")) return [200, horarios];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  const deAgentes = async () => /se_puede_reservar|No los ofrezcas|pedilos de nuevo|desde =/.test(await pagina.locator("body").innerText());
  await pagina.goto(`${base}/reservar/?n=${sinSenas.negocio.id}`);
  await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
  controlar(!(await deAgentes()), "muestra el aviso de las señas, que es para agentes");
  // Lo que la persona necesita saber lo dice el servicio, que sigue sin poder elegirse. Arriba no queda un recuadro vacío.
  controlar(await pagina.getByRole("button", { name: /Limpieza/ }).isDisabled(), "deja elegir un servicio que no se puede reservar");
  controlar((await pagina.getByText("Este negocio todavía no toma reservas con seña").count()) === 1,
    "el servicio sin seña disponible no lo dice una sola vez");
  controlar(!(await pagina.getByRole("note").count()), "queda el recuadro de avisos sin nada para decir");
  await capturar(pagina, "17-servicio-sin-senas.png");
  // En los horarios, lo mismo: el aviso para la persona se muestra y el de «pedilos de nuevo con desde», no.
  await pagina.getByRole("button", { name: /Control/ }).click();
  await pagina.getByText(paraLaPersona).waitFor();
  controlar(!(await deAgentes()), "muestra el aviso de «hay más horarios», que es para agentes");
  // En el demo, el aviso de demostración sigue saliendo aunque llegue junto con el de agentes.
  const deDemo = EJEMPLO.servicios_demo.avisos[0];
  ficha = { ...copia(sinSenas), negocio: { ...sinSenas.negocio, demo: true }, avisos: [deDemo, ...sinSenas.avisos] };
  await pagina.goto(`${base}/reservar/?n=${sinSenas.negocio.id}`);
  await pagina.getByText(deDemo).waitFor();
  controlar(!(await deAgentes()), "en el demo muestra el aviso de las señas, que es para agentes");
  controlar((await pagina.getByRole("note").locator("p").count()) === 1, "en el demo, el recuadro no trae solo el aviso de demostración");
});

prueba("en el negocio de demostración, la confirmada es una reserva de prueba: nunca dice «Turno confirmado»", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO, null, { conLink: false });
  // Lo que contesta la API en el demo con un servicio sin seña: estado «confirmada», pero no hay turno real.
  const demo = EJEMPLO.servicios_demo;
  const dePrueba = reservaEn("confirmada", {
    negocio: { ...EJEMPLO.reserva.negocio, id: demo.negocio.id, nombre: demo.negocio.nombre, direccion: null, telefono: null, demo: true },
    servicio: { ...EJEMPLO.reserva.servicio, sena: 0 },
    sena_pagada: false,
    proximo_paso: "Reserva de prueba en un negocio inventado: no hay turno real. La reserva de prueba quedó registrada. " +
      "Con el link que te dio la página web al reservar ves o cancelás el turno; guardá también el número de reserva.",
    avisos: demo.avisos,
  });
  await conApi(contexto, async () => [200, dePrueba]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}`);
  await pagina.getByText("La reserva de prueba quedó registrada").waitFor();
  const texto = await pagina.locator("body").innerText();
  controlar(!/turno confirmado/i.test(texto), "dice «Turno confirmado» y no hay turno real");
  controlar(await pagina.getByText("Reserva de prueba registrada", { exact: true }).isVisible(), "el título no dice que es una reserva de prueba");
  controlar(texto.includes("no hay turno real"), "no muestra lo que dice la API");
  controlar((await pagina.getByText(/Negocio de demostración/).count()) === 1, "el aviso de demostración no sale una sola vez");
  // Lo demás, como en cualquier confirmada: con quién y cuándo, el link y cancelar.
  controlar(texto.includes(`con ${dePrueba.recurso.nombre}`) && texto.includes(dePrueba.inicio.slice(11, 16)), "no dice cuándo ni con quién");
  controlar(await pagina.getByRole("button", { name: "Copiar el link" }).isVisible(), "no ofrece guardar el link");
  controlar(await pagina.getByRole("button", { name: "Cancelar el turno" }).isVisible(), "no ofrece cancelar");
  await capturar(pagina, "18-reserva-de-prueba.png");
});

prueba("con el turno terminado (410) muestra lo que dice la API y no manda a buscar con el teléfono", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  // Lo que contesta la API con el código de esa reserva cuando el turno ya terminó. Con el teléfono daría 404.
  const vencido = "Ese código venció cuando terminó el turno: ya no sirve para ver ni cancelar la reserva. Si " +
    "necesitás algo de ese turno, comunicate con el negocio.";
  const pedidos = await conApi(contexto, async (p) =>
    p.cuerpo?.codigo === CODIGO ? [410, { detail: vencido }] : [404, { detail: "No existe." }],
  );
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByText(vencido).waitFor();
  // Es una pantalla final: no sigue buscando ni consultando, y no ofrece el teléfono (que para un turno terminado tampoco sirve).
  await pagina.waitForTimeout(6000);
  const texto = await pagina.locator("body").innerText();
  controlar(!/Buscando tu turno/.test(texto), "sigue diciendo «Buscando tu turno…»");
  controlar(pedidos.length === 1, `siguió consultando: ${pedidos.length} pedidos`);
  controlar(!/buscarla con tu teléfono|No encontramos/i.test(texto), "manda a buscarla con el teléfono");
  controlar(!(await pagina.getByLabel("Teléfono con el que reservaste").count()), "abre el formulario del teléfono");
  await capturar(pagina, "19-codigo-vencido.png");
  // El código no se borra a ciegas: al recargar, la pestaña pregunta de nuevo con él y muestra lo mismo.
  await pagina.reload();
  await pagina.getByText(vencido).waitFor();
  controlar(pedidos.length === 2 && pedidos[1].cuerpo?.codigo === CODIGO, "al recargar no consultó con el código");
});

prueba("con un código que no es de esa reserva (404), avisa y pasa a pedir el teléfono", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  const pedidos = await conApi(contexto, async (p) =>
    p.cuerpo?.telefono === "221 555-1234" ? [200, reservaEn("confirmada")] : [404, { detail: "No existe." }],
  );
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByText("No encontramos una reserva con ese número y ese código").waitFor();
  controlar(pedidos.length === 1 && pedidos[0].cuerpo?.codigo === CODIGO, "no consultó con el código del link");
  await pagina.getByLabel("Teléfono con el que reservaste").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Ver el turno" }).click();
  await pagina.getByText("Turno confirmado", { exact: true }).waitFor();
});

// --- Día 6: via y la página para compartir ---

// --- La lista de espera (mejora 3) ---

const ESPERA_ID = "e5a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3";
const ESPERA = {
  estado: "pendiente",
  negocio: { id: EJEMPLO.servicios.negocio.id, nombre: EJEMPLO.servicios.negocio.nombre, demo: false },
  servicio: { id: EJEMPLO.servicios.servicios[0].servicio_id, nombre: "Limpieza", duracion_minutos: 45, precio: 30000, sena: 5000 },
  desde: "2026-12-16",
  hasta: "2026-12-22",
  minutos_para_tomarlo: 20,
  horas_para_confirmar: 24,
  email: "a***@ejemplo.com.ar",
  telefono: null,
  avisa: true,
  proximo_paso: "Te mandamos un mail para confirmar. No es una reserva: todavía no hay turno.",
  avisos: [],
};

// Un turno que se le ofreció a alguien de la lista de espera: retenido, todavía sin link de pago.
const ofertaEn = (cambios = {}) => reservaEn("retenida", {
  oferta: true, oferta_tomada_en: null, link_pago: null, pago_hasta: null, recibe_codigo: true,
  proximo_paso: "Este turno se liberó y está guardado para vos, por la lista de espera.", ...cambios,
});

prueba("lista de espera: sin horarios aparece «Avisame si se libera», se anota con el email y dice que falta confirmar", async ({ contexto, base }) => {
  const vacia = { ...copia(EJEMPLO.horarios), horarios: [] };
  let respuesta = [201, ESPERA];
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, vacia];
    if (p.ruta.endsWith("/espera")) return respuesta;
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await pagina.getByText(/^No quedan horarios libres hasta el/).waitFor();
  await capturar(pagina, "60-espera-sin-horarios.png");
  await pagina.getByRole("button", { name: "Avisame si se libera" }).click();
  await pagina.getByRole("heading", { name: "Avisame si se libera" }).waitFor();
  // Dice que no es una reserva y que la seña se paga al tomar el turno, antes de dejar ningún dato.
  await pagina.getByText(/No es una\s+reserva y puede que no se libere ninguno\./).waitFor();
  await pagina.getByText(/pagando la seña de \$5\.000 con Mercado Pago/).waitFor();
  await pagina.getByText("No escribas el motivo de la consulta ni datos de salud.", { exact: false }).waitFor();
  controlar((await pagina.locator("form textarea").count()) === 0, "la lista de espera tiene un campo de texto libre");
  await capturar(pagina, "61-espera-formulario.png");

  // El email es obligatorio: sin él, el navegador no manda nada.
  await pagina.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await pagina.getByRole("button", { name: "Anotarme en la lista de espera" }).click();
  controlar(!pedidos.some((p) => p.ruta.endsWith("/espera")), "se anotó sin email");
  await pagina.getByLabel("Email").fill("ana@ejemplo.com.ar");

  // Si la API dice que no (ya está en 3 listas), se muestra su texto y no dice que quedó.
  respuesta = [409, { detail: "Ese email o ese teléfono ya está en 3 listas de espera, que es el máximo." }];
  await pagina.getByRole("button", { name: "Anotarme en la lista de espera" }).click();
  await pagina.getByText("Ese email o ese teléfono ya está en 3 listas de espera, que es el máximo.").waitFor();
  controlar(!(await pagina.getByText("Te mandamos un mail para confirmar", { exact: true }).count()), "dice que mandó el mail con un 409");

  respuesta = [201, ESPERA];
  await pagina.getByRole("button", { name: "Anotarme en la lista de espera" }).click();
  await pagina.getByText("Te mandamos un mail para confirmar", { exact: true }).waitFor();
  await pagina.getByText(/No es una reserva: todavía no tenés turno\./).waitFor();
  await pagina.getByText(/Fue a a\*\*\*@ejemplo\.com\.ar: tocá el botón de ese mail \(vale 24 horas\)\. Hasta que no confirmes, no estás en la lista\./).waitFor();
  // El link para salir va solo por mail: en la pantalla lo vería cualquiera que se anote con el email de otra persona.
  controlar(!(await pagina.getByRole("link", { name: "Salir de la lista de espera" }).count()), "muestra el link para salir");
  await capturar(pagina, "62-espera-anotada.png");

  const post = pedidos.filter((p) => p.ruta.endsWith("/espera")).at(-1);
  controlar(post.ruta === `/api/reservas/negocios/${EJEMPLO.servicios.negocio.id}/espera`, `anotó en ${post.ruta}`);
  // Solo los días sin horarios que estaba mirando, y ni un campo de más. Sin teléfono, no lo manda.
  controlar(JSON.stringify(post.cuerpo) === JSON.stringify({
    servicio_id: EJEMPLO.servicios.servicios[0].servicio_id, desde: vacia.desde, hasta: vacia.hasta,
    nombre: "Ana Pérez", email: "ana@ejemplo.com.ar" }), `pedido: ${JSON.stringify(post.cuerpo)}`);
  controlar(await pagina.evaluate(() => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes("ana@")),
    "guardó el email en el navegador");
});

prueba("lista de espera: con horarios no se ofrece, y tampoco si el negocio no la tiene o es una prueba", async ({ contexto, base }) => {
  const vacia = { ...copia(EJEMPLO.horarios), horarios: [] };
  let servicios = EJEMPLO.servicios;
  let horarios = EJEMPLO.horarios;
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, servicios];
    if (p.ruta.endsWith("/horarios")) return [200, horarios];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  const boton = pagina.getByRole("button", { name: "Avisame si se libera" });
  // Con horarios libres se reserva: la lista de espera es para cuando no hay.
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await hora(pagina, "09:00").first().waitFor();
  controlar(!(await boton.count()), "ofrece la lista de espera habiendo horarios");
  // Sin horarios, en un negocio que no tiene lista de espera (o con una API de antes, que no manda el campo).
  horarios = vacia;
  for (const sin of [{ ...EJEMPLO.servicios, lista_de_espera: false }, (({ lista_de_espera, ...resto }) => resto)(EJEMPLO.servicios)]) {
    servicios = sin;
    await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
    await pagina.reload();
    await pagina.getByRole("button", { name: /Limpieza/ }).click();
    await pagina.getByText(/^No quedan horarios libres hasta el/).waitFor();
    controlar(!(await boton.count()), "ofrece la lista de espera en un negocio que no la tiene");
  }
  // En el de demostración se puede probar, y dice que los avisos no le llegan a la persona.
  servicios = EJEMPLO.servicios_demo;
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios_demo.negocio.id}`);
  await pagina.getByRole("button", { name: new RegExp(EJEMPLO.servicios_demo.servicios[0].nombre) }).first().click();
  await boton.click();
  await pagina.getByText("En el negocio de demostración la lista de espera es de prueba: los avisos le llegan solo al equipo de Aparecé.").waitFor();
});

prueba("oferta de la lista de espera con seña: muestra el turno, la política y hasta cuándo; tomarla lleva a pagar y nunca dice confirmado", async ({ contexto, base }) => {
  const oferta = ofertaEn();
  let tomada = false;
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/oferta")) {
      tomada = true;
      return [200, reservaEn("retenida", { oferta: true, oferta_tomada_en: null })];
    }
    if (p.ruta.endsWith("/consulta")) return [200, tomada ? reservaEn("retenida", { oferta: true, oferta_tomada_en: null }) : oferta];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}#o=${oferta.reserva_id}&c=${CODIGO}`);
  await pagina.getByRole("heading", { name: "Se liberó un turno" }).waitFor();
  await pagina.getByText(new RegExp(`hasta las ${oferta.vence.slice(11, 16)}`)).first().waitFor();
  await pagina.getByText("con Dra. Ana").waitFor();
  await pagina.getByText("Seña para confirmarlo: $5.000").waitFor();
  // La política de cancelación, igual que antes de pagar, adentro del formulario y arriba del botón.
  const formulario = pagina.locator("section[aria-labelledby=titulo-oferta] form");
  await formulario.getByText("Política de cancelación de este turno").waitFor();
  await formulario.getByText(EJEMPLO.reserva.politica.texto, { exact: true }).waitFor();
  await formulario.getByText(/Hasta que no se paga, el turno no está confirmado\./).waitFor();
  controlar(!(await pagina.getByText(/Turno confirmado|turno confirmado|Reserva confirmada/).count()), "dice confirmado antes del pago");
  // Dejó el teléfono al anotarse: no se lo pide de nuevo.
  controlar(!(await pagina.getByLabel("Teléfono (con característica)").count()), "pide el teléfono que ya tenía");
  await capturar(pagina, "63-oferta-con-sena.png");
  const consulta = pedidos.find((p) => p.ruta.endsWith("/consulta"));
  controlar(consulta.cuerpo.codigo === CODIGO && consulta.ruta.includes(oferta.reserva_id), "no consultó la oferta con el código del link");
  // El código sale de la barra (queda solo en la pestaña) y al recargar la oferta sigue ahí.
  controlar(pagina.url().endsWith(`#o=${oferta.reserva_id}`), `la barra quedó en ${pagina.url()}`);
  await pagina.reload();
  await pagina.getByRole("heading", { name: "Se liberó un turno" }).waitFor();

  await pagina.getByRole("button", { name: "Tomar el turno y pagar la seña de $5.000" }).click();
  await pagina.waitForURL(/\/turnos\/\?r=/);
  // En /turnos/ el pago es la acción principal, con el Mercado Pago del negocio; sigue sin estar confirmado.
  await pagina.getByRole("button", { name: "Pagar la seña de $5.000 con Mercado Pago" }).waitFor();
  controlar(!(await pagina.getByText("Turno confirmado", { exact: true }).count()), "dice confirmado sin el pago");
  const post = pedidos.find((p) => p.ruta.endsWith("/oferta"));
  controlar(post.ruta === `/api/reservas/reservas/${oferta.reserva_id}/oferta`, `tomó en ${post.ruta}`);
  controlar(JSON.stringify(post.cuerpo) === JSON.stringify({ codigo: CODIGO }), `pedido: ${JSON.stringify(post.cuerpo)}`);
  controlar(!pagina.url().includes(CODIGO), "el código quedó en la dirección");
});

prueba("oferta sin seña y sin teléfono: lo pide, la toma y va al turno; rechazarla la pasa a otra persona", async ({ contexto, base }) => {
  const sinSena = { servicio: { ...EJEMPLO.reserva.servicio, nombre: "Control", sena: 0 }, falta_pagar_sena: false,
    cliente: { nombre: "Ana Pérez", telefono: "", email: "a***@ejemplo.com.ar" } };
  const oferta = ofertaEn(sinSena);
  const NUEVA = "c0nf1rmadac0nf1rmadac0nf1rmada00";
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    if (p.ruta.endsWith("/oferta")) {
      return p.cuerpo.telefono === "221 555-1234"
        ? [200, reservaEn("confirmada", { ...sinSena, reserva_id: NUEVA, sena_pagada: false, oferta: false,
            cliente: { ...sinSena.cliente, telefono: "******1234" }, proximo_paso: "Turno confirmado." })]
        : [422, { detail: "El teléfono no parece de Argentina." }];
    }
    if (p.ruta.endsWith("/cancelacion")) return [200, ofertaEn({ ...sinSena, estado: "vencida" })];
    if (p.ruta.endsWith("/consulta")) {
      return p.ruta.includes(NUEVA) ? [200, reservaEn("confirmada", { ...sinSena, reserva_id: NUEVA, sena_pagada: false,
        proximo_paso: "Turno confirmado." })] : [200, oferta];
    }
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  const link = `${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}#o=${oferta.reserva_id}&c=${CODIGO}`;
  await pagina.goto(link);
  await pagina.getByRole("heading", { name: "Se liberó un turno" }).waitFor();
  controlar(!(await pagina.getByText(/Seña para confirmarlo/).count()), "habla de seña en un turno sin seña");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555");
  await pagina.getByRole("button", { name: "Tomar el turno", exact: true }).click();
  await pagina.getByText("El teléfono no parece de Argentina.").waitFor();
  await capturar(pagina, "64-oferta-sin-sena.png");
  await pagina.getByLabel("Teléfono (con característica)").fill("221 555-1234");
  await pagina.getByRole("button", { name: "Tomar el turno", exact: true }).click();
  await pagina.waitForURL(new RegExp(`/turnos/\\?r=${NUEVA}$`));
  await pagina.getByText("Turno confirmado", { exact: true }).waitFor();
  // El código del mail quedó para ver y cancelar el turno que se hizo.
  const consulta = pedidos.filter((p) => p.ruta.endsWith("/consulta")).at(-1);
  controlar(consulta.ruta.includes(NUEVA) && consulta.cuerpo.codigo === CODIGO, "no consultó el turno nuevo con el código del mail");

  // Rechazarla: el turno pasa a otra persona y dice que sigue en la lista.
  await pagina.goto(`${base}/reservar/privacidad/`);
  await pagina.goto(link);
  await pagina.getByRole("button", { name: "No lo quiero: que pase a otra persona" }).click();
  await pagina.getByText("Listo: el turno quedó para otra persona").waitFor();
  controlar(pedidos.at(-1).ruta.endsWith(`/reservas/${oferta.reserva_id}/cancelacion`) && pedidos.at(-1).cuerpo.codigo === CODIGO,
    "no soltó la oferta con su código");
  // De ahí se vuelve a la página del negocio, sin el código en la barra.
  await pagina.getByRole("button", { name: "Ver los horarios del negocio" }).click();
  await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
  controlar(!pagina.url().includes("#") && !pagina.url().includes(CODIGO), `la barra quedó en ${pagina.url()}`);
});

prueba("oferta que ya venció, que ya se tomó o con un link que no es: lo dice y no ofrece tomarla", async ({ contexto, base }) => {
  let respuesta = [200, ofertaEn({ estado: "vencida", vence: null })];
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/consulta")) return respuesta;
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  const link = `${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}#o=${EJEMPLO.reserva.reserva_id}&c=${CODIGO}`;
  const tomar = pagina.getByRole("button", { name: /^Tomar el turno/ });
  await pagina.goto(link);
  await pagina.getByText("Este turno ya no está guardado para vos").waitFor();
  controlar(!(await tomar.count()), "ofrece tomar una oferta vencida");
  await capturar(pagina, "65-oferta-vencida.png");

  respuesta = [200, ofertaEn({ estado: "vencida", vence: null, oferta_tomada_en: "c0nf1rmadac0nf1rmadac0nf1rmada00" })];
  await pagina.reload();
  await pagina.getByText("Ya tomaste este turno").waitFor();
  await pagina.getByRole("button", { name: "Ver mi turno" }).waitFor();
  controlar(!(await tomar.count()), "ofrece tomar una oferta que ya se tomó");

  respuesta = [404, { detail: "No encontramos una reserva con ese número y ese código." }];
  await pagina.reload();
  await pagina.getByText("No encontramos ese turno").waitFor();
  await pagina.getByText(/Este link ya no anda/).waitFor();
  // Un fragmento con otra forma no es una oferta: se abre la página de siempre.
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}#o=${EJEMPLO.reserva.reserva_id}&c=corto`);
  await pagina.reload();
  await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
});

prueba("lista de espera: confirmar el email pide un toque, no guarda el código y dice si quedó en la lista", async ({ contexto, base }) => {
  const CODIGO = "Cd5_".repeat(8);
  const confirmada = {
    en_la_lista: true, negocio: ESPERA.negocio, servicio: "Limpieza", desde: ESPERA.desde, hasta: ESPERA.hasta,
    minutos_para_tomarlo: 20,
  };
  const VENCIDO = "Ese link para confirmar ya venció: valía 24 horas o hasta que terminaran los días que pediste.";
  let respuesta = [200, confirmada];
  const pedidos = await conApi(contexto, async () => respuesta);
  const pagina = await contexto.newPage();
  const abrir = async (codigo = CODIGO) => {
    await pagina.goto(`${base}/reservar/espera/?e=${ESPERA_ID}#c=${codigo}`);
    await pagina.reload();
    await pagina.getByText("Confirmá tu lugar en la lista de espera").waitFor();
  };
  const boton = pagina.getByRole("button", { name: "Confirmar y quedar en la lista" });
  await abrir();
  controlar(!pedidos.length, "confirmó con solo abrir el link");
  await capturar(pagina, "67-espera-confirmar.png");
  await boton.click();
  await pagina.getByText("Listo: estás en la lista de espera").waitFor();
  await pagina.getByText(/No es una reserva: todavía no tenés turno\./).waitFor();
  await capturar(pagina, "68-espera-confirmada.png");
  controlar(pedidos.length === 1 && pedidos[0].ruta === `/api/reservas/espera/${ESPERA_ID}/confirmacion` &&
    JSON.stringify(pedidos[0].cuerpo) === JSON.stringify({ codigo: CODIGO }), `pedidos: ${JSON.stringify(pedidos)}`);
  controlar(await pagina.evaluate((c) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes(c), CODIGO),
    "guardó el código");
  // Ya no está (salió, tomó un turno o pasaron los días): no dice que está en la lista.
  respuesta = [200, { ...confirmada, en_la_lista: false }];
  await abrir();
  await boton.click();
  await pagina.getByText("Ese lugar en la lista ya no está").waitFor();
  respuesta = [410, { detail: VENCIDO }];
  await abrir();
  await boton.click();
  await pagina.getByText(VENCIDO).waitFor();
  controlar(!(await pagina.getByText("Listo: estás en la lista de espera").count()), "dice que quedó con un 410");
  // Con la página abierta, el otro link del mail (el de salir) muestra lo suyo sin recargar.
  await pagina.goto(`${base}/reservar/espera/?e=${ESPERA_ID}#k=${"Kq7-".repeat(8)}`);
  await pagina.getByText("¿Querés salir de la lista de espera?").waitFor();
});

prueba("lista de espera: salir pide un toque y no guarda la llave", async ({ contexto, base }) => {
  const LLAVE = "Kq7-".repeat(8);
  const pedidos = await conApi(contexto, async (p) =>
    p.cuerpo?.llave === LLAVE ? [200, { en_la_lista: false }] : [404, { detail: "Ese link para salir de la lista de espera no anda." }]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/espera/?e=${ESPERA_ID}#k=${LLAVE}`);
  await pagina.getByText("¿Querés salir de la lista de espera?").waitFor();
  controlar(!pedidos.length, "salió de la lista con solo abrir el link");
  await capturar(pagina, "66-espera-baja.png");
  await pagina.getByRole("button", { name: "Salir de la lista de espera" }).click();
  await pagina.getByText("Listo: saliste de la lista de espera").waitFor();
  controlar(pedidos.length === 1 && pedidos[0].ruta === `/api/reservas/espera/${ESPERA_ID}/baja` &&
    JSON.stringify(pedidos[0].cuerpo) === JSON.stringify({ llave: LLAVE }), `pedidos: ${JSON.stringify(pedidos)}`);
  controlar(await pagina.evaluate((k) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes(k), LLAVE),
    "guardó la llave");
  await pagina.goto(`${base}/reservar/espera/?e=${ESPERA_ID}#k=${"x".repeat(32)}`);
  await pagina.reload();
  await pagina.getByRole("button", { name: "Salir de la lista de espera" }).click();
  await pagina.getByText("Ese link para salir de la lista de espera no anda.").waitFor();
  await pagina.goto(`${base}/reservar/espera/?e=${ESPERA_ID}`);
  await pagina.reload();
  await pagina.getByText("A este link le falta una parte").waitFor();
});

const JSQR = createRequire(import.meta.url).resolve("jsqr/dist/jsQR.js");

// Lee el QR de una imagen de la página con jsQR, en el navegador (como lo leería la cámara de otro celular).
async function leerQr(pagina, selector, lado = 0) {
  await pagina.addScriptTag({ path: JSQR });
  return pagina.evaluate(
    async ([sel, ladoPedido]) => {
      const img = document.querySelector(sel);
      if (!img) return null;
      await img.decode();
      const ancho = ladoPedido || img.naturalWidth;
      const alto = ladoPedido || img.naturalHeight;
      const lienzo = document.createElement("canvas");
      lienzo.width = ancho;
      lienzo.height = alto;
      const ctx = lienzo.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, ancho, alto);
      ctx.drawImage(img, 0, 0, ancho, alto);
      const leido = window.jsQR(ctx.getImageData(0, 0, ancho, alto).data, ancho, alto);
      return leido ? leido.data : null;
    },
    [selector, lado],
  );
}

// --- Arreglos de la prueba en Windows (18/12/2026) ---

const negocioDemo = () => {
  const demo = EJEMPLO.servicios_demo;
  return { ...EJEMPLO.reserva.negocio, id: demo.negocio.id, nombre: demo.negocio.nombre, direccion: null, telefono: null, demo: true };
};

prueba("demo con seña simulada: el título dice «Seña simulada», no «Falta pagar la seña»", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO, iso(ahora + 14 * MINUTO), { conLink: false });
  const simulada = reservaEn("retenida", { negocio: negocioDemo(), link_pago: null, pago_hasta: null, avisos: EJEMPLO.servicios_demo.avisos,
    proximo_paso: "Falta pagar la seña, pero en este negocio de demostración no se cobra: no hay link de pago. El turno queda " +
      "retenido 15 minutos. Después vence sola." });
  await conApi(contexto, async () => [200, simulada]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?r=${id}`);
  await pagina.getByText("Seña simulada", { exact: true }).waitFor();
  controlar(!(await pagina.getByText("Falta pagar la seña", { exact: true }).count()), "en el demo dice «Falta pagar la seña»");
  await capturar(pagina, "25-sena-simulada.png");
  // El demo con Mercado Pago conectado y el link vencido también llega sin link_pago: ahí no es una seña simulada
  // (revisión del PR 7).
  const vencido = "El link de la seña ya no cobra (cobraba hasta las 10:12), así que esta reserva ya no se puede " +
    "confirmar. Se libera sola a las 10:15: después de esa hora podés reservar de nuevo. Si ya pagaste, la " +
    "confirmación puede tardar un par de minutos.";
  await conApi(contexto, async () => [200, { ...simulada, proximo_paso: vencido }]);
  await pagina.reload();
  await pagina.getByText(vencido).waitFor();
  controlar(!(await pagina.getByText("Seña simulada").count()), "con el link vencido dice «Seña simulada»");
  // En un negocio real sin link de pago sigue diciendo «Falta pagar la seña».
  await conApi(contexto, async () => [200, reservaEn("retenida", { link_pago: null, pago_hasta: null })]);
  await pagina.reload();
  await pagina.getByText("Falta pagar la seña", { exact: true }).waitFor();
});

prueba("la pantalla de la reserva dice «Con este link…» y el bloque del link repite servicio, día y hora", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  await sembrar(contexto, id, CODIGO);
  const delApi = "Turno confirmado: la seña está paga. Con el link que te dio la página web al reservar ves o " +
    "cancelás el turno; guardá también el número de reserva.";
  const confirmada = reservaEn("confirmada", { proximo_paso: delApi });
  await conApi(contexto, async () => [200, confirmada]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByText("Con este link ves o cancelás el turno").waitFor();
  const texto = await pagina.locator("body").innerText();
  controlar(!texto.includes("que te dio la página web"), "sigue diciendo «el link que te dio la página web»");
  const bloque = pagina.locator("section", { has: pagina.getByRole("button", { name: "Copiar el link" }) });
  const delBloque = await bloque.innerText();
  controlar(delBloque.includes(confirmada.servicio.nombre), `el bloque del link no dice el servicio: ${delBloque}`);
  controlar(delBloque.includes(confirmada.dia_semana) && delBloque.includes(confirmada.inicio.slice(11, 16)),
    `el bloque del link no dice el día y la hora: ${delBloque}`);
  await capturar(pagina, "27-turno-con-el-link.png");
});

prueba("el 404 de /turnos/NÚMERO/ habla del turno y el de /reservar/ALGO/, del link; el del resto del sitio no cambia", async ({ contexto, base }) => {
  const pagina = await contexto.newPage();
  const respuesta = await pagina.goto(`${base}/turnos/${EJEMPLO.reserva.reserva_id}/`);
  controlar(respuesta.status() === 404, `no respondió 404: ${respuesta.status()}`);
  await pagina.getByText("No encontramos ese turno").waitFor();
  const texto = await pagina.locator("body").innerText();
  controlar(/revisá el link/i.test(texto) && /comunicate con el negocio/i.test(texto), "no dice qué hacer con el turno");
  controlar(!/informe|diagn[oó]stico/i.test(texto), "habla del informe o del diagnóstico");
  controlar(!(await pagina.locator('a[href*="wa.me"], a[href*="whatsapp"]').count()), "manda al WhatsApp de Aparecé");
  await capturar(pagina, "28-turno-404.png");
  await pagina.goto(`${base}/reservar/consultorio-demo/`);
  await pagina.getByText("Este link de reservas no abre").waitFor();
  controlar(!/informe|diagn[oó]stico/i.test(await pagina.locator("body").innerText()), "un link de reservas habla del informe");
  controlar(await pagina.getByRole("link", { name: "Buscar un turno" }).getAttribute("href") === "/reservar/buscar/", "no lleva al buscador");
  await pagina.goto(`${base}/no-existe/`);
  await pagina.getByText("Esta página no existe").waitFor();
  controlar((await pagina.locator("body").innerText()).includes("informe"), "el 404 del resto del sitio cambió");
});

prueba("la página para reservar manda la via de su dirección, de la lista fija", async ({ contexto, base }) => {
  const pedidos = await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
  const id = EJEMPLO.servicios.negocio.id;
  for (const [enLaDireccion, mandada] of [["QR", "qr"], ["whatsapp_link", "whatsapp_link"], ["google", "google"], ["tiktok", "otro"], ["", "link"]]) {
    const pagina = await contexto.newPage();
    await pagina.goto(`${base}/reservar/?n=${id}&via=${encodeURIComponent(enLaDireccion)}`);
    await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
    const ultimo = pedidos.filter((p) => p.ruta.endsWith("/servicios")).at(-1);
    controlar(ultimo.query === `?via=${mandada}`, `con via=${enLaDireccion} pidió ${ultimo.query}`);
    // La dirección de la página que va en los datos estructurados sigue limpia, sin via.
    await pagina.locator('script[type="application/ld+json"]').waitFor({ state: "attached" });
    const pedida = pedidos.deLaPagina.at(-1).url;
    controlar(pedida === `${base}/reservar/?n=${id}`, `pidió los datos estructurados para ${pedida}`);
    await pagina.close();
  }
});

prueba("compartir: cada link lleva su via y el QR lleva exactamente al link con via=qr", async ({ contexto, base }) => {
  await contexto.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const pedidos = await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
  const id = EJEMPLO.servicios.negocio.id;
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/compartir/?n=${id}`);
  await pagina.getByRole("heading", { name: "Código QR" }).waitFor();
  await pagina.locator('img[data-qr="pantalla"]').waitFor();
  await pagina.locator('img[data-qr="historia"]').waitFor();
  // Mirar esta página no cuenta como visita: pide los servicios sin via.
  const servicios = pedidos.filter((p) => p.ruta.endsWith("/servicios"));
  controlar(servicios.length === 1 && servicios[0].query === "", `pidió los servicios con ${servicios[0]?.query}`);
  // Sin RESERVAS_WEB_URL (la build de la prueba no la tiene), el aviso grande de dirección de prueba.
  const alerta = pagina.getByRole("alert").filter({ hasText: "Este QR apunta a una dirección de prueba. No lo imprimas para un negocio real." });
  controlar(await alerta.isVisible(), "no avisa que el QR apunta a una dirección de prueba");
  // Arreglos del 18/12: más grande, arriba de todo, y repetido en la historia y en el cartel.
  const tamAviso = await alerta.locator("p").first().evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  controlar(tamAviso >= 22, `el aviso de dirección de prueba es chico: ${tamAviso}px`);
  const arriba = await pagina.evaluate(() => {
    const aviso = document.querySelector('[role="alert"]');
    const titulo = document.querySelector("h1");
    return !!aviso && !!titulo && !!(aviso.compareDocumentPosition(titulo) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  controlar(arriba, "el aviso de dirección de prueba no está arriba de todo");
  const altHistoria = await pagina.locator('img[data-qr="historia"]').getAttribute("alt");
  controlar(/dirección de prueba/i.test(altHistoria) && altHistoria.includes("dejá la seña"), `la historia no lo dice: ${altHistoria}`);
  const texto = await pagina.locator("body").innerText();
  controlar(texto.includes(EJEMPLO.servicios.negocio.nombre), "no muestra el nombre del negocio");
  controlar(!(await pagina.locator("b").count()), "el nombre del negocio metió HTML en la página");
  const esperado = (via) => `${base}/reservar/?n=${id}&via=${via}`;
  for (const via of ["instagram", "whatsapp_link", "link"]) controlar(texto.includes(esperado(via)), `falta el link con via=${via}`);
  // Copiar deja en el portapapeles el link tal cual.
  await pagina.getByRole("button", { name: "Copiar el link para Instagram" }).click();
  await pagina.getByRole("button", { name: "Copiar el link para Instagram" }).filter({ hasText: "¡Copiado!" }).waitFor();
  controlar((await pagina.evaluate(() => navigator.clipboard.readText())) === esperado("instagram"), "copió otra cosa para Instagram");
  await pagina.getByRole("button", { name: "Copiar el mensaje para WhatsApp" }).click();
  const mensaje = await pagina.evaluate(() => navigator.clipboard.readText());
  controlar(mensaje.endsWith(esperado("whatsapp_link")) && mensaje.includes(EJEMPLO.servicios.negocio.nombre), "el mensaje de WhatsApp no lleva el link");
  const wa = await pagina.getByRole("link", { name: "Abrir WhatsApp" }).getAttribute("href");
  controlar(wa === `https://wa.me/?text=${encodeURIComponent(mensaje)}`, "Abrir WhatsApp no lleva el mismo mensaje");
  // El QR de la pantalla (SVG), leído como lo leería otro celular.
  const delQr = await leerQr(pagina, 'img[data-qr="pantalla"]', 600);
  controlar(delQr === esperado("qr"), `el QR lleva a ${delQr}`);
  // La imagen para historia: 1080 × 1920, con el mismo QR.
  const medidas = await pagina.locator('img[data-qr="historia"]').evaluate((i) => [i.naturalWidth, i.naturalHeight]);
  controlar(medidas[0] === 1080 && medidas[1] === 1920, `la historia mide ${medidas}`);
  const deLaHistoria = await leerQr(pagina, 'img[data-qr="historia"]');
  controlar(deLaHistoria === esperado("qr"), `el QR de la historia lleva a ${deLaHistoria}`);
  // El PNG para descargar, en alta resolución y con el mismo QR.
  const [bajada] = await Promise.all([pagina.waitForEvent("download"), pagina.getByRole("button", { name: "Descargar PNG" }).click()]);
  controlar(bajada.suggestedFilename() === `qr-reservas-${id}.png`, `el PNG se llama ${bajada.suggestedFilename()}`);
  const [svg] = await Promise.all([pagina.waitForEvent("download"), pagina.getByRole("button", { name: "Descargar SVG" }).click()]);
  controlar(svg.suggestedFilename() === `qr-reservas-${id}.svg`, `el SVG se llama ${svg.suggestedFilename()}`);
  await capturar(pagina, "20-compartir.png");
  if (process.env.CAPTURAS) {
    await pagina.locator('[data-vista="cartel"]').screenshot({ path: path.join(process.env.CAPTURAS, "21-cartel-vista-previa.png") });
    const png = await pagina.locator('img[data-qr="historia"]').getAttribute("src");
    await writeFile(path.join(process.env.CAPTURAS, "23-historia-1080x1920.png"), Buffer.from(png.split(",")[1], "base64"));
  }
  // Al imprimir sale solo el cartel: el nombre, el texto, el QR y el link escrito (con el aviso de dirección de prueba).
  await pagina.emulateMedia({ media: "print" });
  const cartel = pagina.locator(".cartel-impreso [data-cartel]");
  controlar(await cartel.isVisible(), "al imprimir no sale el cartel");
  controlar(!(await pagina.getByRole("heading", { name: "Código QR" }).isVisible()), "al imprimir sale la página entera");
  const delCartel = await cartel.innerText();
  controlar(delCartel.includes("Reservá tu turno y dejá la seña desde el celu"), "el cartel no tiene el texto");
  controlar(delCartel.includes(`${base.replace(/^https?:\/\//, "")}/reservar/?n=${id}&via=qr`), "el cartel no tiene el link escrito");
  controlar(delCartel.includes("Dirección de prueba"), "el cartel de prueba no lo dice");
  controlar(delCartel.trim().startsWith("Dirección de prueba"), "en el cartel, el aviso de prueba no está arriba");
  const tamEnCartel = await cartel.locator("[data-aviso-prueba]").evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  controlar(tamEnCartel >= 18, `en el cartel, el aviso de prueba es chico: ${tamEnCartel}px`);
  const delQrImpreso = await leerQr(pagina, ".cartel-impreso [data-cartel] img", 600);
  controlar(delQrImpreso === esperado("qr"), `el QR del cartel lleva a ${delQrImpreso}`);
  if (process.env.CAPTURAS) {
    await cartel.screenshot({ path: path.join(process.env.CAPTURAS, "22-cartel-impreso-a5.png") });
  }
});

prueba("compartir: con el aviso de prueba, el cartel entra en la hoja aunque el nombre sea largo", async ({ contexto, base }) => {
  // 40 caracteres: el nombre más largo que va con la letra grande (revisión del PR 7).
  const ficha = { ...copia(EJEMPLO.servicios), negocio: { ...EJEMPLO.servicios.negocio, nombre: "Consultorio Odontológico Sonrisas Platen" } };
  await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, ficha] : [404, { detail: "no" }]));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/compartir/?n=${ficha.negocio.id}`);
  await pagina.locator('img[data-qr="pantalla"]').waitFor();
  const cartel = pagina.locator(".cartel-impreso [data-cartel]");
  for (const tam of ["A5", "A6"]) {
    await pagina.emulateMedia({ media: "screen" });
    await pagina.evaluate(() => { window.print = () => {}; });
    await pagina.getByRole("button", { name: `Imprimir en ${tam}` }).click();
    await pagina.emulateMedia({ media: "print" });
    const margen = await cartel.evaluate((e) => {
      const caja = e.getBoundingClientRect();
      const hijos = [...e.children].map((h) => h.getBoundingClientRect());
      return Math.min(hijos[0].top - caja.top, caja.bottom - hijos.at(-1).bottom) / caja.width;
    });
    // Al menos un 8 % del ancho libre arriba y abajo (12 mm en A5, lo que pide el cartel); con menos, se come el borde.
    controlar(margen >= 0.08, `en ${tam}, el cartel de prueba queda sin margen: ${margen.toFixed(3)} del ancho`);
  }
  if (process.env.CAPTURAS) await cartel.screenshot({ path: path.join(process.env.CAPTURAS, "29-cartel-nombre-largo-a6.png") });
});

prueba("compartir sin servicios que se puedan reservar con seña: el cartel y la historia no hablan de seña", async ({ contexto, base }) => {
  // El negocio tiene un servicio con seña pero todavía no toma señas: ese servicio no se puede reservar.
  await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios_sin_senas] : [404, { detail: "no" }]));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/compartir/?n=${EJEMPLO.servicios_sin_senas.negocio.id}`);
  await pagina.locator('img[data-qr="historia"]').waitFor();
  const altHistoria = await pagina.locator('img[data-qr="historia"]').getAttribute("alt");
  controlar(altHistoria.includes("Reservá tu turno desde el celu") && !/seña/i.test(altHistoria), `la historia dice: ${altHistoria}`);
  await pagina.emulateMedia({ media: "print" });
  const delCartel = await pagina.locator(".cartel-impreso [data-cartel]").innerText();
  controlar(delCartel.includes("Reservá tu turno desde el celu") && !/seña/i.test(delCartel), `el cartel dice: ${delCartel}`);
});

prueba("compartir el negocio demo: lo dice, y lo de la dirección de prueba es una línea chica", async ({ contexto, base }) => {
  await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios_demo] : [404, { detail: "no" }]));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/compartir/?n=${EJEMPLO.servicios_demo.negocio.id}`);
  await pagina.getByText(EJEMPLO.servicios_demo.avisos[0]).waitFor();
  await pagina.locator('img[data-qr="pantalla"]').waitFor();
  controlar(!(await pagina.getByText("No lo imprimas para un negocio real").count()), "el demo lleva el aviso grande");
  controlar(await pagina.getByText("El QR apunta a una dirección de prueba.").isVisible(), "el demo no tiene la línea chica");
  await pagina.emulateMedia({ media: "print" });
  controlar((await pagina.locator(".cartel-impreso").innerText()).includes("Negocio de demostración"), "el cartel del demo no lo dice");
  await pagina.emulateMedia({ media: "screen" });
  await capturar(pagina, "24-compartir-demo.png");
});

prueba("compartir un negocio que no existe o no está activo: no arma ningún link", async ({ contexto, base }) => {
  await conApi(contexto, async () => [404, { detail: "No existe ese negocio." }]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/compartir/?n=no-existe`);
  await pagina.getByText("No pudimos armar los links").waitFor();
  const texto = await pagina.locator("body").innerText();
  controlar(!texto.includes("via=") && !(await pagina.locator("img[data-qr]").count()), "armó links o un QR");
  await pagina.goto(`${base}/reservar/compartir/`);
  await pagina.getByText("Al link le falta el negocio").waitFor();
});

// --- Agenda del negocio (día 7) ---

const CLAVE_PANEL = "clave-larga-del-panel-de-reservas-0001";
const hoyAr = iso(ahora).slice(0, 10);
const mananaAr = iso(ahora + 24 * 60 * MINUTO).slice(0, 10);

function agendaDe({ demo = true, conClave = false, turnos = [], bloqueos = [], cierres = [], feriados } = {}) {
  return {
    negocio_id: demo ? "consultorio-demo" : "estetica-real",
    negocio: demo ? "Consultorio Demo" : "Estética Real",
    demo,
    con_clave: conClave,
    ahora: iso(ahora).slice(11, 16),
    dias: [
      { fecha: hoyAr, nombre: "Hoy, martes 15 de diciembre", turnos: turnos.filter((t) => t.dia === hoyAr) },
      { fecha: mananaAr, nombre: "Mañana, miércoles 16 de diciembre", turnos: turnos.filter((t) => t.dia === mananaAr) },
    ],
    despues: turnos.filter((t) => t.dia > mananaAr),
    bloqueos,
    cierres,
    feriados, // sin mandarlos, como la API de antes: la pantalla tiene que andar igual
    para_ocupar: conClave ? {
      grilla_minutos: 30,
      profesionales: [{ id: "ana", nombre: "Dra. Ana Demo",
        atencion: [0, 1, 2, 3, 4, 5, 6].map((dia) => ({ dia, desde: 540, hasta: 780 })) }],
      servicios: [{ id: "limpieza", nombre: "Limpieza", duracion_minutos: 30 }],
    } : null,
    hoy: { visitas: 3, busquedas: 2, reservas: turnos.length, confirmadas: turnos.length, canceladas: 0,
      senas_cobradas: 0, senas_pesos: 0 },
    avisos: demo ? ["Negocio de demostración: los datos y los horarios son inventados, para probar."] : [],
  };
}

const turnoDe = (cambios = {}) => ({
  reserva_id: null, dia: mananaAr, hora: "09:00", hora_fin: "09:45", servicio: "Limpieza", profesional: "Dra. Ana Demo",
  estado: "confirmada", sena: 0, sena_pagada: false, canal: "web", via: "qr", inicial: "J.", termino: false, ...cambios,
});

// Como conApi, pero anota también la clave que llega (X-Clave): la agenda es la única pantalla que la manda.
async function conAgenda(contexto, manejar) {
  const pedidos = [];
  await contexto.route("**/api/reservas/**", async (ruta) => {
    const p = ruta.request();
    const url = new URL(p.url());
    const anotado = { metodo: p.method(), ruta: url.pathname, query: url.search, clave: p.headers()["x-clave"] ?? null,
      llave: p.headers()["x-agenda"] ?? null, cuerpo: p.postData() ? JSON.parse(p.postData()) : null };
    pedidos.push(anotado);
    const [estado, datos, tipo = "application/json", encabezados] = await manejar(anotado);
    const headers = encabezados && { "access-control-allow-origin": "*",
      "access-control-expose-headers": Object.keys(encabezados).join(", "), ...encabezados };
    return ruta.fulfill({ status: estado, contentType: tipo, headers, body: typeof datos === "string" ? datos : JSON.stringify(datos) });
  });
  return pedidos;
}

prueba("agenda del demo: sin clave, y una reserva nueva aparece sola en menos de 20 s", async ({ contexto, base }) => {
  let conReserva = false;
  const pedidos = await conAgenda(contexto, async () =>
    [200, agendaDe({ turnos: conReserva ? [turnoDe()] : [] })]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=consultorio-demo`);
  await pagina.getByText("Negocio de demostración", { exact: false }).first().waitFor();
  await pagina.getByText("Todavía no hay turnos.", { exact: false }).first().waitFor();
  conReserva = true;
  const desde = Date.now();
  await pagina.locator("li").filter({ hasText: "Limpieza" }).filter({ hasText: "J." }).waitFor({ timeout: 20000 });
  const segundos = (Date.now() - desde) / 1000;
  controlar(segundos < 20, `tardó ${segundos} s`);
  // Lo nuevo se resalta 2 segundos (solo el color: la fila no cambia de tamaño) y después vuelve a la normalidad.
  const tarjeta = pagina.locator("li", { hasText: "Limpieza" }).locator(".r-tarjeta");
  const alto = (await tarjeta.boundingBox()).height;
  controlar(await tarjeta.evaluate((e) => e.classList.contains("r-nuevo")), "la reserva nueva no se resalta");
  await pagina.waitForTimeout(2300);
  controlar(!(await tarjeta.evaluate((e) => e.classList.contains("r-nuevo"))), "el resaltado no se va a los 2 s");
  controlar((await tarjeta.boundingBox()).height === alto, "la fila cambió de tamaño al resaltarse");
  controlar(await pagina.getByText("Por el QR", { exact: true }).isVisible(), "no dice de dónde vino");
  controlar(pedidos.every((p) => p.clave === null), "mandó una clave sin tenerla");
  controlar(!(await pagina.getByRole("button", { name: "Cancelar" }).count()), "ofrece cancelar sin clave");
  // El aviso de demostración se ve siempre: también al bajar.
  await pagina.mouse.wheel(0, 2000);
  await pagina.waitForTimeout(300);
  const aviso = await pagina.getByRole("note").boundingBox();
  controlar(aviso && aviso.y >= 0 && aviso.y < 100, "al bajar, el aviso de demostración no se ve");
  await capturar(pagina, "30-agenda-demo.png");
});

prueba("agenda de un negocio real: pide la clave, la guarda solo en la pestaña y con ella se actúa", async ({ contexto, base }) => {
  const id = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.clave !== null && p.clave !== CLAVE_PANEL) return [401, { detail: "Clave incorrecta." }];
    if (p.ruta.startsWith("/api/reservas/admin/")) return [200, {}];
    if (!p.clave) return [401, { detail: "Clave incorrecta." }];
    if (p.query.includes("formato=csv")) return [200, "dia,hora\n", "text/csv"];
    return [200, agendaDe({ demo: false, conClave: true, turnos: [
      turnoDe({ reserva_id: id, dia: hoyAr, hora: "08:00", hora_fin: "08:30", termino: true }),
      turnoDe({ reserva_id: id.replace("a1", "b2"), hora: "11:00", canal: "claude", via: "", sena: 3000, sena_pagada: true }),
    ] })];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real`);
  await pagina.getByLabel("Clave del panel").fill("otra-clave-equivocada-de-32-caracteres");
  await pagina.getByRole("button", { name: "Entrar" }).click();
  await pagina.getByText("La clave no es correcta.").waitFor();
  controlar(await pagina.evaluate(() => sessionStorage.getItem("aparece-agenda-clave")) === null, "guardó una clave mala");
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await pagina.getByRole("button", { name: "Entrar" }).click();
  await pagina.getByText("Seña $3.000 paga").waitFor();
  controlar(await pagina.getByText("Por Claude", { exact: true }).isVisible(), "no dice que vino de Claude");
  const guardada = await pagina.evaluate(() => [sessionStorage.getItem("aparece-agenda-clave"), JSON.stringify(localStorage)]);
  controlar(guardada[0] === CLAVE_PANEL && !guardada[1].includes(CLAVE_PANEL), "la clave no quedó solo en la pestaña");
  // Las acciones de cada turno están plegadas: se abren las del turno que hace falta.
  await pagina.locator("li", { hasText: "08:00" }).getByText("¿Vino o faltó?").click();
  await pagina.getByRole("button", { name: "Vino" }).click();
  await pagina.getByText("Listo: quedó que vino.").waitFor();
  await pagina.locator("li", { hasText: "11:00" }).getByText("Más opciones").click();
  pagina.once("dialog", (d) => d.accept());
  await pagina.getByRole("button", { name: "Cancelar" }).click();
  await pagina.getByText("Turno cancelado.").waitFor();
  await pagina.getByText("Bajar la agenda o salir").click();
  const descarga = pagina.waitForEvent("download");
  await pagina.getByRole("button", { name: "Bajar para Excel" }).click();
  controlar((await descarga).suggestedFilename().endsWith("-excel.csv"), "el CSV para Excel no se bajó");
  const acciones = pedidos.filter((p) => p.metodo === "POST").map((p) => [p.ruta, JSON.stringify(p.cuerpo), p.clave]);
  controlar(JSON.stringify(acciones) === JSON.stringify([
    [`/api/reservas/admin/reservas/${id}/asistencia`, '{"estado":"asistio"}', CLAVE_PANEL],
    [`/api/reservas/admin/reservas/${id.replace("a1", "b2")}/cancelacion`, "{}", CLAVE_PANEL],
  ]), `acciones: ${JSON.stringify(acciones)}`);
  controlar(pedidos.some((p) => p.query === "?formato=csv_ar" && p.clave === CLAVE_PANEL), "el CSV no pidió csv_ar con la clave");
  await capturar(pagina, "31-agenda-con-clave.png");
  await pagina.getByRole("button", { name: "Salir" }).click();
  controlar(await pagina.evaluate(() => sessionStorage.getItem("aparece-agenda-clave")) === null, "Salir no borró la clave");
});

prueba("agenda con el link del dueño: entra sin escribir nada, actúa solo en su negocio y no manda la clave", async ({ contexto, base }) => {
  const id = "c1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  let vale = true;
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.llave !== LLAVE || !vale) return [401, { detail: "Ese link de la agenda no anda." }];
    if (p.metodo === "POST") return [200, {}];
    return [200, agendaDe({ demo: false, conClave: true, turnos: [
      turnoDe({ reserva_id: id, dia: hoyAr, hora: "08:00", hora_fin: "08:30", termino: true }),
    ] })];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  await pagina.locator("li", { hasText: "08:00" }).getByText("¿Vino o faltó?").click();
  await pagina.getByRole("button", { name: "Vino" }).click();
  await pagina.getByText("Listo: quedó que vino.").waitFor();
  await pagina.getByText("Bajar la agenda o cambiar mi link").click();
  controlar(await pagina.getByText(/Este link es la llave de tu agenda/).isVisible(), "no avisa que el link es la llave");
  controlar(!(await pagina.getByRole("button", { name: "Salir" }).count()), "con el link ofrece Salir");
  controlar(pedidos.every((p) => p.llave === LLAVE && p.clave === null), "mandó la clave o le faltó la llave");
  const post = pedidos.filter((p) => p.metodo === "POST").map((p) => p.ruta);
  controlar(JSON.stringify(post) === JSON.stringify([`/api/reservas/negocios/estetica-real/agenda/reservas/${id}/asistencia`]),
    `acciones: ${JSON.stringify(post)}`);
  const guardado = await pagina.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage));
  controlar(!guardado.includes(LLAVE), "guardó la llave en el navegador");
  await capturar(pagina, "32-agenda-con-link.png");
  // Si cambian el link, el viejo deja de andar: lo dice y pide entrar.
  vale = false;
  await pagina.reload();
  await pagina.getByText(/Este link de la agenda ya no anda/).waitFor();
  controlar(await pagina.getByText(/abrí el link privado que te pasó Aparecé/).isVisible(), "no explica cómo entrar");
});

prueba("agenda del dueño: marca «Vino» en un turno de ayer, ve la tasa en la cabecera y lo deshace", async ({ contexto, base }) => {
  const id = "d1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  const ayerAr = iso(ahora - 24 * 60 * MINUTO).slice(0, 10);
  const semana = (semana, asistio, ausente, en_curso = false) => {
    const desde = iso(ahora - (22 - 7 * (semana - 1)) * 24 * 60 * MINUTO).slice(0, 10);
    const hasta = iso(ahora - (16 - 7 * (semana - 1)) * 24 * 60 * MINUTO).slice(0, 10);
    const marcados = asistio + ausente;
    return { semana, desde, hasta, en_curso, asistio, ausente, marcados,
      porcentaje: marcados >= 10 ? Math.round((1000 * ausente) / marcados) / 10 : null };
  };
  let marca = null;
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.llave !== LLAVE) return [401, { detail: "Ese link de la agenda no anda." }];
    if (p.metodo === "POST") {
      marca = p.ruta.endsWith("/deshacer") ? null : p.cuerpo.estado;
      return [200, {}];
    }
    // Con el de ayer se llega a los 10 marcados: antes de eso no hay tasa.
    const semanas = [semana(1, 7, 3), semana(2, 4, 1), semana(3, 11, 1), semana(4, 7 + (marca ? 1 : 0), 2, true)];
    return [200, { ...agendaDe({ demo: false, conClave: true, turnos: [turnoDe({ reserva_id: id.replace("d1", "e2") })] }),
      anteriores: [turnoDe({ reserva_id: id, dia: ayerAr, hora: "10:00", hora_fin: "10:45", termino: true,
        estado: marca ?? "confirmada", se_puede_deshacer: marca !== null })],
      ayer_sin_marcar: marca ? 0 : 1,
      faltas: { segun_el_negocio: 3, minimo: 10, semanas, semana_del_alta: semanas[0], semana_4: semanas[3] } }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const cabecera = pagina.getByRole("group", { name: "Faltas" });
  await cabecera.getByText("Antes, según el negocio").waitFor();
  controlar((await cabecera.innerText()).includes("3 de cada 10"), "no muestra lo que dijo el negocio");
  controlar((await cabecera.innerText()).includes("sin datos suficientes (9 de 10 marcados)"), "con 9 marcados no lo dice");
  await capturar(pagina, "36-agenda-faltas-sin-datos.png");
  await pagina.getByRole("button", { name: "Marcar ahora" }).click();
  const deAyer = pagina.locator("li", { hasText: "10:00" });
  await deAyer.getByText("¿Vino o faltó?").click();
  await deAyer.getByRole("button", { name: "Vino" }).click();
  await pagina.getByText("Listo: quedó que vino.").waitFor();
  await cabecera.getByText("20%", { exact: true }).waitFor();
  controlar((await cabecera.innerText()).includes("de faltas, esta semana (2 de 10 turnos marcados)"),
    `la cabecera dice: ${await cabecera.innerText()}`);
  controlar(!(await pagina.getByText("sin marcar").count()), "sigue diciendo que quedó uno sin marcar");
  await capturar(pagina, "37-agenda-faltas.png");
  await pagina.getByRole("status").getByRole("button", { name: "Deshacer" }).click();
  await pagina.getByText("Listo: el turno quedó sin marcar.").waitFor();
  await pagina.getByText("Ayer quedó 1 turno sin marcar.").waitFor();
  const ruta = `/api/reservas/negocios/estetica-real/agenda/reservas/${id}/asistencia`;
  const posts = pedidos.filter((p) => p.metodo === "POST").map((p) => p.ruta);
  controlar(JSON.stringify(posts) === JSON.stringify([ruta, `${ruta}/deshacer`]), `acciones: ${posts}`);
});

prueba("agenda del dueño: «Recordar» abre WhatsApp en otra pestaña y la agenda nunca ve el teléfono", async ({ contexto, base }) => {
  const id = "f1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  let abierto = null;
  await conAgenda(contexto, async () => [200, agendaDe({ demo: false, conClave: true, turnos: [
    turnoDe({ reserva_id: id, se_puede_recordar: true, recordatorio_abierto: abierto }),
    turnoDe({ reserva_id: id.replace("f1", "e2"), hora: "16:00", estado: "cancelada", se_puede_recordar: false }),
  ] })]);
  // La API de verdad redirige a wa.me (lo prueba test_recordar.py). Acá no: Playwright no intercepta una redirección y la
  // prueba saldría a WhatsApp. Se anota lo que mandó el formulario y la pestaña nueva muestra una página simulada.
  const formularios = [];
  await contexto.route("**/recordatorio", async (ruta) => {
    const p = ruta.request();
    formularios.push({ metodo: p.method(), url: p.url(), cuerpo: p.postData(), referer: p.headers().referer ?? null });
    abierto = "15/12 a las 10:32";
    return ruta.fulfill({ status: 200, contentType: "text/html", body: "Hola Juana, 5491155551234" });
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const boton = pagina.getByRole("button", { name: "Recordar por WhatsApp" });
  await boton.waitFor();
  controlar(await boton.count() === 1, "ofrece recordar uno cancelado");
  await capturar(pagina, "38-agenda-recordar.png");
  const [otra] = await Promise.all([contexto.waitForEvent("page"), boton.click()]);
  await otra.waitForLoadState();
  controlar(await otra.evaluate(() => window.opener) === null, "la pestaña de WhatsApp puede tocar la agenda");
  const [f] = formularios;
  controlar(formularios.length === 1 && f.metodo === "POST" && f.cuerpo === `llave=${LLAVE}` && !f.url.includes(LLAVE)
    && f.url.endsWith(`/api/reservas/negocios/estetica-real/agenda/reservas/${id}/recordatorio`), JSON.stringify(f));
  controlar(!f.referer, `mandó de dónde venía: ${f.referer}`);
  await otra.close();
  await pagina.bringToFront();
  await pagina.getByText("Abriste el recordatorio el 15/12 a las 10:32.").waitFor({ timeout: 20000 });
  controlar(await pagina.getByRole("button", { name: "Recordar de nuevo" }).isVisible(), "no deja recordarlo de nuevo");
  controlar(!/5555|Juana/.test(await pagina.content()), "el teléfono o el nombre quedaron en la agenda");
  // Con la clave del panel no se ofrece: es del dueño.
  const panel = await contexto.newPage();
  await panel.addInitScript((c) => sessionStorage.setItem("aparece-agenda-clave", c), CLAVE_PANEL);
  await panel.goto(`${base}/reservar/agenda/?n=estetica-real`);
  await panel.getByText("Más opciones").first().waitFor();
  controlar(!(await panel.getByText("Recordar").count()), "ofrece recordar con la clave del panel");
});

prueba("agenda del dueño: «Ver teléfono» lo pide de a un turno, con la llave, y no lo deja guardado", async ({ contexto, base }) => {
  const id = "a7b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const delMail = id.replace("a7", "b8");
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/telefono")) {
      if (p.llave !== LLAVE || p.clave) return [401, { detail: "Ese link de la agenda no anda." }];
      if (p.ruta.includes(id)) return [200, { reserva_id: id, telefono: "+5491155551234" }];
      if (p.ruta.includes(delMail)) return [200, { reserva_id: delMail, telefono: "+5491144447777" }];
      return [404, { detail: "No encontramos esa reserva en tu agenda." }];
    }
    // La lista nunca trae el teléfono: solo dice en qué turnos se puede pedir.
    return [200, { ...agendaDe({ demo: false, conClave: true, turnos: [
      turnoDe({ reserva_id: id, se_puede_llamar: true }),
      turnoDe({ reserva_id: id.replace("a7", "c9"), hora: "16:00", estado: "retenida", sena: 5000, se_puede_llamar: false }),
    ] }), se_puede_llamar: Boolean(p.llave) }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const turno = pagina.locator("li", { hasText: "09:00" });
  const boton = turno.getByRole("button", { name: "Ver teléfono" });
  await boton.waitFor();
  controlar(!(await pagina.locator("li", { hasText: "16:00" }).getByRole("button", { name: "Ver teléfono" }).count()),
    "ofrece el teléfono de una reserva que todavía no es un turno");
  controlar(!/5555/.test(await pagina.content()), "el teléfono está en la página antes de pedirlo");
  await boton.click();
  const link = turno.getByRole("link", { name: "+5491155551234" });
  await link.waitFor();
  controlar(await link.getAttribute("href") === "tel:+5491155551234", "el teléfono no sirve para llamar con un toque");
  await capturar(pagina, "73-agenda-ver-telefono.png");
  const guardado = await pagina.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]));
  controlar(!guardado.includes("5555"), `el teléfono quedó guardado en el navegador: ${guardado}`);
  // Sigue a la vista después de un refresco de la agenda (15 s) y se saca con «Ocultar».
  await turno.getByRole("button", { name: "Ocultar" }).click();
  await boton.waitFor();
  controlar(!/5555/.test(await pagina.content()), "después de ocultarlo, el teléfono sigue en la página");

  // Con el número de reserva del mail, también uno que no está en la lista.
  await pagina.getByText("Buscar el teléfono de un turno").click();
  const buscar = pagina.getByRole("region", { name: "Buscar el teléfono de un turno" });
  await buscar.getByLabel("Número de reserva").fill("no vale!");
  await buscar.getByRole("button", { name: "Ver teléfono" }).click();
  await buscar.getByText("Ese número de reserva no es válido", { exact: false }).waitFor();
  await buscar.getByLabel("Número de reserva").fill(`  ${delMail} `);
  await buscar.getByRole("button", { name: "Ver teléfono" }).click();
  await buscar.getByRole("link", { name: "+5491144447777" }).waitFor();
  await buscar.getByLabel("Número de reserva").fill("0".repeat(32));
  await buscar.getByRole("button", { name: "Ver teléfono" }).click();
  await buscar.getByText("No encontramos esa reserva en tu agenda.").waitFor();
  controlar(!/4444/.test(await pagina.content()), "al buscar otra reserva, queda a la vista el teléfono de la anterior");

  const telefonos = pedidos.filter((p) => p.ruta.endsWith("/telefono"));
  const ruta = (r) => `/api/reservas/negocios/estetica-real/agenda/reservas/${r}/telefono`;
  controlar(JSON.stringify(telefonos.map((p) => p.ruta)) === JSON.stringify([ruta(id), ruta(delMail), ruta("0".repeat(32))]),
    `pedidos: ${telefonos.map((p) => p.ruta)}`);
  controlar(telefonos.every((p) => p.metodo === "POST" && p.llave === LLAVE && !p.clave && !p.query && p.cuerpo === null),
    `la llave va solo en X-Agenda, sin clave ni nada en la dirección: ${JSON.stringify(telefonos)}`);

  // Con la clave del panel no se ofrece: es del dueño.
  const panel = await contexto.newPage();
  await panel.addInitScript((c) => sessionStorage.setItem("aparece-agenda-clave", c), CLAVE_PANEL);
  await panel.goto(`${base}/reservar/agenda/?n=estetica-real`);
  await panel.getByText("Más opciones").first().waitFor();
  controlar(!(await panel.getByText("Ver teléfono").count()) && !(await panel.getByText("Buscar el teléfono").count()),
    "ofrece el teléfono con la clave del panel");
});

prueba("agenda con una API que todavía no publicó «Ver teléfono»: no lo ofrece", async ({ contexto, base }) => {
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  await conAgenda(contexto, async () => [200, agendaDe({ demo: false, conClave: true, turnos: [
    turnoDe({ reserva_id: "a7b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4" })] })]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  await pagina.getByText("Más opciones").first().waitFor();
  controlar(!(await pagina.getByText("Ver teléfono").count()) && !(await pagina.getByText("Buscar el teléfono").count()),
    "ofrece el teléfono aunque la API no dijo que se puede");
});

prueba("agenda del demo: «Recordar» abre WhatsApp sin número y con un texto de ejemplo", async ({ contexto, base }) => {
  const ejemplo = "https://wa.me/?text=Hola%20Ana%2C%20te%20recordamos%20tu%20turno";
  await conAgenda(contexto, async () => [200, agendaDe({ turnos: [turnoDe({ ejemplo_de_recordatorio: ejemplo })] })]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=consultorio-demo`);
  const link = pagina.getByRole("link", { name: "Recordar por WhatsApp" });
  await link.waitFor();
  controlar(await link.getAttribute("href") === ejemplo && await link.getAttribute("target") === "_blank", "no abre el ejemplo");
  await capturar(pagina, "39-agenda-recordar-demo.png");
});

prueba("agenda del dueño: ocupar sobre una reserva lo dice y no hace nada; cerrar días avisa los turnos en pie", async ({ contexto, base }) => {
  const LLAVE = "Zz9-_".repeat(8) + "abc";
  const cierre = { id: "c1", desde: mananaAr, hasta: mananaAr, recurso_id: null, profesional: null };
  let cerrado = false;
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/bloqueos")) return [409, { detail: "Ya hay una reserva a esa hora." }];
    if (p.ruta.endsWith("/cierres")) {
      cerrado = true;
      return [201, { cierre, turnos_en_pie: 1 }];
    }
    if (p.ruta.endsWith("/apertura")) {
      cerrado = false;
      return [200, { ok: true }];
    }
    return [200, agendaDe({ demo: false, conClave: true, turnos: [turnoDe({ reserva_id: "a".repeat(32), hora_fin: "09:30" })],
      cierres: cerrado ? [cierre] : [],
      bloqueos: [{ id: "b1", dia: mananaAr, hora: "10:00", hora_fin: "10:30", recurso_id: "ana", profesional: "Dra. Ana Demo", rotulo: "telefono" }] })];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  await pagina.getByText("Ocupado · Teléfono").waitFor();
  await pagina.getByRole("button", { name: "Ocupar horario" }).click();
  await pagina.getByRole("button", { name: "Mañana" }).click();
  // El turno de las 9 y el bloqueo de las 10 no se ofrecen; lo que quedó en el medio, sí.
  const horas = await pagina.getByRole("button", { name: /^Ocupar a las / }).allInnerTexts();
  controlar(horas.join() === "09:30,10:30,11:00,11:30,12:00,12:30", `horas ofrecidas: ${horas}`);
  await pagina.getByRole("button", { name: "Ocupar a las 11:00" }).click();
  await pagina.getByRole("alert").getByText("Ya hay una reserva a esa hora.").waitFor();
  const post = pedidos.find((p) => p.metodo === "POST");
  controlar(JSON.stringify(post.cuerpo) === JSON.stringify({ dia: mananaAr, hora: "11:00", recurso_id: "ana", servicio_id: "limpieza" }),
    `cuerpo: ${JSON.stringify(post.cuerpo)}`);
  await pagina.getByRole("button", { name: "Cerrar días" }).click();
  await pagina.getByRole("button", { name: "Mañana" }).click();
  await pagina.getByRole("button", { name: "Cerrar el día" }).click();
  await pagina.getByText(/Queda 1 turno en pie/).waitFor();
  await pagina.getByText("Cerrado", { exact: true }).waitFor();
  await pagina.getByRole("region", { name: "Días cerrados" }).getByRole("button", { name: "Volver a abrir" }).click();
  await pagina.getByText("Listo: esos días vuelven a ofrecerse.").waitFor();
  controlar(!(await pagina.getByRole("region", { name: "Días cerrados" }).count()), "sigue cerrado");
  controlar(pedidos.every((p) => p.llave === LLAVE && p.clave === null), "mandó la clave o le faltó la llave");
});

prueba("agenda con el link del dueño: un feriado se abre y se vuelve a cerrar, y avisa del turno que ya estaba", async ({ contexto, base }) => {
  const LLAVE = "Ag5_".repeat(10) + "abc";
  let atiende = false;
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith(`/feriados/${mananaAr}/apertura`)) {
      atiende = true;
      return [200, { ok: true }];
    }
    if (p.ruta.endsWith("/cierres")) {
      atiende = false;
      return [201, { cierre: { id: "c9", desde: mananaAr, hasta: mananaAr, recurso_id: null, profesional: null }, turnos_en_pie: 0 }];
    }
    return [200, agendaDe({ demo: false, conClave: true, turnos: [turnoDe({ reserva_id: "a".repeat(32), es_feriado: !atiende })],
      feriados: [{ dia: mananaAr, nombre: "Navidad", atiende }] })];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const feriados = pagina.getByRole("region", { name: "Feriados", exact: true });
  await feriados.getByText(/Navidad · cerrado/).waitFor();
  await pagina.locator("li", { hasText: "Limpieza" }).getByText("Es feriado").waitFor();
  await pagina.getByText("Cerrado", { exact: true }).waitFor();
  await capturar(pagina, "46-agenda-feriado.png");
  // Para ocupar, un feriado cerrado es un día cerrado.
  await pagina.getByRole("button", { name: "Ocupar horario" }).click();
  await pagina.getByRole("button", { name: "Mañana" }).click();
  await pagina.getByText("Ese día está cerrado: no se ofrecen turnos.").waitFor();
  await pagina.getByRole("button", { name: "Volver a la agenda" }).click();
  await feriados.getByRole("button", { name: "Abrir ese día" }).click();
  await feriados.getByText(/Navidad · atendés/).waitFor();
  controlar(!(await pagina.getByText("Es feriado").count()), "sigue avisando que es feriado");
  await feriados.getByRole("button", { name: "Cerrar ese día" }).click();
  await feriados.getByText(/Navidad · cerrado/).waitFor();
  const posts = pedidos.filter((p) => p.metodo === "POST");
  controlar(posts.length === 2 && JSON.stringify(posts[1].cuerpo) === JSON.stringify({ desde: mananaAr }), JSON.stringify(posts));
  controlar(pedidos.every((p) => p.llave === LLAVE && p.clave === null), "mandó la clave o le faltó la llave");
});

prueba("agenda con el link del dueño: un feriado que atiende una sola dice quién, está cerrado para el resto y se puede abrir", async ({ contexto, base }) => {
  const LLAVE = "Ag5_".repeat(10) + "abc";
  const agenda = agendaDe({ demo: false, conClave: true, feriados: [{ dia: mananaAr, nombre: "Navidad", atiende: true,
    solo: [{ recurso_id: "ana", profesional: "Dra. Ana Demo" }] }] });
  agenda.para_ocupar.profesionales.push({ ...agenda.para_ocupar.profesionales[0], id: "beto", nombre: "Dr. Beto Demo" });
  await conAgenda(contexto, async () => [200, agenda]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const feriados = pagina.getByRole("region", { name: "Feriados", exact: true });
  await feriados.getByText(/Navidad · atiende solo Dra\. Ana Demo/).waitFor();
  await feriados.getByRole("button", { name: "Abrir ese día" }).waitFor();
  await pagina.getByRole("button", { name: "Ocupar horario" }).click();
  await pagina.getByRole("button", { name: "Mañana" }).click();
  const cerrado = pagina.getByText("Ese día está cerrado: no se ofrecen turnos.");
  controlar(!(await cerrado.count()), "dice cerrado para la que atiende");
  await pagina.getByLabel("¿Con quién?").selectOption("beto");
  await cerrado.waitFor();
});

prueba("agenda sin el link del dueño: los feriados se ven y no se pueden abrir", async ({ contexto, base }) => {
  await conAgenda(contexto, async () => [200, agendaDe({ feriados: [{ dia: mananaAr, nombre: "Navidad", atiende: false }] })]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=consultorio-demo`);
  await pagina.getByText(/Navidad · cerrado/).waitFor();
  controlar(!(await pagina.getByRole("button", { name: /Abrir ese día|Cerrar ese día/ }).count()), "deja abrir sin el link");
});

prueba("dejar la demo como nueva: solo en un demo y con el link del dueño, pide confirmación y muestra la agenda limpia", async ({ contexto, base }) => {
  const LLAVE = "Ag6_".repeat(10) + "abc";
  let limpia = false;
  let falla = true;
  const boton = { name: "Dejar la demo como nueva" };
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/agenda/demo/reinicio")) {
      if (falla) return [429, { detail: "Demasiados pedidos: esperá un minuto." }];
      limpia = true;
      return [200, { ok: true, reservas: 1, quedan: 0 }];
    }
    const demo = p.ruta.includes("/consultorio-demo/");
    return [200, agendaDe({ demo, conClave: p.llave !== null, turnos: limpia ? [] : [turnoDe({ reserva_id: "a".repeat(32) })] })];
  });
  const pagina = await contexto.newPage();
  // En un negocio real no está, ni en el demo sin el link.
  for (const direccion of [`estetica-real#k=${LLAVE}`, "consultorio-demo"]) {
    await pagina.goto("about:blank");
    await pagina.goto(`${base}/reservar/agenda/?n=${direccion}`);
    await pagina.getByText(/^Actualizada a las/).waitFor();
    controlar(!(await pagina.getByRole("button", boton).count()), `ofrece reiniciar en ${direccion}`);
  }
  await pagina.goto("about:blank");
  await pagina.goto(`${base}/reservar/agenda/?n=consultorio-demo#k=${LLAVE}`);
  await pagina.locator("li", { hasText: "Limpieza" }).waitFor();
  pagina.once("dialog", (d) => void d.dismiss());
  await pagina.getByRole("button", boton).click();
  controlar(!pedidos.some((p) => p.metodo === "POST"), "borró sin confirmar");
  // Si falla, se sube hasta el aviso: el botón está al final y no se vería.
  pagina.once("dialog", (d) => void d.accept());
  await pagina.getByRole("button", boton).click();
  await pagina.getByText("No se pudo dejar la demo como nueva. Demasiados pedidos", { exact: false }).waitFor();
  await pagina.waitForFunction(() => window.scrollY === 0);
  falla = false;
  pagina.once("dialog", (d) => void d.accept());
  await pagina.getByRole("button", boton).click();
  await pagina.getByText("Listo: la demo quedó como nueva.", { exact: true }).waitFor();
  controlar(!(await pagina.locator("li", { hasText: "Limpieza" }).count()), "la agenda sigue con el turno");
  await pagina.waitForFunction(() => window.scrollY === 0);
  const posts = pedidos.filter((p) => p.metodo === "POST");
  controlar(posts.length === 2 && posts[1].ruta === "/api/reservas/negocios/consultorio-demo/agenda/demo/reinicio" &&
    posts[1].llave === LLAVE && posts[1].clave === null, JSON.stringify(posts));
});

prueba("agenda del demo sin clave: los bloqueos se ven sin rótulo y no hay nada para ocupar", async ({ contexto, base }) => {
  await conAgenda(contexto, async () => [200, agendaDe({
    bloqueos: [{ id: null, dia: mananaAr, hora: "10:00", hora_fin: "10:30", recurso_id: null, profesional: "Dra. Ana Demo", rotulo: null }] })]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=consultorio-demo`);
  await pagina.getByText("Ocupado", { exact: true }).waitFor();
  controlar(!(await pagina.getByRole("button", { name: /Ocupar|Liberar|Cerrar/ }).count()), "el demo ofrece acciones");
});

// --- Alta de un negocio (día 8) ---

prueba("resumen semanal: la baja pide un toque, y desde ahí mismo se puede volver", async ({ contexto, base }) => {
  const LLAVE = "Rs9-".repeat(8);
  const pedidos = await conAgenda(contexto, async (p) =>
    p.cuerpo?.llave === LLAVE ? [200, { recibir: p.cuerpo.recibir }] : [404, { detail: "Ese link no anda." }]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/resumen/?n=estetica-real#k=${LLAVE}`);
  await pagina.getByText("¿No querés recibir más el resumen semanal?").waitFor();
  controlar(!pedidos.length, "se dio de baja con solo abrir el link");
  await capturar(pagina, "38-resumen-baja.png");
  await pagina.getByRole("button", { name: "No recibirlo más" }).click();
  await pagina.getByText("Listo: no te llega más").waitFor();
  await pagina.getByRole("button", { name: "Volver a recibirlo" }).click();
  await pagina.getByText("Listo: te vuelve a llegar los lunes").waitFor();
  controlar(JSON.stringify(pedidos.map((p) => [p.ruta, p.cuerpo.recibir])) === JSON.stringify([
    ["/api/reservas/negocios/estetica-real/resumen", false], ["/api/reservas/negocios/estetica-real/resumen", true]]),
    `pedidos: ${JSON.stringify(pedidos)}`);
  controlar(await pagina.evaluate((k) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes(k), LLAVE),
    "guardó la llave");
  await pagina.goto(`${base}/reservar/resumen/?n=estetica-real#k=${"x".repeat(32)}`);
  await pagina.reload();
  await pagina.getByRole("button", { name: "No recibirlo más" }).click();
  await pagina.getByText("Ese link no anda.").waitFor();
  // Sin respuesta (la API dormida): dice qué hacer, y no que quedó.
  await contexto.route("**/api/reservas/negocios/*/resumen", async (ruta) => {
    await new Promise((listo) => setTimeout(listo, 3500));
    await ruta.abort();
  });
  await pagina.getByRole("button", { name: "No recibirlo más" }).click();
  await pagina.getByText(/Está tardando un poco más de lo normal/).waitFor();
  await pagina.getByText("No sabemos si quedó guardado: tocá el botón de nuevo.").waitFor();
  controlar(!(await pagina.getByText("Listo:").count()), "dice que quedó sin respuesta de la API");
  await pagina.goto(`${base}/reservar/resumen/?n=estetica-real`);
  await pagina.getByText("A este link le falta una parte").waitFor();
});

prueba("agenda del dueño: la cabecera cuenta los turnos recuperados por la lista de espera y marca cuál fue", async ({ contexto, base }) => {
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  const id = "f1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  let recuperados = { dias: 30, turnos: 2, senas_pesos: 10000, esperando: 1 };
  await conAgenda(contexto, async (p) => {
    if (p.llave !== LLAVE) return [401, { detail: "Ese link de la agenda no anda." }];
    return [200, { ...agendaDe({ demo: false, conClave: true, turnos: [
      turnoDe({ reserva_id: id, dia: hoyAr, de_la_lista_de_espera: true, sena: 5000, sena_pagada: true, canal: "claude", via: "" }),
      turnoDe({ reserva_id: id.replace("f1", "f2"), dia: hoyAr, hora: "10:00", hora_fin: "10:45", estado: "retenida",
        de_la_lista_de_espera: true, canal: "claude", via: "" }),
      turnoDe({ reserva_id: id.replace("f1", "f3"), dia: hoyAr, hora: "11:00", hora_fin: "11:45" })] }),
      anteriores: [], ayer_sin_marcar: 0, faltas: null, recuperados }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const cabecera = pagina.getByRole("group", { name: "Lista de espera" });
  await cabecera.getByText("turnos recuperados por la lista de espera, en los últimos 30 días").waitFor();
  controlar((await cabecera.locator("strong").innerText()) === "2", "no muestra los 2 turnos recuperados");
  // El que se ofreció y nadie tomó no se cuenta: son 2 y no 3.
  await pagina.getByText(/^Hoy tenés 2 turnos/).waitFor();
  await cabecera.getByText("$10.000").waitFor();
  await cabecera.getByText("1 persona", { exact: true }).waitFor();
  // El recuperado lleva su marca; el que todavía nadie tomó no dice «Espera la seña».
  controlar((await pagina.getByText("Lista de espera", { exact: true }).count()) === 1, "no marca el turno recuperado");
  await pagina.getByText("Guardado para la lista de espera").waitFor();
  controlar(!(await pagina.getByText("Espera la seña").count()), "un turno ofrecido a la lista figura como «Espera la seña»");
  await capturar(pagina, "67-agenda-recuperados.png");
  // Un negocio que nunca usó la lista de espera no tiene ese bloque.
  recuperados = { dias: 30, turnos: 0, senas_pesos: 0, esperando: 0 };
  await pagina.reload();
  await pagina.getByRole("heading", { name: "Estética Real" }).waitFor();
  controlar(!(await cabecera.count()), "muestra el bloque de la lista de espera vacío");
});

// --- Con la agenda del negocio en otro sistema (docs/reservas/agendas.md) ---

prueba("agenda del negocio caída: lo dice, no inventa horarios ni ofrece la lista de espera, y al volver los muestra", async ({ contexto, base }) => {
  const aviso = "No pudimos consultar la agenda del negocio en este momento: no quiere decir que no haya horarios. Probá de nuevo en unos minutos.";
  const sujeto = "Los horarios de este negocio están sujetos a confirmación: se vuelven a mirar en su agenda justo antes de confirmar el turno.";
  let caida = true;
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, { ...EJEMPLO.servicios, lista_de_espera: true }];
    if (p.ruta.endsWith("/horarios")) {
      return [200, caida ? { ...EJEMPLO.horarios, horarios: [], avisos: [aviso] } : { ...EJEMPLO.horarios, avisos: [sujeto] }];
    }
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByRole("button", { name: /Limpieza/ }).click();
  await pagina.getByText(aviso).waitFor();
  controlar(!(await pagina.getByText(/No quedan horarios|No hay horarios libres/).count()), "dice que no hay horarios sin saberlo");
  controlar(!(await pagina.getByText(/Avisame si se libera/i).count()), "ofrece la lista de espera sin saber si hay lugar");
  await capturar(pagina, "70-agenda-caida.png");
  caida = false;
  await pagina.getByRole("button", { name: "Probar de nuevo" }).click();
  await hora(pagina, "09:00").first().waitFor();
  await pagina.getByText(sujeto).waitFor();
  controlar(!(await pagina.getByText(aviso).count()), "el aviso de la caída queda después de volver");
});

prueba("seña pagada con el horario ocupado en la agenda del negocio: ni confirma ni manda a pagar de nuevo", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  const paga = { link_pago: null, pago_hasta: null, falta_pagar_sena: false };
  const esperando = reservaEn("retenida", { ...paga, proximo_paso: "La seña ya está paga: no la pagues de nuevo." });
  const enConflicto = reservaEn("conflicto", { ...paga, vence: null, sena_pagada: false, pago_sin_turno: true,
    proximo_paso: "Pagaste la seña, pero en la agenda del negocio ese horario ya lo había tomado otra persona, así que no hay turno." });
  let respuesta = esperando;
  await conApi(contexto, async (p) => (p.ruta.endsWith("/consulta") ? [200, respuesta] : [404, { detail: "no" }]));
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/?status=approved#r=${id}&c=${CODIGO}`);
  await pagina.getByText("Falta que conteste la agenda del negocio").waitFor();
  await pagina.getByText("La seña ya está paga: no la pagues de nuevo.").waitFor();
  const sinPagarNiConfirmar = async (cuando) => {
    controlar(!(await pagina.getByRole("button", { name: /Pagar la seña|Todavía no pagué/ }).count()), `${cuando}: manda a pagar de nuevo`);
    controlar(!(await pagina.getByText("Turno confirmado", { exact: true }).count()), `${cuando}: dice confirmado`);
  };
  await sinPagarNiConfirmar("esperando");
  controlar(!(await pagina.getByText("Falta la seña").count()), "dice que falta la seña que ya se pagó");
  // Una oferta de la lista de espera que ya se pagó, igual.
  respuesta = { ...esperando, oferta: true };
  await pagina.reload();
  await pagina.getByText("Falta que conteste la agenda del negocio").waitFor();
  await sinPagarNiConfirmar("oferta paga");
  controlar(!(await pagina.getByText(/Falta (pagar )?la seña/).count()), "dice que falta la seña de una oferta que ya se pagó");
  respuesta = enConflicto;
  await pagina.reload();
  await pagina.getByText("El horario se ocupó").first().waitFor();
  await pagina.getByText(/ya lo había tomado otra persona/).waitFor();
  await sinPagarNiConfirmar("en conflicto");
  controlar(!(await pagina.getByRole("button", { name: /Cancelar/ }).count()), "ofrece cancelar un turno que no existe");
  await capturar(pagina, "71-turno-en-conflicto.png");
  // Desde el link de la oferta de la lista de espera, igual: no la ofrece de nuevo.
  respuesta = { ...enConflicto, oferta: true };
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}#o=${id}&c=${CODIGO}`);
  await pagina.getByRole("button", { name: "Ver cómo quedó" }).waitFor();
  controlar(!(await pagina.getByRole("button", { name: /^Tomar el turno/ }).count()), "ofrece tomar una oferta en conflicto");
});

prueba("agenda del dueño: marca el conflicto y el turno para revisar", async ({ contexto, base }) => {
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  const id = "f1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  await conAgenda(contexto, async () => [200, { ...agendaDe({ demo: false, conClave: true, turnos: [
    turnoDe({ reserva_id: id, estado: "conflicto", sena: 5000 }),
    turnoDe({ reserva_id: id.replace("f1", "f2"), hora: "10:00", hora_fin: "10:45", para_revisar: true })] }),
    anteriores: [], ayer_sin_marcar: 0, faltas: null }]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  await pagina.getByText("Horario ocupado: sin turno").waitFor();
  await pagina.getByText("Seña $5.000 pagada, sin turno").waitFor();
  controlar(!(await pagina.getByText(/sin pagar/).count()), "dice que la seña del conflicto no se pagó");
  controlar((await pagina.getByText("Revisá tu agenda").count()) === 1, "no marca el turno para revisar, o marca otro");
  controlar((await pagina.getByText("Más opciones", { exact: true }).count()) === 1, "ofrece acciones sobre el conflicto");
  await capturar(pagina, "72-agenda-conflicto.png");
});

prueba("agenda del dueño: una seña paga que espera a su agenda no figura impaga", async ({ contexto, base }) => {
  const id = "f1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  await conAgenda(contexto, async () => [200, { ...agendaDe({ demo: false, conClave: true, turnos: [
    turnoDe({ reserva_id: id, estado: "retenida", sena: 5000, sena_pagada: true }),
    turnoDe({ reserva_id: id.replace("f1", "f2"), hora: "10:00", hora_fin: "10:45", estado: "retenida", sena: 5000 })] }),
    anteriores: [], ayer_sin_marcar: 0, faltas: null }]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${"Ab3-_".repeat(8)}xyz`);
  await pagina.getByText("Falta confirmar", { exact: true }).waitFor();
  await pagina.getByText("Seña $5.000 paga", { exact: true }).waitFor();
  controlar((await pagina.getByText(/^Espera la seña/).count()) === 1, "la paga dice que espera la seña, o la impaga no");
  controlar((await pagina.getByText("Espera la seña de $5.000", { exact: true }).count()) === 1, "no dice cuánto falta pagar");
});

const FRENADO = "Hubo demasiados intentos con una clave equivocada. Esperá 12 minutos y probá de nuevo.";
const frenar = () => [429, { detail: FRENADO }, "application/json", { "x-intentos-agotados": "1" }];

prueba("con demasiadas claves equivocadas, cada pantalla dice cuánto esperar, no guarda la clave sin comprobar y deja probar de nuevo", async ({ contexto, base }) => {
  let frenada = true;
  await conAgenda(contexto, async (p) => {
    if (!p.clave) return [401, { detail: "Clave incorrecta." }];
    if (frenada) return frenar();
    if (p.ruta.endsWith("/agenda/horarios")) return [200, horariosDe()];
    if (p.ruta.endsWith("/agenda")) return [200, agendaDe({ demo: false, conClave: true, turnos: [] })];
    return [200, { negocios: [] }];
  });
  for (const ruta of ["/reservar/agenda/?n=estetica-real", "/reservar/agenda/horarios/?n=estetica-real", "/admin/reservas/alta/", "/admin/reservas/turnera/"]) {
    frenada = true;
    const pagina = await contexto.newPage();
    await pagina.goto(`${base}${ruta}`);
    const entrar = async () => {
      await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
      await pagina.getByRole("button", { name: "Entrar" }).click();
    };
    await entrar();
    await pagina.getByText(FRENADO).waitFor();
    controlar(await pagina.getByLabel("Clave del panel").isVisible(), `${ruta}: no deja escribir la clave de nuevo`);
    controlar(await pagina.getByText("La clave no es correcta.").count() === 0, `${ruta}: dice que la clave está mal`);
    controlar(await pagina.evaluate((c) => !JSON.stringify(sessionStorage).includes(c), CLAVE_PANEL), `${ruta}: guardó una clave sin comprobar`);
    frenada = false;
    await entrar();
    await pagina.getByLabel("Clave del panel").waitFor({ state: "detached" });
    await pagina.close();
  }
});

prueba("alta: la clave queda solo en la pestaña, una clave mala se vuelve a pedir y lo cargado no se pierde", async ({ contexto, base }) => {
  let buena = false;
  const pedidos = await conAgenda(contexto, async (p) => {
    if (!buena) return [401, { detail: "Clave incorrecta." }];
    if (p.ruta.endsWith("/id-de-negocio")) return [200, { negocio_id: "consultorio-dra-perez" }];
    return [200, { negocios: [] }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/admin/reservas/alta/`);
  controlar(await pagina.locator('meta[name="robots"][content*="noindex"]').count(), "la página se puede indexar");
  controlar(await pagina.locator('meta[name="referrer"][content="no-referrer"]').count(), "falta no-referrer");
  controlar(!pedidos.length, "pidió algo sin la clave");
  await pagina.getByLabel("Clave del panel").fill("mala");
  await pagina.getByRole("button", { name: "Entrar" }).click();
  await pagina.getByText("La clave no es correcta.").waitFor();
  buena = true;
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await pagina.getByRole("button", { name: "Entrar" }).click();
  await pagina.getByRole("button", { name: "Dar de alta un negocio" }).click();
  await pagina.getByRole("button", { name: "Seguir" }).click();
  await pagina.getByText("Falta el nombre del negocio.").waitFor();
  await pagina.getByLabel("Nombre", { exact: true }).fill("Consultorio Dra. Pérez");
  await pagina.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value === "consultorio-dra-perez"));
  await pagina.reload();
  await pagina.getByRole("button", { name: /Seguir con lo que quedó a medias: Consultorio Dra. Pérez/ }).waitFor();
  const guardado = await pagina.evaluate(() => [JSON.stringify(sessionStorage), JSON.stringify(localStorage), document.cookie]);
  controlar(guardado[0].includes(CLAVE_PANEL) && !(guardado[1] + guardado[2]).includes(CLAVE_PANEL), "la clave salió de la pestaña");
  controlar(pedidos.every((p) => p.ruta.startsWith("/api/reservas/admin/") && p.clave && !p.query.includes(p.clave)), "la clave fue a otro lado");
  await pagina.getByRole("button", { name: "Salir" }).click();
  controlar(await pagina.evaluate(() => sessionStorage.length) === 0, "Salir dejó algo guardado");
});

prueba("alta: si la respuesta se pierde, el reintento manda el mismo id; los montos con centavos no pasan", async ({ contexto, base }) => {
  const ficha = (cuerpo) => ({ negocio_id: cuerpo.id, ...cuerpo, activo: true, mp_conectado: false, tiene_link: false,
    servicios: cuerpo.servicios.map((s) => ({ ...s, id: "s1" })), profesionales: cuerpo.profesionales.map((p) => ({ ...p, id: "p1" })),
    cierres: [], avisos: [] });
  let guardado = null;
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/id-de-negocio")) return [200, { negocio_id: guardado ? "consultorio-peres-2" : "consultorio-peres" }];
    if (p.ruta.endsWith("/agenda/link")) return [200, { link: `/reservar/agenda/?n=x#k=${"a".repeat(43)}` }];
    if (p.ruta.endsWith("/mercadopago/conexion")) return [409, { detail: "Todavía no." }];
    if (p.metodo === "POST" && p.ruta.endsWith("/negocios")) {
      const primera = !guardado;
      guardado = ficha(p.cuerpo);
      return primera ? [502, "<html>se cortó</html>", "text/html"] : [201, guardado];
    }
    if (p.metodo === "PUT") return [200, ficha({ ...p.cuerpo, id: guardado.negocio_id })];
    if (p.ruta.endsWith("/negocios")) return [200, { negocios: guardado ? [guardado] : [] }];
    return [200, guardado];
  });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(`${base}/admin/reservas/alta/`);
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await boton("Entrar").click();
  await boton("Dar de alta un negocio").click();
  await pagina.getByLabel("Nombre", { exact: true }).fill("Consultorio Peres");
  await pagina.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value === "consultorio-peres"));
  await pagina.getByLabel("Rubro").selectOption("odontologia");
  await pagina.getByLabel("Zona").fill("La Plata");
  await pagina.getByLabel("Mail del dueño").fill("duenio@example.com");
  const dePrueba = pagina.getByLabel("Es un negocio de prueba");
  controlar(!(await dePrueba.isChecked()), "el alta nace marcada de prueba");
  await dePrueba.check();
  await boton("Seguir").click();
  await pagina.getByRole("group", { name: "Servicio 1" }).getByLabel("Nombre").fill("Limpieza");
  for (const mal of ["5000.00", "5.00", "5000,50"]) {
    await pagina.getByLabel("Seña", { exact: true }).fill(mal);
    await boton("Seguir").click();
    await pagina.getByText(/van en pesos, sin centavos/).waitFor();
    await pagina.getByLabel("Seña", { exact: true }).fill("");
  }
  await pagina.getByLabel("Seña", { exact: true }).fill("$ 5.000");
  await boton("Seguir").click();
  await boton("Arrancar con lunes a viernes, 9 a 13 y 15 a 19").click();
  controlar(!(await pagina.getByLabel("Atiende los feriados").isChecked()), "el alta nace atendiendo los feriados");
  await boton("Dar de alta").click();
  await pagina.getByText("No pudimos completar el pedido.", { exact: false }).waitFor();
  // Va y vuelve hasta el paso 1: el id no se propone de nuevo.
  await boton("Volver").click();
  await boton("Volver").click();
  await pagina.waitForTimeout(700);
  for (let i = 0; i < 2; i++) await boton("Seguir").click();
  await boton("Dar de alta").click();
  await pagina.getByText("Todavía no toma turnos: todos sus servicios llevan seña.", { exact: false }).waitFor();
  const altas = pedidos.filter((p) => p.metodo === "POST" && p.ruta.endsWith("/negocios")).map((p) => p.cuerpo);
  controlar(altas.length === 2 && JSON.stringify(altas[0]) === JSON.stringify(altas[1]), "el reintento no mandó lo mismo");
  controlar(altas[0].id === "consultorio-peres" && altas[0].servicios[0].sena === 5000 && altas[0].prueba === true && altas[0].atiende_feriados === false, `mandó ${JSON.stringify(altas[0])}`);
  // Quien atiende solo se llama como el negocio: al corregir el nombre, se corrige también.
  await boton("Volver a los negocios").click();
  await boton("Editar").click();
  await pagina.getByLabel("Nombre", { exact: true }).fill("Consultorio Pérez");
  await pagina.getByLabel("Es un negocio de prueba").uncheck();
  for (let i = 0; i < 2; i++) await boton("Seguir").click();
  await boton("Guardar los cambios").click();
  await pagina.getByRole("heading", { name: "Consultorio Pérez" }).waitFor();
  const put = pedidos.find((p) => p.metodo === "PUT").cuerpo;
  controlar(put.profesionales[0].nombre === "Consultorio Pérez", `el profesional quedó como ${put.profesionales[0].nombre}`);
  controlar(put.prueba === false, "no sacó la marca de prueba");
});

prueba("alta: Google Calendar se conecta con un link, se elige el calendario y se desconecta; apagado, no aparece", async ({ contexto, base }) => {
  const ficha = { negocio_id: "consultorio-perez", nombre: "Consultorio Pérez", zona: "La Plata", activo: true, prueba: true,
    mp_conectado: true, tiene_link: true, servicios: [{ id: "s1", nombre: "Consulta", sena: 0 }], profesionales: [], cierres: [],
    avisos: [] };
  const CALENDARIOS = { calendarios: [{ id: "dra@gmail.com", nombre: "Dra. Pérez", principal: true },
    { id: "consultorio@group.calendar.google.com", nombre: "Consultorio", principal: false }],
    recursos: [{ id: "r1", nombre: "Dra. Pérez" }, { id: "r2", nombre: "Dr. Gómez" }], elegidos: [] };
  let recursos = CALENDARIOS.recursos;
  let seCae = false;
  const apagado = { disponible: false, puede_conectar: false, conectado: false, en_uso: false, elegidos: [],
    sin_calendario: [], avisos: false, pausa: null };
  let google = "apagado";
  let estado = apagado;
  const LINK = "https://accounts.google.com/o/oauth2/v2/auth?client_id=x&state=abc.1.def&code_challenge=y";
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/agenda/google")) {
      if (google === "vieja") return [404, { detail: "Not Found" }];
      if (seCae) return [503, { detail: "No pudimos atender el pedido." }];
      if (p.metodo === "DELETE") estado = { ...apagado, disponible: true, puede_conectar: true };
      return [200, estado];
    }
    if (p.ruta.endsWith("/agenda/google/conexion")) return [200, { negocio_id: ficha.negocio_id, link: LINK, vence: "2026-12-24T15:30:00-03:00" }];
    if (p.ruta.endsWith("/agenda/google/calendarios")) {
      if (p.metodo === "GET") return [200, { ...CALENDARIOS, recursos, elegidos: estado.elegidos }];
      const elegidos = p.cuerpo.calendario ? [{ recurso_id: null, calendario: p.cuerpo.calendario }]
        : Object.entries(p.cuerpo.por_recurso).map(([recurso_id, calendario]) => ({ recurso_id, calendario }));
      estado = { ...estado, en_uso: true, avisos: true, elegidos,
        sin_calendario: p.cuerpo.por_recurso && !p.cuerpo.por_recurso.r2 ? ["Dr. Gómez"] : [] };
      return [200, estado];
    }
    if (p.ruta.endsWith("/negocios")) return [200, { negocios: [ficha] }];
    return [200, ficha];
  });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  const bloque = pagina.getByRole("heading", { name: "Conectar su Google Calendar" });
  // «Pedir el link» también es un botón de Mercado Pago: los de Google se buscan dentro de su bloque.
  const enGoogle = pagina.locator("section").filter({ has: bloque });
  const botonG = (name) => enGoogle.getByRole("button", { name, exact: true });
  const abrir = async () => {
    await boton("Sus links").click();
    await pagina.getByText("Su link de reservas").waitFor();
    await pagina.waitForLoadState("networkidle");
  };
  await pagina.goto(`${base}/admin/reservas/alta/`);
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await boton("Entrar").click();
  // Sin las variables de Google en la API, o con una API anterior (que no tiene la ruta), el bloque no existe.
  for (const como of ["apagado", "vieja"]) {
    google = como;
    await abrir();
    controlar(!(await bloque.count()), `con Google ${como}, el bloque aparece`);
    await boton("Volver a los negocios").click();
  }
  // Prendido, en un negocio real con RESERVAS_SOLO_DEMO cerrado: lo dice y no ofrece el link.
  google = "prendido";
  estado = { ...apagado, disponible: true };
  await abrir();
  await bloque.waitFor();
  await pagina.getByText("Por ahora se conecta solo en el negocio de demostración y en los marcados «de prueba».").waitFor();
  controlar(!(await botonG("Pedir el link").count()), "ofrece el link a un negocio que no puede conectar");
  await boton("Volver a los negocios").click();
  // En uno que puede: el link, sin la clave del panel adentro.
  estado = { ...estado, puede_conectar: true };
  await abrir();
  await botonG("Pedir el link").click();
  await pagina.getByText(LINK, { exact: true }).waitFor();
  await pagina.getByText("Vence a las 15:30", { exact: false }).waitFor();
  controlar(!(await pagina.content()).includes(CLAVE_PANEL), "la clave del panel quedó en la página");
  controlar(!(await botonG("Elegir calendario").count()), "deja elegir calendario antes de que el dueño dé el permiso");
  // El dueño aceptó: falta elegir, y mientras tanto sigue con la agenda de Aparecé.
  // Si justo falla la lectura, el bloque y el link siguen en pantalla.
  seCae = true;
  await botonG("Ya dio el permiso").click();
  await enGoogle.getByRole("alert").waitFor();
  await pagina.getByText(LINK, { exact: true }).waitFor();
  seCae = false;
  estado = { ...estado, conectado: true };
  await botonG("Ya dio el permiso").click();
  await pagina.getByText("El dueño ya dio el permiso. Falta elegir qué calendario se mira", { exact: false }).waitFor();
  await botonG("Elegir calendario").click();
  controlar(await pagina.getByLabel("Uno solo para todo el negocio").isChecked(), "no arranca en «uno solo»");
  await enGoogle.getByLabel(/^Calendario/).selectOption("consultorio@group.calendar.google.com");
  await botonG("Guardar").click();
  await pagina.getByText("Conectado: sus horarios dependen de Google Calendar").waitFor();
  await pagina.getByText("Google avisa al momento", { exact: false }).waitFor();
  let put = pedidos.filter((p) => p.metodo === "PUT").at(-1);
  controlar(JSON.stringify(put.cuerpo) === JSON.stringify({ calendario: "consultorio@group.calendar.google.com" }), `mandó ${JSON.stringify(put.cuerpo)}`);
  // Uno por profesional: el que queda sin calendario no se ofrece, y la pantalla lo dice.
  await botonG("Cambiar qué calendario se mira").click();
  await pagina.getByLabel("Uno por profesional").check();
  controlar(!(await botonG("Guardar").isEnabled()), "deja guardar sin ningún calendario elegido");
  await enGoogle.getByLabel(/^Dra\. Pérez/).selectOption("dra@gmail.com");
  await botonG("Guardar").click();
  await pagina.getByText("Sin calendario elegido, no se ofrecen turnos de: Dr. Gómez.").waitFor();
  put = pedidos.filter((p) => p.metodo === "PUT").at(-1);
  controlar(JSON.stringify(put.cuerpo) === JSON.stringify({ por_recurso: { r1: "dra@gmail.com" } }), `mandó ${JSON.stringify(put.cuerpo)}`);
  await capturar(pagina, "46-alta-google-calendar.png");
  // Con un solo profesional se ve un único select, y se guarda lo que muestra: no el reparto de antes.
  recursos = [CALENDARIOS.recursos[0]];
  await botonG("Cambiar qué calendario se mira").click();
  controlar(!(await pagina.getByLabel("Uno por profesional").count()), "ofrece repartir con un solo profesional");
  controlar((await enGoogle.getByLabel(/^Calendario/).inputValue()) === "dra@gmail.com", "no arranca en el calendario que ya tenía");
  await enGoogle.getByLabel(/^Calendario/).selectOption("consultorio@group.calendar.google.com");
  await botonG("Guardar").click();
  await botonG("Cambiar qué calendario se mira").waitFor();
  put = pedidos.filter((p) => p.metodo === "PUT").at(-1);
  controlar(JSON.stringify(put.cuerpo) === JSON.stringify({ calendario: "consultorio@group.calendar.google.com" }), `mandó ${JSON.stringify(put.cuerpo)}`);
  // Si el calendario elegido ya no está en la cuenta, se guarda el que se ve, no el borrado.
  estado = { ...estado, elegidos: [{ recurso_id: null, calendario: "borrado@group.calendar.google.com" }] };
  await botonG("Cambiar qué calendario se mira").click();
  await botonG("Guardar").click();
  await botonG("Cambiar qué calendario se mira").waitFor();
  put = pedidos.filter((p) => p.metodo === "PUT").at(-1);
  controlar(JSON.stringify(put.cuerpo) === JSON.stringify({ calendario: "dra@gmail.com" }), `mandó ${JSON.stringify(put.cuerpo)}`);
  recursos = CALENDARIOS.recursos;
  // En pausa se ve por qué, al volver a entrar.
  estado = { ...estado, pausa: "sin_permiso" };
  await boton("Volver a los negocios").click();
  await abrir();
  await pagina.getByText("Las reservas online están en pausa: Google ya no le da permiso a Aparecé", { exact: false }).waitFor();
  // Desconectar pregunta antes; si se dice que no, no pide nada.
  pagina.once("dialog", (d) => d.dismiss());
  await botonG("Desconectar Google Calendar").click();
  controlar(!pedidos.some((p) => p.metodo === "DELETE"), "desconectó sin confirmar");
  pagina.once("dialog", (d) => d.accept());
  await botonG("Desconectar Google Calendar").click();
  await botonG("Pedir el link").waitFor();
  controlar(!(await pagina.getByText("Conectado: sus horarios", { exact: false }).count()), "sigue diciendo conectado");
  controlar(pedidos.every((p) => p.ruta.startsWith("/api/reservas/admin/") && p.clave === CLAVE_PANEL && !p.query.includes(CLAVE_PANEL)),
    "algún pedido fue sin la clave en el encabezado, o con la clave en la dirección");
});

prueba("si la API todavía no manda la política, no deja reservar sin mostrarla: pide probar de nuevo", async ({ contexto, base }) => {
  // La web y la API se publican por separado: por unos minutos puede responder la API de antes.
  const { politica: _, ...deAntes } = EJEMPLO.servicios;
  let nueva = false;
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, nueva ? EJEMPLO.servicios : deAntes];
    return [404, { detail: "no" }];
  }, { sinPagina: true });
  const pagina = await contexto.newPage();
  const errores = [];
  pagina.on("pageerror", (e) => errores.push(e.message));
  await pagina.goto(`${base}/reservar/?n=${EJEMPLO.servicios.negocio.id}`);
  await pagina.getByText("Estamos actualizando la página. Probá de nuevo en un par de minutos.").waitFor();
  controlar(!errores.length, `la página se rompió: ${errores[0]}`);
  controlar(!(await pagina.getByRole("heading", { name: "Elegí el servicio" }).count()), "ofreció reservar sin la política");
  nueva = true;
  await pagina.getByRole("button", { name: /Probar de nuevo|Reintentar/ }).click();
  await pagina.getByText(EJEMPLO.servicios.politica.frases[0], { exact: true }).waitFor();
});

prueba("alta: la ficha y la política se cargan en la misma pantalla, también la del demo; la matrícula la marca Aparecé", async ({ contexto, base }) => {
  const listas = {
    localidades: [
      { id: "caba", nombre: "Ciudad de Buenos Aires", barrios: [{ id: "palermo", nombre: "Palermo" }] },
      { id: "la-plata", nombre: "La Plata", barrios: [{ id: "tolosa", nombre: "Tolosa" }, { id: "city-bell", nombre: "City Bell" }] },
    ],
    coberturas: [{ id: "particular", nombre: "Particular" }, { id: "ioma", nombre: "IOMA" }, { id: "osde", nombre: "OSDE" }],
  };
  const SIN = "El negocio todavía no cargó su política de cancelación: si cancelás, la devolución de la seña se arregla con el negocio.";
  let guardada = { negocio_id: "consultorio-demo", nombre: "Consultorio <b>Demo</b>", demo: false, prueba: false, localidad: null, barrio: null,
    lat: null, lng: null, matricula: null, matricula_verificada: false, coberturas: [], politica: null, politica_version: 0,
    politica_texto: SIN, preguntas: [] };
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/listas-de-ficha")) return [200, listas];
    if (p.ruta.endsWith("/matricula-verificada")) return [200, (guardada = { ...guardada, matricula_verificada: p.cuerpo.verificada })];
    if (p.ruta.endsWith("/ficha") && p.metodo === "PUT") {
      if (p.cuerpo.preguntas.some((q) => q.respuesta.includes("www."))) return [422, { detail: "La respuesta no puede llevar links ni direcciones de páginas." }];
      const cambia = JSON.stringify(p.cuerpo.politica) !== JSON.stringify(guardada.politica) && p.cuerpo.politica;
      guardada = { ...guardada, ...p.cuerpo, politica: p.cuerpo.politica ?? guardada.politica,
        lat: p.cuerpo.lat === null ? null : Math.round(p.cuerpo.lat * 1000) / 1000, lng: p.cuerpo.lng === null ? null : Math.round(p.cuerpo.lng * 1000) / 1000,
        matricula_verificada: guardada.matricula_verificada && p.cuerpo.matricula === guardada.matricula,
        politica_version: guardada.politica_version + (cambia ? 1 : 0),
        politica_texto: cambia ? "Si cancelás con 24 horas o más de anticipación, te devuelven la seña; con menos, no." : guardada.politica_texto };
      return [200, guardada];
    }
    if (p.ruta.endsWith("/ficha")) return [200, guardada];
    return [200, { negocios: [] }];
  });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(`${base}/admin/reservas/alta/`);
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await boton("Entrar").click();
  // Los demos no salen en la lista del alta, pero su ficha se abre desde acá.
  await boton("Ficha de Consultorio Demo").click();
  await pagina.getByRole("heading", { name: "Consultorio <b>Demo</b>" }).waitFor();
  controlar(!(await pagina.locator("h1 b").count()), "el nombre del negocio metió HTML en el panel");
  await pagina.getByText(SIN, { exact: true }).waitFor();
  controlar(await pagina.getByLabel("Barrio").isDisabled(), "deja elegir barrio sin localidad");
  await pagina.getByLabel(/^Localidad/).selectOption("la-plata");
  await pagina.getByLabel("Barrio").selectOption("tolosa");
  // La ubicación va con las dos coordenadas; la tolerancia sola no alcanza para una política.
  await pagina.getByLabel("Latitud (opcional)").fill("-34,92145");
  await boton("Guardar la ficha").click();
  await pagina.getByText("La ubicación va con latitud y longitud, o sin ninguna de las dos.").waitFor();
  await pagina.getByLabel("Longitud (opcional)").fill("-57.95453");
  await pagina.getByLabel("Minutos de tolerancia por llegar tarde (opcional)").fill("10");
  await boton("Guardar la ficha").click();
  await pagina.getByText("Para cargar la tolerancia, cargá también las horas de aviso de la política.").waitFor();
  await pagina.getByLabel("Horas de aviso para cancelar y que se devuelva la seña").fill("24");
  await pagina.getByLabel("Número de matrícula (opcional)").fill("MP 12345");
  await pagina.getByLabel("IOMA").check();
  // Las preguntas: hasta 5, con tope de largo, y la API rechaza los links.
  await boton("Agregar una pregunta").click();
  await boton("Guardar la ficha").click();
  await pagina.getByText("A la pregunta 1 le falta el texto: completala o quitala.").waitFor();
  controlar(await pagina.getByLabel("Pregunta 1").getAttribute("maxlength") === "120" && await pagina.getByLabel("Respuesta").getAttribute("maxlength") === "400",
    "las preguntas no tienen tope de largo");
  await pagina.getByLabel("Pregunta 1").fill("¿Atienden con obra social?");
  await pagina.getByLabel("Respuesta").fill("Mirá www.ejemplo.com");
  controlar(!(await boton("La comprobamos: marcarla como verificada").count()), "deja verificar un número que todavía no se guardó");
  await boton("Guardar la ficha").click();
  await pagina.getByText("La respuesta no puede llevar links ni direcciones de páginas.").waitFor();
  await pagina.getByLabel("Respuesta").fill("Sí: IOMA y particulares.");
  for (let i = 0; i < 4; i++) await boton("Agregar una pregunta").click();
  controlar(!(await boton("Agregar una pregunta").count()), "deja cargar más de 5 preguntas");
  for (let i = 0; i < 4; i++) await boton("Quitar esta pregunta").last().click();
  await boton("Guardar la ficha").click();
  await pagina.getByText("Guardado. La política quedó en la versión 1", { exact: false }).waitFor();
  const put = pedidos.filter((p) => p.metodo === "PUT").at(-1);
  controlar(put.ruta === "/api/reservas/admin/negocios/consultorio-demo/ficha" && put.clave === CLAVE_PANEL, "guardó en otro lado o sin la clave");
  controlar(JSON.stringify(put.cuerpo) === JSON.stringify({ localidad: "la-plata", barrio: "tolosa", lat: -34.92145, lng: -57.95453,
    matricula: "MP 12345", coberturas: ["ioma"], politica: { horas_aviso: 24, sena_descuenta: true, tolerancia_minutos: 10 },
    preguntas: [{ pregunta: "¿Atienden con obra social?", respuesta: "Sí: IOMA y particulares." }] }), `mandó ${JSON.stringify(put.cuerpo)}`);
  // «Verificada» no viaja con la ficha: es otro pedido, que hace Aparecé con su botón.
  controlar(!("matricula_verificada" in put.cuerpo), "la ficha manda la marca de verificada");
  await pagina.getByText("Así la lee hoy una persona (versión 1)").waitFor();
  await capturar(pagina, "52-alta-ficha-y-politica.png");
  controlar(await pagina.getByLabel("Latitud (opcional)").inputValue() === "-34.921", "no muestra la ubicación redondeada");
  await pagina.getByText("Sin verificar", { exact: true }).waitFor();
  // Marcar la matrícula no pisa lo que se está cargando sin guardar.
  await boton("Agregar una pregunta").click();
  await pagina.getByLabel("Pregunta 2").fill("¿Hay estacionamiento?");
  await boton("La comprobamos: marcarla como verificada").click();
  await pagina.getByText("Verificada por Aparecé", { exact: true }).waitFor();
  controlar(await pagina.getByLabel("Pregunta 2").inputValue() === "¿Hay estacionamiento?", "marcar la matrícula borró lo que se estaba cargando");
  await boton("Quitar esta pregunta").last().click();
  const marca = pedidos.find((p) => p.ruta.endsWith("/matricula-verificada"));
  controlar(marca.metodo === "POST" && JSON.stringify(marca.cuerpo) === JSON.stringify({ verificada: true }), "no marcó la matrícula con su pedido");
  // Guardar lo mismo no crea otra versión de la política.
  await boton("Guardar la ficha").click();
  await pagina.getByText("Guardado.", { exact: true }).waitFor();
  await boton("Volver").click();
  await boton("Dar de alta un negocio").waitFor();
});

const API_LOCAL = (process.env.API_LOCAL ?? "").replace(/\/+$/, "");
const DE_PUNTA_A_PUNTA = "de punta a punta con la API local: alta de un negocio, ocupar un horario y cambiar el link";
if (API_LOCAL && process.env.CLAVE_PANEL) {
  // La build apunta a http://localhost:8000 si no se define otra: la prueba tiene que hablar con esa misma.
  if (API_LOCAL !== "http://localhost:8000") throw new Error("API_LOCAL tiene que ser http://localhost:8000");
  prueba(DE_PUNTA_A_PUNTA, async ({ contexto }) => {
    // En localhost:3000: el origen que la API acepta por defecto (CORS_ORIGINS).
    const web = await servir(3000, "localhost");
    try {
      await deAltaAAgenda(contexto, "http://localhost:3000");
    } finally {
      web.closeAllConnections?.();
      await new Promise((listo) => web.close(listo));
    }
  });
} else console.log(`— Sin API_LOCAL y CLAVE_PANEL no corre: ${DE_PUNTA_A_PUNTA}`);

async function deAltaAAgenda(contexto, base) {
  const nombre = `Consultorio de Prueba Pérez ${Date.now() % 100000}`;
  const pagina = await contexto.newPage();
  // Paso 1: el negocio.
  await pagina.goto(`${base}/admin/reservas/alta/`);
  await pagina.getByLabel("Clave del panel").fill(process.env.CLAVE_PANEL);
  await pagina.getByRole("button", { name: "Entrar" }).click();
  await pagina.getByRole("button", { name: "Dar de alta un negocio" }).click();
  await pagina.getByLabel("Nombre", { exact: true }).fill(nombre);
  const id = nombre.toLowerCase().replace("é", "e").replaceAll(" ", "-").slice(0, 32);
  await pagina.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value.startsWith("consultorio-de-prueba-perez")));
  const elId = await pagina.getByLabel("Nombre para el link").inputValue();
  controlar(/^[a-z0-9-]{3,32}$/.test(elId) && id.startsWith("consultorio"), `el id no es legible: ${elId}`);
  await pagina.getByLabel("Rubro").selectOption("odontologia");
  await pagina.getByLabel("Zona").fill("La Plata");
  await pagina.getByLabel("Dirección (opcional)").fill("Calle 50 N.º 123");
  await pagina.getByLabel("Mostrarla a la gente").uncheck();
  await pagina.getByLabel("Mail del dueño").fill("duenio@example.com");
  await pagina.getByLabel("Cuántos le faltan hoy (opcional)").selectOption("3");
  await capturar(pagina, "40-alta-1-negocio.png");
  await pagina.getByRole("button", { name: "Seguir" }).click();
  // Paso 2: dos servicios, uno con seña.
  const servicio = (n) => pagina.getByRole("group", { name: `Servicio ${n}` });
  await servicio(1).getByLabel("Nombre").fill("Consulta");
  await servicio(1).getByLabel("Precio").fill("20.000");
  await pagina.getByRole("button", { name: "Agregar otro servicio" }).click();
  await servicio(2).getByLabel("Nombre").fill("Limpieza");
  await servicio(2).getByLabel("Duración").selectOption("45");
  await servicio(2).getByLabel("Seña").fill("5000");
  await capturar(pagina, "41-alta-2-servicios.png");
  await pagina.getByRole("button", { name: "Seguir" }).click();
  // Paso 3: todos los días de 9 a 18, así mañana siempre hay horarios.
  await pagina.getByRole("button", { name: "Dar de alta" }).click();
  await pagina.getByText("Marcá al menos un día de atención.").waitFor();
  for (const dia of ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]) {
    await pagina.getByRole("checkbox", { name: new RegExp(`^${dia}`) }).check();
  }
  // Y también los feriados: si no, la víspera de Navidad esta prueba no tendría horarios para mañana.
  await pagina.getByRole("checkbox", { name: "Atiende los feriados" }).check();
  // El mostrador abre también los sábados, hasta las 20: es solo para el resumen semanal.
  await pagina.getByRole("checkbox", { name: "Mostrador: sábado" }).check();
  await pagina.getByLabel("Cierra", { exact: true }).fill("20:00");
  await pagina.getByRole("button", { name: "Agregar un corte al mediodía el domingo" }).click();
  await capturar(pagina, "42-alta-3-horario.png");
  await pagina.getByRole("button", { name: "Dar de alta" }).click();
  // «Listo»: los links, cada uno con su Copiar.
  await pagina.getByText("Su link de reservas").waitFor();
  const linkAgenda = await pagina.getByText(/\/reservar\/agenda\/\?n=/).innerText();
  controlar(new RegExp(`/reservar/agenda/\\?n=${elId}#k=[A-Za-z0-9_-]{43}$`).test(linkAgenda), "el link de la agenda no tiene la forma esperada");
  controlar(await pagina.getByText(`?n=${elId}&via=google`, { exact: false }).isVisible(), "falta el link para Google");
  controlar(await pagina.getByRole("button", { name: /^Copiar / }).count() >= 4, "faltan botones de copiar");
  // Los primeros pasos: lo marcado queda en el navegador, y nada más que eso.
  await pagina.getByRole("checkbox", { name: /^Imprimir el QR/ }).check();
  await pagina.getByText("1 de 5 hechos.", { exact: false }).waitFor();
  const guardado = await pagina.evaluate(() => JSON.stringify({ ...localStorage }));
  controlar(guardado === JSON.stringify({ [`aparece-primeros-pasos-${elId}`]: '["qr"]' }), `guardó otra cosa: ${guardado}`);
  await capturar(pagina, "43-alta-listo.png");
  // Volver a la lista y editar: el formulario viene cargado y el id no se toca.
  await pagina.getByRole("button", { name: "Volver a los negocios" }).click();
  const fila = pagina.locator("li", { hasText: nombre });
  await fila.getByRole("button", { name: "Editar" }).click();
  controlar(await pagina.getByLabel("Nombre", { exact: true }).inputValue() === nombre, "la edición no vino cargada");
  controlar(!(await pagina.getByLabel("Nombre para el link").count()), "deja cambiar el id");
  controlar(await pagina.getByLabel("Cuántos le faltan hoy (opcional)").inputValue() === "3", "no guardó lo que dijo el dueño");
  await pagina.getByRole("button", { name: "Seguir" }).click();
  await pagina.getByRole("button", { name: "Seguir" }).click();
  controlar(await pagina.getByLabel("Cierra", { exact: true }).inputValue() === "20:00" &&
    await pagina.getByRole("checkbox", { name: "Mostrador: sábado" }).isChecked(), "no guardó el horario del mostrador");
  controlar(await pagina.getByRole("checkbox", { name: "Atiende los feriados" }).isChecked(), "no guardó que atiende los feriados");

  // La agenda, con el link privado: ocupa las 10 de mañana «por WhatsApp».
  const agenda = await contexto.newPage();
  agenda.on("dialog", (d) => void d.accept());
  await agenda.goto(base + new URL(linkAgenda, base).pathname + new URL(linkAgenda, base).search + new URL(linkAgenda, base).hash);
  // Recién dado de alta: no hay tasa, y al lado va lo que dijo el dueño.
  const faltas = agenda.getByRole("group", { name: "Faltas" });
  await faltas.getByText("3 de cada 10").waitFor();
  controlar((await faltas.innerText()).includes("esta semana: sin datos suficientes (0 de 10 marcados)"), "inventa una tasa");
  await agenda.getByRole("button", { name: "Ocupar horario" }).click();
  await agenda.getByRole("button", { name: "Mañana" }).click();
  await agenda.getByRole("button", { name: "WhatsApp" }).click();
  await capturar(agenda, "44-agenda-ocupar.png");
  await agenda.getByRole("button", { name: "Ocupar a las 10:00" }).click();
  await agenda.getByText(/Listo: ocupaste el .* de 10:00 a 10:30/).waitFor();
  await agenda.getByText("Ocupado · WhatsApp").waitFor();
  await capturar(agenda, "45-agenda-con-bloqueo.png");

  // En /reservar esa hora ya no está; al liberarla, vuelve.
  const horasDeManana = async () => {
    const reservar = await contexto.newPage();
    await reservar.goto(`${base}/reservar/?n=${elId}`);
    await reservar.getByRole("button", { name: /Consulta/ }).click();
    const boton = reservar.getByRole("button", { name: /^\d\d:\d\d/ });
    await boton.first().waitFor();
    // El botón del día («mié 23/12»), no los de las horas: si hoy ya no quedan horarios, mañana es el día que se muestra
    // y cada hora lleva esa fecha en su nombre.
    const delDia = new RegExp(`^\\D{3}\\s*${Number(mananaAr.slice(8))}/${Number(mananaAr.slice(5, 7))}$`);
    await reservar.getByRole("button", { name: delDia }).click();
    const horas = (await boton.allInnerTexts()).map((h) => h.slice(0, 5));
    await reservar.close();
    return horas;
  };
  const conBloqueo = await horasDeManana();
  controlar(conBloqueo.includes("09:30") && conBloqueo.includes("10:30"), `faltan horas libres: ${conBloqueo}`);
  controlar(!conBloqueo.includes("10:00"), "las 10:00 ocupadas se siguen ofreciendo");
  await agenda.locator("li", { hasText: "Ocupado · WhatsApp" }).getByRole("button", { name: "Liberar" }).click();
  await agenda.getByText("Listo: ese horario vuelve a ofrecerse.").waitFor();
  controlar((await horasDeManana()).includes("10:00"), "al liberarlas, las 10:00 no volvieron");

  // Cambia su link: la página sigue andando con el nuevo y el viejo ya no abre.
  await agenda.getByText("Bajar la agenda o cambiar mi link").click();
  await agenda.getByRole("button", { name: "Cambiar mi link" }).click();
  await agenda.getByText("Este es tu link nuevo").waitFor();
  await capturar(agenda, "46-agenda-link-nuevo.png");
  const linkNuevo = await agenda.getByText(/\/reservar\/agenda\/\?n=/).innerText();
  controlar(linkNuevo !== linkAgenda && agenda.url().endsWith(new URL(linkNuevo, base).hash), "la página no quedó con el link nuevo");
  await agenda.reload();
  await agenda.getByRole("button", { name: "Ocupar horario" }).waitFor();
  const vieja = await contexto.newPage();
  await vieja.goto(base + new URL(linkAgenda, base).pathname + new URL(linkAgenda, base).search + new URL(linkAgenda, base).hash);
  await vieja.getByText(/Este link de la agenda ya no anda/).waitFor();
}

// --- El buscador entre negocios (/reservar/buscar) ---

prueba("el buscador compara negocios, explica el orden y lleva a /reservar con el horario elegido", async ({ contexto, base }) => {
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/buscar/filtros")) return [200, EJEMPLO.buscar_filtros];
    if (p.ruta.endsWith("/buscar")) return [200, EJEMPLO.buscar];
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/buscar/?via=instagram`);
  await pagina.getByRole("heading", { name: "Buscá un turno" }).waitFor();
  // Sin decir qué se busca no hay pedido.
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  await pagina.getByText("Escribí qué servicio buscás o elegí un rubro.").waitFor();
  controlar(!pedidos.some((p) => p.ruta.endsWith("/buscar")), "buscó sin decir qué");

  await pagina.getByLabel("¿Qué servicio buscás?").fill("limpieza dental");
  await pagina.getByLabel("Dónde").selectOption({ label: "Palermo" });
  await pagina.getByRole("button", { name: "Después de las 18" }).click();
  // El precio se limpia antes de contar: lo pegado con símbolos no se corta por la mitad, los centavos no son pesos y
  // son 9 dígitos como mucho.
  const precio = pagina.getByLabel("Precio máximo (opcional)");
  for (const [pegado, queda] of [["ARS 1.250.000,00", "1250000"], ["$ 40.000,00", "40000"], ["40.000", "40000"],
    ["12345678901234", "123456789"]]) {
    await precio.fill(pegado);
    controlar((await precio.inputValue()) === queda, `«${pegado}» quedó ${await precio.inputValue()}`);
  }
  await pagina.getByLabel("Precio máximo (opcional)").fill("$ 40.000");
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  await pagina.getByRole("heading", { name: "2 opciones con turnos libres" }).waitFor();

  // Los filtros van en el cuerpo de un POST: en la dirección del pedido y en la de la página no queda nada de lo escrito.
  const busqueda = pedidos.find((p) => p.ruta.endsWith("/buscar"));
  controlar(busqueda.metodo === "POST" && busqueda.query === "", `la búsqueda fue por ${busqueda.metodo} ${busqueda.query}`);
  controlar(JSON.stringify(busqueda.cuerpo) === JSON.stringify({ que: "limpieza dental",
    barrio: "Palermo, Ciudad de Buenos Aires", franja: "noche", precio_maximo: 40000, limite: 10, via: "instagram" }),
    `filtros de más o de menos: ${JSON.stringify(busqueda.cuerpo)}`);
  controlar(new URL(pagina.url()).search === "?via=instagram", `lo escrito quedó en la barra: ${pagina.url()}`);
  const guardado = await pagina.evaluate(() => JSON.stringify([{ ...window.localStorage }, { ...window.sessionStorage }, document.cookie]));
  controlar(!/limpieza|Palermo|40000/.test(guardado), `la búsqueda quedó guardada en el navegador: ${guardado}`);

  // Cada opción con su porqué, en el orden de la API; el nombre de un negocio con HTML no mete HTML.
  const tarjetas = pagina.locator("article[data-negocio]");
  controlar((await tarjetas.count()) === 3, "no muestra las tres opciones");
  const ids = await tarjetas.evaluateAll((lista) => lista.map((a) => a.getAttribute("data-negocio")));
  controlar(JSON.stringify(ids) === JSON.stringify(EJEMPLO.buscar.opciones.map((o) => o.negocio_id)), "cambió el orden de la API");
  for (const o of EJEMPLO.buscar.opciones) await pagina.getByText(o.por_que, { exact: true }).waitFor();
  controlar(!(await pagina.locator("article b, article i").count()), "un nombre de negocio metió HTML");
  const primera = tarjetas.nth(0);
  controlar(/\$\s?30\.000/.test(await primera.innerText()) && /Seña \$\s?5\.000/.test(await primera.innerText()), "falta el precio o la seña");
  controlar(/Matrícula verificada/.test(await primera.innerText()) && /a 0,8 km/.test(await primera.innerText()), "falta la matrícula o la distancia");
  controlar((await primera.locator("a.r-pildora").count()) === 3, "no muestra los 3 primeros horarios");
  // La que pide seña en un negocio que todavía no las toma: sin horarios, y lo dice.
  const ultima = tarjetas.nth(2);
  controlar((await ultima.locator("a").count()) === 0 && /todavía no toma reservas con seña/.test(await ultima.innerText()),
    "ofrece reservar donde no se puede");
  controlar(/No publica el precio/.test(await ultima.innerText()), "inventó un precio");
  await pagina.getByText("No pudimos consultar la agenda de Sonrisas del Sur.", { exact: false }).waitFor();
  await pagina.getByText("Cómo se ordenan los resultados").click();
  await pagina.getByText("Ningún negocio paga para salir primero.", { exact: false }).waitFor();
  await capturar(pagina, "60-buscar-resultados.png");

  // El horario elegido lleva a /reservar del negocio, derecho al paso 3 y con la política a la vista: recién ahí se reserva.
  const elegido = EJEMPLO.buscar.opciones[0].horarios[1];
  await primera.locator("a.r-pildora").nth(1).click();
  await pagina.getByRole("heading", { name: "Tus datos" }).waitFor();
  const destino = new URL(pagina.url());
  controlar(destino.pathname === "/reservar/" && destino.search ===
    `?n=${EJEMPLO.servicios.negocio.id}&s=${EJEMPLO.servicios.servicios[0].servicio_id}&h=${elegido.horario_id}&d=${elegido.inicio.slice(0, 10)}&via=instagram`,
    `otro link: ${pagina.url()}`);
  await pagina.getByText(elegido.inicio.slice(11, 16), { exact: false }).first().waitFor();
  await pagina.getByText("Política de cancelación de este turno").waitFor();
  await pagina.getByText(EJEMPLO.servicios.politica.frases[0], { exact: false }).first().waitFor();
  controlar(!pedidos.some((p) => p.metodo === "POST" && p.ruta.endsWith("/reservas")), "reservó sin que nadie tocara «Reservar»");
  controlar(pedidos.find((p) => p.ruta.endsWith("/servicios")).query === "?via=instagram", "no pasó la via a /reservar");
});

prueba("el buscador dice cuando no entendió qué día no sirve, y solo entonces", async ({ contexto, base }) => {
  let sin_filtrar = true;
  let otros = {};
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/buscar/filtros")) return [200, EJEMPLO.buscar_filtros];
    if (p.ruta.endsWith("/buscar")) return [200, { ...EJEMPLO.buscar, entendido: { ...EJEMPLO.buscar.entendido, sin_filtrar, ...otros } }];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/buscar/`);
  await pagina.getByLabel("¿Qué servicio buscás?").fill("limpieza dental, no puedo el lunes a la mañana");
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  const aviso = pagina.getByText("No entendimos qué día u hora no te sirve", { exact: false });
  await aviso.waitFor();
  await capturar(pagina, "68-buscar-sin-filtrar.png");
  sin_filtrar = false;
  otros = { hora_sin_usar: true, se_corto: true };
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  await aviso.waitFor({ state: "detached" });
  await pagina.getByText("La hora que escribiste es de uno solo de los días", { exact: false }).waitFor();
  await pagina.getByText("Buscamos en 14 días por vez", { exact: false }).waitFor();
});

prueba("el buscador muestra aparte, y rotulado, lo que solo se parece", async ({ contexto, base }) => {
  const [una, otra] = EJEMPLO.buscar.opciones;
  const parecido = {
    ...otra,
    servicio: { ...otra.servicio, id: "cejas", nombre: "Limpieza de cejas" },
    cumple_todo: false,
    por_que: "Es un parecido: el nombre se parece a lo pedido, pero puede ser otro servicio. Fijate antes de reservar.",
  };
  let respuesta = { ...EJEMPLO.buscar, opciones: [una], parecidos: [parecido] };
  await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/buscar/filtros")) return [200, EJEMPLO.buscar_filtros];
    if (p.ruta.endsWith("/buscar")) return [200, respuesta];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/buscar/`);
  await pagina.getByLabel("¿Qué servicio buscás?").fill("limpieza facial");
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  // Lo que se cuenta como opción es solo lo pedido.
  await pagina.getByRole("heading", { name: "1 opción con turnos libres" }).waitFor();
  const aparte = pagina.getByRole("region", { name: "Parecidos a lo que buscás" });
  await aparte.getByText("Limpieza de cejas").waitFor();
  controlar((await aparte.getByText("Parecido", { exact: true }).count()) === 1, "el parecido no lleva su rótulo");
  controlar((await pagina.getByText("Parecido", { exact: true }).count()) === 1, "lo pedido quedó rotulado como parecido");
  await capturar(pagina, "69-buscar-parecidos.png");
  // Una API de antes no manda el campo.
  respuesta = { ...EJEMPLO.buscar, parecidos: undefined };
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  await aparte.waitFor({ state: "detached" });
});

prueba("el buscador sin resultados dice qué filtro cambiar y ofrece «Avisame si se libera»", async ({ contexto, base }) => {
  let vuelta = 0;
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/buscar/filtros")) return [200, EJEMPLO.buscar_filtros];
    if (p.ruta.endsWith("/buscar")) return [200, vuelta++ ? { ...EJEMPLO.buscar, entendido: { ...EJEMPLO.buscar.entendido, demo: true } } : EJEMPLO.buscar_sin_resultados];
    if (p.ruta.endsWith("/espera")) {
      return [201, { estado: "pendiente", avisa: false, email: p.cuerpo.email, horas_para_confirmar: 24, minutos_para_tomarlo: 20 }];
    }
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/buscar/`);
  await pagina.getByLabel("¿Qué servicio buscás?").fill("consulta demo");
  await pagina.getByLabel("Desde").fill("2026-12-20");
  await pagina.getByLabel("Hasta").fill("2026-12-20");
  await pagina.getByRole("button", { name: "Después de las 18" }).click();
  await pagina.getByRole("button", { name: "Buscar turnos" }).click();
  await pagina.getByRole("heading", { name: "No encontramos turnos con todo lo que pediste" }).waitFor();
  // Lo simulado se dice: arriba y en el negocio.
  await pagina.getByText("Negocio de demostración: los datos son inventados.").waitFor();
  controlar(!(await pagina.locator("article[data-negocio]").count()), "inventó una opción");
  await pagina.getByText("Hay turnos el lunes 21/12 a la noche.").waitFor();

  // El negocio con lista de espera: el «Avisame si se libera» de siempre, para ese servicio y esos días.
  const espera = pagina.locator("[data-espera-de]");
  controlar((await espera.count()) === 1 && /Consultorio Demo/.test(await espera.innerText()), "no ofrece la lista de espera");
  await espera.getByRole("button", { name: "Avisame si se libera" }).click();
  await espera.getByLabel("Nombre y apellido").fill("Ana Pérez");
  await espera.getByLabel(/^Email/).fill("ana@example.com");
  await capturar(pagina, "61-buscar-sin-resultados.png");
  await espera.getByRole("button", { name: /Avisame|Anotarme/ }).last().click();
  await espera.getByText("Lista de espera de prueba: recibimos el pedido").waitFor();
  const anotada = pedidos.find((p) => p.ruta.endsWith("/espera"));
  const demo = EJEMPLO.servicios_demo;
  controlar(anotada.ruta.includes(`/negocios/${demo.negocio.id}/`) && anotada.cuerpo.servicio_id === demo.servicios[0].servicio_id
    && anotada.cuerpo.desde === "2026-12-20" && anotada.cuerpo.hasta === "2026-12-20", `se anotó para otra cosa: ${JSON.stringify(anotada)}`);

  // «Buscar así» cambia solo ese filtro y busca de nuevo.
  await pagina.getByRole("button", { name: "Buscar así" }).click();
  await pagina.getByRole("heading", { name: "2 opciones con turnos libres" }).waitFor();
  const segunda = pedidos.filter((p) => p.ruta.endsWith("/buscar"))[1];
  controlar(JSON.stringify(segunda.cuerpo) === JSON.stringify({ que: "consulta demo", desde: "2026-12-21", hasta: "2026-12-21",
    franja: "noche", limite: 10, via: "link" }), `la sugerencia cambió otra cosa: ${JSON.stringify(segunda.cuerpo)}`);
  controlar((await pagina.getByLabel("Desde").inputValue()) === "2026-12-21", "el formulario no quedó con la sugerencia");
});

prueba("del buscador a /reservar con un horario que ya se ocupó: lo dice y muestra los que quedan", async ({ contexto, base }) => {
  const pedidos = await conApi(contexto, async (p) => {
    if (p.ruta.endsWith("/servicios")) return [200, EJEMPLO.servicios];
    if (p.ruta.endsWith("/horarios")) return [200, EJEMPLO.horarios];
    return [404, { detail: "No existe." }];
  });
  const n = EJEMPLO.servicios.negocio.id;
  const s = EJEMPLO.servicios.servicios[0].servicio_id;
  const libre = EJEMPLO.horarios.horarios[0];
  const pagina = await contexto.newPage();
  // Un horario con buena forma que la API ya no ofrece: no se reserva con lo que diga la dirección.
  await pagina.goto(`${base}/reservar/?n=${n}&s=${s}&h=h1_YaNoEstaLibre0000&d=${libre.inicio.slice(0, 10)}`);
  await pagina.getByText("El horario que elegiste ya no está libre. Acá están los que quedan.").waitFor();
  await pagina.getByRole("heading", { name: "Elegí el día y el horario" }).waitFor();
  await hora(pagina, libre.inicio.slice(11, 16)).first().waitFor();
  controlar(!pedidos.some((p) => p.metodo === "POST"), "mandó algo con un horario que no está");
  // Con un servicio o un horario mal formados, la página de siempre: paso 1 y ningún pedido de horarios.
  const otra = await contexto.newPage();
  const antes = pedidos.filter((p) => p.ruta.endsWith("/horarios")).length;
  await otra.goto(`${base}/reservar/?n=${n}&s=${encodeURIComponent("<script>")}&h=cualquiera`);
  await otra.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
  await otra.waitForTimeout(300);
  controlar(pedidos.filter((p) => p.ruta.endsWith("/horarios")).length === antes, "pidió horarios de un servicio mal formado");
});

// --- La mudanza: de la dirección de onrender.com a la propia (web/app/reservar/_lib/mudanza.tsx) ---

const VIEJA = "https://aparece-reservas-web.onrender.com";
const NUEVA = "https://reservas.aparece.com.ar";

// out/ servido en las dos direcciones, como hace Render con un dominio propio. La build de la prueba no tiene
// RESERVAS_WEB_URL: se escribe acá, en el mismo lugar donde la deja la compilación. Lo de la nueva puede tardar.
async function enLasDosDirecciones(contexto, base, publica, demora = 0) {
  const abiertas = [];
  await contexto.route(/^https:\/\/(aparece-reservas-web\.onrender\.com|reservas\.aparece\.com\.ar)\//, async (ruta) => {
    const url = new URL(ruta.request().url());
    if (url.pathname.startsWith("/api/")) return ruta.fallback();
    const r = await fetch(base + url.pathname + url.search);
    let cuerpo = Buffer.from(await r.arrayBuffer());
    if (ruta.request().isNavigationRequest()) {
      abiertas.push(url.origin + url.pathname + url.search);
      const html = cuerpo.toString();
      controlar(html.includes('<script data-direccion="">'), `${url.pathname} no tiene el paso a la dirección nueva`);
      cuerpo = Buffer.from(html.replace('<script data-direccion="">', `<script data-direccion="${publica}">`));
      if (url.origin === NUEVA && demora) await new Promise((listo) => setTimeout(listo, demora));
    }
    return ruta.fulfill({ status: r.status, headers: { "content-type": r.headers.get("content-type") }, body: cuerpo }).catch(() => undefined);
  });
  return abiertas;
}

prueba("mudanza: un link viejo de onrender.com pasa a la misma página del dominio propio, con todo, y no pide nada dos veces", async ({ contexto, base }) => {
  const id = EJEMPLO.servicios.negocio.id;
  const llave = "k".repeat(43);
  const codigo = "AbCdEfGhIjKlMnOpQrStUvWxYz012345";
  // La nueva tarda un segundo: la página vieja alcanza a arrancar, y no tiene que pedir ni tocar nada.
  const abiertas = await enLasDosDirecciones(contexto, base, NUEVA, 1000);
  const pedidos = await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
  const casos = [
    [`/reservar/?n=${id}&via=qr`, `/reservar/?n=${id}&via=qr`],
    [`/reservar/agenda/?n=${id}#k=${llave}`, `/reservar/agenda/?n=${id}#k=${llave}`],
    [`/reservar/espera/?e=esp1#c=${codigo}`, `/reservar/espera/?e=esp1#c=${codigo}`],
    [`/reservar/compartir/?n=${id}`, `/reservar/compartir/?n=${id}`],
    ["/reservar/privacidad/", "/reservar/privacidad/"],
    ["/admin/reservas/alta/", "/admin/reservas/alta/"],
    // La página saca el código de la barra al leerlo: queda el número.
    [`/turnos/#r=res1&c=${codigo}`, "/turnos/?r=res1"],
  ];
  for (const [viejo, nuevo] of casos) {
    pedidos.length = 0;
    abiertas.length = 0;
    const pagina = await contexto.newPage();
    await pagina.goto(VIEJA + viejo, { waitUntil: "commit" });
    await pagina.waitForURL(NUEVA + nuevo);
    await pagina.waitForTimeout(400);
    const sinHash = viejo.split("#")[0];
    controlar(JSON.stringify(abiertas) === JSON.stringify([VIEJA + sinHash, NUEVA + sinHash]), `${viejo}: abrió ${abiertas}`);
    if (viejo.includes("via=qr")) {
      const visitas = pedidos.filter((p) => p.ruta.endsWith("/servicios"));
      controlar(visitas.length === 1 && visitas[0].query === "?via=qr", `contó ${visitas.length} visitas`);
    }
    if (viejo.startsWith("/turnos")) {
      controlar(pedidos.length >= 1 && pedidos[0].cuerpo?.codigo === codigo, "el código del link no llegó a la dirección nueva");
    }
    await pagina.close();
  }
});

prueba("mudanza: al volver de pagar a la dirección vieja, el código guardado en este navegador viaja a la nueva", async ({ contexto, base }) => {
  const codigo = "AbCdEfGhIjKlMnOpQrStUvWxYz012345";
  await enLasDosDirecciones(contexto, base, NUEVA, 500);
  const pedidos = await conApi(contexto, async () => [404, { detail: "no" }]);
  // Guardado solo en la dirección vieja, como quedó al reservar.
  await contexto.addInitScript(([vieja, c, fin]) => {
    if (location.origin === vieja) localStorage.setItem("aparece-reservas", JSON.stringify({ reservas: { res1: { codigo: c, fin, vence: null } }, pedidos: {} }));
  }, [VIEJA, codigo, iso(ahora + 24 * 60 * MINUTO)]);
  const pagina = await contexto.newPage();
  await pagina.goto(`${VIEJA}/turnos/?r=res1&status=approved`, { waitUntil: "commit" });
  await pagina.waitForURL(`${NUEVA}/turnos/?r=res1`);
  await pagina.waitForTimeout(400);
  controlar(pedidos.length >= 1 && pedidos.every((p) => p.cuerpo?.codigo === codigo), "la dirección nueva no recibió el código");
  // Una reserva que este navegador no conoce pasa igual, sin código: la pantalla pide el teléfono.
  pedidos.length = 0;
  await pagina.goto(`${VIEJA}/turnos/?r=otra`, { waitUntil: "commit" });
  await pagina.waitForURL(`${NUEVA}/turnos/?r=otra`);
  controlar(!pedidos.length, "consultó una reserva sin código");
});

prueba("mudanza: con la dirección de prueba no redirige nada, y en la nueva tampoco (no da vueltas)", async ({ contexto, base }) => {
  const id = EJEMPLO.servicios.negocio.id;
  await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
  const abiertas = await enLasDosDirecciones(contexto, base, "");
  const pagina = await contexto.newPage();
  await pagina.goto(`${VIEJA}/reservar/?n=${id}`);
  await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
  controlar(abiertas.length === 1 && pagina.url() === `${VIEJA}/reservar/?n=${id}`, `sin dominio propio fue a ${pagina.url()}`);
  const otro = await contexto.browser().newContext();
  try {
    await conApi(otro, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
    const deNuevo = await enLasDosDirecciones(otro, base, NUEVA);
    const directa = await otro.newPage();
    await directa.goto(`${NUEVA}/reservar/?n=${id}`);
    await directa.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
    controlar(deNuevo.length === 1, `la dirección nueva se abrió ${deNuevo.length} veces`);
  } finally {
    await otro.close();
  }
});

// --- Con la web compilada de verdad con un dominio propio (DOMINIO=…) ---

if (process.env.DOMINIO) {
  prueba("dominio propio: el aviso «QR de prueba» no está, y el QR y los links llevan al dominio propio", async ({ contexto, base }) => {
    await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
    const id = EJEMPLO.servicios.negocio.id;
    const pagina = await contexto.newPage();
    await pagina.goto(`${base}/reservar/compartir/?n=${id}`);
    await pagina.locator('img[data-qr="pantalla"]').waitFor();
    await pagina.locator('img[data-qr="historia"]').waitFor();
    const texto = await pagina.locator("body").innerText();
    controlar(!/dirección de prueba/i.test(texto), "sigue diciendo que la dirección es de prueba");
    const alt = await pagina.locator('img[data-qr="historia"]').getAttribute("alt");
    controlar(!/dirección de prueba/i.test(alt), "la historia sigue diciendo que la dirección es de prueba");
    const delQr = await leerQr(pagina, 'img[data-qr="pantalla"]', 600);
    controlar(delQr === `${process.env.DOMINIO}/reservar/?n=${id}&via=qr`, `el QR lleva a ${delQr}`);
    for (const [nombre, valor] of [["direccion-del-qr", "propia"], ["direccion-publica", process.env.DOMINIO]]) {
      const leido = await pagina.locator(`meta[name="${nombre}"]`).getAttribute("content");
      controlar(leido === valor, `${nombre} dice ${leido}`);
    }
  });

  prueba("dominio propio: el QR viejo de onrender.com abre la página de siempre en el dominio propio", async ({ contexto, base }) => {
    const id = EJEMPLO.servicios.negocio.id;
    await conApi(contexto, async (p) => (p.ruta.endsWith("/servicios") ? [200, EJEMPLO.servicios] : [404, { detail: "no" }]));
    await contexto.route((url) => [VIEJA, process.env.DOMINIO].includes(url.origin) && !url.pathname.startsWith("/api/"), async (ruta) => {
      const url = new URL(ruta.request().url());
      const r = await fetch(base + url.pathname + url.search);
      return ruta.fulfill({ status: r.status, headers: { "content-type": r.headers.get("content-type") }, body: Buffer.from(await r.arrayBuffer()) });
    });
    const pagina = await contexto.newPage();
    await pagina.goto(`${VIEJA}/reservar/?n=${id}&via=qr`, { waitUntil: "commit" });
    await pagina.waitForURL(`${process.env.DOMINIO}/reservar/?n=${id}&via=qr`);
    await pagina.getByRole("heading", { name: "Elegí el servicio" }).waitFor();
  });
}

// --- La turnera: «Mis horarios», «Pasame tu horario», los turnos ya dados, el alta de ejemplo y los cambios ---

const LLAVE_DUENO = "Tu9-_".repeat(8) + "abc";
const enDias = (n) => iso(ahora + n * 24 * 60 * MINUTO).slice(0, 10);
const LUNES_A_VIERNES = [0, 1, 2, 3, 4].flatMap((dia) => [{ dia, desde: "09:00", hasta: "13:00" }, { dia, desde: "15:00", hasta: "19:00" }]);
const ANA = { id: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4", nombre: "Dra. Ana Paz" };
const BRUNO = { id: "b1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4", nombre: "Lic. Bruno Ríos" };
const cambioDe = (cambios = {}) => ({ id: `c${Math.random()}`, cuando: `${hoyAr}T10:32:00-03:00`, quien: "dueno", tipo: "semana",
  resumen: "Dra. Ana Paz: horario nuevo.", raros: [], deshecho: false, ...cambios });

function horariosDe({ estado = "aprobada", profesionales = [ANA], historial = [], avisos = [], demo = false } = {}) {
  return {
    negocio_id: "estetica-real", negocio: "Estética Real", demo, estado, grilla_minutos: 30,
    profesionales: profesionales.map((p) => ({ horario: copia(LUNES_A_VIERNES), proximas: [], dias_sueltos: [], ...p })),
    historial, se_puede_deshacer: historial.some((c) => !c.deshecho && c.tipo === "semana"), avisos,
  };
}

// Una API de mentira con memoria: guarda la turnera y responde como api/app/reservas/turnera.py. `antes` deja que cada
// prueba conteste otra cosa (un 401, un 422) antes de que se toque nada.
async function conTurnera(contexto, datos, { antes = () => null, acceso = (p) => p.llave === LLAVE_DUENO || p.clave === CLAVE_PANEL } = {}) {
  const anotar = (tipo, resumen) => {
    datos.historial.unshift(cambioDe({ tipo, resumen }));
    datos.se_puede_deshacer = true;
  };
  const pedidos = await conAgenda(contexto, async (p) => {
    const otra = antes(p);
    if (otra) return otra;
    if (!acceso(p)) return [401, { detail: "Ese link de la agenda no anda." }];
    const ruta = p.ruta.replace("/api/reservas", "");
    datos.avisos = [];
    const semana = /^\/negocios\/estetica-real\/agenda\/horarios\/profesionales\/([a-f0-9]{32})\/semana$/.exec(ruta);
    const dia = /^\/negocios\/estetica-real\/agenda\/horarios\/profesionales\/([a-f0-9]{32})\/dias\/(\d{4}-\d\d-\d\d)(\/baja)?$/.exec(ruta);
    if (ruta === "/negocios/estetica-real/agenda/horarios" && p.metodo === "GET") return [200, datos];
    if (semana && p.metodo === "PUT") {
      const prof = datos.profesionales.find((x) => x.id === semana[1]);
      if (p.cuerpo.vale_desde) prof.proximas.push({ vale_desde: p.cuerpo.vale_desde, horario: p.cuerpo.horario });
      else prof.horario = p.cuerpo.horario;
      anotar("semana", `${prof.nombre}: horario nuevo.`);
      if (p.cuerpo.horario.every((t) => t.dia !== 4))
        datos.avisos = ["Hay 1 turno ya dado que queda fuera del horario nuevo: el viernes 8 de enero a las 10:00. Ese turno sigue en pie: avisale a esa persona o atendela igual."];
      return [200, datos];
    }
    if (dia && p.metodo === "PUT") {
      const prof = datos.profesionales.find((x) => x.id === dia[1]);
      prof.dias_sueltos.push({ dia: dia[2], dia_semana: "sábado", horario: p.cuerpo.horario });
      anotar("dia_suelto", `${prof.nombre}: el ${dia[2]} con otro horario.`);
      return [200, datos];
    }
    if (dia && dia[3] && p.metodo === "POST") {
      const prof = datos.profesionales.find((x) => x.id === dia[1]);
      prof.dias_sueltos = prof.dias_sueltos.filter((d) => d.dia !== dia[2]);
      anotar("dia_suelto_quitado", `${prof.nombre}: el ${dia[2]} vuelve al horario de siempre.`);
      return [200, datos];
    }
    if (ruta === "/negocios/estetica-real/agenda/horarios/deshacer" && p.metodo === "POST") {
      const ultimo = datos.historial.find((c) => !c.deshecho);
      if (!ultimo) return [422, { detail: "No hay ningún cambio para deshacer." }];
      ultimo.deshecho = true;
      datos.se_puede_deshacer = false;
      return [200, datos];
    }
    if (ruta === "/negocios/estetica-real/agenda/horarios/confirmacion" && p.metodo === "POST") {
      datos.estado = "para_revisar";
      return [200, datos];
    }
    if (ruta === "/admin/negocios/estetica-real/turnera/aprobacion" && p.metodo === "POST") {
      if (p.clave !== CLAVE_PANEL || p.llave) return [401, { detail: "Clave incorrecta." }];
      datos.estado = "aprobada";
      return [200, datos];
    }
    return [404, { detail: "No existe." }];
  });
  return pedidos;
}

const igual = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const horariosCon = (base, llave = LLAVE_DUENO) => `${base}/reservar/agenda/horarios/?n=estetica-real${llave ? `#k=${llave}` : ""}`;

prueba("mis horarios con el link del dueño: la semana dibujada, un cambio con «vale desde», un día suelto y deshacer", async ({ contexto, base }) => {
  const datos = horariosDe({ historial: [cambioDe({ quien: "aparece", tipo: "aprobada", resumen: "Aparecé aprobó la turnera." })] });
  let vale = true;
  const pedidos = await conTurnera(contexto, datos, { antes: () => (vale ? null : [401, { detail: "Ese link de la agenda no anda." }]) });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(horariosCon(base));
  await pagina.getByRole("heading", { name: "Estética Real" }).waitFor();
  controlar(await pagina.locator('meta[name="robots"][content*="noindex"]').count(), "la página se puede indexar");
  controlar(await pagina.locator('meta[name="referrer"][content="no-referrer"]').count(), "falta no-referrer");
  // La semana, dibujada y dicha con palabras; aprobada, no hay nada que avisar.
  const tarjeta = pagina.getByRole("region", { name: "Horario de Dra. Ana Paz" });
  await tarjeta.getByText("Lunes a viernes de 9 a 13 y de 15 a 19", { exact: true }).waitFor();
  controlar(await tarjeta.locator("figure [aria-hidden] .absolute.border").count() === 10, "no dibuja las 10 franjas");
  controlar(!(await pagina.getByText("turnera es de ejemplo", { exact: false }).count()), "aprobada, y dice que es de ejemplo");
  controlar(!(await boton("Confirmar mi turnera").count()) && !(await boton("Aprobar la turnera").count()), "ofrece confirmar o aprobar");
  const volver = await pagina.getByRole("link", { name: "Volver a la agenda" }).getAttribute("href");
  controlar(volver === `/reservar/agenda/?n=estetica-real#k=${LLAVE_DUENO}`, `volver lleva a ${volver}`);
  await capturar(pagina, "40-mis-horarios.png");
  await capturarTurnera(pagina, "mis-horarios-aprobada.png");

  // Cambiar la semana: lo mal cargado se dice y no viaja.
  await boton("Cambiar horario").click();
  const editor = pagina.getByRole("group", { name: "Cambiar el horario de Dra. Ana Paz" });
  await editor.getByLabel("El lunes, hasta (1)").fill("08:00");
  await editor.getByText("El lunes una franja termina antes de empezar", { exact: false }).first().waitFor();
  await boton("Guardar el horario").click();
  await editor.getByLabel("El lunes, hasta (1)").fill("13:00");
  await editor.getByLabel("El lunes, desde (2)").fill("12:00");
  await editor.getByText("El lunes dos franjas se pisan", { exact: false }).first().waitFor();
  await editor.getByLabel("El lunes, desde (2)").fill("15:00");
  controlar(!pedidos.some((p) => p.metodo !== "GET"), "mandó una semana mal cargada");
  // Sin el viernes, con el sábado a la mañana, y desde otra fecha.
  await editor.getByRole("button", { name: "No atiende el viernes" }).click();
  await editor.getByRole("button", { name: "Agregar franja, el sábado" }).click();
  await editor.getByLabel("El sábado, hasta").fill("12:00");
  await editor.getByRole("button", { name: "Otra fecha", exact: true }).click();
  await boton("Guardar el horario").click();
  await editor.getByText("Elegí desde qué día vale", { exact: false }).waitFor();
  const desde = enDias(9);
  await editor.getByLabel("Vale desde").fill(desde);
  await editor.getByText("Lunes a jueves de 9 a 13 y de 15 a 19; sábado de 9 a 12. Vale desde el", { exact: false }).waitFor();
  await capturarTurnera(pagina, "mis-horarios-cambiar-horario.png");
  await boton("Guardar el horario").click();
  await pagina.getByText("Listo: el horario nuevo de Dra. Ana Paz vale desde el", { exact: false }).waitFor();
  const conFecha = pedidos.find((p) => p.metodo === "PUT");
  const esperado = [...LUNES_A_VIERNES.filter((t) => t.dia !== 4), { dia: 5, desde: "09:00", hasta: "12:00" }];
  controlar(conFecha.ruta === `/api/reservas/negocios/estetica-real/agenda/horarios/profesionales/${ANA.id}/semana`, `fue a ${conFecha.ruta}`);
  controlar(igual(conFecha.cuerpo, { horario: esperado, vale_desde: desde }), `mandó ${JSON.stringify(conFecha.cuerpo)}`);
  // Lo cargado para más adelante se ve, y el aviso de los turnos que quedan afuera también.
  await tarjeta.getByText("Para más adelante").waitFor();
  await tarjeta.getByText("lunes a jueves de 9 a 13 y de 15 a 19; sábado de 9 a 12", { exact: false }).waitFor();
  await pagina.getByRole("alert").filter({ hasText: "queda fuera del horario nuevo" }).waitFor();
  await tarjeta.getByText("Lunes a viernes de 9 a 13 y de 15 a 19", { exact: true }).waitFor(); // hasta esa fecha, la de ahora

  // «Desde hoy»: el cuerpo no lleva fecha.
  await boton("Cambiar horario").click();
  await editor.getByRole("button", { name: "Copiar a los demás días de semana el horario del lunes" }).click();
  await editor.getByLabel("El lunes, hasta (2)").fill("00:00");
  await boton("Guardar el horario").click();
  await pagina.getByText("Listo: cambió el horario de Dra. Ana Paz.").waitFor();
  const deHoy = pedidos.filter((p) => p.metodo === "PUT")[1];
  controlar(igual(Object.keys(deHoy.cuerpo), ["horario"]), `«desde hoy» mandó ${JSON.stringify(Object.keys(deHoy.cuerpo))}`);
  controlar(igual(deHoy.cuerpo.horario.filter((t) => t.dia === 0), [{ dia: 0, desde: "09:00", hasta: "13:00" }, { dia: 0, desde: "15:00", hasta: "24:00" }]),
    `la medianoche viajó como ${JSON.stringify(deHoy.cuerpo.horario.filter((t) => t.dia === 0))}`);
  controlar(!(await pagina.getByText("queda fuera del horario nuevo", { exact: false }).count()), "quedó el aviso del cambio anterior");

  // Un día con otro horario: se carga, se ve y se quita.
  await boton("Un día con otro horario").click();
  const suelto = pagina.getByRole("group", { name: "Un día con otro horario para Dra. Ana Paz" });
  await suelto.getByText("abrir un día que normalmente no atendés", { exact: false }).waitFor();
  const eseDia = enDias(12);
  await suelto.getByLabel("¿Qué día?").fill(eseDia);
  await suelto.getByLabel("Ese día, hasta").fill("12:30");
  await boton("Guardar ese día").click();
  await tarjeta.getByText("Días con otro horario").waitFor();
  const delDia = pedidos.filter((p) => p.metodo === "PUT")[2];
  controlar(delDia.ruta.endsWith(`/profesionales/${ANA.id}/dias/${eseDia}`) && igual(delDia.cuerpo, { horario: [{ desde: "09:00", hasta: "12:30" }] }),
    `el día suelto mandó ${delDia.ruta} ${JSON.stringify(delDia.cuerpo)}`);
  await tarjeta.getByRole("button", { name: /^Quitar el horario del / }).click();
  await pagina.getByText("vuelve al horario de siempre.", { exact: false }).first().waitFor();
  const baja = pedidos.find((p) => p.metodo === "POST");
  controlar(baja.ruta.endsWith(`/profesionales/${ANA.id}/dias/${eseDia}/baja`), `quitar fue a ${baja.ruta}`);
  controlar(!(await tarjeta.getByText("Días con otro horario").count()), "el día suelto sigue a la vista");

  // El historial dice quién, y el último cambio se deshace.
  const historial = pagina.getByRole("region", { name: "Historial" });
  controlar(await historial.locator("li").count() === 5, "el historial no trae los 5 cambios");
  controlar((await historial.locator("li").last().innerText()).includes("Aparecé ·"), "no dice que lo hizo Aparecé");
  controlar((await historial.locator("li").first().innerText()).includes("Vos ·"), "no dice que lo hizo el dueño");
  pagina.once("dialog", (d) => d.accept());
  await historial.getByRole("button", { name: "Deshacer el último cambio" }).click();
  await pagina.getByText("Listo: se deshizo el último cambio.").waitFor();
  controlar(pedidos.at(-1).ruta === "/api/reservas/negocios/estetica-real/agenda/horarios/deshacer" && pedidos.at(-1).metodo === "POST", "deshacer fue a otro lado");
  await historial.locator("li").first().getByText("Deshecho", { exact: true }).waitFor();
  controlar(await historial.locator("li").first().locator("p.line-through").count() === 1, "el deshecho no queda tachado");
  controlar(!(await boton("Deshacer el último cambio").count()), "ofrece deshacer sin nada para deshacer");

  // La llave va solo en X-Agenda: ni en la dirección, ni guardada, ni junto con una clave.
  controlar(pedidos.every((p) => p.llave === LLAVE_DUENO && p.clave === null && !(p.ruta + p.query).includes(LLAVE_DUENO)), "la llave viajó mal");
  controlar(await pagina.evaluate((k) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]).includes(k), LLAVE_DUENO), "la llave quedó guardada");
  // Si el link deja de andar, lo dice y no muestra nada más.
  vale = false;
  await boton("Cambiar horario").click();
  await boton("Guardar el horario").click();
  await pagina.getByText("Este link ya no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé.").waitFor();
  controlar(!(await pagina.getByText("Dra. Ana Paz").count()), "con el link vencido sigue mostrando los horarios");
});

prueba("mis horarios en borrador: dice que es de ejemplo, el dueño la confirma y Aparecé la aprueba con la clave", async ({ contexto, base }) => {
  const datos = horariosDe({ estado: "borrador" });
  const pedidos = await conTurnera(contexto, datos);
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(horariosCon(base));
  await pagina.getByText("Esta turnera es de ejemplo. Revisá los horarios y tocá “Confirmar mi turnera”. Hasta que Aparecé la apruebe no se ofrece ningún turno.").waitFor();
  controlar(!(await boton("Aprobar la turnera").count()), "con el link del dueño ofrece aprobar");
  await capturarTurnera(pagina, "mis-horarios-borrador.png", { entera: false });
  await boton("Confirmar mi turnera").click();
  await pagina.getByText("Lista para revisar. Aparecé la aprueba y ahí se empiezan a ofrecer turnos.").waitFor();
  controlar(pedidos.at(-1).ruta === "/api/reservas/negocios/estetica-real/agenda/horarios/confirmacion" && pedidos.at(-1).llave === LLAVE_DUENO, "confirmar fue a otro lado");
  controlar(!(await boton("Confirmar mi turnera").count()), "ya confirmada, ofrece confirmar de nuevo");
  controlar(!(await pagina.getByText("turnera es de ejemplo", { exact: false }).count()), "sigue diciendo que es de ejemplo");

  // Sin el link y sin la clave: pide entrar. Con la clave del panel, se puede aprobar.
  const panel = await contexto.newPage();
  const antes = pedidos.length;
  await panel.goto(horariosCon(base, ""));
  await panel.getByText("abrí el link privado que te pasó Aparecé", { exact: false }).waitFor();
  controlar(pedidos.length === antes, "pidió los horarios sin llave ni clave");
  await panel.getByLabel("Clave del panel").fill("mala");
  await panel.getByRole("button", { name: "Entrar" }).click();
  await panel.getByText("La clave no es correcta.").waitFor();
  await panel.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await panel.getByRole("button", { name: "Entrar" }).click();
  await panel.getByText("Lista para revisar. Aparecé la aprueba", { exact: false }).waitFor();
  await panel.getByRole("button", { name: "Aprobar la turnera", exact: true }).click();
  await panel.getByText("Listo: la turnera quedó aprobada. Ya se ofrecen sus horarios.").waitFor();
  const aprobar = pedidos.at(-1);
  controlar(aprobar.ruta === "/api/reservas/admin/negocios/estetica-real/turnera/aprobacion" && aprobar.clave === CLAVE_PANEL && aprobar.llave === null,
    `aprobar mandó ${JSON.stringify(aprobar)}`);
  controlar(!(await panel.getByRole("button", { name: "Aprobar la turnera" }).count()), "aprobada, ofrece aprobar");
  controlar(!(await panel.getByText("Lista para revisar", { exact: false }).count()), "aprobada, dice que falta revisar");
  controlar(pedidos.slice(antes).every((p) => p.llave === null && !(p.ruta + p.query).includes(CLAVE_PANEL)), "la clave viajó mal");
  controlar(await panel.evaluate((c) => sessionStorage.getItem("aparece-agenda-clave") === c && !JSON.stringify({ ...localStorage }).includes(c), CLAVE_PANEL),
    "la clave no quedó solo en la pestaña");
});

prueba("pasame tu horario: arma un borrador dibujado, muestra las preguntas y no publica nada hasta «Confirmar»", async ({ contexto, base }) => {
  const datos = horariosDe({ profesionales: [ANA, BRUNO] });
  const MARTES_Y_JUEVES = [1, 3].map((dia) => ({ dia, desde: "14:00", hasta: "18:00" }));
  const MANANAS = [0, 1, 2, 3, 4].map((dia) => ({ dia, desde: "08:00", hasta: "12:00" }));
  const TEXTO = "Lunes a viernes de 8 a 12, cada 20. La Dra. Paz solo martes y jueves de 14 a 18. <img src=x onerror=alert(1)> traer DNI";
  let fallaBruno = true;
  const pedidos = await conTurnera(contexto, datos, { antes: (p) => {
    if (p.ruta.endsWith("/agenda/horarios/borrador")) {
      return [200, p.cuerpo.turnera
        ? { grilla_minutos: null, profesionales: [{ nombre: null, horario: p.cuerpo.turnera.profesionales[0].horario }], preguntas: [], sin_entender: [] }
        : { grilla_minutos: 20, profesionales: [{ nombre: "Paz", horario: MARTES_Y_JUEVES }, { nombre: "Dr. Zeta", horario: [] }, { nombre: null, horario: MANANAS }],
            preguntas: ["¿Los sábados atendés?"], sin_entender: ["<img src=x onerror=alert(1)> traer DNI"] }];
    }
    if (p.metodo === "PUT" && p.ruta.includes(BRUNO.id) && fallaBruno) return [422, { detail: "Ese horario no se puede guardar." }];
    return null;
  } });
  const pagina = await contexto.newPage();
  let dialogos = 0;
  pagina.on("dialog", (d) => { dialogos += 1; void d.dismiss(); });
  await pagina.goto(horariosCon(base));
  const seccion = pagina.getByRole("region", { name: "Pasame tu horario" });
  await seccion.waitFor();
  const armar = seccion.getByRole("button", { name: "Armar borrador", exact: true });
  controlar(await armar.isDisabled(), "deja armar un borrador sin texto");
  controlar(await seccion.getByLabel("Tu horario, en palabras").getAttribute("maxlength") === "2000", "el texto no tiene tope");
  await seccion.getByLabel("Tu horario, en palabras").fill(TEXTO);
  await armar.click();
  const borrador = seccion.getByRole("group", { name: "Borrador del horario" });
  await borrador.getByText("Borrador: todavía no cambió nada").waitFor();
  const pedido = pedidos.find((p) => p.metodo === "POST");
  controlar(pedido.ruta === "/api/reservas/negocios/estetica-real/agenda/horarios/borrador" && igual(pedido.cuerpo, { texto: TEXTO }), `el texto viajó como ${JSON.stringify(pedido.cuerpo)}`);
  // Lo que falta saber y lo que no se usó, a la vista; lo que vuelve es texto, no HTML.
  await borrador.getByText("Antes de confirmar, falta saber:").waitFor();
  await borrador.getByText("¿Los sábados atendés?").waitFor();
  await borrador.getByText("Esto no lo usé:").waitFor();
  await borrador.getByText("<img src=x onerror=alert(1)> traer DNI").waitFor();
  controlar(!(await pagina.locator('img[src="x"]').count()) && !dialogos, "lo que volvió de la API se metió como HTML");
  await borrador.getByText("turnos cada 20 minutos y hoy empiezan cada 30", { exact: false }).waitFor();
  // Cada profesional del borrador, dibujado, y a quién va.
  controlar(await borrador.locator("figure").count() === 2 && await borrador.getByText("No atiende ningún día.").count() === 1, "no dibuja los tres horarios");
  await borrador.getByText("Martes y jueves de 14 a 18", { exact: true }).waitFor();
  const paraQuien = borrador.getByLabel("¿A quién va?");
  controlar(await paraQuien.nth(0).inputValue() === ANA.id, "no emparejó «Paz» con la Dra. Ana Paz");
  controlar(await paraQuien.nth(1).inputValue() === "", "le asignó a alguien un profesional que no existe");
  controlar((await paraQuien.nth(1).locator("option").allInnerTexts()).join("|") === "No aplicar|Dra. Ana Paz|Lic. Bruno Ríos", "el selector no ofrece «No aplicar» y los profesionales");
  await borrador.getByText("Va a: Lic. Bruno Ríos.").waitFor();
  await borrador.getByText("Dra. Ana Paz: martes y jueves de 14 a 18").waitFor();
  await borrador.getByText("Lic. Bruno Ríos: lunes a viernes de 8 a 12").waitFor();
  await capturarTurnera(pagina, "pasame-tu-horario-borrador.png");
  // Hasta acá no se publicó nada.
  controlar(!pedidos.some((p) => p.metodo === "PUT"), "publicó antes de confirmar");
  controlar(igual(datos.profesionales[0].horario, LUNES_A_VIERNES), "cambió el horario sin confirmar");
  // «Confirmar»: un PUT por profesional, uno tras otro; si uno falla, dice cuál quedó y cuál no.
  await borrador.getByRole("button", { name: "Confirmar", exact: true }).click();
  await seccion.getByText("Ya quedó guardado el horario de Dra. Ana Paz. El de Lic. Bruno Ríos no se pudo guardar: Ese horario no se puede guardar.").waitFor();
  let puts = pedidos.filter((p) => p.metodo === "PUT");
  controlar(puts.length === 2 && puts[0].ruta.endsWith(`/profesionales/${ANA.id}/semana`) && igual(puts[0].cuerpo, { horario: MARTES_Y_JUEVES })
    && puts[1].ruta.endsWith(`/profesionales/${BRUNO.id}/semana`) && igual(puts[1].cuerpo, { horario: MANANAS }), `mandó ${JSON.stringify(puts.map((p) => [p.ruta, p.cuerpo]))}`);
  // Al reintentar, el que ya quedó guardado no se guarda dos veces.
  fallaBruno = false;
  await borrador.getByRole("button", { name: "Confirmar", exact: true }).click();
  await seccion.getByText("Listo: quedó guardado el horario de Dra. Ana Paz, Lic. Bruno Ríos.").waitFor();
  puts = pedidos.filter((p) => p.metodo === "PUT");
  controlar(puts.length === 3 && puts[2].ruta.endsWith(`/profesionales/${BRUNO.id}/semana`), "el reintento guardó de nuevo lo que ya estaba");
  controlar(!(await borrador.count()), "el borrador sigue a la vista después de confirmar");
  await pagina.getByRole("region", { name: "Horario de Dra. Ana Paz" }).getByText("Martes y jueves de 14 a 18", { exact: true }).waitFor();

  // «Pegar turnera»: lo que no es JSON no se manda; lo que sí, viaja como {turnera}.
  const antes = pedidos.length;
  await seccion.getByText("Pegar turnera", { exact: true }).click();
  await seccion.getByLabel("Turnera con formato fijo").fill("lunes a viernes de 9 a 18");
  await seccion.getByRole("button", { name: "Armar borrador con la turnera" }).click();
  await seccion.getByText("Eso no es una turnera con el formato fijo", { exact: false }).waitFor();
  await seccion.getByLabel("Turnera con formato fijo").fill("[1, 2]");
  await seccion.getByRole("button", { name: "Armar borrador con la turnera" }).click();
  await pagina.waitForTimeout(300);
  controlar(pedidos.length === antes, "mandó algo que no era una turnera");
  const pegada = { profesionales: [{ nombre: null, horario: [{ dia: 5, desde: "10:00", hasta: "14:00" }] }] };
  await seccion.getByLabel("Turnera con formato fijo").fill(JSON.stringify(pegada, null, 2));
  await seccion.getByRole("button", { name: "Armar borrador con la turnera" }).click();
  await borrador.getByText("Sábado de 10 a 14", { exact: true }).waitFor();
  controlar(igual(pedidos.at(-1).cuerpo, { turnera: pegada }), `la turnera pegada viajó como ${JSON.stringify(pedidos.at(-1).cuerpo)}`);
  await borrador.getByText("Va a: Dra. Ana Paz, Lic. Bruno Ríos.").waitFor();
  await borrador.getByRole("button", { name: "Descartar el borrador" }).click();
  controlar(pedidos.filter((p) => p.metodo === "PUT").length === 3, "descartar el borrador publicó algo");
});

prueba("turnos que ya tenías dados: frenado por claves equivocadas, lo dice en el momento y no espera como con muchos pedidos", async ({ contexto, base }) => {
  const pedidos = await conTurnera(contexto, horariosDe({ profesionales: [ANA] }), {
    antes: (p) => (p.ruta.endsWith("/agenda/bloqueos/varios") ? frenar() : null) });
  const pagina = await contexto.newPage();
  await pagina.goto(horariosCon(base));
  const seccion = pagina.getByRole("region", { name: "Turnos que ya tenías dados" });
  await seccion.getByRole("button", { name: "Con un archivo CSV" }).click();
  await seccion.getByLabel("Archivo CSV").setInputFiles({ name: "t.csv", mimeType: "text/csv", buffer: Buffer.from(`Fecha;Hora;Duración;Profesional\r\n${enDias(10)};09:30;30;Dra. Ana Paz`) });
  await seccion.getByRole("group", { name: "Vista previa del archivo" }).getByRole("button", { name: "Cargar", exact: true }).click();
  await seccion.getByText(FRENADO).waitFor({ timeout: 5000 });
  controlar(pedidos.filter((p) => p.metodo === "POST").length === 1, "insistió con la conexión frenada");
});

prueba("turnos que ya tenías dados: del CSV salen solo fecha, hora, duración y profesional; el nombre y el teléfono no viajan", async ({ contexto, base }) => {
  const datos = horariosDe({ profesionales: [ANA, BRUNO] });
  const [d1, d2] = [enDias(10), enDias(11)];
  const argentina = (d) => d.split("-").reverse().join("/");
  const SECRETOS = ["Juana Secreta", "2215550101", "caries", "Pedro Oculto", "2215550102", "blanqueamiento", "Marta Tapada", "2215550103", "Luis Velado", "2215550104", "ortodoncia"];
  const CSV = [
    "Fecha;Hora;Duración;Profesional;Paciente;Teléfono;Motivo",
    `${d1};09:30;30;Dra. Ana Paz;Juana Secreta;2215550101;caries`,
    `${argentina(d2)};10:00;45 min;bruno;Pedro Oculto;2215550102;blanqueamiento`,
    `${argentina(d2)};25:00;30;Bruno;Marta Tapada;2215550103;caries`,
    `${d2};11:00;30;Carla;Luis Velado;2215550104;ortodoncia`,
  ].join("\r\n");
  const pedidos = await conTurnera(contexto, datos, { antes: (p) => {
    if (!p.ruta.endsWith("/agenda/bloqueos/varios")) return null;
    const filas = p.cuerpo.turnos.map((t, i) => (t.hora === "10:00" && t.recurso_id === BRUNO.id
      ? { fila: i + 1, ok: false, ya_estaba: false, motivo: "Ese horario ya está ocupado." }
      : { fila: i + 1, ok: true, ya_estaba: t.hora === "08:00", motivo: null }));
    return [200, { cargados: filas.filter((f) => f.ok && !f.ya_estaba).length, ya_estaban: filas.filter((f) => f.ya_estaba).length,
      con_problemas: filas.filter((f) => !f.ok).length, filas }];
  } });
  const pagina = await contexto.newPage();
  await pagina.goto(horariosCon(base));
  const seccion = pagina.getByRole("region", { name: "Turnos que ya tenías dados" });
  await seccion.waitFor();
  await seccion.getByRole("button", { name: "Con un archivo CSV" }).click();
  await seccion.getByLabel("Archivo CSV").setInputFiles({ name: "turnos.csv", mimeType: "text/csv", buffer: Buffer.from(CSV, "utf8") });
  const previa = seccion.getByRole("group", { name: "Vista previa del archivo" });
  await previa.getByText("2 turnos para cargar. Del archivo se usan solo la fecha, la hora, la duración y el profesional: lo demás no sale de tu celular.").waitFor();
  await previa.getByText("2 filas no se pudieron leer y no se cargan:").waitFor();
  controlar(await previa.getByText(/^Fila 4: /).count() === 1 && await previa.getByText(/^Fila 5: /).count() === 1, "no dice qué filas no se leyeron");
  await previa.getByText("30 minutos · Dra. Ana Paz").waitFor();
  await previa.getByText("45 minutos · Lic. Bruno Ríos").waitFor();
  // Lo demás del archivo no está en la pantalla ni viajó: todavía no se pidió nada.
  const todo = await pagina.evaluate(() => document.documentElement.outerHTML);
  controlar(SECRETOS.every((s) => !todo.includes(s)), "la pantalla muestra datos del archivo que no usa");
  controlar(pedidos.every((p) => p.metodo === "GET"), "subió algo antes de tocar «Cargar»");
  await capturarTurnera(pagina, "turnos-ya-dados-csv.png");
  await previa.getByRole("button", { name: "Cargar", exact: true }).click();
  await seccion.getByText("Cargados: 1 · Ya estaban: 0 · Con problemas: 1").waitFor();
  await seccion.getByText("Fila 3 del archivo: Ese horario ya está ocupado.").waitFor();
  const subida = pedidos.find((p) => p.metodo === "POST");
  controlar(subida.ruta === "/api/reservas/negocios/estetica-real/agenda/bloqueos/varios", `subió a ${subida.ruta}`);
  controlar(igual(subida.cuerpo, { turnos: [
    { dia: d1, hora: "09:30", duracion_minutos: 30, recurso_id: ANA.id },
    { dia: d2, hora: "10:00", duracion_minutos: 45, recurso_id: BRUNO.id },
  ] }), `subió ${JSON.stringify(subida.cuerpo)}`);

  // Un archivo largo va de a 100, y cada turno lleva solo esos cuatro datos.
  const largo = ["fecha,hora,duracion,profesional,nombre,celular"];
  for (let i = 0; i < 230; i++) {
    const minutos = 8 * 60 + (i % 100) * 5;
    largo.push(`${enDias(20 + Math.floor(i / 100))},${String(Math.floor(minutos / 60)).padStart(2, "0")}:${String(minutos % 60).padStart(2, "0")},30,Ana,Persona ${i} Reservada,22166${String(i).padStart(5, "0")}`);
  }
  await seccion.getByLabel("Archivo CSV").setInputFiles({ name: "largo.csv", mimeType: "text/csv", buffer: Buffer.from(largo.join("\n"), "utf8") });
  await previa.getByText("230 turnos para cargar.", { exact: false }).waitFor();
  await previa.getByText("Y 224 más.").waitFor();
  await previa.getByRole("button", { name: "Cargar", exact: true }).click();
  await seccion.getByText("Cargados: 227 · Ya estaban: 3 · Con problemas: 0").waitFor();
  const tandas = pedidos.filter((p) => p.metodo === "POST").slice(1);
  controlar(igual(tandas.map((p) => p.cuerpo.turnos.length), [100, 100, 30]), `las tandas fueron de ${tandas.map((p) => p.cuerpo.turnos.length)}`);

  // A mano: las mismas cuatro cosas, y ningún campo para escribir de quién es el turno.
  await seccion.getByRole("button", { name: "A mano" }).click();
  controlar(!(await seccion.locator('input[type="text"], input:not([type]), textarea').count()), "hay un campo de texto libre en un turno");
  const uno = seccion.getByRole("group", { name: "Turno 1" });
  await uno.getByLabel("Fecha").fill(d1);
  await uno.getByLabel("Hora").fill("16:00");
  await uno.getByLabel("Duración").selectOption("60");
  await seccion.getByRole("button", { name: "Cargar", exact: true }).click();
  await seccion.getByText("En el turno 1, elegí con quién es.").waitFor();
  await uno.getByLabel("Profesional").selectOption(BRUNO.id);
  await seccion.getByRole("button", { name: "Agregar otro" }).click();
  const dos = seccion.getByRole("group", { name: "Turno 2" });
  controlar(await dos.getByLabel("Fecha").inputValue() === d1 && await dos.getByLabel("Profesional").inputValue() === BRUNO.id, "el turno que sigue no arranca con el día y el profesional del anterior");
  await dos.getByLabel("Hora").fill("17:00");
  await seccion.getByRole("button", { name: "Cargar", exact: true }).click();
  await seccion.getByText("Cargados: 2 · Ya estaban: 0 · Con problemas: 0").waitFor();
  controlar(igual(pedidos.at(-1).cuerpo, { turnos: [
    { dia: d1, hora: "16:00", duracion_minutos: 60, recurso_id: BRUNO.id },
    { dia: d1, hora: "17:00", duracion_minutos: 30, recurso_id: BRUNO.id },
  ] }), `a mano subió ${JSON.stringify(pedidos.at(-1).cuerpo)}`);

  // Ningún pedido, de ninguna tanda, lleva otra cosa que día, hora, duración y profesional.
  const subidas = pedidos.filter((p) => p.metodo === "POST");
  controlar(subidas.length === 5 && subidas.every((p) => igual(Object.keys(p.cuerpo), ["turnos"])
    && p.cuerpo.turnos.every((t) => igual(Object.keys(t), ["dia", "hora", "duracion_minutos", "recurso_id"]))), "un turno viajó con otros datos");
  const viajado = JSON.stringify(pedidos);
  controlar([...SECRETOS, "Reservada", "22166", "Persona"].every((s) => !viajado.includes(s)), "un dato de una persona salió del celular");
  controlar(await pagina.evaluate((secretos) => {
    const todo = document.documentElement.outerHTML + JSON.stringify([{ ...localStorage }, { ...sessionStorage }]);
    return secretos.every((s) => !todo.includes(s));
  }, [...SECRETOS, "Reservada", "22166"]), "un dato de una persona quedó en la pantalla o guardado");
});

const BASE_ODONTOLOGIA = {
  rubro: "odontologia", de_ejemplo: true, grilla_minutos: 30,
  horario: [0, 1, 2, 3, 4].flatMap((dia) => [{ dia, desde: "09:00", hasta: "13:00" }, { dia, desde: "14:00", hasta: "18:00" }]),
  servicios: [{ nombre: "Consulta", duracion_minutos: 30, precio: null, sena: 0 }, { nombre: "Limpieza dental", duracion_minutos: 45, precio: null, sena: 0 }],
  aviso: "Turnera de ejemplo de odontología: los horarios, los servicios y las duraciones son un punto de partida. Revisalos con el dueño.",
};

prueba("alta con la turnera de ejemplo del rubro: no pisa lo escrito, manda turnera_de_ejemplo y los precios vacíos, y se aprueba desde la ficha", async ({ contexto, base }) => {
  const DIEZ_A_DIECISEIS = [0, 1, 2, 3, 4].map((dia) => ({ dia, desde: "10:00", hasta: "16:00" }));
  let guardado = null;
  const pedidos = await conAgenda(contexto, async (p) => {
    const ruta = p.ruta.replace("/api/reservas/admin", "");
    if (ruta === "/turnera/bases") return [200, { turneras: [BASE_ODONTOLOGIA] }];
    if (ruta === "/turnera/borrador") return [200, { grilla_minutos: 20, profesionales: [{ nombre: null, horario: DIEZ_A_DIECISEIS }], preguntas: ["¿Atendés los sábados?"], sin_entender: [] }];
    if (ruta.endsWith("/id-de-negocio")) return [200, { negocio_id: "consultorio-sonrisa" }];
    if (ruta.endsWith("/agenda/link")) return [200, { link: `/reservar/agenda/?n=consultorio-sonrisa#k=${"a".repeat(43)}` }];
    if (ruta.endsWith("/mercadopago/conexion")) return [409, { detail: "Todavía no." }];
    if (ruta.endsWith("/turnera/aprobacion")) return [200, { negocio_id: "consultorio-sonrisa", estado: "aprobada" }];
    if (p.metodo === "POST" && ruta === "/negocios") {
      guardado = { negocio_id: p.cuerpo.id, ...p.cuerpo, activo: true, mp_conectado: false, tiene_link: false,
        servicios: p.cuerpo.servicios.map((s, i) => ({ ...s, id: `s${i}` })), profesionales: p.cuerpo.profesionales.map((x) => ({ ...x, id: "p1" })),
        cierres: [], avisos: [], turnera_estado: p.cuerpo.turnera_de_ejemplo ? "borrador" : "aprobada", grilla_minutos: p.cuerpo.grilla_minutos ?? 30 };
      return [201, guardado];
    }
    if (ruta === "/negocios") return [200, { negocios: guardado ? [guardado] : [] }];
    return [200, guardado];
  });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(`${base}/admin/reservas/alta/`);
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await boton("Entrar").click();
  controlar(await pagina.getByRole("link", { name: "Cambios de los negocios" }).getAttribute("href") === "/admin/reservas/turnera/", "falta el link a los cambios de los negocios");
  await boton("Dar de alta un negocio").click();
  await pagina.getByLabel("Nombre", { exact: true }).fill("Consultorio Sonrisa");
  await pagina.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value === "consultorio-sonrisa"));
  await pagina.getByLabel("Zona").fill("La Plata");
  await pagina.getByLabel("Mail del dueño").fill("duenio@example.com");
  // Un rubro sin turnera de ejemplo no ofrece nada; odontología, sí.
  await pagina.getByLabel("Rubro").selectOption("gastronomia");
  await pagina.waitForTimeout(400);
  controlar(!(await pagina.getByRole("button", { name: /Cargar la turnera de ejemplo/ }).count()), "ofrece una turnera de ejemplo que no hay");
  await pagina.getByLabel("Rubro").selectOption("odontologia");
  await boton("Cargar la turnera de ejemplo de Odontología").waitFor();
  // Con algo ya escrito, no se ofrece: no pisa nada.
  await boton("Seguir").click();
  await pagina.getByRole("group", { name: "Servicio 1" }).getByLabel("Nombre").fill("Ortodoncia");
  await boton("Volver").click();
  await pagina.getByLabel("Rubro").waitFor();
  controlar(!(await pagina.getByRole("button", { name: /Cargar la turnera de ejemplo/ }).count()), "ofrece la de ejemplo con un servicio ya escrito");
  await boton("Seguir").click();
  await pagina.getByRole("group", { name: "Servicio 1" }).getByLabel("Nombre").fill("");
  await boton("Volver").click();
  await boton("Cargar la turnera de ejemplo de Odontología").click();
  await pagina.getByText(BASE_ODONTOLOGIA.aviso).waitFor();
  controlar(!(await pagina.getByRole("button", { name: /Cargar la turnera de ejemplo/ }).count()), "ya cargada, la ofrece de nuevo");
  await boton("Seguir").click();
  // Los servicios vienen con nombre y duración, sin precio ni seña.
  await pagina.getByText(BASE_ODONTOLOGIA.aviso).waitFor();
  const dos = pagina.getByRole("group", { name: "Servicio 2" });
  controlar(await dos.getByLabel("Nombre").inputValue() === "Limpieza dental" && await dos.getByLabel("Precio", { exact: false }).first().inputValue() === ""
    && await dos.getByLabel("Seña", { exact: true }).inputValue() === "", "los servicios de ejemplo no vienen sin precio ni seña");
  await boton("Seguir").click();
  // El horario de ejemplo está cargado y la casilla nace tildada.
  const casilla = pagina.getByLabel("Es una turnera de ejemplo: no ofrecer turnos hasta que el dueño la confirme y yo la apruebe");
  controlar(await casilla.isChecked(), "con la turnera de ejemplo, la casilla no nace tildada");
  controlar(await pagina.getByLabel("Lunes, hasta (2)").inputValue() === "18:00", "el horario de ejemplo no se cargó");
  // «Pasame tu horario» en el alta: pide el borrador al panel y no guarda nada.
  const pasame = pagina.getByRole("region", { name: "Pasame tu horario" });
  await pasame.getByLabel("Tu horario, en palabras").fill("de lunes a viernes de 10 a 16, cada 20");
  await pasame.getByRole("button", { name: "Armar borrador", exact: true }).click();
  await pasame.getByText("¿Atendés los sábados?").waitFor();
  await pasame.getByText("Lunes a viernes de 10 a 16", { exact: true }).waitFor();
  await capturar(pagina, "41-alta-turnera-de-ejemplo.png");
  const borrador = pedidos.find((p) => p.ruta.endsWith("/turnera/borrador"));
  controlar(borrador.ruta === "/api/reservas/admin/turnera/borrador" && igual(borrador.cuerpo, { texto: "de lunes a viernes de 10 a 16, cada 20" }), `el borrador pidió ${JSON.stringify(borrador)}`);
  controlar(await pagina.getByLabel("Lunes, hasta (2)").inputValue() === "18:00", "el borrador cambió el horario antes de «Usar este horario»");
  await pasame.getByRole("button", { name: "Usar este horario", exact: true }).click();
  await pasame.getByText("Listo: el horario quedó cargado acá arriba.", { exact: false }).waitFor();
  controlar(await pagina.getByLabel("Lunes, hasta").inputValue() === "16:00", "«Usar este horario» no cargó el horario");
  controlar(await pagina.getByLabel("Cada cuánto empieza un turno").inputValue() === "20", "no tomó «cada 20» del borrador");
  controlar(!pedidos.some((p) => p.metodo !== "GET" && p.ruta.endsWith("/negocios")), "guardó el negocio sin tocar «Dar de alta»");
  await boton("Dar de alta").click();
  await pagina.getByText("Todavía no ofrece turnos: falta aprobar su turnera.", { exact: false }).waitFor();
  const alta = pedidos.find((p) => p.metodo === "POST" && p.ruta.endsWith("/negocios")).cuerpo;
  controlar(alta.turnera_de_ejemplo === true && alta.grilla_minutos === 20, `mandó turnera_de_ejemplo=${alta.turnera_de_ejemplo} y grilla_minutos=${alta.grilla_minutos}`);
  controlar(igual(alta.servicios.map((s) => [s.nombre, s.duracion_minutos, s.precio, s.sena]), [["Consulta", 30, null, 0], ["Limpieza dental", 45, null, 0]]),
    `los servicios viajaron como ${JSON.stringify(alta.servicios)}`);
  controlar(igual(alta.profesionales[0].horario, DIEZ_A_DIECISEIS), `el horario viajó como ${JSON.stringify(alta.profesionales[0].horario)}`);
  // En la ficha: en qué está la turnera, el link a «Mis horarios» y el botón para aprobarla.
  await pagina.getByText("De ejemplo", { exact: true }).waitFor();
  const link = await pagina.getByRole("link", { name: "Mis horarios (ver y cambiar)" }).getAttribute("href");
  controlar(link === "/reservar/agenda/horarios/?n=consultorio-sonrisa", `el link a Mis horarios es ${link}`);
  pagina.once("dialog", (d) => d.accept());
  await boton("Aprobar la turnera").click();
  await pagina.getByText("Aprobada", { exact: true }).waitFor();
  const aprobar = pedidos.at(-1);
  controlar(aprobar.metodo === "POST" && aprobar.ruta === "/api/reservas/admin/negocios/consultorio-sonrisa/turnera/aprobacion", `aprobar fue a ${aprobar.ruta}`);
  controlar(!(await boton("Aprobar la turnera").count()), "aprobada, ofrece aprobar de nuevo");
  controlar(pedidos.every((p) => p.ruta.startsWith("/api/reservas/admin/") && p.clave === CLAVE_PANEL && p.llave === null), "la clave fue a otro lado");
});

prueba("alta sin turnera de ejemplo: no manda turnera_de_ejemplo ni grilla_minutos, y anda aunque la API no tenga las bases", async ({ contexto, base }) => {
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/turnera/bases")) return [404, { detail: "Not Found" }];
    if (p.ruta.endsWith("/id-de-negocio")) return [200, { negocio_id: "pelu-centro" }];
    if (p.ruta.endsWith("/agenda/link")) return [200, { link: `/reservar/agenda/?n=pelu-centro#k=${"a".repeat(43)}` }];
    if (p.ruta.endsWith("/mercadopago/conexion")) return [409, { detail: "Todavía no." }];
    if (p.metodo === "POST" && p.ruta.endsWith("/negocios")) {
      // Una API de antes: la ficha no dice nada de la turnera.
      return [201, { negocio_id: p.cuerpo.id, ...p.cuerpo, activo: true, mp_conectado: false, tiene_link: false,
        servicios: p.cuerpo.servicios.map((s) => ({ ...s, id: "s1" })), profesionales: p.cuerpo.profesionales.map((x) => ({ ...x, id: "p1" })), cierres: [], avisos: [] }];
    }
    return [200, { negocios: [] }];
  });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(`${base}/admin/reservas/alta/`);
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await boton("Entrar").click();
  await boton("Dar de alta un negocio").click();
  await pagina.getByLabel("Nombre", { exact: true }).fill("Pelu Centro");
  await pagina.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value === "pelu-centro"));
  await pagina.getByLabel("Rubro").selectOption("peluqueria");
  await pagina.getByLabel("Zona").fill("La Plata");
  await pagina.getByLabel("Mail del dueño").fill("duenio@example.com");
  await pagina.waitForTimeout(400);
  controlar(!(await pagina.getByRole("button", { name: /Cargar la turnera de ejemplo/ }).count()), "ofrece una turnera de ejemplo que la API no tiene");
  await boton("Seguir").click();
  await pagina.getByRole("group", { name: "Servicio 1" }).getByLabel("Nombre").fill("Corte");
  await boton("Seguir").click();
  await boton("Arrancar con lunes a viernes, 9 a 13 y 15 a 19").click();
  const casilla = pagina.getByLabel("Es una turnera de ejemplo: no ofrecer turnos hasta que el dueño la confirme y yo la apruebe");
  controlar(!(await casilla.isChecked()), "sin turnera de ejemplo, la casilla nace tildada");
  await boton("Dar de alta").click();
  await pagina.getByRole("heading", { name: "Su turnera" }).waitFor();
  const alta = pedidos.find((p) => p.metodo === "POST" && p.ruta.endsWith("/negocios")).cuerpo;
  controlar(!("turnera_de_ejemplo" in alta) && !("grilla_minutos" in alta), `mandó ${JSON.stringify(Object.keys(alta))}`);
  await pagina.getByText("Aprobada", { exact: true }).waitFor();
  controlar(!(await boton("Aprobar la turnera").count()), "ofrece aprobar una turnera que no hace falta aprobar");
});

prueba("cambios de los negocios: lo raro va arriba, se aprueba una turnera, se deshace un cambio y de ahí se entra a sus horarios", async ({ contexto, base }) => {
  const datos = horariosDe({ estado: "para_revisar" });
  const cambios = [
    cambioDe({ id: "c-raro", negocio_id: "estetica-real", negocio: "Estética Real", resumen: "Dra. Ana Paz: no atiende ningún día.",
      raros: ["Quedó sin atender ningún día", "Hay 3 turnos fuera del horario nuevo"], se_puede_deshacer: true }),
    cambioDe({ id: "c-comun", negocio_id: "pelu-centro", negocio: "Pelu Centro", resumen: "Pelu Centro: el sábado 9 de enero, de 9 a 12.", tipo: "dia_suelto", se_puede_deshacer: false }),
    cambioDe({ id: "c-viejo", negocio_id: "pelu-centro", negocio: "Pelu Centro", quien: "aparece", resumen: "Pelu Centro: horario nuevo.", raros: ["Cambió más de la mitad del horario"], deshecho: true, se_puede_deshacer: false }),
  ];
  let paraRevisar = [{ negocio_id: "estetica-real", negocio: "Estética Real", estado: "para_revisar" }, { negocio_id: "pelu-centro", negocio: "Pelu Centro", estado: "borrador" }];
  const pedidos = await conTurnera(contexto, datos, { antes: (p) => {
    if (p.clave !== CLAVE_PANEL) return [401, { detail: "Clave incorrecta." }];
    if (p.ruta === "/api/reservas/admin/turnera/cambios") return [200, { para_revisar: paraRevisar, cambios }];
    if (p.ruta === "/api/reservas/admin/negocios/estetica-real/turnera/aprobacion") {
      paraRevisar = paraRevisar.filter((n) => n.negocio_id !== "estetica-real");
      datos.estado = "aprobada";
      return [200, datos];
    }
    if (p.ruta === "/api/reservas/admin/negocios/estetica-real/turnera/deshacer") {
      cambios[0].deshecho = true;
      cambios[0].se_puede_deshacer = false;
      return [200, datos];
    }
    return null;
  } });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/admin/reservas/turnera/`);
  controlar(await pagina.locator('meta[name="robots"][content*="noindex"]').count(), "la página se puede indexar");
  controlar(!pedidos.length, "pidió algo sin la clave");
  await pagina.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await pagina.getByRole("button", { name: "Entrar" }).click();
  const paraAprobar = pagina.getByRole("region", { name: "Para aprobar" });
  const lista = pagina.getByRole("region", { name: "Cambios", exact: true });
  await paraAprobar.getByRole("heading", { name: "Estética Real" }).waitFor();
  // «Para aprobar» va arriba de los cambios, con el link a los horarios de cada negocio.
  controlar((await paraAprobar.boundingBox()).y < (await lista.boundingBox()).y, "«Para aprobar» no está arriba");
  await paraAprobar.getByText("Lista para revisar", { exact: true }).waitFor();
  await paraAprobar.getByText("De ejemplo: el dueño todavía no la confirmó").waitFor();
  controlar(await paraAprobar.getByRole("link", { name: "Ver los horarios de Estética Real" }).getAttribute("href") === "/reservar/agenda/horarios/?n=estetica-real",
    "el link a sus horarios no es el de Mis horarios");
  // Los cambios, como los manda la API: el raro primero, y marcado.
  const filas = lista.locator("ol > li");
  controlar(await filas.count() === 3, "no lista los 3 cambios");
  const primero = await filas.nth(0).innerText();
  controlar(primero.includes("Quedó sin atender ningún día") && primero.includes("Hay 3 turnos fuera del horario nuevo") && primero.includes("Estética Real")
    && primero.includes("El dueño ·"), `el primero es: ${primero}`);
  controlar(primero.indexOf("Quedó sin atender") < primero.indexOf("Dra. Ana Paz: no atiende"), "lo raro no está arriba del resumen");
  controlar((await filas.nth(2).innerText()).includes("Aparecé ·") && await filas.nth(2).locator("p.line-through").count() === 1, "el deshecho no figura tachado y de Aparecé");
  controlar(await lista.getByRole("button", { name: /^Deshacer/ }).count() === 1, "ofrece deshacer lo que no se puede");
  await capturarTurnera(pagina, "cambios-de-los-negocios.png");

  // Aprobar: pregunta y va a la ruta del panel.
  pagina.once("dialog", (d) => d.accept());
  await paraAprobar.getByRole("button", { name: "Aprobar la turnera de Estética Real" }).click();
  await pagina.getByText("Listo: la turnera de Estética Real quedó aprobada. Ya se ofrecen sus horarios.").waitFor();
  const aprobar = pedidos.find((p) => p.metodo === "POST");
  controlar(aprobar.ruta === "/api/reservas/admin/negocios/estetica-real/turnera/aprobacion", `aprobar fue a ${aprobar.ruta}`);
  // La lista se vuelve a pedir después del aviso: se espera a que la aprobada salga, en vez de mirar en el instante.
  await paraAprobar.getByRole("heading", { name: "Estética Real" }).waitFor({ state: "detached", timeout: 10000 })
    .catch(() => controlar(false, "la aprobada sigue en «Para aprobar»"));

  // Deshacer: pregunta; si se dice que no, no manda nada.
  pagina.once("dialog", (d) => d.dismiss());
  await lista.getByRole("button", { name: "Deshacer el cambio de Estética Real" }).click();
  await pagina.waitForTimeout(300);
  controlar(pedidos.filter((p) => p.metodo === "POST").length === 1, "deshizo sin confirmación");
  pagina.once("dialog", (d) => d.accept());
  await lista.getByRole("button", { name: "Deshacer el cambio de Estética Real" }).click();
  await pagina.getByText("Listo: se deshizo el cambio de Estética Real.").waitFor();
  const deshacer = pedidos.filter((p) => p.metodo === "POST")[1];
  controlar(deshacer.ruta === "/api/reservas/admin/negocios/estetica-real/turnera/deshacer" && deshacer.clave === CLAVE_PANEL && deshacer.llave === null,
    `deshacer mandó ${JSON.stringify(deshacer)}`);
  controlar(!(await lista.getByRole("button", { name: /^Deshacer/ }).count()), "ya deshecho, ofrece deshacerlo de nuevo");
  // La clave fue solo a las rutas del panel, siempre en X-Clave.
  controlar(pedidos.every((p) => p.clave === CLAVE_PANEL && p.llave === null && !(p.ruta + p.query).includes(CLAVE_PANEL)
    && p.ruta.startsWith("/api/reservas/admin/")), "la clave fue a otro lado");

  // De acá a «Mis horarios» del negocio: entra con la clave del panel de esta pestaña, sin pedirla de nuevo.
  await lista.getByRole("link", { name: "Ver los horarios de Estética Real" }).first().click();
  await pagina.getByRole("region", { name: "Horario de Dra. Ana Paz" }).waitFor();
  controlar(!(await pagina.getByLabel("Clave del panel").count()), "pidió la clave de nuevo");
  controlar(pedidos.at(-1).ruta === "/api/reservas/negocios/estetica-real/agenda/horarios" && pedidos.at(-1).clave === CLAVE_PANEL && pedidos.at(-1).llave === null,
    "Mis horarios no entró con la clave del panel");
  // Con la clave, el historial no le dice «Vos» a nadie.
  controlar(!(await pagina.getByText("Vos ·", { exact: false }).count()), "con la clave del panel dice «Vos»");
});

prueba("la agenda lleva a «Mis horarios» solo con el link del dueño o con la clave, y la llave sigue después de «#»", async ({ contexto, base }) => {
  const LLAVE = "Ab3-_".repeat(8) + "xyz";
  await conAgenda(contexto, async (p) => {
    if (p.ruta.endsWith("/consultorio-demo/agenda")) return [200, agendaDe()];
    if (p.llave !== LLAVE && p.clave !== CLAVE_PANEL) return [401, { detail: "Ese link de la agenda no anda." }];
    return [200, { ...agendaDe({ demo: false, conClave: true }), negocio_id: "estetica-real" }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const link = pagina.getByRole("link", { name: "Mis horarios", exact: true });
  await link.waitFor();
  controlar(await link.getAttribute("href") === `/reservar/agenda/horarios/?n=estetica-real#k=${LLAVE}`, `lleva a ${await link.getAttribute("href")}`);
  const botones = await Promise.all(["Ocupar horario", "Cerrar días"].map((n) => pagina.getByRole("button", { name: n, exact: true }).boundingBox()));
  const caja = await link.boundingBox();
  controlar(caja.height >= 48 && botones.every((b) => b && Math.abs(b.y - caja.y) < 200), "«Mis horarios» no está junto a «Ocupar horario» y «Cerrar días»");
  // Con la clave del panel, el link no lleva ninguna llave.
  const conClave = await contexto.newPage();
  await conClave.goto(`${base}/reservar/agenda/?n=estetica-real`);
  await conClave.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await conClave.getByRole("button", { name: "Entrar" }).click();
  const sinLlave = conClave.getByRole("link", { name: "Mis horarios", exact: true });
  await sinLlave.waitFor();
  controlar(await sinLlave.getAttribute("href") === "/reservar/agenda/horarios/?n=estetica-real", `con la clave lleva a ${await sinLlave.getAttribute("href")}`);
  // En el demo sin clave no hay nada para cambiar: no aparece.
  const demo = await contexto.newPage();
  await demo.goto(`${base}/reservar/agenda/?n=consultorio-demo`);
  await demo.getByText("Negocio de demostración", { exact: false }).first().waitFor();
  controlar(!(await demo.getByRole("link", { name: "Mis horarios" }).count()), "el demo sin clave ofrece «Mis horarios»");
});


// --- «No atiendo» y «Hoy no llego»: las ausencias, los turnos ya dados que caen adentro y los que hay que mover ---

const LLAVE_AUSENCIAS = "Na7-_".repeat(8) + "abc";
const [LUIS, ANA_DEMO] = EJEMPLO.ausencias.profesionales;
const MESES_AR = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const DIAS_AR = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
function diaEnTexto(fecha, conSemana = false) {
  const d = new Date(`${fecha}T12:00:00Z`);
  const texto = `${d.getUTCDate()} de ${MESES_AR[d.getUTCMonth()]}${fecha.slice(0, 4) === hoyAr.slice(0, 4) ? "" : ` de ${fecha.slice(0, 4)}`}`;
  return conSemana ? `${DIAS_AR[d.getUTCDay()]} ${texto}` : texto;
}
// El resumen, como lo arma ausencias.resumir en la API: la pantalla lo muestra tal cual llega.
function resumenDe(a) {
  let cuando;
  if (a.hora_desde) cuando = `el ${diaEnTexto(a.desde, true)}, ${a.hora_hasta === "24:00" ? `desde las ${a.hora_desde}` : `de ${a.hora_desde} a ${a.hora_hasta}`}`;
  else if (a.desde === a.hasta) cuando = `el ${diaEnTexto(a.desde, true)}`;
  else if (a.desde.slice(0, 7) === a.hasta.slice(0, 7)) cuando = `del ${Number(a.desde.slice(8))} al ${diaEnTexto(a.hasta)}`;
  else cuando = `del ${diaEnTexto(a.desde)} al ${diaEnTexto(a.hasta)}`;
  const repite = !a.repite_cada_dias ? "" : `, y se repite ${a.repite_cada_dias === 7 ? "todas las semanas" : "semana por medio"}${a.repite_hasta ? ` hasta el ${diaEnTexto(a.repite_hasta)}` : ", sin fecha de fin"}`;
  return `${a.profesional ? `${a.profesional} no atiende` : "No se atiende"} ${cuando}${repite}.`;
}
// Cambia si cambia la ausencia, como la de la API.
const huellaDe = (a) => createHash("sha256").update(JSON.stringify([a.recurso_id, a.desde, a.hasta, a.hora_desde, a.hora_hasta, a.repite_cada_dias, a.repite_hasta, a.rotulo])).digest("hex").slice(0, 16);
const LA_CAMBIARON = "Esa ausencia cambió desde que abriste esta pantalla, así que no guardamos nada. Fijate cómo quedó y, si hace falta, cambiala de nuevo.";
const ausenciaDe = (c, id, profesionales = [LUIS, ANA_DEMO]) => {
  const a = { id, recurso_id: c.recurso_id ?? null, profesional: profesionales.find((p) => p.recurso_id === c.recurso_id)?.nombre ?? null,
    desde: c.desde, hasta: c.hasta ?? c.desde, hora_desde: c.hora_desde ?? null, hora_hasta: c.hora_hasta ?? null,
    repite_cada_dias: c.repite_cada_dias ?? 0, repite_hasta: c.repite_hasta ?? null, rotulo: c.rotulo ?? null };
  return { ...a, resumen: resumenDe(a), se_puede_acortar: !!a.repite_cada_dias || (!a.hora_desde && a.desde !== a.hasta), huella: huellaDe(a) };
};
// «Hoy no llego» cierra desde ahora, redondeado para abajo a los 5 minutos, como la API.
const HORA_DE_CIERRE = iso(ahora).slice(11, 15) + (Number(iso(ahora).slice(15, 16)) < 5 ? "0" : "5");
// Un turno ya dado, con los campos de TurnoAfectado y de quién es (recurso_id, que la API no manda).
const dadoDe = (molde, cambios = {}) => ({ ...copia(molde), recurso_id: LUIS.recurso_id, ...cambios });

// Una API de mentira con memoria para la agenda de un negocio y sus ausencias: responde como
// api/app/reservas/ausencias.py, con los campos de reservas-ejemplo.json. `dados` son los turnos ya dados. Todo lo de
// las ausencias pide la llave del dueño en X-Agenda y nada más; la agenda del demo se ve sin nada. `real` es un negocio
// que no es de demostración (ahí el dueño puede pedir el teléfono de un turno).
async function conAusencias(contexto, { dados = [], ausencias = [], profesionales = [LUIS, ANA_DEMO], real = false, antes = () => null } = {}) {
  const id = real ? "estetica-real" : "consultorio-demo";
  const estado = { dados, ausencias };
  let creadas = 0;
  const idNuevo = () => `${++creadas}`.padStart(32, "a");
  const nombre = (recurso) => profesionales.find((p) => p.recurso_id === recurso)?.nombre ?? null;
  // Lo de «Hoy no llego» toma todos los turnos de hoy: así la prueba no depende de a qué hora corre.
  const cae = (t, a) => (!a.recurso_id || a.recurso_id === t.recurso_id) && a.desde <= t.dia && t.dia <= a.hasta
    && (!a.hora_desde || (a.desde === hoyAr && a.hora_hasta === "24:00") || (t.hora < a.hora_hasta && t.hora_fin > a.hora_desde));
  const publico = ({ recurso_id, ...t }) => ({ ...t, profesional: nombre(recurso_id), otros: t.otros.filter((o) => o.recurso_id !== recurso_id) });
  const enOrden = (turnos) => [...turnos].sort((a, b) => (a.dia + a.hora).localeCompare(b.dia + b.hora)).map(publico);
  const afectados = (a) => enOrden(estado.dados.filter((t) => cae(t, a)));
  const pendientes = () => enOrden(estado.dados.filter((t) => t.eleccion === "mover" && estado.ausencias.some((a) => cae(t, a))));
  const todo = () => ({ ...EJEMPLO.ausencias, negocio_id: id, negocio: real ? "Estética Real" : "Consultorio Demo", demo: !real, hoy: hoyAr,
    profesionales, ausencias: estado.ausencias, pendientes: pendientes(), avisos: [] });
  const elegir = (e) => {
    const t = estado.dados.find((x) => x.reserva_id === e.reserva_id);
    if (t && e.eleccion === "otro") Object.assign(t, { recurso_id: e.recurso_id, eleccion: "mover" });
    else if (t) t.eleccion = e.eleccion;
  };
  const pedidos = await conAgenda(contexto, async (p) => {
    const otra = antes(p);
    if (otra) return otra;
    const ruta = p.ruta.replace(`/api/reservas/negocios/${id}/agenda`, "");
    const delDueno = p.llave === LLAVE_AUSENCIAS && p.clave === null;
    if (ruta === "" && p.metodo === "GET") {
      const conClave = delDueno || (p.llave === null && p.clave === CLAVE_PANEL);
      if (p.llave !== null && !delDueno) return [401, { detail: "Ese link de la agenda no anda." }];
      if (real && !conClave) return [401, { detail: "Clave incorrecta." }];
      const agenda = agendaDe({ demo: !real, conClave, turnos: enOrden(estado.dados).map((t) => turnoDe({
        reserva_id: conClave ? t.reserva_id : null, dia: t.dia, hora: t.hora, hora_fin: t.hora_fin, servicio: t.servicio,
        profesional: t.profesional, inicial: t.inicial, se_puede_llamar: real && delDueno })) });
      [`Hoy, ${diaEnTexto(hoyAr, true)}`, `Mañana, ${diaEnTexto(mananaAr, true)}`].forEach((nombreDelDia, i) => { agenda.dias[i].nombre = nombreDelDia; });
      if (agenda.para_ocupar) agenda.para_ocupar.profesionales = profesionales.map((x) => ({ id: x.recurso_id, nombre: x.nombre,
        atencion: [0, 1, 2, 3, 4, 5, 6].map((dia) => ({ dia, desde: 540, hasta: 1140 })) }));
      return [200, { ...agenda, se_puede_llamar: real && delDueno, por_mover: conClave ? pendientes() : null }];
    }
    if (!delDueno) return [401, { detail: "Ese link de la agenda no anda." }];
    const una = /^\/ausencias\/([a-f0-9]{32})(\/vista|\/acortar|\/baja)?$/.exec(ruta);
    const guardada = una && estado.ausencias.find((a) => a.id === una[1]);
    if (ruta === "/ausencias" && p.metodo === "GET") return [200, todo()];
    if (p.metodo === "POST" && (ruta === "/ausencias/vista" || una?.[2] === "/vista")) {
      const a = ausenciaDe(p.cuerpo, "vista", profesionales);
      return [200, { resumen: a.resumen, turnos: afectados(a) }];
    }
    if (ruta === "/ausencias" && p.metodo === "POST") {
      const { turnos, ...datos } = p.cuerpo;
      estado.ausencias.push(ausenciaDe(datos, idNuevo(), profesionales));
      turnos.forEach(elegir);
      return [201, todo()];
    }
    if (ruta === "/ausencias/hoy" && p.metodo === "POST") {
      const a = ausenciaDe({ recurso_id: p.cuerpo.recurso_id, desde: hoyAr, hora_desde: HORA_DE_CIERRE, hora_hasta: "24:00" }, idNuevo(), profesionales);
      estado.ausencias.unshift(a);
      return [200, { ...todo(), ausencia: a, turnos_de_hoy: afectados(a) }];
    }
    if (una && !guardada) return [404, { detail: "Esa ausencia ya no está: actualizá la página." }];
    if (una && (!una[2] || una[2] === "/acortar") && p.cuerpo.huella !== guardada.huella) return [409, { detail: LA_CAMBIARON }];
    if (una && !una[2] && p.metodo === "PUT") {
      const { turnos, ...datos } = p.cuerpo;
      Object.assign(guardada, ausenciaDe(datos, guardada.id, profesionales));
      turnos.forEach(elegir);
      return [200, todo()];
    }
    if (una?.[2] === "/acortar" && p.metodo === "POST") {
      const cambio = guardada.repite_cada_dias ? { repite_hasta: p.cuerpo.hasta } : { hasta: p.cuerpo.hasta };
      Object.assign(guardada, ausenciaDe({ ...guardada, ...cambio }, guardada.id, profesionales));
      return [200, todo()];
    }
    if (una?.[2] === "/baja" && p.metodo === "POST") {
      estado.ausencias = estado.ausencias.filter((a) => a !== guardada);
      return [200, todo()];
    }
    const turno = /^\/reservas\/([a-f0-9]{32})\/ausencia$/.exec(ruta);
    if (turno && p.metodo === "POST") {
      if (p.cuerpo.reserva_id !== turno[1]) return [422, { detail: "El turno del cuerpo no es el de la dirección." }];
      elegir(p.cuerpo);
      return [200, todo()];
    }
    return [404, { detail: "No existe." }];
  });
  return { pedidos, estado, id };
}

const agendaCon = (base, id = "consultorio-demo", llave = LLAVE_AUSENCIAS) => `${base}/reservar/agenda/?n=${id}${llave ? `#k=${llave}` : ""}`;
const noAtiendoCon = (base, id = "consultorio-demo", llave = LLAVE_AUSENCIAS) => `${base}/reservar/agenda/ausencias/?n=${id}${llave ? `#k=${llave}` : ""}`;
// Lo que cambia algo (todo menos leer): [método, ruta sin el negocio, cuerpo].
const cambiosDe = (pedidos) => pedidos.filter((p) => p.metodo !== "GET").map((p) => [p.metodo, p.ruta.replace(/^\/api\/reservas\/negocios\/[a-z-]+\/agenda/, ""), p.cuerpo]);
const sinCamposLibres = (pagina) => pagina.locator("textarea, select, input:not([type=date]):not([type=time])").count();

prueba("no atiendo, el recorrido con el Consultorio Demo: vacaciones de un profesional y un turno que hay que mover", async ({ contexto, base }) => {
  const [limpieza, consulta] = EJEMPLO.ausencia_vista.turnos;
  const { pedidos } = await conAusencias(contexto, { dados: [dadoDe(consulta, { dia: enDias(12) }), dadoDe(limpieza, { dia: enDias(10) })] });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  const pendientes = pagina.getByRole("region", { name: "Hay que moverlos" });

  // En la agenda del dueño, los dos botones, bien a la vista. Todavía no hay nada para mover.
  await pagina.goto(agendaCon(base));
  await pagina.getByText("Negocio de demostración", { exact: false }).first().waitFor();
  const link = pagina.getByRole("link", { name: "No atiendo", exact: true });
  await link.waitFor();
  controlar(await link.getAttribute("href") === `/reservar/agenda/ausencias/?n=consultorio-demo#k=${LLAVE_AUSENCIAS}`, `«No atiendo» lleva a ${await link.getAttribute("href")}`);
  const cajas = [await link.boundingBox(), await boton("Hoy no llego").boundingBox()];
  controlar(cajas.every((c) => c && c.height >= 48 && c.width >= 150 && c.y < 844), `los dos botones no se ven al abrir: ${JSON.stringify(cajas)}`);
  controlar(!(await pendientes.count()), "sin ausencias, hay turnos para mover");
  await capturarAusencias(pagina, "agenda-los-dos-botones.png", { entera: false });

  // «No atiendo»: su pantalla, con la llave después de «#». Sin indexar, sin referrer y sin ningún campo para escribir.
  await link.click();
  await pagina.getByRole("heading", { name: "Consultorio Demo" }).waitFor();
  await pagina.getByText("Negocio de demostración", { exact: false }).first().waitFor();
  controlar(await pagina.locator('meta[name="robots"][content*="noindex"]').count(), "la página se puede indexar");
  controlar(await pagina.locator('meta[name="referrer"][content="no-referrer"]').count(), "falta no-referrer");
  await pagina.getByText("No tenés ninguna ausencia cargada", { exact: false }).waitFor();
  controlar(!(await sinCamposLibres(pagina)), "hay un campo para escribir");

  // Las vacaciones del Dr. Luis: quién, desde, hasta y el rótulo, de la lista fija.
  const desde = enDias(8);
  const hasta = enDias(19);
  const cargar = pagina.getByRole("region", { name: "Cargar una ausencia" });
  await cargar.getByRole("group", { name: "Quién no atiende" }).getByRole("button", { name: LUIS.nombre }).click();
  await cargar.getByLabel("Desde", { exact: true }).fill(desde);
  await cargar.getByLabel(/^Hasta/).fill(hasta);
  await cargar.getByRole("group", { name: "Rótulo" }).getByRole("button", { name: "Vacaciones" }).click();
  await capturarAusencias(pagina, "no-atiendo-cargar.png");
  controlar(!(await boton("Guardar").count()), "ofrece guardar sin haber mostrado el resumen");
  await boton("Ver el resumen").click();

  // Antes de guardar: el resumen que arma la API y los turnos ya dados que caen adentro, por hora, con la inicial.
  const datos = { recurso_id: LUIS.recurso_id, desde, hasta, repite_cada_dias: 0, rotulo: "vacaciones" };
  const resumen = resumenDe({ ...datos, profesional: LUIS.nombre });
  await cargar.getByRole("status").getByText(resumen, { exact: true }).waitFor();
  controlar(igual(cambiosDe(pedidos), [["POST", "/ausencias/vista", datos]]), `antes de guardar mandó ${JSON.stringify(cambiosDe(pedidos))}`);
  await cargar.getByRole("heading", { name: "Hay 2 turnos ya dados" }).waitFor();
  const filas = cargar.getByRole("listitem");
  const textos = await filas.evaluateAll((lis) => lis.map((li) => li.querySelector("p").textContent));
  controlar(igual(textos, ["10:00 a 10:45 · Limpieza dental · J.", "16:00 a 16:30 · Consulta · M."]), `los turnos afectados: ${JSON.stringify(textos)}`);
  // Los dos quedan «Hay que moverlo» hasta que el dueño diga otra cosa.
  controlar(await cargar.getByRole("button", { name: "Hay que moverlo", pressed: true }).count() === 2, "sin elegir nada, no quedan para mover");
  // «Lo atiende otro profesional» sale solo donde la API dice quién puede: la limpieza sí, la consulta no.
  const deLimpieza = filas.filter({ hasText: "Limpieza dental" });
  const deConsulta = filas.filter({ hasText: "Consulta" });
  controlar(await deLimpieza.getByRole("button").count() === 3 && await deConsulta.getByRole("button").count() === 2, "las elecciones no son las de la API");
  controlar(!(await deConsulta.getByRole("button", { name: "Lo atiende otro profesional" }).count()), "ofrece otro profesional sin que la API diga quién");
  await deLimpieza.getByRole("button", { name: "Lo atiende otro profesional" }).click();
  await deLimpieza.getByRole("group", { name: "Quién lo atiende" }).getByRole("button", { name: ANA_DEMO.nombre }).click();
  await deLimpieza.getByText(`Pasa a la agenda de ${ANA_DEMO.nombre}, a la misma hora.`).waitFor();
  controlar(cambiosDe(pedidos).length === 1, "elegir antes de guardar mandó algo");
  await capturarAusencias(pagina, "no-atiendo-resumen-y-turnos.png");

  // Guardar: viaja la ausencia con lo elegido para cada turno. Ninguno se cancela.
  await boton("Guardar").click();
  await pagina.getByText("Listo: quedó cargada. Esos horarios ya no se ofrecen. Tenés 1 turno para mover: está acá arriba y en tu agenda.").waitFor();
  const guardado = cambiosDe(pedidos)[1];
  controlar(igual(guardado, ["POST", "/ausencias", { ...datos, turnos: [
    { reserva_id: limpieza.reserva_id, eleccion: "otro", recurso_id: ANA_DEMO.recurso_id },
    { reserva_id: consulta.reserva_id, eleccion: "mover" }] }]), `guardar mandó ${JSON.stringify(guardado)}`);
  // La lista de las que vienen, con el resumen de la API y el rótulo, que acá sí se ve: es la pantalla del dueño.
  const lista = pagina.getByRole("region", { name: "Las que vienen" });
  await lista.getByText(resumen, { exact: true }).waitFor();
  await lista.getByText("Vacaciones", { exact: true }).waitFor();
  for (const nombre of ["Editar", "Acortar", "Borrar"])
    controlar(await lista.getByRole("button", { name: `${nombre}: ${resumen}`, exact: true }).count() === 1, `falta «${nombre}»`);
  // El turno que hay que mover queda arriba; el que pasó a la Dra. Ana, no: ya no cae en la ausencia del Dr. Luis.
  await pendientes.getByText("16:00 a 16:30 · Consulta", { exact: false }).waitFor();
  controlar(await pendientes.getByRole("listitem").count() === 1, "el turno que pasó a otro profesional sigue pendiente");
  controlar((await pendientes.boundingBox()).y < (await cargar.boundingBox()).y, "los pendientes no están arriba del formulario");
  controlar(await cargar.getByLabel("Desde", { exact: true }).inputValue() === hoyAr, "después de guardar, el formulario no empezó de cero");
  await capturarAusencias(pagina, "no-atiendo-guardada.png");

  // De vuelta en la agenda: «Hay que moverlos» va arriba de todo, antes de los botones y de los turnos del día.
  await pagina.getByRole("link", { name: "Volver a la agenda" }).click();
  await pendientes.getByText("16:00 a 16:30 · Consulta", { exact: false }).waitFor();
  const [cajaPendientes, cajaBotones, cajaHoy] = [await pendientes.boundingBox(), await boton("Ocupar horario").boundingBox(),
    await pagina.getByRole("region", { name: /^Hoy, / }).boundingBox()];
  controlar(cajaPendientes.y < cajaBotones.y && cajaBotones.y < cajaHoy.y, "«Hay que moverlos» no está arriba de todo");
  // En su día, el turno dice que hay que moverlo; el otro ya figura con la Dra. Ana. Y el rótulo no está en la agenda.
  const masAdelante = pagina.getByRole("region", { name: "Más adelante" });
  controlar(await masAdelante.locator("li", { hasText: "Consulta" }).getByText("Hay que moverlo", { exact: true }).count() === 1, "el turno no dice que hay que moverlo");
  controlar(await masAdelante.locator("li", { hasText: "Limpieza dental" }).getByText(ANA_DEMO.nombre).count() === 1, "el turno no pasó a la Dra. Ana");
  controlar(!(await pagina.getByText("Vacaciones", { exact: false }).count()), "el rótulo se ve en la agenda");
  await capturarAusencias(pagina, "agenda-hay-que-moverlos.png", { entera: false });

  // Las mismas tres elecciones, y acá valen al instante. «Lo atiendo igual» se puede deshacer.
  controlar(await pendientes.getByRole("button", { name: "Hay que moverlo", pressed: true }).count() === 1, "el pendiente no figura para mover");
  await pendientes.getByRole("button", { name: "Lo atiendo igual" }).click();
  await pagina.getByText("Listo: el turno de las 16:00 lo atendés igual.").waitFor();
  await pendientes.waitFor({ state: "detached" });
  await boton("Deshacer").click();
  await pagina.getByText("Listo: quedó para mover.").waitFor();
  await pendientes.getByText("16:00 a 16:30 · Consulta", { exact: false }).waitFor();
  const deLaAgenda = cambiosDe(pedidos).slice(2);
  controlar(igual(deLaAgenda, [
    ["POST", `/reservas/${consulta.reserva_id}/ausencia`, { reserva_id: consulta.reserva_id, eleccion: "atiendo" }],
    ["POST", `/reservas/${consulta.reserva_id}/ausencia`, { reserva_id: consulta.reserva_id, eleccion: "mover" }]]), `desde la agenda mandó ${JSON.stringify(deLaAgenda)}`);

  // La llave fue solo en X-Agenda: ni en la dirección, ni guardada, ni junto con una clave.
  controlar(pedidos.every((p) => p.llave === LLAVE_AUSENCIAS && p.clave === null && !(p.ruta + p.query).includes(LLAVE_AUSENCIAS)), "la llave viajó mal");
  controlar(await pagina.evaluate((k) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]).includes(k), LLAVE_AUSENCIAS), "la llave quedó guardada");
});

prueba("no atiendo: si otra persona cambió la ausencia, editar o acortar avisa, no pisa nada y muestra cómo quedó", async ({ contexto, base }) => {
  const id = "b".repeat(32);
  const deLuis = (hasta) => ausenciaDe({ recurso_id: LUIS.recurso_id, desde: enDias(20), hasta: enDias(hasta) }, id);
  const { pedidos, estado } = await conAusencias(contexto, { ausencias: [deLuis(30)] });
  const pagina = await contexto.newPage();
  await pagina.goto(noAtiendoCon(base));
  const lista = pagina.getByRole("region", { name: "Las que vienen" });
  const editar = pagina.getByRole("region", { name: "Cambiar esta ausencia" });
  await lista.getByRole("button", { name: `Editar: ${deLuis(30).resumen}`, exact: true }).click();
  await editar.getByLabel(/^Hasta/).fill(enDias(28));
  await pagina.getByRole("button", { name: "Ver el resumen" }).click();
  await editar.getByRole("status").getByText("Va a quedar así").waitFor();
  estado.ausencias = [deLuis(24)]; // en el celular la acortaron
  await pagina.getByRole("button", { name: "Guardar", exact: true }).click();
  await pagina.getByRole("alert").getByText(LA_CAMBIARON).waitFor();
  await lista.getByText(deLuis(24).resumen, { exact: true }).waitFor();
  controlar(!(await editar.count()) && estado.ausencias[0].hasta === enDias(24), "siguió editando la de antes o la pisó");
  // Acortar con la lista vieja, lo mismo. Después, con la lista al día, anda.
  const fila = lista.getByRole("listitem");
  const acortar = async (de, hasta) => {
    await fila.getByRole("button", { name: `Acortar: ${de.resumen}`, exact: true }).click();
    await fila.getByLabel("¿Cuál es el último día que no atendés?").fill(enDias(hasta));
    await fila.getByRole("button", { name: "Acortar", exact: true }).click();
  };
  estado.ausencias = [deLuis(26)];
  const nueva = pagina.getByRole("region", { name: "Cargar una ausencia" });
  await nueva.getByLabel("Desde", { exact: true }).fill(enDias(50));
  await acortar(deLuis(24), 22);
  await pagina.getByRole("alert").getByText(LA_CAMBIARON).waitFor();
  await lista.getByText(deLuis(26).resumen, { exact: true }).waitFor();
  controlar(await pagina.getByText(LA_CAMBIARON).count() === 1, "lo dice dos veces");
  controlar(await nueva.getByLabel("Desde", { exact: true }).inputValue() === enDias(50), "borró lo escrito para otra ausencia");
  // Acortar la que está abierta para editar cierra ese formulario: tenía la de antes.
  await lista.getByRole("button", { name: `Editar: ${deLuis(26).resumen}`, exact: true }).click();
  await editar.waitFor();
  await acortar(deLuis(26), 22);
  await pagina.getByText("Listo: quedó más corta.", { exact: false }).waitFor();
  await editar.waitFor({ state: "detached" });
  controlar(estado.ausencias[0].hasta === enDias(22) && !(await pagina.getByText(LA_CAMBIARON).count()), "no la acortó o sigue el aviso");
  controlar(cambiosDe(pedidos).filter(([, r]) => !r.endsWith("/vista")).every(([, , c]) => typeof c.huella === "string"), "mandó un cambio sin la huella");
});

prueba("no atiendo: unas horas que se repiten, lo mal cargado no viaja, y editar, acortar y borrar", async ({ contexto, base }) => {
  const vacaciones = ausenciaDe({ recurso_id: LUIS.recurso_id, desde: enDias(20), hasta: enDias(30), rotulo: "vacaciones" }, "b".repeat(32));
  const huellaVista = vacaciones.huella;
  const unDia = ausenciaDe({ desde: enDias(45) }, "c".repeat(32));
  let vale = true;
  const { pedidos } = await conAusencias(contexto, { ausencias: [vacaciones, unDia],
    antes: () => (vale ? null : [401, { detail: "Ese link de la agenda no anda." }]) });
  // Aunque en la pestaña haya quedado la clave del panel, esta pantalla no la manda nunca.
  await contexto.addInitScript((clave) => sessionStorage.setItem("aparece-agenda-clave", clave), CLAVE_PANEL);
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  await pagina.goto(noAtiendoCon(base));
  const cargar = pagina.getByRole("region", { name: "Cargar una ausencia" });
  const lista = pagina.getByRole("region", { name: "Las que vienen" });
  await lista.getByText(vacaciones.resumen, { exact: true }).waitFor();
  controlar(await lista.getByRole("listitem").count() === 2, "no trae las dos ausencias");
  // Una de un solo día no se acorta: se edita o se borra.
  controlar(!(await lista.getByRole("button", { name: `Acortar: ${unDia.resumen}` }).count()), "ofrece acortar una de un solo día");
  controlar(!(await pagina.getByRole("region", { name: "Hay que moverlos" }).count()), "sin turnos, muestra pendientes");

  // Lo mal cargado se dice ahí mismo y no viaja.
  await cargar.getByLabel("Desde", { exact: true }).fill(enDias(5));
  await cargar.getByLabel(/^Hasta/).fill(enDias(3));
  await boton("Ver el resumen").click();
  await cargar.getByRole("alert").getByText("El último día no puede ser anterior al primero.").waitFor();
  await cargar.getByLabel(/^Hasta/).fill(enDias(14));
  await cargar.getByRole("button", { name: "Cada semana" }).click();
  await boton("Ver el resumen").click();
  await cargar.getByRole("alert").getByText("Si se repite cada semana, puede durar hasta 7 días seguidos.").waitFor();
  // Unas horas: de un solo día, con la hora de fin después de la de inicio.
  await cargar.getByRole("button", { name: "Unas horas" }).click();
  controlar(!(await cargar.getByLabel(/^Hasta$/).count()), "con unas horas sigue pidiendo el último día");
  await cargar.getByLabel("¿Qué día?").fill(enDias(3));
  await cargar.getByLabel("Desde las").fill("14:00");
  await cargar.getByLabel("Hasta las").fill("12:00");
  await boton("Ver el resumen").click();
  await cargar.getByRole("alert").getByText("La hora de fin tiene que ser posterior a la de inicio.").waitFor();
  await cargar.getByLabel("Hasta las").fill("16:00");
  await cargar.getByLabel(/^Se repite hasta/).fill(enDias(1));
  await boton("Ver el resumen").click();
  await cargar.getByRole("alert").getByText("La repetición no puede terminar antes de empezar.").waitFor();
  controlar(!cambiosDe(pedidos).length, `mandó algo mal cargado: ${JSON.stringify(cambiosDe(pedidos))}`);

  // Bien cargado: para todos, cada semana, con fin. El resumen es el de la API.
  await cargar.getByLabel(/^Se repite hasta/).fill(enDias(40));
  await capturarAusencias(pagina, "no-atiendo-unas-horas-se-repite.png");
  await boton("Ver el resumen").click();
  const porHoras = { desde: enDias(3), hora_desde: "14:00", hora_hasta: "16:00", repite_cada_dias: 7, repite_hasta: enDias(40) };
  await cargar.getByRole("status").getByText(resumenDe({ ...porHoras, hasta: enDias(3), profesional: null }), { exact: true }).waitFor();
  await cargar.getByText("No tenés turnos dados en ese tiempo.").waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", "/ausencias/vista", porHoras]), `la vista mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  // «Cambiar algo» vuelve con lo cargado; 00:00 en «Hasta las» es hasta el fin del día, y sin fin si se borra la fecha.
  await boton("Cambiar algo").click();
  controlar(await cargar.getByLabel("Desde las").inputValue() === "14:00", "al volver, perdió lo cargado");
  await cargar.getByLabel("Hasta las").fill("00:00");
  await cargar.getByLabel(/^Se repite hasta/).fill("");
  await cargar.getByRole("button", { name: "Cada dos semanas" }).click();
  await boton("Ver el resumen").click();
  const hastaElFin = { desde: enDias(3), hora_desde: "14:00", hora_hasta: "24:00", repite_cada_dias: 14 };
  await cargar.getByRole("status").getByText(", y se repite semana por medio, sin fecha de fin.", { exact: false }).waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", "/ausencias/vista", hastaElFin]), `la vista mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  await boton("Guardar").click();
  await pagina.getByText("Listo: quedó cargada. Esos horarios ya no se ofrecen.", { exact: true }).waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", "/ausencias", { ...hastaElFin, turnos: [] }]), `guardar mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  controlar(await lista.getByRole("listitem").count() === 3, "la nueva no aparece en la lista");

  // Editar: el formulario se abre con lo que tenía, la vista es la de esa ausencia y guardar es un PUT.
  await lista.getByRole("button", { name: `Editar: ${vacaciones.resumen}`, exact: true }).click();
  const editar = pagina.getByRole("region", { name: "Cambiar esta ausencia" });
  controlar(await editar.getByLabel("Desde", { exact: true }).inputValue() === enDias(20) && await editar.getByLabel(/^Hasta/).inputValue() === enDias(30), "editar no trae las fechas");
  controlar(await editar.getByRole("button", { name: LUIS.nombre, pressed: true }).count() === 1 && await editar.getByRole("button", { name: "Vacaciones", pressed: true }).count() === 1,
    "editar no trae de quién es ni el rótulo");
  await editar.getByLabel(/^Hasta/).fill(enDias(28));
  await boton("Ver el resumen").click();
  await editar.getByRole("status").getByText("Va a quedar así").waitFor();
  const cambiada = { recurso_id: LUIS.recurso_id, desde: enDias(20), hasta: enDias(28), repite_cada_dias: 0, rotulo: "vacaciones" };
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", `/ausencias/${vacaciones.id}/vista`, cambiada]), `la vista de editar mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  await boton("Guardar").click();
  await pagina.getByText("Listo: quedó cambiada.", { exact: true }).waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["PUT", `/ausencias/${vacaciones.id}`, { ...cambiada, turnos: [], huella: huellaVista }]), `editar mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  const nueva = resumenDe({ ...cambiada, profesional: LUIS.nombre });
  await lista.getByText(nueva, { exact: true }).waitFor();
  controlar(!(await pagina.getByRole("region", { name: "Cambiar esta ausencia" }).count()), "después de guardar sigue editando");

  // Acortar («vuelvo antes»): el nuevo último día.
  const fila = lista.getByRole("listitem").filter({ hasText: LUIS.nombre });
  await fila.getByRole("button", { name: `Acortar: ${nueva}`, exact: true }).click();
  await fila.getByLabel("¿Cuál es el último día que no atendés?").fill(enDias(29));
  await fila.getByRole("button", { name: "Acortar", exact: true }).click();
  await fila.getByRole("alert").getByText("Elegí un día anterior al último que tenía", { exact: false }).waitFor();
  await fila.getByLabel("¿Cuál es el último día que no atendés?").fill(enDias(24));
  await fila.getByRole("alert").waitFor({ state: "detached" });
  await capturarAusencias(pagina, "no-atiendo-lista-acortar.png");
  await fila.getByRole("button", { name: "Acortar", exact: true }).click();
  await pagina.getByText("Listo: quedó más corta. Lo que se abrió vuelve a ofrecerse.").waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", `/ausencias/${vacaciones.id}/acortar`, { hasta: enDias(24), huella: ausenciaDe(cambiada, vacaciones.id).huella }]), `acortar mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  const corta = resumenDe({ ...cambiada, hasta: enDias(24), profesional: LUIS.nombre });
  await lista.getByText(corta, { exact: true }).waitFor();

  // Borrar: pregunta; si se dice que no, no manda nada.
  const antes = cambiosDe(pedidos).length;
  pagina.once("dialog", (d) => d.dismiss());
  await lista.getByRole("button", { name: `Borrar: ${corta}`, exact: true }).click();
  await pagina.waitForTimeout(300);
  controlar(cambiosDe(pedidos).length === antes, "borró sin confirmación");
  pagina.once("dialog", (d) => d.accept());
  await lista.getByRole("button", { name: `Borrar: ${corta}`, exact: true }).click();
  await pagina.getByText("Listo: la borraste. Esos horarios vuelven a ofrecerse.").waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", `/ausencias/${vacaciones.id}/baja`, {}]), `borrar mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  controlar(await lista.getByRole("listitem").count() === 2 && !(await lista.getByText(LUIS.nombre, { exact: false }).count()), "la borrada sigue en la lista");
  controlar(!(await sinCamposLibres(pagina)), "hay un campo para escribir");

  // Siempre con la llave en X-Agenda y nunca con la clave del panel, aunque esté guardada en la pestaña.
  controlar(pedidos.every((p) => p.llave === LLAVE_AUSENCIAS && p.clave === null && !(p.ruta + p.query).includes(LLAVE_AUSENCIAS)), "la llave viajó mal, o viajó la clave");
  controlar(await pagina.evaluate((k) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]).includes(k), LLAVE_AUSENCIAS), "la llave quedó guardada");

  // Sin el link del dueño no se pide nada: ni con la clave del panel guardada. Y no hay dónde escribirla.
  const cuantos = pedidos.length;
  const sinLlave = await contexto.newPage();
  await sinLlave.goto(noAtiendoCon(base, "consultorio-demo", ""));
  await sinLlave.getByText("abrí el link privado que te pasó Aparecé", { exact: false }).waitFor();
  await sinLlave.waitForTimeout(500);
  controlar(pedidos.length === cuantos, "sin la llave pidió algo");
  controlar(!(await sinLlave.locator("input").count()), "sin la llave ofrece entrar con otra cosa");
  // Si el link deja de andar, lo dice y no muestra nada más.
  vale = false;
  pagina.once("dialog", (d) => d.accept());
  await lista.getByRole("button", { name: /^Borrar: / }).first().click();
  await pagina.getByText("Este link ya no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé.").waitFor();
  controlar(!(await pagina.getByRole("region", { name: "Las que vienen" }).count()), "con el link vencido sigue mostrando las ausencias");
});

prueba("hoy no llego: en dos toques cierra desde ahora y muestra los turnos de hoy por hora", async ({ contexto, base }) => {
  const [deHoy] = EJEMPLO.hoy_no_llego.turnos_de_hoy;
  const ids = ["1", "2", "3"].map((n) => n.repeat(32));
  const { pedidos } = await conAusencias(contexto, { dados: [
    dadoDe(deHoy, { reserva_id: ids[0], dia: hoyAr, hora: "17:30", hora_fin: "18:00", inicial: "R." }),
    dadoDe(deHoy, { reserva_id: ids[1], dia: hoyAr, hora: "16:00", hora_fin: "16:30", inicial: "P.", recurso_id: ANA_DEMO.recurso_id, otros: [LUIS] }),
    dadoDe(deHoy, { reserva_id: ids[2], dia: hoyAr, hora: "15:00", hora_fin: "15:45", servicio: "Limpieza dental", inicial: "T.", otros: [] }),
  ] });
  const pagina = await contexto.newPage();
  const boton = (name) => pagina.getByRole("button", { name, exact: true });
  const pendientes = pagina.getByRole("region", { name: "Hay que moverlos" });
  await pagina.goto(agendaCon(base));
  await boton("Hoy no llego").click();
  const panel = pagina.getByRole("region", { name: "Hoy no llego" });
  await panel.getByText("No cancela ningún turno ni le avisa a nadie", { exact: false }).waitFor();
  controlar(await panel.getByRole("button", { name: "Confirmar" }).isDisabled(), "deja confirmar sin decir quién");
  controlar(!(await sinCamposLibres(panel)), "el panel tiene un campo");
  // Toque 1: quién. Toque 2: confirmar.
  await panel.getByRole("group", { name: "Quién no llega" }).getByRole("button", { name: LUIS.nombre }).click();
  await panel.getByText(`${LUIS.nombre} no atiende hoy desde ahora.`).waitFor();
  await capturarAusencias(pagina, "hoy-no-llego-quien.png", { entera: false, ver: panel });
  controlar(!cambiosDe(pedidos).length, "cerró antes de confirmar");
  await panel.getByRole("button", { name: "Confirmar" }).click();
  const cerrada = ausenciaDe({ recurso_id: LUIS.recurso_id, desde: hoyAr, hora_desde: HORA_DE_CIERRE, hora_hasta: "24:00" }, "x");
  await panel.getByText(`Listo. ${cerrada.resumen} Esos horarios ya no se ofrecen.`).waitFor();
  controlar(igual(cambiosDe(pedidos), [["POST", "/ausencias/hoy", { recurso_id: LUIS.recurso_id }]]), `«Hoy no llego» mandó ${JSON.stringify(cambiosDe(pedidos))}`);
  // Los turnos de hoy del Dr. Luis, por hora: primero el que viene antes. El de la Dra. Ana no está: ella atiende.
  await panel.getByRole("heading", { name: "Quedaron 2 turnos de hoy adentro" }).waitFor();
  const horas = await panel.getByRole("listitem").evaluateAll((lis) => lis.map((li) => li.querySelector("p").textContent));
  controlar(igual(horas, ["15:00", "17:30"]), `los turnos de hoy: ${horas}`);
  controlar(!(await panel.getByText("P.", { exact: false }).count()), "figura el turno de quien sí atiende");
  controlar(await panel.getByRole("link", { name: "«No atiendo»" }).getAttribute("href") === `/reservar/agenda/ausencias/?n=consultorio-demo#k=${LLAVE_AUSENCIAS}`,
    "el link para borrarla no lleva a «No atiendo»");
  // Y quedan arriba de todo, para elegir qué se hace con cada uno. Ninguno se canceló.
  await pendientes.getByText("2 turnos", { exact: true }).waitFor();
  controlar(!(await pagina.getByText("Cancelado", { exact: true }).count()), "canceló un turno");
  await capturarAusencias(pagina, "hoy-no-llego-turnos-de-hoy.png", { entera: false, ver: panel });
  await panel.getByRole("button", { name: "Elegir qué hago con cada uno" }).click();
  await pagina.waitForFunction(() => {
    const y = document.querySelector("#hay-que-moverlos")?.getBoundingClientRect().top;
    return y !== undefined && y >= 0 && y < 300;
  });
  // «Lo atiende otro profesional» pasa el turno al que la API dijo que está libre, y avisa que el aviso es del dueño.
  const deLas1730 = pendientes.getByRole("listitem").filter({ hasText: "17:30" });
  controlar(!(await pendientes.getByRole("listitem").filter({ hasText: "15:00" }).getByRole("button", { name: "Lo atiende otro profesional" }).count()),
    "ofrece otro profesional sin que la API diga quién");
  await deLas1730.getByRole("button", { name: "Lo atiende otro profesional" }).click();
  controlar(cambiosDe(pedidos).length === 1, "pasó el turno sin decir a quién");
  await deLas1730.getByRole("button", { name: ANA_DEMO.nombre }).click();
  await pagina.getByText(`Listo: el turno de las 17:30 lo atiende ${ANA_DEMO.nombre}. A la persona no le llega ningún aviso: avisale vos.`).waitFor();
  controlar(igual(cambiosDe(pedidos).at(-1), ["POST", `/reservas/${ids[0]}/ausencia`, { reserva_id: ids[0], eleccion: "otro", recurso_id: ANA_DEMO.recurso_id }]),
    `pasarlo mandó ${JSON.stringify(cambiosDe(pedidos).at(-1))}`);
  await pendientes.getByText("1 turno", { exact: true }).waitFor();
  controlar(pedidos.every((p) => p.llave === LLAVE_AUSENCIAS && p.clave === null), "mandó la clave o le faltó la llave");

  // El demo sin el link del dueño: ni los botones ni los turnos para mover.
  const sinLlave = await contexto.newPage();
  await sinLlave.goto(agendaCon(base, "consultorio-demo", ""));
  await sinLlave.getByText("Negocio de demostración", { exact: false }).first().waitFor();
  await sinLlave.locator("li").filter({ hasText: "15:00" }).first().waitFor();
  controlar(!(await sinLlave.getByRole("link", { name: "No atiendo" }).count()) && !(await sinLlave.getByRole("button", { name: "Hoy no llego" }).count()),
    "el demo sin el link ofrece «No atiendo» o «Hoy no llego»");
  controlar(!(await sinLlave.getByRole("region", { name: "Hay que moverlos" }).count()) && !(await sinLlave.getByText("Hay que moverlo", { exact: false }).count()),
    "el demo sin el link muestra los turnos para mover");
});

prueba("hoy no llego con un solo profesional es un toque; con la clave del panel los turnos para mover se ven y no se eligen", async ({ contexto, base }) => {
  const [deHoy] = EJEMPLO.hoy_no_llego.turnos_de_hoy;
  const id = "4".repeat(32);
  const { pedidos } = await conAusencias(contexto, { real: true, profesionales: [LUIS],
    dados: [dadoDe(deHoy, { reserva_id: id, dia: hoyAr, hora: "18:00", hora_fin: "18:30", otros: [] })] });
  const pagina = await contexto.newPage();
  await pagina.goto(agendaCon(base, "estetica-real"));
  await pagina.getByRole("button", { name: "Hoy no llego", exact: true }).click();
  const panel = pagina.getByRole("region", { name: "Hoy no llego" });
  // No hay a quién elegir: es todo el negocio, y «Confirmar» ya está.
  await panel.getByText("Hoy no se atiende más desde ahora.").waitFor();
  controlar(!(await panel.getByRole("group", { name: "Quién no llega" }).count()), "con un solo profesional pregunta quién");
  await panel.getByRole("button", { name: "Confirmar" }).click();
  await panel.getByRole("heading", { name: "Quedó 1 turno de hoy adentro" }).waitFor();
  controlar(igual(cambiosDe(pedidos), [["POST", "/ausencias/hoy", {}]]), `mandó ${JSON.stringify(cambiosDe(pedidos))}`);
  // Para avisarle: en un negocio real, «Ver teléfono» está en el turno, acá y arriba. El número no viene en ninguna lista.
  const pendientes = pagina.getByRole("region", { name: "Hay que moverlos" });
  await pendientes.getByText("18:00 a 18:30", { exact: false }).waitFor();
  controlar(await panel.getByRole("button", { name: "Ver teléfono" }).count() === 1 && await pendientes.getByRole("button", { name: "Ver teléfono" }).count() === 1,
    "falta «Ver teléfono» en el turno que hay que avisar");
  controlar(pedidos.every((p) => p.llave === LLAVE_AUSENCIAS && p.clave === null), "mandó la clave o le faltó la llave");

  // Con la clave del panel (el equipo de Aparecé): los turnos para mover se ven, pero elegir y cerrar son del dueño.
  const conClave = await contexto.newPage();
  await conClave.goto(agendaCon(base, "estetica-real", ""));
  await conClave.getByLabel("Clave del panel").fill(CLAVE_PANEL);
  await conClave.getByRole("button", { name: "Entrar" }).click();
  const deAparece = conClave.getByRole("region", { name: "Hay que moverlos" });
  await deAparece.getByText("18:00 a 18:30", { exact: false }).waitFor();
  controlar(!(await deAparece.getByRole("button").count()), "con la clave del panel deja elegir qué se hace con un turno");
  controlar(!(await conClave.getByRole("link", { name: "No atiendo" }).count()) && !(await conClave.getByRole("button", { name: "Hoy no llego" }).count()),
    "con la clave del panel ofrece «No atiendo» o «Hoy no llego»");
  controlar(cambiosDe(pedidos).length === 1, "con la clave del panel cambió algo");
});

// --- Reprogramar: el paciente ---
// «Cambiar el horario» en /turnos/ (con el código de siempre) y /turnos/cambiar/ (el link que manda el negocio cuando él no
// puede atender). La API es api/app/reservas/reprogramar.py; acá, interceptada.

const LLAVE_CAMBIO = "Kc7-_".repeat(8) + "Qz9";
const NUEVA_ID = "c8f3b0d52e17";
const SONRISAS = "Consultorio Sonrisas";
const NEGOCIO_ID = EJEMPLO.reserva.negocio.id;
const DIA_MS = 24 * 60 * MINUTO;
const DIAS_DE_LA_SEMANA = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const diaDe = (ms) => DIAS_DE_LA_SEMANA[new Date(ms - 3 * 3600 * 1000).getUTCDay()];
// La hora de Argentina hh:mm del día que cae n días después de hoy.
const alas = (n, hh, mm = 0) => Date.parse(`${enDias(n)}T${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}:00-03:00`);
const linkDeCambio = (base, llave = LLAVE_CAMBIO, reserva = EJEMPLO.reserva.reserva_id) =>
  `${base}/turnos/cambiar/?n=${NEGOCIO_ID}&r=${reserva}${llave ? `#t=${llave}` : ""}`;
const YA_NO_ESTA = "Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro.";
const PASO_EL_PLAZO = "Este turno se podía cambiar hasta 24 horas antes: ya pasó ese plazo. Si no podés ir, todavía lo podés cancelar o comunicarte con el negocio.";
const LINK_VIEJO = "Ese link ya no sirve: se usó, se venció o el negocio mandó otro. Pedile uno nuevo al negocio.";

// Las capturas de reprogramar (docs/reservas/capturas-reprogramar/): con CAPTURAS_REPROGRAMAR=/carpeta, a 390×844 y densidad 2.
async function capturarReprogramar(pagina, nombre) {
  if (!process.env.CAPTURAS_REPROGRAMAR) return;
  await pagina.waitForTimeout(400);
  await pagina.screenshot({ path: path.join(process.env.CAPTURAS_REPROGRAMAR, nombre), fullPage: true, animations: "disabled" });
}

// El turno de ejemplo, confirmado y con la seña paga, a las 10:00 de dentro de 5 días: se puede cambiar hasta un día antes.
function turnoConfirmado(cambios = {}) {
  const inicio = alas(5, 10);
  const r = reservaEn("confirmada", { inicio: iso(inicio), fin: iso(inicio + 45 * MINUTO), dia_semana: diaDe(inicio),
    cambio_hasta: iso(inicio - DIA_MS),
    proximo_paso: "Turno confirmado: la seña está paga. Con el link que te dio la página web al reservar ves o cancelás el turno." });
  r.negocio.nombre = SONRISAS;
  return Object.assign(r, cambios);
}

// El turno nuevo: otra reserva (otro número), en el horario elegido, que reemplaza a la de ejemplo. Ya no se puede cambiar.
const turnoNuevo = (horario, cambios = {}) => turnoConfirmado({ reserva_id: NUEVA_ID, inicio: horario.inicio, fin: horario.fin,
  dia_semana: horario.dia_semana, recurso: horario.recurso, reemplaza_a: EJEMPLO.reserva.reserva_id, cambio_hasta: null, ...cambios });

// La reserva de antes, una vez que se pasó a otro horario: cancelada, pero con reemplazada_por.
const turnoReemplazado = () => turnoConfirmado({ estado: "cancelada", reemplazada_por: NUEVA_ID, cambio_hasta: null,
  proximo_paso: `Este turno se pasó a otro horario: ahora es la reserva ${NUEVA_ID}, que se ve con el mismo código. No es una cancelación.` });

// Horarios libres del servicio de ejemplo, contados desde hoy: [día, hora, minutos, profesional (0 Dra. Ana, 1 Dr. Luis)].
function horariosLibres({ desde = 0, hasta = 6, reservable = 60, en = [[6, 9, 0, 0], [6, 9, 0, 1], [6, 9, 45, 0], [7, 16, 30, 1]] } = {}) {
  const h = copia(EJEMPLO.horarios);
  const quien = [h.horarios[0].recurso, h.horarios[1].recurso];
  h.negocio.nombre = SONRISAS;
  Object.assign(h, { hoy: enDias(0), desde: enDias(desde), hasta: enDias(hasta), reservable_hasta: enDias(reservable) });
  h.horarios = en.map(([dia, hh, mm, r]) => {
    const inicio = alas(dia, hh, mm);
    return { horario_id: `h1_reprogramar-${dia}-${hh}-${mm}-${r}`, inicio: iso(inicio), fin: iso(inicio + 45 * MINUTO),
      dia_semana: diaDe(inicio), recurso: quien[r] };
  });
  return h;
}

// Lo que ve la persona al abrir el link del negocio (TurnoParaCambiar): el mismo turno de ejemplo.
function turnoParaCambiar(cambios = {}) {
  const inicio = alas(5, 10);
  return { ...copia(EJEMPLO.turno_para_cambiar), negocio: SONRISAS, inicio: iso(inicio), dia_semana: diaDe(inicio), ...cambios };
}

// Como conApi, y además anota la llave de cada pedido (X-Cambio) y todas las direcciones que pidió el navegador.
async function conCambios(contexto, manejar) {
  const pedidos = [];
  pedidos.direcciones = [];
  contexto.on("request", (p) => pedidos.direcciones.push(p.url()));
  await contexto.route("**/api/reservas/**", async (ruta) => {
    const p = ruta.request();
    const url = new URL(p.url());
    const anotado = { metodo: p.method(), ruta: url.pathname.replace("/api/reservas", ""), query: url.search,
      llave: p.headers()["x-cambio"] ?? null, cuerpo: p.postData() ? JSON.parse(p.postData()) : null };
    pedidos.push(anotado);
    const [estado, datos] = await manejar(anotado);
    return ruta.fulfill({ status: estado, contentType: "application/json", body: JSON.stringify(datos) });
  });
  return pedidos;
}

const RUTA_HORARIOS = `/negocios/${NEGOCIO_ID}/horarios`;
const rutaDelCambio = (que = "") => `/negocios/${NEGOCIO_ID}/cambios/${EJEMPLO.reserva.reserva_id}${que}`;
const nadaGuardado = (pagina, secreto) =>
  pagina.evaluate((k) => !JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]).includes(k), secreto);

prueba("reprogramar: desde /turnos se cambia el horario viendo de cuál a cuál, la seña pasa y queda el turno nuevo sin recargar", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  // La primera tanda llega hasta el día 27 (como si la API la hubiera cortado) y el negocio deja reservar a 60 días.
  const libres = horariosLibres({ hasta: 27 });
  const elegido = libres.horarios[2];
  let cambiado = false;
  let cancelado = false;
  const pedidos = await conCambios(contexto, async (p) => {
    if (p.ruta === RUTA_HORARIOS) return [200, p.query.includes("desde=") ? horariosLibres({ desde: 28, hasta: 30, en: [] }) : libres];
    if (p.cuerpo?.codigo !== CODIGO) return [404, { detail: "No existe." }];
    if (p.ruta === `/reservas/${id}/cambio`) {
      cambiado = true;
      return [200, turnoNuevo(elegido)];
    }
    if (p.ruta === `/reservas/${id}/consulta`) return [200, cambiado ? turnoReemplazado() : turnoConfirmado()];
    if (p.ruta === `/reservas/${NUEVA_ID}/cancelacion`) {
      cancelado = true;
      return [200, turnoNuevo(elegido, { estado: "cancelada" })];
    }
    if (p.ruta === `/reservas/${NUEVA_ID}/consulta`) return [200, turnoNuevo(elegido, cancelado ? { estado: "cancelada" } : {})];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByText("Turno confirmado", { exact: true }).waitFor();
  // Dice que es una sola vez y hasta cuándo: lo que manda la API en cambio_hasta, con el nombre del día.
  const limite = alas(4, 10);
  const hasta = await pagina.getByText("Lo podés cambiar una sola vez, hasta el", { exact: false }).innerText();
  controlar(hasta.includes(`hasta el ${diaDe(limite)} ${Number(enDias(4).slice(8))} de `) && hasta.endsWith("a las 10:00."), `dice «${hasta}»`);
  await capturarReprogramar(pagina, "turnos-1-con-cambiar-el-horario.png");
  await pagina.evaluate(() => { window.sinRecargar = true; });

  await pagina.getByRole("button", { name: "Cambiar el horario" }).click();
  const panel = pagina.getByRole("region", { name: "Elegí el horario nuevo" });
  await hora(pagina, "09:45").waitFor();
  // Los horarios son los del mismo servicio, sin el código; y mientras se elige no se ofrece cancelar.
  const pedido = pedidos.find((p) => p.ruta === RUTA_HORARIOS);
  controlar(pedido.metodo === "GET" && pedido.query === `?servicio_id=${EJEMPLO.reserva.servicio.id}`, `pidió los horarios con ${pedido.query}`);
  controlar(!(await pagina.getByRole("button", { name: "Cancelar el turno" }).count()), "ofrece cancelar mientras se elige el horario");
  controlar(JSON.stringify(await panel.locator(".grid button").allInnerTexts()) === JSON.stringify(["09:00", "09:45"]), "no dibuja los horarios como /reservar");
  // Solo los próximos 30 días, aunque el negocio deje reservar más adelante: «Ver más días» pide hasta ahí y no más.
  await panel.getByRole("button", { name: "Ver más días" }).click();
  await panel.getByText("No hay horarios libres", { exact: false }).waitFor();
  const masDias = pedidos.filter((p) => p.ruta === RUTA_HORARIOS)[1];
  controlar(masDias.query === `?servicio_id=${EJEMPLO.reserva.servicio.id}&desde=${enDias(28)}&hasta=${enDias(30)}`, `«Ver más días» pidió ${masDias.query}`);
  controlar(!(await panel.getByRole("button", { name: "Ver más días" }).count()), "ofrece días más allá de los 30");
  await capturarReprogramar(pagina, "turnos-2-elegir-el-horario-nuevo.png");

  // Antes de confirmar: de cuál a cuál, que la seña pasa y que es el único cambio. Todavía no se pidió nada.
  await hora(pagina, "09:45").click();
  const confirmar = pagina.getByRole("group", { name: "Confirmar el cambio" });
  await confirmar.getByText("¿Pasamos tu turno a este horario?").waitFor();
  const texto = (await confirmar.innerText()).replace(/\s+/g, " ");
  controlar(/de \S+ \d+ de \S+, 10:00, con Dra\. Ana → a \S+ \d+ de \S+, 09:45, con Dra\. Ana/i.test(texto), `no dice de cuál a cuál: ${texto}`);
  controlar(texto.toLowerCase().includes(`de ${diaDe(alas(5, 10))} `) && texto.toLowerCase().includes(`a ${elegido.dia_semana} `), `no nombra los días: ${texto}`);
  controlar(texto.includes("Tu seña pasa al turno nuevo: no hay que pagar de nuevo."), "no dice que la seña pasa al turno nuevo");
  controlar(texto.includes("Es tu único cambio"), "no avisa que es el único cambio");
  controlar(!pedidos.some((p) => p.ruta.endsWith("/cambio")), "cambió el turno antes de confirmar");
  await capturarReprogramar(pagina, "turnos-3-confirmar-el-cambio.png");

  await confirmar.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await pagina.getByText("Este turno reemplaza al que tenías antes.").waitFor();
  const cambio = pedidos.find((p) => p.ruta.endsWith("/cambio"));
  controlar(cambio.metodo === "POST" && cambio.ruta === `/reservas/${id}/cambio`, `el cambio fue a ${cambio.ruta}`);
  controlar(JSON.stringify(cambio.cuerpo) === JSON.stringify({ codigo: CODIGO, horario_id: elegido.horario_id }), `mandó ${JSON.stringify(cambio.cuerpo)}`);
  // La página muestra el turno nuevo (otro número, el mismo código) sin recargar, y lo vuelve a pedir a la API.
  await pagina.waitForURL(`${base}/turnos/?r=${NUEVA_ID}`);
  await pagina.getByText("Listo: tu turno pasó a este horario.").waitFor();
  const estado = (await pagina.locator("[role=status]").first().innerText()).replace(/\s+/g, " ");
  controlar(/Turno confirmado/.test(estado) && estado.includes(", 09:45, con Dra. Ana") && estado.includes("La seña de $5.000 está paga."), `el turno nuevo dice: ${estado}`);
  controlar(await pagina.evaluate(() => window.sinRecargar === true), "recargó la página para mostrar el turno nuevo");
  await pagina.waitForFunction(() => window.scrollY === 0);
  const delNuevo = pedidos.filter((p) => p.ruta === `/reservas/${NUEVA_ID}/consulta`);
  controlar(delNuevo.length >= 1 && delNuevo.every((p) => JSON.stringify(p.cuerpo) === JSON.stringify({ codigo: CODIGO })), "no consultó el turno nuevo con el mismo código");
  // Ya usó su cambio: no se ofrece de nuevo. Cancelar y guardar el link, sí, y el link es el del turno nuevo.
  controlar(!(await pagina.getByRole("button", { name: "Cambiar el horario" }).count()), "ofrece cambiar de nuevo");
  controlar(await pagina.getByRole("button", { name: "Cancelar el turno" }).isVisible(), "el turno nuevo no se puede cancelar");
  controlar(await pagina.getByText("Guardá este link para ver o cancelar el turno").isVisible(), "no ofrece guardar el link del turno nuevo");
  // El código no viajó en ninguna dirección: quedó en esta pestaña, ahora también para el número nuevo.
  controlar(!pedidos.direcciones.some((u) => u.includes(CODIGO)), "el código viajó en una dirección");
  controlar(await pagina.evaluate((n) => sessionStorage.getItem(`aparece-reservas-codigo:${n}`), NUEVA_ID) === CODIGO, "el código no quedó para el turno nuevo");
  await capturarReprogramar(pagina, "turnos-4-el-turno-nuevo.png");
  // Al recargar sigue ahí: el número nuevo está en la barra y el código en la pestaña.
  await pagina.reload();
  await pagina.getByText("Este turno reemplaza al que tenías antes.").waitFor();
  // Si después lo cancela sin salir de la página, el «Listo: tu turno pasó…» no queda debajo de «Turno cancelado».
  cambiado = false;
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByRole("button", { name: "Cambiar el horario" }).click();
  await hora(pagina, "09:45").click();
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await pagina.getByText("Listo: tu turno pasó a este horario.").waitFor();
  await pagina.getByRole("button", { name: "Cancelar el turno" }).click();
  await pagina.getByRole("button", { name: "Sí, cancelar" }).click();
  await pagina.getByText("Turno cancelado", { exact: true }).waitFor();
  controlar(!(await pagina.getByText("Listo: tu turno pasó a este horario.").count()), "cancelado, sigue diciendo que el turno pasó a este horario");
});

prueba("reprogramar: si el horario ya no está (409) lo dice, el turno queda como estaba y se elige otro", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  const libres = horariosLibres();
  const respuestas = [[409, { detail: YA_NO_ESTA }], [409, { detail: PASO_EL_PLAZO }]];
  const pedidos = await conCambios(contexto, async (p) => {
    if (p.ruta === RUTA_HORARIOS) return [200, libres];
    if (p.ruta === `/reservas/${id}/cambio`) return respuestas.shift() ?? [200, turnoNuevo(libres.horarios.find((h) => h.horario_id === p.cuerpo.horario_id))];
    if (p.ruta === `/reservas/${NUEVA_ID}/consulta`) return [200, turnoNuevo(libres.horarios[3])];
    return [200, turnoConfirmado()];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByRole("button", { name: "Cambiar el horario" }).click();
  const panel = pagina.getByRole("region", { name: "Elegí el horario nuevo" });
  const cuantos = (ruta) => pedidos.filter((p) => p.ruta === ruta).length;
  await hora(pagina, "09:00").click();
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  // Otra persona lo tomó recién: lo dice a su modo (lo de la API es para un asistente), y trae los horarios de nuevo.
  await panel.getByRole("alert").filter({ hasText: "Ese horario se acaba de ocupar: tu turno quedó como estaba. Elegí otro." }).waitFor();
  controlar(!(await pagina.getByText("pedí los horarios de nuevo", { exact: false }).count()), "le muestra a la persona el texto para agentes");
  await hora(pagina, "09:45").waitFor();
  controlar(cuantos(RUTA_HORARIOS) === 2, "no volvió a pedir los horarios");
  controlar(!(await pagina.getByRole("group", { name: "Confirmar el cambio" }).count()), "sigue ofreciendo confirmar el horario que ya no está");
  controlar(new URL(pagina.url()).search === `?r=${id}`, "cambió de turno sin que el cambio saliera bien");
  await capturarReprogramar(pagina, "turnos-5-el-horario-ya-no-esta.png");
  // Cualquier otro 409 (acá, pasó el plazo) muestra lo que dice la API, tal cual, y deja elegir otro.
  await hora(pagina, "09:45").click();
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await panel.getByRole("alert").filter({ hasText: PASO_EL_PLAZO }).waitFor();
  controlar(!(await panel.getByText("se acaba de ocupar", { exact: false }).count()), "quedó el aviso del intento anterior");
  // Al elegir otro, el aviso se va, y el cambio sale.
  await pagina.getByRole("button", { name: new RegExp(`^${libres.horarios[3].dia_semana.slice(0, 3)}`) }).click();
  await hora(pagina, "16:30").click();
  controlar(!(await panel.getByRole("alert").count()), "el aviso sigue al elegir otro horario");
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await pagina.getByText("Este turno reemplaza al que tenías antes.").waitFor();
  const mandados = pedidos.filter((p) => p.ruta.endsWith("/cambio")).map((p) => p.cuerpo.horario_id);
  controlar(JSON.stringify(mandados) === JSON.stringify([libres.horarios[0], libres.horarios[2], libres.horarios[3]].map((h) => h.horario_id)), `pidió ${mandados}`);
  // «Dejar el turno como está» cierra sin pedir nada.
  const otra = await contexto.newPage();
  await otra.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await otra.getByRole("button", { name: "Cambiar el horario" }).click();
  await hora(otra, "09:00").click();
  await otra.getByRole("button", { name: "Dejar el turno como está" }).click();
  await otra.getByRole("button", { name: "Cambiar el horario" }).waitFor();
  controlar(cuantos(`/reservas/${id}/cambio`) === 3 && await otra.getByRole("button", { name: "Cancelar el turno" }).isVisible(), "dejarlo como está pidió un cambio o escondió «Cancelar»");
});

prueba("reprogramar: un turno que se pasó a otro horario no figura cancelado y lleva al turno nuevo con el mismo código", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  const nuevo = turnoNuevo(horariosLibres().horarios[3]);
  const pedidos = await conCambios(contexto, async (p) => {
    const de = /^\/reservas\/([a-z0-9]+)\/consulta$/.exec(p.ruta)?.[1];
    if (p.cuerpo?.codigo !== CODIGO && p.cuerpo?.telefono !== "221 555-1234") return [404, { detail: "No existe." }];
    if (de === id) return [200, turnoReemplazado()];
    if (de === NUEVA_ID) return [200, p.cuerpo.telefono ? { ...nuevo, cambio_hasta: iso(alas(6, 16, 30)) } : nuevo];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
  await pagina.getByText("Este turno se pasó a otro horario", { exact: true }).waitFor();
  const estado = (await pagina.locator("[role=status]").first().innerText()).replace(/\s+/g, " ");
  controlar(estado.startsWith("Cambió de horario") && estado.includes("No es una cancelación."), `dice: ${estado}`);
  const todo = await pagina.locator("body").innerText();
  controlar(!/cancelado|Reservar otro turno/i.test(todo), "muestra como cancelado un turno que cambió de horario");
  controlar(!(await pagina.getByRole("button", { name: /Cancelar el turno|Cambiar el horario|Copiar el link/ }).count()), "ofrece cancelar, cambiar o guardar el link del turno de antes");
  controlar(await pagina.getByText("Cuándo era").isVisible(), "no aclara que ese horario era el de antes");
  await capturarReprogramar(pagina, "turnos-6-se-paso-a-otro-horario.png");
  await pagina.evaluate(() => { window.sinRecargar = true; });
  await pagina.getByRole("button", { name: "Ver el turno nuevo" }).click();
  await pagina.getByText("Este turno reemplaza al que tenías antes.").waitFor();
  controlar(pagina.url() === `${base}/turnos/?r=${NUEVA_ID}` && await pagina.evaluate(() => window.sinRecargar === true), `quedó en ${pagina.url()} o recargó`);
  controlar(JSON.stringify(pedidos.at(-1)) === JSON.stringify({ metodo: "POST", ruta: `/reservas/${NUEVA_ID}/consulta`, query: "", llave: null, cuerpo: { codigo: CODIGO } }), "no abrió el turno nuevo con el mismo código");
  controlar(await pagina.getByRole("button", { name: "Cancelar el turno" }).isVisible(), "el turno nuevo no se puede cancelar con el mismo código");
  controlar(!pedidos.direcciones.some((u) => u.includes(CODIGO)), "el código viajó en una dirección");
  // Con el teléfono (sin código) también lleva al turno nuevo; ahí se ve, y para cambiarlo o cancelarlo manda al link.
  const conTelefono = await contexto.newPage();
  await conTelefono.goto(`${base}/turnos/?r=${id}`);
  await conTelefono.getByLabel("Teléfono con el que reservaste").fill("221 555-1234");
  await conTelefono.getByRole("button", { name: "Ver el turno" }).click();
  await conTelefono.getByRole("button", { name: "Ver el turno nuevo" }).click();
  await conTelefono.getByText("Este turno reemplaza al que tenías antes.").waitFor();
  controlar(JSON.stringify(pedidos.at(-1).cuerpo) === JSON.stringify({ telefono: "221 555-1234" }) && pedidos.at(-1).ruta === `/reservas/${NUEVA_ID}/consulta`, "no abrió el turno nuevo con el teléfono");
  await conTelefono.getByText("Para cancelar o cambiar el horario, usá el link del mail", { exact: false }).waitFor();
  controlar(!(await conTelefono.getByRole("button", { name: /Cambiar el horario|Cancelar el turno/ }).count()), "sin código ofrece cambiar o cancelar");
});

prueba("reprogramar: sin cambio_hasta (ya lo cambió, pasó el plazo o una API de antes) no se ofrece cambiar el horario", async ({ contexto, base }) => {
  const id = EJEMPLO.reserva.reserva_id;
  const variantes = [turnoConfirmado({ cambio_hasta: null }), reservaEn("confirmada"), reservaEn("retenida", { cambio_hasta: iso(alas(4, 10)) })];
  delete variantes[1].cambio_hasta;
  delete variantes[1].reemplaza_a;
  delete variantes[1].reemplazada_por;
  let cual = 0;
  await conCambios(contexto, async () => [200, variantes[cual]]);
  for (cual = 0; cual < variantes.length; cual++) {
    const pagina = await contexto.newPage();
    await pagina.goto(`${base}/turnos/#r=${id}&c=${CODIGO}`);
    await pagina.getByRole("button", { name: "Cancelar el turno" }).waitFor();
    controlar(!(await pagina.getByRole("button", { name: "Cambiar el horario" }).count()), `ofrece cambiar el horario (variante ${cual})`);
    controlar(!(await pagina.getByText("una sola vez", { exact: false }).count()), `habla del cambio sin poder cambiar (variante ${cual})`);
    await pagina.close();
  }
});

prueba("reprogramar: el link del negocio muestra el turno y, con la seña paga, lo pasa a otro horario y da el link del turno nuevo", async ({ contexto, base }) => {
  const libres = horariosLibres();
  const elegido = libres.horarios[3];
  const pedidos = await conCambios(contexto, async (p) => {
    if (p.ruta === RUTA_HORARIOS) return [200, libres];
    if (p.ruta === `/reservas/${NUEVA_ID}/consulta`) return [200, turnoNuevo(elegido)];
    if (p.llave !== LLAVE_CAMBIO) return [401, { detail: LINK_VIEJO }];
    if (p.ruta === rutaDelCambio() && p.metodo === "GET") return [200, turnoParaCambiar()];
    if (p.ruta === rutaDelCambio() && p.metodo === "POST") return [200, { ...turnoNuevo(elegido), cliente: null, codigo_vale: true }];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(linkDeCambio(base));
  const cuando = `${diaDe(alas(5, 10))} ${Number(enDias(5).slice(8))} de `;
  const titulo = await pagina.getByRole("heading", { level: 1 }).innerText();
  controlar(titulo.startsWith(`${SONRISAS} no va a poder atenderte en tu turno de Limpieza del ${cuando}`) && titulo.endsWith(" a las 10:00"), `el título dice «${titulo}»`);
  await pagina.getByText("con la seña de $5.000 que ya pagaste", { exact: false }).waitFor();
  controlar(await pagina.locator('meta[name="robots"][content*="noindex"]').count(), "la página se puede indexar");
  controlar(await pagina.locator('meta[name="referrer"][content="no-referrer"]').count(), "falta no-referrer");
  // Abrir el link solo mira el turno: un pedido, con la llave en X-Cambio, y nada cambió.
  await pagina.waitForTimeout(300);
  controlar(JSON.stringify(pedidos) === JSON.stringify([{ metodo: "GET", ruta: rutaDelCambio(), query: "", llave: LLAVE_CAMBIO, cuerpo: null }]), `al abrir pidió ${JSON.stringify(pedidos)}`);
  await capturarReprogramar(pagina, "cambiar-1-el-negocio-no-puede.png");

  await pagina.getByRole("button", { name: "Elegir otro horario" }).click();
  const panel = pagina.getByRole("region", { name: "Elegí el horario nuevo" });
  await hora(pagina, "09:00").waitFor();
  // Los horarios son los del mismo servicio y se piden sin la llave.
  const horarios = pedidos.find((p) => p.ruta === RUTA_HORARIOS);
  controlar(horarios.query === `?servicio_id=${EJEMPLO.turno_para_cambiar.servicio_id}` && horarios.llave === null, `pidió los horarios con ${horarios.query} y llave ${horarios.llave}`);
  await pagina.getByRole("button", { name: "Dr. Luis" }).click();
  await pagina.getByRole("button", { name: new RegExp(`^${elegido.dia_semana.slice(0, 3)}`) }).click();
  await capturarReprogramar(pagina, "cambiar-2-elegir-otro-horario.png");
  await hora(pagina, "16:30").click();
  const confirmar = pagina.getByRole("group", { name: "Confirmar el cambio" });
  const texto = (await confirmar.innerText()).replace(/\s+/g, " ");
  controlar(/de \S+ \d+ de \S+, 10:00, con Dra\. Ana → a \S+ \d+ de \S+, 16:30, con Dr\. Luis/i.test(texto), `no dice de cuál a cuál: ${texto}`);
  controlar(texto.includes("Tu seña pasa al turno nuevo: no hay que pagar de nuevo."), "no dice que la seña pasa al turno nuevo");
  // Con el link del negocio no gasta su cambio: no se le dice que es el único.
  controlar(!texto.includes("único cambio"), "dice que gasta su único cambio");
  controlar(pedidos.every((p) => p.metodo === "GET"), "cambió el turno antes de confirmar");
  await capturarReprogramar(pagina, "cambiar-3-confirmar-el-cambio.png");

  await confirmar.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await pagina.getByRole("heading", { name: "Listo: tu turno pasó a otro horario" }).waitFor();
  const cambio = pedidos.find((p) => p.metodo === "POST");
  controlar(cambio.ruta === rutaDelCambio() && cambio.llave === LLAVE_CAMBIO, `el cambio fue a ${cambio.ruta} con la llave ${cambio.llave}`);
  // El código para ver y cancelar el turno nuevo lo arma la página, al azar, como al reservar.
  const codigo = cambio.cuerpo.codigo;
  controlar(JSON.stringify(Object.keys(cambio.cuerpo)) === JSON.stringify(["horario_id", "codigo"]) && cambio.cuerpo.horario_id === elegido.horario_id, `mandó ${JSON.stringify(Object.keys(cambio.cuerpo))}`);
  controlar(/^[A-Za-z0-9_-]{32}$/.test(codigo) && new Set(codigo).size >= 12 && codigo !== CODIGO, "no mandó un código nuevo de 32 caracteres");
  const listo = (await pagina.locator("[role=status]").first().innerText()).replace(/\s+/g, " ");
  controlar(listo.startsWith("Confirmado") && listo.includes(`Limpieza: ${elegido.dia_semana} `) && listo.includes(", 16:30, con Dr. Luis."), `el turno nuevo dice: ${listo}`);
  controlar(listo.includes("Tu seña de $5.000 pasó al turno nuevo: no hay que pagar de nuevo."), "no dice que la seña pasó");
  const link = pagina.getByRole("link", { name: "Ver el turno nuevo" });
  controlar(await link.getAttribute("href") === `/turnos/#r=${NUEVA_ID}&c=${codigo}`, `el link lleva a ${await link.getAttribute("href")}`);
  await capturarReprogramar(pagina, "cambiar-4-el-turno-nuevo.png");
  // La llave fue solo en X-Cambio y solo a los cambios de ese turno: ni en una dirección, ni guardada, ni en el link nuevo.
  controlar(pedidos.every((p) => (p.llave === LLAVE_CAMBIO) === p.ruta.startsWith(rutaDelCambio())), "la llave fue a otra ruta, o faltó");
  controlar(!pedidos.direcciones.some((u) => u.includes(LLAVE_CAMBIO) || u.includes(codigo)), "la llave o el código viajaron en una dirección");
  controlar(await nadaGuardado(pagina, LLAVE_CAMBIO), "la llave quedó guardada");
  controlar(!(await pagina.content()).includes(LLAVE_CAMBIO), "la llave quedó escrita en la página");
  // El link lleva al turno nuevo, que se abre con ese código (y la barra queda sin él).
  await link.click();
  await pagina.getByText("Este turno reemplaza al que tenías antes.").waitFor();
  controlar(pagina.url() === `${base}/turnos/?r=${NUEVA_ID}`, `quedó en ${pagina.url()}`);
  controlar(JSON.stringify(pedidos.at(-1).cuerpo) === JSON.stringify({ codigo }) && pedidos.at(-1).llave === null, "no abrió el turno nuevo con el código que armó la página");
  controlar(await pagina.getByRole("button", { name: "Cancelar el turno" }).isVisible(), "el turno nuevo no se puede cancelar");
  controlar(await nadaGuardado(pagina, LLAVE_CAMBIO), "la llave quedó guardada después de ir al turno");
});

prueba("reprogramar: con el link del negocio, si el código no quedó registrado no muestra el link y dice que se ve con el número y el teléfono", async ({ contexto, base }) => {
  const libres = horariosLibres();
  const respuestas = [[409, { detail: YA_NO_ESTA }]];
  const pedidos = await conCambios(contexto, async (p) => {
    if (p.ruta === RUTA_HORARIOS) return [200, libres];
    if (p.metodo === "GET") return [200, turnoParaCambiar({ sena_pagada: false })];
    return respuestas.shift() ?? [200, { ...turnoNuevo(libres.horarios[2], { sena_pagada: false }), ya_existia: true, codigo_vale: false }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(linkDeCambio(base));
  await pagina.getByRole("button", { name: "Elegir otro horario" }).click();
  // Sin seña paga no se habla de seña.
  controlar(!(await pagina.getByText("seña", { exact: false }).count()), "habla de la seña sin seña paga");
  await hora(pagina, "09:00").click();
  controlar(!(await pagina.getByText("seña", { exact: false }).count()), "al confirmar habla de la seña sin seña paga");
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  // 409: el link sigue sirviendo y se elige otro.
  await pagina.getByRole("alert").filter({ hasText: "Ese horario se acaba de ocupar: tu turno quedó como estaba. Elegí otro." }).waitFor();
  await hora(pagina, "09:45").click();
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await pagina.getByRole("heading", { name: "Listo: tu turno pasó a otro horario" }).waitFor();
  const codigos = pedidos.filter((p) => p.metodo === "POST").map((p) => p.cuerpo.codigo);
  controlar(codigos.length === 2 && codigos[0] !== codigos[1], "reusó el código de un horario para otro");
  await pagina.getByText("Para ver el turno nuevo, usá este número de reserva y el teléfono con el que reservaste.").waitFor();
  await pagina.getByText(`Reserva número ${NUEVA_ID}`).waitFor();
  const link = pagina.getByRole("link", { name: "Ver el turno con mi teléfono" });
  controlar(await link.getAttribute("href") === `/turnos/?r=${NUEVA_ID}`, `el link lleva a ${await link.getAttribute("href")}`);
  controlar(!(await pagina.getByRole("link", { name: "Ver el turno nuevo" }).count()), "muestra el link con un código que no sirve");
  controlar(!(await pagina.content()).includes(codigos[1]) && await nadaGuardado(pagina, codigos[1]), "dejó escrito o guardado un código que no sirve");
});

prueba("reprogramar: con el link del negocio se cancela; con la seña paga dice que la devuelve el negocio desde su Mercado Pago, sin plazos", async ({ contexto, base }) => {
  let conSena = true;
  const pedidos = await conCambios(contexto, async (p) => {
    if (p.llave !== LLAVE_CAMBIO) return [401, { detail: LINK_VIEJO }];
    if (p.ruta === rutaDelCambio() && p.metodo === "GET") return [200, turnoParaCambiar({ sena_pagada: conSena })];
    if (p.ruta === rutaDelCambio("/cancelacion") && p.metodo === "POST") return [200, turnoConfirmado({ estado: "cancelada", cambio_hasta: null, cliente: null })];
    return [404, { detail: "No existe." }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(linkDeCambio(base));
  await pagina.getByRole("button", { name: "Cancelar el turno" }).click();
  const pregunta = pagina.getByRole("group", { name: "Cancelar el turno" });
  await pregunta.getByText("¿Seguro que querés cancelar el turno?").waitFor();
  const devolucion = `${SONRISAS} te va a devolver la seña de $5.000. La devuelve el negocio, desde su Mercado Pago.`;
  await pregunta.getByText(devolucion).waitFor();
  controlar(pedidos.length === 1, "canceló antes de confirmar");
  await capturarReprogramar(pagina, "cambiar-5-cancelar-con-la-sena-paga.png");
  // «No, volver» no cancela nada.
  await pregunta.getByRole("button", { name: "No, volver" }).click();
  await pagina.getByRole("button", { name: "Elegir otro horario" }).waitFor();
  controlar(pedidos.length === 1, "«No, volver» pidió algo");
  await pagina.getByRole("button", { name: "Cancelar el turno" }).click();
  await pregunta.getByRole("button", { name: "Sí, cancelar" }).click();
  await pagina.getByRole("heading", { name: "Turno cancelado" }).waitFor();
  controlar(JSON.stringify(pedidos.at(-1)) === JSON.stringify({ metodo: "POST", ruta: rutaDelCambio("/cancelacion"), query: "", llave: LLAVE_CAMBIO, cuerpo: null }), `canceló con ${JSON.stringify(pedidos.at(-1))}`);
  await pagina.getByText(devolucion).waitFor();
  const todo = await pagina.locator("main").innerText();
  controlar(!/\d+\s*(d[ií]as|horas|hs)\b|h[aá]biles|autom[aá]tic/i.test(todo), `promete un plazo de devolución: ${todo}`);
  controlar(!(await pagina.getByRole("button", { name: /Elegir otro horario|Cancelar el turno/ }).count()), "después de cancelar sigue ofreciendo cambiar o cancelar");
  controlar(await pagina.getByRole("link", { name: "Reservar otro turno" }).getAttribute("href") === `/reservar/?n=${NEGOCIO_ID}`, "no lleva a reservar en el mismo negocio");
  controlar(!pedidos.direcciones.some((u) => u.includes(LLAVE_CAMBIO)) && await nadaGuardado(pagina, LLAVE_CAMBIO), "la llave viajó en una dirección o quedó guardada");
  await capturarReprogramar(pagina, "cambiar-6-cancelado-con-la-sena-paga.png");
  // Sin seña paga, no se habla de devolver nada.
  conSena = false;
  const sinSena = await contexto.newPage();
  await sinSena.goto(linkDeCambio(base));
  await sinSena.getByRole("button", { name: "Cancelar el turno" }).click();
  await sinSena.getByRole("button", { name: "Sí, cancelar" }).click();
  await sinSena.getByRole("heading", { name: "Turno cancelado" }).waitFor();
  controlar(!/seña|Mercado Pago/i.test(await sinSena.locator("main").innerText()), "habla de devolver una seña que no se pagó");
});

prueba("reprogramar: link del negocio vencido o usado (401) muestra lo que dice la API; cortado, no pide nada", async ({ contexto, base }) => {
  let vale = false;
  const pedidos = await conCambios(contexto, async (p) => {
    if (p.ruta === RUTA_HORARIOS) return [200, horariosLibres()];
    if (!vale || p.metodo === "POST") return [401, { detail: LINK_VIEJO }];
    return [200, turnoParaCambiar()];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(linkDeCambio(base));
  await pagina.getByText(LINK_VIEJO).waitFor();
  controlar(!(await pagina.getByRole("button").count()), "con el link vencido ofrece algo para tocar");
  controlar(!/Limpieza|Sonrisas/.test(await pagina.locator("main").innerText()), "con el link vencido muestra algo del turno");
  controlar(pedidos.length === 1 && pedidos[0].llave === LLAVE_CAMBIO, "no preguntó una sola vez, con la llave");
  await capturarReprogramar(pagina, "cambiar-7-link-vencido.png");
  // El link se usó mientras la página estaba abierta: al confirmar (o al cancelar), lo mismo.
  vale = true;
  for (const camino of ["cambiar", "cancelar"]) {
    const abierta = await contexto.newPage();
    await abierta.goto(linkDeCambio(base));
    if (camino === "cambiar") {
      await abierta.getByRole("button", { name: "Elegir otro horario" }).click();
      await hora(abierta, "09:00").click();
      await abierta.getByRole("button", { name: "Sí, cambiar el turno" }).click();
    } else {
      await abierta.getByRole("button", { name: "Cancelar el turno" }).click();
      await abierta.getByRole("button", { name: "Sí, cancelar" }).click();
    }
    await abierta.getByText(LINK_VIEJO).waitFor();
    controlar(!(await abierta.getByRole("button").count()), `después del 401 al ${camino} sigue ofreciendo algo`);
    await abierta.close();
  }
  // Sin la llave, con una de otro largo o sin el número: no se le pregunta nada a la API.
  const antes = pedidos.length;
  for (const link of [linkDeCambio(base, ""), linkDeCambio(base, LLAVE_CAMBIO.slice(1)), linkDeCambio(base, `${LLAVE_CAMBIO}&x=1`),
    `${base}/turnos/cambiar/?n=${NEGOCIO_ID}#t=${LLAVE_CAMBIO}`, `${base}/turnos/cambiar/?n=${NEGOCIO_ID}&r=a%2Fb#t=${LLAVE_CAMBIO}`,
    // La llave en la dirección (y no después de «#») no se lee: no se manda.
    `${base}/turnos/cambiar/?n=${NEGOCIO_ID}&r=${EJEMPLO.reserva.reserva_id}&t=${LLAVE_CAMBIO}`]) {
    const cortado = await contexto.newPage();
    await cortado.goto(link);
    await cortado.getByText("A este link le falta una parte").waitFor();
    await cortado.close();
  }
  controlar(pedidos.length === antes, "con el link cortado le preguntó algo a la API");
});

prueba("reprogramar: el link de un negocio de demostración lo dice y el turno nuevo es de prueba, nunca «Confirmado»", async ({ contexto, base }) => {
  const libres = horariosLibres();
  const demo = (r) => ({ ...r, negocio: { ...r.negocio, nombre: "Consultorio Demo", demo: true },
    avisos: ["Negocio de demostración: los datos y los horarios son inventados, para probar."] });
  await conCambios(contexto, async (p) => {
    if (p.ruta === RUTA_HORARIOS) return [200, { ...libres, negocio: { ...libres.negocio, nombre: "Consultorio Demo", demo: true } }];
    if (p.metodo === "GET") return [200, turnoParaCambiar({ negocio: "Consultorio Demo", demo: true })];
    return [200, { ...demo(turnoNuevo(libres.horarios[0])), codigo_vale: true }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(linkDeCambio(base));
  await pagina.getByRole("note").filter({ hasText: "Negocio de demostración: los datos son inventados." }).waitFor();
  await pagina.getByRole("button", { name: "Elegir otro horario" }).click();
  await hora(pagina, "09:00").click();
  await pagina.getByRole("note").filter({ hasText: "Negocio de demostración" }).waitFor();
  await pagina.getByRole("button", { name: "Sí, cambiar el turno" }).click();
  await pagina.getByRole("heading", { name: "Listo: tu turno pasó a otro horario" }).waitFor();
  await pagina.getByRole("note").filter({ hasText: "Negocio de demostración" }).waitFor();
  const estado = await pagina.locator("[role=status]").first().innerText();
  controlar(estado.startsWith("De prueba") && !/confirmad/i.test(await pagina.locator("main").innerText()), `en el demo dice: ${estado}`);
});


// --- Reprogramar: el dueño ---
// En su agenda: «Avisar por WhatsApp» en el turno que hay que mover y «Devolver la seña» cuando la persona canceló.

prueba("reprogramar, el dueño: avisa por WhatsApp de a un turno sin ver el teléfono ni el link, y marca la seña que ya devolvió", async ({ contexto, base }) => {
  const id = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const LLAVE = "Rp7-_".repeat(8) + "abc";
  const porMover = (cambios = {}) => ({ reserva_id: id, dia: mananaAr, hora: "09:00", hora_fin: "09:45", servicio: "Limpieza",
    profesional: "Dra. Ana Demo", inicial: "J.", estado: "confirmada", eleccion: "mover", otros: [], ...cambios });
  let avisados = [];
  let devoluciones = [{ pago_id: "9f8e7d6c5b4a39281706f5e4d3c2b1a0", reserva_id: id.replace("a1", "b2"), monto: 5000,
    texto: "Devolver la seña de $5.000", por_que: "Pagó dos veces: devolvé una sola.", dia: mananaAr, hora: "11:00",
    servicio: "Limpieza", inicial: "M." }];
  const agenda = (conLlave) => ({
    ...agendaDe({ demo: false, conClave: true, turnos: [turnoDe({ reserva_id: id })] }),
    por_mover: [porMover(), porMover({ reserva_id: id.replace("a1", "c3"), hora: "10:00", hora_fin: "10:45", estado: "retenida" })],
    cambios_avisados: avisados, devoluciones, para_ocupar: conLlave ? agendaDe({ conClave: true }).para_ocupar : null,
  });
  const pedidos = await conAgenda(contexto, async (p) => {
    if (p.metodo === "POST" && p.ruta.endsWith("/hecha")) {
      devoluciones = [];
      return [200, { devoluciones }];
    }
    return [200, agenda(!!p.llave)];
  });
  // La API de verdad redirige a wa.me (lo prueba test_reprogramar.py). Acá se anota lo que mandó el formulario.
  const formularios = [];
  await contexto.route("**/aviso-de-cambio", async (ruta) => {
    const p = ruta.request();
    formularios.push({ metodo: p.method(), url: p.url(), cuerpo: p.postData(), referer: p.headers().referer ?? null });
    avisados = [id];
    return ruta.fulfill({ status: 200, contentType: "text/html", body: "Hola Juana, 5491155551234 /turnos/cambiar/#t=secreto" });
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${LLAVE}`);
  const boton = pagina.getByRole("button", { name: "Avisar por WhatsApp" });
  await boton.waitFor();
  // Uno solo: el que está pagando la seña todavía no es un turno confirmado, y no hay un «avisar a todos».
  controlar(await boton.count() === 1, `botones de avisar: ${await boton.count()}`);
  await pagina.getByText("Una seña para devolver").waitFor();
  await pagina.getByText("Devolver la seña de $5.000").waitFor();
  await pagina.getByText("Pagó dos veces: devolvé una sola.").waitFor();
  await capturarReprogramar(pagina, "dueno-1-avisar-y-devolver.png");
  const [otra] = await Promise.all([contexto.waitForEvent("page"), boton.click()]);
  await otra.waitForLoadState();
  controlar(await otra.evaluate(() => window.opener) === null, "la pestaña de WhatsApp puede tocar la agenda");
  const [f] = formularios;
  controlar(formularios.length === 1 && f.metodo === "POST" && f.cuerpo === `llave=${LLAVE}` && !f.url.includes(LLAVE)
    && f.url.endsWith(`/api/reservas/negocios/estetica-real/agenda/reservas/${id}/aviso-de-cambio`), JSON.stringify(f));
  controlar(!f.referer, `mandó de dónde venía: ${f.referer}`);
  await otra.close();
  await pagina.bringToFront();
  await pagina.getByRole("button", { name: "Avisar de nuevo" }).waitFor({ timeout: 20000 });
  await pagina.getByText("Si avisás de nuevo, el link anterior deja de andar.", { exact: false }).waitFor();
  controlar(!/5555|Juana|secreto/.test(await pagina.content()), "el teléfono, el nombre o el link de la persona quedaron en la agenda");
  // La seña: la devuelve él desde su Mercado Pago; acá solo la marca.
  await pagina.getByRole("button", { name: "Ya la devolví" }).click();
  await pagina.getByText("Listo: quedó marcada como devuelta.").waitFor();
  await pagina.getByText("Una seña para devolver").waitFor({ state: "detached" });
  const marcas = pedidos.filter((p) => p.metodo === "POST");
  controlar(marcas.length === 1 && marcas[0].llave === LLAVE && !marcas[0].clave
    && marcas[0].ruta === "/api/reservas/negocios/estetica-real/agenda/devoluciones/9f8e7d6c5b4a39281706f5e4d3c2b1a0/hecha",
    `marcó: ${JSON.stringify(marcas)}`);
  await capturarReprogramar(pagina, "dueno-2-avisado.png");
  // Con la clave del panel (Aparecé) se ve lo pendiente, pero ni se avisa ni se marca: es del dueño.
  devoluciones = [{ pago_id: "9f8e7d6c5b4a39281706f5e4d3c2b1a0", reserva_id: id, monto: 5000, texto: "Devolver la seña de $5.000",
    dia: mananaAr, hora: "11:00", servicio: "Limpieza", inicial: "M." }];
  const panel = await contexto.newPage();
  await panel.addInitScript((c) => sessionStorage.setItem("aparece-agenda-clave", c), CLAVE_PANEL);
  await panel.goto(`${base}/reservar/agenda/?n=estetica-real`);
  await panel.getByText("Devolver la seña de $5.000").waitFor();
  controlar(!(await panel.getByRole("button", { name: /Avisar|Ya la devolví/ }).count()), "con la clave del panel deja avisar o marcar");
});

prueba("la agenda del dueño: cancelar un turno con la seña paga deja anotado que la tiene que devolver, y dice si no entra todo", async ({ contexto, base }) => {
  const id = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4";
  const turno = turnoDe({ reserva_id: id, sena: 5000, sena_pagada: true });
  const bloqueo = { id: "d".repeat(32), dia: enDias(5), hora: "10:00", hora_fin: "10:30", profesional: "Dra. Ana Demo", rotulo: null };
  let cancelado = false;
  let hayMas = true;
  let politica = true; // la canceló antes la persona: la pantalla todavía no se enteró, y no hay nada que devolver
  await conAgenda(contexto, async (p) => {
    if (p.metodo === "POST" && p.ruta.endsWith("/cancelacion")) {
      cancelado = true;
      return [200, { ...turno, estado: "cancelada" }];
    }
    return [200, { ...agendaDe({ demo: false, conClave: true, turnos: [cancelado ? { ...turno, estado: "cancelada" } : turno], bloqueos: [bloqueo] }),
      hay_mas: hayMas, devoluciones: cancelado && !politica ? [{ pago_id: "e".repeat(32), reserva_id: id, monto: 5000, texto: "Devolver la seña de $5.000",
        por_que: "El turno se canceló.", dia: mananaAr, hora: "09:00", servicio: "Limpieza", inicial: "J." }] : [] }];
  });
  const pagina = await contexto.newPage();
  await pagina.goto(`${base}/reservar/agenda/?n=estetica-real#k=${"Rp7-_".repeat(8)}abc`);
  await pagina.getByRole("region", { name: "Más adelante" }).getByText("Tenés más de lo que entra en esta lista", { exact: false }).waitFor();
  controlar(!(await pagina.getByText("para devolver", { exact: false }).count()), "pide devolver una seña de un turno en pie");
  hayMas = false;
  await pagina.getByText("Más opciones").click();
  pagina.once("dialog", (d) => d.accept());
  await pagina.getByRole("button", { name: "Cancelar" }).click();
  await pagina.getByText("Turno cancelado.", { exact: true }).waitFor();
  controlar(!(await pagina.getByText("devolver", { exact: false }).count()), "pide devolver una seña que no quedó anotada");
  cancelado = politica = false;
  await pagina.reload();
  await pagina.getByText("Más opciones").click();
  pagina.once("dialog", (d) => d.accept());
  await pagina.getByRole("button", { name: "Cancelar" }).click();
  await pagina.getByText("Turno cancelado. Falta devolver la seña: quedó anotada arriba.").waitFor();
  const senas = pagina.getByRole("region", { name: "Una seña para devolver" });
  await senas.getByText("El turno se canceló.").waitFor();
  await senas.getByRole("button", { name: "Ya la devolví" }).waitFor();
  controlar(!(await pagina.getByText("Tenés más de lo que entra", { exact: false }).count()), "entra todo y dice que hay más");
});

// El recorrido completo con el Consultorio Demo, contra la API de verdad (sin interceptar nada): las vacaciones de un
// profesional, un turno que hay que mover, el aviso por WhatsApp y la persona que lo pasa a otro día. Al final deja la demo
// como nueva. Corre con API_LOCAL y CLAVE_PANEL, y la API con RESERVAS_WEB_URL=http://localhost:3000.
const RECORRIDO_DEMO = "de punta a punta con la API local: vacaciones de un profesional, un turno que hay que mover y la persona que lo pasa a otro día";
if (API_LOCAL && process.env.CLAVE_PANEL) {
  prueba(RECORRIDO_DEMO, async ({ contexto }) => {
    const web = await servir(3000, "localhost");
    try {
      await deVacacionesAOtroDia(contexto, "http://localhost:3000");
    } finally {
      web.closeAllConnections?.();
      await new Promise((listo) => web.close(listo));
    }
  });
} else console.log(`— Sin API_LOCAL y CLAVE_PANEL no corre: ${RECORRIDO_DEMO}`);

async function deVacacionesAOtroDia(contexto, base) {
  const api = `${API_LOCAL}/api/reservas`;
  const demo = "consultorio-demo";
  const pedir = contexto.request;
  const bien = async (r, que) => {
    if (!r.ok()) throw new Error(`${que}: ${r.status()} ${await r.text()}`);
    return r.json();
  };
  // El link del dueño (lo saca Aparecé con la clave) y la demo limpia antes de empezar.
  const { llave } = await bien(await pedir.post(`${api}/admin/negocios/${demo}/agenda/link`, { headers: { "X-Clave": process.env.CLAVE_PANEL } }), "el link del dueño");
  const dueno = { "X-Agenda": llave };
  await bien(await pedir.post(`${api}/negocios/${demo}/agenda/demo/reinicio`, { headers: dueno }), "dejar la demo como nueva");
  try {
    // Una persona reserva una limpieza con el Dr. Luis, de acá a unos días (sin seña: queda confirmada).
    const dia = (n) => new Date(Date.now() + n * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
    const libres = await bien(await pedir.get(`${api}/negocios/${demo}/horarios?servicio_id=demo-limpieza&desde=${dia(3)}&hasta=${dia(12)}`), "los horarios");
    const elegido = libres.horarios.find((h) => h.recurso.id === "demo-dr-luis");
    if (!elegido) throw new Error("el Dr. Luis Demo no tiene horarios en los próximos días");
    const reserva = await bien(await pedir.post(`${api}/reservas`, { data: { horario_id: elegido.horario_id, nombre: "Juana Prueba", telefono: "11 5555-0001" } }), "reservar");
    controlar(reserva.estado === "confirmada", `la reserva quedó ${reserva.estado}`);
    const diaDelTurno = elegido.inicio.slice(0, 10);
    const horaDelTurno = elegido.inicio.slice(11, 16);

    // El dueño carga las vacaciones del Dr. Luis ese día: ve el turno antes de guardar y lo deja para mover.
    const pagina = await contexto.newPage();
    await pagina.goto(`${base}/reservar/agenda/ausencias/?n=${demo}#k=${llave}`);
    const cargar = pagina.getByRole("region", { name: "Cargar una ausencia" });
    await cargar.getByRole("group", { name: "Quién no atiende" }).getByRole("button", { name: "Dr. Luis Demo" }).click();
    await cargar.getByLabel("Desde", { exact: true }).fill(diaDelTurno);
    await cargar.getByLabel(/^Hasta/).fill(diaDelTurno);
    await cargar.getByRole("group", { name: "Rótulo" }).getByRole("button", { name: "Vacaciones" }).click();
    await cargar.getByRole("button", { name: "Ver el resumen", exact: true }).click();
    await cargar.getByRole("heading", { name: "Hay 1 turno ya dado" }).waitFor();
    controlar(await cargar.getByRole("listitem").filter({ hasText: `${horaDelTurno} a` }).count() === 1, "la vista previa no muestra el turno");
    controlar(await cargar.getByRole("button", { name: "Hay que moverlo", pressed: true }).count() === 1, "sin elegir, no queda para mover");
    await cargar.getByRole("button", { name: "Guardar", exact: true }).click();
    await pagina.getByRole("region", { name: "Hay que moverlos" }).getByText(`${horaDelTurno} a`, { exact: false }).waitFor();
    // Nada se canceló: el turno sigue confirmado, y ese día el Dr. Luis ya no se ofrece.
    const sigue = await bien(await pedir.post(`${api}/reservas/${reserva.reserva_id}/consulta`, { data: { telefono: "11 5555-0001" } }), "ver la reserva");
    controlar(sigue.estado === "confirmada", `cargar la ausencia dejó el turno ${sigue.estado}`);
    const despues = await bien(await pedir.get(`${api}/negocios/${demo}/horarios?servicio_id=demo-limpieza&desde=${diaDelTurno}&hasta=${diaDelTurno}`), "los horarios de ese día");
    controlar(despues.horarios.every((h) => h.recurso.id !== "demo-dr-luis"), "el Dr. Luis sigue ofreciendo horarios en sus vacaciones");
    controlar(!JSON.stringify(despues).toLowerCase().includes("vacaciones"), "la respuesta pública dice por qué no atiende");

    // En su agenda, el turno está arriba de todo con «Avisar por WhatsApp».
    await pagina.goto(`${base}/reservar/agenda/?n=${demo}#k=${llave}`);
    await pagina.getByRole("region", { name: "Hay que moverlos" }).getByRole("button", { name: "Avisar por WhatsApp" }).waitFor();
    // El botón manda un formulario y la API contesta con la redirección a WhatsApp. La prueba no sale a wa.me: pide lo
    // mismo sin seguir la redirección y lee el mensaje que quedaría escrito.
    const aviso = await pedir.post(`${api}/negocios/${demo}/agenda/reservas/${reserva.reserva_id}/aviso-de-cambio`, { form: { llave }, maxRedirects: 0 });
    controlar(aviso.status() === 303, `el aviso respondió ${aviso.status()}`);
    const destino = new URL(aviso.headers().location);
    const mensaje = destino.searchParams.get("text") ?? "";
    // En un demo va sin número y con un nombre inventado: nunca el de quien probó.
    controlar(destino.hostname === "wa.me" && destino.pathname === "/" && !mensaje.includes("Juana") && !/5555/.test(aviso.headers().location), `el aviso del demo: ${aviso.headers().location}`);
    const link = mensaje.split(/\s+/).find((parte) => parte.startsWith(`${base}/turnos/cambiar/`));
    controlar(!!link, `el mensaje no trae el link para cambiar: ${mensaje}`);

    // La persona abre el link, elige otro horario y confirma.
    const persona = await contexto.newPage();
    await persona.goto(link);
    await persona.getByRole("heading", { level: 1, name: /Consultorio Demo no va a poder atenderte en tu turno de Limpieza/ }).waitFor();
    await persona.getByRole("button", { name: "Elegir otro horario" }).click();
    const horas = persona.getByRole("region", { name: "Elegí el horario nuevo" }).getByRole("button", { name: /^\d\d:\d\d,/ });
    await horas.first().waitFor();
    await horas.first().click();
    await persona.getByRole("group", { name: "Confirmar el cambio" }).getByRole("button", { name: "Sí, cambiar el turno" }).click();
    await persona.getByRole("heading", { name: "Listo: tu turno pasó a otro horario" }).waitFor();

    // Quedó un solo turno vivo, en otro horario, y la reserva de antes dice a cuál pasó (no «cancelada» a secas).
    const vieja = await bien(await pedir.post(`${api}/reservas/${reserva.reserva_id}/consulta`, { data: { telefono: "11 5555-0001" } }), "ver la reserva de antes");
    controlar(vieja.estado === "cancelada" && !!vieja.reemplazada_por, `la reserva de antes: ${vieja.estado}, reemplazada_por ${vieja.reemplazada_por}`);
    const nueva = await bien(await pedir.post(`${api}/reservas/${vieja.reemplazada_por}/consulta`, { data: { telefono: "11 5555-0001" } }), "ver el turno nuevo");
    controlar(nueva.estado === "confirmada" && nueva.reemplaza_a === reserva.reserva_id && nueva.inicio !== reserva.inicio, `el turno nuevo: ${JSON.stringify([nueva.estado, nueva.reemplaza_a, nueva.inicio])}`);
    // El link es de un solo uso.
    const otraVez = await contexto.newPage();
    await otraVez.goto(link);
    await otraVez.getByRole("heading", { name: "Este link no se puede usar" }).waitFor();
    // Y en la agenda del dueño ya no hay nada para mover.
    await pagina.reload();
    await pagina.getByRole("heading", { level: 1, name: "Consultorio Demo" }).waitFor();
    controlar(!(await pagina.getByRole("region", { name: "Hay que moverlos" }).count()), "el turno sigue para mover después del cambio");
  } finally {
    // El Consultorio Demo queda como nuevo: sin la reserva de prueba ni las vacaciones.
    await pedir.post(`${api}/negocios/${demo}/agenda/demo/reinicio`, { headers: dueno });
  }
}

// --- Correr ---

const { chromium, devices } = await cargarPlaywright();
const servidor = await servir();
const base = `http://127.0.0.1:${servidor.address().port}`;
const navegador = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
const celular = { ...(devices["Pixel 7"] ?? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }) };
if (process.env.CAPTURAS_TURNERA || process.env.CAPTURAS_AUSENCIAS || process.env.CAPTURAS_REPROGRAMAR) Object.assign(celular, { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
let fallas = 0;
// SOLO=texto corre solo las pruebas cuyo nombre lo incluye.
// PARTE=1/3 corre una de cada tres: con tres terminales (1/3, 2/3 y 3/3) corren todas a la vez, y ninguna dos veces.
const [parte, partes] = (process.env.PARTE ?? "1/1").split("/").map(Number);
const elegidas = pruebas
  .filter((p) => !process.env.SOLO || p.nombre.includes(process.env.SOLO))
  .filter((p) => !process.env.DOMINIO || p.nombre.startsWith("dominio propio"))
  .filter((_, i) => i % partes === parte - 1);
for (const { nombre, fn } of elegidas) {
  const contexto = await navegador.newContext({ ...celular, locale: "es-AR" });
  contexto.setDefaultTimeout(15000);
  try {
    await fn({ contexto, base });
    console.log(`ok     ${nombre}`);
  } catch (e) {
    fallas += 1;
    // Con DETALLE=1, el error entero (qué se esperaba y en qué línea).
    console.log(`FALLA  ${nombre}\n       ${process.env.DETALLE ? e.stack : e.message.split("\n")[0]}`);
  } finally {
    await contexto.close();
  }
}
await navegador.close();
servidor.close();
console.log(fallas ? `\n${fallas} de ${elegidas.length} fallaron` : `\nLas ${elegidas.length} pasaron`);
process.exit(fallas ? 1 : 0);
