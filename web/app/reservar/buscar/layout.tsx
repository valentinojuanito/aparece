import type { Metadata } from "next";

// El buscador entre negocios (/reservar/buscar/). Mientras viva en el puente, sin indexar, como el resto de /reservar.
export const metadata: Metadata = {
  title: "Buscá un turno · Aparecé",
  description: "Compará horarios y precios de varios negocios y reservá en el que elijas.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function BuscarLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
