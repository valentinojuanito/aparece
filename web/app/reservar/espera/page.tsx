"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { apiReservas, conDemora, diaCorto, ErrorApi, type EsperaConfirmada, FORMA_ID } from "../_lib/api";
import { AvisoLento, BOTON_PRINCIPAL, Cargando, Falla, Mensaje } from "../_lib/ui";

// Los dos links de los mails de la lista de espera: confirmar que el email es de quien se anotó
// (/reservar/espera/?e=ID#c=CODIGO) y salir de la lista (/reservar/espera/?e=ID#k=LLAVE). Lo que va después de «#» no viaja
// en la dirección, y cada uno sirve solo para lo suyo. No alcanza con abrir la página: hay que tocar el botón, porque los
// antivirus de correo abren los links solos.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando…" />}>
      <Espera />
    </Suspense>
  );
}

type Link = { para: "confirmar" | "salir"; secreto: string } | null;

function delLink(): Link {
  const m = /^#([ck])=([A-Za-z0-9_-]{32})$/.exec(window.location.hash);
  return m ? { para: m[1] === "c" ? "confirmar" : "salir", secreto: m[2] } : null;
}

function Espera() {
  const espera = useSearchParams().get("e") ?? "";
  const [link, setLink] = useState<Link | undefined>(undefined);

  // Con la página ya abierta, pegar el otro link del mail cambia solo lo que va después de «#» y no la recarga.
  useEffect(() => {
    const leer = () => setLink(delLink());
    leer();
    window.addEventListener("hashchange", leer);
    return () => window.removeEventListener("hashchange", leer);
  }, []);

  if (link === undefined) return <Cargando texto="Cargando…" />;
  if (!link || !FORMA_ID.test(espera)) {
    return <Mensaje titulo="A este link le falta una parte" texto="Abrilo de nuevo desde el mail." />;
  }
  return link.para === "confirmar" ? (
    <Confirmar key={link.secreto} espera={espera} codigo={link.secreto} />
  ) : (
    <Salir key={link.secreto} espera={espera} llave={link.secreto} />
  );
}

function Confirmar({ espera, codigo }: { espera: string; codigo: string }) {
  const [hecha, setHecha] = useState<EsperaConfirmada | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);

  async function confirmar() {
    setEnviando(true);
    setFalla(null);
    try {
      setHecha(await conDemora(apiReservas.confirmarEspera(espera, codigo), setLento));
    } catch (e) {
      setFalla(e instanceof ErrorApi ? e.message : "No sabemos si quedó hecho: tocá el botón de nuevo.");
    } finally {
      setEnviando(false);
    }
  }

  if (hecha) {
    const dias =
      hecha.desde === hecha.hasta ? `el ${diaCorto(hecha.desde)}` : `del ${diaCorto(hecha.desde)} al ${diaCorto(hecha.hasta)}`;
    return hecha.en_la_lista ? (
      <Mensaje
        titulo="Listo: estás en la lista de espera"
        texto={`${hecha.negocio.nombre}: ${hecha.servicio}, ${dias}. No es una reserva: todavía no tenés turno. Si se libera uno y te toca, te llega un mail y te lo guardamos ${hecha.minutos_para_tomarlo} minutos. Para salir de la lista, usá el link que está al final del mail.${hecha.negocio.demo ? " Es una prueba con un negocio de demostración." : ""}`}
      />
    ) : (
      <Mensaje
        titulo="Ese lugar en la lista ya no está"
        texto="Saliste de la lista, ya tomaste un turno o pasaron los días que habías pedido. Si te hace falta, volvé a anotarte."
      />
    );
  }
  return (
    <Mensaje
      titulo="Confirmá tu lugar en la lista de espera"
      texto="Con un toque quedás en la lista. No es una reserva: si se libera un turno y te toca, te llega otro mail para tomarlo."
    >
      <Falla texto={falla} />
      <AvisoLento lento={lento} />
      <button type="button" className={`${BOTON_PRINCIPAL} mt-4`} disabled={enviando} onClick={() => void confirmar()}>
        {enviando ? "Confirmando…" : "Confirmar y quedar en la lista"}
      </button>
    </Mensaje>
  );
}

function Salir({ espera, llave }: { espera: string; llave: string }) {
  const [afuera, setAfuera] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);

  async function salir() {
    setEnviando(true);
    setFalla(null);
    try {
      const r = await conDemora(apiReservas.salirDeLaEspera(espera, llave), setLento);
      setAfuera(!r.en_la_lista);
    } catch (e) {
      setFalla(e instanceof ErrorApi ? e.message : "No sabemos si quedó hecho: tocá el botón de nuevo.");
    } finally {
      setEnviando(false);
    }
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
