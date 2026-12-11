import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Factura · Aparecé",
  robots: { index: false, follow: false },
};

export default function FacturaLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <main className="mx-auto max-w-[760px] px-4 py-8">{children}</main>;
}
