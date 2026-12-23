"use client";

import { useId, useState } from "react";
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
// su email (es el único aviso que hay) y, si quiere, su teléfono; le llega un mail para confirmar y, ya confirmada, si en
// esos días se libera un turno le llega otro con el link para tomarlo. Solo se muestra si la API dice que el negocio tiene lista de espera.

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
  // Lo que hace falta del servicio: en /reservar es el servicio elegido; en /reservar/buscar, el que encontró la búsqueda.
  servicio: Pick<ServicioOfrecido, "servicio_id" | "nombre" | "pide_sena" | "sena">;
  dias: { desde: string; hasta: string };
  // Lo escrito es lo mismo que en el paso de los datos: si después aparece un horario, no hay que escribirlo de nuevo.
  datos: DatosDeContacto;
  alCambiar: (datos: Partial<DatosDeContacto>) => void;
}) {
  // En el buscador entre negocios puede haber más de uno en la misma página: cada uno con su título.
  const tituloId = useId();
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
      // Repetir el pedido no anota dos veces: la API responde lo mismo y reenvía el mail.
      setFalla(err instanceof ErrorApi ? err.message : "No sabemos si llegó tu pedido: tocá el botón de nuevo. No te anota dos veces.");
    } finally {
      setEnviando(false);
    }
  }

  if (anotada) {
    return (
      <div role="status" data-espera={anotada.estado} className="r-aviso r-aparecer mt-4 bg-(--r-marca-suave)">
        <p className="font-bold">
          {anotada.avisa ? "Te mandamos un mail para confirmar" : "Lista de espera de prueba: recibimos el pedido"}
        </p>
        <p className="mt-1">
          {servicio.nombre}, {rango}. No es una reserva: todavía no tenés turno.
        </p>
        <p className="mt-1">
          {anotada.avisa
            ? `Fue a ${anotada.email}: tocá el botón de ese mail (vale ${anotada.horas_para_confirmar} horas). Hasta que no confirmes, no estás en la lista. Si no lo ves, mirá en correo no deseado.`
            : "Es un negocio de demostración: no te llega ningún mail. En uno real, acá te llega un mail para confirmar."}
        </p>
        {anotada.avisa && (
          <p className="mt-1">
            Ya en la lista, si se libera un turno te llega otro mail y te lo guardamos {anotada.minutos_para_tomarlo} minutos.
            Puede que no se libere ninguno. Cada mail trae el link para salir de la lista. Si ya te habías anotado para esto
            mismo, el mail va a la dirección que dejaste esa vez.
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
        <p className={AYUDA}>
          Te anotás en la lista de espera, confirmás tu email y te avisamos por mail si se libera un turno esos días.
        </p>
      </div>
    );
  }

  return (
    <form method="post" onSubmit={anotar} aria-labelledby={tituloId} className="r-tarjeta r-aparecer mt-4 grid gap-4 px-5 py-5">
      <div>
        <h3 id={tituloId} className="text-[17px] font-bold">
          Avisame si se libera
        </h3>
        <p className="mt-1 text-[15px] leading-snug text-(--r-texto-2)">
          Lista de espera de {servicio.nombre}, {rango}. Te mandamos un mail para confirmar. Después, si se libera un turno te
          llega otro y te lo guardamos unos minutos: lo tomás desde el link del mail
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
            : "Hace falta: ahí te llega el mail para confirmar y el aviso si se libera un turno."}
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
