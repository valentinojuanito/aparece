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
import { Avisos, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Marco, Mensaje } from "../_lib/ui";

// Página para compartir el link de reservas de un negocio: /reservar/compartir/?n=ID. Se exporta estática y lee el
// negocio de la API desde el navegador (sin «via»: mirar esta página no cuenta como visita). Cada link lleva su via
// (de dónde llega la gente), que sirve solo para contar: no cambia nada de la reserva.
export default function Pagina() {
  return (
    <Suspense fallback={<Mensaje texto="Cargando…" />}>
      <Compartir />
    </Suspense>
  );
}

const LENTO = "Puede tardar hasta un minuto la primera vez.";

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
              : "No pudimos cargar el negocio. Probá de nuevo en un minuto.",
        );
      });
    return () => {
      vivo = false;
    };
  }, [negocioId]);

  if (falla) return <Mensaje titulo="No pudimos armar los links" texto={falla} />;
  if (!ficha || !destino) return <Mensaje texto={lento ? `Cargando… ${LENTO}` : "Cargando…"} />;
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
            <div role="alert" className="mb-7 rounded-2xl border-4 border-red-500 bg-red-50 px-5 py-5 text-red-900">
              <p className="titular text-[24px] font-bold leading-tight">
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
            <p className="-mt-3 mb-5 text-[13px] text-slate-500">El QR apunta a una dirección de prueba.</p>
          )}

          <header className="mb-6">
            <p className="text-sm font-semibold text-marca">Compartí tu link de reservas</p>
            <h1 className="titular mt-1 text-[28px] font-bold leading-[1.1] sm:text-[36px]">{negocio.nombre}</h1>
            <p className="mt-2 text-[15px] leading-snug text-slate-600">
              {RUBROS[negocio.rubro] ? `${RUBROS[negocio.rubro]} · ` : ""}
              Cada link es el mismo turnero, marcado según dónde lo pongas: así sabés de dónde llega cada reserva.
            </p>
          </header>

          <Bloque titulo="Para la bio de Instagram" ayuda="Pegalo en «Editar perfil», en el campo de enlaces.">
            <Texto>{links.instagram}</Texto>
            <Copiar texto={links.instagram} que="el link para Instagram" />
          </Bloque>

          <Bloque titulo="Para mandar por WhatsApp" ayuda="Un mensaje listo, con el link. Mandalo a quien te pida turno.">
            <Texto>{mensaje}</Texto>
            <div className="flex flex-col gap-2 sm:flex-row">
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

          <Bloque titulo="Código QR" ayuda="Para el mostrador, la vidriera o un folleto. Lleva a la misma página de reservas.">
            {qrSvg ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={qrSvg}
                alt={`Código QR que lleva a ${linkParaLeer(links.qr)}`}
                data-qr="pantalla"
                className="mx-auto block h-56 w-56 rounded-xl border border-slate-200"
              />
            ) : (
              <p className="text-[15px] text-slate-600">Armando el código QR…</p>
            )}
            <p className="mt-2 break-all text-center text-[13px] text-slate-500">{linkParaLeer(links.qr)}</p>
            <div className="mt-3 flex flex-col gap-2 sm:flex-row">
              <button
                type="button"
                className={BOTON_SECUNDARIO}
                disabled={!svg}
                onClick={async () => descargar(`qr-reservas-${negocio.id}.png`, await qrEnPng(links.qr))}
              >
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
                Descargar SVG
              </button>
            </div>
          </Bloque>

          <Bloque titulo="Cartel para imprimir" ayuda="Para el mostrador. Elegí el tamaño: A5 es media hoja A4; A6, un cuarto.">
            {qrSvg && (
              <div className="flex justify-center" data-vista="cartel">
                <VistaPrevia tamano={tamano}>
                  <Cartel nombre={negocio.nombre} texto={texto} qr={qrSvg} link={links.qr} demo={negocio.demo}
                    deprueba={avisoDePrueba} tamano={tamano} />
                </VistaPrevia>
              </div>
            )}
            <div className="mt-4 flex flex-col gap-2 sm:flex-row">
              <button type="button" className={BOTON_PRINCIPAL} disabled={!qrSvg} onClick={() => imprimir("A5")}>
                Imprimir en A5
              </button>
              <button type="button" className={BOTON_SECUNDARIO} disabled={!qrSvg} onClick={() => imprimir("A6")}>
                Imprimir en A6
              </button>
            </div>
            <p className="mt-2 text-[13px] text-slate-500">
              Si tu impresora solo tiene A4, elegí «Ajustar a la página» en la ventana de impresión.
            </p>
          </Bloque>

          <Bloque titulo="Imagen para historia de Instagram" ayuda="1080 × 1920, con el QR y el link. Subila como historia y destacala en tu perfil.">
            {historia ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={historia}
                alt={`Imagen para historia con el QR de ${negocio.nombre}: «${texto}»${avisoDePrueba ? ". Dice que es una dirección de prueba" : ""}`}
                data-qr="historia"
                className="mx-auto block w-48 rounded-xl border border-slate-200"
              />
            ) : (
              !fallaImagen && <p className="text-[15px] text-slate-600">Armando la imagen…</p>
            )}
            <div className="mt-3">
              <button
                type="button"
                className={BOTON_SECUNDARIO}
                disabled={!historia}
                onClick={() => historia && descargar(`historia-reservas-${negocio.id}.png`, historia)}
              >
                Descargar imagen
              </button>
            </div>
          </Bloque>

          {fallaImagen && (
            <p role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[15px] text-red-800">
              {fallaImagen}
            </p>
          )}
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

function Bloque({ titulo, ayuda, children }: { titulo: string; ayuda: string; children: React.ReactNode }) {
  return (
    <section className="mt-7 border-t border-slate-100 pt-6 first-of-type:mt-0 first-of-type:border-0 first-of-type:pt-0">
      <h2 className="text-[19px] font-bold">{titulo}</h2>
      <p className="mt-1 text-[14px] text-slate-600">{ayuda}</p>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Texto({ children }: { children: string }) {
  return (
    <p className="mb-3 select-all break-all rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[15px] leading-snug text-slate-800">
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
        {estado === "ok" ? "¡Copiado!" : "Copiar"}
      </button>
      {estado === "falla" && (
        <p role="status" className="mt-2 text-[14px] text-slate-700">
          No se pudo copiar: mantené apretado el texto de arriba para copiarlo.
        </p>
      )}
    </div>
  );
}

// --- Cartel: A5 (148 × 210 mm) o A6 (105 × 148 mm). Solo el nombre, el QR, el texto y el link: sin logos. ---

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
      <p className="font-medium" style={{ fontSize: mm(6), lineHeight: 1.2, marginTop: mm(5) }}>
        {props.texto}
      </p>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {/* Con el aviso de prueba arriba, el QR se achica para dejar margen en la hoja (revisión del PR 7). */}
      <img src={props.qr} alt="" style={{ width: mm(props.deprueba ? 88 : 100), height: mm(props.deprueba ? 88 : 100),
        marginTop: mm(6), imageRendering: "pixelated" }} />
      <p style={{ fontSize: mm(4.2), marginTop: mm(3), overflowWrap: "anywhere" }}>{linkParaLeer(props.link)}</p>
      {props.demo && <p style={{ fontSize: mm(3.2), marginTop: mm(3) }}>Negocio de demostración: los datos son inventados.</p>}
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
