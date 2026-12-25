"use client";

// Lo que comparten las dos partes de la portada que se mueven solas (el inicio y la agenda): saber si hay que quedarse
// quieto y un reloj que no corre de más.
import { useEffect, useRef, useSyncExternalStore, type RefObject } from "react";

/** La persona pidió menos movimiento en su sistema. */
export const QUIETO = "(prefers-reduced-motion: reduce)";

/** Si una consulta de medios se cumple. Responde cuando cambia con la página abierta; en el HTML estático, no. */
export function useConsulta(consulta: string): boolean {
  return useSyncExternalStore(
    (avisar) => {
      const medio = window.matchMedia(consulta);
      medio.addEventListener("change", avisar);
      return () => medio.removeEventListener("change", avisar);
    },
    () => window.matchMedia(consulta).matches,
    () => false,
  );
}

/** Un reloj que solo corre mientras `activo` es cierto, `ref` se ve (un 30% o más) y la pestaña está a la vista.
 * Cuando algo de eso deja de pasar, para; al desmontar, se limpia. */
export function useReloj(ref: RefObject<Element | null>, activo: boolean, cada: number, hacer: () => void) {
  const ultimo = useRef(hacer);
  useEffect(() => {
    ultimo.current = hacer;
  });

  useEffect(() => {
    const parte = ref.current;
    if (!activo || !parte || !("IntersectionObserver" in window)) return;
    let reloj = 0;
    let seVe = false;
    const ajustar = () => {
      const corre = seVe && !document.hidden;
      if (corre && !reloj) reloj = window.setInterval(() => ultimo.current(), cada);
      if (!corre && reloj) {
        window.clearInterval(reloj);
        reloj = 0;
      }
    };
    const ojo = new IntersectionObserver(
      (entradas) => {
        // Fuera de Chromium, «isIntersecting» es cierto con cualquier cruce: se mira también cuánto se ve.
        const ultima = entradas[entradas.length - 1];
        seVe = ultima.isIntersecting && ultima.intersectionRatio >= 0.3;
        ajustar();
      },
      { threshold: [0, 0.3] },
    );
    ojo.observe(parte);
    document.addEventListener("visibilitychange", ajustar);
    return () => {
      ojo.disconnect();
      document.removeEventListener("visibilitychange", ajustar);
      window.clearInterval(reloj);
    };
  }, [ref, activo, cada]);
}
