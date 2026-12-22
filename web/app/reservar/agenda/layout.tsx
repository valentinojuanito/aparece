import type { Metadata } from "next";

// Agenda del negocio (/reservar/agenda/?n=ID): los turnos de hoy y mañana, para el mostrador. Sin indexar: la de un
// negocio real se abre con el link privado del dueño o la clave; la del demo, sin nada. no-referrer: el link lleva la
// llave y no puede llegar a otro sitio.
export const metadata: Metadata = {
  title: "Agenda · Aparecé",
  description: "Los turnos de hoy y mañana.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function AgendaLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
