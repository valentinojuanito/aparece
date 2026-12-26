"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { PildoraNivel } from "@/components/Puntaje";
import { api, fecha, type Diagnostico, type Motor, type Rubro, type Salud } from "@/lib/api";

const ZONAS = ["el centro de La Plata", "calle 12 en La Plata", "Palermo", "Pinamar", "la avenida Bunge en Pinamar"];

export default function Inicio() {
  const router = useRouter();
  const [salud, setSalud] = useState<Salud | null>(null);
  const [rubros, setRubros] = useState<Rubro[]>([]);
  const [motores, setMotores] = useState<Motor[]>([]);
  const [historial, setHistorial] = useState<Diagnostico[]>([]);
  const [elegidos, setElegidos] = useState<string[]>([]);
  const [form, setForm] = useState({ local: "", zona: "", rubro: "gastronomia", direccion: "", horario: "" });
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.salud(), api.rubros(), api.motores(), api.diagnosticos()])
      .then(([s, r, m, h]) => {
        setSalud(s);
        setRubros(r);
        setMotores(m);
        setElegidos(m.filter((x) => x.por_defecto).map((x) => x.id));
        setHistorial(h);
      })
      .catch(() => setError("No se pudo conectar con la API. ¿Está corriendo en el puerto 8000?"));
  }, []);

  const cambiar = (campo: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [campo]: e.target.value });

  const alternar = (id: string) =>
    setElegidos((prev) => (prev.includes(id) ? prev.filter((m) => m !== id) : [...prev, id]));

  async function enviar(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (elegidos.length === 0) {
      setError("Elegí al menos un motor.");
      return;
    }
    setEnviando(true);
    try {
      const { id } = await api.crear({ ...form, motores: elegidos });
      router.push(`/admin/diagnostico/?id=${id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo crear el diagnóstico.");
      setEnviando(false);
    }
  }

  const rubro = rubros.find((r) => r.id === form.rubro);

  return (
    <div className="space-y-8">
      {salud?.modo === "demo" && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <strong>Modo demo.</strong> Las respuestas son simuladas y los negocios, inventados. Para preguntarles a
          ChatGPT, Gemini y Claude de verdad, cargá las claves en <code>api/.env</code>.
        </div>
      )}

      <section className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
        <form onSubmit={enviar} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Nuevo diagnóstico</h1>
            <p className="mt-1 text-sm text-slate-600">
              Le preguntamos a la IA lo mismo que preguntaría un cliente y medimos si nombra al local.
            </p>
          </div>

          <label className="block">
            <span className="text-sm font-medium">Nombre del local</span>
            <input
              required
              minLength={2}
              value={form.local}
              onChange={cambiar("local")}
              placeholder="Como figura en Google"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-marca focus:outline-none"
            />
          </label>

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="text-sm font-medium">Zona</span>
              <input
                required
                minLength={2}
                list="zonas"
                value={form.zona}
                onChange={cambiar("zona")}
                placeholder="el centro de La Plata"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-marca focus:outline-none"
              />
              <datalist id="zonas">
                {ZONAS.map((z) => (
                  <option key={z} value={z} />
                ))}
              </datalist>
            </label>
            <label className="block">
              <span className="text-sm font-medium">Rubro</span>
              <select
                value={form.rubro}
                onChange={cambiar("rubro")}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 focus:border-marca focus:outline-none"
              >
                {[...new Set(rubros.map((r) => r.grupo ?? "Rubros"))].map((grupo) => (
                  <optgroup key={grupo} label={grupo}>
                    {rubros
                      .filter((r) => (r.grupo ?? "Rubros") === grupo)
                      .sort((a, b) => a.nombre.localeCompare(b.nombre, "es"))
                      .map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.nombre}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </label>
          </div>

          <fieldset className="rounded-lg border border-slate-200 p-4">
            <legend className="px-1 text-sm font-medium">Datos reales (para medir la exactitud)</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              <input
                value={form.direccion}
                onChange={cambiar("direccion")}
                placeholder="Dirección: calle 12 nº 1234"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-marca focus:outline-none"
              />
              <input
                value={form.horario}
                onChange={cambiar("horario")}
                placeholder="Horario: de martes a domingo de 12 a 24"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-marca focus:outline-none"
              />
            </div>
          </fieldset>

          <fieldset>
            <legend className="text-sm font-medium">Motores</legend>
            <div className="mt-2 flex flex-wrap gap-2">
              {motores
                .filter((m) => m.disponible)
                .filter((m) => !m.simulado || salud?.modo === "demo")
                .map((m) => (
                  <button
                    type="button"
                    key={m.id}
                    onClick={() => alternar(m.id)}
                    className={`rounded-full border px-3 py-1 text-sm ${
                      elegidos.includes(m.id)
                        ? "border-marca bg-marca-claro text-marca"
                        : "border-slate-300 text-slate-600"
                    }`}
                  >
                    {m.nombre}
                  </button>
                ))}
            </div>
            <p className="mt-2 text-xs text-slate-500">
              {rubro ? `${rubro.consultas.length} consultas por motor` : ""}: 10 sobre el rubro en la zona y 2 sobre
              el local.
            </p>
          </fieldset>

          {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

          <button
            type="submit"
            disabled={enviando}
            className="w-full rounded-lg bg-marca px-4 py-2.5 font-semibold text-white hover:opacity-90 disabled:opacity-60"
          >
            {enviando ? "Creando…" : "Hacer el diagnóstico"}
          </button>
        </form>

        <aside className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="font-semibold">Cómo se calcula el puntaje</h2>
          <ul className="space-y-2 text-sm text-slate-600">
            <li>
              <strong className="text-slate-900">Visibilidad, hasta 60.</strong> En cuántas respuestas aparece el
              local.
            </li>
            <li>
              <strong className="text-slate-900">Posición, hasta 20.</strong> 20 si sale entre los 3 primeros, 10 en
              el 4.º o 5.º, 5 después.
            </li>
            <li>
              <strong className="text-slate-900">Exactitud, hasta 20.</strong> Si la IA da bien la dirección, el
              horario y el rubro.
            </li>
          </ul>
          <div className="flex gap-2 pt-2 text-xs">
            <span className="rounded-full bg-red-50 px-2 py-0.5 text-red-700">0 a 30: casi invisible</span>
            <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700">31 a 60: a veces</span>
            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700">61 a 100: bien</span>
          </div>
        </aside>
      </section>

      <section id="historial" className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold">Últimos diagnósticos</h2>
        {historial.length === 0 ? (
          <p className="mt-2 text-sm text-slate-500">Todavía no hay diagnósticos.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-4">Local</th>
                  <th className="py-2 pr-4">Zona</th>
                  <th className="py-2 pr-4">Rubro</th>
                  <th className="py-2 pr-4">Aparece</th>
                  <th className="py-2 pr-4">Puntaje</th>
                  <th className="py-2">Fecha</th>
                </tr>
              </thead>
              <tbody>
                {historial.map((d) => (
                  <tr key={d.id} className="border-t border-slate-100">
                    <td className="py-2 pr-4 font-medium">
                      <Link href={`/admin/diagnostico/?id=${d.id}`} className="text-marca hover:underline">
                        {d.local}
                      </Link>
                      {d.local_id && (
                        <Link href={`/admin/local/?id=${d.local_id}`} className="ml-2 text-xs text-slate-500 hover:text-marca">
                          Gestión
                        </Link>
                      )}
                    </td>
                    <td className="py-2 pr-4">{d.zona}</td>
                    <td className="py-2 pr-4">{d.rubro_nombre}</td>
                    <td className="py-2 pr-4">
                      {d.estado === "listo" ? `${d.apariciones ?? 0} de ${d.respuestas_base ?? 0}` : "…"}
                    </td>
                    <td className="py-2 pr-4">
                      {d.estado === "listo" && d.nivel ? (
                        <span className="flex items-center gap-2">
                          <strong>{d.puntaje}</strong> <PildoraNivel nivel={d.nivel} />
                        </span>
                      ) : d.estado === "error" ? (
                        <span className="text-red-600">Error</span>
                      ) : (
                        <span className="text-slate-500">
                          {d.progreso}/{d.total}
                        </span>
                      )}
                    </td>
                    <td className="py-2 text-slate-500">{fecha(d.creado)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
