import type { Metadata } from "next";
import Link from "next/link";
import { LogoAparece, LogoOblicua } from "@/components/Logo";

export const metadata: Metadata = {
  title: "Contratar · Aparecé",
  description: "Elegí tu plan de Aparecé y pagalo online.",
  robots: { index: false, follow: false },
};

export default function ContratarLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[760px] items-center px-4 py-3">
          <Link href="/" aria-label="Aparecé, inicio">
            <LogoAparece alto={30} />
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-[760px] px-4 py-8">{children}</main>
      <footer className="mx-auto flex max-w-[760px] items-center gap-3 px-4 pb-10 text-xs text-slate-400">
        <LogoOblicua alto={14} />
        <span>Mes a mes, sin mínimo. Te das de baja avisando antes del próximo cobro.</span>
      </footer>
    </>
  );
}
