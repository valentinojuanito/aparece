import type { Metadata } from "next";
import Link from "next/link";
import { Acceso } from "@/components/Acceso";
import { LogoAparece, LogoOblicua } from "@/components/Logo";

export const metadata: Metadata = {
  title: "Panel · Aparecé",
  robots: { index: false, follow: false },
};

// Panel interno, en /admin: lo usa Valentino para hacer diagnósticos. En producción pide la clave (ADMIN_CLAVE).
export default function PanelLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <header className="no-imprimir border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
          <Link href="/admin/" aria-label="Aparecé, panel">
            <LogoAparece alto={30} />
          </Link>
          <nav className="flex gap-4 whitespace-nowrap text-sm text-slate-600">
            <Link href="/admin/" className="hover:text-slate-900">
              Nuevo diagnóstico
            </Link>
            <Link href="/admin/#historial" className="hover:text-slate-900">
              Historial
            </Link>
            <Link href="/admin/cobros/" className="hover:text-slate-900">
              Cobros
            </Link>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <Acceso>{children}</Acceso>
      </main>
      <footer className="no-imprimir mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-2 px-4 pb-8 text-xs text-slate-400">
        <LogoOblicua alto={14} />
        <span>Las respuestas de la IA cambian con el tiempo: cada diagnóstico es una foto del día.</span>
      </footer>
    </>
  );
}
