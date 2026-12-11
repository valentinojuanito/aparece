"use client";

import { useEffect, useRef, useState } from "react";

// Piezas de interfaz de los cobros (/contratar, /contratar/listo y /admin/cobros), con el estilo de la portada:
// Encode Sans, violeta de marca y tinta oscura. Pocas cajas, sin sombras de más: que se lea como algo hecho a mano.

export const BOTON_PRINCIPAL =
  "inline-flex min-h-12 items-center justify-center gap-2 rounded-full bg-marca px-6 py-3 text-center text-[16px] font-semibold text-white transition hover:bg-[#4c1d95] active:translate-y-px disabled:cursor-wait disabled:opacity-70 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca";
export const BOTON_SECUNDARIO =
  "inline-flex min-h-12 items-center justify-center gap-2 rounded-full border border-slate-300 bg-white px-6 py-3 text-center text-[16px] font-semibold text-slate-900 transition hover:border-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca";
export const BOTON_CHICO =
  "inline-flex min-h-11 items-center justify-center gap-1.5 rounded-full border border-slate-300 bg-white px-4 py-2 text-[14px] font-semibold text-slate-800 transition hover:border-slate-500 disabled:cursor-wait disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca";
export const BOTON_PELIGRO =
  "inline-flex min-h-11 items-center justify-center gap-1.5 rounded-full border border-red-200 bg-white px-4 py-2 text-[14px] font-semibold text-red-700 transition hover:border-red-400 hover:bg-red-50 disabled:cursor-wait disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca";
export const LINK = "font-semibold text-marca underline decoration-marca/30 underline-offset-4 hover:decoration-marca";

/** Botón para copiar un dato (CBU, IBAN, referencia, link). Dice «Copiado» un momento y lo anuncia. */
export function Copiar({ texto, etiqueta = "Copiar", que, className = "" }: { texto: string; etiqueta?: string; que?: string; className?: string }) {
  const [hecho, setHecho] = useState<"si" | "no" | null>(null);
  async function copiar() {
    try {
      await navigator.clipboard.writeText(texto);
      setHecho("si");
    } catch {
      setHecho("no");
    }
    setTimeout(() => setHecho(null), 1800);
  }
  return (
    <button
      type="button"
      onClick={copiar}
      aria-label={que ? `${etiqueta} ${que}` : etiqueta}
      className={`inline-flex min-h-9 shrink-0 items-center rounded-full border border-slate-300 bg-white px-3 text-[13px] font-semibold text-slate-700 transition hover:border-slate-500 ${className}`}
    >
      <span aria-live="polite">{hecho === "si" ? "Copiado" : hecho === "no" ? "Copialo a mano" : etiqueta}</span>
    </button>
  );
}

/** Nota corta firmada por Valentino: la parte de la página que habla una persona. */
export function NotaPersonal({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={`flex gap-3 ${className}`}>
      <span
        className="titular inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-900 text-[17px] font-semibold text-white"
        aria-hidden
      >
        V
      </span>
      <div className="min-w-0 text-[15px] leading-relaxed text-slate-700">
        {children}
        <p className="mt-1 text-[13px] text-slate-500">Valentino, de Aparecé</p>
      </div>
    </div>
  );
}

export function Girando({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

const ICONOS = {
  ok: "M5 12.5l4.5 4.5L19 7.5",
  error: "M12 7v6m0 3.5v.5",
  espera: "M12 7v5l3 2",
  info: "M12 11v6m0-9.5v.5",
} as const;

const TONOS = {
  ok: "bg-emerald-100 text-emerald-700",
  error: "bg-red-100 text-red-700",
  espera: "bg-amber-100 text-amber-700",
  info: "bg-marca-claro text-marca",
} as const;

/** Círculo con un ícono simple, para encabezar las pantallas de resultado. */
export function Icono({ tipo, grande = false }: { tipo: keyof typeof ICONOS; grande?: boolean }) {
  const tam = grande ? "h-16 w-16" : "h-10 w-10";
  return (
    <span className={`inline-flex shrink-0 items-center justify-center rounded-full ${TONOS[tipo]} ${tam}`} aria-hidden>
      <svg viewBox="0 0 24 24" className={grande ? "h-8 w-8" : "h-5 w-5"} fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
        {tipo === "espera" && <circle cx="12" cy="12" r="8" />}
        <path d={ICONOS[tipo]} />
      </svg>
    </span>
  );
}

/** Caja de aviso: error (rojo), atención (ámbar), ok (verde) o info (violeta). Los errores se anuncian y se ven. */
export function Aviso({
  tono = "error",
  titulo,
  children,
  acciones,
}: {
  tono?: "error" | "atencion" | "ok" | "info";
  titulo: string;
  children?: React.ReactNode;
  acciones?: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (tono === "error") ref.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [tono, titulo]);
  const estilo = {
    error: "border-red-200 bg-red-50 text-red-900",
    atencion: "border-amber-200 bg-amber-50 text-amber-900",
    ok: "border-emerald-200 bg-emerald-50 text-emerald-900",
    info: "border-marca/20 bg-marca-claro/60 text-slate-900",
  }[tono];
  return (
    <div ref={ref} role={tono === "error" ? "alert" : "status"} className={`rounded-2xl border px-4 py-3.5 ${estilo}`}>
      <p className="font-semibold">{titulo}</p>
      {children && <div className="mt-1 text-[15px] leading-relaxed">{children}</div>}
      {acciones && <div className="mt-3 flex flex-wrap gap-2">{acciones}</div>}
    </div>
  );
}

const CHIPS: Record<string, string> = {
  activa: "bg-emerald-100 text-emerald-800",
  activo: "bg-emerald-100 text-emerald-800",
  emitida: "bg-emerald-100 text-emerald-800",
  pendiente: "bg-amber-100 text-amber-800",
  pausada: "bg-orange-100 text-orange-800",
  simulada: "bg-sky-100 text-sky-800",
  prueba: "bg-sky-100 text-sky-800",
  error: "bg-red-100 text-red-800",
  cancelada: "bg-slate-200 text-slate-700",
  vencida: "bg-slate-100 text-slate-500",
  baja: "bg-slate-200 text-slate-700",
  arrepentimiento: "bg-red-100 text-red-800",
};

const NOMBRES_CHIP: Record<string, string> = {
  activa: "Activa",
  activo: "Activo",
  emitida: "Emitida",
  pendiente: "Pendiente",
  pausada: "Pausada",
  simulada: "Simulada",
  prueba: "Prueba",
  error: "Con error",
  cancelada: "Dada de baja",
  vencida: "Vencida (no pagó)",
  baja: "De baja",
  arrepentimiento: "Arrepentimiento",
};

/** Estado con color: verde va bien, ámbar espera, naranja pausada, rojo error, gris de baja. */
export function Chip({ estado, texto }: { estado: string; texto?: string }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[13px] font-semibold ${CHIPS[estado] ?? "bg-slate-100 text-slate-700"}`}>
      {texto ?? NOMBRES_CHIP[estado] ?? estado}
    </span>
  );
}

/** Diálogo de confirmación accesible (con <dialog>): Escape o «Cancelar» lo cierran. */
export function Confirmar({
  abierto,
  titulo,
  children,
  textoConfirmar,
  peligro = false,
  ocupado = false,
  alConfirmar,
  alCancelar,
}: {
  abierto: boolean;
  titulo: string;
  children: React.ReactNode;
  textoConfirmar: string;
  peligro?: boolean;
  ocupado?: boolean;
  alConfirmar: () => void;
  alCancelar: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (abierto && !d.open) d.showModal();
    if (!abierto && d.open) d.close();
  }, [abierto]);
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        if (!ocupado) alCancelar();
      }}
      className="m-auto w-[calc(100%-2rem)] max-w-md rounded-3xl p-0 shadow-2xl backdrop:bg-slate-900/50"
    >
      <div className="p-6">
        <h2 className="titular text-[22px] font-semibold leading-tight">{titulo}</h2>
        <div className="mt-3 text-[15px] leading-relaxed text-slate-700">{children}</div>
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button type="button" className={BOTON_CHICO} onClick={alCancelar} disabled={ocupado}>
            Cancelar
          </button>
          <button
            type="button"
            onClick={alConfirmar}
            disabled={ocupado}
            className={
              peligro
                ? "inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-red-600 px-5 py-2 text-[14px] font-semibold text-white hover:bg-red-700 disabled:cursor-wait disabled:opacity-70"
                : "inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-marca px-5 py-2 text-[14px] font-semibold text-white hover:opacity-90 disabled:cursor-wait disabled:opacity-70"
            }
          >
            {ocupado && <Girando className="h-4 w-4" />}
            {ocupado ? "Un momento…" : textoConfirmar}
          </button>
        </div>
      </div>
    </dialog>
  );
}
