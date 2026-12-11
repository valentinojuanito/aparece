import type { Metadata } from "next";
import Link from "next/link";
import { LogoAparece } from "@/components/Logo";

export const metadata: Metadata = {
  title: "Botón de baja · Aparecé",
  description: "Pedí la baja de tu plan de Aparecé o arrepentite de la compra, sin registrarte.",
};

export default function BajaLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[640px] items-center px-4 py-3">
          <Link href="/" aria-label="Aparecé, inicio">
            <LogoAparece alto={30} />
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-[640px] px-4 py-8">{children}</main>
    </>
  );
}
