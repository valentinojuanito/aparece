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
import { datosEstructurados, jsonLd } from "./_lib/jsonld";
import { Avisos, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Cabecera, CAMPO, Falla, Marco, Mensaje } from "./_lib/ui";

// Página pública de reservas de un negocio: /reservar/?n=ID. Se exporta estática y lee todo de la API desde el
// navegador. Solo ofrece lo que devuelve la API: servicios, días y horarios.
export default function Pagina() {
  return (
    <Suspense fallback={<Mensaje texto="Cargando…" />}>
      <Reservar />
    </Suspense>
  );
}

const LENTO = "Puede tardar hasta un minuto la primera vez.";

function Reservar() {
  const parametros = useSearchParams();
  const negocioId = parametros.get("n") ?? "";
  // De qué link llegó (QR, Instagram, WhatsApp…): solo para contar. Ver viaDeLaDireccion.
  const via = viaDeLaDireccion(parametros.get("via"));
  const router = useRouter();

  const [ficha, setFicha] = useState<ServiciosDelNegocio | null>(null);
  const [fallaFicha, setFallaFicha] = useState<string | null>(null);
  const [lento, setLento] = useState(false);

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
  const pasoHorarios = useRef<HTMLElement>(null);
  const pasoDatos = useRef<HTMLElement>(null);

  useEffect(() => {
    limpiarGuardado();
    if (!FORMA_ID.test(negocioId)) {
      setFallaFicha("Al link le falta el negocio. Pedile al negocio que te lo mande de nuevo.");
      return;
    }
    let vivo = true;
    conDemora(apiReservas.servicios(negocioId, via), (l) => vivo && setLento(l))
      .then((f) => vivo && setFicha(f))
      .catch((e) => {
        if (!vivo) return;
        setFallaFicha(
          e instanceof ErrorApi && e.estado === 404
            ? "No encontramos este negocio. Revisá que el link esté completo."
            : e instanceof ErrorApi
              ? e.message
              : "No pudimos cargar los turnos. Probá de nuevo en un minuto.",
        );
      });
    return () => {
      vivo = false;
    };
  }, [negocioId, via]);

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
      if (vigente()) setFallaHorarios(e instanceof ErrorApi ? e.message : "No pudimos traer los horarios. Probá de nuevo.");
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
    cargarHorarios(s);
    setTimeout(() => pasoHorarios.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  }

  function elegirHorario(h: HorarioLibre) {
    setHorario(h);
    setFallaReserva(null);
    setOtroHorario(false);
    setTimeout(() => pasoDatos.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  }

  function volverAHorarios() {
    setHorario(null);
    setTandas([]);
    setQuien("");
    setOtroHorario(false);
    setFallaReserva(null);
    if (servicio) cargarHorarios(servicio);
    setTimeout(() => pasoHorarios.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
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
      const r = await apiReservas.reservar({
        horario_id: horario.horario_id,
        nombre: nombre.trim(),
        telefono: telefono.trim(),
        email: email.trim() || null,
        codigo,
        via,
      });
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
      setFallaReserva("No pudimos hacer la reserva. Probá de nuevo.");
    }
  }

  const url = typeof window === "undefined" ? "" : `${window.location.origin}/reservar/?n=${negocioId}`;
  const datosLd = useMemo(() => (ficha && url ? datosEstructurados(ficha, url) : null), [ficha, url]);

  if (fallaFicha) return <Mensaje titulo="No pudimos abrir la página" texto={fallaFicha} />;
  if (!ficha) return <Mensaje texto={lento ? `Cargando los turnos… ${LENTO}` : "Cargando los turnos…"} />;

  const n = ficha.negocio;
  const horarios = tandas.flatMap((t) => t.horarios);
  const ultima = tandas.at(-1);
  const puedeVerMas = !!ultima && ultima.hasta < ultima.reservable_hasta;
  const recursos = Array.from(new Map(horarios.map((h) => [h.recurso.id, h.recurso.nombre])));
  // Si quien estaba elegido ya no tiene horarios (se recargaron), vuelve a «Cualquiera».
  const conQuien = recursos.some(([id]) => id === quien) ? quien : "";
  // Los avisos de la última tanda que son para la persona (el de «hay más horarios» es para agentes: acá está «Ver
  // más días»), sin repetir los de arriba.
  const avisosHorarios = avisosParaPersonas(ultima?.avisos ?? []).filter((a) => !ficha.avisos.includes(a));
  const dias = agruparPorDia(horarios);
  const diaElegido = dias.find(([fecha]) => fecha === dia) ?? dias[0];
  const delDia = diaElegido?.[1] ?? [];
  // Con cualquiera: un botón por hora, con el primer profesional libre (la API los ordena). Si no, los de esa persona.
  const visibles = conQuien ? delDia.filter((h) => h.recurso.id === conQuien) : primeroPorHora(delDia);
  const sena = servicio?.pide_sena ? servicio.sena : 0;
  // Lo simulado se dice: en el demo que no cobra no se paga nada (la API lo marca en sena_simulada).
  const simulada = n.demo && ficha.sena_simulada;
  // Con el aviso de demo fijo arriba, el paso al que baja la página queda debajo del aviso, no tapado.
  const margen = n.demo ? "scroll-mt-28" : "scroll-mt-4";

  return (
    <Marco>
      {datosLd && <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(datosLd) }} />}
      <Avisos demo={n.demo} avisos={ficha.avisos} />
      <Cabecera negocio={n} rubro={RUBROS[n.rubro]} />

      <section aria-labelledby="paso-servicio">
        <h2 id="paso-servicio" className="titular text-xl font-semibold">
          1. Elegí el servicio
        </h2>
        {ficha.servicios.length === 0 && (
          <p className="mt-3 text-[15px] text-slate-600">Este negocio todavía no cargó servicios para reservar.</p>
        )}
        <ul className="mt-4 grid gap-3">
          {ficha.servicios.map((s) => {
            const elegido = servicio?.servicio_id === s.servicio_id;
            return (
              <li key={s.servicio_id}>
                <button
                  type="button"
                  onClick={() => elegirServicio(s)}
                  disabled={!s.se_puede_reservar}
                  aria-pressed={elegido}
                  className={`w-full rounded-2xl border px-4 py-4 text-left transition ${
                    elegido
                      ? "border-marca bg-marca-claro"
                      : "border-slate-200 bg-white hover:border-marca/50 disabled:hover:border-slate-200"
                  } disabled:cursor-not-allowed disabled:bg-slate-50`}
                >
                  <span className="block text-[17px] font-semibold text-slate-900">{s.nombre}</span>
                  <span className="mt-1 block text-[15px] text-slate-600">
                    {duracion(s.duracion_minutos)}
                    {s.precio !== null && ` · ${pesos(s.precio)}`}
                    {s.pide_sena ? ` · seña ${pesos(s.sena)}${simulada ? " (simulada)" : ""}` : " · sin seña"}
                  </span>
                  {s.descripcion && <span className="mt-1 block text-[15px] text-slate-500">{s.descripcion}</span>}
                  {!s.se_puede_reservar && (
                    <span className="mt-2 block text-[14px] font-medium text-slate-600">
                      Este negocio todavía no toma reservas con seña por acá.
                      {n.telefono ? ` Para este servicio, comunicate al ${n.telefono}.` : ""}
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      {servicio && (
        <section ref={pasoHorarios} aria-labelledby="paso-horario" className={`mt-9 ${margen}`}>
          <h2 id="paso-horario" className="titular text-xl font-semibold">
            2. Elegí el día y el horario
          </h2>
          <p className="mt-1 text-[15px] text-slate-600">
            {servicio.nombre}, {duracion(servicio.duracion_minutos)}.
          </p>
          {avisosHorarios.map((a, i) => (
            <p key={i} className="mt-3 rounded-xl bg-marca-claro px-4 py-3 text-[15px] text-slate-800">
              {a}
            </p>
          ))}
          {recursos.length > 1 && (
            <div className="mt-4">
              <p className="text-[14px] font-medium text-slate-700">Con quién</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {[["", "Cualquiera"], ...recursos].map(([id, nombre]) => (
                  <button
                    key={id || "cualquiera"}
                    type="button"
                    aria-pressed={conQuien === id}
                    onClick={() => {
                      setQuien(id);
                      setHorario(null);
                    }}
                    className={`min-h-11 rounded-full border px-4 py-2 text-[15px] font-medium ${
                      conQuien === id ? "border-marca bg-marca text-white" : "border-slate-300 bg-white text-slate-800"
                    }`}
                  >
                    {nombre}
                  </button>
                ))}
              </div>
            </div>
          )}
          {dias.length > 0 && (
            <div className="mt-5">
              <p className="text-[14px] font-medium text-slate-700">Día</p>
              <div className="-mx-5 mt-2 flex gap-2 overflow-x-auto px-5 pb-2 sm:mx-0 sm:flex-wrap sm:px-0">
                {dias.map(([fecha, del_dia]) => (
                  <button
                    key={fecha}
                    type="button"
                    aria-pressed={diaElegido?.[0] === fecha}
                    onClick={() => {
                      setDia(fecha);
                      setHorario(null);
                    }}
                    className={`flex min-h-14 min-w-[4.5rem] shrink-0 flex-col items-center justify-center rounded-xl border px-3 py-2 ${
                      diaElegido?.[0] === fecha ? "border-marca bg-marca text-white" : "border-slate-300 bg-white text-slate-800"
                    }`}
                  >
                    <span className="text-[13px] font-medium">{del_dia[0].dia_semana.slice(0, 3)}</span>
                    <span className="text-[16px] font-semibold">{diaCorto(del_dia[0].inicio)}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {diaElegido && (
            <div className="mt-4">
              <h3 className="text-[15px] font-semibold text-slate-800">
                {conMayuscula(delDia[0].dia_semana)} {diaCorto(delDia[0].inicio)}
              </h3>
              {visibles.length ? (
                <div className="mt-2 grid grid-cols-4 gap-2 sm:grid-cols-6">
                  {visibles.map((h) => {
                    const elegido = horario?.horario_id === h.horario_id;
                    return (
                      <button
                        key={h.horario_id}
                        type="button"
                        onClick={() => elegirHorario(h)}
                        aria-pressed={elegido}
                        className={`min-h-11 rounded-xl border px-1 py-2 text-center text-[16px] font-semibold ${
                          elegido ? "border-marca bg-marca text-white" : "border-slate-300 bg-white text-slate-800"
                        }`}
                      >
                        {horaDe(h.inicio)}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <p className="mt-2 text-[15px] text-slate-600">
                  Con {recursos.find(([id]) => id === conQuien)?.[1]} no quedan horarios libres este día. Probá otro día o
                  elegí «Cualquiera».
                </p>
              )}
              {recursos.length > 1 && !conQuien && visibles.length > 0 && (
                <p className="mt-2 text-[13px] text-slate-500">Con «Cualquiera» te toca quien esté libre a esa hora.</p>
              )}
            </div>
          )}
          {!cargandoHorarios && ultima && horarios.length === 0 && (
            <p className="mt-4 text-[15px] text-slate-600">
              No quedan horarios libres hasta el {diaCorto(ultima.hasta)}.
              {puedeVerMas ? " Probá con los días que siguen." : ""}
            </p>
          )}
          {/* «Ver más días» trajo una semana sin horarios (vacaciones, o todo tomado): sin esto, la pantalla no cambiaba. */}
          {!cargandoHorarios && ultima && horarios.length > 0 && tandas.length > 1 && ultima.horarios.length === 0 && (
            <p role="status" className="mt-4 text-[15px] text-slate-600">
              No hay horarios libres del {diaCorto(ultima.desde)} al {diaCorto(ultima.hasta)}.
              {puedeVerMas ? " Probá con los días que siguen." : ""}
            </p>
          )}
          <Falla texto={fallaHorarios} />
          {cargandoHorarios && (
            <p role="status" className="mt-4 text-[15px] text-slate-600">
              Buscando horarios…{lento ? ` ${LENTO}` : ""}
            </p>
          )}
          {!cargandoHorarios && (fallaHorarios || puedeVerMas) && (
            <button
              type="button"
              className={`${BOTON_SECUNDARIO} mt-5`}
              onClick={() =>
                fallaHorarios && !ultima
                  ? cargarHorarios(servicio)
                  : ultima && cargarHorarios(servicio, diaSiguiente(ultima.hasta))
              }
            >
              {fallaHorarios && !ultima ? "Probar de nuevo" : "Ver más días"}
            </button>
          )}
        </section>
      )}

      {servicio && horario && (
        <section ref={pasoDatos} aria-labelledby="paso-datos" className={`mt-9 ${margen}`}>
          <h2 id="paso-datos" className="titular text-xl font-semibold">
            3. Tus datos
          </h2>
          <div className="mt-3 rounded-2xl bg-papel px-4 py-4 text-[15px] leading-relaxed text-slate-800">
            <p className="font-semibold">{servicio.nombre}</p>
            <p>
              {conMayuscula(cuando(horario))} · con {horario.recurso.nombre}
            </p>
            {servicio.precio !== null && <p>Precio: {pesos(servicio.precio)}</p>}
            {sena > 0 && <p>Seña para reservar: {pesos(sena)}{simulada ? " (simulada: no se paga)" : ""}</p>}
          </div>
          <form method="post" onSubmit={reservar} className="mt-5 grid gap-4">
            <label className="block text-[15px] font-medium text-slate-800">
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
            <label className="block text-[15px] font-medium text-slate-800">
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
            <label className="block text-[15px] font-medium text-slate-800">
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
              <span className="mt-1 block text-[14px] font-normal text-slate-500">
                {ficha.avisa_por_mail
                  ? "Si lo dejás, te llega la confirmación con un link para ver o cancelar el turno."
                  : n.demo
                    ? "En el negocio de demostración, los mails le llegan solo al equipo de Aparecé: guardá el link que te damos al reservar."
                    : "Le llega al negocio con tu reserva. Guardá el link que te damos al reservar: con él ves o cancelás el turno."}
              </span>
            </label>
            <p className="text-[14px] leading-snug text-slate-500">
              Tu nombre, tu teléfono y, si lo dejás, tu email le llegan al negocio solo para este turno. No escribas el
              motivo de la consulta ni datos de salud.
            </p>
            {sena > 0 && (
              <p className="text-[15px] leading-snug text-slate-700">
                {simulada
                  ? `En este negocio de demostración la seña de ${pesos(sena)} es simulada: no se paga nada y no hay link de pago.`
                  : `Para confirmar el turno se paga una seña de ${pesos(sena)} con Mercado Pago, en la cuenta del negocio. Te guardamos el lugar unos minutos mientras pagás.`}
              </p>
            )}
            <Falla texto={fallaReserva} />
            <div className="flex flex-col gap-3 sm:flex-row">
              <button type="submit" disabled={enviando} className={BOTON_PRINCIPAL}>
                {enviando ? "Reservando…" : sena > 0 && !simulada ? "Reservar y pagar la seña" : "Reservar"}
              </button>
              {otroHorario && (
                <button type="button" className={BOTON_SECUNDARIO} onClick={volverAHorarios}>
                  Elegir otro horario
                </button>
              )}
            </div>
          </form>
        </section>
      )}
    </Marco>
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
