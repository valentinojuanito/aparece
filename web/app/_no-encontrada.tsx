"use client";

import { useEffect, useState, type ReactNode } from "react";

// El 404 del sitio estático es uno solo (out/404.html). Si la dirección es de un turno (/turnos/…), habla del turno y
// no del informe ni del diagnóstico; si es de un link de reservas (/reservar/…), habla de ese link: quien llega acá es alguien que reservó o quiere reservar, no un posible cliente de Aparecé
// (arreglos del puente de reservas, 18/12/2026). No importa nada del módulo de reservas: si se saca, esto sigue andando.
export function SegunLaDireccion({ general }: { general: ReactNode }) {
  const [ruta, setRuta] = useState("");
  useEffect(() => setRuta(window.location.pathname), []);
  if (ruta.startsWith("/reservar/")) return <LinkDeReservas />;
  if (!ruta.startsWith("/turnos/")) return <>{general}</>;
  return (
    <>
      <p className="text-[15px] font-semibold text-marca">Reservas</p>
      <h1 className="titular mt-2 text-[31px] font-bold leading-tight sm:text-[44px]">No encontramos ese turno</h1>
      <p className="mt-4 max-w-[52ch] text-[18px] leading-relaxed text-slate-700">
        Puede que el link esté incompleto o mal copiado. Revisá el link
        que te llegó por mail o el que guardaste al reservar, y abrilo entero.
      </p>
      <ul className="mt-5 grid max-w-[52ch] gap-2 text-[16px] leading-snug text-slate-700">
        <li>· Si lo copiaste, fijate que no se haya cortado al final.</li>
        <li>· Si dejaste tu email al reservar, el link está en ese mail.</li>
        <li>· Si no lo tenés, comunicate con el negocio: ellos ven tu turno.</li>
      </ul>
    </>
  );
}

function LinkDeReservas() {
  return (
    <>
      <p className="text-[15px] font-semibold text-marca">Reservas</p>
      <h1 className="titular mt-2 text-[31px] font-bold leading-tight sm:text-[44px]">Este link de reservas no abre</h1>
      <p className="mt-4 max-w-[52ch] text-[18px] leading-relaxed text-slate-700">
        Puede que esté incompleto o mal copiado. Abrí de nuevo el link o el QR que te pasó el negocio, o buscá un turno
        por servicio y barrio.
      </p>
      <a
        href="/reservar/buscar/"
        className="mt-8 inline-flex items-center justify-center rounded-full bg-marca px-6 py-3.5 text-[16px] font-semibold text-white hover:opacity-90 sm:self-start"
      >
        Buscar un turno
      </a>
    </>
  );
}
