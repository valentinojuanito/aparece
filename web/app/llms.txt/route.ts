// /llms.txt: resumen de Aparecé para asistentes de IA. Se arma en el build con los mismos datos que la portada
// (precios, promo, preguntas, WhatsApp), así nunca queda desfasado: si cambian en lib/portada.ts, cambia acá solo.
import { telefonoLegible } from "@/lib/api";
import { PLAN_PERSONALIZADO, planes, precioPrimerMes } from "@/lib/informe";
import {
  NOTA_FICHA,
  NOTA_PRECIOS,
  OFERTA_PUBLICA,
  PARA_QUIENES,
  PRECIO_PROFESIONAL_EXTRA,
  PRECIOS_AFUERA,
  REDES,
  RESERVAS_BETA,
  SISTEMA_A_MEDIDA,
  WHATSAPP_PORTADA,
} from "@/lib/portada";
import { LINK_CONSULTORIO_DEMO } from "@/lib/reservas";

export const dynamic = "force-static";

const WEB = "https://aparece.com.ar/";

/** Lo que trae un plan, en una línea: «Uno; dos; y tres». `seguido`: va en medio de una frase, sin mayúscula al empezar. */
function listado(puntos: string[], seguido = false): string {
  const partes = puntos.map((p, i) => (i || seguido ? p[0].toLowerCase() + p.slice(1) : p));
  return partes.length > 1 ? `${partes.slice(0, -1).join("; ")}; y ${partes[partes.length - 1]}` : partes.join("");
}

function texto(): string {
  // «medicion» es el plan que el cliente ve como «Aparecer».
  const [medicion, gestion] = planes(OFERTA_PUBLICA);
  const lineaPlan = (p: typeof medicion) => {
    const afuera = PRECIOS_AFUERA[p.clave];
    const partes = [`- ${p.nombre}: ${p.precio} por mes en Argentina.`];
    if (afuera) partes.push(`Fuera de Argentina, ${afuera.mes} por mes.`);
    if (p.condicion) partes.push(`${p.condicion}.`);
    return partes.join(" ");
  };
  const lineaAnual = (p: typeof medicion) => {
    const afuera = PRECIOS_AFUERA[p.clave]?.anio;
    return p.anual ? `${p.nombre} ${p.anual}${afuera ? ` (${afuera})` : ""}` : null;
  };
  const anual = [lineaAnual(medicion), lineaAnual(gestion)].filter(Boolean).join(", ");
  const primerMes = [medicion, gestion]
    .map((p) => {
      const pesos = precioPrimerMes(p.precio);
      const afuera = PRECIOS_AFUERA[p.clave]?.primerMes;
      return pesos ? `${p.nombre} ${pesos}${afuera ? ` (${afuera})` : ""}` : null;
    })
    .filter(Boolean)
    .join(", ");

  const redes = REDES.length ? `\n## Redes\n\n${REDES.map((r) => `- ${r.nombre}: ${r.url}`).join("\n")}\n` : "";

  return `# Aparecé

> Aparecé es para negocios locales de cualquier rubro, den turnos o no. Mide si ChatGPT, Gemini y Claude nombran al negocio cuando la gente busca su rubro en su zona. A los que dan turnos les suma las reservas: sus clientes reservan desde un link, un QR o hablando con su asistente de IA, y el negocio lo ve en su agenda. Es un producto de Oblicua Labs. Se contrata 100% online, por WhatsApp.

## Qué hace

- Reservas (en beta): una página de reservas con link y QR, y reservas desde un asistente de IA. Hoy funciona con Claude, cuando la persona conecta Aparecé una vez. El negocio ve su agenda en el celular, ocupa los horarios que da por teléfono, recuerda el turno por WhatsApp con un mensaje ya escrito que manda él y marca si la persona vino o faltó. La persona cancela sin llamar. De cada persona se guarda nombre, teléfono y, si lo quiere dejar, mail: nunca el motivo de la consulta.
- Diagnóstico gratis: le hacemos a ChatGPT, Gemini y Claude las preguntas que haría un cliente que busca lo que vende el negocio en su zona. El informe muestra un puntaje de 0 a 100, en qué puesto aparece el negocio, si la IA da bien sus datos y a quién recomienda en su lugar.
- Plan ${medicion.nombre}: ${listado(medicion.puntos)}. Es para cualquier negocio, dé turnos o no.${medicion.siDasTurnos ? ` Si da turnos, suma: ${listado(medicion.siDasTurnos, true)}.` : ""}
- Plan ${gestion.nombre}: ${listado(gestion.puntos)}. ${gestion.nota ?? ""}
- Plan ${PLAN_PERSONALIZADO.nombre}: ${listado(PLAN_PERSONALIZADO.puntos)}. ${PLAN_PERSONALIZADO.paraQuien}
- ${NOTA_FICHA}
- Sistemas a medida, aparte de los planes: ${SISTEMA_A_MEDIDA.detalle}
- Para el diagnóstico pedimos solo el nombre del negocio y su zona. Nunca pedimos contraseñas: para la ficha de Google se pide acceso de administrador.

## Para qué negocios

Negocios locales de habla hispana de cualquier país, de los rubros que la gente busca cerca. Por ejemplo:

${PARA_QUIENES.map((g) => `- ${g.titulo}: ${g.rubros.join(", ").toLowerCase()}.`).join("\n")}

Las reservas son para turnos: Aparecé no es una tienda online ni cobra los productos del negocio.

## Planes y precios

${lineaPlan(medicion)}
${lineaPlan(gestion)}
- ${PLAN_PERSONALIZADO.nombre}: sin precio de lista. Se arma y se presupuesta con cada negocio, por WhatsApp.
${anual ? `- Plan anual: 12 meses por el precio de 10, con el precio fijo: ${anual}. Si el cliente se va antes, se devuelve lo que no usó.\n` : ""}- ${OFERTA_PUBLICA.promo}${primerMes ? `: ${primerMes}` : ""}.
- ${RESERVAS_BETA.titulo}. ${RESERVAS_BETA.detalle}
- Desde el cuarto profesional, ${PRECIO_PROFESIONAL_EXTRA} por mes cada uno.
- ${NOTA_PRECIOS}

## Lo que no prometemos

Aparecé no manipula a la IA ni promete que la IA va a nombrar al negocio. Medimos qué responde y ordenamos los datos reales del negocio para mejorar las señales que la IA suele usar.

## Contacto

- Web: ${WEB}
- WhatsApp: ${telefonoLegible(WHATSAPP_PORTADA)} (https://wa.me/${WHATSAPP_PORTADA})
- Informe de ejemplo: ${WEB}informe/?id=ejemplo
${LINK_CONSULTORIO_DEMO ? `- Consultorio de demostración, para probar una reserva (datos inventados): ${LINK_CONSULTORIO_DEMO}\n` : ""}${redes}`;
}

export function GET() {
  return new Response(texto(), { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
