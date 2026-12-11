"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { cobros, type FacturaPublica } from "@/lib/cobros";

// Factura C para ver e imprimir (o guardar en PDF desde el navegador), con el código QR de ARCA.
export default function Pagina() {
  return (
    <Suspense fallback={<p className="text-slate-500">Cargando…</p>}>
      <Factura />
    </Suspense>
  );
}

const CONDICIONES: Record<string, string> = {
  consumidor_final: "Consumidor final",
  monotributo: "Responsable Monotributo",
  responsable_inscripto: "IVA Responsable Inscripto",
  exento: "IVA Exento",
};

function fechaAr(iso: string | null): string {
  if (!iso) return "";
  const [a, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${a}`;
}

function Factura() {
  const id = useSearchParams().get("id") ?? "";
  const [f, setF] = useState<FacturaPublica | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return setError("Falta el código de la factura en la dirección.");
    cobros
      .factura(id)
      .then(setF)
      .catch((e) => setError(e instanceof Error ? e.message : "No se pudo cargar la factura."));
  }, [id]);

  useEffect(() => {
    if (!f?.qr) return;
    import("qrcode").then((QR) => QR.toDataURL(f.qr!, { margin: 1, width: 180 })).then(setQr);
  }, [f]);

  if (error) return <p className="rounded-xl bg-red-50 px-4 py-3 text-red-700">{error}</p>;
  if (!f) return <p className="text-slate-500">Cargando…</p>;

  const numero = `${String(f.punto_venta).padStart(5, "0")}-${String(f.numero ?? 0).padStart(8, "0")}`;
  const simulada = f.estado === "simulada";

  return (
    <article className="rounded-2xl border border-slate-300 bg-white p-6 text-[15px] print:border-0 print:p-0">
      {simulada && (
        <p className="mb-4 rounded-xl bg-amber-50 px-4 py-2 font-semibold text-amber-800">
          Comprobante de prueba, simulado. No es una factura válida.
        </p>
      )}
      <header className="grid grid-cols-[1fr_auto_1fr] items-start gap-4 border-b border-slate-300 pb-4">
        <div>
          <p className="text-lg font-bold">{f.emisor.nombre || "Emisor"}</p>
          <p>{f.emisor.domicilio}</p>
          <p>{f.emisor.condicion}</p>
        </div>
        <div className="rounded-lg border-2 border-slate-900 px-4 py-1 text-center">
          <p className="text-3xl font-bold">{f.tipo}</p>
          <p className="text-[11px]">Cód. {f.tipo === "C" ? "011" : "019"}</p>
        </div>
        <div className="text-right">
          <p className="text-lg font-bold">Factura {f.tipo}</p>
          <p>N.º {numero}</p>
          <p>Fecha: {fechaAr(f.fecha)}</p>
          <p>CUIT: {f.emisor.cuit}</p>
          {f.emisor.inicio_actividades && <p>Inicio de actividades: {f.emisor.inicio_actividades}</p>}
        </div>
      </header>

      <section className="border-b border-slate-300 py-4">
        <p>
          <span className="text-slate-500">Cliente:</span> {f.receptor.nombre}
          {f.receptor.negocio && f.receptor.negocio !== f.receptor.nombre ? ` (${f.receptor.negocio})` : ""}
        </p>
        {f.receptor.documento && (
          <p>
            <span className="text-slate-500">Documento:</span> {f.receptor.documento}
          </p>
        )}
        <p>
          <span className="text-slate-500">Condición frente al IVA:</span>{" "}
          {CONDICIONES[f.receptor.condicion_iva] ?? f.receptor.condicion_iva}
        </p>
        <p>
          <span className="text-slate-500">Condición de venta:</span> Contado
        </p>
      </section>

      <section className="py-4">
        <div className="flex justify-between gap-4">
          <p>
            {f.concepto}
            <span className="block text-sm text-slate-500">
              Período: del {fechaAr(f.desde)} al {fechaAr(f.hasta)}
            </span>
          </p>
          <p className="font-semibold tabular-nums">{f.monto_texto}</p>
        </div>
        <p className="mt-4 flex justify-between border-t border-slate-300 pt-3 text-lg font-bold">
          <span>Total</span>
          <span className="tabular-nums">{f.monto_texto}</span>
        </p>
      </section>

      <footer className="flex items-end justify-between gap-4 border-t border-slate-300 pt-4">
        <div>
          {f.cae && !simulada && (
            <>
              <p>CAE: {f.cae}</p>
              <p>Vencimiento del CAE: {fechaAr(f.cae_vto)}</p>
            </>
          )}
          <p className="mt-2 text-xs text-slate-500">Comprobante autorizado por ARCA.</p>
        </div>
        {qr && !simulada && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={qr} alt="Código QR de ARCA" width={120} height={120} />
        )}
      </footer>

      <button onClick={() => window.print()} className="no-imprimir mt-6 rounded-xl bg-marca px-5 py-2.5 font-semibold text-white">
        Imprimir o guardar en PDF
      </button>
    </article>
  );
}
