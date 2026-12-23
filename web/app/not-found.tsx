import type { Metadata } from "next";
import Link from "next/link";
import { LinkDiagnostico } from "@/components/LinkDiagnostico";
import { LogoAparece, LogoOblicua } from "@/components/Logo";
import { SegunLaDireccion } from "./_no-encontrada";

// 404 del sitio estático (out/404.html). Lleva a la portada o al mismo WhatsApp de la portada. Si la dirección es de
// un turno (/turnos/…) o de reservas (/reservar/…), habla de eso (ver _no-encontrada.tsx).
export const metadata: Metadata = {
  title: "Esta página no existe · Aparecé",
  robots: { index: false, follow: true },
};

export default function NoEncontrada() {
  return (
    <div className="flex min-h-screen flex-col bg-papel text-slate-900">
      <header className="mx-auto w-full max-w-[1040px] px-4 pt-5 sm:px-6">
        <Link href="/" aria-label="Aparecé, inicio">
          <LogoAparece alto={30} />
        </Link>
      </header>
      <main className="mx-auto flex w-full max-w-[1040px] flex-1 flex-col justify-center px-4 py-16 sm:px-6">
        <SegunLaDireccion
          general={
            <>
              <h1 className="titular text-[31px] font-bold leading-tight sm:text-[44px]">Esta página no existe</h1>
              <p className="mt-4 max-w-[52ch] text-[18px] leading-relaxed text-slate-600">
                Puede que el link esté mal escrito o que la página ya no esté. Si buscabas tu informe, revisá el link
                que te llegó por WhatsApp.
              </p>
              <div className="mt-8 flex flex-col gap-3 sm:flex-row">
                <Link
                  href="/"
                  className="inline-flex items-center justify-center rounded-full bg-marca px-6 py-3.5 text-[16px] font-semibold text-white hover:opacity-90"
                >
                  Ir al inicio
                </Link>
                <LinkDiagnostico className="inline-flex items-center justify-center rounded-full border border-marca/30 bg-white px-6 py-3.5 text-[16px] font-semibold text-marca hover:bg-marca-claro">
                  Escribinos por WhatsApp
                </LinkDiagnostico>
              </div>
            </>
          }
        />
      </main>
      <footer className="mx-auto flex w-full max-w-[1040px] items-center gap-2 px-4 pb-10 text-[13px] text-slate-500 sm:px-6">
        <span>Aparecé es un producto de</span>
        <LogoOblicua alto={13} />
      </footer>
    </div>
  );
}
