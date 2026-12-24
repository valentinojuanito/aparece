// Botón «Pedí tu diagnóstico» de la portada y del 404: el WhatsApp de Aparecé con el pedido ya escrito.
import { LinkWhatsApp } from "@/components/LinkWhatsApp";
import { MENSAJE_DIAGNOSTICO } from "@/lib/portada";

export function LinkDiagnostico({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <LinkWhatsApp mensaje={MENSAJE_DIAGNOSTICO} className={className}>
      {children}
    </LinkWhatsApp>
  );
}
