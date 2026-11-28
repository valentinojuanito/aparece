import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Diagnóstico de visibilidad en IA · Aparecé",
  description: "Cómo aparece tu negocio cuando le preguntan a ChatGPT, Gemini y Claude por tu rubro en tu zona.",
  robots: { index: false, follow: false },
};

export default function InformeLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
