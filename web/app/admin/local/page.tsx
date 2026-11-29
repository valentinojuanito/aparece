"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { GraficoEvolucion, textoEvolucion } from "@/components/Evolucion";
import { PildoraNivel } from "@/components/Puntaje";
import { api, fecha, type ContenidoGestion, type Gestion, type TareaGestion } from "@/lib/api";

// Plan Gestión: lo que hay que hacer cada mes por el cliente y los textos listos para copiar.
export default function Pagina() {
  return (
    <Suspense fallback={<p className="text-slate-500">Cargando…</p>}>
      <GestionDelCliente />
    </Suspense>
  );
}

function sumarMes(mes: string, cuanto: number): string {
  const [a, m] = mes.split("-").map(Number);
  const d = new Date(a, m - 1 + cuanto, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function nombreMes(mes: string): string {
  const [a, m] = mes.split("-").map(Number);
  return new Date(a, m - 1, 1).toLocaleDateString("es-AR", { month: "long", year: "numeric" });
}

function BotonCopiar({ texto, etiqueta = "Copiar" }: { texto: string; etiqueta?: string }) {
  const [copiado, setCopiado] = useState(false);
  return (
    <button
      onClick={async () => {
        await navigator.clipboard.writeText(texto);
        setCopiado(true);
        setTimeout(() => setCopiado(false), 1800);
      }}
      className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-1 text-xs font-semibold hover:bg-slate-50"
    >
      {copiado ? "¡Copiado!" : etiqueta}
    </button>
  );
}

function GestionDelCliente() {
  const parametros = useSearchParams();
  const id = parametros.get("id") ?? "";
  const [g, setG] = useState<Gestion | null>(null);
  const [mes, setMes] = useState<string | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [generando, setGenerando] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!id) return setError("Falta el id del local en la dirección.");
    try {
      setG(await api.gestion(id, mes));
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar el local.");
    }
  }, [id, mes]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  async function marcar(t: TareaGestion) {
    if (!g) return;
    setG(await api.marcarTarea(id, g.mes, t.clave, !t.hecha));
  }

  async function generar() {
    setGenerando(true);
    setAviso(null);
    try {
      const c = await api.generarContenidos(id);
      setAviso(c.aviso ?? null);
      await cargar();
    } catch (e) {
      setAviso(e instanceof Error ? e.message : "No se pudieron generar los textos.");
    } finally {
      setGenerando(false);
    }
  }

  if (error) return <p className="rounded-lg bg-red-50 p-4 text-red-700">{error}</p>;
  if (!g) return <p className="text-slate-500">Cargando…</p>;

  const areas = Array.from(new Set(g.items.map((t) => t.area)));
  const citadas = g.fuentes.filter((f) => !["Ficha de Google", "Web del local"].includes(f.tipo)).slice(0, 4);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-marca">Plan Gestión</p>
          <h1 className="text-2xl font-bold tracking-tight">{g.local.nombre}</h1>
          <p className="text-sm text-slate-600">
            {g.local.rubro_nombre} en {g.local.zona}
          </p>
        </div>
        {g.ultimo && (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="text-slate-600">
              Último diagnóstico: <strong>{g.ultimo.puntaje}</strong> de 100, {fecha(g.ultimo.fecha)}
            </span>
            {g.ultimo.nivel && <PildoraNivel nivel={g.ultimo.nivel} />}
            <Link
              href={`/admin/diagnostico/?id=${g.ultimo.id}`}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-semibold hover:bg-slate-50"
            >
              Ver diagnóstico
            </Link>
          </div>
        )}
      </div>

      <section className="grid gap-4 lg:grid-cols-[1.2fr_1fr]">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-semibold">Tareas de {nombreMes(g.mes)}</h2>
            <div className="flex gap-1">
              <button
                onClick={() => setMes(sumarMes(g.mes, -1))}
                aria-label="Mes anterior"
                className="rounded-md border border-slate-300 px-2 py-0.5 text-sm hover:bg-slate-50"
              >
                ‹
              </button>
              <button
                onClick={() => setMes(sumarMes(g.mes, 1))}
                aria-label="Mes siguiente"
                className="rounded-md border border-slate-300 px-2 py-0.5 text-sm hover:bg-slate-50"
              >
                ›
              </button>
            </div>
          </div>
          <div className="mt-2 flex items-center gap-3">
            <div className="h-2 flex-1 rounded-full bg-slate-100">
              <div className="h-full rounded-full bg-marca" style={{ width: `${(100 * g.hechas) / g.items.length}%` }} />
            </div>
            <span className="text-xs text-slate-600">
              {g.hechas} de {g.items.length}
            </span>
          </div>
          <div className="mt-4 space-y-4">
            {areas.map((area) => (
              <div key={area}>
                <h3 className="text-sm font-semibold text-slate-500">{area}</h3>
                <ul className="mt-1.5 space-y-1">
                  {g.items
                    .filter((t) => t.area === area)
                    .map((t) => (
                      <li key={t.clave}>
                        <label className="flex cursor-pointer items-start gap-2.5 rounded-md px-1 py-1 text-sm hover:bg-slate-50">
                          <input
                            type="checkbox"
                            checked={t.hecha}
                            onChange={() => marcar(t)}
                            className="mt-0.5 h-4 w-4 accent-[var(--color-marca)]"
                          />
                          <span className={t.hecha ? "text-slate-400 line-through" : ""}>{t.texto}</span>
                          {t.hecha && t.fecha && (
                            <span className="ml-auto shrink-0 text-xs text-slate-400">{fecha(t.fecha)}</span>
                          )}
                        </label>
                      </li>
                    ))}
                </ul>
                {area === "Directorios locales" && citadas.length > 0 && (
                  <p className="mt-1 pl-1 text-xs text-slate-500">
                    En el último diagnóstico, la IA citó: {citadas.map((f) => f.dominio).join(", ")}.
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="font-semibold">Evolución</h2>
          <p className="text-sm text-slate-600">{textoEvolucion(g.evolucion)}</p>
          {g.evolucion.length > 1 && (
            <div className="mt-3">
              <GraficoEvolucion mediciones={g.evolucion} alto={170} />
            </div>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-2xl">
            <h2 className="font-semibold">Textos para copiar y pegar</h2>
            <p className="text-sm text-slate-600">
              Descripción para Google Maps, 5 preguntas frecuentes para la web y respuestas a reseñas, armadas con el
              último diagnóstico. Revisalos antes de publicarlos: lo que dice [completar] lo tiene que poner el cliente.
            </p>
          </div>
          <div className="text-right">
            <button
              onClick={generar}
              disabled={generando || !g.ultimo}
              className="rounded-lg bg-marca px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60"
            >
              {generando ? "Generando…" : g.contenido ? "Volver a generar" : g.ia ? "Generar con IA" : "Generar borrador"}
            </button>
            <p className="mt-1 text-xs text-slate-500">
              {g.ia
                ? `Hasta USD ${g.costo_contenidos_usd.toFixed(2).replace(".", ",")} por vez (Claude).`
                : "Sin clave de Claude: borrador con lugares para completar."}
            </p>
          </div>
        </div>
        {aviso && <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">{aviso}</p>}
        {g.contenido && <Contenidos c={g.contenido} />}
      </section>
    </div>
  );
}

function Contenidos({ c }: { c: ContenidoGestion }) {
  const todasLasFaq = c.faqs.map((f) => `${f.pregunta}\n${f.respuesta}`).join("\n\n");
  return (
    <div className="mt-5 space-y-6">
      <p className="text-xs text-slate-500">
        Generado el {fecha(c.creado)} {c.origen === "ia" ? "con IA" : "como borrador sin IA"}.
      </p>
      <div>
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold">Descripción para Google Maps</h3>
          <BotonCopiar texto={c.descripcion} />
        </div>
        <p className="mt-2 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm leading-relaxed">{c.descripcion}</p>
        <p className="mt-1 text-xs text-slate-500">{c.descripcion.length} de 750 caracteres que permite Google.</p>
      </div>
      <div>
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold">Preguntas frecuentes para la web</h3>
          <BotonCopiar texto={todasLasFaq} etiqueta="Copiar las 5" />
        </div>
        <ol className="mt-2 space-y-2">
          {c.faqs.map((f, i) => (
            <li key={i} className="flex items-start justify-between gap-3 rounded-lg bg-slate-50 p-3 text-sm">
              <div>
                <p className="font-semibold">{f.pregunta}</p>
                <p className="mt-0.5 text-slate-700">{f.respuesta}</p>
              </div>
              <BotonCopiar texto={`${f.pregunta}\n${f.respuesta}`} />
            </li>
          ))}
        </ol>
      </div>
      <div>
        <h3 className="text-sm font-semibold">Respuestas a reseñas</h3>
        <div className="mt-2 grid gap-3 md:grid-cols-3">
          {c.resenas.map((r, i) => (
            <div key={i} className="flex flex-col rounded-lg bg-slate-50 p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold">{r.caso}</span>
                <BotonCopiar texto={r.texto} />
              </div>
              <p className="mt-2 text-slate-700">{r.texto}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
