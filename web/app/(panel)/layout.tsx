import Link from "next/link";
import { Acceso } from "@/components/Acceso";

// Panel interno: lo usa Valentino para hacer diagnósticos. En producción pide la clave (ADMIN_CLAVE).
export default function PanelLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <header className="no-imprimir border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
          <Link href="/" className="text-xl font-extrabold tracking-tight text-marca">
            Aparecé
          </Link>
          <nav className="flex gap-4 text-sm text-slate-600">
            <Link href="/" className="hover:text-slate-900">
              Nuevo diagnóstico
            </Link>
            <Link href="/#historial" className="hover:text-slate-900">
              Historial
            </Link>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <Acceso>{children}</Acceso>
      </main>
      <footer className="no-imprimir mx-auto max-w-6xl px-4 pb-8 text-xs text-slate-400">
        Aparecé · Diagonal Labs. Las respuestas de la IA cambian con el tiempo: cada diagnóstico es una foto del día.
      </footer>
    </>
  );
}
