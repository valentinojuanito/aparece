"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Anillo, PildoraNivel } from "@/components/Puntaje";
import { TextoIA } from "@/components/TextoIA";
import { api, DATOS, fecha, NIVELES, type Datos, type Diagnostico, type Respuesta } from "@/lib/api";

function etiquetaCelda(r: Respuesta | undefined): { texto: string; clase: string } {
  if (!r) return { texto: "…", clase: "text-slate-400" };
  if (r.error) return { texto: "Error", clase: "bg-slate-100 text-slate-500" };
  if (r.aparece && r.posicion) return { texto: `Sí, ${r.posicion}.º`, clase: "bg-emerald-50 text-emerald-700 font-semibold" };
  if (r.aparece) return { texto: "Sí, nombrado", clase: "bg-emerald-50 text-emerald-700" };
  return { texto: "No", clase: "bg-red-50 text-red-600" };
}

export default function VerDiagnostico() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Diagnostico | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elegida, setElegida] = useState<Respuesta | null>(null);
  const [copiado, setCopiado] = useState(false);
  const [guardando, setGuardando] = useState(false);

  const cargar = useCallback(async () => {
    try {
      setD(await api.diagnostico(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar el diagnóstico.");
    }
  }, [id]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  useEffect(() => {
    if (d?.estado !== "en_curso") return;
    const t = setInterval(cargar, 1500);
    return () => clearInterval(t);
  }, [d?.estado, cargar]);

  async function marcar(datos: Datos) {
    setGuardando(true);
    try {
      setD(await api.marcarDatos(id, datos));
    } finally {
      setGuardando(false);
    }
  }

  async function copiar(texto: string) {
    await navigator.clipboard.writeText(texto);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  }

  if (error) return <p className="rounded-lg bg-red-50 p-4 text-red-700">{error}</p>;
  if (!d) return <p className="text-slate-500">Cargando…</p>;

  if (d.estado !== "listo" || !d.resumen || !d.respuestas) {
    const avance = d.total ? Math.round((d.progreso / d.total) * 100) : 0;
    return (
      <div className="mx-auto max-w-xl space-y-4 rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
        <h1 className="text-xl font-bold">Diagnosticando {d.local}</h1>
        {d.estado === "error" ? (
          <p className="text-red-600">Hubo un error: {d.error}</p>
        ) : (
          <>
            <p className="text-sm text-slate-600">
              Preguntándoles a {d.motores.map((m) => m.nombre).join(", ")}: {d.progreso} de {d.total} respuestas.
            </p>
            <div className="h-2 overflow-hidden rounded-full bg-slate-100">
              <div className="h-full bg-marca transition-all" style={{ width: `${avance}%` }} />
            </div>
          </>
        )}
      </div>
    );
  }

  const r = d.resumen;
  const nivel = d.nivel ?? "rojo";
  const base = d.respuestas.filter((x) => x.tipo === "base");
  const numeros = Array.from(new Set(base.map((x) => x.numero))).sort((a, b) => a - b);
  const sobreLocal = d.respuestas.filter((x) => x.tipo === "local");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{d.local}</h1>
          <p className="text-sm text-slate-600">
            {d.zona} · {d.rubro_nombre} · {fecha(d.creado)} · {d.motores.map((m) => m.nombre).join(", ")}
          </p>
        </div>
        <div className="flex gap-2">
          <Link
            href={`/diagnosticos/${d.id}/informe`}
            className="rounded-lg bg-marca px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
          >
            Ver informe de una página
          </Link>
          <button
            onClick={() => copiar(r.whatsapp)}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold hover:bg-slate-50"
          >
            {copiado ? "¡Copiado!" : "Copiar WhatsApp"}
          </button>
        </div>
      </div>

      <section className="grid gap-4 lg:grid-cols-3">
        <div className={`flex items-center gap-5 rounded-xl border bg-white p-5 shadow-sm ${NIVELES[nivel].borde}`}>
          <Anillo puntaje={d.puntaje ?? 0} nivel={nivel} />
          <div className="space-y-1">
            <PildoraNivel nivel={nivel} />
            <p className="text-sm text-slate-700">
              Aparece en <strong>{r.apariciones}</strong> de <strong>{r.respuestas}</strong> respuestas.
            </p>
            {!r.completo && <p className="text-xs text-amber-700">Puntaje parcial: falta revisar los datos.</p>}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-500">Cómo se compone</h2>
          <dl className="mt-3 space-y-2 text-sm">
            {[
              ["Visibilidad", r.visibilidad, 60],
              ["Posición", r.posicion, 20],
              ["Exactitud", r.exactitud, 20],
            ].map(([nombre, valor, maximo]) => (
              <div key={nombre as string}>
                <div className="flex justify-between">
                  <dt>{nombre}</dt>
                  <dd className="font-semibold">
                    {Math.round(valor as number)} / {maximo}
                  </dd>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-marca"
                    style={{ width: `${((valor as number) / (maximo as number)) * 100}%` }}
                  />
                </div>
              </div>
            ))}
          </dl>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-500">Datos que da la IA</h2>
          <p className="mt-2 text-sm">
            {d.datos ? <strong>{DATOS[d.datos]}.</strong> : <strong>Sin revisar.</strong>} {d.datos_detalle}
          </p>
          <p className="mt-3 text-xs text-slate-500">Corregilo a mano si hace falta:</p>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {(Object.keys(DATOS) as Datos[]).map((k) => (
              <button
                key={k}
                disabled={guardando}
                onClick={() => marcar(k)}
                className={`rounded-full border px-2.5 py-0.5 text-xs ${
                  d.datos === k ? "border-marca bg-marca-claro text-marca" : "border-slate-300 text-slate-600"
                }`}
              >
                {DATOS[k]}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="font-semibold">Dónde aparece y dónde no</h2>
        <p className="text-sm text-slate-500">Tocá una celda para ver la respuesta completa.</p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">Consulta</th>
                {d.motores.map((m) => (
                  <th key={m.id} className="px-2 py-2 text-center">
                    {m.nombre}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {numeros.map((n) => {
                const fila = base.filter((x) => x.numero === n);
                return (
                  <tr key={n} className="border-t border-slate-100">
                    <td className="py-1.5 pr-3">{fila[0]?.consulta}</td>
                    {d.motores.map((m) => {
                      const celda = fila.find((x) => x.motor === m.id);
                      const e = etiquetaCelda(celda);
                      return (
                        <td key={m.id} className="px-2 py-1.5 text-center">
                          <button
                            onClick={() => celda && setElegida(celda)}
                            className={`w-full rounded-md px-2 py-1 text-xs ${e.clase} ${
                              elegida === celda ? "ring-2 ring-marca" : ""
                            }`}
                          >
                            {e.texto}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {elegida && (
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-start justify-between gap-4">
              <p className="text-sm font-semibold">
                {d.motores.find((m) => m.id === elegida.motor)?.nombre}: «{elegida.consulta}»
              </p>
              <button onClick={() => setElegida(null)} className="text-xs text-slate-500 hover:text-slate-800">
                Cerrar
              </button>
            </div>
            {elegida.error ? (
              <p className="mt-2 text-sm text-red-600">{elegida.error}</p>
            ) : (
              <div className="mt-2">
                <TextoIA texto={elegida.texto} />
              </div>
            )}
            {elegida.negocios.length > 0 && (
              <p className="mt-3 text-xs text-slate-500">
                Negocios que nombra, en orden: {elegida.negocios.join(" · ")}
              </p>
            )}
            {elegida.fuentes.length > 0 && (
              <p className="mt-1 text-xs text-slate-500">
                Fuentes:{" "}
                {elegida.fuentes.map((f, i) => (
                  <a key={i} href={f.url} target="_blank" rel="noreferrer" className="mr-2 text-marca underline">
                    {f.titulo || f.url}
                  </a>
                ))}
              </p>
            )}
          </div>
        )}
      </section>

      <section className="grid gap-4 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="font-semibold">Quién aparece en su lugar</h2>
          <ol className="mt-3 space-y-1.5 text-sm">
            {r.competidores.map((c) => (
              <li key={c.nombre} className="flex justify-between gap-3">
                <span>{c.nombre}</span>
                <span className="text-slate-500">{c.veces} resp.</span>
              </li>
            ))}
          </ol>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="font-semibold">De dónde saca la información</h2>
          <ul className="mt-3 space-y-1.5 text-sm">
            {r.fuentes.map((f) => (
              <li key={f.dominio} className="flex justify-between gap-3">
                <span>
                  {f.tipo} <span className="text-xs text-slate-400">({f.dominio})</span>
                </span>
                <span className="text-slate-500">{f.veces}</span>
              </li>
            ))}
            {r.fuentes.length === 0 && <li className="text-slate-500">Las respuestas no citaron fuentes.</li>}
          </ul>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="font-semibold">Tres cosas para mejorar</h2>
          <ol className="mt-3 list-decimal space-y-2 pl-5 text-sm">
            {r.acciones.map((a) => (
              <li key={a.corto}>{a.detalle}</li>
            ))}
          </ol>
        </div>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="font-semibold">Qué dice la IA del local</h2>
          <div className="mt-3 space-y-3">
            {sobreLocal.map((x) => (
              <div key={`${x.numero}-${x.motor}`} className="text-sm">
                <p className="text-xs font-semibold text-slate-500">
                  {d.motores.find((m) => m.id === x.motor)?.nombre} · «{x.consulta}»
                </p>
                {x.error ? <p className="text-red-600">{x.error}</p> : <TextoIA texto={x.texto} />}
              </div>
            ))}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="font-semibold">Mensaje para mandar por WhatsApp</h2>
          <pre className="mt-3 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-sans text-sm text-slate-700">
            {r.whatsapp}
          </pre>
          <button
            onClick={() => copiar(r.whatsapp)}
            className="mt-3 rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-semibold hover:bg-slate-50"
          >
            {copiado ? "¡Copiado!" : "Copiar"}
          </button>
          <p className="mt-2 text-xs text-slate-500">
            Mandalo solo al número comercial que publica el local, con un seguimiento como máximo.
          </p>
        </div>
      </section>
    </div>
  );
}
