// Prueba de la portada ya compilada (out/) en un Chromium de verdad: lo que cambia al tocar, a dónde lleva cada botón,
// lo que la portada no puede decir, y que no haya errores en la consola ni scroll horizontal. No abre la red: sirve out/
// desde acá y corta cualquier pedido a otro lado. Es .mjs a propósito: fuera del tsconfig, para no romper npm run build.
//
// Uso (desde web/, después de npm run build, con las mismas variables que la compilación):
//   node --experimental-strip-types scripts/probar-portada.mjs
// Playwright no está en package.json: se usa el que haya instalado (npm i --no-save playwright, o PLAYWRIGHT=/ruta).
// Chromium: el de Playwright, o el de CHROMIUM=/ruta/al/ejecutable.
//
// Con RESERVAS_WEB_URL (la de la compilación) controla el botón «Probalo como cliente», el QR y «Privacidad». Sin ella,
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
  "Contanos qué hacés": "quiero saber si Aparecé sirve para mi negocio",
  "Contanos qué necesitás": "quiero consultar por un sistema a medida para mi negocio",
};
// Los tamaños en los que no puede haber scroll horizontal ni nada cortado. El último es una notebook baja.
// y los dos anteúltimos, lo que se ve de verdad en un celular con las barras del navegador puestas.
const TAMANOS = [[360, 844], [390, 844], [768, 800], [1280, 800], [1920, 800], [360, 640], [390, 664], [375, 548], [360, 560], [1366, 650]];
// Lo que la portada no dice: el nombre viejo del plan, promesas, clientes que todavía no hay, funciones que no están
// publicadas, datos de salud y otros motores en las reservas. Tampoco «paciente»: le habla a cualquier negocio.
const PROHIBIDO = [/Medición/, /te llen|agenda llena/i, /testimonio|nuestros clientes|casos de éxito/i, /\d ?% más|duplic|triplic/i,
  /mover (un|el) turno|no atiendo/i, /funciona con (ChatGPT|Gemini)/i, /paciente|dentista|tu consultorio/i,
  /negocios que no dan turnos/i]; // quien no da turnos va a Aparecer, no a Personalizado
const OBLIGATORIO = ["Piden turno.", "Aparece en tu agenda.", "Hoy funciona con Claude", "Miércoles, 23:47. Tu negocio, cerrado.", "Agenda de ejemplo, con datos inventados.",
  "Turno nuevo, miércoles 6 de enero. Limpieza con la Dra. Ana.", "Entró a las 23:47, con tu negocio cerrado.",
  "Tu día entero en una pantalla.", "Es la agenda de un consultorio de ejemplo, con datos inventados", "¿Para qué negocios sirve?", "Escribanías", "Suplementos", "Accesorios y bijouterie", "Contadores",
  "¿No das turnos?", "Tu negocio no está en la respuesta",
  "Las señas a tu Mercado Pago todavía no están activas en la beta", "gratis hasta el 31 de marzo de 2027",
  "No prometemos que la IA te nombre", "$45.000", "$22.500", "$150.000", "$75.000", "$450.000", "$1.500.000", "$15.000",
  "US$29", "US$99", "€27", "€92", "US$290", "US$990", "Mes a mes, sin permanencia", "te devolvemos el primer mes",
  "Tres planes. Las reservas van incluidas.", "Lo armamos con vos", "El primer mes te ordenamos la ficha de Google",
  "una sola vez, el primer mes", "la mantenemos al día todos los meses", "nunca tu contraseña",
  "Después quedan incluidas en todos los planes", "Y si das turnos:", "¿Necesitás un sistema a medida?", "Es un proyecto aparte de los planes"];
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

// --- El inicio: la fachada, el zoom al 10:00 y la capa coral ---

/** Baja hasta una parte del recorrido del inicio (0 = arriba, 1 = el final) y espera a que se dibuje. */
const bajar = (pagina, parte) =>
  pagina.evaluate(async (parte) => {
    const inicio = document.querySelector(".p-ini");
    window.scrollTo(0, Math.round((inicio.offsetHeight - window.innerHeight) * parte));
    await new Promise((listo) => requestAnimationFrame(() => requestAnimationFrame(listo)));
  }, parte);

/** Cómo está el inicio ahora: el zoom, el texto, la capa coral y dónde quedó cada 10:00. */
const inicioAhora = (pagina) =>
  pagina.evaluate(() => {
    const uno = (s) => document.querySelector(s);
    const [fach, txt, ov, meta, num] = [uno(".p-ini-fach"), uno(".p-ini-txt"), uno(".p-ini-ov"), uno("[data-meta]"), uno(".p-ini-num")];
    const caja = (e) => { const r = e.getBoundingClientRect(); return { izq: r.left, arriba: r.top, der: r.right, abajo: r.bottom }; };
    const letras = document.createRange();
    letras.selectNodeContents(num.firstChild);
    const fin = (e) => { const r = e.querySelector(".p-ini-renglon").getBoundingClientRect(); return [r.left, r.bottom]; };
    return {
      zoom: getComputedStyle(fach).transform, texto: Number(getComputedStyle(txt).opacity), inerte: txt.inert,
      capa: Number(getComputedStyle(ov).opacity), fija: getComputedStyle(ov).position === "absolute",
      ventana: caja(meta), letras: caja(letras), finChico: fin(meta), finGrande: fin(num),
      ancho: window.innerWidth, alto: window.innerHeight, scroll: document.documentElement.scrollWidth,
    };
  });

const SIN_ZOOM = ["none", "matrix(1, 0, 0, 1, 0, 0)"];
const prendidas = (pagina) => pagina.$$eval(".p-ini-v:not(.p-ini-v0)", (vs) => vs.map((v) => `${[...v.parentNode.children].indexOf(v)}`).sort().join(","));

/** El centro de la tinta oscura en el medio de la pantalla, en píxeles de CSS: dónde se ve dibujado el 10:00. */
async function centroDeLaTinta(pagina) {
  const captura = (await pagina.screenshot()).toString("base64");
  return pagina.evaluate(async (captura) => {
    const imagen = new Image();
    imagen.src = `data:image/png;base64,${captura}`;
    await imagen.decode();
    const lienzo = document.createElement("canvas");
    [lienzo.width, lienzo.height] = [imagen.width, imagen.height];
    const dibujo = lienzo.getContext("2d");
    dibujo.drawImage(imagen, 0, 0);
    const puntos = dibujo.getImageData(0, 0, lienzo.width, lienzo.height).data;
    let [x, y, peso] = [0, 0, 0];
    // Sin la barra de arriba ni las frases: solo la franja del medio.
    for (let fila = Math.round(lienzo.height * 0.25); fila < lienzo.height * 0.75; fila++) {
      for (let col = 0; col < lienzo.width; col++) {
        const rojo = puntos[(fila * lienzo.width + col) * 4];
        if (rojo >= 140) continue;
        x += col * (255 - rojo); y += fila * (255 - rojo); peso += 255 - rojo;
      }
    }
    const escala = lienzo.width / window.innerWidth;
    return { x: x / peso / escala, y: y / peso / escala };
  }, captura);
}

/** Con la ventana ya agrandada del todo, compara el 10:00 que se ve sin la capa coral (borroso) y con la capa (nítido):
 * cuántos píxeles se corre uno del otro. */
async function saltoDeLaCapa(pagina) {
  await bajar(pagina, 0.76);
  const sinCapa = await pagina.addStyleTag({ content: ".p-ini-ov { opacity: 0 !important }" });
  const borroso = await centroDeLaTinta(pagina);
  await sinCapa.evaluate((e) => e.remove());
  const conCapa = await pagina.addStyleTag({ content: ".p-ini-ov { opacity: 1 !important } .p-ini-ov p { visibility: hidden }" });
  const nitido = await centroDeLaTinta(pagina);
  await conCapa.evaluate((e) => e.remove());
  return {
    x: Math.abs(borroso.x - nitido.x), y: Math.abs(borroso.y - nitido.y),
    dice: `de (${borroso.x.toFixed(1)}, ${borroso.y.toFixed(1)}) a (${nitido.x.toFixed(1)}, ${nitido.y.toFixed(1)})`,
  };
}

const VISTAS = [
  { nombre: "compu", opciones: { viewport: { width: 1280, height: 800 } } },
  { nombre: "celular", opciones: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } },
  { nombre: "celular-chico", opciones: { viewport: { width: 360, height: 640 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } },
];

prueba("el HTML sin JavaScript ya trae el inicio y la agenda dibujados", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
  const pagina = await contexto.newPage();
  await pagina.goto(base);
  igual(await pagina.locator("h1").innerText().then((t) => t.replace(/\s+/g, " ")), "Piden turno. Aparece en tu agenda.", "el título");
  cierto((await pagina.locator(".p-ini-bajada").innerText()).startsWith("Tus clientes reservan por link, por QR o con su IA. ¿No das turnos?"), "falta la bajada");
  cierto(await pagina.getByRole("link", { name: "Pedí una demo de 10 minutos" }).isVisible(), "no se ve el botón de la demo");
  igual(await pagina.getByRole("link", { name: "Probalo como cliente" }).count(), WEB ? 1 : 0, "los botones «Probalo como cliente»");
  // La fachada: 48 ventanas, 17 prendidas, y la del miércoles a las 10:00 en coral.
  igual(await pagina.locator(".p-ini-v").count(), 48, "las ventanas");
  igual(await pagina.locator(".p-ini-v:not(.p-ini-v0)").count(), 17, "las ventanas prendidas");
  igual(await pagina.locator(".p-ini-v4").evaluateAll((vs) => vs.map((v) => `${[...v.parentNode.children].indexOf(v)} ${v.textContent}`)), ["14 10:00Limpieza, Link"], "la ventana coral (la tercera del segundo renglón)");
  igual(await pagina.locator(".p-ini-fach").getAttribute("aria-hidden"), "true", "la fachada, para los lectores de pantalla");
  igual(await pagina.locator(".p-ini-fach").locator("a, button, [tabindex]").count(), 0, "lo que agarra el foco dentro de la fachada");
  // La agenda: los cuatro pasos, los diez horarios y la ficha del turno de las 10:00.
  igual(await pagina.locator(".p-paso").allInnerTexts(), ["Ves quién viene y de dónde llegó", "Ocupás un horario", "Recordás por WhatsApp", "Marcás si vino o faltó"], "los pasos");
  igual(await pagina.locator(".p-paso[aria-pressed=true]").count(), 1, "los pasos elegidos");
  igual(await pagina.locator(".p-ag-c").count(), 10, "los horarios de la agenda");
  igual(await pagina.locator(".p-ag-c[aria-pressed=true]").evaluateAll((cs) => cs.map((c) => c.textContent)), ["10:00, Dra. Ana: LimpiezaL.Link"], "el horario elegido");
  const ficha = (await pagina.locator(".p-ag-ficha").innerText()).replace(/\s+/g, " ");
  for (const dice of ["10:00, Dra. Ana", "Limpieza", "A nombre de L. Reservó por Link.", "Recordar por WhatsApp", "Vino", "Faltó"]) cierto(ficha.includes(dice), `la ficha no dice «${dice}»`);
  cierto((await pagina.locator(".p-ag-cuenta").innerText()) === "5 turnos y 1 horario ocupado", "la cuenta de turnos");
  await contexto.close();
});

prueba("al bajar, la ventana de las 10:00 crece hasta llenar la pantalla y la capa coral cae justo encima", async ({ navegador, base }) => {
  for (const { nombre, opciones } of VISTAS) {
    const contexto = await navegador.newContext(opciones);
    const pagina = await contexto.newPage();
    await pagina.goto(base, { waitUntil: "networkidle" });
    await pagina.evaluate(() => document.fonts.ready);
    const en = `en ${nombre}`;

    const arriba = await inicioAhora(pagina);
    cierto(SIN_ZOOM.includes(arriba.zoom) && arriba.texto === 1 && !arriba.inerte && arriba.capa === 0 && arriba.fija, `${en}, el inicio no arranca en reposo: ${JSON.stringify(arriba)}`);

    let antes = arriba;
    for (const parte of [0, 0.25, 0.5, 0.75, 1]) {
      await bajar(pagina, parte);
      const ahora = await inicioAhora(pagina);
      cierto(ahora.scroll <= ahora.ancho, `${en}, al ${parte * 100}% hay scroll horizontal`);
      if (parte) cierto(ahora.ventana.der - ahora.ventana.izq > antes.ventana.der - antes.ventana.izq - 0.5, `${en}, al ${parte * 100}% la ventana se achicó`);
      antes = ahora;
      if (process.env.CAPTURAS) await pagina.screenshot({ path: path.join(process.env.CAPTURAS, `inicio-${nombre}-${parte * 100}.png`) });
    }

    // Al final: la ventana tapa la pantalla, su centro es el de la pantalla y la capa coral está entera.
    const fin = antes;
    const centro = [(fin.ventana.izq + fin.ventana.der) / 2, (fin.ventana.arriba + fin.ventana.abajo) / 2];
    cierto(Math.abs(centro[0] - fin.ancho / 2) < 1 && Math.abs(centro[1] - fin.alto / 2) < 1, `${en}, la ventana de las 10:00 no termina centrada: ${centro}`);
    cierto(fin.ventana.izq <= 0 && fin.ventana.arriba <= 0 && fin.ventana.der >= fin.ancho && fin.ventana.abajo >= fin.alto, `${en}, la ventana no llega a tapar la pantalla`);
    cierto(fin.capa === 1 && fin.texto === 0 && fin.inerte, `${en}, al final la capa coral no tapa todo o el texto sigue activo`);
    // El 10:00 de la capa entra entero y queda en el medio.
    cierto(fin.letras.izq >= 0 && fin.letras.der <= fin.ancho, `${en}, el 10:00 se sale de la pantalla (${fin.letras.izq} a ${fin.letras.der} de ${fin.ancho})`);
    cierto(Math.abs((fin.letras.izq + fin.letras.der) / 2 - fin.ancho / 2) < 12 && Math.abs((fin.letras.arriba + fin.letras.abajo) / 2 - fin.alto / 2) < 12, `${en}, el 10:00 no queda en el medio`);
    // Y coincide con el de la ventana agrandada: por las medidas...
    cierto(Math.abs(fin.finChico[0] - fin.finGrande[0]) < 1 && Math.abs(fin.finChico[1] - fin.finGrande[1]) < 1, `${en}, los dos 10:00 no coinciden: ${fin.finChico} y ${fin.finGrande}`);
    // ...y por lo que se ve: con la ventana ya agrandada del todo, se compara el dibujo sin la capa y con la capa.
    const salto = await saltoDeLaCapa(pagina);
    cierto(salto.x < 1.5 && salto.y < 1.5, `${en}, hay un salto cuando entra la capa coral: ${salto.dice}`);

    // Subir de nuevo deja el inicio como al principio, con los botones andando.
    await bajar(pagina, 0);
    const vuelta = await inicioAhora(pagina);
    igual({ ...vuelta, ventana: 0, letras: 0, finChico: 0, finGrande: 0 }, { ...arriba, ventana: 0, letras: 0, finChico: 0, finGrande: 0 }, `${en}, el inicio después de subir`);
    cierto(Math.abs(vuelta.ventana.izq - arriba.ventana.izq) < 0.5 && Math.abs(vuelta.ventana.arriba - arriba.ventana.arriba) < 0.5, `${en}, la ventana no volvió a su lugar`);
    const boton = pagina.getByRole("link", { name: "Pedí una demo de 10 minutos" });
    cierto(await boton.evaluate((b) => { const r = b.getBoundingClientRect(); return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; }), `${en}, después de subir el botón de la demo quedó tapado`);
    cierto((await boton.getAttribute("href")).startsWith("https://wa.me/"), `${en}, el botón de la demo perdió su link`);
    await contexto.close();
  }
});

// La letra chica no se dibuja igual en todos lados: según el sistema, el navegador redondea o no el ancho de cada
// número («hinting»). Agrandado doce veces, eso corría el 10:00 hasta 13 px. Se prueba de las dos formas, sea cual sea
// la de la máquina donde corre.
prueba("la capa coral cae justo encima con cualquier forma de dibujar la letra", async ({ lanzar, base }) => {
  for (const forma of ["none", "full"]) {
    const navegador = await lanzar([`--font-render-hinting=${forma}`]);
    try {
      for (const { nombre, opciones } of [...VISTAS, { nombre: "notebook", opciones: { viewport: { width: 1366, height: 650 } } }]) {
        const contexto = await navegador.newContext(opciones);
        const pagina = await contexto.newPage();
        await pagina.goto(base, { waitUntil: "networkidle" });
        await pagina.evaluate(() => document.fonts.ready);
        const salto = await saltoDeLaCapa(pagina);
        cierto(salto.x < 1.5 && salto.y < 1.5, `con hinting «${forma}», en ${nombre}, hay un salto cuando entra la capa coral: ${salto.dice}`);
        await contexto.close();
      }
    } finally {
      await navegador.close();
    }
  }
});

prueba("girar el celular a mitad del recorrido no descoloca nada", async ({ navegador, base }) => {
  for (const [parado, acostado] of [[{ width: 390, height: 844 }, { width: 844, height: 390 }], [{ width: 768, height: 1024 }, { width: 1024, height: 768 }]]) {
    const contexto = await navegador.newContext({ viewport: parado, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
    const pagina = await contexto.newPage();
    await pagina.goto(base, { waitUntil: "networkidle" });
    await bajar(pagina, 0.5);
    await pagina.setViewportSize(acostado);
    await pagina.waitForTimeout(300);
    const girado = await inicioAhora(pagina);
    cierto(girado.scroll <= girado.ancho, `con ${acostado.width}x${acostado.height} hay scroll horizontal`);
    if (acostado.height < 600) {
      // Acostado, un celular no tiene alto para la parte fija: el inicio queda quieto, con la capa coral debajo.
      cierto(SIN_ZOOM.includes(girado.zoom) && !girado.fija && girado.capa === 1 && girado.texto === 1 && !girado.inerte, `acostado, el inicio no quedó quieto: ${JSON.stringify(girado)}`);
      await pagina.evaluate(() => window.scrollTo(0, 0));
      const boton = pagina.getByRole("link", { name: "Pedí una demo de 10 minutos" });
      await boton.scrollIntoViewIfNeeded();
      cierto(await boton.evaluate((b) => { const r = b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= window.innerHeight && document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; }), "acostado, no se llega al botón de la demo");
    }
    // Y al final del recorrido, girado o de vuelta parado, todo cae en su lugar.
    for (const tamano of acostado.height < 600 ? [parado] : [acostado, parado]) {
      await pagina.setViewportSize(tamano);
      await pagina.waitForTimeout(300);
      await bajar(pagina, 1);
      const fin = await inicioAhora(pagina);
      const centro = [(fin.ventana.izq + fin.ventana.der) / 2, (fin.ventana.arriba + fin.ventana.abajo) / 2];
      cierto(Math.abs(centro[0] - fin.ancho / 2) < 1 && Math.abs(centro[1] - fin.alto / 2) < 1, `después de girar a ${tamano.width}x${tamano.height}, la ventana no termina centrada: ${centro}`);
      cierto(fin.capa === 1 && Math.abs(fin.finChico[0] - fin.finGrande[0]) < 1 && Math.abs(fin.finChico[1] - fin.finGrande[1]) < 1, `después de girar a ${tamano.width}x${tamano.height}, los dos 10:00 no coinciden`);
      cierto(fin.letras.izq >= 0 && fin.letras.der <= fin.ancho && fin.scroll <= fin.ancho, `después de girar a ${tamano.width}x${tamano.height}, algo se sale de la pantalla`);
    }
    await bajar(pagina, 0);
    const arriba = await inicioAhora(pagina);
    cierto(SIN_ZOOM.includes(arriba.zoom) && arriba.texto === 1 && !arriba.inerte && arriba.capa === 0, `después de girar y subir, el inicio no quedó en reposo: ${JSON.stringify(arriba)}`);
    await contexto.close();
  }
});

prueba("si el texto no entra (una pantalla muy chica), el inicio queda sin zoom y se lee entero", async ({ navegador, base }) => {
  // Tan chica que no entra ni con un solo botón (sin la dirección de las reservas hay uno menos).
  const contexto = await navegador.newContext({ viewport: { width: 320, height: 340 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  const pagina = await contexto.newPage();
  await pagina.goto(base, { waitUntil: "networkidle" });
  await pagina.waitForSelector(".p-ini[data-apretado]");
  const chico = await pagina.evaluate(() => {
    const caja = (s) => document.querySelector(s).getBoundingClientRect();
    const [barra, cuando, vista, capa] = [".p-ini-barra", ".p-ini-cuando", ".p-ini-vista", ".p-ini-ov"].map(caja);
    return {
      entra: cuando.top >= barra.bottom + 6, debajo: capa.top >= vista.bottom - 0.5, zoom: getComputedStyle(document.querySelector(".p-ini-fach")).transform,
      capa: getComputedStyle(document.querySelector(".p-ini-ov")).opacity, scroll: document.documentElement.scrollWidth, ancho: window.innerWidth,
    };
  });
  igual(chico, { entra: true, debajo: true, zoom: "none", capa: "1", scroll: chico.ancho, ancho: 320 }, "el inicio en 320x340");
  await pagina.evaluate(() => window.scrollTo(0, 300));
  await pagina.waitForTimeout(200);
  igual(await pagina.evaluate(() => getComputedStyle(document.querySelector(".p-ini-fach")).transform), "none", "el zoom al bajar, en 320x340");
  const boton = pagina.getByRole("link", { name: "Pedí una demo de 10 minutos" });
  await boton.scrollIntoViewIfNeeded();
  cierto(await boton.evaluate((b) => { const r = b.getBoundingClientRect(); return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; }), "en 320x340 no se llega al botón de la demo");
  // Si la pantalla se agranda, vuelve el zoom.
  await pagina.setViewportSize({ width: 390, height: 844 });
  await pagina.waitForFunction(() => !document.querySelector(".p-ini").hasAttribute("data-apretado"));
  await bajar(pagina, 0.5);
  cierto(!SIN_ZOOM.includes((await inicioAhora(pagina)).zoom), "al agrandar la pantalla no vuelve el zoom");
  await contexto.close();
});

prueba("siempre hay 17 ventanas prendidas: se prende una y se apaga la más vieja, solo mientras se ven", async ({ pagina }) => {
  const cuantas = () => pagina.locator(".p-ini-v:not(.p-ini-v0)").count();
  const alPrincipio = await prendidas(pagina);
  igual(await cuantas(), 17, "las ventanas prendidas al cargar");
  // Cambian solas (cada unos dos segundos) y nunca son más ni menos.
  await pagina.waitForFunction((antes) => [...document.querySelectorAll(".p-ini-v:not(.p-ini-v0)")].map((v) => `${[...v.parentNode.children].indexOf(v)}`).sort().join(",") !== antes, alPrincipio, { timeout: 8000 });
  igual(await cuantas(), 17, "las ventanas prendidas después del primer cambio");
  const cambio = await prendidas(pagina);
  igual(cambio.split(",").filter((v) => !alPrincipio.split(",").includes(v)).length, 1, "las ventanas que se prendieron de un paso al otro");
  igual(await pagina.locator(".p-ini-v4").count(), 1, "las ventanas en coral");
  cierto(await pagina.locator("[data-meta]").evaluate((v) => v.classList.contains("p-ini-v4")), "la del miércoles a las 10:00 dejó de estar en coral");
  // Con la pestaña oculta, el reloj para.
  await pagina.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  const oculta = await prendidas(pagina);
  await pagina.waitForTimeout(3200);
  igual(await prendidas(pagina), oculta, "las ventanas, con la pestaña oculta");
  await pagina.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await pagina.waitForFunction((antes) => [...document.querySelectorAll(".p-ini-v:not(.p-ini-v0)")].map((v) => `${[...v.parentNode.children].indexOf(v)}`).sort().join(",") !== antes, oculta, { timeout: 8000 });
  // Y cuando el inicio ya no se ve, también.
  await pagina.locator("#precios").scrollIntoViewIfNeeded();
  await pagina.waitForTimeout(400);
  const lejos = await prendidas(pagina);
  await pagina.waitForTimeout(3200);
  igual(await prendidas(pagina), lejos, "las ventanas, con el inicio fuera de la vista");
});

// --- La agenda que se demuestra sola ---

const fichaDice = (pagina) => pagina.locator(".p-ag-ficha > div:first-child, .p-ag-acciones, .p-ag-pie > div:last-child").allInnerTexts().then((t) => t.join(" ").replace(/\s+/g, " ").trim());
const horario = (pagina, hora, quien) => pagina.locator(".p-ag-c", { hasText: `${hora}, ${quien}:` });

prueba("la agenda se demuestra sola, frena al primer toque y después manda la persona", async ({ navegador, base }) => {
  // En un celular, con el dedo.
  const celular = await navegador.newContext(VISTAS[1].opciones);
  const pagina = await celular.newPage();
  await pagina.goto(base, { waitUntil: "networkidle" });
  const agenda = pagina.locator(".p-ag");
  await agenda.scrollIntoViewIfNeeded();
  igual(await agenda.getAttribute("data-demo"), "sola", "la demostración al llegar");
  igual(await pagina.locator(".p-ag-ficha").getAttribute("aria-live"), "off", "el anuncio de la ficha mientras se mueve sola");
  const alLlegar = await fichaDice(pagina);
  await pagina.waitForFunction((antes) => document.querySelector(".p-ag-ficha > div:first-child").innerText !== antes, await pagina.locator(".p-ag-ficha > div:first-child").innerText(), { timeout: 8000 });
  cierto((await fichaDice(pagina)) !== alLlegar, "la agenda no se movió sola");
  const alto = await agenda.evaluate((a) => a.getBoundingClientRect().height);
  const mismoAlto = async (cuando) => cierto(Math.abs((await agenda.evaluate((a) => a.getBoundingClientRect().height)) - alto) < 0.5, `la agenda cambia de alto ${cuando}: lo de abajo salta`);

  // El primer toque la frena. Tocar un paso no corre la página: los pasos siguen a mano.
  await pagina.locator(".p-paso").first().scrollIntoViewIfNeeded();
  const antesDelPaso = await pagina.evaluate(() => window.scrollY);
  await pagina.locator(".p-paso").first().tap();
  await pagina.waitForTimeout(400);
  igual(await pagina.evaluate(() => window.scrollY), antesDelPaso, "el scroll después de tocar un paso");
  // Tocar un horario libre lo ocupa.
  igual(await agenda.getAttribute("data-demo"), "quieta", "la demostración después del primer toque");
  igual(await pagina.locator(".p-ag-ficha").getAttribute("aria-live"), "polite", "el anuncio de la ficha después del primer toque");
  igual(await pagina.locator(".p-ag-cuenta").innerText(), "5 turnos y 1 horario ocupado", "la cuenta al volver al primer paso");
  await horario(pagina, "11:00", "Dra. Ana").tap();
  igual(await horario(pagina, "11:00", "Dra. Ana").innerText().then((t) => t.replace(/\s+/g, " ")), "11:00, Dra. Ana: Ocupado Por teléfono", "el horario recién ocupado");
  igual(await fichaDice(pagina), "11:00, Dra. Ana Ocupado Lo diste por teléfono. Ya no se ofrece en ningún lado. Volver a ofrecerlo", "la ficha del horario ocupado");
  igual(await pagina.locator(".p-ag-cuenta").innerText(), "5 turnos y 2 horarios ocupados", "la cuenta con dos ocupados");
  igual(await pagina.locator(".p-paso[aria-pressed=true]").allInnerTexts(), ["Ocupás un horario"], "el paso elegido");
  await mismoAlto("al ocupar un horario");
  // En el celular la ficha está abajo: después del toque queda a la vista.
  await pagina.waitForFunction(() => { const r = document.querySelector(".p-ag-ficha").getBoundingClientRect(); return r.top >= -1 && r.bottom <= window.innerHeight + 1; }, null, { timeout: 4000 });
  // Ya no se mueve sola.
  const quieta = await fichaDice(pagina);
  await pagina.waitForTimeout(3200);
  igual(await fichaDice(pagina), quieta, "la ficha, tres segundos después del toque");

  // Un horario ocupado se puede volver a ofrecer.
  await pagina.getByRole("button", { name: "Volver a ofrecerlo" }).tap();
  igual(await horario(pagina, "11:00", "Dra. Ana").innerText().then((t) => t.replace(/\s+/g, " ").trim()), "11:00, Dra. Ana: Libre . Tocá para ocuparlo", "el horario que se volvió a ofrecer");
  igual(await fichaDice(pagina), "11:00, Dra. Ana Libre Este horario se está ofreciendo.", "la ficha del horario libre");
  igual(await pagina.locator(".p-ag-cuenta").innerText(), "5 turnos y 1 horario ocupado", "la cuenta después de volver a ofrecerlo");
  await mismoAlto("al volver a ofrecer un horario");

  // Tocar un turno abre su ficha, con Recordar por WhatsApp, Vino y Faltó. Recordar muestra el mensaje: no abre nada.
  await horario(pagina, "10:00", "Dr. Luis").tap();
  igual(await fichaDice(pagina), "10:00, Dr. Luis Consulta A nombre de P. Reservó por Claude. Recordar por WhatsApp Vino Faltó Instagram, QR, WhatsApp o una IA. Los turnos nuevos entran solos.", "la ficha del turno");
  igual(await pagina.locator(".p-ag-c[aria-pressed=true]").count(), 1, "los horarios elegidos");
  await pagina.getByRole("button", { name: "Recordar por WhatsApp" }).tap();
  igual(await pagina.locator(".p-ag-pie > div:last-child").innerText().then((t) => t.replace(/\s+/g, " ")), "Hola. Te recordamos tu turno en Consultorio Demo: miércoles 6 de enero, 10:00, con el Dr. Luis. Se abre tu WhatsApp con el mensaje escrito. Lo mandás vos, desde tu número.", "el recordatorio");
  igual(await pagina.locator(".p-paso[aria-pressed=true]").allInnerTexts(), ["Recordás por WhatsApp"], "el paso elegido al recordar");
  igual(celular.pages().length, 1, "las pestañas abiertas después de «Recordar por WhatsApp»");
  await mismoAlto("al mostrar el recordatorio");
  await pagina.getByRole("button", { name: "Faltó", exact: true }).tap();
  igual(await pagina.getByRole("button", { name: "Faltó", exact: true }).getAttribute("aria-pressed"), "true", "«Faltó», apretado");
  igual(await pagina.getByRole("button", { name: "Vino", exact: true }).getAttribute("aria-pressed"), "false", "«Vino», sin apretar");
  cierto((await horario(pagina, "10:00", "Dr. Luis").innerText()).includes("P. Faltó"), "el turno no muestra que faltó");
  cierto((await fichaDice(pagina)).endsWith("Así sabés cuántos turnos se pierden de verdad."), "la ficha no explica para qué sirve marcar");
  igual(await pagina.locator(".p-paso[aria-pressed=true]").allInnerTexts(), ["Marcás si vino o faltó"], "el paso elegido al marcar");
  await mismoAlto("al marcar que faltó");
  // Tocar de nuevo lo que está marcado lo saca.
  await pagina.getByRole("button", { name: "Faltó", exact: true }).tap();
  igual(await pagina.getByRole("button", { name: "Faltó", exact: true }).getAttribute("aria-pressed"), "false", "«Faltó», tocado de nuevo");
  cierto(!(await horario(pagina, "10:00", "Dr. Luis").innerText()).includes("Faltó"), "el turno sigue mostrando que faltó");
  await pagina.getByRole("button", { name: "Recordar por WhatsApp" }).tap();
  await pagina.getByRole("button", { name: "Recordar por WhatsApp" }).tap();
  igual(await pagina.getByRole("button", { name: "Recordar por WhatsApp" }).getAttribute("aria-pressed"), "false", "«Recordar por WhatsApp», tocado dos veces");

  // Los cuatro botones de arriba muestran cada paso.
  for (const [paso, dice] of [["Ocupás un horario", "15:00, Dr. Luis Ocupado"], ["Recordás por WhatsApp", "10:00, Dra. Ana Limpieza"], ["Marcás si vino o faltó", "11:00, Dr. Luis Consulta"], ["Ves quién viene y de dónde llegó", "10:00, Dra. Ana Limpieza"]]) {
    await pagina.locator(".p-paso", { hasText: paso }).tap();
    igual(await pagina.locator(".p-paso[aria-pressed=true]").allInnerTexts(), [paso], "el paso elegido");
    cierto((await fichaDice(pagina)).startsWith(dice), `con «${paso}», la ficha no arranca con «${dice}»`);
    await mismoAlto(`con «${paso}»`);
  }
  // No guardó nada en el navegador.
  igual(await pagina.evaluate(() => [window.localStorage.length, window.sessionStorage.length, document.cookie]), [0, 0, ""], "lo guardado en el navegador");
  if (process.env.CAPTURAS) await pagina.locator("#agenda").screenshot({ path: path.join(process.env.CAPTURAS, "agenda-390.png") });
  await celular.close();

  // Con el teclado, en la compu: cuando entra el foco se queda quieta sin cambiar nada, y se usa entera con Enter y la
  // barra, con el foco a la vista.
  const compu = await navegador.newContext({ viewport: { width: 1280, height: 800 } });
  const otra = await compu.newPage();
  await otra.goto(base, { waitUntil: "networkidle" });
  await otra.locator(".p-ag").scrollIntoViewIfNeeded();
  const alEntrar = await otra.evaluate(() => {
    const ficha = document.querySelector(".p-ag-ficha");
    const antes = [ficha.innerText, document.querySelector(".p-ag").dataset.demo];
    document.querySelector(".p-paso").focus();
    return new Promise((listo) => requestAnimationFrame(() => requestAnimationFrame(() => listo([antes, [ficha.innerText, document.querySelector(".p-ag").dataset.demo]]))));
  });
  igual([alEntrar[0][1], alEntrar[1][1]], ["sola", "quieta"], "la demostración antes y después de que entre el foco");
  igual(alEntrar[1][0], alEntrar[0][0], "la ficha cuando entra el foco");
  // Se sale y se vuelve a entrar con Tab, para que el foco sea el del teclado.
  await otra.keyboard.press("Shift+Tab");
  await otra.keyboard.press("Tab");
  const conFoco = () => otra.evaluate(() => {
    const e = document.activeElement;
    const estilo = getComputedStyle(e);
    return { que: e.textContent.replace(/\s+/g, " ").trim(), dentro: !!e.closest("#agenda"), contorno: estilo.outlineStyle !== "none" && parseFloat(estilo.outlineWidth) >= 2 };
  });
  const recorridos = [];
  for (let foco = await conFoco(); foco.dentro && recorridos.length < 30; foco = await conFoco()) {
    cierto(foco.contorno, `«${foco.que}» no muestra el foco`);
    recorridos.push(foco.que);
    if (foco.que.startsWith("11:00, Dra. Ana")) await otra.keyboard.press("Enter");
    await otra.keyboard.press("Tab");
  }
  // Los cuatro pasos, los diez horarios y el botón de la ficha del horario que se ocupó con Enter.
  igual(recorridos.slice(0, 4), ["Ves quién viene y de dónde llegó", "Ocupás un horario", "Recordás por WhatsApp", "Marcás si vino o faltó"], "lo primero que recorre el teclado");
  igual([recorridos.length, recorridos.at(-1)], [15, "Volver a ofrecerlo"], "lo que recorre el teclado en la agenda");
  igual(await horario(otra, "11:00", "Dra. Ana").innerText().then((t) => t.replace(/\s+/g, " ")), "11:00, Dra. Ana: Ocupado Por teléfono", "el horario ocupado con Enter");
  await horario(otra, "09:00", "Dra. Ana").focus();
  await otra.keyboard.press("Space");
  await otra.getByRole("button", { name: "Vino", exact: true }).focus();
  await otra.keyboard.press("Space");
  igual(await otra.getByRole("button", { name: "Vino", exact: true }).getAttribute("aria-pressed"), "true", "«Vino», marcado con la barra");
  cierto((await horario(otra, "09:00", "Dra. Ana").innerText()).includes("M. Vino"), "el turno no muestra que vino");
  if (process.env.CAPTURAS) await otra.locator("#agenda").screenshot({ path: path.join(process.env.CAPTURAS, "agenda-1280.png") });
  await compu.close();
});

prueba("con «reducir movimiento» nada se mueve solo, no hay zoom y la capa coral queda debajo del inicio", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ viewport: { width: 1280, height: 800 }, reducedMotion: "reduce" });
  const pagina = await contexto.newPage();
  await pagina.goto(base, { waitUntil: "networkidle" });
  await pagina.evaluate(() => document.fonts.ready);
  // Dos capturas de la página entera, con cinco segundos de diferencia: iguales.
  const primera = await pagina.screenshot({ fullPage: true });
  await pagina.waitForTimeout(5000);
  cierto(primera.equals(await pagina.screenshot({ fullPage: true })), "con «reducir movimiento», la página cambió sola en cinco segundos");
  if (process.env.CAPTURAS) await pagina.locator(".p-ini").screenshot({ path: path.join(process.env.CAPTURAS, "quieto-1280.png") });

  const quieto = () => pagina.evaluate(() => {
    const caja = (s) => document.querySelector(s).getBoundingClientRect();
    const [vista, capa, arriba, numero, frase] = [".p-ini-vista", ".p-ini-ov", ".p-ini-ov-arriba", ".p-ini-num", ".p-ini-frase"].map(caja);
    const estilo = (s) => getComputedStyle(document.querySelector(s));
    return {
      zoom: estilo(".p-ini-fach").transform, opacidad: estilo(".p-ini-ov").opacity, lugar: estilo(".p-ini-ov").position,
      debajo: capa.top >= vista.bottom - 0.5, enOrden: arriba.bottom <= numero.top + 1 && numero.bottom <= frase.top + 1 && frase.bottom <= capa.bottom,
      inicio: document.querySelector(".p-ini").offsetHeight, pantalla: window.innerHeight,
    };
  });
  const parado = await quieto();
  cierto(parado.zoom === "none" && parado.opacidad === "1" && parado.lugar === "relative" && parado.debajo && parado.enOrden, `con «reducir movimiento», la capa coral no es un bloque quieto debajo del inicio: ${JSON.stringify(parado)}`);
  cierto(parado.inicio < parado.pantalla * 2.2, `con «reducir movimiento», el inicio sigue midiendo ${parado.inicio} px`);
  await pagina.evaluate(() => window.scrollTo(0, window.innerHeight * 0.8));
  await pagina.waitForTimeout(200);
  igual((await quieto()).zoom, "none", "el zoom al bajar, con «reducir movimiento»");
  // La agenda queda quieta, pero se puede usar.
  await pagina.locator(".p-ag").scrollIntoViewIfNeeded();
  await horario(pagina, "09:00", "Dr. Luis").click();
  cierto((await fichaDice(pagina)).startsWith("09:00, Dr. Luis Ocupado"), "con «reducir movimiento», la agenda no responde al toque");

  // Responde si cambia con la página abierta: sin «reducir movimiento» vuelve el zoom, y al ponerlo otra vez se va.
  await pagina.emulateMedia({ reducedMotion: "no-preference" });
  await bajar(pagina, 0.5);
  const suelto = await inicioAhora(pagina);
  cierto(!SIN_ZOOM.includes(suelto.zoom) && suelto.fija, `al sacar «reducir movimiento» con la página abierta no vuelve el zoom: ${suelto.zoom}`);
  await pagina.emulateMedia({ reducedMotion: "reduce" });
  await pagina.waitForTimeout(200);
  const deNuevo = await quieto();
  cierto(deNuevo.zoom === "none" && deNuevo.lugar === "relative" && deNuevo.opacidad === "1", `al poner «reducir movimiento» con la página abierta, el zoom sigue: ${JSON.stringify(deNuevo)}`);
  await contexto.close();
});

prueba("cada botón apunta a donde debe", async ({ pagina, base }) => {
  const links = await linksDe(pagina);
  controlarWhatsApp(links);
  const destino = (texto) => links.filter((l) => l.texto === texto).map((l) => l.href);
  igual(destino("Ver un informe de ejemplo"), ["/informe/?id=ejemplo"], "«Ver un informe de ejemplo»");
  igual(destino("Probalo como cliente"), LINK_DEMO ? [LINK_DEMO] : [], "«Probalo como cliente»");
  igual(destino("Privacidad"), LINK_PRIVACIDAD ? [LINK_PRIVACIDAD] : [], "«Privacidad»");
  igual(destino("Cómo funciona"), ["#como"], "«Cómo funciona»");
  igual(destino("Tu agenda"), ["#agenda"], "«Tu agenda»");
  igual(destino("Precios"), ["#precios"], "«Precios»");
  igual(destino("TikTok").length + destino("YouTube").length, 2, "los links a TikTok y YouTube");
  cierto(destino("TikTok")[0].startsWith("https://www.tiktok.com/@"), "TikTok no va a TikTok");
  cierto(destino("YouTube")[0].startsWith("https://www.youtube.com/"), "YouTube no va a YouTube");
  // Las tres últimas son las anclas de la portada anterior: los links ya compartidos siguen cayendo en su sección.
  for (const ancla of ["negocios", "como", "agenda", "diagnostico", "precios", "preguntas", "contacto", "como-funciona", "pedi", "planes"]) {
    igual(await pagina.locator(`#${ancla}`).count(), 1, `las secciones con id «${ancla}»`);
  }
  // Ningún link queda vacío ni apunta a otro lado que los de arriba.
  const conocidos = new Set([...Object.keys(MENSAJES), "Ver un informe de ejemplo", "Probalo como cliente", "Privacidad", "Cómo funciona",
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
  cierto(informe.includes("Y si das turnos:") && !/no dan turnos|a medida/.test(informe), "el informe no separa los puntos de los turnos, u ofrece sistemas a medida");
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
  igual(await pagina.locator("#precios h3").allInnerTexts().then((t) => t.slice(1)), ["Aparecer", "Gestión", "Personalizado", "¿Necesitás un sistema a medida?"], "los planes y, aparte, los sistemas a medida");
  igual(await pagina.locator("#precios .p-plan").count(), 3, "las tarjetas de los planes");
  cierto(!CON_IMPORTE.test(await pagina.locator("#a-medida").innerText()), "los sistemas a medida muestran un importe");
  for (const linea of llms.split("\n").filter((l) => /a medida/.test(l))) cierto(!CON_IMPORTE.test(linea), `/llms.txt le pone un importe a los sistemas a medida: ${linea}`);
  // Personalizado: sin precio, y con su propio botón de WhatsApp. Los otros dos siguen mostrando el suyo.
  const tarjetas = await pagina.locator("#precios .p-plan").allInnerTexts();
  igual(tarjetas.map((t) => CON_IMPORTE.test(t)), [true, true, false], "las tarjetas que muestran un importe");
  cierto(tarjetas[2].includes("Lo armamos con vos") && tarjetas[2].includes("Armar mi plan"), "a la tarjeta de Personalizado le falta el titular o el botón");
  const lineas = llms.split("\n").filter((l) => l.includes("Personalizado"));
  cierto(lineas.length >= 2 && llms.includes("sin precio de lista"), "/llms.txt no cuenta el plan Personalizado");
  // Hay lugar para quien no da turnos, sin dar a entender que las reservas venden productos.
  for (const [donde, contenido] of [["la portada", html], ["/llms.txt", llms]]) cierto(contenido.includes("no es una tienda online"), `${donde} no aclara que no es una tienda online`);
  for (const linea of lineas.filter((l) => !l.includes("Aparecer"))) cierto(!CON_IMPORTE.test(linea), `/llms.txt le pone un importe a Personalizado: ${linea}`);
  igual(await pagina.locator("h1").count(), 1, "los h1");
  igual(await pagina.locator("#preguntas details").count(), 8, "las preguntas");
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
  igual(datos[1].mainEntity.length, 8, "las preguntas en los datos estructurados");
  igual(datos[1].mainEntity.map((p) => p.name), await pagina.locator("#preguntas summary > span:first-child").allInnerTexts(), "las preguntas, en la página y en los datos");
  cierto(/^USD \d+ a \d+$/.test(datos[0].priceRange ?? ""), "falta el rango de precios");
  for (const archivo of ["sitemap.xml", "robots.txt", "llms.txt", "compartir.png"]) {
    igual((await pagina.request.get(`${base}${archivo}`)).status(), 200, archivo);
  }
});

prueba("sin scroll horizontal ni nada cortado en 360, 390, 768, 1280, 1920 y 1366x650", async ({ navegador, base }) => {
  for (const [ancho, alto] of TAMANOS) {
    const contexto = await navegador.newContext({ viewport: { width: ancho, height: alto } });
    const pagina = await contexto.newPage();
    await pagina.goto(base, { waitUntil: "networkidle" });
    const medidas = await pagina.evaluate(() => {
      const raiz = document.documentElement;
      const ancho = raiz.clientWidth;
      // Lo que se lee o se toca no se sale del ancho de la pantalla. Los adornos no cuentan.
      const afuera = [...document.querySelectorAll("h1, h2, h3, p, a, button, summary, li, figure")]
        .filter((e) => !e.closest("[aria-hidden=true], .sr-only"))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.left < -0.5 || r.right > ancho + 0.5); })
        .map((e) => (e.textContent || "").trim().slice(0, 40));
      // Y lo que se toca mide 44 px de alto o más.
      const bajos = [...document.querySelectorAll("a, button, summary")]
        .filter((e) => !e.closest(".sr-only"))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height < 43.5; })
        .map((e) => `${(e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30)} (${Math.round(e.getBoundingClientRect().height)} px)`);
      // El inicio entra entero en la primera pantalla: el texto arranca debajo de la barra del menú y termina antes
      // del borde, y la ventana del miércoles a las 10:00 se ve por encima del texto.
      const caja = (s) => document.querySelector(s).getBoundingClientRect();
      const [barra, cuando, aviso, texto, coral] = [".p-ini-barra", ".p-ini-cuando", ".p-ini-aviso", ".p-ini-txt", "[data-meta]"].map(caja);
      const inicio = { barra: Math.round(barra.bottom), arranca: Math.round(cuando.top), termina: Math.round(aviso.bottom), alto: window.innerHeight,
        coral: Math.round((coral.top + coral.bottom) / 2), velo: Math.round(texto.top) };
      return { scroll: raiz.scrollWidth, ancho, cuerpo: document.body.scrollWidth, afuera, bajos, inicio };
    });
    const { inicio } = medidas;
    cierto(inicio.arranca >= inicio.barra + 8 && inicio.termina <= inicio.alto, `en ${ancho}x${alto}, el texto del inicio no entra en la pantalla: ${JSON.stringify(inicio)}`);
    cierto(inicio.coral > inicio.barra && inicio.coral < inicio.velo, `en ${ancho}x${alto}, la ventana de las 10:00 queda tapada: ${JSON.stringify(inicio)}`);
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
      // Las listas y los botones arrancan a la misma altura en las tres. («> ul»: la de las reservas va adentro de la de Aparecer.)
      for (const parte of ["> ul", ".p-boton"]) {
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
    if (process.env.CAPTURAS && alto >= 800 && (ancho === 390 || ancho === 1280)) {
      await pagina.screenshot({ path: path.join(process.env.CAPTURAS, `portada-${ancho}.png`) });
      await pagina.screenshot({ path: path.join(process.env.CAPTURAS, `portada-${ancho}-entera.png`), fullPage: true });
    }
    if (process.env.CAPTURAS && alto < 800) await pagina.screenshot({ path: path.join(process.env.CAPTURAS, `inicio-${ancho}x${alto}.png`) });
    if (process.env.CAPTURAS && alto >= 800 && ancho <= 1280) {
      await pagina.locator("#precios").screenshot({ path: path.join(process.env.CAPTURAS, `planes-${ancho}.png`) });
    }
    await contexto.close();
  }
});

prueba("el foco se ve en el menú y en los botones del inicio", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ viewport: { width: 1280, height: 800 } });
  const pagina = await contexto.newPage();
  await pagina.goto(base);
  // Con Tab: primero «Saltar al contenido», después el logo, el menú y los botones; todos con el foco a la vista.
  const orden = [];
  for (let i = 0; i < 7 + (WEB ? 1 : 0); i++) {
    await pagina.keyboard.press("Tab");
    const foco = await pagina.evaluate(() => {
      const e = document.activeElement;
      const estilo = getComputedStyle(e);
      return { que: (e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30), contorno: estilo.outlineStyle, grosor: parseFloat(estilo.outlineWidth) };
    });
    cierto(foco.contorno !== "none" && foco.grosor >= 2, `«${foco.que}» no muestra el foco`);
    orden.push(foco.que);
  }
  igual(orden, ["Saltar al contenido", "Aparecé, inicio", "Cómo funciona", "Tu agenda", "Precios", "Escribinos", "Pedí una demo de 10 minutos", ...(WEB ? ["Probalo como cliente"] : [])], "el orden del foco");
  await contexto.close();
});

prueba("lo que deja de verse en el inicio no agarra el foco, y al volver a verse lo recupera", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ viewport: { width: 1280, height: 800 } });
  const pagina = await contexto.newPage();
  await pagina.goto(base, { waitUntil: "networkidle" });
  const foco = () => pagina.evaluate(() => {
    const e = document.activeElement;
    return { que: (e.textContent || "").trim().slice(0, 27), cuerpo: e === document.body, seVe: e.matches(":focus-visible") };
  });
  // Con Tab hasta «Pedí una demo» y a bajar con la rueda: el texto se desvanece y suelta el foco.
  for (let i = 0; i < 15 && (await foco()).que !== "Pedí una demo de 10 minutos"; i++) await pagina.keyboard.press("Tab");
  igual((await foco()).que, "Pedí una demo de 10 minutos", "el foco antes de bajar");
  await bajar(pagina, 0.5);
  cierto((await foco()).cuerpo, "con el texto del inicio desvanecido, un botón que no se ve sigue con el foco");
  await bajar(pagina, 0.95);
  await bajar(pagina, 0);
  igual(await foco(), { que: "Pedí una demo de 10 minutos", cuerpo: false, seVe: true }, "al subir, el foco vuelve al botón donde estaba");

  // El menú, tapado por la capa coral, sigue en el recorrido de Tab y en el lector de pantalla (no queda inerte):
  // cuando recibe el foco, la página vuelve arriba y el menú se ve.
  await bajar(pagina, 0.95);
  const tapado = await pagina.evaluate(() => ({
    capa: Number(getComputedStyle(document.querySelector(".p-ini-ov")).opacity),
    inerte: !!document.querySelector(".p-ini-barra").closest("[inert]"),
  }));
  igual(tapado, { capa: 1, inerte: false }, "el menú con la capa coral puesta");
  await pagina.locator("main a, main button").first().focus();
  await pagina.keyboard.press("Shift+Tab");
  cierto(await pagina.evaluate(() => !!document.activeElement.closest(".p-ini-barra")), `Shift+Tab desde el contenido no llegó al menú: quedó en «${(await foco()).que}»`);
  await pagina.waitForFunction(() => window.scrollY < 5 && Number(getComputedStyle(document.querySelector(".p-ini-ov")).opacity) === 0)
    .catch(() => { throw new Error("el menú recibió el foco estando tapado y la página no volvió arriba para mostrarlo"); });
  cierto(await pagina.evaluate(() => !!document.activeElement.closest(".p-ini-barra")), "al volver arriba, el foco se fue del menú");

  // Si mientras tanto la persona siguió con Tab, el foco es suyo: al subir no se lo saca nadie.
  await pagina.locator(".p-ini-txt a").first().focus();
  await bajar(pagina, 0.95);
  await pagina.keyboard.press("Tab");
  const siguio = (await foco()).que;
  cierto(siguio && siguio !== "Pedí una demo de 10 minutos", "con el inicio tapado, Tab no sigue hacia la agenda");
  await pagina.evaluate(() => window.scrollTo(0, 0));
  await pagina.waitForFunction(() => !document.querySelector(".p-ini-txt").inert);
  igual((await foco()).que, siguio, "al subir se le sacó el foco a quien ya lo había movido");
  await contexto.close();
});

prueba("en alto contraste el texto no se pisa con la fachada y los botones se distinguen", async ({ navegador, base }) => {
  for (const [ancho, alto] of [[1280, 800], [390, 844]]) {
    const contexto = await navegador.newContext({ viewport: { width: ancho, height: alto }, forcedColors: "active" });
    const pagina = await contexto.newPage();
    await pagina.goto(base, { waitUntil: "networkidle" });
    const r = await pagina.evaluate(() => {
      const estilo = (s) => getComputedStyle(document.querySelector(s));
      const borde = (s) => parseFloat(estilo(s).borderTopWidth);
      return {
        activo: matchMedia("(forced-colors: active)").matches,
        fondoDelTexto: estilo(".p-ini-txt").backgroundColor,
        fondoDeLaPagina: getComputedStyle(document.documentElement).backgroundColor,
        bordes: { boton: borde(".p-boton"), paso: borde(".p-paso"), horario: borde(".p-ag-c"), ficha: borde(".p-ag-b") },
        elegido: estilo('.p-paso[aria-pressed="true"]').backgroundColor,
        sinElegir: estilo('.p-paso[aria-pressed="false"]').backgroundColor,
        barra: estilo(".p-ini-barra").backgroundColor,
      };
    });
    const en = `en alto contraste, a ${ancho} de ancho,`;
    cierto(r.activo, "el navegador de la prueba no emula el alto contraste");
    cierto(!/rgba\(.*, 0\)|transparent/.test(r.fondoDelTexto), `${en} el texto del inicio no tiene fondo propio y se pisa con las ventanas`);
    for (const [que, grosor] of Object.entries(r.bordes)) cierto(grosor >= 1, `${en} «${que}» queda sin borde: no se distingue de un texto`);
    cierto(r.elegido !== r.sinElegir, `${en} el paso elegido se ve igual que los demás`);
    // La barra conserva su fondo oscuro: el logo es un dibujo blanco.
    igual(r.barra, "rgb(28, 21, 48)", `${en} el fondo de la barra del menú`);
    await contexto.close();
  }
});

prueba("con la letra mínima del navegador agrandada, las horas de la agenda no se cortan", async ({ lanzar, base }) => {
  const navegador = await lanzar(["--blink-settings=minimumFontSize=24,minimumLogicalFontSize=24"]);
  try {
    for (const ancho of [390, 1280]) {
      const contexto = await navegador.newContext({ viewport: { width: ancho, height: 800 } });
      const pagina = await contexto.newPage();
      await pagina.goto(base, { waitUntil: "networkidle" });
      const horas = await pagina.evaluate(() => [...document.querySelectorAll(".p-ag-hora:not(.p-ag-molde)")].map((e) => {
        const texto = document.createRange();
        texto.selectNodeContents(e);
        return { letra: parseFloat(getComputedStyle(e).fontSize), caja: e.getBoundingClientRect().width, texto: texto.getBoundingClientRect().width };
      }));
      cierto(horas.length >= 5, "no encontré las horas de la agenda");
      for (const h of horas) cierto(h.texto <= h.caja + 0.5, `a ${ancho} de ancho, la hora mide ${h.texto.toFixed(0)} px y su columna ${h.caja.toFixed(0)}: se corta`);
      // Los nombres de arriba siguen encima de sus columnas: cada fila es una grilla aparte y tienen que medir igual.
      const columnas = await pagina.evaluate(() => [...document.querySelectorAll(".p-ag-fila")].map((f) => [...f.children].slice(1).map((c) => Math.round(c.getBoundingClientRect().left))));
      for (const fila of columnas) igual(fila, columnas[0], `a ${ancho} de ancho, las columnas de una fila de la agenda no coinciden con las del encabezado`);
      await contexto.close();
    }
  } finally {
    await navegador.close();
  }
});

prueba("en 280 de ancho (un plegable cerrado) la barra y los precios entran", async ({ navegador, base }) => {
  const contexto = await navegador.newContext({ viewport: { width: 280, height: 653 } });
  const pagina = await contexto.newPage();
  await pagina.goto(base, { waitUntil: "networkidle" });
  const r = await pagina.evaluate(() => {
    const caja = (e) => e.getBoundingClientRect();
    const barra = caja(document.querySelector(".p-ini-barra"));
    return {
      sobra: document.documentElement.scrollWidth - window.innerWidth,
      barra: [...document.querySelectorAll(".p-ini-barra > a")].map((a) => caja(a)).every((c) => c.left >= barra.left && c.right <= barra.right && c.width > 40),
      precios: [...document.querySelectorAll("#precios span")].filter((s) => /^\$\d/.test(s.textContent.trim())).map((s) => caja(s).right),
    };
  });
  cierto(r.sobra <= 0, `hay scroll horizontal de ${r.sobra} px`);
  cierto(r.barra, "el logo o «Escribinos» se salen de la barra del menú");
  cierto(r.precios.length >= 2 && r.precios.every((x) => x <= 280), `un precio se sale de la pantalla: termina en ${r.precios.map((x) => x.toFixed(0)).join(", ")}`);
  await contexto.close();
});

// El número del informe llega en el link y lo puede escribir cualquiera: no tiene que poder llevar el pedido a otra
// ruta de la API. Navegador aparte: acá los pedidos a la API se atajan y se anotan, no son una falla.
prueba("el informe pide solo su propio número, aunque el link traiga «../»", async ({ lanzar, base }) => {
  const navegador = await lanzar([]);
  try {
    const casos = [
      ["abc123def456", "/api/diagnosticos/abc123def456"],
      ["../../api/locales", "/api/diagnosticos/..%2F..%2Fapi%2Flocales"],
      ["a?b=c#d", "/api/diagnosticos/a%3Fb%3Dc%23d"],
      // Un punto o dos a secas no se pueden codificar: el navegador los lee como «esta carpeta» y «la de arriba».
      [".", "/api/diagnosticos/-"],
      ["..", "/api/diagnosticos/-"],
    ];
    for (const [id, esperada] of casos) {
      const pagina = await navegador.newPage();
      const pedidas = [];
      await pagina.route((url) => !url.href.startsWith(base), (ruta) => {
        const url = new URL(ruta.request().url());
        pedidas.push(url.pathname + url.search);
        return ruta.fulfill({ status: 404, contentType: "application/json", body: '{"detail":"No existe ese diagnóstico"}' });
      });
      await pagina.goto(`${base}informe/?id=${encodeURIComponent(id)}`, { waitUntil: "networkidle" });
      igual(pedidas, [esperada], `lo que pide el informe con ?id=${id}`);
      await pagina.close();
    }
  } finally {
    await navegador.close();
  }
});

// --- Corrida ---

const { chromium } = await cargarPlaywright();
const servidor = await servir();
const base = `http://127.0.0.1:${servidor.address().port}/`;
const ejecutable = process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {};
const navegador = await chromium.launch(ejecutable);
/** Otro navegador, con las opciones que pida la prueba. Lo cierra ella. */
const lanzar = (args) => chromium.launch({ ...ejecutable, args });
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
    await hacer({ pagina, base, navegador: vigilado, lanzar });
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
