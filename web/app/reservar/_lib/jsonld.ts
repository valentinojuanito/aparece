import type { ServiciosDelNegocio } from "./api";

// JSON-LD (schema.org) de la página de reservas de un negocio: solo con lo que el negocio cargó. Sin reseñas, sin
// puntajes y sin nada inventado. Para un negocio de demostración no se arma: sus datos son inventados.

const TIPOS: Record<string, string> = {
  odontologia: "Dentist",
  estetica: "BeautySalon",
  peluqueria: "HairSalon",
  kinesiologia: "Physiotherapy",
};

export function datosEstructurados(f: ServiciosDelNegocio, url: string): Record<string, unknown> | null {
  const n = f.negocio;
  if (n.demo) return null;
  const datos: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": TIPOS[n.rubro] ?? "LocalBusiness",
    name: n.nombre,
    url,
    address: {
      "@type": "PostalAddress",
      ...(n.direccion ? { streetAddress: n.direccion } : {}),
      addressLocality: n.zona,
      addressCountry: "AR",
    },
  };
  if (n.telefono) datos.telephone = n.telefono;
  if (f.servicios.length) {
    datos.makesOffer = f.servicios.map((s) => ({
      "@type": "Offer",
      itemOffered: {
        "@type": "Service",
        name: s.nombre,
        ...(s.descripcion ? { description: s.descripcion } : {}),
      },
      ...(s.precio !== null ? { price: s.precio, priceCurrency: "ARS" } : {}),
    }));
  }
  if (f.servicios.some((s) => s.se_puede_reservar)) {
    datos.potentialAction = {
      "@type": "ReserveAction",
      target: {
        "@type": "EntryPoint",
        urlTemplate: url,
        actionPlatform: ["https://schema.org/DesktopWebPlatform", "https://schema.org/MobileWebPlatform"],
      },
    };
  }
  return datos;
}

// Para meterlo en un <script>: «<» como <, así un nombre con «</script>» queda adentro del JSON.
export const jsonLd = (datos: unknown) => JSON.stringify(datos).replace(/</g, "\\u003c");
