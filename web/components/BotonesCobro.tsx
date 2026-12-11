import Link from "next/link";
import { linkWhatsApp } from "@/lib/api";
import { COBROS_ACTIVOS, MENSAJE_A_MEDIDA, type Periodo, type PlanId } from "@/lib/cobros";
import { mensajeDiagnostico, WHATSAPP_PORTADA } from "@/lib/portada";

// Botones para las tarjetas de planes de la portada. Con los cobros apagados (antes de enero), «Contratar»
// lleva al WhatsApp como hasta ahora; con NEXT_PUBLIC_COBROS_ACTIVOS=1, al checkout.

const CLASE = "inline-flex items-center justify-center rounded-xl px-4 py-2.5 text-[15px] font-semibold";

export function BotonContratar({ plan, periodo = "mensual", className }: { plan: PlanId; periodo?: Periodo; className?: string }) {
  const clase = `${CLASE} bg-white text-marca hover:bg-marca-claro ${className ?? ""}`;
  if (!COBROS_ACTIVOS) {
    return (
      <a href={linkWhatsApp(mensajeDiagnostico(), WHATSAPP_PORTADA)} target="_blank" rel="noreferrer" className={clase}>
        Quiero este plan
      </a>
    );
  }
  return (
    <Link href={`/contratar/?plan=${plan}&periodo=${periodo}`} className={clase}>
      Contratar
    </Link>
  );
}

export function BotonPlanAMedida({ className }: { className?: string }) {
  return (
    <a
      href={linkWhatsApp(MENSAJE_A_MEDIDA, WHATSAPP_PORTADA)}
      target="_blank"
      rel="noreferrer"
      className={`${CLASE} border border-current ${className ?? ""}`}
    >
      Consultar por WhatsApp
    </a>
  );
}
