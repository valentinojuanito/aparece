// Prueba de la portada ya compilada (out/) en un Chromium de verdad: lo que cambia al tocar, a dónde lleva cada botón,
// lo que la portada no puede decir, y que no haya errores en la consola ni scroll horizontal. No abre la red: sirve out/
// desde acá y corta cualquier pedido a otro lado. Es .mjs a propósito: fuera del tsconfig, para no romper npm run build.
//
// Uso (desde web/, después de npm run build, con las mismas variables que la compilación):
//   node --experimental-strip-types scripts/probar-portada.mjs
// Playwright no está en package.json: se usa el que haya instalado (npm i --no-save playwright, o PLAYWRIGHT=/ruta).
// Chromium: el de Playwright, o el de CHROMIUM=/ruta/al/ejecutable.
//
// Con RESERVAS_WEB_URL (la de la compilación) controla el botón «Probalo como paciente», el QR y «Privacidad». Sin ella,
// controla que no salgan: un botón o un QR que no lleva a ningún lado es peor que ninguno.
// Con CAPTURAS=/carpeta guarda capturas de la portada en 390 y 1280.
// Con DETALLE=1, cada falla sale con el error entero.

import { readFile, stat } from "node:fs/promises";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

// El aviso de Node por importar un .ts sin "type": "module" no es de esta prueba.
process.removeAllListeners("warning");

const aca = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(aca, "../out");

async function cargarPlaywright() {
  if (process.env.PLAYWRIGHT) return createRequire(import.meta.url)(process.env.PLAYWRIGHT);
  try {
    return await import("playwright");
  } catch {
    throw new Error("Falta Playwright: npm i --no-save playwright, o PLAYWRIGHT=/ruta/a/node_modules/playwright");
  }
}

// --- Servidor de out/ (como el Static Site de Render: /informe/ sirve out/informe/index.html) ---

const TIPOS = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml", ".woff2": "font/woff2" };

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
  return new Promise((listo) => servidor.listen(0, "127.0.0.1", () => listo(servidor)));
}

// --- Lo que tiene que decir cada botón (el mensaje de WhatsApp ya escrito) ---

const WEB = (() => {
  try {
    const url = new URL((process.env.RESERVAS_WEB_URL ?? "").trim());
    return url.protocol === "https:" ? `${url.origin}${url.pathname.replace(/\/+$/, "")}` : null;
  } catch {
    return null;
  }
})();
const LINK_DEMO = WEB && `${WEB}/reservar/?n=consultorio-demo`;
const LINK_PRIVACIDAD = WEB && `${WEB}/reservar/privacidad/`;

const MENSAJES = {
  Escribinos: "quiero saber más de Aparecé",
  "Pedí una demo de 10 minutos": "quiero pedir una demo de 10 minutos de Aparecé",
  "Pedí tu diagnóstico gratis": "quiero pedir el diagnóstico gratis de Aparecé para mi negocio",
  "Quiero probarlo": "quiero probar las reservas de Aparecé en mi negocio",
  "Elegir Aparecer": "quiero arrancar con el plan Aparecer",
  "Elegir Gestión": "quiero arrancar con el plan Gestión",
  "Armar mi plan": "quiero armar un plan Personalizado para mi negocio",
  "Escribinos por WhatsApp": "quiero saber más de Aparecé",
};
const ANCHOS = [360, 390, 768, 1280, 1920];
const PANTALLAS = [
  { titulo: "Ves quién viene y de dónde llegó", dice: ["5 turnos hoy", "Claude"], noDice: ["Ocupar 12:30", "Abrir WhatsApp", "Faltó"] },
  { titulo: "Ocupás un horario", dice: ["Ocupar un horario", "Ocupar 12:30"], noDice: ["Abrir WhatsApp", "Faltó"] },
  { titulo: "Recordás por WhatsApp", dice: ["Recordarle a L.", "Abrir WhatsApp"], noDice: ["Ocupar 12:30", "Faltó"] },
  { titulo: "Marcás si vino o faltó", dice: ["Vino", "Faltó"], noDice: ["Ocupar 12:30", "Abrir WhatsApp"] },
];
// Lo que la portada no dice: el nombre viejo del plan, promesas, clientes que todavía no hay, funciones que no están
// publicadas, datos de salud y otros motores en las reservas.
const PROHIBIDO = [/Medición/, /te llen|agenda llena/i, /testimonio|nuestros clientes|casos de éxito/i, /\d ?% más|duplic|triplic/i,
  /mover (un|el) turno|no atiendo/i, /funciona con (ChatGPT|Gemini)/i];
const OBLIGATORIO = ["Piden turno.", "Aparece en tu agenda.", "Hoy funciona con Claude", "consultorio de demostración",
  "Las señas a tu Mercado Pago todavía no están activas en la beta", "gratis hasta el 31 de marzo de 2027",
  "No prometemos que la IA te nombre", "$45.000", "$22.500", "$150.000", "$75.000", "$450.000", "$1.500.000", "$15.000",
  "US$29", "US$99", "€27", "€92", "US$290", "US$990", "Mes a mes, sin permanencia", "te devolvemos el primer mes",
  "Tres planes. Las reservas van incluidas.", "Lo armamos con vos", "El primer mes te ordenamos la ficha de Google",
  "una sola vez, el primer mes", "la mantenemos al día todos los meses", "nunca tu contraseña",
  "Después quedan incluidas en todos los planes"];
// El plan Personalizado no muestra ningún importe, en ningún lado: ni pesos, ni dólares, ni euros, ni un número suelto.
const CON_IMPORTE = /[$€]|\b(?:USD|ARS|pesos|d[oó]lares|euros)\b|\d/i;

// --- Las pruebas ---

const pruebas = [];
const prueba = (nombre, hacer) => pruebas.push({ nombre, hacer });
const igual = (tengo, espero, que) => {
  if (JSON.stringify(tengo) !== JSON.stringify(espero)) throw new Error(`${que}: es ${JSON.stringify(tengo)} y tenía que ser ${JSON.stringify(espero)}`);
};
const cierto = (bien, falla) => {
  if (!bien) throw new Error(falla);
};

/** El destino de cada link de la página, por su texto (o su aria-label). */
const linksDe = (pagina) =>
  pagina.$$eval("a[href]", (as) => as.map((a) => ({ texto: (a.textContent || a.getAttribute("aria-label") || "").trim(), href: a.getAttribute("href") })));

function controlarWhatsApp(links, origen = "") {
  const numeros = new Set();
  for (const [texto, mensaje] of Object.entries(MENSAJES)) {
    const link = links.find((l) => l.texto === texto);
    cierto(link, `falta el botón «${texto}»`);
    const url = new URL(link.href);
    igual(`${url.origin}${url.pathname.replace(/\d+/, "N")}`, "https://wa.me/N", `«${texto}» va a`);
    igual(url.searchParams.get("text"), `Hola Valentino, ${origen}${mensaje}`, `el mensaje de «${texto}»`);
    numeros.add(url.pathname.slice(1));
  }
  igual(numeros.size, 1, "los números de WhatsApp distintos");
  const [numero] = numeros;
  cierto(/^\d{10,15}$/.test(numero), `el número de WhatsApp (${numero}) no es un número`);
  const pedido = (process.env.NEXT_PUBLIC_WHATSAPP_NUMERO ?? "").replace(/\D/g, "");
  if (/^\d{10,15}$/.test(pedido)) igual(numero, pedido, "el número de WhatsApp");
}

prueba("el HTML sin JavaScript ya trae la escena con el turno de las 10:00", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
  const pagina = await contexto.newPage();
  await pagina.goto(base);
  igual(await pagina.locator(".p-ticket-tarjeta").innerText().then((t) => t.replace(/\s+/g, " ")), "Turno nuevo 10:00 Miércoles 6 de enero Limpieza, Dra. Ana", "la tarjeta");
  igual(await pagina.locator(".p-hora[aria-pressed=true]").allInnerTexts(), ["10:00"], "el horario elegido");
  igual(await pagina.locator(".p-escena-corte .p-fila-hora").allInnerTexts(), ["09:00", "10:00", "11:00", "11:30", "15:00", "16:00"], "la agenda");
  igual(await pagina.locator(".p-paso[aria-pressed=true]").allInnerTexts().then((t) => t.length), 1, "los pasos elegidos de «Tu día»");
  await contexto.close();
});

prueba("tocar 17:15 y 12:30 cambia la tarjeta, el chat y la agenda, ordenada por hora", async ({ pagina }) => {
  const horas = () => pagina.locator(".p-escena-corte .p-fila-hora").allInnerTexts();
  const nuevo = () => pagina.locator(".p-escena-corte .p-fila:has(.p-turno-nuevo)").innerText().then((t) => t.replace(/\s+/g, " "));
  await pagina.getByRole("button", { name: "17:15", exact: true }).click();
  igual(await pagina.locator(".p-hora[aria-pressed=true]").allInnerTexts(), ["17:15"], "el horario elegido");
  cierto((await pagina.locator(".p-ticket-tarjeta").innerText()).includes("17:15"), "la tarjeta no dice 17:15");
  cierto(!(await pagina.locator(".p-ticket-tarjeta").innerText()).includes("10:00"), "la tarjeta sigue diciendo 10:00");
  igual(await horas(), ["09:00", "11:00", "11:30", "15:00", "16:00", "17:15"], "la agenda");
  igual(await nuevo(), "17:15 Limpieza Claude L. · Dra. Ana", "el turno nuevo");
  cierto((await pagina.locator(".p-escena").innerText()).includes("A las 17:15, a nombre de Lucía"), "el chat no dice 17:15");
  // La agenda del encabezado está recortada en celular: el turno nuevo, que con 17:15 es la última fila, se ve entero.
  const aLaVista = () => pagina.evaluate(() => {
    const corte = document.querySelector(".p-escena-corte").getBoundingClientRect();
    const turno = document.querySelector(".p-escena-corte .p-turno-nuevo").getBoundingClientRect();
    return turno.top >= corte.top && turno.bottom <= corte.bottom;
  });
  cierto(await aLaVista(), "el turno de las 17:15 queda cortado en la agenda");

  // Con el teclado, igual que con el dedo.
  await pagina.getByRole("button", { name: "12:30", exact: true }).focus();
  await pagina.keyboard.press("Enter");
  igual(await pagina.locator(".p-hora[aria-pressed=true]").allInnerTexts(), ["12:30"], "el horario elegido con el teclado");
  igual(await horas(), ["09:00", "11:00", "11:30", "12:30", "15:00", "16:00"], "la agenda");
  igual(await nuevo(), "12:30 Limpieza Claude L. · Dra. Ana", "el turno nuevo");
  cierto((await pagina.locator(".p-ticket-tarjeta").innerText()).includes("12:30"), "la tarjeta no dice 12:30");
});

prueba("los cuatro botones de «Tu día» cambian la pantalla del celular", async ({ pagina }) => {
  const celular = pagina.locator("#agenda [data-pantalla]");
  const etiquetas = new Set();
  for (const i of [1, 2, 3, 0]) {
    const p = PANTALLAS[i];
    await pagina.locator(".p-paso", { hasText: p.titulo }).click();
    igual(await pagina.locator(".p-paso[aria-pressed=true] .p-paso-titulo").allInnerTexts(), [p.titulo], "el botón elegido");
    igual(await celular.getAttribute("data-pantalla"), String(i), "la pantalla");
    const texto = await celular.innerText();
    for (const dice of p.dice) cierto(texto.includes(dice), `la pantalla de «${p.titulo}» no dice «${dice}»`);
    for (const dice of p.noDice) cierto(!texto.includes(dice), `la pantalla de «${p.titulo}» dice «${dice}»`);
    etiquetas.add(await celular.locator("[role=img]").getAttribute("aria-label"));
  }
  igual(etiquetas.size, 4, "las descripciones distintas del celular");
});

prueba("cada botón apunta a donde debe", async ({ pagina, base }) => {
  const links = await linksDe(pagina);
  controlarWhatsApp(links);
  const destino = (texto) => links.filter((l) => l.texto === texto).map((l) => l.href);
  igual(destino("Ver un informe de ejemplo"), ["/informe/?id=ejemplo"], "«Ver un informe de ejemplo»");
  igual(destino("Probalo como paciente"), LINK_DEMO ? [LINK_DEMO] : [], "«Probalo como paciente»");
  igual(destino("Privacidad"), LINK_PRIVACIDAD ? [LINK_PRIVACIDAD] : [], "«Privacidad»");
  igual(destino("Cómo funciona"), ["#como"], "«Cómo funciona»");
  igual(destino("Tu agenda"), ["#agenda"], "«Tu agenda»");
  igual(destino("Precios"), ["#precios"], "«Precios»");
  igual(destino("TikTok").length + destino("YouTube").length, 2, "los links a TikTok y YouTube");
  cierto(destino("TikTok")[0].startsWith("https://www.tiktok.com/@"), "TikTok no va a TikTok");
  cierto(destino("YouTube")[0].startsWith("https://www.youtube.com/"), "YouTube no va a YouTube");
  // Las tres últimas son las anclas de la portada anterior: los links ya compartidos siguen cayendo en su sección.
  for (const ancla of ["como", "agenda", "diagnostico", "precios", "preguntas", "contacto", "como-funciona", "pedi", "planes"]) {
    igual(await pagina.locator(`#${ancla}`).count(), 1, `las secciones con id «${ancla}»`);
  }
  // Ningún link queda vacío ni apunta a otro lado que los de arriba.
  const conocidos = new Set([...Object.keys(MENSAJES), "Ver un informe de ejemplo", "Probalo como paciente", "Privacidad", "Cómo funciona",
    "Tu agenda", "Precios", "TikTok", "YouTube", "Saltar al contenido", "Aparecé, inicio"]);
  igual(links.filter((l) => !conocidos.has(l.texto) || !l.href).map((l) => l.texto), [], "los links sin controlar");

  // El informe de ejemplo abre, y ya no nombra el plan como antes.
  await pagina.goto(`${base}informe/?id=ejemplo`);
  await pagina.getByText("Plan Aparecer").first().waitFor();
  const informe = await pagina.locator("body").innerText();
  cierto(!/Medición/.test(informe), "el informe de ejemplo dice «Medición»");
  cierto(informe.includes("Tu cliente cancela sin llamar") && !informe.includes("paciente"), "el informe de un café habla de pacientes");
  cierto(informe.includes("Plan Gestión") && informe.includes("gratis hasta el 31 de marzo de 2027"), "al informe le faltan los planes o la nota de la beta");
  const personalizado = await pagina.locator("h3", { hasText: "Plan Personalizado" }).locator("xpath=..").innerText();
  cierto(personalizado.includes("Lo armamos con vos") && personalizado.includes("Todo lo de Gestión"), "al informe le falta el plan Personalizado");
  cierto(!CON_IMPORTE.test(personalizado), `el plan Personalizado del informe muestra un importe: ${personalizado}`);
});

prueba("con ?r=tiktok, el WhatsApp de cada botón dice de dónde viene", async ({ pagina, base }) => {
  await pagina.goto(`${base}?r=tiktok`);
  await pagina.waitForFunction(() => [...document.querySelectorAll("a[href^='https://wa.me/']")].every((a) => decodeURIComponent(a.href).includes("vengo de TikTok")));
  controlarWhatsApp(await linksDe(pagina), "vengo de TikTok y ");
});

prueba(WEB ? "el QR abre el Consultorio Demo" : "sin la dirección de las reservas no hay QR", async ({ pagina }) => {
  const dibujo = pagina.locator("svg[data-qr]");
  if (!WEB) {
    igual(await dibujo.count(), 0, "los QR");
    cierto(!(await pagina.locator("body").innerText()).includes("Apuntá con la cámara"), "pide apuntar la cámara a un QR que no está");
    return;
  }
  const { qr, trazoQr } = await import("../lib/qr.ts");
  igual(await dibujo.getAttribute("data-qr"), LINK_DEMO, "el link del QR");
  igual(await dibujo.locator("path").getAttribute("d"), trazoQr(qr(LINK_DEMO)), "el dibujo del QR");
  const lado = qr(LINK_DEMO).length;
  igual(await dibujo.getAttribute("viewBox"), `0 0 ${lado} ${lado}`, "el tamaño del QR");
  // Módulos de 3 px o más en pantalla: menos que eso, una cámara de celular no lo lee bien.
  const caja = await dibujo.boundingBox();
  cierto(caja.width / lado >= 3, `los módulos del QR miden ${(caja.width / lado).toFixed(1)} px`);
});

prueba("dice lo que tiene que decir y nada de lo que no puede", async ({ pagina, base }) => {
  const texto = (await pagina.locator("body").innerText()).replace(/\s+/g, " ");
  for (const dice of OBLIGATORIO) cierto(texto.includes(dice), `la portada no dice «${dice}»`);
  const html = await readFile(path.join(OUT, "index.html"), "utf8");
  const llms = await (await pagina.request.get(`${base}llms.txt`)).text();
  for (const [donde, contenido] of [["la portada", texto], ["el HTML de la portada", html], ["/llms.txt", llms]]) {
    for (const no of PROHIBIDO) cierto(!no.test(contenido), `${donde} dice algo que no puede: ${no}`);
  }
  // El motivo de la consulta solo se nombra para decir que no se pregunta; los turnos dibujados no muestran ninguno.
  // (textContent y no innerText: la respuesta está dentro de una pregunta cerrada.)
  const todo = await pagina.locator("header, main, footer").evaluateAll((es) => es.map((e) => e.textContent).join(" "));
  igual(todo.match(/motivo/gi)?.length, 1, "las veces que nombra el motivo de la consulta");
  cierto(todo.includes("Nunca preguntamos el motivo de la consulta"), "no dice que no se pregunta el motivo de la consulta");
  cierto(llms.includes("Aparecer") && llms.includes("Gestión") && llms.includes("US$29"), "/llms.txt no trae los planes");
  igual(await pagina.locator("#precios h3").allInnerTexts().then((t) => t.slice(1)), ["Aparecer", "Gestión", "Personalizado"], "los planes");
  // Personalizado: sin precio, y con su propio botón de WhatsApp. Los otros dos siguen mostrando el suyo.
  const tarjetas = await pagina.locator("#precios .p-plan").allInnerTexts();
  igual(tarjetas.map((t) => CON_IMPORTE.test(t)), [true, true, false], "las tarjetas que muestran un importe");
  cierto(tarjetas[2].includes("Lo armamos con vos") && tarjetas[2].includes("Armar mi plan"), "a la tarjeta de Personalizado le falta el titular o el botón");
  const lineas = llms.split("\n").filter((l) => l.includes("Personalizado"));
  cierto(lineas.length >= 2 && llms.includes("sin precio de lista"), "/llms.txt no cuenta el plan Personalizado");
  for (const linea of lineas.filter((l) => !l.includes("Aparecer"))) cierto(!CON_IMPORTE.test(linea), `/llms.txt le pone un importe a Personalizado: ${linea}`);
  igual(await pagina.locator("h1").count(), 1, "los h1");
  igual(await pagina.locator("#preguntas details").count(), 6, "las preguntas");
});

prueba("no pierde lo de los buscadores: título, descripción, Open Graph, JSON-LD y sitemap", async ({ pagina, base }) => {
  const meta = (selector) => pagina.locator(selector).getAttribute("content");
  cierto((await pagina.title()).startsWith("Aparecé · "), "el título no empieza con Aparecé");
  const descripcion = await meta('meta[name="description"]');
  cierto(descripcion.length >= 80 && descripcion.length <= 170, `la descripción mide ${descripcion.length} letras`);
  igual(await meta('meta[property="og:description"]'), descripcion, "la descripción para compartir");
  igual(await meta('meta[property="og:title"]'), "Piden turno. Aparece en tu agenda.", "el título para compartir");
  cierto((await meta('meta[property="og:image"]')).endsWith("/compartir.png"), "falta la imagen para compartir");
  igual(await meta('meta[name="twitter:card"]'), "summary_large_image", "la tarjeta de Twitter");
  igual(await pagina.locator('link[rel="canonical"]').count(), 1, "los canonical");
  const datos = await pagina.locator('script[type="application/ld+json"]').allTextContents().then((t) => t.map((x) => JSON.parse(x)));
  igual(datos.map((d) => d["@type"]), ["ProfessionalService", "FAQPage"], "los datos estructurados");
  igual(datos[1].mainEntity.length, 6, "las preguntas en los datos estructurados");
  igual(datos[1].mainEntity.map((p) => p.name), await pagina.locator("#preguntas summary > span:first-child").allInnerTexts(), "las preguntas, en la página y en los datos");
  cierto(/^USD \d+ a \d+$/.test(datos[0].priceRange ?? ""), "falta el rango de precios");
  for (const archivo of ["sitemap.xml", "robots.txt", "llms.txt", "compartir.png"]) {
    igual((await pagina.request.get(`${base}${archivo}`)).status(), 200, archivo);
  }
});

prueba("sin scroll horizontal ni nada cortado en 360, 390, 768, 1280 y 1920", async ({ navegador, base }) => {
  for (const ancho of ANCHOS) {
    const contexto = await navegador.newContext({ viewport: { width: ancho, height: ancho < 700 ? 844 : 800 } });
    const pagina = await contexto.newPage();
    await pagina.goto(base, { waitUntil: "networkidle" });
    const medidas = await pagina.evaluate(() => {
      const raiz = document.documentElement;
      const ancho = raiz.clientWidth;
      // Lo que se lee o se toca no se sale del ancho de la pantalla. Los celulares dibujados y los adornos no cuentan.
      const afuera = [...document.querySelectorAll("h1, h2, h3, p, a, button, summary, li, figure")]
        .filter((e) => !e.closest("[aria-hidden=true], .p-celu, .sr-only"))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.left < -0.5 || r.right > ancho + 0.5); })
        .map((e) => (e.textContent || "").trim().slice(0, 40));
      // Y lo que se toca mide 44 px de alto o más.
      const bajos = [...document.querySelectorAll("a, button, summary")]
        .filter((e) => !e.closest(".sr-only"))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height < 43.5; })
        .map((e) => `${(e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30)} (${Math.round(e.getBoundingClientRect().height)} px)`);
      return { scroll: raiz.scrollWidth, ancho, cuerpo: document.body.scrollWidth, afuera, bajos };
    });
    cierto(medidas.scroll <= medidas.ancho && medidas.cuerpo <= medidas.ancho, `en ${ancho} hay scroll horizontal (${medidas.scroll} de ${medidas.ancho})`);
    igual(medidas.afuera, [], `lo que se sale de la pantalla en ${ancho}`);
    igual(medidas.bajos, [], `lo que mide menos de 44 px de alto en ${ancho}`);
    // Los planes: uno abajo del otro en el celular, dos arriba y el tercero a lo ancho en la tablet, de a tres en la compu.
    const planes = await pagina.$$eval("#precios .p-plan", (ps) => ps.map((p) => { const r = p.getBoundingClientRect(); return { x: Math.round(r.left), y: Math.round(r.top), ancho: Math.round(r.width), fin: Math.round(r.bottom) }; }));
    igual(planes.length, 3, `las tarjetas de planes en ${ancho}`);
    const filas = new Set(planes.map((p) => p.y)).size;
    igual(filas, ancho < 768 ? 3 : ancho < 1100 ? 2 : 1, `las filas de planes en ${ancho}`);
    if (filas === 2) cierto(planes[2].ancho > planes[0].ancho * 1.9, `en ${ancho}, el tercer plan no ocupa el renglón entero`);
    if (filas === 1) {
      cierto(Math.max(...planes.map((p) => p.ancho)) - Math.min(...planes.map((p) => p.ancho)) <= 1, `en ${ancho}, las tarjetas de planes no miden lo mismo de ancho`);
      igual(new Set(planes.map((p) => p.fin)).size, 1, `en ${ancho}, los fondos de las tarjetas de planes`);
      // Las listas y los botones arrancan a la misma altura en las tres.
      for (const parte of ["ul", ".p-boton"]) {
        const altos = await pagina.$$eval(`#precios .p-plan ${parte}`, (es) => es.map((e) => Math.round(e.getBoundingClientRect().top)));
        igual(new Set(altos).size, 1, `en ${ancho}, la altura a la que arranca «${parte}» en cada plan`);
      }
    }
    if (ancho < 700) {
      // En celular, los botones van de ancho completo.
      const angostos = await pagina.$$eval(".p-boton", (bs) => bs.filter((b) => {
        const estilo = getComputedStyle(b.parentElement);
        const lugar = b.parentElement.clientWidth - parseFloat(estilo.paddingLeft) - parseFloat(estilo.paddingRight);
        return b.getBoundingClientRect().width < lugar - 1;
      }).map((b) => b.textContent.trim()));
      igual(angostos, [], `los botones que no ocupan todo el ancho en ${ancho}`);
    }
    if (process.env.CAPTURAS && (ancho === 390 || ancho === 1280)) {
      await pagina.screenshot({ path: path.join(process.env.CAPTURAS, `portada-${ancho}.png`) });
      await pagina.screenshot({ path: path.join(process.env.CAPTURAS, `portada-${ancho}-entera.png`), fullPage: true });
    }
    if (process.env.CAPTURAS && ancho <= 1280) {
      await pagina.locator("#precios").screenshot({ path: path.join(process.env.CAPTURAS, `planes-${ancho}.png`) });
    }
    await contexto.close();
  }
});

prueba("el foco se ve y, con «reducir movimiento», la tarjeta no se anima", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ viewport: { width: 1280, height: 800 }, reducedMotion: "reduce" });
  const pagina = await contexto.newPage();
  await pagina.goto(base);
  igual(await pagina.locator(".p-ticket-tarjeta").evaluate((e) => getComputedStyle(e).animationName), "none", "la animación de la tarjeta");
  // Con Tab: primero «Saltar al contenido», después el logo, el menú y los botones; todos con el foco a la vista.
  for (let i = 0; i < 9; i++) {
    await pagina.keyboard.press("Tab");
    const foco = await pagina.evaluate(() => {
      const e = document.activeElement;
      const estilo = getComputedStyle(e);
      return { que: (e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30), contorno: estilo.outlineStyle, grosor: parseFloat(estilo.outlineWidth) };
    });
    if (i === 0) igual(foco.que, "Saltar al contenido", "lo primero que agarra el foco");
    cierto(foco.contorno !== "none" && foco.grosor >= 2, `«${foco.que}» no muestra el foco`);
  }
  await contexto.close();

  const conMovimiento = await navegador.newContext({ viewport: { width: 1280, height: 800 } });
  const otra = await conMovimiento.newPage();
  await otra.goto(base);
  cierto((await otra.locator(".p-ticket-tarjeta").evaluate((e) => getComputedStyle(e).animationName)) !== "none", "sin «reducir movimiento», la tarjeta tendría que caer");
  await conMovimiento.close();
});

// --- Corrida ---

const { chromium } = await cargarPlaywright();
const servidor = await servir();
const base = `http://127.0.0.1:${servidor.address().port}/`;
const navegador = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
let fallaron = 0;

for (const { nombre, hacer } of pruebas) {
  const contexto = await navegador.newContext({ viewport: { width: 390, height: 844 } });
  const problemas = [];
  // Ningún pedido sale de acá: la portada no necesita la red, y si la pidiera, es una falla.
  const vigilar = async (c) => {
    await c.route((url) => !url.href.startsWith(base), (ruta) => {
      problemas.push(`pidió ${ruta.request().url()}`);
      return ruta.abort();
    });
    c.on("page", (p) => {
      p.on("console", (m) => m.type() === "error" && problemas.push(`consola: ${m.text()}`));
      p.on("pageerror", (e) => problemas.push(`error: ${e.message}`));
      p.on("response", (r) => r.status() >= 400 && problemas.push(`${r.status()} en ${r.url()}`));
    });
  };
  await vigilar(contexto);
  const pagina = await contexto.newPage();
  // Las pruebas que abren su propio contexto (otro ancho, sin JavaScript) quedan vigiladas igual.
  const vigilado = { newContext: async (opciones) => { const c = await navegador.newContext(opciones); await vigilar(c); return c; } };
  try {
    await pagina.goto(base, { waitUntil: "networkidle" });
    await hacer({ pagina, base, navegador: vigilado });
    cierto(problemas.length === 0, `errores en la consola o pedidos de más: ${problemas.join(" | ")}`);
    console.log(`✔ ${nombre}`);
  } catch (error) {
    fallaron++;
    console.error(`✘ ${nombre}\n    ${process.env.DETALLE ? error.stack : error.message.split("\n")[0]}`);
  }
  await contexto.close();
}

await navegador.close();
servidor.close();
console.log(fallaron ? `Fallaron ${fallaron} de ${pruebas.length}` : `La portada está bien: ${pruebas.length} pruebas${WEB ? "" : " (sin RESERVAS_WEB_URL)"}`);
process.exit(fallaron ? 1 : 0);
