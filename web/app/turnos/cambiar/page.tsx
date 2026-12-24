"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  API_RESERVAS,
  codigoDelPedido,
  conDemora,
  cuando,
  diaLargo,
  ErrorApi,
  FORMA_ID,
  guardarEnLaPestana,
  guardarReserva,
  horaDe,
  nadaSiSeMuda,
  olvidarPedido,
  pesos,
  SinRespuesta,
  type HorarioLibre,
  type TurnoPorElLink,
  type TurnoCambiado,
  type TurnoParaCambiar,
} from "../../reservar/_lib/api";
import { IconoCheck, IconoInfo, IconoReloj } from "../../reservar/_lib/iconos";
import {
  AvisoLento,
  Avisos,
  BOTON_PELIGRO,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  Cargando,
  Falla,
  Marco,
  Mensaje,
} from "../../reservar/_lib/ui";
import { OtroHorario } from "../otro-horario";

// El link que el negocio le manda a una persona por WhatsApp cuando ÉL no va a poder atenderla:
// /turnos/cambiar/?n=NEGOCIO&r=RESERVA#t=LLAVE. Con ese link la persona pasa ese turno a otro horario del mismo
// servicio (con la seña que ya pagó, si pagó) o lo cancela. La API es api/app/reservas/reprogramar.py.
//
// - La llave sale solo de lo que va después de «#» (no viaja en la dirección ni queda en los registros), se manda solo
//   en el encabezado X-Cambio y solo a /api/reservas/negocios/{n}/cambios/{r}. No se guarda en ningún lado.
// - Abrir el link no cambia nada (los antivirus y las vistas previas los abren solos): solo se mira el turno. Cambiarlo
//   o cancelarlo pide un toque.
// - El código para ver y cancelar el turno nuevo lo arma esta página al azar, igual que /reservar al reservar: el
//   servidor nunca devuelve un código.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Buscando tu turno…" filas={1} />}>
      <Cambiar />
    </Suspense>
  );
}

// La llave del link: «#t=» y 43 letras, números, «-» o «_». Nada más del fragmento.
function llaveDelLink(): string {
  const m = /^#t=([A-Za-z0-9_-]{43})$/.exec(window.location.hash);
  return m ? m[1] : "";
}

// Lo único que pide esta página con la llave: el turno de ese link, su cambio y su cancelación.
const rutaDe = (negocio: string, reserva: string, que = "") =>
  `/negocios/${encodeURIComponent(negocio)}/cambios/${encodeURIComponent(reserva)}${que}`;

async function pedir<T>(ruta: string, llave: string, metodo: "GET" | "POST" = "GET", cuerpo?: unknown): Promise<T> {
  await nadaSiSeMuda();
  const encabezados: Record<string, string> = { "X-Cambio": llave };
  if (cuerpo !== undefined) encabezados["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(`${API_RESERVAS}/api/reservas${ruta}`, {
      method: metodo,
      headers: encabezados,
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
  } catch {
    // Sin conexión o una respuesta que no se puede leer: no se sabe si el pedido llegó.
    throw new SinRespuesta("Sin respuesta de la API");
  }
  if (!r.ok) {
    let mensaje = "No pudimos completar el pedido. Probá de nuevo en un minuto.";
    try {
      const datos = await r.json();
      if (typeof datos?.detail === "string") mensaje = datos.detail;
    } catch {
      // sin cuerpo legible: queda el mensaje general
    }
    throw new ErrorApi(r.status, mensaje);
  }
  return (await r.json()) as T;
}

type Hecho = { que: "cambiado"; nueva: TurnoCambiado; codigo: string } | { que: "cancelado" };

function Cambiar() {
  const parametros = useSearchParams();
  const negocioId = parametros.get("n") ?? "";
  const reservaId = parametros.get("r") ?? "";
  // undefined: todavía no se miró el link. "": no trae una llave.
  const [llave, setLlave] = useState<string | undefined>(undefined);
  const [turno, setTurno] = useState<TurnoParaCambiar | null>(null);
  const [vista, setVista] = useState<"ver" | "elegir" | "cancelar">("ver");
  const [hecho, setHecho] = useState<Hecho | null>(null);
  // Lo que contestó la API cuando la llave ya no vale (401): es la pantalla final.
  const [linkViejo, setLinkViejo] = useState<string | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [intento, setIntento] = useState(0);
  const [cancelando, setCancelando] = useState(false);
  const [fallaCancelar, setFallaCancelar] = useState<string | null>(null);

  // Con la página ya abierta, pegar otro link cambia solo lo que va después de «#» y no la recarga.
  useEffect(() => {
    const leer = () => setLlave(llaveDelLink());
    leer();
    window.addEventListener("hashchange", leer);
    return () => window.removeEventListener("hashchange", leer);
  }, []);

  const completo = FORMA_ID.test(negocioId) && FORMA_ID.test(reservaId) && !!llave;

  // Abrir el link solo mira el turno: no cambia ni cancela nada.
  useEffect(() => {
    if (!completo || !llave) return;
    let vivo = true;
    setTurno(null);
    setHecho(null);
    setLinkViejo(null);
    setFalla(null);
    setVista("ver");
    conDemora(pedir<TurnoParaCambiar>(rutaDe(negocioId, reservaId), llave), (l) => vivo && setLento(l))
      .then((t) => vivo && setTurno(t))
      .catch((e) => {
        if (!vivo) return;
        if (e instanceof ErrorApi && e.estado === 401) setLinkViejo(e.message);
        else setFalla(e instanceof ErrorApi ? e.message : "No pudimos abrir tu turno. Revisá la conexión y probá de nuevo.");
      });
    return () => {
      vivo = false;
    };
  }, [negocioId, reservaId, llave, completo, intento]);

  async function cambiar(horario: HorarioLibre) {
    if (!llave) return;
    // El código para ver y cancelar el turno nuevo: al azar, como al reservar, y el mismo si se reintenta este horario
    // (la API devuelve el mismo turno y no registra otro).
    const codigo = codigoDelPedido(horario.horario_id);
    try {
      const nueva = await pedir<TurnoCambiado>(rutaDe(negocioId, reservaId), llave, "POST", {
        horario_id: horario.horario_id,
        codigo,
      });
      olvidarPedido(horario.horario_id);
      if (nueva.codigo_vale) {
        guardarReserva(nueva, codigo);
        guardarEnLaPestana(nueva.reserva_id, codigo);
      }
      setHecho({ que: "cambiado", nueva, codigo });
      window.scrollTo(0, 0);
    } catch (e) {
      if (e instanceof ErrorApi && e.estado === 401) return setLinkViejo(e.message);
      if (e instanceof ErrorApi && (e.estado === 409 || e.estado === 404)) olvidarPedido(horario.horario_id);
      throw e;
    }
  }

  async function cancelar() {
    if (!llave || cancelando) return;
    setCancelando(true);
    setFallaCancelar(null);
    try {
      await conDemora(pedir<TurnoPorElLink>(rutaDe(negocioId, reservaId, "/cancelacion"), llave, "POST"), setLento);
      setHecho({ que: "cancelado" });
      window.scrollTo(0, 0);
    } catch (e) {
      if (e instanceof ErrorApi && e.estado === 401) setLinkViejo(e.message);
      else setFallaCancelar(e instanceof ErrorApi ? e.message : "No sabemos si se canceló: tocá «Sí, cancelar» de nuevo.");
    } finally {
      setCancelando(false);
    }
  }

  if (llave === undefined) return <Cargando texto="Buscando tu turno…" filas={1} />;
  if (!completo) {
    return (
      <Mensaje
        titulo="A este link le falta una parte"
        texto="Abrilo de nuevo desde el mensaje que te mandó el negocio, completo."
        tono="error"
      />
    );
  }
  if (linkViejo) return <Mensaje titulo="Este link no se puede usar" texto={linkViejo} tono="neutro" />;
  if (!turno) {
    return (
      <Cargando texto="Buscando tu turno…" filas={1} lento={lento} que="tu turno">
        <Falla texto={falla} accion={{ texto: "Probar de nuevo", alTocar: () => setIntento((i) => i + 1) }} />
      </Cargando>
    );
  }

  const eraEl = `${turno.dia_semana} ${diaLargo(turno.inicio)} a las ${horaDe(turno.inicio)}`;
  // La seña es del negocio y la devuelve él: Aparecé no mueve plata. Sin plazos: no los sabemos.
  const devolucion = turno.sena_pagada
    ? `${turno.negocio} te va a devolver la seña de ${pesos(turno.sena)}. La devuelve el negocio, desde su Mercado Pago.`
    : null;

  if (hecho?.que === "cancelado") {
    return (
      <Marco>
        <Avisos demo={turno.demo} avisos={[]} />
        <div role="status" className="r-tarjeta r-aparecer overflow-hidden border-t-[6px] border-t-(--r-neutro) px-5 py-5">
          <p className="r-estado r-estado-neutro">
            <IconoInfo className="size-4" />
            Cancelado
          </p>
          <h1 className="titular mt-3 text-[24px] leading-tight font-bold">Turno cancelado</h1>
          <p className="mt-2 text-[15px] leading-relaxed">
            Cancelamos tu turno de {turno.servicio} del {eraEl}.
          </p>
          {devolucion && <p className="r-aviso mt-4 bg-(--r-marca-suave)">{devolucion}</p>}
          <Link href={`/reservar/?n=${turno.negocio_id}`} className={`${BOTON_SECUNDARIO} mt-4`}>
            Reservar otro turno
          </Link>
        </div>
      </Marco>
    );
  }

  if (hecho?.que === "cambiado") {
    const { nueva, codigo } = hecho;
    const demo = nueva.negocio.demo;
    return (
      <Marco>
        <Avisos demo={demo} avisos={nueva.avisos} />
        <div
          role="status"
          className={`r-tarjeta r-aparecer overflow-hidden border-t-[6px] px-5 py-5 ${demo ? "border-t-(--r-marca)" : "border-t-(--r-ok)"}`}
        >
          {/* En el negocio de demostración no hay turno real: ni «Confirmado» ni el verde de la confirmación. */}
          <p className={`r-estado ${demo ? "r-estado-marca" : "r-estado-ok"}`}>
            {demo ? <IconoInfo className="size-4" /> : <IconoCheck className="size-4" />}
            {demo ? "De prueba" : "Confirmado"}
          </p>
          <h1 className="titular mt-3 text-[24px] leading-tight font-bold">Listo: tu turno pasó a otro horario</h1>
          <p className="mt-2 text-[16px] leading-relaxed font-medium">
            {nueva.servicio.nombre}: {cuando(nueva)}, con {nueva.recurso.nombre}.
          </p>
          {nueva.sena_pagada && (
            <p className="mt-2 text-[15px] leading-relaxed">
              Tu seña de {pesos(nueva.servicio.sena)} pasó al turno nuevo: no hay que pagar de nuevo.
            </p>
          )}
        </div>
        {nueva.codigo_vale ? (
          <section
            aria-label="Link del turno nuevo"
            className="r-tarjeta mt-4 border-(--r-marca-suave) bg-(--r-marca-suave) px-5 py-5"
          >
            <p className="text-[16px] font-bold">Para verlo o cancelarlo después</p>
            <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
              Entrá al turno nuevo y guardá su link. Quien lo tenga puede cancelarlo: no lo compartas.
            </p>
            {/* Un link común, no el de Next: /turnos lee el código de lo que va después de «#» al cargar la página. */}
            <a href={`/turnos/#r=${nueva.reserva_id}&c=${codigo}`} className={`${BOTON_PRINCIPAL} mt-3`}>
              Ver el turno nuevo
            </a>
          </section>
        ) : (
          <div className="r-tarjeta mt-4 px-5 py-5">
            <p className="text-[15px] leading-relaxed">
              Para ver el turno nuevo, usá este número de reserva y el teléfono con el que reservaste.
            </p>
            <p className="mt-2 text-[15px] break-all select-all">Reserva número {nueva.reserva_id}</p>
            <Link href={`/turnos/?r=${nueva.reserva_id}`} className={`${BOTON_SECUNDARIO} mt-3`}>
              Ver el turno con mi teléfono
            </Link>
          </div>
        )}
      </Marco>
    );
  }

  return (
    <Marco>
      <Avisos demo={turno.demo} avisos={[]} />
      <div className="r-tarjeta r-aparecer overflow-hidden border-t-[6px] border-t-(--r-sena) px-5 py-5">
        <p className="r-estado r-estado-sena">
          <IconoReloj className="size-4" />
          Hay que mover tu turno
        </p>
        <h1 className="titular mt-3 text-[22px] leading-tight font-bold">
          {turno.negocio} no va a poder atenderte en tu turno de {turno.servicio} del {eraEl}
        </h1>
        <p className="mt-2 text-[15px] leading-relaxed text-(--r-texto-2)">
          Era con {turno.profesional}. Podés pasarlo a otro horario
          {turno.sena_pagada ? `, con la seña de ${pesos(turno.sena)} que ya pagaste,` : ""} o cancelarlo.
        </p>
      </div>

      {vista === "ver" && (
        <div className="mt-4 grid gap-3">
          <button type="button" onClick={() => setVista("elegir")} className={`${BOTON_PRINCIPAL} sm:w-full`}>
            Elegir otro horario
          </button>
          <button
            type="button"
            onClick={() => setVista("cancelar")}
            className={`${BOTON_SECUNDARIO} border-(--r-error) text-(--r-error) hover:bg-(--r-error-fondo)! sm:w-full`}
          >
            Cancelar el turno
          </button>
        </div>
      )}

      {vista === "elegir" && (
        <div className="mt-6">
          <OtroHorario
            negocioId={turno.negocio_id}
            servicioId={turno.servicio_id}
            servicio={turno.servicio}
            actual={{ inicio: turno.inicio, dia_semana: turno.dia_semana, con: turno.profesional }}
            senaPagada={turno.sena_pagada}
            diasAdelante={turno.dias_adelante}
            unaSolaVez={false}
            textoDeDejar="Volver"
            alConfirmar={cambiar}
            alDejar={() => setVista("ver")}
          />
        </div>
      )}

      {vista === "cancelar" && (
        <div role="group" aria-label="Cancelar el turno" className="r-tarjeta r-aparecer mt-4 border-(--r-error) px-5 py-5">
          <p className="text-[16px] font-bold">¿Seguro que querés cancelar el turno?</p>
          <p className="mt-1 text-[15px] text-(--r-texto-2)">
            {turno.servicio}, {cuando(turno)}. El horario queda libre para otra persona.
          </p>
          {devolucion && <p className="r-aviso mt-3 bg-(--r-marca-suave)">{devolucion}</p>}
          <div className="mt-4 flex flex-col gap-3 sm:flex-row">
            <button type="button" disabled={cancelando} onClick={() => void cancelar()} className={BOTON_PELIGRO}>
              {cancelando ? "Cancelando…" : "Sí, cancelar"}
            </button>
            <button type="button" disabled={cancelando} onClick={() => setVista("ver")} className={BOTON_SECUNDARIO}>
              No, volver
            </button>
          </div>
          <AvisoLento lento={lento && cancelando} />
          <Falla texto={fallaCancelar} />
        </div>
      )}
    </Marco>
  );
}
