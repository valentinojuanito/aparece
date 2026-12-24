import type { Metadata } from "next";

// «Cambios de los negocios» (/admin/reservas/turnera/): del equipo de Aparecé, con la clave del panel. Sin indexar.
export const metadata: Metadata = {
  title: "Cambios de los negocios · Aparecé",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function TurneraLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
