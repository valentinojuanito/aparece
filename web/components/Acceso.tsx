"use client";

import { useEffect, useState } from "react";
import { LogoAparece } from "@/components/Logo";
import { api, claveGuardada, ErrorApi, guardarClave } from "@/lib/api";

// Pide la clave del panel cuando la API la exige (en producción). Los informes públicos no pasan por acá.
export function Acceso({ children }: { children: React.ReactNode }) {
  const [estado, setEstado] = useState<"cargando" | "pedir" | "ok" | "sin_api">("cargando");
  const [clave, setClave] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const salud = await api.salud();
        if (!salud.pide_clave) return setEstado("ok");
        if (!claveGuardada()) return setEstado("pedir");
        await api.acceso();
        setEstado("ok");
      } catch (e) {
        if (e instanceof ErrorApi && e.estado === 401) {
          guardarClave("");
          setEstado("pedir");
        } else if (e instanceof ErrorApi && e.estado === 429) {
          // Frenado por intentos fallidos: la clave guardada no se borra, puede ser la buena.
          setError(e.message);
          setEstado("pedir");
        } else {
          setEstado("sin_api");
        }
      }
    })();
  }, []);

  async function entrar(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    guardarClave(clave);
    try {
      await api.acceso();
      setEstado("ok");
    } catch (e) {
      guardarClave("");
      if (e instanceof ErrorApi && e.estado === 401) setError("Clave incorrecta.");
      else if (e instanceof ErrorApi && e.estado === 429) setError(e.message);
      else setError("No se pudo conectar con la API. Probá de nuevo en un minuto.");
    }
  }

  if (estado === "ok") return <>{children}</>;
  if (estado === "cargando") return <p className="text-slate-500">Cargando…</p>;
  if (estado === "sin_api")
    return (
      <p className="rounded-lg bg-red-50 p-4 text-red-700">
        No se pudo conectar con la API. Revisá que esté corriendo y que NEXT_PUBLIC_API_URL apunte a ella.
      </p>
    );
  return (
    <form onSubmit={entrar} className="mx-auto mt-16 max-w-sm space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <LogoAparece alto={28} />
      <h1 className="text-xl font-bold">Entrar al panel</h1>
      <input
        type="password"
        autoFocus
        value={clave}
        onChange={(e) => setClave(e.target.value)}
        placeholder="Clave"
        className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-marca focus:outline-none"
      />
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      <button className="w-full rounded-lg bg-marca px-4 py-2 font-semibold text-white">Entrar</button>
    </form>
  );
}
