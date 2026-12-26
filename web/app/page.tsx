import type { Metadata } from "next";
import type { ReactNode } from "react";
import Link from "next/link";
import { LinkWhatsApp } from "@/components/LinkWhatsApp";
import { LogoAparece } from "@/components/Logo";
import { Formas } from "@/components/portada/Formas";
import { Inicio } from "@/components/portada/Inicio";
import { TuDia } from "@/components/portada/TuDia";
import { PLAN_PERSONALIZADO, SI_DAS_TURNOS, planes, precioPrimerMes } from "@/lib/informe";
import {
  ID_EJEMPLO,
  MENSAJES,
  NOTA_FICHA,
  NOTA_PLANES,
  OFERTA_PUBLICA,
  PARA_QUIENES,
  PREGUNTAS_FRECUENTES,
  RANGO_PRECIOS,
  REDES,
  RESERVAS_BETA,
  SISTEMA_A_MEDIDA,
  WHATSAPP_PORTADA,
} from "@/lib/portada";
import { LINK_CONSULTORIO_DEMO, LINK_PRIVACIDAD_RESERVAS } from "@/lib/reservas";
import "./portada.css";

// Portada pública de Aparecé (aparece.com.ar). Se vende 100% online: los botones llevan al WhatsApp de Aparecé, cada uno
// con su mensaje ya escrito. Página estática, sin llamadas a la API: carga al instante aunque la API esté dormida.
// Lo que muestra de las reservas son dibujos con los datos del Consultorio Demo, y lo dice. No promete resultados:
// ni testimonios, ni cifras, ni que la IA vaya a nombrar al negocio.

const DESCRIPCION =
  "Tus clientes reservan desde un link, un QR o hablando con su IA, y vos lo ves en el celular. Des turnos o no, medimos si ChatGPT, Gemini y Claude te nombran en tu zona.";

export const metadata: Metadata = {
  title: "Aparecé · Turnos por link, QR o IA para tu negocio",
  description: DESCRIPCION,
  openGraph: {
    title: "Piden turno. Aparece en tu agenda.",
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

const MENU = [
  { texto: "Cómo funciona", ancla: "#como" },
  { texto: "Tu agenda", ancla: "#agenda" },
  { texto: "Precios", ancla: "#precios" },
];

// Los horarios que pasan por el cierre: un adorno, con el del turno nuevo en coral.
const HORARIOS = ["08:00", "08:30", "09:00", "10:00", "11:00", "11:30", "12:30"];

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

/** Los links ya compartidos con las anclas de la portada anterior (#planes, #pedi, #como-funciona) siguen cayendo en su
 * sección: un ancla vacía con el id viejo, al principio de la que la reemplaza. */
const AnclaVieja = ({ id }: { id: string }) => <span id={id} aria-hidden="true" className="block" />;

const LINK_PIE = "inline-flex min-h-11 items-center text-inherit underline-offset-4 hover:underline";

/** Una tarjeta de la sección de precios. Siempre cinco partes (nombre, titular, bajada, lista y botón), para que de a
 * tres queden a la misma altura (.p-plan en portada.css). `ancho`: la que ocupa el renglón entero cuando van de a dos. */
function TarjetaPlan({
  nombre,
  titular,
  bajada,
  puntos,
  siDasTurnos,
  ancho = false,
  children,
}: {
  nombre: string;
  titular: ReactNode;
  bajada: string;
  puntos: string[];
  siDasTurnos?: string[];
  ancho?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={`p-plan rounded-[30px] bg-papel px-[30px] py-8${ancho ? " p-plan-ancho" : ""}`}>
      <h3 className="p-h3">{nombre}</h3>
      <p className="mt-[14px] mb-0 flex min-h-[50px] items-end font-[760] tracking-[-0.03em]">{titular}</p>
      <p className="mt-2.5 mb-0 text-[16px] leading-[1.4] text-tinta-2">{bajada}</p>
      <ul className="mt-6 mb-[30px] grid list-none content-start gap-[11px] p-0 leading-[1.4]">
        {puntos.map((x) => (
          <li key={x} className="border-t border-[#dcd4ea] pt-[11px]">
            {x}
          </li>
        ))}
        {siDasTurnos && (
          <li className="border-t border-[#dcd4ea] pt-[11px]">
            <strong className="font-[700]">{SI_DAS_TURNOS}</strong>
            <ul className="mt-[9px] mb-0 grid list-disc gap-[7px] pl-[18px] marker:text-marca">
              {siDasTurnos.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </li>
        )}
      </ul>
      <div className="mt-auto grid">{children}</div>
    </div>
  );
}

export default function Portada() {
  const planesPublicos = planes(OFERTA_PUBLICA);
  return (
    <div className="portada">
      {DATOS_ESTRUCTURADOS.map((datos) => (
        <script
          key={datos["@type"]}
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: jsonLd(datos) }}
        />
      ))}
      <a
        href="#negocios"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-10 focus:rounded-xl focus:bg-white focus:px-4 focus:py-3 focus:font-bold focus:text-marca"
      >
        Saltar al contenido
      </a>

      <Inicio
        barra={
          <div className="p-ini-barra">
            <Link href="/" aria-label="Aparecé, inicio" className="mr-auto flex min-h-11 items-center">
              <LogoAparece blanco alto={34} />
            </Link>
            <nav className="p-menu flex gap-[30px]" aria-label="Principal">
              {MENU.map((m) => (
                <a
                  key={m.ancla}
                  href={m.ancla}
                  className="flex min-h-11 items-center whitespace-nowrap text-[16px] font-[650] text-white no-underline hover:underline hover:underline-offset-4"
                >
                  {m.texto}
                </a>
              ))}
            </nav>
            <LinkWhatsApp
              mensaje={MENSAJES.escribir}
              className="flex min-h-11 items-center rounded-xl bg-white px-[18px] text-[16px] font-bold text-marca no-underline"
            >
              Escribinos
            </LinkWhatsApp>
          </div>
        }
      >
        <p className="p-ini-cuando">Miércoles, 23:47. Tu negocio, cerrado.</p>
        <h1 className="p-ini-h1">
          Piden turno.
          <br />
          Aparece en tu agenda.
        </h1>
        <div className="p-ini-fila">
          <p className="p-ini-bajada">
            Tus clientes reservan por link, por QR o con su IA. ¿No das turnos? Medimos si la IA te nombra en tu zona.
          </p>
          <div className="p-ini-botones">
            <LinkWhatsApp mensaje={MENSAJES.demo} className="p-boton">
              Pedí una demo de 10 minutos
            </LinkWhatsApp>
            {LINK_CONSULTORIO_DEMO && (
              <a href={LINK_CONSULTORIO_DEMO} className="p-boton p-boton-contorno">
                Probalo como cliente
              </a>
            )}
          </div>
        </div>
        <p className="p-ini-aviso">Agenda de ejemplo, con datos inventados.</p>
      </Inicio>

      <main>
        <section id="negocios" aria-labelledby="negocios-titulo" className="p-seccion bg-papel">
          <div className="p-contenedor">
            <h2 id="negocios-titulo" className="p-h2">
              ¿Para qué negocios sirve?
            </h2>
            <div className="mt-[clamp(32px,4vw,54px)] grid grid-cols-[repeat(auto-fit,minmax(min(400px,100%),1fr))] gap-5">
              {PARA_QUIENES.map((g) => (
                <div key={g.titulo} className="rounded-[30px] bg-white px-[30px] py-8">
                  <h3 className="p-h3">{g.titulo}</h3>
                  <p className="mt-3 mb-0 text-tinta-2">{g.detalle}</p>
                  <ul className="mt-6 mb-0 flex list-none flex-wrap gap-2.5 p-0" aria-label="Rubros">
                    {g.rubros.map((r) => (
                      <li key={r} className="rounded-xl bg-marca-claro px-[14px] py-2 text-[16px] font-[650] text-marca">
                        {r}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
            <p className="mt-6 mb-0 text-tinta-2">
              ¿No ves tu rubro?{" "}
              <LinkWhatsApp
                mensaje={MENSAJES.rubro}
                className="inline-flex min-h-11 items-center font-bold text-marca underline underline-offset-4"
              >
                Contanos qué hacés
              </LinkWhatsApp>
            </p>
          </div>
        </section>

        <AnclaVieja id="como-funciona" />
        <section id="como" aria-labelledby="como-titulo" className="p-seccion bg-white">
          <div className="p-contenedor">
            <h2 id="como-titulo" className="p-h2 max-w-[13em]">
              Tres formas de reservar. Una sola agenda.
            </h2>
            <Formas />
          </div>
        </section>

        <section id="agenda" aria-labelledby="agenda-titulo" className="p-seccion bg-papel">
          <div className="p-contenedor">
            <TuDia />
          </div>
        </section>

        <AnclaVieja id="pedi" />
        <section id="diagnostico" aria-labelledby="diagnostico-titulo" className="p-seccion p-oscuro bg-tinta text-white">
          <div className="p-contenedor">
            <div className="grid grid-cols-[repeat(auto-fit,minmax(min(400px,100%),1fr))] items-center gap-x-20 gap-y-12">
              <div>
                <h2 id="diagnostico-titulo" className="p-h2">
                  ¿Y la IA te nombra cuando buscan en tu zona?
                </h2>
                <p className="mt-6 mb-[34px] text-[19px] leading-normal text-[#d6cee8]">
                  Le preguntamos a ChatGPT, Gemini y Claude lo mismo que pregunta un cliente. Te mostramos si aparecés,
                  en qué puesto y qué podés mejorar.
                </p>
                <div className="p-botones">
                  <LinkWhatsApp mensaje={MENSAJES.diagnostico} className="p-boton">
                    Pedí tu diagnóstico gratis
                  </LinkWhatsApp>
                  <Link href={LINK_EJEMPLO} className="p-boton p-boton-contorno">
                    Ver un informe de ejemplo
                  </Link>
                </div>
              </div>
              <figure className="m-0 rounded-[30px] bg-white p-[clamp(24px,3vw,38px)] text-tinta">
                <p className="m-0 text-[16px] text-tinta-2">Un cliente pregunta</p>
                <p className="mt-1.5 mb-6 text-[25px] leading-[1.2] font-bold">¿Dónde comprar suplementos deportivos en Palermo?</p>
                <ol className="m-0 list-none p-0" aria-label="La respuesta nombra a otros tres negocios">
                  {["58%", "42%", "66%"].map((ancho, i) => (
                    <li key={ancho} className="flex items-center gap-4 border-t border-borde py-[15px] font-bold">
                      <span>{i + 1}</span>
                      <span className="block h-[15px] rounded-lg bg-[#cfc4e4]" style={{ width: ancho }} />
                    </li>
                  ))}
                </ol>
                <p className="mx-[-14px] mt-1.5 mb-0 rounded-[18px] bg-red-50 px-[14px] py-[17px] font-bold text-red-800">
                  Tu negocio no está en la respuesta
                </p>
                <figcaption className="mt-5 text-[15px] text-tinta-2">
                  Ejemplo. No prometemos que la IA te nombre: medimos y ordenamos tus datos reales.
                </figcaption>
              </figure>
            </div>
          </div>
        </section>

        <AnclaVieja id="planes" />
        <section id="precios" aria-labelledby="precios-titulo" className="p-seccion bg-white">
          <div className="p-contenedor">
            <h2 id="precios-titulo" className="p-h2">
              Tres planes. Las reservas van incluidas.
            </h2>
            <div className="p-oscuro mt-[clamp(32px,4vw,54px)] flex flex-wrap items-center justify-between gap-x-10 gap-y-6 rounded-[30px] bg-marca px-[30px] py-8 text-white">
              <div className="max-w-[700px] min-w-0 flex-[1_1_320px]">
                <h3 className="p-h3">{RESERVAS_BETA.titulo}</h3>
                <p className="mt-2 mb-0 text-[17px] leading-[1.45] text-marca-claro">{RESERVAS_BETA.detalle}</p>
              </div>
              <LinkWhatsApp mensaje={MENSAJES.probar} className="p-boton">
                Quiero probarlo
              </LinkWhatsApp>
            </div>
            <div className="p-planes mt-5">
              {planesPublicos.map((p) => (
                <TarjetaPlan
                  key={p.nombre}
                  nombre={p.nombre}
                  titular={<span className="text-[50px] leading-none tabular-nums max-[330px]:text-[42px]">{p.precio}</span>}
                  bajada={`Por mes. Primer mes ${precioPrimerMes(p.precio)} para los primeros 10.`}
                  puntos={p.puntos}
                  siDasTurnos={p.siDasTurnos}
                >
                  <LinkWhatsApp mensaje={MENSAJES.elegir(p.nombre)} className="p-boton p-boton-plan">
                    Elegir {p.nombre}
                  </LinkWhatsApp>
                </TarjetaPlan>
              ))}
              {/* Personalizado no muestra precio: se arma con cada negocio. */}
              <TarjetaPlan
                nombre={PLAN_PERSONALIZADO.nombre}
                titular={<span className="text-[34px] leading-[1.08] text-balance">{PLAN_PERSONALIZADO.enLugarDelPrecio}</span>}
                bajada={PLAN_PERSONALIZADO.paraQuien}
                puntos={PLAN_PERSONALIZADO.puntos}
                ancho
              >
                <LinkWhatsApp mensaje={MENSAJES.personalizado} className="p-boton p-boton-plan">
                  Armar mi plan
                </LinkWhatsApp>
              </TarjetaPlan>
            </div>
            <p className="mt-6 mb-0 max-w-[60em] text-[15px] text-tinta-2">{NOTA_FICHA}</p>
            <p className="mt-3 mb-0 max-w-[60em] text-[15px] text-tinta-2">{NOTA_PLANES}</p>
            {/* No es un cuarto plan: un proyecto aparte, sin precio. */}
            <div
              id="a-medida"
              className="mt-[clamp(32px,4vw,48px)] flex flex-wrap items-center justify-between gap-x-10 gap-y-4 border-t border-[#dcd4ea] pt-7"
            >
              <div className="max-w-[640px] min-w-0 flex-[1_1_300px]">
                <h3 className="m-0 text-[20px] leading-[1.25] font-[720] tracking-[-0.015em]">{SISTEMA_A_MEDIDA.titulo}</h3>
                <p className="mt-1.5 mb-0 text-[16px] leading-[1.45] text-tinta-2">{SISTEMA_A_MEDIDA.detalle}</p>
              </div>
              <LinkWhatsApp
                mensaje={MENSAJES.sistema}
                className="inline-flex min-h-11 items-center font-bold text-marca underline underline-offset-4"
              >
                Contanos qué necesitás
              </LinkWhatsApp>
            </div>
          </div>
        </section>

        <section id="preguntas" aria-labelledby="preguntas-titulo" className="p-seccion bg-papel">
          <div className="p-contenedor">
            <div className="grid grid-cols-[repeat(auto-fit,minmax(min(360px,100%),1fr))] gap-x-[72px] gap-y-8">
              <h2 id="preguntas-titulo" className="p-h2">
                Lo que te vas a preguntar
              </h2>
              <div>
                {PREGUNTAS_FRECUENTES.map((p, i) => (
                  <details key={p.pregunta} className="p-pregunta" open={i === 0}>
                    <summary>
                      <span>{p.pregunta}</span>
                      <span className="p-pregunta-mas" aria-hidden="true">
                        +
                      </span>
                    </summary>
                    <p className="m-0 pr-10 pb-6 text-tinta-2">{p.respuesta}</p>
                  </details>
                ))}
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer id="contacto" className="p-oscuro overflow-hidden bg-marca pt-[clamp(68px,9vw,128px)] text-white">
        <div className="p-contenedor">
          <h2 className="p-h2 max-w-[11em] !text-[clamp(40px,6.6vw,84px)]">Miralo con los datos de tu negocio.</h2>
          <p className="mt-6 mb-[34px] text-[20px] text-marca-claro">Son 10 minutos, por WhatsApp o en tu negocio.</p>
          <div className="p-botones">
            <LinkWhatsApp mensaje={MENSAJES.escribir} className="p-boton">
              Escribinos por WhatsApp
            </LinkWhatsApp>
          </div>
          <div
            aria-hidden="true"
            className="mx-[-100vw] mt-[clamp(56px,7vw,96px)] flex items-center justify-center gap-[0.32em] overflow-hidden text-[clamp(56px,9.5vw,128px)] leading-none font-[750] tracking-[-0.04em] text-white/20 tabular-nums"
          >
            {/* Las horas van por CSS (::before): son un adorno, no texto para leer ni para medirle el contraste. */}
            {HORARIOS.map((h) => (
              <span
                key={h}
                data-hora={h}
                className={`p-adorno-hora flex-none ${h === "10:00" ? "rounded-[0.24em] bg-coral px-[0.18em] pt-[0.1em] pb-[0.12em] text-tinta" : ""}`}
              />
            ))}
          </div>
          <div className="mt-[clamp(48px,6vw,84px)] flex flex-wrap items-center gap-x-[26px] gap-y-0 border-t border-white/30 pt-3 pb-[22px] text-[15px] text-marca-claro">
            <span className="mr-auto py-3 max-[700px]:basis-full max-[700px]:pb-0">Aparecé es un producto de Oblicua Labs</span>
            {REDES.map((r) => (
              <a key={r.url} href={r.url} target="_blank" rel="noreferrer" className={LINK_PIE}>
                {r.nombre}
              </a>
            ))}
            {LINK_PRIVACIDAD_RESERVAS && (
              <a href={LINK_PRIVACIDAD_RESERVAS} className={LINK_PIE}>
                Privacidad
              </a>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
