"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Anillo } from "@/components/Puntaje";
import { api, fecha, NIVELES, type Diagnostico } from "@/lib/api";

// Informe de una página para mandarle al dueño (como PDF o imagen). Sigue la plantilla del kit.
export default function Informe() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Diagnostico | null>(null);

  useEffect(() => {
    api.diagnostico(id).then(setD);
  }, [id]);

  if (!d) return <p className="text-slate-500">Cargando…</p>;
  if (d.estado !== "listo" || !d.resumen || !d.respuestas) {
    return <p className="text-slate-500">El diagnóstico todavía no terminó.</p>;
  }

  const r = d.resumen;
  const nivel = d.nivel ?? "rojo";
  const base = d.respuestas.filter((x) => x.tipo === "base");
  const numeros = Array.from(new Set(base.map((x) => x.numero))).sort((a, b) => a - b);

  return (
    <div className="mx-auto max-w-[210mm]">
      <div className="no-imprimir mb-4 flex justify-between">
        <Link href={`/diagnosticos/${d.id}`} className="text-sm text-marca hover:underline">
          ← Volver al diagnóstico
        </Link>
        <button
          onClick={() => window.print()}
          className="rounded-lg bg-marca px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
        >
          Imprimir o guardar como PDF
        </button>
      </div>

      <article className="space-y-4 bg-white p-8 text-[13px] leading-snug shadow-sm print:p-0 print:shadow-none">
        <header className="flex items-start justify-between gap-6 border-b border-slate-200 pb-4">
          <div>
            <p className="text-xs font-bold uppercase tracking-wider text-marca">Diagnóstico Aparecé</p>
            <h1 className="mt-1 text-2xl font-bold">{d.local}</h1>
            <p className="text-slate-600">{d.zona}</p>
            <p className="mt-2 text-xs text-slate-500">
              {fecha(d.creado)} · {d.motores.map((m) => m.nombre).join(", ")} · {numeros.length} consultas por motor
            </p>
          </div>
          <div className="flex flex-col items-center">
            <Anillo puntaje={d.puntaje ?? 0} nivel={nivel} tamano={110} />
            <span className={`text-xs font-semibold ${NIVELES[nivel].texto}`}>{NIVELES[nivel].etiqueta}</span>
          </div>
        </header>

        <section>
          <h2 className="text-base font-bold">
            Aparecés en {r.apariciones} de {r.respuestas} respuestas
          </h2>
          <table className="mt-2 w-full border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 text-left">
                <th className="border border-slate-200 px-2 py-1">Consulta</th>
                {d.motores.map((m) => (
                  <th key={m.id} className="border border-slate-200 px-2 py-1 text-center">
                    {m.nombre.replace(" (simulado)", "")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {numeros.map((n) => {
                const fila = base.filter((x) => x.numero === n);
                return (
                  <tr key={n}>
                    <td className="border border-slate-200 px-2 py-1">{fila[0]?.consulta}</td>
                    {d.motores.map((m) => {
                      const c = fila.find((x) => x.motor === m.id);
                      const texto = !c || c.error ? "–" : c.aparece ? (c.posicion ? `Sí, ${c.posicion}.º` : "Sí") : "No";
                      return (
                        <td
                          key={m.id}
                          className={`border border-slate-200 px-2 py-1 text-center ${
                            c?.aparece ? "font-semibold text-emerald-700" : "text-slate-500"
                          }`}
                        >
                          {texto}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>

        <section className="grid grid-cols-2 gap-6">
          <div>
            <h2 className="text-base font-bold">Quién aparece en tu lugar</h2>
            <p className="mt-1">{r.competidores.map((c) => c.nombre).join(", ") || "Nadie en particular."}</p>
          </div>
          <div>
            <h2 className="text-base font-bold">De dónde saca la IA la información</h2>
            <p className="mt-1">
              {Array.from(new Set(r.fuentes.map((f) => f.tipo))).join(", ") || "Las respuestas no citaron fuentes."}
            </p>
          </div>
        </section>

        <section>
          <h2 className="text-base font-bold">Tres cosas para mejorar</h2>
          <ol className="mt-1 list-decimal space-y-1 pl-5">
            {r.acciones.map((a) => (
              <li key={a.corto}>{a.detalle}</li>
            ))}
          </ol>
        </section>

        <section className="rounded-lg bg-marca-claro p-4">
          <h2 className="text-base font-bold">Cómo seguimos</h2>
          <ul className="mt-1 space-y-1">
            <li>
              <strong>Plan Medición, desde {r.precio_medicion} por mes:</strong> informe mensual con el puntaje, la
              comparación con el mes anterior y 5 recomendaciones.
            </li>
            <li>
              <strong>Plan Gestión, desde {r.precio_gestion} por mes:</strong> lo anterior, más los cambios hechos por
              nosotros en la ficha de Google, las reseñas y la web.
            </li>
          </ul>
        </section>

        {d.motores.some((m) => m.id.startsWith("demo")) && (
          <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            Informe de ejemplo: las respuestas son simuladas y los negocios, inventados.
          </p>
        )}

        <p className="text-[11px] text-slate-500">
          Las respuestas de la IA cambian con el tiempo: este diagnóstico es una foto del {fecha(d.creado)}. No
          podemos prometer que la IA nombre al local; medimos y mejoramos las señales que suele usar.
        </p>
      </article>
    </div>
  );
}
