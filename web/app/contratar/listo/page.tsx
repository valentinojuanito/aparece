"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { linkWhatsApp } from "@/lib/api";
import { cobros, type EstadoSuscripcion } from "@/lib/cobros";
import { WHATSAPP_PORTADA } from "@/lib/portada";

// Vuelta de Mercado Pago (back_url). Pregunta a la API hasta que el pago entra: el alta es automática.
export default function Pagina() {
  return (
    <Suspense fallback={<p className="text-slate-500">Cargando…</p>}>
      <Listo />
    </Suspense>
  );
}

function Listo() {
  const id = useSearchParams().get("s") ?? "";
  const [estado, setEstado] = useState<EstadoSuscripcion | null>(null);
  const [vueltas, setVueltas] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return setError("Falta el código de tu suscripción en la dirección.");
    if (estado && estado.estado !== "pendiente") return;
    if (vueltas > 40) return; // unos 4 minutos
    const t = setTimeout(
      async () => {
        try {
          setEstado(await cobros.estado(id));
        } catch (e) {
          setError(e instanceof Error ? e.message : "No pudimos ver tu pago.");
        }
        setVueltas((v) => v + 1);
      },
      vueltas === 0 ? 0 : 6000,
    );
    return () => clearTimeout(t);
  }, [id, estado, vueltas]);

  const ayuda = linkWhatsApp(`Hola, acabo de pagar Aparecé (código ${id}) y quiero confirmar el alta.`, WHATSAPP_PORTADA);

  if (error) return <p className="rounded-xl bg-red-50 px-4 py-3 text-red-700">{error}</p>;
  if (!estado || estado.estado === "pendiente") {
    return (
      <section>
        <h1 className="titular text-[26px] font-semibold">Estamos confirmando tu pago…</h1>
        <p className="mt-3 text-slate-600">
          Suele tardar menos de un minuto. Si ya pagaste y no se actualiza, escribinos{" "}
          <a href={ayuda} className="font-semibold text-marca underline">
            por WhatsApp
          </a>
          .
        </p>
      </section>
    );
  }
  if (estado.estado === "cancelada") {
    return (
      <section>
        <h1 className="titular text-[26px] font-semibold">Esta suscripción está cancelada</h1>
        <p className="mt-3 text-slate-600">
          Si fue un error, escribinos{" "}
          <a href={ayuda} className="font-semibold text-marca underline">
            por WhatsApp
          </a>
          .
        </p>
      </section>
    );
  }
  return (
    <section>
      <h1 className="titular text-[28px] font-semibold">¡Listo, ya estás adentro!</h1>
      <p className="mt-3 text-[17px] leading-relaxed">
        {estado.negocio} quedó dado de alta en el plan {estado.plan} {estado.periodo}. En las próximas horas hábiles te
        escribimos por WhatsApp para arrancar.
      </p>
      {estado.metodo === "demo" && <p className="mt-2 font-semibold text-amber-700">Modo de prueba: no se cobró nada.</p>}
      {estado.factura && (
        <Link href={`/factura/?id=${estado.factura}`} className="mt-5 inline-flex rounded-xl bg-marca px-5 py-3 font-semibold text-white">
          Ver la factura
        </Link>
      )}
    </section>
  );
}
