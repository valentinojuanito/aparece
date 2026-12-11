import type { Metadata } from "next";
import Link from "next/link";
import { LinkDiagnostico } from "@/components/LinkDiagnostico";
import { LinksConsumidor } from "@/components/LinksConsumidor";
import { LogoAparece, LogoOblicua } from "@/components/Logo";
import { telefonoLegible } from "@/lib/api";
import { COBROS_ACTIVOS } from "@/lib/cobros";
import { planes, precioPrimerMes } from "@/lib/informe";
import {
  ID_EJEMPLO,
  NOTA_PRECIOS,
  OFERTA_PUBLICA,
  PRECIOS_AFUERA,
  PREGUNTAS_FRECUENTES,
  RANGO_PRECIOS,
  REDES,
  WHATSAPP_PORTADA,
} from "@/lib/portada";

// Portada pública de Aparecé (aparece.com.ar). Se vende 100% online: todo lleva a pedir el diagnóstico por WhatsApp.
// Página estática, sin llamadas a la API: carga al instante aunque la API esté dormida.

const DESCRIPCION =
  "Medimos si ChatGPT, Gemini y Claude recomiendan tu negocio cuando la gente busca en tu zona, y quién aparece en tu lugar. Pedí tu diagnóstico gratis por WhatsApp.";

export const metadata: Metadata = {
  title: "Aparecé · ¿La IA recomienda tu negocio?",
  description: DESCRIPCION,
  openGraph: {
    title: "¿ChatGPT, Gemini y Claude recomiendan tu negocio?",
    description: DESCRIPCION,
    siteName: "Aparecé",
    locale: "es_AR",
    type: "website",
    images: [{ url: "/compartir.png", width: 1200, height: 630, alt: "Aparecé: ¿la IA recomienda tu negocio?" }],
  },
  twitter: { card: "summary_large_image", images: ["/compartir.png"] },
  alternates: { canonical: "/" },
};

const LINK_EJEMPLO = `/informe/?id=${ID_EJEMPLO}`;

const PASOS = [
  {
    titulo: "Medimos qué responden ChatGPT, Gemini y Claude en tu zona.",
    detalle: "Con las mismas preguntas que les hace un cliente cuando busca lo que vendés.",
  },
  {
    titulo: "Te mostramos tu puntaje, tus datos y quién sale en tu lugar.",
    detalle: "En un informe para leer en el celular o bajar en PDF.",
  },
  {
    titulo: "Si querés, arreglamos tu ficha de Google, reseñas y directorios para que te puedan recomendar.",
    detalle: "Con el plan Gestión. Nunca te pedimos contraseñas.",
  },
];

// Respuesta de muestra, con los negocios inventados del informe de ejemplo.
const MUESTRA = ["Bodegón Don Ramón", "Pizzería La Esquina", "Café del Bosque", "Verde Bistró"];

// Datos estructurados para buscadores y asistentes: quién es Aparecé y sus preguntas frecuentes.
const URL_SITIO = "https://aparece.com.ar/";
const DATOS_ESTRUCTURADOS = [
  {
    "@context": "https://schema.org",
    "@type": "ProfessionalService",
    name: "Aparecé",
    url: URL_SITIO,
    description: DESCRIPCION,
    telephone: `+${WHATSAPP_PORTADA}`,
    priceRange: RANGO_PRECIOS,
    areaServed: "Negocios de habla hispana de cualquier país",
    parentOrganization: { "@type": "Organization", name: "Oblicua Labs" },
    sameAs: REDES.map((r) => r.url),
  },
  {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: PREGUNTAS_FRECUENTES.map((p) => ({
      "@type": "Question",
      name: p.pregunta,
      acceptedAnswer: { "@type": "Answer", text: p.respuesta },
    })),
  },
];

/** JSON dentro de <script>: se escapa «<» para que ningún texto pueda cerrar la etiqueta. */
const jsonLd = (datos: unknown) => JSON.stringify(datos).replace(/</g, "\\u003c");

const BOTON_PRINCIPAL =
  "inline-flex items-center justify-center rounded-full bg-marca px-6 py-3.5 text-center text-[16px] font-semibold text-white shadow-[0_6px_18px_rgba(91,33,182,0.22)] hover:opacity-90 sm:whitespace-nowrap";

export default function Portada() {
  const planesPublicos = planes(OFERTA_PUBLICA);
  return (
    <div className="min-h-screen bg-papel text-slate-900">
      {DATOS_ESTRUCTURADOS.map((datos) => (
        <script
          key={datos["@type"]}
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: jsonLd(datos) }}
        />
      ))}
      <header className="mx-auto flex max-w-[1040px] items-center justify-between px-4 pt-5 sm:px-6">
        <Link href="/" aria-label="Aparecé, inicio">
          <LogoAparece alto={30} />
        </Link>
        <div className="flex flex-col items-end gap-1">
          <Link href={LINK_EJEMPLO} className="text-sm font-medium text-slate-600 hover:text-marca">
            Informe de ejemplo
          </Link>
          {COBROS_ACTIVOS && <LinksConsumidor className="text-slate-500" />}
        </div>
      </header>

      <main>
        <section className="mx-auto max-w-[1040px] px-4 pt-10 pb-16 sm:px-6 sm:pt-16 lg:grid lg:grid-cols-[1.15fr_0.85fr] lg:items-center lg:gap-14 lg:pb-24">
          <div>
            <h1 className="titular text-[31px] font-bold leading-[1.08] sm:text-[44px] lg:text-[50px]">
              ¿ChatGPT, Gemini y Claude recomiendan tu negocio cuando la gente busca en tu zona?
            </h1>
            <p className="mt-5 max-w-[52ch] text-[18px] leading-relaxed text-slate-600">
              Medimos cómo te ven las IA frente a tu competencia: si te nombran, en qué puesto y a quién recomiendan
              en tu lugar.
            </p>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:flex-wrap">
              <LinkDiagnostico className={BOTON_PRINCIPAL}>
                Pedí tu diagnóstico gratis por WhatsApp
              </LinkDiagnostico>
              <Link
                href={LINK_EJEMPLO}
                className="inline-flex items-center justify-center rounded-full border border-marca/30 bg-white px-6 py-3.5 text-center text-[16px] font-semibold text-marca hover:bg-marca-claro sm:whitespace-nowrap"
              >
                Ver un informe de ejemplo
              </Link>
            </div>
            <p className="mt-4 text-sm text-slate-500">El diagnóstico es gratis y no te compromete a nada.</p>
          </div>

          <figure className="mt-12 rounded-3xl bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.05),0_12px_32px_rgba(91,33,182,0.09)] sm:p-7 lg:mt-0">
            <p className="text-sm text-slate-500">Le preguntamos a ChatGPT:</p>
            <p className="mt-1 text-lg font-medium leading-snug">«¿Dónde comer rico en el centro de La Plata?»</p>
            <p className="mt-5 text-sm text-slate-500">Respondió recomendando, en este orden:</p>
            <ol className="mt-2 space-y-2">
              {MUESTRA.map((n, i) => (
                <li key={n} className="flex items-baseline gap-3 text-[17px]">
                  <span className="w-5 shrink-0 text-right text-sm tabular-nums text-slate-400">{i + 1}</span>
                  <span>{n}</span>
                </li>
              ))}
            </ol>
            <p className="mt-4 border-t border-slate-200 pt-4 text-[17px] font-semibold text-red-700">
              Tu negocio no aparece en la respuesta.
            </p>
            <figcaption className="mt-3 text-xs text-slate-400">Ejemplo con negocios inventados.</figcaption>
          </figure>
        </section>

        <section aria-labelledby="como-funciona" className="bg-white">
          <div className="mx-auto max-w-[1040px] px-4 py-14 sm:px-6 sm:py-16">
            <h2 id="como-funciona" className="titular text-[28px] font-semibold leading-tight sm:text-[32px]">
              Cómo funciona
            </h2>
            <ol className="mt-8 grid gap-8 sm:grid-cols-3 sm:gap-10">
              {PASOS.map((p, i) => (
                <li key={p.titulo} className="border-t-2 border-marca pt-4">
                  <span className="titular text-[15px] font-semibold text-marca">Paso {i + 1}</span>
                  <p className="mt-2 text-[18px] font-semibold leading-snug">{p.titulo}</p>
                  <p className="mt-2 text-[16px] leading-relaxed text-slate-600">{p.detalle}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section aria-labelledby="planes" className="bg-marca text-white">
          <div className="mx-auto max-w-[1040px] px-4 py-14 sm:px-6 sm:py-16">
            <h2 id="planes" className="titular text-[28px] font-semibold leading-tight sm:text-[32px]">
              Planes y precios
            </h2>
            <p className="mt-2 max-w-[60ch] text-[17px] leading-relaxed text-white/85">
              El diagnóstico es gratis. Si después querés seguir, elegís uno de estos planes.
            </p>
            <p className="mt-5 inline-block rounded-2xl bg-white px-4 py-1.5 text-sm font-semibold text-marca">
              {OFERTA_PUBLICA.promo}
            </p>
            <div className="mt-6 grid gap-4 sm:grid-cols-2">
              {planesPublicos.map((p) => (
                <div key={p.nombre} className="flex flex-col rounded-2xl bg-white/10 p-5 sm:p-6">
                  <h3 className="titular text-lg font-semibold">Plan {p.nombre}</h3>
                  <p className="mt-1 text-[30px] font-bold tabular-nums">
                    {p.precio}
                    <span className="ml-1 text-sm font-medium text-white/75">por mes</span>
                  </p>
                  {p.anual && (
                    <p className="text-sm text-white/85">
                      o <span className="whitespace-nowrap tabular-nums">{p.anual}</span> pagando el año
                    </p>
                  )}
                  {precioPrimerMes(p.precio) && (
                    <p className="text-sm text-white/85">
                      Primer mes: <strong className="tabular-nums">{precioPrimerMes(p.precio)}</strong> con el 50% de
                      descuento
                    </p>
                  )}
                  {PRECIOS_AFUERA[p.nombre] && (
                    <p className="mt-1 text-sm text-white/85">
                      Fuera de Argentina: <span className="whitespace-nowrap tabular-nums">{PRECIOS_AFUERA[p.nombre].mes}</span> por
                      mes
                      <span className="block">
                        Primer mes:{" "}
                        <span className="whitespace-nowrap tabular-nums">{PRECIOS_AFUERA[p.nombre].primerMes}</span> con
                        el 50% de descuento
                      </span>
                    </p>
                  )}
                  {p.condicion && <p className="mt-1 text-sm font-semibold text-white">{p.condicion}</p>}
                  <ul className="mt-4 flex-1 space-y-2 text-[15px] leading-snug text-white/90">
                    {p.puntos.map((x) => (
                      <li key={x} className="flex gap-2">
                        <span aria-hidden className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-white/70" />
                        {x}
                      </li>
                    ))}
                  </ul>
                  {p.nota && <p className="mt-4 text-[13px] text-white/70">{p.nota}</p>}
                </div>
              ))}
            </div>
            <p className="mt-5 max-w-[70ch] text-sm leading-relaxed text-white/75">
              {NOTA_PRECIOS}
            </p>
          </div>
        </section>

        <section aria-labelledby="preguntas" className="bg-white">
          <div className="mx-auto max-w-[1040px] px-4 py-14 sm:px-6 sm:py-16">
            <h2 id="preguntas" className="titular text-[28px] font-semibold leading-tight sm:text-[32px]">
              Preguntas frecuentes
            </h2>
            <div className="mt-6 max-w-[760px] divide-y divide-slate-200 border-y border-slate-200">
              {PREGUNTAS_FRECUENTES.map((p) => (
                <details key={p.pregunta} className="group py-4">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-[18px] font-semibold leading-snug [&::-webkit-details-marker]:hidden">
                    {p.pregunta}
                    <span
                      aria-hidden
                      className="shrink-0 text-2xl font-normal leading-none text-marca transition-transform group-open:rotate-45"
                    >
                      +
                    </span>
                  </summary>
                  <p className="mt-3 max-w-[65ch] text-[16px] leading-relaxed text-slate-600">{p.respuesta}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section aria-labelledby="pedi" className="mx-auto max-w-[1040px] px-4 py-16 sm:px-6 sm:py-20">
          <h2 id="pedi" className="titular text-[30px] font-bold leading-tight sm:text-[40px]">
            Pedí tu diagnóstico gratis
          </h2>
          <p className="mt-3 max-w-[55ch] text-[18px] leading-relaxed text-slate-600">
            Escribinos por WhatsApp con el nombre de tu negocio y tu zona. Te mandamos el informe por el mismo chat.
          </p>
          <div className="mt-7 flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-5">
            <LinkDiagnostico className={BOTON_PRINCIPAL}>
              Pedí tu diagnóstico gratis por WhatsApp
            </LinkDiagnostico>
            <p className="text-sm text-slate-500">
              O escribinos al <span className="tabular-nums">{telefonoLegible(WHATSAPP_PORTADA)}</span>
            </p>
          </div>
          <p className="mt-10 max-w-[64ch] border-t border-slate-200 pt-5 text-[15px] leading-relaxed text-slate-600">
            No manipulamos a la IA ni prometemos que te nombre: medimos qué responde y ordenamos tus datos reales para
            mejorar tu visibilidad.
          </p>
        </section>
      </main>

      <footer className="mx-auto flex max-w-[1040px] flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 pb-10 text-[13px] text-slate-500 sm:px-6">
        <div className="flex items-center gap-2">
          <span>Aparecé es un producto de</span>
          <LogoOblicua alto={13} />
        </div>
        {REDES.length > 0 && (
          <ul className="flex items-center gap-4" aria-label="Redes de Aparecé">
            {REDES.map((r) => (
              <li key={r.url}>
                <a href={r.url} target="_blank" rel="noreferrer" className="underline-offset-4 hover:text-marca hover:underline">
                  {r.nombre}
                </a>
              </li>
            ))}
          </ul>
        )}
      </footer>
    </div>
  );
}
