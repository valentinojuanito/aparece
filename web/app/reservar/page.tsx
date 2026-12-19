"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import {
  apiReservas,
  avisoDePaso,
  avisosParaPersonas,
  codigoDelPedido,
  conDemora,
  conMayuscula,
  cuando,
  diaCorto,
  diaSiguiente,
  duracion,
  ErrorApi,
  fechaDe,
  FORMA_ID,
  guardarEnLaPestana,
  guardarReserva,
  horaDe,
  limpiarGuardado,
  olvidarPedido,
  pesos,
  RUBROS,
  SinRespuesta,
  telefonoEnMemoria,
  type HorarioLibre,
  type HorariosLibres,
  type ServicioOfrecido,
  type ServiciosDelNegocio,
  viaDeLaDireccion,
} from "./_lib/api";
import { IconoCalendario, IconoPersona, IconoReloj, IconoSeguir, IconoVolver } from "./_lib/iconos";
import { datosEstructurados, jsonLd } from "./_lib/jsonld";
import {
  AvisoLento,
  Avisos,
  AYUDA,
  bajarA,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  Cabecera,
  CAMPO,
  Cargando,
  ETIQUETA,
  Esqueleto,
  Falla,
  Marco,
  Mensaje,
  TituloDePaso,
} from "./_lib/ui";

// Página pública de reservas de un negocio: /reservar/?n=ID. Se exporta estática y lee todo de la API desde el
// navegador. Solo ofrece lo que devuelve la API: servicios, días y horarios.
//
// Tres pasos, uno por pantalla: el servicio, el día y el horario, y los datos (con el resumen arriba y el botón fijo
// abajo). Lo escrito en el paso 3 vive arriba de todo: si el horario se ocupa y se elige otro, no se pierde.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando los turnos…" />}>
      <Reservar />
    </Suspense>
  );
}

type Paso = 1 | 2 | 3;

function Reservar() {
  const parametros = useSearchParams();
  const negocioId = parametros.get("n") ?? "";
  // De qué link llegó (QR, Instagram, WhatsApp…): solo para contar. Ver viaDeLaDireccion.
  const via = viaDeLaDireccion(parametros.get("via"));
  const router = useRouter();

  const [ficha, setFicha] = useState<ServiciosDelNegocio | null>(null);
  const [fallaFicha, setFallaFicha] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [intento, setIntento] = useState(0);

  const [paso, setPaso] = useState<Paso>(1);
  const [servicio, setServicio] = useState<ServicioOfrecido | null>(null);
  const [tandas, setTandas] = useState<HorariosLibres[]>([]);
  const [cargandoHorarios, setCargandoHorarios] = useState(false);
  const [fallaHorarios, setFallaHorarios] = useState<string | null>(null);

  const [dia, setDia] = useState<string | null>(null);
  const [quien, setQuien] = useState("");  // "" = con cualquiera
  const [horario, setHorario] = useState<HorarioLibre | null>(null);
  const [nombre, setNombre] = useState("");
  const [telefono, setTelefono] = useState("");
  const [email, setEmail] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [fallaReserva, setFallaReserva] = useState<string | null>(null);
  const [otroHorario, setOtroHorario] = useState(false);

  // Cada pedido de horarios lleva un número: una respuesta que llega tarde (de otro servicio, o de antes de volver a
  // empezar) se descarta, para que nunca queden horarios de un servicio bajo el nombre de otro.
  const pedidoHorarios = useRef(0);
  const arriba = useRef<HTMLDivElement>(null);

  useEffect(() => {
    limpiarGuardado();
    if (!FORMA_ID.test(negocioId)) {
      setFallaFicha("Al link le falta el negocio. Pedile al negocio que te lo mande de nuevo.");
      return;
    }
    let vivo = true;
    setFallaFicha(null);
    conDemora(apiReservas.servicios(negocioId, via), (l) => vivo && setLento(l))
      .then((f) => vivo && setFicha(f))
      .catch((e) => {
        if (!vivo) return;
        setFallaFicha(
          e instanceof ErrorApi && e.estado === 404
            ? "No encontramos este negocio. Revisá que el link esté completo."
            : e instanceof ErrorApi
              ? e.message
              : "No pudimos cargar los turnos. Revisá la conexión y probá de nuevo.",
        );
      });
    return () => {
      vivo = false;
    };
  }, [negocioId, via, intento]);

  // Al cambiar de paso, la página vuelve arriba (debajo del aviso de demo, si hay).
  useEffect(() => {
    if (paso > 1) bajarA(arriba.current);
  }, [paso]);

  async function cargarHorarios(s: ServicioOfrecido, desde?: string) {
    const numero = ++pedidoHorarios.current;
    const vigente = () => numero === pedidoHorarios.current;
    setCargandoHorarios(true);
    setFallaHorarios(null);
    try {
      const tanda = await conDemora(apiReservas.horarios(negocioId, s.servicio_id, desde), (l) => vigente() && setLento(l));
      if (!vigente()) return;
      setTandas((previas) => (desde ? [...previas, tanda] : [tanda]));
      if (desde && tanda.horarios.length) setDia(fechaDe(tanda.horarios[0].inicio));
    } catch (e) {
      if (vigente()) {
        setFallaHorarios(
          e instanceof ErrorApi ? e.message : "No pudimos traer los horarios. Revisá la conexión y probá de nuevo.",
        );
      }
    } finally {
      if (vigente()) setCargandoHorarios(false);
    }
  }

  function elegirServicio(s: ServicioOfrecido) {
    setServicio(s);
    setHorario(null);
    setTandas([]);
    setDia(null);
    setQuien("");
    setFallaReserva(null);
    setOtroHorario(false);
    setPaso(2);
    cargarHorarios(s);
  }

  function volverAServicios() {
    // Lo que estaba en camino para el servicio anterior ya no vale.
    pedidoHorarios.current += 1;
    setCargandoHorarios(false);
    setServicio(null);
    setHorario(null);
    setTandas([]);
    setPaso(1);
  }

  function elegirHorario(h: HorarioLibre) {
    setHorario(h);
    setFallaReserva(null);
    setOtroHorario(false);
    setPaso(3);
  }

  // Del paso 3 al 2 sin perder nada: ni los horarios que ya estaban ni lo escrito.
  function cambiarHorario() {
    setHorario(null);
    setFallaReserva(null);
    setOtroHorario(false);
    setPaso(2);
  }

  // El horario se ocupó (o ya no existe): se vuelven a pedir los horarios. Lo escrito queda.
  function volverAHorarios() {
    setHorario(null);
    setTandas([]);
    setQuien("");
    setOtroHorario(false);
    setFallaReserva(null);
    setPaso(2);
    if (servicio) cargarHorarios(servicio);
  }

  async function reservar(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!horario || enviando) return;
    setEnviando(true);
    setFallaReserva(null);
    setOtroHorario(false);
    // El mismo código si se reintenta este horario: la API devuelve la misma reserva (ya_existia) y no registra otro.
    const codigo = codigoDelPedido(horario.horario_id);
    try {
      const r = await conDemora(
        apiReservas.reservar({
          horario_id: horario.horario_id,
          nombre: nombre.trim(),
          telefono: telefono.trim(),
          email: email.trim() || null,
          codigo,
          via,
        }),
        setLento,
      );
      olvidarPedido(horario.horario_id);
      if (r.codigo_vale) {
        guardarReserva(r, codigo);
        guardarEnLaPestana(r.reserva_id, codigo);
      } else {
        // Ya estaba hecha desde otro navegador o pestaña, con otro código: este no sirve y no se guarda.
        telefonoEnMemoria.poner(r.reserva_id, telefono.trim());
        avisoDePaso.poner(
          r.reserva_id,
          "Esta reserva ya estaba hecha desde otro navegador o pestaña. La mostramos con tu teléfono; para cancelarla, " +
            "usá el link de esa vez o el del mail, si dejaste email.",
        );
      }
      router.push(`/turnos/?r=${r.reserva_id}`);
    } catch (err) {
      setEnviando(false);
      if (err instanceof SinRespuesta) {
        setFallaReserva(
          "No sabemos si se hizo la reserva: tocá «Reservar» de nuevo. Si ya se hizo, te mostramos la misma: no se duplica.",
        );
        return;
      }
      if (err instanceof ErrorApi) {
        setFallaReserva(err.message);
        if (err.estado === 409 || err.estado === 404) {
          olvidarPedido(horario.horario_id);
          setOtroHorario(true);
        }
        return;
      }
      setFallaReserva("No pudimos hacer la reserva. Revisá la conexión y probá de nuevo.");
    }
  }

  const url = typeof window === "undefined" ? "" : `${window.location.origin}/reservar/?n=${negocioId}`;
  const datosLd = useMemo(() => (ficha && url ? datosEstructurados(ficha, url) : null), [ficha, url]);

  if (fallaFicha) {
    return (
      <Mensaje titulo="No pudimos abrir la página" texto={fallaFicha} tono="error">
        {FORMA_ID.test(negocioId) && (
          <button type="button" className={`${BOTON_SECUNDARIO} mt-5`} onClick={() => setIntento((i) => i + 1)}>
            Probar de nuevo
          </button>
        )}
      </Mensaje>
    );
  }
  if (!ficha) return <Cargando texto="Cargando los turnos…" lento={lento} />;

  const n = ficha.negocio;
  const sena = servicio?.pide_sena ? servicio.sena : 0;
  // Lo simulado se dice: en el demo que no cobra no se paga nada (la API lo marca en sena_simulada).
  const simulada = n.demo && ficha.sena_simulada;
  const pagaAhora = sena > 0 && !simulada;

  let barra: React.ReactNode = null;
  if (paso === 3 && servicio && horario) {
    barra = (
      <>
        {/* El error y el aviso de demora van pegados al botón que se tocó: abajo del formulario quedarían fuera de la
            pantalla, detrás de esta barra. */}
        {fallaReserva && (
          <div className="mb-2 max-h-[40vh] overflow-y-auto [&>*]:mt-0">
            <Falla
              texto={fallaReserva}
              accion={otroHorario ? { texto: "Elegir otro horario", alTocar: volverAHorarios } : undefined}
            />
          </div>
        )}
        {enviando && lento && (
          <div className="mb-2 [&>*]:mt-0">
            <AvisoLento lento={lento} />
          </div>
        )}
        <p className="mb-2 text-center text-[14px] leading-snug text-(--r-texto-2)">
          {pagaAhora
            ? `Te llevamos a Mercado Pago para pagar ${pesos(sena)} en la cuenta del negocio.`
            : sena > 0
              ? "Seña simulada: no se paga nada."
              : "No se paga nada para reservar."}
        </p>
        <button type="submit" form="datos-del-turno" disabled={enviando} className={`${BOTON_PRINCIPAL} sm:w-full`}>
          {enviando ? "Reservando…" : pagaAhora ? `Reservar y pagar la seña de ${pesos(sena)}` : "Reservar el turno"}
        </button>
      </>
    );
  }

  return (
    <Marco barra={barra}>
      {datosLd && <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(datosLd) }} />}
      <Avisos demo={n.demo} avisos={ficha.avisos} />
      <div ref={arriba} className={n.demo ? "scroll-mt-28" : "scroll-mt-4"} />
      {paso === 1 ? (
        <Cabecera negocio={n} rubro={RUBROS[n.rubro]} />
      ) : (
        // En los pasos 2 y 3, el negocio sigue arriba, en una línea.
        <p className="mb-3 text-[15px] font-bold">
          {n.nombre}
          <span className="font-normal text-(--r-texto-2)"> · {n.zona}</span>
        </p>
      )}

      {paso === 1 && (
        <section aria-labelledby="paso-servicio" className="r-aparecer">
          <TituloDePaso id="paso-servicio" paso={1} de={3} titulo="Elegí el servicio" />
          {ficha.servicios.length === 0 && (
            <p className="r-tarjeta px-5 py-4 text-[15px] text-(--r-texto-2)">
              Este negocio todavía no cargó servicios para reservar.
            </p>
          )}
          <ul className="grid gap-3">
            {ficha.servicios.map((s) => (
              <li key={s.servicio_id}>
                <TarjetaDeServicio
                  servicio={s}
                  simulada={simulada}
                  telefono={n.telefono}
                  alElegir={() => elegirServicio(s)}
                />
              </li>
            ))}
          </ul>
        </section>
      )}

      {paso === 2 && servicio && (
        <PasoHorario
          servicio={servicio}
          tandas={tandas}
          cargando={cargandoHorarios}
          lento={lento}
          falla={fallaHorarios}
          avisosDeArriba={ficha.avisos}
          dia={dia}
          quien={quien}
          horario={horario}
          alVolver={volverAServicios}
          alElegirDia={setDia}
          alElegirQuien={setQuien}
          alElegirHorario={elegirHorario}
          alPedirMas={(desde) => cargarHorarios(servicio, desde)}
        />
      )}

      {paso === 3 && servicio && horario && (
        <section aria-labelledby="paso-datos" className="r-aparecer">
          <TituloDePaso id="paso-datos" paso={3} de={3} titulo="Tus datos" />
          <div className="r-tarjeta px-5 py-4">
            <p className="text-[14px] font-semibold text-(--r-texto-2)">Tu turno</p>
            <p className="mt-1 text-[18px] font-bold">{servicio.nombre}</p>
            <ul className="mt-2 grid gap-1.5 text-[15px]">
              <li className="flex items-center gap-2">
                <IconoCalendario className="size-5 text-(--r-marca)" />
                {conMayuscula(cuando(horario))}
              </li>
              <li className="flex items-center gap-2">
                <IconoPersona className="size-5 text-(--r-marca)" />
                con {horario.recurso.nombre}
              </li>
              <li className="flex items-center gap-2">
                <IconoReloj className="size-5 text-(--r-marca)" />
                {duracion(servicio.duracion_minutos)}
                {servicio.precio !== null && ` · ${pesos(servicio.precio)}`}
              </li>
            </ul>
            {sena > 0 && (
              <p className="r-estado r-estado-sena mt-3">
                Seña para reservar: {pesos(sena)}
                {simulada ? " (simulada: no se paga)" : ""}
              </p>
            )}
            <div>
              <button type="button" className="r-enlace mt-1" onClick={cambiarHorario}>
                <IconoVolver className="size-4" />
                Cambiar el horario
              </button>
            </div>
          </div>

          <form id="datos-del-turno" method="post" onSubmit={reservar} className="r-tarjeta mt-4 grid gap-4 px-5 py-5">
            <label className={ETIQUETA}>
              Nombre y apellido
              <input
                className={CAMPO}
                name="nombre"
                autoComplete="name"
                required
                maxLength={80}
                value={nombre}
                onChange={(e) => setNombre(e.target.value)}
              />
            </label>
            <label className={ETIQUETA}>
              Teléfono (con característica)
              <input
                className={CAMPO}
                name="telefono"
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                required
                maxLength={30}
                placeholder="221 555-1234"
                value={telefono}
                onChange={(e) => setTelefono(e.target.value)}
              />
            </label>
            <label className={ETIQUETA}>
              Email (opcional)
              <input
                className={CAMPO}
                name="email"
                type="email"
                inputMode="email"
                autoComplete="email"
                maxLength={120}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
              <span className={AYUDA}>
                {ficha.avisa_por_mail
                  ? "Si lo dejás, te llega la confirmación con un link para ver o cancelar el turno."
                  : n.demo
                    ? "En el negocio de demostración, los mails le llegan solo al equipo de Aparecé: guardá el link que te damos al reservar."
                    : "Le llega al negocio con tu reserva. Guardá el link que te damos al reservar: con él ves o cancelás el turno."}
              </span>
            </label>
            <p className="text-[14px] leading-snug text-(--r-texto-2)">
              Tu nombre, tu teléfono y, si lo dejás, tu email le llegan al negocio solo para este turno. No escribas el
              motivo de la consulta ni datos de salud.
            </p>
            {sena > 0 && (
              <p className="text-[15px] leading-snug">
                {simulada
                  ? `En este negocio de demostración la seña de ${pesos(sena)} es simulada: no se paga nada y no hay link de pago.`
                  : `Para confirmar el turno se paga una seña de ${pesos(sena)} con Mercado Pago, en la cuenta del negocio. Te guardamos el lugar unos minutos mientras pagás.`}
              </p>
            )}
          </form>
        </section>
      )}
    </Marco>
  );
}

function TarjetaDeServicio({
  servicio: s,
  simulada,
  telefono,
  alElegir,
}: {
  servicio: ServicioOfrecido;
  simulada: boolean;
  telefono: string | null;
  alElegir: () => void;
}) {
  return (
    <button
      type="button"
      onClick={alElegir}
      disabled={!s.se_puede_reservar}
      className="r-tarjeta flex w-full items-center gap-3 px-5 py-4 text-left transition-colors hover:border-(--r-marca) disabled:cursor-not-allowed disabled:bg-(--r-fondo) disabled:hover:border-(--r-borde)"
    >
      <span className="min-w-0 flex-1">
        <span className="block text-[17px] font-bold">{s.nombre}</span>
        <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px] text-(--r-texto-2)">
          <span className="inline-flex items-center gap-1">
            <IconoReloj className="size-4" />
            {duracion(s.duracion_minutos)}
          </span>
          {s.precio !== null && <span>{pesos(s.precio)}</span>}
        </span>
        <span className={`r-estado mt-2 ${s.pide_sena ? "r-estado-sena" : "r-estado-neutro"}`}>
          {s.pide_sena ? `Seña ${pesos(s.sena)}${simulada ? " (simulada)" : ""}` : "Sin seña"}
        </span>
        {s.descripcion && <span className="mt-2 block text-[15px] text-(--r-texto-2)">{s.descripcion}</span>}
        {!s.se_puede_reservar && (
          <span className="mt-2 block text-[14px] font-medium text-(--r-texto-2)">
            Este negocio todavía no toma reservas con seña por acá.
            {telefono ? ` Para este servicio, comunicate al ${telefono}.` : ""}
          </span>
        )}
      </span>
      {s.se_puede_reservar && <IconoSeguir className="size-5 text-(--r-marca)" />}
    </button>
  );
}

const FRANJAS = [
  ["Mañana", (h: number) => h < 13],
  ["Tarde", (h: number) => h >= 13 && h < 19],
  ["Noche", (h: number) => h >= 19],
] as const;

function PasoHorario(props: {
  servicio: ServicioOfrecido;
  tandas: HorariosLibres[];
  cargando: boolean;
  lento: boolean;
  falla: string | null;
  avisosDeArriba: string[];
  dia: string | null;
  quien: string;
  horario: HorarioLibre | null;
  alVolver: () => void;
  alElegirDia: (dia: string) => void;
  alElegirQuien: (quien: string) => void;
  alElegirHorario: (h: HorarioLibre) => void;
  alPedirMas: (desde?: string) => void;
}) {
  const { servicio, tandas, cargando, falla } = props;
  const horarios = tandas.flatMap((t) => t.horarios);
  const ultima = tandas.at(-1);
  const puedeVerMas = !!ultima && ultima.hasta < ultima.reservable_hasta;
  const recursos = Array.from(new Map(horarios.map((h) => [h.recurso.id, h.recurso.nombre])));
  // Si quien estaba elegido ya no tiene horarios (se recargaron), vuelve a «Cualquiera».
  const conQuien = recursos.some(([id]) => id === props.quien) ? props.quien : "";
  // Los avisos de la última tanda que son para la persona (el de «hay más horarios» es para agentes: acá está «Ver
  // más días»), sin repetir los de arriba.
  const avisos = avisosParaPersonas(ultima?.avisos ?? []).filter((a) => !props.avisosDeArriba.includes(a));
  const dias = agruparPorDia(horarios);
  const diaElegido = dias.find(([fecha]) => fecha === props.dia) ?? dias[0];
  const delDia = diaElegido?.[1] ?? [];
  // Con cualquiera: un botón por hora, con el primer profesional libre (la API los ordena). Si no, los de esa persona.
  const visibles = conQuien ? delDia.filter((h) => h.recurso.id === conQuien) : primeroPorHora(delDia);
  const nombreDeQuien = recursos.find(([id]) => id === conQuien)?.[1];

  return (
    <section aria-labelledby="paso-horario" className="r-aparecer">
      <button type="button" className="r-enlace -mt-2 mb-1" onClick={props.alVolver}>
        <IconoVolver className="size-4" />
        Cambiar el servicio
      </button>
      <TituloDePaso id="paso-horario" paso={2} de={3} titulo="Elegí el día y el horario" />
      <p className="-mt-2 mb-4 text-[15px] text-(--r-texto-2)">
        {servicio.nombre}, {duracion(servicio.duracion_minutos)}.
      </p>
      {avisos.map((a, i) => (
        <p key={i} className="r-aviso mb-3 bg-(--r-marca-suave)">
          {a}
        </p>
      ))}

      <div className="r-tarjeta px-4 py-4">
        {recursos.length > 1 && (
          <div className="mb-4">
            <p className="text-[14px] font-semibold text-(--r-texto-2)">Con quién</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {[["", "Cualquiera"], ...recursos].map(([id, nombre]) => (
                <button
                  key={id || "cualquiera"}
                  type="button"
                  aria-pressed={conQuien === id}
                  onClick={() => props.alElegirQuien(id)}
                  className="r-pildora"
                >
                  {nombre}
                </button>
              ))}
            </div>
          </div>
        )}

        {dias.length > 0 && (
          <div>
            <p className="text-[14px] font-semibold text-(--r-texto-2)">Día</p>
            <div className="-mx-4 mt-2 flex gap-2 overflow-x-auto px-4 pb-1">
              {dias.map(([fecha, del_dia]) => (
                <button
                  key={fecha}
                  type="button"
                  aria-pressed={diaElegido?.[0] === fecha}
                  onClick={() => props.alElegirDia(fecha)}
                  className="r-pildora min-h-16 min-w-[4.5rem] shrink-0 flex-col px-3"
                >
                  <span className="text-[14px] font-medium">{del_dia[0].dia_semana.slice(0, 3)}</span>
                  <span className="text-[17px] font-bold">{diaCorto(del_dia[0].inicio)}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {diaElegido && (
          <div className="mt-4">
            <h3 className="text-[16px] font-bold">
              {conMayuscula(delDia[0].dia_semana)} {diaCorto(delDia[0].inicio)}
            </h3>
            {visibles.length ? (
              FRANJAS.map(([franja, entra]) => {
                const de = visibles.filter((h) => entra(Number(horaDe(h.inicio).slice(0, 2))));
                if (!de.length) return null;
                return (
                  <div key={franja} className="mt-3">
                    <p className="text-[14px] font-semibold text-(--r-texto-2)">{franja}</p>
                    <div className="mt-2 grid grid-cols-4 gap-2 sm:grid-cols-6">
                      {de.map((h) => (
                        <button
                          key={h.horario_id}
                          type="button"
                          onClick={() => props.alElegirHorario(h)}
                          aria-pressed={props.horario?.horario_id === h.horario_id}
                          aria-label={`${horaDe(h.inicio)}, ${h.dia_semana} ${diaCorto(h.inicio)}${conQuien ? `, con ${h.recurso.nombre}` : ""}`}
                          className="r-pildora px-1"
                        >
                          {horaDe(h.inicio)}
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })
            ) : (
              <p className="mt-2 text-[15px] text-(--r-texto-2)">
                Con {nombreDeQuien} no quedan horarios libres este día. Probá otro día o elegí «Cualquiera».
              </p>
            )}
            {recursos.length > 1 && !conQuien && visibles.length > 0 && (
              <p className="mt-3 text-[14px] text-(--r-texto-2)">Con «Cualquiera» te toca quien esté libre a esa hora.</p>
            )}
          </div>
        )}

        {!cargando && ultima && horarios.length === 0 && (
          <p className="text-[15px] text-(--r-texto-2)">
            No quedan horarios libres hasta el {diaCorto(ultima.hasta)}.
            {puedeVerMas ? " Probá con los días que siguen." : ""}
          </p>
        )}
        {/* «Ver más días» trajo una semana sin horarios (vacaciones, o todo tomado): sin esto, la pantalla no cambiaba. */}
        {!cargando && ultima && horarios.length > 0 && tandas.length > 1 && ultima.horarios.length === 0 && (
          <p role="status" className="mt-4 text-[15px] text-(--r-texto-2)">
            No hay horarios libres del {diaCorto(ultima.desde)} al {diaCorto(ultima.hasta)}.
            {puedeVerMas ? " Probá con los días que siguen." : ""}
          </p>
        )}

        {cargando && (
          <div className={horarios.length ? "mt-4" : ""}>
            <p role="status" className="text-[15px] text-(--r-texto-2)">
              Buscando horarios…
            </p>
            {!horarios.length && (
              <>
                <div className="mt-3 flex gap-2" aria-hidden="true">
                  {[0, 1, 2, 3].map((i) => (
                    <Esqueleto key={i} className="h-16 w-[4.5rem]" />
                  ))}
                </div>
                <div className="mt-4 grid grid-cols-4 gap-2" aria-hidden="true">
                  {Array.from({ length: 8 }, (_, i) => (
                    <Esqueleto key={i} className="h-12" />
                  ))}
                </div>
              </>
            )}
            <AvisoLento lento={props.lento} />
          </div>
        )}
        <Falla
          texto={falla}
          accion={!ultima ? { texto: "Probar de nuevo", alTocar: () => props.alPedirMas() } : undefined}
        />
      </div>

      {!cargando && puedeVerMas && ultima && (
        <button
          type="button"
          className={`${BOTON_SECUNDARIO} mt-4 sm:w-full`}
          onClick={() => props.alPedirMas(diaSiguiente(ultima.hasta))}
        >
          Ver más días
        </button>
      )}
    </section>
  );
}

// El primer horario de cada hora, en el orden en que llegan.
function primeroPorHora(horarios: HorarioLibre[]): HorarioLibre[] {
  const vistos = new Set<string>();
  return horarios.filter((h) => !vistos.has(h.inicio) && vistos.add(h.inicio));
}

// Agrupa por día (la fecha de la hora argentina que manda la API), en el orden en que llegan.
function agruparPorDia(horarios: HorarioLibre[]): [string, HorarioLibre[]][] {
  const dias = new Map<string, HorarioLibre[]>();
  for (const h of horarios) {
    const dia = fechaDe(h.inicio);
    dias.set(dia, [...(dias.get(dia) ?? []), h]);
  }
  return Array.from(dias);
}
