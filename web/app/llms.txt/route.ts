// /llms.txt: resumen de Aparecé para asistentes de IA. Se arma en el build con los mismos datos que la portada
// (precios, promo, preguntas, WhatsApp), así nunca queda desfasado: si cambian en lib/portada.ts, cambia acá solo.
import { telefonoLegible } from "@/lib/api";
import { planes, precioPrimerMes } from "@/lib/informe";
import { NOTA_PRECIOS, OFERTA_PUBLICA, PRECIOS_AFUERA, REDES, WHATSAPP_PORTADA } from "@/lib/portada";

export const dynamic = "force-static";

const WEB = "https://aparece.com.ar/";

function texto(): string {
  const [medicion, gestion] = planes(OFERTA_PUBLICA);
  const lineaPlan = (p: typeof medicion) => {
    const afuera = PRECIOS_AFUERA[p.nombre];
    const partes = [`- ${p.nombre}: ${p.precio} por mes en Argentina.`];
    if (afuera) partes.push(`Fuera de Argentina, ${afuera.mes} por mes.`);
    if (p.condicion) partes.push(`${p.condicion}.`);
    return partes.join(" ");
  };
  const lineaAnual = (p: typeof medicion) => {
    const afuera = PRECIOS_AFUERA[p.nombre]?.anio;
    return p.anual ? `${p.nombre} ${p.anual}${afuera ? ` (${afuera})` : ""}` : null;
  };
  const anual = [lineaAnual(medicion), lineaAnual(gestion)].filter(Boolean).join(", ");
  const primerMes = [medicion, gestion]
    .map((p) => {
      const pesos = precioPrimerMes(p.precio);
      const afuera = PRECIOS_AFUERA[p.nombre]?.primerMes;
      return pesos ? `${p.nombre} ${pesos}${afuera ? ` (${afuera})` : ""}` : null;
    })
    .filter(Boolean)
    .join(", ");

  const redes = REDES.length ? `\n## Redes\n\n${REDES.map((r) => `- ${r.nombre}: ${r.url}`).join("\n")}\n` : "";

  return `# Aparecé

> Aparecé mide si ChatGPT, Gemini y Claude recomiendan a un negocio local cuando la gente busca su rubro en su zona, y quién aparece en su lugar. Es un producto de Oblicua Labs. Se contrata 100% online, por WhatsApp.

## Qué hace

- Diagnóstico gratis: le hacemos a ChatGPT, Gemini y Claude las preguntas que haría un cliente que busca lo que vende el negocio en su zona. El informe muestra un puntaje de 0 a 100, en qué puesto aparece el negocio, si la IA da bien sus datos y a quién recomienda en su lugar.
- Plan Medición: el diagnóstico todos los meses, el puntaje y cómo cambia de un mes a otro, y un plan de acción con 5 recomendaciones concretas.
- Plan Gestión: todo lo de Medición, más optimizar la ficha de Google, responder reseñas, preguntas frecuentes para la web del negocio y sus datos unificados en directorios. Una charla mensual de 20 minutos. ${gestion.nota ?? ""}
- Para el diagnóstico pedimos solo el nombre del negocio y su zona. Nunca pedimos contraseñas: para la ficha de Google se pide acceso de administrador.

## Zonas

Negocios locales de habla hispana de cualquier país: gastronomía, odontología, estética y otros rubros que la gente busca cerca.

## Planes y precios

${lineaPlan(medicion)}
${lineaPlan(gestion)}
${anual ? `- Plan anual: 12 meses por el precio de 10, con el precio fijo: ${anual}. Si el cliente se va antes, se devuelve lo que no usó.\n` : ""}- ${OFERTA_PUBLICA.promo}${primerMes ? `: ${primerMes}` : ""}.
- ${NOTA_PRECIOS}

## Lo que no prometemos

Aparecé no manipula a la IA ni promete que la IA va a nombrar al negocio. Medimos qué responde y ordenamos los datos reales del negocio para mejorar las señales que la IA suele usar.

## Contacto

- Web: ${WEB}
- WhatsApp: ${telefonoLegible(WHATSAPP_PORTADA)} (https://wa.me/${WHATSAPP_PORTADA})
- Informe de ejemplo: ${WEB}informe/?id=ejemplo
${redes}`;
}

export function GET() {
  return new Response(texto(), { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
