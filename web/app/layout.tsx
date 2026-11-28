import type { Metadata, Viewport } from "next";
import "@fontsource-variable/encode-sans/wdth.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "Aparecé · Diagnóstico de visibilidad en IA",
  description: "Medí si tu negocio aparece cuando le preguntan a la IA por tu rubro en tu zona.",
  // Ni el panel ni los informes de clientes tienen que aparecer en buscadores.
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#5b21b6" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="es-AR">
      <body className="min-h-screen font-sans antialiased">{children}</body>
    </html>
  );
}
