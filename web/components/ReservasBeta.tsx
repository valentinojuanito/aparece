// Sección «Reservas con IA (beta)» de la portada. Todavía no hay clientes: ni testimonios ni resultados, y «te pueden
// reservar», nunca «te llenan la agenda». Los precios salen de lib/portada.ts, como los de los planes.
import Image from "next/image";
import { precioPrimerMes } from "@/lib/informe";
import { OFERTA_PUBLICA } from "@/lib/portada";
import {
  BETA_GRATIS_HASTA,
  LINK_CONSULTORIO_DEMO,
  LINK_PEDIR_DEMO,
  LINK_PRIVACIDAD_RESERVAS,
  PASOS_RESERVAS,
} from "@/lib/reservas";

const BOTON = "inline-flex items-center justify-center rounded-full px-6 py-3.5 text-center text-[16px] font-semibold";

export function ReservasBeta() {
  return (
    <section aria-labelledby="reservas" className="bg-papel">
      <div className="mx-auto max-w-[1040px] px-4 py-14 sm:px-6 sm:py-16 lg:grid lg:grid-cols-[1fr_300px] lg:items-center lg:gap-16">
        <div>
          <h2 id="reservas" className="titular text-[28px] font-semibold leading-tight sm:text-[32px]">
            Reservas con IA (beta)
          </h2>
          <p className="mt-3 max-w-[52ch] text-[18px] leading-relaxed text-slate-600">
            Que te encuentren y también te puedan reservar: turnos con seña para consultorios y centros de estética.
          </p>
          <ol className="mt-8 space-y-6">
            {PASOS_RESERVAS.map((p, i) => (
              <li key={p.titulo} className="flex gap-4">
                <span aria-hidden className="titular w-5 shrink-0 text-[24px] font-semibold leading-tight text-marca">
                  {i + 1}
                </span>
                <div>
                  <p className="text-[18px] font-semibold leading-snug">{p.titulo}</p>
                  <p className="mt-1 max-w-[52ch] text-[16px] leading-relaxed text-slate-600">{p.detalle}</p>
                </div>
              </li>
            ))}
          </ol>
          <dl className="mt-8 max-w-[560px] divide-y divide-slate-200 border-y border-slate-200 text-[16px]">
            <div className="py-3 sm:flex sm:justify-between sm:gap-6">
              <dt className="font-semibold">Reservas (beta)</dt>
              <dd className="text-slate-600 sm:text-right">Gratis hasta el {BETA_GRATIS_HASTA}</dd>
            </div>
            <div className="py-3 sm:flex sm:justify-between sm:gap-6">
              <dt className="font-semibold">Aparecé Medición</dt>
              <dd className="text-slate-600 sm:text-right">
                {OFERTA_PUBLICA.precio_medicion} por mes
                <span className="block text-[15px]">
                  Primer mes {precioPrimerMes(OFERTA_PUBLICA.precio_medicion)} para los primeros 10 clientes
                </span>
              </dd>
            </div>
          </dl>
          {(LINK_CONSULTORIO_DEMO || LINK_PEDIR_DEMO) && (
            <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:flex-wrap">
              {LINK_CONSULTORIO_DEMO && (
                <a
                  href={LINK_CONSULTORIO_DEMO}
                  className={`${BOTON} bg-marca text-white shadow-[0_6px_18px_rgba(91,33,182,0.22)] hover:opacity-90`}
                >
                  Probalo con el consultorio de demostración
                </a>
              )}
              {LINK_PEDIR_DEMO && (
                <a
                  href={LINK_PEDIR_DEMO}
                  className={`${BOTON} border border-marca/30 bg-white text-marca hover:bg-marca-claro`}
                >
                  Pedí una demo de 10 minutos
                </a>
              )}
            </div>
          )}
          {LINK_PRIVACIDAD_RESERVAS && (
            <p className="mt-5 text-[15px] text-slate-600">
              <a href={LINK_PRIVACIDAD_RESERVAS} className="font-medium text-marca underline underline-offset-4">
                Política de privacidad de las reservas
              </a>
            </p>
          )}
        </div>
        <figure className="mx-auto mt-12 w-full max-w-[280px] lg:mt-0 lg:max-w-none">
          <Image
            src="/reservas-agenda.jpg"
            width={780}
            height={1688}
            alt="La agenda del Consultorio Demo en un celular: los turnos de hoy, con el servicio, el estado y de dónde llegó cada uno."
            className="w-full rounded-[28px] border-[6px] border-white shadow-[0_1px_2px_rgba(15,23,42,0.05),0_12px_32px_rgba(91,33,182,0.14)]"
          />
          <figcaption className="mt-3 text-center text-[13px] text-slate-500">
            La agenda de un consultorio de demostración, con datos inventados.
          </figcaption>
        </figure>
      </div>
    </section>
  );
}
