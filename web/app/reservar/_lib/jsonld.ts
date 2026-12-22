// Los datos estructurados (JSON-LD de schema.org) de la página de un negocio los arma la API, con lo que el negocio
// cargó y nada más (api/app/reservas/pagina.py): llegan en «json_ld» de GET /negocios/{id}/pagina, y son null para un
// negocio de demostración o de prueba. Acá solo se escriben en la página.

// Para meterlo en un <script>: «<» como \u003c, así un nombre con «</script>» queda adentro del JSON.
export const jsonLd = (datos: unknown) => JSON.stringify(datos).replace(/</g, "\\u003c");

// Pone (o cambia) una etiqueta del <head> y devuelve cómo dejarla como estaba. La página se exporta estática y lee al
// negocio en el navegador: el título, la descripción y el link canónico de cada negocio se escriben así.
export function ponerEnElHead(selector: string, etiqueta: "meta" | "link", atributos: Record<string, string>): () => void {
  const previa = document.head.querySelector(selector);
  const elemento = previa ?? document.createElement(etiqueta);
  const antes = Object.keys(atributos).map((nombre) => [nombre, elemento.getAttribute(nombre)] as const);
  for (const [nombre, valor] of Object.entries(atributos)) elemento.setAttribute(nombre, valor);
  if (!previa) document.head.appendChild(elemento);
  return () => {
    if (!previa) return elemento.remove();
    for (const [nombre, valor] of antes) {
      if (valor === null) elemento.removeAttribute(nombre);
      else elemento.setAttribute(nombre, valor);
    }
  };
}
