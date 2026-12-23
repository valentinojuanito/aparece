"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import {
  agendaCaida,
  apiReservas,
  avisoDePaso,
  avisosParaPersonas,
  codigoDelPedido,
  conDemora,
  conMayuscula,
  cuando,
  diaCorto,
  diaLargo,
  diaSiguiente,
  duracion,
  entreDias,
  ErrorApi,
  fechaDe,
  FORMA_FECHA,
  FORMA_HORARIO,
  FORMA_ID,
  guardarEnLaPestana,
  guardarReserva,
  horaDe,
  horarioRecienOcupado,
  leerOferta,
  limpiarGuardado,
  olvidarPedido,
  pesos,
  RUBROS,
  SinRespuesta,
  telefonoEnMemoria,
  type HorarioLibre,
  type HorariosLibres,
  type PaginaDelNegocio,
  type PoliticaPublica,
  type ServicioOfrecido,
  type ServiciosDelNegocio,
  viaDeLaDireccion,
} from "./_lib/api";
import { AvisameSiSeLibera, diasSinHorarios, type DatosDeContacto } from "./avisame";
import { IconoCalendario, IconoPersona, IconoReloj, IconoSeguir, IconoVolver } from "./_lib/iconos";
import { Oferta } from "./oferta";
import { destinoDeLosLinks } from "./_lib/direccion";
import { jsonLd, ponerEnElHead } from "./_lib/jsonld";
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

const RECIEN_OCUPADO = "Ese horario se acaba de ocupar. Elegí otro: tus datos quedan escritos.";

// Página pública de reservas de un negocio: /reservar/?n=ID. Se exporta estática y lee todo de la API desde el
// navegador. Solo ofrece lo que devuelve la API: servicios, días y horarios.
//
// También le sirve de web al negocio: en el paso 1, antes de los horarios, van su nombre, rubro, barrio, dirección (si
// es pública), horario de atención, servicios con precio, política de cancelación y preguntas frecuentes. La política
// se vuelve a mostrar en el paso 3, pegada al botón de reservar y pagar.
//
// Tres pasos, uno por pantalla: el servicio, el día y el horario, y los datos (con el resumen arriba y el botón fijo
// abajo). Lo escrito en el paso 3 vive arriba de todo: si el horario se ocupa y se elige otro, no se pierde.
//
// La lista de espera (mejora 3): si no hay horarios y el negocio la tiene, en el paso 2 aparece «Avisame si se libera»
// (avisame.tsx). Y si la dirección trae «#o=NUMERO&c=CODIGO» (el link del mail de un turno que se liberó), en lugar de
// los pasos se muestra ese turno para tomarlo (oferta.tsx).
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
  // Del buscador entre negocios (/reservar/buscar) se llega con el servicio y el horario elegidos: solo ids y la fecha
  // del horario. Con otra forma se ignoran, y si el horario ya no está libre se muestran los que hay.
  const servicioPedido = parametros.get("s") ?? "";
  const horarioPedido = parametros.get("h") ?? "";
  const diaPedido = parametros.get("d") ?? "";
  const router = useRouter();

  const [ficha, setFicha] = useState<ServiciosDelNegocio | null>(null);
  // La presentación del negocio. Si no llega, la página igual deja reservar: la política viene también en «ficha».
  const [pagina, setPagina] = useState<PaginaDelNegocio | null>(null);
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
  // Lo que se pidió en la dirección se usa una sola vez, al cargar: después manda lo que toca la persona.
  const llegadaUsada = useRef(false);
  const [avisoDeLlegada, setAvisoDeLlegada] = useState<string | null>(null);

  // El turno que se le ofreció por la lista de espera, si se llegó con el link del mail. undefined: todavía no se miró.
  const [oferta, setOferta] = useState<{ reserva: string; codigo: string } | null | undefined>(undefined);
  useEffect(() => {
    const leida = leerOferta(window.location.hash);
    if (leida?.delLink && FORMA_ID.test(negocioId)) {
      guardarEnLaPestana(leida.reserva, leida.codigo);
      window.history.replaceState(window.history.state, "", `/reservar/?n=${negocioId}#o=${leida.reserva}`);
    }
    setOferta(leida);
  }, [negocioId]);

  // De la oferta a la página de siempre: la barra queda sin el código.
  function verHorarios() {
    window.history.replaceState(window.history.state, "", `/reservar/?n=${negocioId}`);
    setOferta(null);
  }

  useEffect(() => {
    limpiarGuardado();
    if (!FORMA_ID.test(negocioId)) {
      setFallaFicha("Al link le falta el negocio. Pedile al negocio que te lo mande de nuevo.");
      return;
    }
    let vivo = true;
    setFallaFicha(null);
    conDemora(apiReservas.servicios(negocioId, via), (l) => vivo && setLento(l))
      .then((f) => {
        if (!vivo) return;
        // La web y la API se publican por separado: si la API todavía es la de antes y no manda la política, no se
        // ofrece reservar sin mostrarla. Se pide probar de nuevo, que es cuestión de minutos.
        if (!f.politica) return setFallaFicha("Estamos actualizando la página. Probá de nuevo en un par de minutos.");
        setFicha(f);
      })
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

  // La dirección pública de esta página (la misma base que arma /reservar/compartir): es el link canónico y la que va
  // en los datos estructurados.
  const canonica = useMemo(
    () =>
      typeof window === "undefined" || !FORMA_ID.test(negocioId)
        ? ""
        : `${destinoDeLosLinks(window.location.origin).base}/reservar/?n=${negocioId}`,
    [negocioId],
  );

  useEffect(() => {
    setPagina(null);
    if (!canonica) return;
    let vivo = true;
    // La API acepta la dirección solo si es https o de esta máquina; con otra (una prueba por la red de casa), va sin ella.
    const url = /^(https:\/\/|http:\/\/(localhost|127\.0\.0\.1)[:/])/.test(canonica) ? canonica : undefined;
    apiReservas
      .pagina(negocioId, url)
      .catch((e) => (url && e instanceof ErrorApi && e.estado === 422 ? apiReservas.pagina(negocioId) : Promise.reject(e)))
      .then((p) => vivo && setPagina(p))
      .catch(() => undefined);
    return () => {
      vivo = false;
    };
  }, [negocioId, canonica, intento]);

  // El título, la descripción y el link canónico de este negocio. Un demo o un negocio de prueba no se indexa nunca,
  // aunque algún día el layout deje de decir noindex.
  useEffect(() => {
    if (!pagina || !canonica) return;
    const titulo = document.title;
    document.title = pagina.titulo;
    const deshacer = [
      ponerEnElHead('meta[name="description"]', "meta", { name: "description", content: pagina.descripcion }),
      ponerEnElHead('link[rel="canonical"]', "link", { rel: "canonical", href: canonica }),
    ];
    if (!pagina.indexable) {
      deshacer.push(ponerEnElHead('meta[name="robots"]', "meta", { name: "robots", content: "noindex, nofollow" }));
    }
    return () => {
      document.title = titulo;
      deshacer.forEach((volver) => volver());
    };
  }, [pagina, canonica]);

  // Al cambiar de paso, la página vuelve arriba (debajo del aviso de demo, si hay).
  useEffect(() => {
    if (paso > 1) bajarA(arriba.current);
  }, [paso]);

  // Devuelve la tanda que trajo, o null si falló o si ya se pidió otra cosa. «desdeCero»: la tanda reemplaza a las que
  // había, aunque venga con «desde» (para que no quede un hueco de días sin mirar entre una tanda y la otra).
  async function cargarHorarios(s: ServicioOfrecido, desde?: string, desdeCero = false): Promise<HorariosLibres | null> {
    const numero = ++pedidoHorarios.current;
    const vigente = () => numero === pedidoHorarios.current;
    setCargandoHorarios(true);
    setFallaHorarios(null);
    try {
      const tanda = await conDemora(apiReservas.horarios(negocioId, s.servicio_id, desde), (l) => vigente() && setLento(l));
      if (!vigente()) return null;
      // Sin la agenda del negocio no se sabe si hay lugar: no es «no quedan horarios» ni se ofrece la lista de espera.
      const caida = agendaCaida(tanda.avisos);
      if (caida) {
        setFallaHorarios(caida);
        return null;
      }
      setTandas((previas) => (desde && !desdeCero ? [...previas, tanda] : [tanda]));
      if (desde && tanda.horarios.length) setDia(fechaDe(tanda.horarios[0].inicio));
      return tanda;
    } catch (e) {
      if (vigente()) {
        setFallaHorarios(
          e instanceof ErrorApi ? e.message : "No pudimos traer los horarios. Revisá la conexión y probá de nuevo.",
        );
      }
      return null;
    } finally {
      if (vigente()) setCargandoHorarios(false);
    }
  }

  function empezarCon(s: ServicioOfrecido) {
    setServicio(s);
    setHorario(null);
    setTandas([]);
    setDia(null);
    setQuien("");
    setFallaReserva(null);
    setOtroHorario(false);
    setPaso(2);
  }

  function elegirServicio(s: ServicioOfrecido) {
    setAvisoDeLlegada(null);
    empezarCon(s);
    cargarHorarios(s);
  }

  // Desde el buscador: el servicio ya está elegido y, si el horario sigue libre, también. El horario se busca, tal cual,
  // entre los que devuelve la API ahora: si no está (se ocupó, o el link es viejo), se muestran los que hay y se dice.
  async function llegarCon(s: ServicioOfrecido, horarioId: string | null, fecha: string | null) {
    empezarCon(s);
    let tanda = await cargarHorarios(s);
    if (!tanda || !horarioId) return;
    let elegido = tanda.horarios.find((h) => h.horario_id === horarioId);
    if (!elegido && fecha && fecha > tanda.hasta && fecha <= tanda.reservable_hasta) {
      tanda = await cargarHorarios(s, fecha, true);
      if (!tanda) return;
      elegido = tanda.horarios.find((h) => h.horario_id === horarioId);
    }
    if (elegido) return elegirHorario(elegido);
    if (fecha && tanda.horarios.some((h) => fechaDe(h.inicio) === fecha)) setDia(fecha);
    setAvisoDeLlegada("El horario que elegiste ya no está libre. Acá están los que quedan.");
  }

  useEffect(() => {
    // oferta: undefined mientras no se miró el link; con una oferta de la lista de espera, manda la oferta.
    if (!ficha || oferta !== null || llegadaUsada.current) return;
    llegadaUsada.current = true;
    if (!FORMA_ID.test(servicioPedido)) return;
    const s = ficha.servicios.find((x) => x.servicio_id === servicioPedido);
    if (!s || !s.se_puede_reservar) return;
    llegarCon(
      s,
      FORMA_HORARIO.test(horarioPedido) ? horarioPedido : null,
      FORMA_FECHA.test(diaPedido) ? diaPedido : null,
    );
    // Una sola vez, cuando ya están la ficha y la oferta: lo demás no cambia mientras la página vive.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ficha, oferta]);

  function volverAServicios() {
    // Lo que estaba en camino para el servicio anterior ya no vale.
    pedidoHorarios.current += 1;
    setCargandoHorarios(false);
    setServicio(null);
    setHorario(null);
    setTandas([]);
    setAvisoDeLlegada(null);
    setPaso(1);
  }

  function elegirHorario(h: HorarioLibre) {
    setAvisoDeLlegada(null);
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

  // La API no reservó porque el negocio cambió su política desde que se cargó la página: se trae la nueva y se muestra.
  // Sin via: no cuenta otra visita.
  async function laPoliticaCambio(vista: number): Promise<boolean> {
    try {
      const nueva = await apiReservas.servicios(negocioId);
      if (!nueva.politica || nueva.politica.version === vista) return false;
      setFicha(nueva);
      setFallaReserva(
        "El negocio cambió su política de cancelación y todavía no reservamos nada. Leela de nuevo, arriba del botón, y " +
          "si estás de acuerdo tocá «Reservar» otra vez.",
      );
      return true;
    } catch {
      return false;
    }
  }

  async function reservar(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!horario || !ficha || enviando) return;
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
          politica_version: ficha.politica.version,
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
      const cambio = err instanceof ErrorApi && err.estado === 409 && (await laPoliticaCambio(ficha.politica.version));
      setEnviando(false);
      if (cambio) return;
      if (err instanceof SinRespuesta) {
        setFallaReserva(
          "No sabemos si se hizo la reserva: tocá «Reservar» de nuevo. Si ya se hizo, te mostramos la misma: no se duplica.",
        );
        return;
      }
      if (err instanceof ErrorApi) {
        setFallaReserva(horarioRecienOcupado(err.message) ? RECIEN_OCUPADO : err.message);
        if (err.estado === 409 || err.estado === 404) {
          olvidarPedido(horario.horario_id);
          setOtroHorario(true);
        }
        return;
      }
      setFallaReserva("No pudimos hacer la reserva. Revisá la conexión y probá de nuevo.");
    }
  }

  if (oferta === undefined) return <Cargando texto="Cargando los turnos…" />;
  if (oferta && FORMA_ID.test(negocioId)) {
    return <Oferta reserva={oferta.reserva} codigo={oferta.codigo} alVerHorarios={verHorarios} />;
  }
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

  const recienOcupado = otroHorario && fallaReserva === RECIEN_OCUPADO;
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
              accion={otroHorario && !recienOcupado ? { texto: "Elegir otro horario", alTocar: volverAHorarios } : undefined}
            />
          </div>
        )}
        {enviando && lento && (
          <div className="mb-2 [&>*]:mt-0">
            <AvisoLento lento={lento} />
          </div>
        )}
        {recienOcupado ? (
          // Ese horario ya no se puede reservar: el botón de siempre pasa a ser el que sirve. Con otra falla (el tope de
          // turnos por teléfono, por ejemplo) quedan los dos: puede servir corregir los datos.
          <button type="button" className={`${BOTON_PRINCIPAL} sm:w-full`} onClick={volverAHorarios}>
            Elegir otro horario
          </button>
        ) : (
          <>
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
        )}
      </>
    );
  }

  return (
    <Marco barra={barra}>
      {/* Los datos estructurados los arma la API solo con lo que cargó un negocio real: null en un demo o de prueba. */}
      {pagina?.json_ld && (
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(pagina.json_ld) }} />
      )}
      <Avisos demo={n.demo} avisos={ficha.avisos} />
      <div ref={arriba} className={n.demo ? "scroll-mt-28" : "scroll-mt-4"} />
      {paso === 1 ? (
        <Cabecera
          negocio={n}
          rubro={RUBROS[n.rubro]}
          lugar={[pagina?.ficha.barrio, pagina?.ficha.localidad].filter(Boolean).join(", ")}
        />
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
          <SobreElNegocio politica={ficha.politica} pagina={pagina} />
        </section>
      )}

      {paso === 2 && servicio && avisoDeLlegada && (
        <p role="status" className="r-aviso r-aparecer mb-3 bg-(--r-sena-fondo) text-(--r-sena)">
          {avisoDeLlegada}
        </p>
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
          espera={
            ficha.lista_de_espera
              ? {
                  negocioId,
                  demo: n.demo,
                  datos: { nombre, telefono, email },
                  alCambiar: (d) => {
                    if (d.nombre !== undefined) setNombre(d.nombre);
                    if (d.telefono !== undefined) setTelefono(d.telefono);
                    if (d.email !== undefined) setEmail(d.email);
                  },
                }
              : null
          }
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
                {simulada ? " (simulada)" : ""}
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
            {/* Lo último antes del botón: la política con la que se reserva. Es el texto que queda guardado en el turno. */}
            <Politica politica={ficha.politica} titulo="Política de cancelación de este turno" />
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

// La política de cancelación, en las frases que arma la API con los datos del negocio (no las escribe el negocio).
function Politica({ politica, titulo }: { politica: PoliticaPublica; titulo: string }) {
  return (
    <div data-politica={politica.version} className="r-aviso bg-(--r-marca-suave)">
      <p className="font-bold">{titulo}</p>
      {politica.frases.map((frase) => (
        <p key={frase} className="mt-1">
          {frase}
        </p>
      ))}
    </div>
  );
}

// Lo que hace que esta página le sirva de web al negocio: cuándo atiende, con qué coberturas trabaja, su política de
// cancelación y sus preguntas frecuentes. Las preguntas y las respuestas son lo único que escribió el negocio: van como
// texto (React las escapa), nunca como HTML.
function SobreElNegocio({ politica, pagina }: { politica: PoliticaPublica; pagina: PaginaDelNegocio | null }) {
  const f = pagina?.ficha;
  const dias = new Map<string, string[]>();
  for (const tramo of f?.horario_de_atencion ?? []) {
    dias.set(tramo.dia_semana, [...(dias.get(tramo.dia_semana) ?? []), `${tramo.desde} a ${tramo.hasta}`]);
  }
  const preguntas = f?.texto_del_negocio.preguntas_frecuentes ?? [];
  const titulo = "text-[17px] font-bold";
  return (
    <div className="mt-6 grid gap-4">
      {f && (dias.size > 0 || f.matricula_verificada || f.coberturas.length > 0) && (
        <section aria-labelledby="sobre-atencion" className="r-tarjeta px-5 py-4">
          <h2 id="sobre-atencion" className={titulo}>
            Horario de atención
          </h2>
          {dias.size > 0 ? (
            <dl className="mt-2 grid gap-1 text-[15px]">
              {Array.from(dias, ([dia, tramos]) => (
                <div key={dia} className="flex gap-3">
                  <dt className="w-24 shrink-0 font-medium">{conMayuscula(dia)}</dt>
                  <dd className="text-(--r-texto-2)">{tramos.join(" y ")}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="mt-2 text-[15px] text-(--r-texto-2)">El negocio todavía no lo cargó.</p>
          )}
          {f.matricula_verificada && (
            <p className="r-estado r-estado-ok mt-3">
              Matrícula verificada por Aparecé{f.matricula ? `: ${f.matricula}` : ""}
            </p>
          )}
          {f.coberturas.length > 0 && (
            <p className="mt-3 text-[15px]">
              <span className="font-medium">Trabaja con:</span>{" "}
              <span className="text-(--r-texto-2)">{f.coberturas.join(", ")}.</span>
            </p>
          )}
        </section>
      )}
      <Politica politica={politica} titulo="Política de cancelación" />
      {preguntas.length > 0 && (
        <section aria-labelledby="sobre-preguntas" className="r-tarjeta px-5 py-4">
          <h2 id="sobre-preguntas" className={titulo}>
            Preguntas frecuentes
          </h2>
          <p className="text-[14px] text-(--r-texto-2)">Las respondió el negocio.</p>
          <dl className="mt-2 grid gap-3 text-[15px]">
            {preguntas.map((p, i) => (
              <div key={i}>
                <dt className="font-semibold break-words">{p.pregunta}</dt>
                <dd className="mt-0.5 break-words text-(--r-texto-2)">{p.respuesta}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
    </div>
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
  // null si el negocio no tiene lista de espera.
  espera: {
    negocioId: string;
    demo: boolean;
    datos: DatosDeContacto;
    alCambiar: (datos: Partial<DatosDeContacto>) => void;
  } | null;
}) {
  const { servicio, tandas, cargando, falla } = props;
  // Los días sin ningún horario que se están mirando: para esos se ofrece la lista de espera.
  const sinHorarios = cargando ? null : diasSinHorarios(tandas);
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
              {conMayuscula(delDia[0].dia_semana)} {diaLargo(delDia[0].inicio)}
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
                          aria-label={`${horaDe(h.inicio)}, ${h.dia_semana} ${diaLargo(h.inicio)}${conQuien ? `, con ${h.recurso.nombre}` : ""}`}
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
            No quedan horarios libres hasta el {diaLargo(ultima.hasta)}.
            {puedeVerMas ? " Probá con los días que siguen." : ""}
          </p>
        )}
        {/* «Ver más días» trajo una semana sin horarios (vacaciones, o todo tomado): sin esto, la pantalla no cambiaba. */}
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
      {props.espera && sinHorarios && !falla && (
        <AvisameSiSeLibera
          key={`${servicio.servicio_id}:${sinHorarios.desde}:${sinHorarios.hasta}`}
          negocioId={props.espera.negocioId}
          demo={props.espera.demo}
          servicio={servicio}
          dias={sinHorarios}
          datos={props.espera.datos}
          alCambiar={props.espera.alCambiar}
        />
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
