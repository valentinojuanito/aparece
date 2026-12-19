"use client";

import { useEffect, useState, type ReactNode } from "react";

// El 404 del sitio estático es uno solo (out/404.html). Si la dirección es de un turno (/turnos/…), habla del turno y
// no del informe ni del diagnóstico: quien llega acá es alguien que reservó, no un posible cliente de Aparecé
// (arreglos del puente de reservas, 18/12/2026). No importa nada del módulo de reservas: si se saca, esto sigue andando.
export function SegunLaDireccion({ general }: { general: ReactNode }) {
  const [deUnTurno, setDeUnTurno] = useState(false);
  useEffect(() => setDeUnTurno(window.location.pathname.startsWith("/turnos/")), []);
  if (!deUnTurno) return <>{general}</>;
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
