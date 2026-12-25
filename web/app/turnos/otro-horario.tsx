"use client";

import { useEffect, useRef, useState } from "react";
import {
  agendaCaida,
  apiReservas,
  conDemora,
  conMayuscula,
  cuando,
  diaLargo,
  diaSiguiente,
  entreDias,
  ErrorApi,
  fechaDe,
  horarioRecienOcupado,
  horarioYaPaso,
  SinRespuesta,
  sumarDias,
  type HorarioLibre,
  type HorariosLibres,
} from "../reservar/_lib/api";
import { GrillaDeHorarios } from "../reservar/_lib/horarios";
import { AvisoLento, bajarA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Falla } from "../reservar/_lib/ui";

// Elegir otro horario para un turno que ya está dado: lo usan /turnos (la persona cambia su turno, con su código) y
// /turnos/cambiar (con el link que le mandó el negocio). Muestra los horarios libres del MISMO servicio, que son los de
// siempre (GET …/horarios, lo mismo que /reservar), hasta los días que deja la API, y antes de confirmar dice de qué
// horario a cuál. No conoce el código ni la llave: el cambio lo pide la página, en alConfirmar.

const RECIEN_OCUPADO = "Ese horario se acaba de ocupar: tu turno quedó como estaba. Elegí otro.";
const YA_PASO = "Ese horario ya pasó o está por empezar: tu turno quedó como estaba. Elegí otro.";
const SIN_RESPUESTA =
  "No sabemos si se cambió: tocá «Sí, cambiar el turno» de nuevo. Si ya se había cambiado, te mostramos el turno nuevo: " +
  "no se cambia dos veces.";
// Con estas respuestas no cambió nada y ese horario no va: se dice por qué y se traen los horarios de nuevo.
const PARA_ELEGIR_OTRO = [404, 409, 410, 422];
const menor = (a: string, b: string) => (a < b ? a : b);

export function OtroHorario({
  negocioId,
  servicioId,
  servicio,
  actual,
  senaPagada,
  diasAdelante,
  unaSolaVez,
  textoDeDejar,
  alConfirmar,
  alDejar,
}: {
  negocioId: string;
  servicioId: string;
  // El nombre del servicio, y el turno como está hoy.
  servicio: string;
  actual: { inicio: string; dia_semana: string; con: string };
  senaPagada: boolean;
  // A cuántos días de hoy, como mucho, puede quedar el turno nuevo (lo dice la API; el servidor lo vuelve a mirar).
  diasAdelante: number;
  // true si con este cambio la persona gasta el único que tiene.
  unaSolaVez: boolean;
  textoDeDejar: string;
  // Pide el cambio. Si sale bien, la página pasa a mostrar el turno nuevo; si no, tira el error de la API.
  alConfirmar: (horario: HorarioLibre) => Promise<void>;
  alDejar: () => void;
}) {
  const [tandas, setTandas] = useState<HorariosLibres[]>([]);
  const [cargando, setCargando] = useState(true);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);
  const [dia, setDia] = useState<string | null>(null);
  const [quien, setQuien] = useState("");
  const [elegido, setElegido] = useState<HorarioLibre | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [fallaCambio, setFallaCambio] = useState<string | null>(null);
  // Cada pedido de horarios lleva un número: una respuesta que llega tarde se descarta.
  const pedido = useRef(0);
  const caja = useRef<HTMLElement>(null);

  // Sin fechas, la primera semana desde hoy; después, de a una semana y nunca más allá del tope.
  async function cargar(desde?: string, hasta?: string) {
    const numero = ++pedido.current;
    const vigente = () => numero === pedido.current;
    setCargando(true);
    setFalla(null);
    try {
      const tanda = await conDemora(apiReservas.horarios(negocioId, servicioId, desde, hasta), (l) => vigente() && setLento(l));
      if (!vigente()) return;
      // Sin la agenda del negocio no se sabe si hay lugar: no es «no quedan horarios».
      const caida = agendaCaida(tanda.avisos);
      if (caida) return setFalla(caida);
      setTandas((previas) => (desde ? [...previas, tanda] : [tanda]));
      if (desde && tanda.horarios.length) setDia(fechaDe(tanda.horarios[0].inicio));
    } catch (e) {
      if (vigente()) {
        setFalla(e instanceof ErrorApi ? e.message : "No pudimos traer los horarios. Revisá la conexión y probá de nuevo.");
      }
    } finally {
      if (vigente()) setCargando(false);
    }
  }

  useEffect(() => {
    bajarA(caja.current);
    cargar();
    // Una sola vez, al abrir: el negocio y el servicio no cambian mientras esto está a la vista.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const primera = tandas[0];
  const ultima = tandas.at(-1);
  // El último día que se ofrece: lo que deja reservar el negocio y, como mucho, los días que deja el cambio.
  const tope = primera ? menor(primera.reservable_hasta, sumarDias(primera.hoy, diasAdelante)) : null;
  const horarios = tandas.flatMap((t) => t.horarios).filter((h) => !tope || fechaDe(h.inicio) <= tope);
  const puedeVerMas = !!ultima && !!tope && ultima.hasta < tope;

  function verMas() {
    if (!ultima || !tope) return;
    const desde = diaSiguiente(ultima.hasta);
    cargar(desde, menor(sumarDias(desde, 6), tope));
  }

  async function confirmar() {
    if (!elegido || enviando) return;
    setEnviando(true);
    setFallaCambio(null);
    try {
      await conDemora(alConfirmar(elegido), setLento);
    } catch (e) {
      if (e instanceof ErrorApi && PARA_ELEGIR_OTRO.includes(e.estado)) {
        setFallaCambio(
          horarioRecienOcupado(e.message) ? RECIEN_OCUPADO : horarioYaPaso(e.message) ? YA_PASO : e.message,
        );
        setElegido(null);
        setTandas([]);
        setDia(null);
        cargar();
      } else if (e instanceof SinRespuesta) {
        setFallaCambio(SIN_RESPUESTA);
      } else {
        setFallaCambio(e instanceof ErrorApi ? e.message : "No pudimos cambiar el turno. Revisá la conexión y probá de nuevo.");
      }
    } finally {
      setEnviando(false);
    }
  }

  return (
    <section ref={caja} aria-labelledby="otro-horario" className="r-aparecer scroll-mt-20">
      <h2 id="otro-horario" className="titular text-[22px] leading-tight font-bold">
        Elegí el horario nuevo
      </h2>
      <p className="mt-1 text-[15px] text-(--r-texto-2)">
        {servicio}. Hoy lo tenés el {cuando(actual)}.
      </p>
      <Falla texto={fallaCambio} />

      {elegido ? (
        <div role="group" aria-label="Confirmar el cambio" className="r-tarjeta r-aparecer mt-4 px-5 py-5">
          <p className="text-[16px] font-bold">¿Pasamos tu turno a este horario?</p>
          <dl className="mt-3 grid gap-3 text-[15px]">
            <div>
              <dt className="text-[13px] font-semibold tracking-wide text-(--r-texto-2) uppercase">De</dt>
              <dd className="mt-0.5 text-(--r-texto-2) line-through">
                {conMayuscula(cuando(actual))}, con {actual.con}
              </dd>
            </div>
            <div>
              <dt className="text-[13px] font-semibold tracking-wide text-(--r-texto-2) uppercase">
                <span aria-hidden="true">→ </span>A
              </dt>
              <dd className="mt-0.5 text-[17px] font-bold">
                {conMayuscula(cuando(elegido))}, con {elegido.recurso.nombre}
              </dd>
            </div>
          </dl>
          {senaPagada && (
            <p className="r-aviso mt-4 bg-(--r-marca-suave)">Tu seña pasa al turno nuevo: no hay que pagar de nuevo.</p>
          )}
          {unaSolaVez && (
            <p className="mt-3 text-[14px] leading-snug text-(--r-texto-2)">
              Es tu único cambio: después lo vas a poder cancelar, pero no cambiar otra vez.
            </p>
          )}
          <div className="mt-4 flex flex-col gap-3 sm:flex-row">
            <button type="button" disabled={enviando} onClick={() => void confirmar()} className={BOTON_PRINCIPAL}>
              {enviando ? "Cambiando…" : "Sí, cambiar el turno"}
            </button>
            <button type="button" disabled={enviando} onClick={() => setElegido(null)} className={BOTON_SECUNDARIO}>
              Elegir otro horario
            </button>
          </div>
          <AvisoLento lento={lento && enviando} />
        </div>
      ) : (
        <>
          <div className="r-tarjeta mt-4 px-4 py-4">
            <GrillaDeHorarios
              horarios={horarios}
              dia={dia}
              quien={quien}
              elegido={null}
              alElegirDia={setDia}
              alElegirQuien={setQuien}
              alElegirHorario={(h) => {
                setFallaCambio(null);
                setElegido(h);
                bajarA(caja.current);
              }}
            />
            {!cargando && ultima && tope && horarios.length === 0 && (
              <p className="text-[15px] text-(--r-texto-2)">
                No quedan horarios libres hasta el {diaLargo(menor(ultima.hasta, tope))}.
                {puedeVerMas ? " Probá con los días que siguen." : ""}
              </p>
            )}
            {!cargando && ultima && horarios.length > 0 && tandas.length > 1 && ultima.horarios.length === 0 && (
              <p role="status" className="mt-4 text-[15px] text-(--r-texto-2)">
                No hay horarios libres {entreDias(ultima.desde, ultima.hasta)}.
                {puedeVerMas ? " Probá con los días que siguen." : ""}
              </p>
            )}
            {cargando && (
              <div className={horarios.length ? "mt-4" : ""}>
                <p role="status" className="text-[15px] text-(--r-texto-2)">
                  Buscando horarios…
                </p>
                <AvisoLento lento={lento} />
              </div>
            )}
            <Falla texto={falla} accion={!ultima ? { texto: "Probar de nuevo", alTocar: () => void cargar() } : undefined} />
          </div>
          {!cargando && puedeVerMas && (
            <button type="button" className={`${BOTON_SECUNDARIO} mt-4 sm:w-full`} onClick={verMas}>
              Ver más días
            </button>
          )}
        </>
      )}

      {!enviando && (
        <button type="button" className="r-enlace mt-3" onClick={alDejar}>
          {textoDeDejar}
        </button>
      )}
    </section>
  );
}
