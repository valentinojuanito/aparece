"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { apiReservas, conDemora, ErrorApi, FORMA_ID } from "../_lib/api";
import { AvisoLento, BOTON_PRINCIPAL, Cargando, Falla, Mensaje } from "../_lib/ui";

// Salir de la lista de espera: se llega desde el link que se da al anotarse y desde cada aviso
// (/reservar/espera/?e=ID#k=LLAVE). La llave va después de «#», que no viaja en la dirección, y solo sirve para esto. No
// alcanza con abrir la página: hay que tocar el botón, porque los antivirus de correo abren los links solos.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando…" />}>
      <Baja />
    </Suspense>
  );
}

function llaveDelLink(): string {
  const m = /^#k=([A-Za-z0-9_-]{32})$/.exec(window.location.hash);
  return m ? m[1] : "";
}

function Baja() {
  const espera = useSearchParams().get("e") ?? "";
  const [llave, setLlave] = useState<string | null>(null);
  const [afuera, setAfuera] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);

  useEffect(() => setLlave(llaveDelLink()), []);

  async function salir() {
    setEnviando(true);
    setFalla(null);
    try {
      const r = await conDemora(apiReservas.salirDeLaEspera(espera, llave ?? ""), setLento);
      setAfuera(!r.en_la_lista);
    } catch (e) {
      setFalla(e instanceof ErrorApi ? e.message : "No sabemos si quedó hecho: tocá el botón de nuevo.");
    } finally {
      setEnviando(false);
    }
  }

  if (llave === null) return <Cargando texto="Cargando…" />;
  if (!llave || !FORMA_ID.test(espera)) {
    return (
      <Mensaje titulo="A este link le falta una parte" texto="Abrilo de nuevo desde el mail o desde donde te anotaste." />
    );
  }
  if (afuera) {
    return (
      <Mensaje
        titulo="Listo: saliste de la lista de espera"
        texto="No te llegan más avisos de esa lista. Si ya tenías un turno guardado en un aviso, sigue valiendo hasta la hora que dice ese mail."
      />
    );
  }
  return (
    <Mensaje
      titulo="¿Querés salir de la lista de espera?"
      texto="Si salís, no te avisamos más cuando se libere un turno. Tus otras reservas no cambian."
    >
      <Falla texto={falla} />
      <AvisoLento lento={lento} />
      <button type="button" className={`${BOTON_PRINCIPAL} mt-4`} disabled={enviando} onClick={() => void salir()}>
        {enviando ? "Saliendo…" : "Salir de la lista de espera"}
      </button>
    </Mensaje>
  );
}
