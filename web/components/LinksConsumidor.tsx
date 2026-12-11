import Link from "next/link";

// Botón de baja y botón de arrepentimiento: la Disposición 954/2025 pide que estén a la vista en la primera pantalla
// de quien vende servicios online. Van en el encabezado de la portada.
export function LinksConsumidor({ className }: { className?: string }) {
  return (
    <nav aria-label="Baja y arrepentimiento" className={`flex gap-3 text-[13px] ${className ?? ""}`}>
      <Link href="/baja/" className="underline underline-offset-2 hover:text-slate-900">
        Botón de baja
      </Link>
      <Link href="/baja/?tipo=arrepentimiento" className="underline underline-offset-2 hover:text-slate-900">
        Botón de arrepentimiento
      </Link>
    </nav>
  );
}
