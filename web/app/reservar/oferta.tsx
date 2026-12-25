"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  apiReservas,
  conDemora,
  conMayuscula,
  cuando,
  duracion,
  ErrorApi,
  guardarEnLaPestana,
  guardarReserva,
  horaDe,
  pesos,
  type ReservaPublica,
} from "./_lib/api";
import { IconoCalendario, IconoPersona, IconoReloj } from "./_lib/iconos";
import {
  AvisoLento,
  Avisos,
  AYUDA,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  CAMPO,
  Cargando,
  ETIQUETA,
  Falla,
  Marco,
  Mensaje,
} from "./_lib/ui";

// El turno que se liberó y se le guardó a alguien de la lista de espera: se llega desde el link del mail
// (/reservar/?n=ID#o=NUMERO&c=CODIGO). Muestra el turno, hasta cuándo está guardado y la política de cancelación, igual
// que antes de reservar. Sin seña, tomarlo lo deja confirmado (por el camino de cualquier reserva sin seña). Con seña,
// la API da el link de Mercado Pago del negocio y el turno se confirma solo cuando Mercado Pago avisa del pago: esta
// pantalla nunca confirma nada. Si no se toma a tiempo, pasa a la siguiente persona.
export function Oferta({
  reserva,
  codigo,
  alVerHorarios,
}: {
  reserva: string;
  codigo: string;
  alVerHorarios: () => void;
}) {
  const router = useRouter();
  const [datos, setDatos] = useState<ReservaPublica | null>(null);
  const [noEsta, setNoEsta] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [intento, setIntento] = useState(0);
  const [telefono, setTelefono] = useState("");
  const [enviando, setEnviando] = useState<"tomar" | "soltar" | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [soltada, setSoltada] = useState(false);

  useEffect(() => {
    let vivo = true;
    setNoEsta(null);
    conDemora(apiReservas.ver(reserva, { codigo }), (l) => vivo && setLento(l))
      .then((r) => vivo && setDatos(r))
      .catch((e) => {
        if (!vivo) return;
        setNoEsta(
          e instanceof ErrorApi && (e.estado === 404 || e.estado === 410)
            ? "Este link ya no anda: el turno no está guardado para vos. Si seguís en la lista de espera, te avisamos si se libera otro."
            : e instanceof ErrorApi
              ? e.message
              : "No pudimos traer el turno. Revisá la conexión y probá de nuevo.",
        );
      });
    return () => {
      vivo = false;
    };
  }, [reserva, codigo, intento]);

  // Cuando pasa la hora hasta la que estaba guardado, se pregunta de nuevo: la pantalla no sigue ofreciendo un turno
  // que ya pasó a otra persona.
  const vence = datos?.estado === "retenida" && datos.oferta ? datos.vence : null;
  useEffect(() => {
    if (!vence) return;
    const falta = new Date(vence).getTime() - Date.now();
    const reloj = window.setTimeout(() => setIntento((i) => i + 1), Math.max(falta, 0) + 1500);
    return () => window.clearTimeout(reloj);
  }, [vence]);

  const irAlTurno = useCallback(
    (numero: string) => {
      guardarEnLaPestana(numero, codigo);
      // replace: «atrás» no vuelve a esta pantalla con el código en la dirección.
      router.replace(`/turnos/?r=${numero}`);
    },
    [codigo, router],
  );

  async function tomar(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!datos || enviando) return;
    setEnviando("tomar");
    setFalla(null);
    try {
      const r = await conDemora(apiReservas.tomarOferta(reserva, codigo, telefono.trim() || undefined), setLento);
      // El mismo código del mail sirve para ver y cancelar el turno que queda hecho.
      guardarReserva(r, codigo);
      irAlTurno(r.reserva_id);
    } catch (err) {
      setEnviando(null);
      if (err instanceof ErrorApi) {
        setFalla(err.message);
        if (err.estado === 409 || err.estado === 404) setIntento((i) => i + 1);
        return;
      }
      setFalla("No sabemos si quedó hecho: tocá el botón de nuevo. No se toma dos veces.");
    }
  }

  async function soltar() {
    if (enviando) return;
    setEnviando("soltar");
    setFalla(null);
    try {
      await conDemora(apiReservas.cancelar(reserva, codigo), setLento);
      setSoltada(true);
    } catch (err) {
      setFalla(err instanceof ErrorApi ? err.message : "No sabemos si quedó hecho: tocá el botón de nuevo.");
    } finally {
      setEnviando(null);
    }
  }

  const verHorarios = (
    <button type="button" className={`${BOTON_SECUNDARIO} mt-5`} onClick={alVerHorarios}>
      Ver los horarios del negocio
    </button>
  );

  if (soltada) {
    return (
      <Mensaje
        titulo="Listo: el turno quedó para otra persona"
        texto="Seguís en la lista de espera: si se libera otro turno esos días, te avisamos."
      >
        {verHorarios}
      </Mensaje>
    );
  }
  if (noEsta) {
    return (
      <Mensaje titulo="No encontramos ese turno" texto={noEsta} tono="error">
        <button type="button" className={`${BOTON_SECUNDARIO} mt-5`} onClick={() => setIntento((i) => i + 1)}>
          Probar de nuevo
        </button>
        {verHorarios}
      </Mensaje>
    );
  }
  if (!datos) return <Cargando texto="Buscando tu turno…" lento={lento} que="tu turno" />;

  if (datos.oferta_tomada_en || datos.estado === "confirmada") {
    const numero = datos.oferta_tomada_en ?? datos.reserva_id;
    return (
      <Mensaje titulo="Ya tomaste este turno" texto="El turno es tuyo. Podés verlo y, si hace falta, cancelarlo.">
        <button type="button" className={`${BOTON_PRINCIPAL} mt-5`} onClick={() => irAlTurno(numero)}>
          Ver mi turno
        </button>
      </Mensaje>
    );
  }
  // La seña ya se pagó y falta que conteste la agenda del negocio, o el horario se ocupó ahí: lo explica la pantalla del turno.
  const pagada = datos.estado === "retenida" && datos.servicio.sena > 0 && !datos.falta_pagar_sena;
  if (datos.estado === "conflicto" || pagada) {
    return (
      <Mensaje titulo={pagada ? "Recibimos tu seña" : "El horario se ocupó"} texto={datos.proximo_paso}>
        <button type="button" className={`${BOTON_PRINCIPAL} mt-5`} onClick={() => irAlTurno(datos.reserva_id)}>
          Ver cómo quedó
        </button>
      </Mensaje>
    );
  }
  if (datos.estado !== "retenida" || !datos.oferta) {
    return (
      <Mensaje
        titulo="Este turno ya no está guardado para vos"
        texto="Pasó el rato que tenías para tomarlo, o ya lo soltaste. Si seguís en la lista de espera, te avisamos si se libera otro."
      >
        {verHorarios}
      </Mensaje>
    );
  }
  // Con el link de pago ya pedido (se tocó «Tomar» antes): sigue en la pantalla del turno, que es la que lleva a pagar.
  if (datos.link_pago) {
    return (
      <Mensaje titulo="Falta pagar la seña" texto={`Te guardamos el turno hasta las ${horaDe(datos.vence ?? "")}. Se confirma cuando pagás la seña.`}>
        <button type="button" className={`${BOTON_PRINCIPAL} mt-5`} onClick={() => irAlTurno(datos.reserva_id)}>
          Seguir con el pago
        </button>
      </Mensaje>
    );
  }

  const d = datos;
  const sena = d.servicio.sena;
  // Lo simulado se dice: en el negocio de demostración no se paga nada.
  const pagaAhora = sena > 0 && !d.negocio.demo;
  const faltaTelefono = !d.cliente?.telefono;
  return (
    <Marco>
      <Avisos demo={d.negocio.demo} avisos={d.avisos} />
      <p className="mb-3 text-[15px] font-bold">
        {d.negocio.nombre}
        <span className="font-normal text-(--r-texto-2)"> · {d.negocio.zona}</span>
      </p>
      <section aria-labelledby="titulo-oferta" className="r-aparecer" data-oferta={d.estado}>
        <h1 id="titulo-oferta" className="titular text-[24px] leading-tight font-bold">
          Se liberó un turno
        </h1>
        <p className="mt-2 text-[16px] leading-snug">
          Estabas en la lista de espera y te lo guardamos <strong>hasta las {horaDe(d.vence ?? "")}</strong>. Si no lo
          tomás antes, pasa a la siguiente persona.
        </p>

        <div className="r-tarjeta mt-4 px-5 py-4">
          <p className="text-[14px] font-semibold text-(--r-texto-2)">El turno</p>
          <p className="mt-1 text-[18px] font-bold">{d.servicio.nombre}</p>
          <ul className="mt-2 grid gap-1.5 text-[15px]">
            <li className="flex items-center gap-2">
              <IconoCalendario className="size-5 text-(--r-marca)" />
              {conMayuscula(cuando(d))}
            </li>
            <li className="flex items-center gap-2">
              <IconoPersona className="size-5 text-(--r-marca)" />
              con {d.recurso.nombre}
            </li>
            <li className="flex items-center gap-2">
              <IconoReloj className="size-5 text-(--r-marca)" />
              {duracion(d.servicio.duracion_minutos)}
              {d.servicio.precio !== null && ` · ${pesos(d.servicio.precio)}`}
            </li>
          </ul>
          {sena > 0 && (
            <p className="r-estado r-estado-sena mt-3">
              Seña para confirmarlo: {pesos(sena)}
              {pagaAhora ? "" : " (simulada: no se paga)"}
            </p>
          )}
        </div>

        <form method="post" onSubmit={tomar} className="r-tarjeta mt-4 grid gap-4 px-5 py-5">
          {faltaTelefono && (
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
              <span className={AYUDA}>Hace falta para el turno: no lo dejaste al anotarte.</span>
            </label>
          )}
          <p className="text-[14px] leading-snug text-(--r-texto-2)">
            Si tomás el turno, tu nombre, tu teléfono y tu email le llegan al negocio solo para este turno.
          </p>
          {sena > 0 && (
            <p className="text-[15px] leading-snug">
              {pagaAhora
                ? `Para confirmarlo se paga una seña de ${pesos(sena)} con Mercado Pago, en la cuenta del negocio, antes de las ${horaDe(d.vence ?? "")}. Hasta que no se paga, el turno no está confirmado.`
                : `En este negocio de demostración la seña de ${pesos(sena)} es simulada: no se paga nada.`}
            </p>
          )}
          {/* Lo último antes del botón, igual que antes de reservar: la política con la que queda el turno. */}
          {d.politica && (
            <div data-politica={d.politica.version} className="r-aviso bg-(--r-marca-suave)">
              <p className="font-bold">Política de cancelación de este turno</p>
              <p className="mt-1">{d.politica.texto}</p>
            </div>
          )}
          <div>
            <Falla texto={falla} />
            <AvisoLento lento={!!enviando && lento} />
            <button type="submit" disabled={!!enviando} className={`${BOTON_PRINCIPAL} mt-2 sm:w-full`}>
              {enviando === "tomar"
                ? "Un momento…"
                : pagaAhora
                  ? `Tomar el turno y pagar la seña de ${pesos(sena)}`
                  : "Tomar el turno"}
            </button>
            <button
              type="button"
              disabled={!!enviando}
              className={`${BOTON_SECUNDARIO} mt-3 sm:w-full`}
              onClick={() => void soltar()}
            >
              {enviando === "soltar" ? "Un momento…" : "No lo quiero: que pase a otra persona"}
            </button>
          </div>
        </form>
      </section>
    </Marco>
  );
}
