"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { flushSync } from "react-dom";
import {
  apiReservas,
  conDemora,
  ErrorApi,
  FORMA_ID,
  RUBROS,
  type ServiciosDelNegocio,
  type Via,
} from "../_lib/api";
import {
  descargar,
  destinoDeLosLinks,
  imagenParaHistoria,
  linkConVia,
  linkParaLeer,
  mensajeDeWhatsapp,
  qrEnPng,
  qrEnSvg,
  textoDelCartel,
  type Destino,
} from "../_lib/compartir";
import { IconoCheck, IconoCopiar, IconoDescargar, IconoImprimir } from "../_lib/iconos";
import { Avisos, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Cargando, Esqueleto, Falla, Marco, Mensaje } from "../_lib/ui";

// Página para compartir el link de reservas de un negocio: /reservar/compartir/?n=ID. Se exporta estática y lee el
// negocio de la API desde el navegador (sin «via»: mirar esta página no cuenta como visita). Cada link lleva su via
// (de dónde llega la gente), que sirve solo para contar: no cambia nada de la reserva.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando…" />}>
      <Compartir />
    </Suspense>
  );
}

function Compartir() {
  const negocioId = useSearchParams().get("n") ?? "";
  const [ficha, setFicha] = useState<ServiciosDelNegocio | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [destino, setDestino] = useState<Destino | null>(null);

  useEffect(() => {
    setDestino(destinoDeLosLinks(window.location.origin));
    if (!FORMA_ID.test(negocioId)) {
      setFalla("Al link le falta el negocio.");
      return;
    }
    let vivo = true;
    conDemora(apiReservas.servicios(negocioId), (l) => vivo && setLento(l))
      .then((f) => vivo && setFicha(f))
      .catch((e) => {
        if (!vivo) return;
        // Un negocio que no existe o que no está activo no tiene links: no se arma ninguno.
        setFalla(
          e instanceof ErrorApi && e.estado === 404
            ? "No encontramos este negocio, o todavía no está tomando reservas. Sin eso no armamos ningún link."
            : e instanceof ErrorApi
              ? e.message
              : "No pudimos cargar el negocio. Revisá la conexión y recargá la página.",
        );
      });
    return () => {
      vivo = false;
    };
  }, [negocioId]);

  if (falla) return <Mensaje titulo="No pudimos armar los links" texto={falla} tono="error" />;
  if (!ficha || !destino) return <Cargando texto="Cargando el negocio…" lento={lento} />;
  return <Listo ficha={ficha} destino={destino} />;
}

type Tamano = "A5" | "A6";

function Listo({ ficha, destino }: { ficha: ServiciosDelNegocio; destino: Destino }) {
  const { negocio } = ficha;
  const links = useMemo(() => {
    const de = (via: Via) => linkConVia(destino.base, negocio.id, via);
    return { instagram: de("instagram"), whatsapp: de("whatsapp_link"), link: de("link"), qr: de("qr") };
  }, [destino.base, negocio.id]);
  const mensaje = mensajeDeWhatsapp(negocio.nombre, links.whatsapp);
  // Habla de seña solo si algún servicio activo la pide y se puede reservar (un negocio que todavía no toma señas no
  // ofrece esos servicios). La API manda solo los servicios activos.
  const texto = textoDelCartel(ficha.servicios.some((s) => s.pide_sena && s.se_puede_reservar));
  const [svg, setSvg] = useState<string | null>(null);
  const [historia, setHistoria] = useState<string | null>(null);
  const [fallaImagen, setFallaImagen] = useState<string | null>(null);
  const [tamano, setTamano] = useState<Tamano>("A5");
  const avisoDePrueba = destino.deprueba && !negocio.demo;

  useEffect(() => {
    let vivo = true;
    qrEnSvg(links.qr)
      .then((s) => vivo && setSvg(s))
      .catch(() => vivo && setFallaImagen("No pudimos armar el código QR en este navegador."));
    imagenParaHistoria({ nombre: negocio.nombre, texto, link: links.qr, demo: negocio.demo, deprueba: avisoDePrueba })
      .then((png) => vivo && setHistoria(png))
      .catch(() => vivo && setFallaImagen("No pudimos armar la imagen para historia en este navegador."));
    return () => {
      vivo = false;
    };
  }, [links.qr, negocio.nombre, negocio.demo, texto, avisoDePrueba]);

  const qrSvg = svg ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}` : null;

  function imprimir(t: Tamano) {
    flushSync(() => setTamano(t));
    window.print();
  }

  return (
    <>
      <style>{`
        .cartel-impreso { display: none; }
        @media print {
          @page { size: ${tamano} portrait; margin: 0; }
          html, body { background: #fff !important; margin: 0 !important; padding: 0 !important; }
          .pantalla { display: none !important; }
          .cartel-impreso { display: block; }
        }
      `}</style>
      <div className="pantalla">
        <Marco>
          {avisoDePrueba && (
            <div role="alert" className="mb-5 rounded-2xl border-4 border-(--r-error) bg-(--r-error-fondo) px-5 py-5 text-(--r-error)">
              <p className="titular text-[24px] leading-tight font-bold">
                Este QR apunta a una dirección de prueba. No lo imprimas para un negocio real.
              </p>
              <p className="mt-2 text-[16px] leading-snug">
                Apunta a {linkParaLeer(destino.base)}, que puede no abrir en el celular de tus clientes. Pedile a
                Aparecé el link definitivo antes de imprimir o publicar. El cartel y la imagen para historia también lo
                dicen.
              </p>
            </div>
          )}
          <Avisos demo={negocio.demo} avisos={ficha.avisos} />
          {destino.deprueba && negocio.demo && (
            // Lo de la dirección de prueba, en el demo: una línea, del mismo tamaño que el resto (no más chica).
            <p className="r-estado r-estado-sena -mt-1 mb-4">El QR apunta a una dirección de prueba.</p>
          )}

          <header className="r-tarjeta mb-4 px-5 py-5">
            <p className="r-estado r-estado-marca">Compartí tu link de reservas</p>
            <h1 className="titular mt-2 text-[28px] leading-[1.1] font-bold sm:text-[34px]">{negocio.nombre}</h1>
            <p className="mt-2 text-[15px] leading-snug text-(--r-texto-2)">
              {RUBROS[negocio.rubro] ? `${RUBROS[negocio.rubro]} · ` : ""}
              Es el mismo link en todos lados, marcado según dónde lo pongas: así sabés de dónde llega cada reserva.
            </p>
          </header>

          <Bloque titulo="Código QR" ayuda="Para el mostrador, la vidriera o un folleto. Lleva a tu página de reservas." destacado>
            {qrSvg ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={qrSvg}
                alt={`Código QR que lleva a ${linkParaLeer(links.qr)}`}
                data-qr="pantalla"
                className="mx-auto block aspect-square w-full max-w-[280px] rounded-2xl border border-(--r-borde) bg-white p-2"
              />
            ) : (
              <div className="mx-auto max-w-[280px]">
                <Esqueleto className="aspect-square w-full rounded-2xl" />
                <p role="status" className="mt-2 text-center text-[15px] text-(--r-texto-2)">
                  Armando el código QR…
                </p>
              </div>
            )}
            <p className="mt-3 text-center text-[14px] break-all text-(--r-texto-2)">{linkParaLeer(links.qr)}</p>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <button
                type="button"
                className={BOTON_SECUNDARIO}
                disabled={!svg}
                onClick={async () => descargar(`qr-reservas-${negocio.id}.png`, await qrEnPng(links.qr))}
              >
                <IconoDescargar className="size-5" />
                Descargar PNG
              </button>
              <button
                type="button"
                className={BOTON_SECUNDARIO}
                disabled={!svg}
                onClick={() => {
                  if (!svg) return;
                  const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
                  descargar(`qr-reservas-${negocio.id}.svg`, url);
                  setTimeout(() => URL.revokeObjectURL(url), 10000);
                }}
              >
                <IconoDescargar className="size-5" />
                Descargar SVG
              </button>
            </div>
          </Bloque>

          <Bloque titulo="Para la bio de Instagram" ayuda="Pegalo en «Editar perfil», en el campo de enlaces.">
            <Texto>{links.instagram}</Texto>
            <Copiar texto={links.instagram} que="el link para Instagram" />
          </Bloque>

          <Bloque titulo="Para mandar por WhatsApp" ayuda="Un mensaje listo, con el link. Mandalo a quien te pida turno.">
            <Texto>{mensaje}</Texto>
            <div className="grid gap-2 sm:grid-cols-2">
              <Copiar texto={mensaje} que="el mensaje para WhatsApp" />
              <a
                className={BOTON_SECUNDARIO}
                href={`https://wa.me/?text=${encodeURIComponent(mensaje)}`}
                target="_blank"
                rel="noopener noreferrer"
              >
                Abrir WhatsApp
              </a>
            </div>
          </Bloque>

          <Bloque titulo="Link común" ayuda="Para cualquier otro lado: tu web, Google, un mail.">
            <Texto>{links.link}</Texto>
            <Copiar texto={links.link} que="el link común" />
          </Bloque>

          <Bloque titulo="Cartel para imprimir" ayuda="Para el mostrador. A5 es media hoja A4; A6, un cuarto.">
            {qrSvg ? (
              <div className="flex justify-center" data-vista="cartel">
                <VistaPrevia tamano={tamano}>
                  <Cartel nombre={negocio.nombre} texto={texto} qr={qrSvg} link={links.qr} demo={negocio.demo}
                    deprueba={avisoDePrueba} tamano={tamano} />
                </VistaPrevia>
              </div>
            ) : (
              <Esqueleto className="mx-auto h-[396px] w-[280px]" />
            )}
            <div className="mt-4 grid gap-2 sm:grid-cols-2">
              <button type="button" className={BOTON_PRINCIPAL} disabled={!qrSvg} onClick={() => imprimir("A5")}>
                <IconoImprimir className="size-5" />
                Imprimir en A5
              </button>
              <button type="button" className={BOTON_SECUNDARIO} disabled={!qrSvg} onClick={() => imprimir("A6")}>
                <IconoImprimir className="size-5" />
                Imprimir en A6
              </button>
            </div>
            <p className="mt-2 text-[14px] text-(--r-texto-2)">
              Si tu impresora solo tiene A4, elegí «Ajustar a la página» en la ventana de impresión.
            </p>
          </Bloque>

          <Bloque titulo="Imagen para historia de Instagram" ayuda="Con el QR y el link. Subila como historia y destacala en tu perfil.">
            {historia ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={historia}
                alt={`Imagen para historia con el QR de ${negocio.nombre}: «${texto}»${avisoDePrueba ? ". Dice que es una dirección de prueba" : ""}`}
                data-qr="historia"
                className="mx-auto block w-48 rounded-xl border border-(--r-borde)"
              />
            ) : (
              !fallaImagen && <Esqueleto className="mx-auto h-[341px] w-48 rounded-xl" />
            )}
            <div className="mt-3">
              <button
                type="button"
                className={BOTON_SECUNDARIO}
                disabled={!historia}
                onClick={() => historia && descargar(`historia-reservas-${negocio.id}.png`, historia)}
              >
                <IconoDescargar className="size-5" />
                Descargar imagen
              </button>
            </div>
          </Bloque>

          <Falla texto={fallaImagen} />
        </Marco>
      </div>
      {qrSvg && (
        <div className="cartel-impreso">
          <Cartel nombre={negocio.nombre} texto={texto} qr={qrSvg} link={links.qr} demo={negocio.demo}
            deprueba={avisoDePrueba} tamano={tamano} />
        </div>
      )}
    </>
  );
}

function Bloque({
  titulo,
  ayuda,
  destacado = false,
  children,
}: {
  titulo: string;
  ayuda: string;
  destacado?: boolean;
  children: React.ReactNode;
}) {
  return (
    <section className={`r-tarjeta mt-4 px-5 py-5 ${destacado ? "border-(--r-marca) border-2" : ""}`}>
      <h2 className="text-[19px] font-bold">{titulo}</h2>
      <p className="mt-1 text-[14px] text-(--r-texto-2)">{ayuda}</p>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Texto({ children }: { children: string }) {
  return (
    <p className="mb-3 rounded-xl border border-(--r-borde) bg-(--r-fondo) px-4 py-3 text-[15px] leading-snug break-all select-all">
      {children}
    </p>
  );
}

function Copiar({ texto, que }: { texto: string; que: string }) {
  const [estado, setEstado] = useState<"" | "ok" | "falla">("");
  useEffect(() => {
    if (!estado) return;
    const t = setTimeout(() => setEstado(""), 2500);
    return () => clearTimeout(t);
  }, [estado]);
  return (
    <div className="flex flex-col">
      <button
        type="button"
        className={BOTON_PRINCIPAL}
        aria-label={`Copiar ${que}`}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(texto);
            setEstado("ok");
          } catch {
            setEstado("falla");
          }
        }}
      >
        {estado === "ok" ? <IconoCheck className="size-5" /> : <IconoCopiar className="size-5" />}
        {estado === "ok" ? "¡Copiado!" : "Copiar"}
      </button>
      {estado === "falla" && (
        <p role="status" className="mt-2 text-[14px] text-(--r-texto-2)">
          No se pudo copiar: mantené apretado el texto de arriba para copiarlo.
        </p>
      )}
    </div>
  );
}

// --- Cartel: A5 (148 × 210 mm) o A6 (105 × 148 mm). Solo el nombre, el QR, el texto (en la banda de marca) y el link:
// sin logos. ---

const MEDIDAS: Record<Tamano, { ancho: number; alto: number; escala: number }> = {
  A5: { ancho: 148, alto: 210, escala: 1 },
  A6: { ancho: 105, alto: 148, escala: 0.7 },
};
const PX_POR_MM = 96 / 25.4;

function Cartel(props: {
  nombre: string;
  texto: string;
  qr: string;
  link: string;
  demo: boolean;
  deprueba: boolean;
  tamano: Tamano;
}) {
  const { ancho, alto, escala } = MEDIDAS[props.tamano];
  const mm = (n: number) => `${(n * escala).toFixed(2)}mm`;
  return (
    <div
      data-cartel={props.tamano}
      className="flex flex-col items-center justify-center overflow-hidden bg-white text-center text-black"
      style={{
        width: `${ancho}mm`,
        // Un poco menos que la hoja: si el redondeo la pasa, el navegador agrega una hoja en blanco.
        height: `${alto - 1}mm`,
        padding: mm(12),
        fontFamily: "var(--font-sans)",
        printColorAdjust: "exact",
        WebkitPrintColorAdjust: "exact",
      }}
    >
      {props.deprueba && (
        <p
          data-aviso-prueba
          className="font-bold"
          style={{ fontSize: mm(5.2), lineHeight: 1.2, color: "#b91c1c", border: `${mm(0.8)} solid #b91c1c`,
            borderRadius: mm(2), padding: `${mm(2)} ${mm(3)}`, marginBottom: mm(5) }}
        >
          Dirección de prueba: este QR puede no abrir. No lo imprimas para un negocio real.
        </p>
      )}
      <p className="titular font-bold" style={{ fontSize: mm(props.nombre.length > 40 ? 7 : 10), lineHeight: 1.1, overflowWrap: "anywhere" }}>
        {props.nombre}
      </p>
      {/* La banda de marca: el texto en blanco sobre el violeta, adentro del margen de la hoja. */}
      <p
        className="font-semibold"
        style={{ fontSize: mm(6), lineHeight: 1.2, marginTop: mm(4), background: "#5b21b6", color: "#ffffff",
          borderRadius: mm(3), padding: `${mm(2.5)} ${mm(4)}` }}
      >
        {props.texto}
      </p>
      {/* Con el aviso de prueba arriba, el QR se achica para dejar margen en la hoja (revisión del PR 7). */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={props.qr} alt="" style={{ width: mm(props.deprueba ? 88 : 100), height: mm(props.deprueba ? 88 : 100),
        marginTop: mm(6), imageRendering: "pixelated" }} />
      <p style={{ fontSize: mm(4.2), marginTop: mm(3), overflowWrap: "anywhere" }}>{linkParaLeer(props.link)}</p>
      {/* El aviso de demo, del tamaño del link: nunca más chico que el resto. */}
      {props.demo && (
        <p className="font-bold" style={{ fontSize: mm(4.2), marginTop: mm(3), color: "#92400e" }}>
          Negocio de demostración: los datos son inventados.
        </p>
      )}
    </div>
  );
}

// En la pantalla, el cartel achicado para que entre en el celular, con sus proporciones reales.
function VistaPrevia({ tamano, children }: { tamano: Tamano; children: React.ReactNode }) {
  const { ancho, alto } = MEDIDAS[tamano];
  const anchoPx = ancho * PX_POR_MM;
  const escala = 280 / anchoPx;
  return (
    <div
      className="overflow-hidden rounded-lg border border-slate-300 shadow-sm"
      style={{ width: anchoPx * escala, height: alto * PX_POR_MM * escala }}
    >
      <div style={{ transform: `scale(${escala})`, transformOrigin: "top left" }}>{children}</div>
    </div>
  );
}
