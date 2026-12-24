// Mira la portada ya compilada (out/index.html): la sección «Reservas con IA (beta)», sus links y lo que no puede decir.
// Después de npm run build, con las mismas variables: RESERVAS_WEB_URL y NEXT_PUBLIC_DEMO_URL. Sin ellas, controla que los
// links no salgan (un botón que no lleva a ningún lado es peor que ninguno). No abre la red.
import { access, readFile } from "node:fs/promises";

const html = await readFile(new URL("../out/index.html", import.meta.url), "utf8");
const inicio = html.indexOf('<section aria-labelledby="reservas"');
const seccion = html.slice(inicio, html.indexOf("</section>", inicio)).replace(/<!-- -->/g, "");
const texto = seccion.replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/\s+/g, " ");
const links = [...seccion.matchAll(/<a href="([^"]*)"/g)].map((m) => m[1].replace(/&amp;/g, "&"));

const fallas = [];
const controlar = (bien, falla) => bien || fallas.push(falla);

controlar(inicio > 0, "no está la sección de reservas");
for (const dice of ["Reservas con IA (beta)", "Gratis hasta el 31/3/2027", "$45.000 por mes", "Primer mes $22.500 para los primeros 10 clientes",
  "Tus pacientes reservan desde Claude, un link o un QR.", "Vos ves todo en tu agenda.", "Más adelante, la seña va a ir a tu Mercado Pago.",
  "el cobro de señas todavía no está activo: lo vamos a activar con cada negocio", "datos inventados"]) {
  controlar(texto.includes(dice), `no dice «${dice}»`);
}
// El cobro de señas no está activo: solo se lo nombra en el paso que lo aclara, y la pregunta frecuente lo dice (en la
// página y en los datos para buscadores).
controlar(texto.match(/seña/gi)?.length === 2, "habla de señas fuera del paso que aclara que no están activas");
const FAQ = "Está en beta y es gratis hasta el 31/3/2027. El cobro de señas todavía no está activo";
const datos = html.match(/<script type="application\/ld\+json">.*?<\/script>/gs)?.join("") ?? "";
controlar(html.slice(html.indexOf('id="preguntas"'), html.indexOf('id="pedi"')).includes(FAQ), "falta la pregunta sobre Reservas");
controlar(datos.includes("¿Qué es Reservas con IA?") && datos.includes(FAQ), "falta la pregunta sobre Reservas en los datos para buscadores");
// Todavía no hay clientes: nada de testimonios ni de resultados.
controlar(!/te llena|agenda llena|testimonio|nuestros clientes|\d+ ?%/i.test(texto), "promete resultados o habla de clientes");

const web = (process.env.RESERVAS_WEB_URL ?? "").trim().replace(/\/+$/, "");
const demo = (process.env.NEXT_PUBLIC_DEMO_URL ?? "").trim().replace(/\s+/g, "%20");
const esperados = [...(web ? [`${web}/reservar/?n=consultorio-demo`] : []), ...(demo ? [demo] : []), ...(web ? [`${web}/reservar/privacidad/`] : [])];
controlar(JSON.stringify(links) === JSON.stringify(esperados), `los links son ${JSON.stringify(links)}, y tenían que ser ${JSON.stringify(esperados)}`);

// El destino de la demo no está escrito en el código: ni un número, ni un mail, ni la dirección del puente.
for (const archivo of ["../lib/reservas.ts", "../components/ReservasBeta.tsx"]) {
  const codigo = await readFile(new URL(archivo, import.meta.url), "utf8");
  controlar(!/\d{8,}|wa\.me|[\w.]+@[\w-]+\.\w|onrender\.com|https:\/\/[a-z]/i.test(codigo), `${archivo} tiene un número, un mail o una dirección`);
}
await access(new URL("../out/reservas-agenda.jpg", import.meta.url)).catch(() => fallas.push("falta la captura"));

for (const falla of fallas) console.error(`✘ ${falla}`);
console.log(fallas.length ? `Fallaron ${fallas.length}` : `La portada está bien (${links.length} links en la sección de reservas)`);
process.exit(fallas.length ? 1 : 0);
