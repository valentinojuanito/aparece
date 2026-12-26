"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { GraficoEvolucion, textoEvolucion } from "@/components/Evolucion";
import { LogoAparece, LogoOblicua } from "@/components/Logo";
import { Anillo, PildoraNivel } from "@/components/Puntaje";
import { api, ErrorApi, fecha, linkWhatsApp, telefonoLegible, type Diagnostico } from "@/lib/api";
import {
  contraAnterior,
  ejemplo,
  esDemo,
  evolucionHasta,
  frasePorNivel,
  hallazgo,
  matriz,
  nombreArchivo,
  nombreMotor,
  numeroContacto,
  PLAN_PERSONALIZADO,
  SI_DAS_TURNOS,
  planes,
  precioPrimerMes,
  quienReserva,
  textoContratar,
  textoPersonalizado,
  sustantivo,
  textoDatos,
} from "@/lib/informe";
import { ID_EJEMPLO, MENSAJE_DIAGNOSTICO, NOTA_PRECIOS, OFERTA_PUBLICA, PRECIOS_AFUERA, RESERVAS_BETA } from "@/lib/portada";

// Informe público para el dueño del local. Se abre desde el link que le llega por WhatsApp,
// se descarga como PDF desde el celular y se imprime en A4.
// La página se exporta estática: el id viaja en la URL (?id=...) y se lee en el navegador.
export default function Pagina() {
  return (
    <Suspense fallback={<Mensaje texto="Cargando el informe…" />}>
      <Informe />
    </Suspense>
  );
}

function Informe() {
  const id = useSearchParams().get("id") ?? "";
  const [d, setD] = useState<Diagnostico | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [pdf, setPdf] = useState<"listo" | "generando" | "error">("listo");
  const [aviso, setAviso] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!id) {
      setFalla("Al link le falta el número de informe. Pedile a quien te lo mandó que lo reenvíe.");
      return;
    }
    try {
      setD(id === ID_EJEMPLO ? await informeEjemplo() : await api.diagnostico(id));
    } catch (e) {
      setFalla(
        e instanceof ErrorApi && e.estado === 404
          ? "No encontramos este informe. Revisá que el link esté completo."
          : "No pudimos cargar el informe. Probá de nuevo en un minuto.",
      );
    }
  }, [id]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  useEffect(() => {
    if (d?.estado !== "en_curso") return;
    const t = setInterval(cargar, 3000);
    return () => clearInterval(t);
  }, [d?.estado, cargar]);

  function avisar(texto: string) {
    setAviso(texto);
    setTimeout(() => setAviso(null), 2500);
  }

  async function armarPDF(diag: Diagnostico): Promise<File> {
    const [{ pdf: renderizar }, { InformePDF }] = await Promise.all([
      import("@react-pdf/renderer"),
      import("@/components/InformePDF"),
    ]);
    const blob = await renderizar(<InformePDF d={diag} />).toBlob();
    return new File([blob], nombreArchivo(diag), { type: "application/pdf" });
  }

  async function descargar() {
    if (!d) return;
    setPdf("generando");
    try {
      const archivo = await armarPDF(d);
      const url = URL.createObjectURL(archivo);
      const a = document.createElement("a");
      a.href = url;
      a.download = archivo.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      setPdf("listo");
    } catch {
      setPdf("error");
    }
  }

  async function compartir() {
    if (!d) return;
    const link = window.location.href;
    const titulo = `Diagnóstico de ${d.local}`;
    try {
      if (navigator.share) {
        setPdf("generando");
        const archivo = await armarPDF(d).catch(() => null);
        setPdf("listo");
        if (archivo && navigator.canShare?.({ files: [archivo] })) {
          await navigator.share({ files: [archivo], title: titulo, text: `${titulo}: ${link}` });
        } else {
          await navigator.share({ title: titulo, url: link });
        }
        return;
      }
      await navigator.clipboard.writeText(link);
      avisar("Link copiado");
    } catch (e) {
      setPdf("listo");
      if (e instanceof DOMException && e.name === "AbortError") return; // cerró el menú de compartir
      avisar("No se pudo compartir. Copiá el link de la barra del navegador.");
    }
  }

  if (falla) return <Mensaje texto={falla} />;
  if (!d) return <Mensaje texto="Cargando el informe…" />;
  if (d.estado === "error") return <Mensaje texto="Este diagnóstico no se pudo completar." />;
  if (d.estado !== "listo" || !d.resumen || !d.respuestas || !d.nivel) {
    return <Mensaje texto="El diagnóstico se está haciendo. Esta página se actualiza sola en unos minutos." />;
  }

  const r = d.resumen;
  const nivel = d.nivel;
  const filas = matriz(d);
  const ej = ejemplo(d);
  const evo = evolucionHasta(d);
  const anterior = contraAnterior(d);
  const oferta = d.oferta;
  const esEjemplo = d.id === ID_EJEMPLO;
  const contacto = oferta ? numeroContacto(oferta) : "";
  const motores = d.motores.map((m) => nombreMotor(m.nombre));
  const listaMotores = motores.length > 1 ? `${motores.slice(0, -1).join(", ")} y ${motores.at(-1)}` : motores[0];
  const tiposFuente = Array.from(
    r.fuentes.reduce((mapa, f) => mapa.set(f.tipo, (mapa.get(f.tipo) ?? 0) + f.veces), new Map<string, number>()),
  ).sort((a, b) => b[1] - a[1]);

  return (
    <div className="min-h-screen bg-papel pb-10 print:bg-white print:pb-0">
      <div className="no-imprimir mx-auto flex max-w-[800px] flex-wrap items-center justify-between gap-3 px-4 pt-5">
        {esEjemplo ? (
          <Link href="/" aria-label="Aparecé, inicio">
            <LogoAparece alto={30} />
          </Link>
        ) : (
          <LogoAparece alto={30} />
        )}
        <div className="flex flex-wrap gap-2">
          <button
            onClick={compartir}
            disabled={pdf === "generando"}
            className="rounded-full border border-marca/30 bg-white px-4 py-2 text-sm font-semibold text-marca hover:bg-marca-claro disabled:opacity-60"
          >
            Compartir
          </button>
          <button
            onClick={descargar}
            disabled={pdf === "generando"}
            className="rounded-full bg-marca px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60"
          >
            {pdf === "generando" ? "Armando el PDF…" : "Descargar PDF"}
          </button>
          <button
            onClick={() => window.print()}
            className="hidden rounded-full border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 sm:inline-flex"
          >
            Imprimir
          </button>
        </div>
        {(aviso || pdf === "error") && (
          <p role="status" className="w-full text-right text-sm text-slate-600">
            {aviso ?? "No se pudo armar el PDF. Probá con Imprimir y elegí Guardar como PDF."}
          </p>
        )}
      </div>

      {esEjemplo && (
        <div className="no-imprimir mx-4 mt-4 flex flex-col gap-3 rounded-2xl bg-marca-claro px-5 py-4 sm:mx-auto sm:max-w-[800px] sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[15px] leading-snug text-slate-800">
            <strong className="font-semibold">Informe de ejemplo:</strong> un negocio inventado, con respuestas
            simuladas. Así se ve el diagnóstico del tuyo.
          </p>
          {contacto && (
            <a
              href={linkWhatsApp(MENSAJE_DIAGNOSTICO, contacto)}
              target="_blank"
              rel="noreferrer"
              className="shrink-0 rounded-full bg-marca px-4 py-2 text-center text-sm font-semibold text-white hover:opacity-90"
            >
              Pedí el de tu negocio
            </a>
          )}
        </div>
      )}

      <article className="mx-auto mt-4 max-w-[800px] bg-white px-5 py-8 [print-color-adjust:exact] sm:rounded-3xl sm:px-10 sm:py-10 sm:shadow-[0_1px_2px_rgba(15,23,42,0.05),0_12px_32px_rgba(91,33,182,0.07)] print:mt-0 print:max-w-none print:rounded-none print:p-0 print:shadow-none">
        <header>
          <p className="text-sm font-semibold text-marca">Diagnóstico de visibilidad en IA</p>
          <h1 className="titular mt-2 text-3xl font-bold leading-[1.1] sm:text-[40px]">{d.local}</h1>
          <p className="mt-2 text-slate-600">
            {d.rubro_nombre} en {d.zona}. Medido el {fecha(d.creado)} en {listaMotores}.
          </p>
        </header>

        <section className="sin-cortes mt-8 border-y border-slate-200 py-7">
          <div className="flex flex-col-reverse gap-6 sm:flex-row sm:items-center sm:justify-between">
            <div className="max-w-[60ch]">
              <p className="titular text-[26px] font-semibold leading-tight sm:text-[30px]">{hallazgo(d)}</p>
              <p className="mt-3 text-[17px] leading-relaxed text-slate-600">{frasePorNivel(nivel, d.zona, d.rubro)}</p>
              {anterior && (
                <p className="mt-3 text-[15px] font-medium text-slate-700">
                  {anterior.diferencia > 0
                    ? `Subiste ${anterior.diferencia} puntos desde la medición del ${anterior.fecha}.`
                    : anterior.diferencia < 0
                      ? `Bajaste ${-anterior.diferencia} puntos desde la medición del ${anterior.fecha}.`
                      : `Mismo puntaje que en la medición del ${anterior.fecha}.`}
                </p>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-4 sm:flex-col sm:gap-2">
              <Anillo puntaje={d.puntaje ?? 0} nivel={nivel} tamano={124} />
              <PildoraNivel nivel={nivel} />
            </div>
          </div>
          <dl className="mt-6 grid grid-cols-3 gap-3 sm:gap-6">
            {(
              [
                ["Visibilidad", r.visibilidad, 60, "En cuántas respuestas aparecés"],
                ["Posición", r.posicion, 20, "En qué puesto te nombra"],
                ["Exactitud", r.exactitud, 20, "Si da bien tus datos"],
              ] as const
            ).map(([nombre, valor, maximo, ayuda]) => (
              <div key={nombre}>
                <dt className="text-sm font-semibold">{nombre}</dt>
                <dd>
                  <span className="text-[15px] tabular-nums text-slate-700">
                    {Math.round(valor)} de {maximo}
                  </span>
                  <div className="mt-1.5 h-1.5 rounded-full bg-slate-100">
                    <div className="h-full rounded-full bg-marca" style={{ width: `${(valor / maximo) * 100}%` }} />
                  </div>
                  <p className="mt-1.5 hidden text-xs text-slate-500 sm:block">{ayuda}</p>
                </dd>
              </div>
            ))}
          </dl>
        </section>

        {ej && (
          <section className="sin-cortes mt-9">
            <h2 className="titular text-xl font-semibold">Lo que ve un cliente cuando pregunta</h2>
            <div className="mt-4 rounded-2xl bg-slate-50 p-5 sm:p-6">
              <p className="text-sm text-slate-500">Le preguntamos a {ej.motor}:</p>
              <p className="mt-1 text-lg font-medium leading-snug">«{ej.consulta}»</p>
              <p className="mt-5 text-sm text-slate-500">Respondió recomendando, en este orden:</p>
              <ol className="mt-2 space-y-2">
                {ej.negocios.map((n, i) => {
                  const esElLocal = ej.aparece && ej.posicion === i + 1;
                  return (
                    <li key={`${n}-${i}`} className="flex items-baseline gap-3 text-[17px]">
                      <span className="w-5 shrink-0 text-right text-sm tabular-nums text-slate-400">{i + 1}</span>
                      <span className={esElLocal ? "font-semibold text-marca" : ""}>{n}</span>
                    </li>
                  );
                })}
              </ol>
              {!ej.aparece && (
                <p className="mt-4 border-t border-slate-200 pt-4 text-[17px] font-semibold text-red-700">
                  {d.local} no aparece en la respuesta.
                </p>
              )}
            </div>
          </section>
        )}

        <section className="mt-9">
          <h2 className="titular text-xl font-semibold">Las {r.respuestas} respuestas, una por una</h2>
          <p className="mt-1 text-[15px] text-slate-600">
            {filas.length} preguntas que haría un cliente, hechas en {listaMotores}. Si aparecés, figura tu puesto.
          </p>
          <table className="mt-4 w-full border-collapse text-[14px] sm:text-[15px]">
            <thead>
              <tr className="border-b border-slate-300 text-left text-[13px] text-slate-500">
                <th className="py-2 pr-2 font-medium">Pregunta</th>
                {motores.map((m) => (
                  <th key={m} className="w-[17%] px-1 py-2 text-center font-medium sm:w-[14%]">
                    {m}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filas.map((f) => (
                <tr key={f.numero} className="sin-cortes border-b border-slate-100 align-top">
                  <td className="py-2 pr-2 leading-snug">{f.consulta}</td>
                  {f.celdas.map((c, i) => (
                    <td
                      key={i}
                      className={`px-1 py-2 text-center ${
                        c.aparece ? "font-semibold text-emerald-700" : c.error ? "text-slate-400" : "text-red-700/80"
                      }`}
                    >
                      {c.texto}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="mt-9 grid gap-9 sm:grid-cols-2">
          <div className="sin-cortes">
            <h2 className="titular text-xl font-semibold">Quién aparece en tu lugar</h2>
            {r.competidores.length ? (
              <ol className="mt-3 space-y-2 text-[16px]">
                {r.competidores.slice(0, 5).map((c) => (
                  <li key={c.nombre} className="flex items-baseline justify-between gap-4">
                    <span>{c.nombre}</span>
                    <span className="shrink-0 text-sm tabular-nums text-slate-500">
                      {c.veces} {c.veces === 1 ? "respuesta" : "respuestas"}
                    </span>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="mt-3 text-slate-600">Ningún local se repite en las respuestas.</p>
            )}
          </div>
          <div className="sin-cortes">
            <h2 className="titular text-xl font-semibold">De dónde saca la información</h2>
            {tiposFuente.length ? (
              <ul className="mt-3 space-y-2 text-[16px]">
                {tiposFuente.slice(0, 5).map(([tipo, veces]) => (
                  <li key={tipo} className="flex items-baseline justify-between gap-4">
                    <span>{tipo}</span>
                    <span className="shrink-0 text-sm tabular-nums text-slate-500">
                      {veces} {veces === 1 ? "cita" : "citas"}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-slate-600">Las respuestas no citaron fuentes.</p>
            )}
          </div>
        </section>

        <section className="sin-cortes mt-9">
          <h2 className="titular text-xl font-semibold">Lo que la IA dice de tu {sustantivo(d.rubro).uno}</h2>
          <p className="mt-2 max-w-[65ch] text-[16px] leading-relaxed text-slate-700">{textoDatos(d)}</p>
        </section>

        <section className="sin-cortes mt-9">
          <h2 className="titular text-xl font-semibold">Lo que más te sumaría, en orden</h2>
          <ol className="mt-3 space-y-3">
            {r.acciones.map((a, i) => (
              <li key={a.corto} className="flex gap-4">
                <span className="titular flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-marca-claro text-sm font-bold text-marca">
                  {i + 1}
                </span>
                <p className="max-w-[62ch] pt-1 text-[16px] leading-relaxed text-slate-700">{a.detalle}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="sin-cortes mt-9">
          <h2 className="titular text-xl font-semibold">Evolución del puntaje</h2>
          <p className="mt-1 text-[15px] text-slate-600">{textoEvolucion(evo)}</p>
          {evo.length > 1 && (
            <div className="mt-4">
              <GraficoEvolucion mediciones={evo} />
            </div>
          )}
        </section>

        {oferta && (
          <section className="sin-cortes mt-10 rounded-3xl bg-marca px-5 py-7 text-white sm:px-8 sm:py-8">
            <h2 className="titular text-2xl font-semibold">Cómo seguimos</h2>
            <p className="mt-2 max-w-[60ch] text-[16px] leading-relaxed text-white/85">
              Medimos todos los meses y trabajamos las señales que usa la IA para recomendar.
            </p>
            {oferta.promo && (
              <p className="mt-4 inline-block rounded-2xl bg-white px-4 py-1.5 text-sm font-semibold text-marca">
                {oferta.promo}
              </p>
            )}
            <div className="mt-6 grid gap-4 sm:grid-cols-2">
              {planes(oferta, quienReserva(d.rubro)).map((p) => (
                <div key={p.nombre} className="flex flex-col rounded-2xl bg-white/10 p-5">
                  <h3 className="titular text-lg font-semibold">Plan {p.nombre}</h3>
                  <p className="mt-1 text-[26px] font-bold tabular-nums">
                    {p.precio}
                    <span className="ml-1 text-sm font-medium text-white/75">por mes</span>
                  </p>
                  {p.anual && (
                    <p className="text-sm text-white/85">
                      o <span className="whitespace-nowrap tabular-nums">{p.anual}</span> pagando el año
                    </p>
                  )}
                  {oferta.promo && precioPrimerMes(p.precio) && (
                    <p className="text-sm text-white/85">
                      Primer mes: <strong className="tabular-nums">{precioPrimerMes(p.precio)}</strong> con la promo
                    </p>
                  )}
                  {esEjemplo && PRECIOS_AFUERA[p.clave] && (
                    <p className="mt-1 text-sm text-white/85">
                      Fuera de Argentina: <span className="whitespace-nowrap tabular-nums">{PRECIOS_AFUERA[p.clave].mes}</span> por
                      mes
                      <span className="block">
                        Primer mes:{" "}
                        <span className="whitespace-nowrap tabular-nums">{PRECIOS_AFUERA[p.clave].primerMes}</span> con
                        el 50% de descuento
                      </span>
                    </p>
                  )}
                  {p.condicion && <p className="text-sm font-semibold text-white">{p.condicion}</p>}
                  <ul className="mt-4 flex-1 space-y-2 text-[15px] leading-snug text-white/90">
                    {p.puntos.map((x) => (
                      <li key={x} className="flex gap-2">
                        <span aria-hidden className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-white/70" />
                        {x}
                      </li>
                    ))}
                    {p.siDasTurnos && (
                      <li>
                        <strong>{SI_DAS_TURNOS}</strong>
                        <ul className="mt-2 space-y-2">
                          {p.siDasTurnos.map((x) => (
                            <li key={x} className="flex gap-2">
                              <span aria-hidden className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-white/70" />
                              {x}
                            </li>
                          ))}
                        </ul>
                      </li>
                    )}
                  </ul>
                  {p.nota && <p className="mt-3 text-[13px] text-white/70">{p.nota}</p>}
                  {contacto && !esEjemplo && (
                    <a
                      href={linkWhatsApp(textoContratar(d.local, p.nombre), contacto)}
                      target="_blank"
                      rel="noreferrer"
                      className="no-imprimir mt-5 rounded-full bg-white px-4 py-2.5 text-center text-sm font-semibold text-marca hover:bg-marca-claro"
                    >
                      Quiero el plan {p.nombre}
                    </a>
                  )}
                </div>
              ))}
              {/* El tercer plan no tiene precio: se arma con cada negocio. */}
              <div className="flex flex-col rounded-2xl bg-white/10 p-5 sm:col-span-2">
                <h3 className="titular text-lg font-semibold">Plan {PLAN_PERSONALIZADO.nombre}</h3>
                <p className="mt-1 text-[22px] leading-tight font-bold">{PLAN_PERSONALIZADO.enLugarDelPrecio}</p>
                <p className="mt-1 max-w-[70ch] text-sm text-white/85">{PLAN_PERSONALIZADO.paraQuien}</p>
                <ul className="mt-4 flex-1 space-y-2 text-[15px] leading-snug text-white/90">
                  {PLAN_PERSONALIZADO.puntos.map((x) => (
                    <li key={x} className="flex gap-2">
                      <span aria-hidden className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-white/70" />
                      {x}
                    </li>
                  ))}
                </ul>
                {contacto && !esEjemplo && (
                  <a
                    href={linkWhatsApp(textoPersonalizado(d.local), contacto)}
                    target="_blank"
                    rel="noreferrer"
                    className="no-imprimir mt-5 rounded-full bg-white px-4 py-2.5 text-center text-sm font-semibold text-marca hover:bg-marca-claro sm:self-start sm:px-6"
                  >
                    Quiero armar mi plan
                  </a>
                )}
              </div>
            </div>
            <p className="mt-4 max-w-[70ch] text-sm leading-relaxed text-white/85">
              {RESERVAS_BETA.titulo}. {RESERVAS_BETA.detalle}
            </p>
            {esEjemplo && <p className="mt-2 max-w-[70ch] text-sm leading-relaxed text-white/75">{NOTA_PRECIOS}</p>}
            {esEjemplo && contacto && (
              <a
                href={linkWhatsApp(MENSAJE_DIAGNOSTICO, contacto)}
                target="_blank"
                rel="noreferrer"
                className="no-imprimir mt-6 block rounded-full bg-white px-5 py-3 text-center text-[15px] font-semibold text-marca hover:bg-marca-claro sm:inline-block"
              >
                Pedí tu diagnóstico gratis por WhatsApp
              </a>
            )}
            <p className="mt-5 text-[15px] text-white/85">
              {!contacto
                ? "Para arrancar, respondé el mensaje con el que te llegó este informe."
                : esEjemplo
                  ? `O escribinos al ${telefonoLegible(contacto)} con el nombre de tu negocio y tu zona.`
                  : `Escribinos por WhatsApp al ${telefonoLegible(contacto)} para arrancar.`}
            </p>
          </section>
        )}

        <footer className="mt-8 space-y-2 text-[13px] leading-relaxed text-slate-500">
          {esDemo(d) && (
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-amber-800">
              Informe de ejemplo: las respuestas son simuladas y los negocios, inventados.
            </p>
          )}
          <p>
            Las respuestas de la IA cambian con el tiempo: este diagnóstico es una foto del {fecha(d.creado)}. No
            podemos prometer que la IA te nombre; medimos y mejoramos las señales que suele usar.
          </p>
          {oferta?.firma && <p className="font-medium text-slate-600">{oferta.firma}</p>}
          <p className="flex items-center gap-2 pt-2">
            <span>Aparecé es un producto de</span>
            <LogoOblicua alto={13} />
          </p>
        </footer>
      </article>
    </div>
  );
}

/** El informe de ejemplo de la portada: un archivo estático hecho con los motores simulados, con la fecha de hoy
 * y las condiciones de la portada. No llama a la API. */
async function informeEjemplo(): Promise<Diagnostico> {
  const r = await fetch("/informe-ejemplo.json");
  if (!r.ok) throw new Error(`No se pudo leer el informe de ejemplo (${r.status})`);
  const d: Diagnostico = await r.json();
  const hoy = new Date().toISOString();
  return {
    ...d,
    id: ID_EJEMPLO,
    creado: hoy,
    oferta: OFERTA_PUBLICA,
    evolucion: (d.evolucion ?? []).map((m) => ({ ...m, fecha: hoy })),
  };
}

function Mensaje({ texto }: { texto: string }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-papel px-4">
      <p className="max-w-sm text-center text-slate-600">{texto}</p>
    </div>
  );
}
