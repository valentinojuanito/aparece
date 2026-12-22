"use client";

import { useState } from "react";
import {
  apiReservas,
  conDemora,
  diaCorto,
  ErrorApi,
  pesos,
  type EsperaPublica,
  type HorariosLibres,
  type ServicioOfrecido,
} from "./_lib/api";
import { AvisoLento, AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "./_lib/ui";

// La lista de espera, cuando no hay horarios: «Avisame si se libera». No es una reserva. La persona deja su nombre y
// su email (es el único aviso que hay) y, si quiere, su teléfono; si en esos días se libera un turno, le llega un mail
// con el link para tomarlo. Solo se muestra si la API dice que el negocio tiene lista de espera.

// Los días sin horarios que la persona está mirando: desde la primera tanda vacía seguida hasta la última. Es lo que
// acepta la API (solo anota si en esos días no hay ningún horario libre). null si la última tanda trajo horarios.
export function diasSinHorarios(tandas: HorariosLibres[]): { desde: string; hasta: string } | null {
  const ultima = tandas.at(-1);
  if (!ultima || ultima.horarios.length) return null;
  let desde = ultima.desde;
  for (let i = tandas.length - 1; i >= 0 && tandas[i].horarios.length === 0; i--) desde = tandas[i].desde;
  const hasta = ultima.hasta < ultima.reservable_hasta ? ultima.hasta : ultima.reservable_hasta;
  return desde <= hasta ? { desde, hasta } : null;
}

// El link para salir de la lista lo arma la API con la web configurada. Se muestra como link solo si tiene esa forma.
const LINK_DE_BAJA = /^https?:\/\/[^\s"'<>]+\/reservar\/espera\/\?e=[A-Za-z0-9_-]{1,32}#k=[A-Za-z0-9_-]{32}$/;

export type DatosDeContacto = { nombre: string; telefono: string; email: string };

export function AvisameSiSeLibera({
  negocioId,
  demo,
  servicio,
  dias,
  datos,
  alCambiar,
}: {
  negocioId: string;
  demo: boolean;
  servicio: ServicioOfrecido;
  dias: { desde: string; hasta: string };
  // Lo escrito es lo mismo que en el paso de los datos: si después aparece un horario, no hay que escribirlo de nuevo.
  datos: DatosDeContacto;
  alCambiar: (datos: Partial<DatosDeContacto>) => void;
}) {
  const [abierto, setAbierto] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);
  const [anotada, setAnotada] = useState<EsperaPublica | null>(null);

  const rango = dias.desde === dias.hasta ? `el ${diaCorto(dias.desde)}` : `del ${diaCorto(dias.desde)} al ${diaCorto(dias.hasta)}`;

  async function anotar(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (enviando) return;
    setEnviando(true);
    setFalla(null);
    try {
      const telefono = datos.telefono.trim();
      const r = await conDemora(
        apiReservas.anotarEspera(negocioId, {
          servicio_id: servicio.servicio_id,
          desde: dias.desde,
          hasta: dias.hasta,
          nombre: datos.nombre.trim(),
          email: datos.email.trim(),
          ...(telefono ? { telefono } : {}),
        }),
        setLento,
      );
      setAnotada(r);
    } catch (err) {
      // Repetir el pedido no anota dos veces: la API devuelve la misma espera.
      setFalla(err instanceof ErrorApi ? err.message : "No sabemos si quedaste en la lista: tocá el botón de nuevo. No te anota dos veces.");
    } finally {
      setEnviando(false);
    }
  }

  if (anotada) {
    const link = anotada.link_baja && LINK_DE_BAJA.test(anotada.link_baja) ? anotada.link_baja : null;
    return (
      <div role="status" data-espera={anotada.estado} className="r-aviso r-aparecer mt-4 bg-(--r-marca-suave)">
        <p className="font-bold">{anotada.ya_estaba ? "Ya estabas en la lista de espera" : "Listo: quedaste en la lista de espera"}</p>
        <p className="mt-1">
          {servicio.nombre}, {rango}. No es una reserva: todavía no tenés turno.
        </p>
        <p className="mt-1">
          {anotada.avisa
            ? `Si se libera un turno, te avisamos a ${anotada.email} y te lo guardamos ${anotada.minutos_para_tomarlo} minutos: lo tomás desde el link del mail. Puede que no se libere ninguno.`
            : "Es una lista de espera de prueba, en un negocio de demostración: no te llega ningún mail."}
        </p>
        {link && (
          <p className="mt-2">
            <a className="r-enlace" href={link} rel="noreferrer">
              Salir de la lista de espera
            </a>
          </p>
        )}
      </div>
    );
  }

  if (!abierto) {
    return (
      <div className="mt-4">
        <button type="button" className={`${BOTON_SECUNDARIO} sm:w-full`} onClick={() => setAbierto(true)}>
          Avisame si se libera
        </button>
        <p className={AYUDA}>Te anotás en la lista de espera y te avisamos por mail si se libera un turno esos días.</p>
      </div>
    );
  }

  return (
    <form method="post" onSubmit={anotar} aria-labelledby="titulo-espera" className="r-tarjeta r-aparecer mt-4 grid gap-4 px-5 py-5">
      <div>
        <h3 id="titulo-espera" className="text-[17px] font-bold">
          Avisame si se libera
        </h3>
        <p className="mt-1 text-[15px] leading-snug text-(--r-texto-2)">
          Lista de espera de {servicio.nombre}, {rango}. Si se libera un turno te llega un mail y te lo guardamos unos
          minutos: lo tomás desde el link del mail
          {servicio.pide_sena && !demo ? `, pagando la seña de ${pesos(servicio.sena)} con Mercado Pago` : ""}. No es una
          reserva y puede que no se libere ninguno.
        </p>
      </div>
      <label className={ETIQUETA}>
        Nombre y apellido
        <input
          className={CAMPO}
          name="nombre"
          autoComplete="name"
          required
          maxLength={80}
          value={datos.nombre}
          onChange={(e) => alCambiar({ nombre: e.target.value })}
        />
      </label>
      <label className={ETIQUETA}>
        Email
        <input
          className={CAMPO}
          name="email"
          type="email"
          inputMode="email"
          autoComplete="email"
          required
          maxLength={120}
          value={datos.email}
          onChange={(e) => alCambiar({ email: e.target.value })}
        />
        <span className={AYUDA}>
          {demo
            ? "En el negocio de demostración la lista de espera es de prueba: los avisos le llegan solo al equipo de Aparecé."
            : "Hace falta: el aviso llega solo por mail."}
        </span>
      </label>
      <label className={ETIQUETA}>
        Teléfono (opcional)
        <input
          className={CAMPO}
          name="telefono"
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          maxLength={30}
          placeholder="221 555-1234"
          value={datos.telefono}
          onChange={(e) => alCambiar({ telefono: e.target.value })}
        />
      </label>
      <p className="text-[14px] leading-snug text-(--r-texto-2)">
        Tu nombre, tu email y, si lo dejás, tu teléfono se guardan para avisarte. Si tomás un turno, le llegan al negocio
        solo para ese turno. No escribas el motivo de la consulta ni datos de salud.
      </p>
      <div>
        <Falla texto={falla} />
        <AvisoLento lento={enviando && lento} />
        <button type="submit" disabled={enviando} className={`${BOTON_PRINCIPAL} mt-2 sm:w-full`}>
          {enviando ? "Anotando…" : "Anotarme en la lista de espera"}
        </button>
      </div>
    </form>
  );
}
