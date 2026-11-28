import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Aparecé · Diagnóstico de visibilidad en IA",
  description: "Medí si tu negocio aparece cuando le preguntan a la IA por tu rubro en tu zona.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="es-AR">
      <body className="min-h-screen font-sans antialiased">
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
        <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
        <footer className="no-imprimir mx-auto max-w-6xl px-4 pb-8 text-xs text-slate-400">
          Aparecé · Diagonal Labs. Las respuestas de la IA cambian con el tiempo: cada diagnóstico es una foto del día.
        </footer>
      </body>
    </html>
  );
}
