"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import {
  anotarQueFueAPagar,
  anotarLink,
  anotarVence,
  apiReservas,
  avisoDePaso,
  codigoAlTurnoNuevo,
  codigoDeLaPestana,
  conMayuscula,
  cuando,
  cuandoEs,
  duracion,
  ErrorApi,
  FORMA_ID,
  guardarEnLaPestana,
  horaDe,
  leerFragmento,
  limpiarGuardado,
  linkDelTurno,
  pesos,
  recienReservada,
  reservaGuardada,
  telefonoEnMemoria,
  type ReservaPublica,
} from "../reservar/_lib/api";
import { IconoCerrar, IconoCheck, IconoCopiar, IconoInfo, IconoReloj, IconoTelefono } from "../reservar/_lib/iconos";
import {
  Avisos,
  BOTON_PELIGRO,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  CAMPO,
  Cargando,
  ETIQUETA,
  Falla,
  Marco,
  Mensaje,
} from "../reservar/_lib/ui";
import { OtroHorario } from "./otro-horario";

// Pantalla de un turno: /turnos/#r=ID&c=CODIGO (link del mail o de la web) o /turnos/?r=ID (vuelta de Mercado Pago,
// con el código que guardó este navegador al reservar).
//
// NUNCA confirma nada por lo que diga la dirección: de los parámetros de búsqueda solo se lee «r», el número de
// reserva. Lo que agrega Mercado Pago a la vuelta se ignora y se borra de la barra. El estado sale siempre de la API,
// que solo confirma con el aviso de Mercado Pago verificado.
//
// Cambiar el horario: si la API dice hasta cuándo se puede (cambio_hasta), con el código se elige otro horario del mismo
// servicio. El turno nuevo es otra reserva (otro número) que se abre con el mismo código: la página pasa a mostrarla sin
// recargar. Una reserva que se pasó a otro horario (reemplazada_por) no se muestra como cancelada: lleva al turno nuevo.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Buscando tu turno…" filas={1} />}>
      <Turno />
    </Suspense>
  );
}

const MINUTO = 60 * 1000;
// Mientras se espera el pago: cada 6 s los primeros 2 minutos y cada 12 s después, de a un pedido por vez y solo con
// la pestaña a la vista. Hasta 5 minutos después de que vence el lugar (o de abrir la página): dos vueltas de la
// búsqueda periódica de pagos, con margen.
const RAPIDO_MS = 6000;
const LENTO_MS = 12000;
const SIN_LINK_MS = 30000;
const MARGEN_MS = 5 * MINUTO;
const ESPERA_429_MS = 20000;
// A cuántos días de hoy puede quedar un turno que se cambia (reprogramar.DIAS_ADELANTE; test_web_cambiar lo compara).
const DIAS_PARA_CAMBIAR = 30;

function Turno() {
  const r = useSearchParams().get("r");

  const [listo, setListo] = useState(false);
  const [reservaId, setReservaId] = useState<string | null>(null);
  const [codigo, setCodigo] = useState<string | null>(null);
  const [telefono, setTelefono] = useState<string | null>(null);
  const [avisoPaso, setAvisoPaso] = useState<string | null>(null);
  const [pagoPrincipal, setPagoPrincipal] = useState(false);

  const [reserva, setReserva] = useState<ReservaPublica | null>(null);
  const [siguiendo, setSiguiendo] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);
  // Lo que contestó la API cuando el código es de esta reserva pero el turno ya terminó: es la pantalla final.
  const [terminado, setTerminado] = useState<string | null>(null);

  // Si el servidor tarda más de 3 segundos en contestar la primera vez, se avisa.
  const [lento, setLento] = useState(false);
  const procesada = useRef<string | null>(null);
  const apertura = useRef(0);
  const venceConocido = useRef<number | null>(null);
  // Si hubo un link de pago. Sin saberlo (la reserva no se hizo en este navegador) se supone que sí: mejor esperar el
  // aviso de un pago que no existe que decir «venció» mientras llega uno de verdad.
  const huboLink = useRef(true);
  // Sube al cancelar: una consulta que salió antes y responde después (con la reserva todavía activa) se descarta.
  const generacion = useRef(0);

  // Número y código: del fragmento (#r=&c=), si no de esta pestaña, si no de lo que guardó este navegador al reservar.
  useEffect(() => {
    const fragmento = leerFragmento(window.location.hash);
    const id = fragmento?.reserva ?? (r && FORMA_ID.test(r) ? r : null);
    if (id && procesada.current === id) return;
    procesada.current = id;
    limpiarGuardado();
    apertura.current = Date.now();
    let cod: string | null = null;
    if (fragmento) {
      guardarEnLaPestana(fragmento.reserva, fragmento.codigo);
      cod = fragmento.codigo;
    }
    if (id) {
      // Saca de la barra el código y lo que haya agregado Mercado Pago. No suma una entrada al historial.
      window.history.replaceState(window.history.state, "", `/turnos/?r=${id}`);
      const guardada = reservaGuardada(id);
      cod = cod ?? codigoDeLaPestana(id) ?? guardada?.codigo ?? null;
      venceConocido.current = guardada?.vence ? Date.parse(guardada.vence) : null;
      huboLink.current = guardada?.conLink !== false;
      setTelefono(telefonoEnMemoria.leer(id));
      setAvisoPaso(avisoDePaso.tomar(id));
      setPagoPrincipal(recienReservada(id));
    }
    setReservaId(id);
    setCodigo(cod);
    setReserva(null);
    setFalla(null);
    setTerminado(null);
    setListo(true);
  }, [r]);

  // Consulta el estado, y lo sigue consultando mientras se espera el pago.
  useEffect(() => {
    if (!reservaId || !(codigo || telefono)) return;
    const id = reservaId;
    const dato = codigo ? { codigo } : { telefono: telefono as string };
    let vivo = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let enCurso = false;
    let pausada = false;
    let terminada = false;
    let fallas = 0;

    function cuantoEsperar(datos: ReservaPublica): number | null {
      const ahora = Date.now();
      const vence = venceConocido.current;
      const finVentana = Math.max(vence ?? 0, apertura.current) + MARGEN_MS;
      // Una reserva que venció hace rato no espera ningún pago: ya lo habría encontrado la búsqueda periódica.
      const vieja = vence !== null && apertura.current > vence + 30 * MINUTO;
      if (vieja || ahora >= finVentana || datos.sin_cobro) return null;
      if (datos.estado === "retenida") return datos.link_pago ? (ahora - apertura.current < 2 * MINUTO ? RAPIDO_MS : LENTO_MS) : SIN_LINK_MS;
      // Si nunca hubo link de pago (el demo), no hay aviso que esperar: «La reserva venció» enseguida.
      if (datos.estado === "vencida" && !datos.pago_sin_turno && huboLink.current) {
        return ahora - apertura.current < 2 * MINUTO ? RAPIDO_MS : LENTO_MS;
      }
      return null;
    }

    async function vuelta() {
      timer = undefined;
      if (!vivo || terminada) return;
      if (document.visibilityState === "hidden") {
        pausada = true;
        return;
      }
      enCurso = true;
      let espera: number | null = null;
      const deEsta = generacion.current;
      try {
        const datos = await apiReservas.ver(id, dato);
        // Si se canceló mientras tanto, la cancelación ya mostró el estado final: no se sigue consultando.
        if (!vivo || deEsta !== generacion.current) return;
        fallas = 0;
        if (datos.vence) {
          venceConocido.current = Date.parse(datos.vence);
          if (codigo) anotarVence(id, datos.vence);
        }
        if (datos.link_pago) {
          huboLink.current = true;
          if (codigo) anotarLink(id);
        }
        espera = cuantoEsperar(datos);
        setReserva(datos);
        setSiguiendo(espera !== null);
        setFalla(null);
      } catch (e) {
        if (!vivo || deEsta !== generacion.current) return;
        if (e instanceof ErrorApi && e.estado === 429) {
          espera = ESPERA_429_MS;
        } else if (e instanceof ErrorApi && e.estado === 410) {
          // El turno ya terminó y el código venció con él. No hay nada más que buscar: no se pasa al teléfono (para
          // un turno terminado tampoco sirve) ni se sigue consultando. El código no se toca.
          setReserva(null);
          setSiguiendo(false);
          setFalla(null);
          setTerminado(e.message);
        } else if (e instanceof ErrorApi && (e.estado === 404 || e.estado === 422)) {
          setReserva(null);
          setSiguiendo(false);
          if (codigo) {
            setFalla(
              "No encontramos una reserva con ese número y ese código. Revisá que el link esté completo, o buscala " +
                "con tu teléfono.",
            );
            setCodigo(null);
          } else {
            setFalla(e.estado === 422 ? e.message : "No encontramos una reserva con ese número y ese teléfono.");
            setTelefono(null);
          }
        } else {
          fallas += 1;
          espera = Math.min(5000 * 2 ** (fallas - 1), 60000);
          setFalla(
            e instanceof ErrorApi && e.estado !== 503
              ? e.message
              : "No pudimos consultar el turno. Probamos de nuevo en unos segundos…",
          );
        }
      } finally {
        enCurso = false;
      }
      if (!vivo) return;
      if (espera === null) terminada = true;
      else timer = setTimeout(vuelta, espera);
    }

    function alCambiarLaVista() {
      if (document.visibilityState !== "visible" || !vivo || terminada || enCurso) return;
      if (pausada || timer !== undefined) {
        // Al volver a la pestaña, consulta enseguida.
        pausada = false;
        clearTimeout(timer);
        vuelta();
      }
    }

    document.addEventListener("visibilitychange", alCambiarLaVista);
    vuelta();
    return () => {
      vivo = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", alCambiarLaVista);
    };
  }, [reservaId, codigo, telefono]);

  useEffect(() => {
    if (reserva || terminado || falla) return setLento(false);
    const t = window.setTimeout(() => setLento(true), 3000);
    return () => window.clearTimeout(t);
  }, [reserva, terminado, falla, reservaId]);

  // El turno pasó a otro horario: es otra reserva, que se abre con el mismo código (o el mismo teléfono). La página pasa
  // a mostrarla sin recargar: el código sigue solo en este navegador y en la barra queda nada más que el número nuevo.
  function pasarAlTurnoNuevo(id: string, datos: ReservaPublica | null) {
    if (!FORMA_ID.test(id)) return;
    if (codigo && datos && reservaId) codigoAlTurnoNuevo(reservaId, datos, codigo);
    else if (codigo) guardarEnLaPestana(id, codigo);
    procesada.current = id;
    window.history.replaceState(window.history.state, "", `/turnos/?r=${id}`);
    setAvisoPaso(datos ? "Listo: tu turno pasó a este horario." : null);
    setPagoPrincipal(false);
    setReservaId(id);
    setReserva(datos);
    setSiguiendo(false);
    setFalla(null);
    window.scrollTo(0, 0);
  }

  if (!listo) return <Cargando texto="Buscando tu turno…" filas={1} />;
  if (!reservaId) {
    return (
      <Mensaje
        titulo="Falta el número de reserva"
        texto="Abrí el link del mail o el que te mostramos al reservar, completo."
        tono="error"
      />
    );
  }
  if (terminado) return <Mensaje titulo="Este turno ya terminó" texto={terminado} tono="neutro" />;
  if (!reserva) {
    if (!codigo && !telefono) {
      return <ConTelefono reservaId={reservaId} avisoPaso={avisoPaso} falla={falla} alBuscar={(t) => setTelefono(t)} />;
    }
    return (
      <Cargando texto="Buscando tu turno…" filas={1} lento={lento} que="tu turno">
        <Falla texto={falla} />
      </Cargando>
    );
  }

  return (
    <PantallaDelTurno
      key={reserva.reserva_id}
      reserva={reserva}
      codigo={codigo}
      siguiendo={siguiendo}
      pagoPrincipal={pagoPrincipal}
      venceSabido={venceConocido.current !== null}
      avisoPaso={avisoPaso}
      falla={falla}
      alPagar={() => {
        anotarQueFueAPagar(reserva.reserva_id);
        setPagoPrincipal(false);
      }}
      alCancelar={(datos) => {
        generacion.current += 1;
        setReserva(datos);
        setSiguiendo(false);
      }}
      alCambiar={(nueva) => pasarAlTurnoNuevo(nueva.reserva_id, nueva)}
      alVerElNuevo={(id) => pasarAlTurnoNuevo(id, null)}
    />
  );
}

// Sin código: abrió la vuelta de Mercado Pago en otro navegador o en la app de Mercado Pago, o llegó por el recordatorio
// que le mandó el negocio. Con el teléfono se ve el turno (no se cancela). El teléfono queda solo en memoria.
function ConTelefono({
  reservaId,
  avisoPaso,
  falla,
  alBuscar,
}: {
  reservaId: string;
  avisoPaso: string | null;
  falla: string | null;
  alBuscar: (telefono: string) => void;
}) {
  const [valor, setValor] = useState("");
  return (
    <Marco>
      <div className="r-tarjeta px-5 py-6">
        <h1 className="titular text-[26px] leading-tight font-bold">Tu turno</h1>
        {/* Qué reserva se busca: con dos abiertas en el mismo navegador, para no confundirlas (arreglos del 18/12). */}
        <p className="mt-1 text-[14px] break-all text-(--r-texto-2)">Reserva número {reservaId}</p>
        <p className="mt-3 text-[16px] leading-relaxed">
          {avisoPaso ??
            "Para ver tu turno, poné el teléfono con el que reservaste. Te lo pedimos para que nadie más vea tus datos."}
        </p>
        <form
          method="post"
          className="mt-5 grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (valor.trim()) alBuscar(valor.trim());
          }}
        >
          <label className={ETIQUETA}>
            Teléfono con el que reservaste
            <input
              className={CAMPO}
              name="telefono"
              type="tel"
              inputMode="tel"
              autoComplete="tel"
              required
              maxLength={30}
              value={valor}
              onChange={(e) => setValor(e.target.value)}
            />
          </label>
          <Falla texto={falla} />
          <button type="submit" className={BOTON_PRINCIPAL}>
            Ver el turno
          </button>
        </form>
        <p className="mt-5 text-[14px] leading-snug text-(--r-texto-2)">
          Con el teléfono se ve el turno hasta que termina. Para cancelarlo, usá el link del mail o comunicate con el
          negocio.
        </p>
      </div>
    </Marco>
  );
}

// La API le dice a la persona (y al agente que la lee por ver_reserva) «Con el link que te dio la página web al
// reservar…». En esta pantalla, con el código, ese link es el de «Copiar el link», justo abajo: «Con este link…».
const DEL_AGENTE = "Con el link que te dio la página web al reservar";
// Lo que dice proximo_paso cuando el demo no cobra la seña (reservas.SENA_SIMULADA; test_web_pantallas lo compara).
const SENA_SIMULADA = "Falta pagar la seña, pero en este negocio de demostración no se cobra";
const paraEstaPantalla = (texto: string) => texto.replace(DEL_AGENTE, "Con este link");

function PantallaDelTurno({
  reserva: reservaDeLaApi,
  codigo,
  siguiendo,
  pagoPrincipal,
  venceSabido,
  avisoPaso,
  falla,
  alPagar,
  alCancelar,
  alCambiar,
  alVerElNuevo,
}: {
  reserva: ReservaPublica;
  codigo: string | null;
  siguiendo: boolean;
  pagoPrincipal: boolean;
  venceSabido: boolean;
  avisoPaso: string | null;
  falla: string | null;
  alPagar: () => void;
  alCancelar: (datos: ReservaPublica) => void;
  alCambiar: (nueva: ReservaPublica) => void;
  alVerElNuevo: (id: string) => void;
}) {
  const [cambiando, setCambiando] = useState(false);
  const [preguntando, setPreguntando] = useState(false);
  const [cancelando, setCancelando] = useState(false);
  const [fallaCancelar, setFallaCancelar] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);
  const [sinCopiar, setSinCopiar] = useState(false);

  const activa = reservaDeLaApi.estado === "retenida" || reservaDeLaApi.estado === "confirmada";
  // Solo si el link está acá abajo (con el código y el turno activo); con el teléfono queda lo que dice la API.
  const d =
    codigo && activa
      ? { ...reservaDeLaApi, proximo_paso: paraEstaPantalla(reservaDeLaApi.proximo_paso) }
      : reservaDeLaApi;
  const sena = d.servicio.sena;
  const estado = estadoDe(d, siguiendo, venceSabido);
  // Cambiar el horario: solo con el código y si la API dice hasta cuándo (null: ya lo cambió, pasó el plazo o no se puede).
  const cambioHasta = codigo && d.estado === "confirmada" ? (d.cambio_hasta ?? null) : null;

  async function cancelar() {
    if (!codigo || cancelando) return;
    setCancelando(true);
    setFallaCancelar(null);
    try {
      alCancelar(await apiReservas.cancelar(d.reserva_id, codigo));
      setPreguntando(false);
    } catch (e) {
      setFallaCancelar(
        e instanceof ErrorApi ? e.message : "No sabemos si se canceló: tocá «Sí, cancelar» de nuevo.",
      );
    } finally {
      setCancelando(false);
    }
  }

  function pagar() {
    if (!d.link_pago) return;
    alPagar();
    // En la misma pestaña: Mercado Pago vuelve a /turnos/?r=, y el «atrás» también cae acá.
    window.location.assign(d.link_pago);
  }

  async function copiar() {
    if (!codigo) return;
    try {
      await navigator.clipboard.writeText(linkDelTurno(d.reserva_id, codigo));
      setCopiado(true);
      setTimeout(() => setCopiado(false), 2500);
    } catch {
      // Algunos navegadores (los de adentro de Instagram o Facebook, por ejemplo) no dejan copiar: se muestra el link.
      setCopiado(false);
      setSinCopiar(true);
    }
  }

  return (
    <Marco>
      <Avisos demo={d.negocio.demo} avisos={d.avisos} />
      <p className="mb-3 text-[15px] font-bold">
        {d.negocio.nombre}
        <span className="font-normal text-(--r-texto-2)"> · {[d.negocio.direccion, d.negocio.zona].filter(Boolean).join(", ")}</span>
      </p>
      {/* El teléfono del negocio siempre a mano: para avisar, preguntar o cancelar sin el link. */}
      {d.negocio.telefono && (
        <a href={`tel:${d.negocio.telefono.replace(/[^\d+]/g, "")}`} className="r-enlace -mt-2 mb-2 text-[15px]">
          <IconoTelefono className="size-4" />
          {d.negocio.telefono}
        </a>
      )}

      {/* El estado: color, ícono y texto (nunca solo el color). Se anuncia al cambiar. */}
      <div role="status" aria-live="polite" className={`r-tarjeta r-aparecer overflow-hidden border-t-[6px] px-5 py-5 ${BORDE[estado.tono]}`}>
        <p className={`r-estado ${CHIP[estado.tono]}`}>
          {estado.tono === "ok" ? (
            <IconoCheck className="size-4" />
          ) : estado.tono === "error" ? (
            <IconoCerrar className="size-4" />
          ) : estado.tono === "marca" ? (
            <IconoInfo className="size-4" />
          ) : (
            <IconoReloj className="size-4" />
          )}
          {estado.etiqueta}
        </p>
        <Estado d={d} siguiendo={siguiendo} venceSabido={venceSabido} alVerElNuevo={alVerElNuevo} />
      </div>

      {/* Si después lo cancela, el «Listo: tu turno pasó…» ya no va: quedaba debajo de «Turno cancelado». */}
      {avisoPaso && d.estado !== "cancelada" && <p className="r-aviso mt-4 bg-(--r-marca-suave)">{avisoPaso}</p>}

      {d.estado === "retenida" && d.link_pago && (
        <div className="mt-4">
          {pagoPrincipal ? (
            <button type="button" onClick={pagar} className={`${BOTON_PRINCIPAL} sm:w-full`}>
              Pagar la seña de {pesos(sena)} con Mercado Pago
            </button>
          ) : (
            <div className="r-tarjeta px-5 py-4">
              <p className="text-[15px] leading-snug">
                Si ya pagaste, no lo pagues de nuevo: la confirmación puede tardar hasta 2 minutos.
              </p>
              <button type="button" onClick={pagar} className={`${BOTON_SECUNDARIO} mt-3`}>
                Todavía no pagué: ir a Mercado Pago
              </button>
            </div>
          )}
        </div>
      )}

      <Falla texto={falla} />

      <dl className="r-tarjeta mt-4 grid gap-x-6 gap-y-3 px-5 py-5 text-[15px] sm:grid-cols-2">
        <Dato nombre="Servicio" valor={`${d.servicio.nombre} (${duracion(d.servicio.duracion_minutos)})`} />
        <Dato nombre={d.reemplazada_por ? "Cuándo era" : "Cuándo"} valor={conMayuscula(cuando(d))} />
        <Dato nombre="Con" valor={d.recurso.nombre} />
        {d.cliente && <Dato nombre="A nombre de" valor={d.cliente.nombre} />}
        {d.servicio.precio !== null && <Dato nombre="Precio" valor={pesos(d.servicio.precio)} />}
        {sena > 0 && <Dato nombre="Seña" valor={`${pesos(sena)}${d.sena_pagada ? " (pagada)" : ""}`} />}
      </dl>
      {/* Hace falta solo si se pierde el link: plegado, no llena la pantalla de letras y números. */}
      <details className="r-tarjeta mt-4 px-5 py-1">
        <summary className="r-enlace cursor-pointer text-[15px]">Número de reserva, por si perdés el link</summary>
        <p className="pb-4 text-[15px] leading-snug break-all select-all">{d.reserva_id}</p>
      </details>

      {/* La política que la persona tuvo delante al reservar: vale esa, aunque el negocio después cambie la suya. */}
      {d.politica && (
        <section aria-labelledby="politica-aceptada" className="r-tarjeta mt-4 px-5 py-4 text-[15px]">
          <h2 id="politica-aceptada" className="text-[13px] font-semibold tracking-wide text-(--r-texto-2) uppercase">
            Política de cancelación con la que reservaste
          </h2>
          <p className="mt-1 leading-snug">{d.politica.texto}</p>
        </section>
      )}

      {codigo && activa && (
        <section aria-label="Link del turno" className="r-tarjeta mt-4 border-(--r-marca-suave) bg-(--r-marca-suave) px-5 py-5">
          <p className="text-[16px] font-bold">Guardá este link para ver o cancelar el turno</p>
          {/* De qué turno es el link: con dos reservas abiertas en el mismo navegador, para no confundirlas. */}
          <p className="mt-1 text-[15px] font-medium">
            {d.servicio.nombre}, {cuando(d)}
          </p>
          <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
            Quien lo tenga puede cancelarlo: no lo compartas. Sirve hasta que termina el turno.
          </p>
          <button type="button" onClick={copiar} className={`${BOTON_SECUNDARIO} mt-3`}>
            {copiado ? <IconoCheck className="size-5" /> : <IconoCopiar className="size-5" />}
            {copiado ? "Link copiado" : "Copiar el link"}
          </button>
          {sinCopiar && (
            <label className="mt-3 block text-[14px] text-(--r-texto-2)">
              No pudimos copiarlo: mantenelo apretado para copiarlo, o sacale una captura.
              <input
                readOnly
                className={`${CAMPO} text-[14px]`}
                value={linkDelTurno(d.reserva_id, codigo)}
                onFocus={(e) => e.currentTarget.select()}
              />
            </label>
          )}
        </section>
      )}

      {codigo && cambioHasta && !preguntando && (
        <div className="mt-6">
          {cambiando ? (
            <OtroHorario
              negocioId={d.negocio.id}
              servicioId={d.servicio.id}
              servicio={d.servicio.nombre}
              actual={{ inicio: d.inicio, dia_semana: d.dia_semana, con: d.recurso.nombre }}
              senaPagada={d.sena_pagada}
              diasAdelante={DIAS_PARA_CAMBIAR}
              unaSolaVez
              textoDeDejar="Dejar el turno como está"
              alConfirmar={async (h) => alCambiar(await apiReservas.cambiar(d.reserva_id, codigo, h.horario_id))}
              alDejar={() => setCambiando(false)}
            />
          ) : (
            <>
              <button type="button" onClick={() => setCambiando(true)} className={BOTON_SECUNDARIO}>
                Cambiar el horario
              </button>
              <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
                Lo podés cambiar una sola vez, hasta el {cuandoEs(cambioHasta)}.
              </p>
            </>
          )}
        </div>
      )}

      {codigo && activa && !cambiando && (
        <div className={cambioHasta ? "mt-4" : "mt-6"}>
          {!preguntando ? (
            // Cancelar es lo secundario: un botón con borde, nunca el que más se ve.
            <button
              type="button"
              onClick={() => setPreguntando(true)}
              className={`${BOTON_SECUNDARIO} border-(--r-error) text-(--r-error) hover:bg-(--r-error-fondo)!`}
            >
              Cancelar el turno
            </button>
          ) : (
            <div className="r-tarjeta r-aparecer border-(--r-error) px-5 py-5">
              <p className="text-[16px] font-bold">¿Seguro que querés cancelar el turno?</p>
              <p className="mt-1 text-[15px] text-(--r-texto-2)">
                {d.servicio.nombre}, {cuando(d)}. El horario queda libre para otra persona.
              </p>
              {d.sena_pagada && (
                <p className="mt-1 text-[14px] text-(--r-texto-2)">
                  La seña la cobró el negocio: lo que pasa con ella lo arreglás con el negocio.
                </p>
              )}
              <div className="mt-4 flex flex-col gap-3 sm:flex-row">
                <button type="button" disabled={cancelando} onClick={cancelar} className={BOTON_PELIGRO}>
                  {cancelando ? "Cancelando…" : "Sí, cancelar"}
                </button>
                <button type="button" onClick={() => setPreguntando(false)} className={BOTON_SECUNDARIO}>
                  No, dejarlo
                </button>
              </div>
              <Falla texto={fallaCancelar} />
            </div>
          )}
        </div>
      )}

      {!codigo && activa && (
        <p className="mt-6 text-[14px] leading-snug text-(--r-texto-2)">
          Para cancelar{d.cambio_hasta ? " o cambiar el horario" : ""}, usá el link del mail{d.negocio.telefono ? ` o comunicate al ${d.negocio.telefono}` : " o comunicate con el negocio"}.
        </p>
      )}
    </Marco>
  );
}

type Tono = "ok" | "sena" | "error" | "neutro" | "marca";
const CHIP: Record<Tono, string> = {
  ok: "r-estado-ok",
  sena: "r-estado-sena",
  error: "r-estado-error",
  neutro: "r-estado-neutro",
  marca: "r-estado-marca",
};
const BORDE: Record<Tono, string> = {
  ok: "border-t-(--r-ok)",
  sena: "border-t-(--r-sena)",
  error: "border-t-(--r-error)",
  neutro: "border-t-(--r-neutro)",
  marca: "border-t-(--r-marca)",
};

// Con la agenda del negocio en otro sistema, el turno se confirma recién cuando esa agenda contesta: la seña ya está paga
// (o no hay) y no falta nada de la persona. Una oferta sin seña no entra: ahí falta que la persona la tome.
const faltaLaAgenda = (d: ReservaPublica) =>
  d.estado === "retenida" && !d.falta_pagar_sena && !(d.oferta && d.servicio.sena === 0);

// La etiqueta de color del estado. Nunca dice «confirmado» si no lo está, y en el demo nunca hay un turno real.
function estadoDe(d: ReservaPublica, siguiendo: boolean, venceSabido: boolean): { tono: Tono; etiqueta: string } {
  if (d.pago_sin_turno || d.estado === "conflicto") return { tono: "sena", etiqueta: "El horario se ocupó" };
  if (faltaLaAgenda(d)) return { tono: "sena", etiqueta: "Falta confirmar" };
  switch (d.estado) {
    case "retenida":
      if (d.sin_cobro) return { tono: "sena", etiqueta: "Sin confirmar" };
      if (!d.link_pago && d.negocio.demo && d.proximo_paso.includes(SENA_SIMULADA)) return { tono: "marca", etiqueta: "De prueba" };
      return { tono: "sena", etiqueta: "Falta la seña" };
    case "confirmada":
      return d.negocio.demo ? { tono: "marca", etiqueta: "De prueba" } : { tono: "ok", etiqueta: "Confirmado" };
    case "vencida":
      return siguiendo && venceSabido ? { tono: "sena", etiqueta: "Esperando el pago" } : { tono: "neutro", etiqueta: "Vencida" };
    case "cancelada":
      // Pasó a otro horario: no es una cancelación.
      return d.reemplazada_por ? { tono: "marca", etiqueta: "Cambió de horario" } : { tono: "error", etiqueta: "Cancelado" };
    default:
      return { tono: "neutro", etiqueta: "Ya pasó" };
  }
}

function Estado({
  d,
  siguiendo,
  venceSabido,
  alVerElNuevo,
}: {
  d: ReservaPublica;
  siguiendo: boolean;
  venceSabido: boolean;
  alVerElNuevo: (id: string) => void;
}) {
  const titulo = "titular mt-3 text-[24px] leading-tight font-bold";
  const texto = "mt-2 text-[15px] leading-relaxed";
  if (d.estado === "conflicto") {
    return (
      <>
        <p className={titulo}>El horario se ocupó</p>
        <p className={texto}>{d.proximo_paso}</p>
      </>
    );
  }
  if (faltaLaAgenda(d)) {
    return (
      <>
        <p className={titulo}>Falta que conteste la agenda del negocio</p>
        <p className={texto}>{d.proximo_paso}</p>
        {siguiendo && <p className="mt-2 text-[14px] text-(--r-texto-2)">Esta página se actualiza sola.</p>}
      </>
    );
  }
  if (d.pago_sin_turno) {
    return (
      <>
        <p className={titulo}>El horario se ocupó</p>
        <p className={texto}>
          El pago llegó cuando el lugar ya no estaba guardado. El negocio ya está avisado y te va a contactar para
          devolverte la seña o darte otro horario.
        </p>
        <p className={`${texto} text-(--r-texto-2)`}>{d.proximo_paso}</p>
      </>
    );
  }
  switch (d.estado) {
    case "retenida":
      if (d.sin_cobro) {
        return (
          <>
            <p className={titulo}>Este turno ya no se puede confirmar</p>
            <p className={texto}>{d.proximo_paso}</p>
          </>
        );
      }
      if (!d.link_pago) {
        return (
          <>
            {/* En el demo que no cobra, la seña es simulada: no hay nada que pagar (arreglos del 18/12). Se reconoce por el
                texto de la API: un demo que cobra de verdad y tiene el link vencido también llega sin link_pago. */}
            <p className={titulo}>{d.negocio.demo && d.proximo_paso.includes(SENA_SIMULADA) ? "Seña simulada" : "Falta pagar la seña"}</p>
            <p className={texto}>{d.proximo_paso}</p>
          </>
        );
      }
      return (
        <>
          <p className={titulo}>Esperando el pago de la seña</p>
          <p className={texto}>
            Para confirmar el turno, pagá {pesos(d.servicio.sena)} con Mercado Pago, en la cuenta de {d.negocio.nombre}.
            {d.pago_hasta ? ` Te guardamos el lugar hasta las ${horaDe(d.pago_hasta)}.` : ""}
          </p>
          {siguiendo && <p className="mt-2 text-[14px] text-(--r-texto-2)">Esta página se actualiza sola.</p>}
        </>
      );
    case "confirmada":
      return (
        <>
          {/* En el negocio de demostración no hay turno real: ni «Turno confirmado» ni el verde de la confirmación. */}
          <p className={titulo}>{d.negocio.demo ? "Reserva de prueba registrada" : "Turno confirmado"}</p>
          <p className={`${texto} font-medium`}>
            {conMayuscula(cuando(d))}, con {d.recurso.nombre}.
            {d.sena_pagada ? ` La seña de ${pesos(d.servicio.sena)} está paga.` : ""}
          </p>
          {d.reemplaza_a && <p className={texto}>Este turno reemplaza al que tenías antes.</p>}
          <p className="mt-2 text-[14px] leading-relaxed text-(--r-texto-2)">
            {d.proximo_paso.replace(/^Turno confirmado(: la seña está paga)?\.\s*/, "")}
          </p>
        </>
      );
    case "vencida":
      // Si no sabemos cuándo venció (se abrió en otro navegador), puede ser de hace días: no se dice «esperando».
      if (siguiendo && venceSabido) {
        return (
          <>
            <p className={titulo}>Esperando el aviso de Mercado Pago</p>
            <p className={texto}>
              Si pagaste, Mercado Pago puede tardar unos minutos en avisarnos: no pagues de nuevo. Esta página se
              actualiza sola.
            </p>
          </>
        );
      }
      return (
        <>
          <p className={titulo}>La reserva venció</p>
          <p className={texto}>{d.proximo_paso}</p>
          {siguiendo && (
            <p className="mt-2 text-[14px] leading-relaxed text-(--r-texto-2)">
              Si pagaste hace un momento, no pagues de nuevo: si el pago llega y el horario sigue libre, el turno se
              confirma solo y esta página lo va a mostrar.
            </p>
          )}
          <Link href={`/reservar/?n=${d.negocio.id}`} className={`${BOTON_SECUNDARIO} mt-4`}>
            Elegir otro horario
          </Link>
        </>
      );
    case "cancelada":
      if (d.reemplazada_por) {
        const nuevo = d.reemplazada_por;
        return (
          <>
            <p className={titulo}>Este turno se pasó a otro horario</p>
            <p className={texto}>Ya no es el {cuando(d)}: ahora tenés otro horario. No es una cancelación.</p>
            <button type="button" onClick={() => alVerElNuevo(nuevo)} className={`${BOTON_PRINCIPAL} mt-4`}>
              Ver el turno nuevo
            </button>
          </>
        );
      }
      return (
        <>
          <p className={titulo}>Turno cancelado</p>
          <p className={texto}>{d.proximo_paso}</p>
          <Link href={`/reservar/?n=${d.negocio.id}`} className={`${BOTON_SECUNDARIO} mt-4`}>
            Reservar otro turno
          </Link>
        </>
      );
    default:
      return (
        <>
          <p className={titulo}>Este turno ya pasó</p>
          <p className={texto}>{d.proximo_paso}</p>
        </>
      );
  }
}

function Dato({ nombre, valor }: { nombre: string; valor: string }) {
  return (
    <div>
      <dt className="text-[13px] font-semibold tracking-wide text-(--r-texto-2) uppercase">{nombre}</dt>
      <dd className="mt-0.5 break-words">{valor}</dd>
    </div>
  );
}
