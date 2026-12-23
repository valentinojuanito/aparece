import type { Metadata } from "next";
import { Mudanza } from "../../reservar/_lib/mudanza";

// El panel del puente de reservas (/admin/reservas/…). Está afuera de (panel): no pasa por el Acceso del panel de
// diagnósticos, que habla con otra API y guarda la clave en localStorage. Acá la clave va solo en sessionStorage.
export const metadata: Metadata = {
  title: "Alta de negocios · Aparecé",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function PanelDeReservasLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <Mudanza />
      {children}
    </>
  );
}
