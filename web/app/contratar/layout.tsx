import type { Metadata } from "next";
import Link from "next/link";
import { LogoAparece, LogoOblicua } from "@/components/Logo";

export const metadata: Metadata = {
  title: "Contratar · Aparecé",
  description: "Elegí tu plan de Aparecé y pagalo online.",
  robots: { index: false, follow: false },
};

// Mismo estilo que la portada: fondo claro, logo arriba y el contenido en una columna (dos en la compu).
export default function ContratarLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="min-h-screen bg-papel text-slate-900">
      <header className="mx-auto flex max-w-[1040px] items-center justify-between gap-4 px-4 pt-5 sm:px-6">
        <Link href="/" aria-label="Aparecé, inicio">
          <LogoAparece alto={30} />
        </Link>
        <Link href="/#planes" className="text-[15px] font-medium text-slate-600 hover:text-marca">
          Ver los planes
        </Link>
      </header>
      <main className="mx-auto max-w-[1040px] px-4 py-10 sm:px-6 sm:py-14">{children}</main>
      <footer className="mx-auto flex max-w-[1040px] flex-wrap items-center gap-x-3 gap-y-2 px-4 pb-10 text-[13px] text-slate-500 sm:px-6">
        <LogoOblicua alto={14} />
        <span>Aparecé es un producto de Oblicua Labs. Mes a mes, sin permanencia.</span>
        <Link href="/baja/" className="underline hover:text-marca">
          Botón de baja
        </Link>
      </footer>
    </div>
  );
}
