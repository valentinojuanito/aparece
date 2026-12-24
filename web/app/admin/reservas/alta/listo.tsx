import { useCallback, useEffect, useRef, useState } from "react";
import {
  descargar,
  linkConVia,
  linkParaLeer,
  qrEnPng,
  qrEnSvg,
} from "../../../reservar/_lib/compartir";
import { destinoDeLosLinks, type Destino } from "../../../reservar/_lib/direccion";
import { AvisoDePrueba, Bloque, Copiar, Texto } from "../../../reservar/_lib/copiar";
import { IconoDescargar } from "../../../reservar/_lib/iconos";
import { BOTON_PRINCIPAL, BOTON_SECUNDARIO, Falla, Marco } from "../../../reservar/_lib/ui";
import { pedir, type EstadoDeLaTurnera, type Ficha } from "../_lib/panel";
import { GoogleCalendar } from "./google-calendar";
import { PrimerosPasos } from "./primeros-pasos";

// Una falla que nombra variables del servidor (MP_RESERVAS_CLIENT_ID, RESERVAS_SOLO_DEMO) es para el equipo: esta pantalla
// se le muestra al dueño, así que va plegada y arriba se dice en castellano qué pasa.
const PARA_EL_EQUIPO = /\b[A-Z]{2,}(_[A-Z]+)+\b/;

// En qué está la turnera del negocio, con color y con texto (api/app/reservas/turnera.py).
const TURNERA: Record<EstadoDeLaTurnera, { chip: string; clase: string; texto: string }> = {
  borrador: {
    chip: "De ejemplo",
    clase: "r-estado-sena",
    texto: "Es de ejemplo: no ofrece ningún turno. Falta que el dueño revise los horarios y la confirme, y que la apruebes.",
  },
  para_revisar: {
    chip: "Lista para revisar",
    clase: "r-estado-marca",
    texto: "El dueño ya la confirmó. Todavía no ofrece turnos: mirá sus horarios y aprobala.",
  },
  aprobada: { chip: "Aprobada", clase: "r-estado-ok", texto: "Ya se ofrecen sus horarios. El dueño los cambia desde «Mis horarios»." },
};

// «Listo»: todo lo que se lleva el dueño, cada cosa con su botón Copiar. El link privado de la agenda se ve una sola
// vez (en la base va solo su huella): en un alta se saca solo; al volver a entrar, hay que cambiarlo para verlo.
export function Listo({
  clave,
  ficha,
  nuevo,
  alFallar,
  alVolver,
}: {
  clave: string;
  ficha: Ficha;
  nuevo: boolean;
  alFallar: (e: unknown) => string;
  alVolver: () => void;
}) {
  const id = ficha.negocio_id;
  const ruta = `/negocios/${encodeURIComponent(id)}`;
  const [destino, setDestino] = useState<Destino | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [agenda, setAgenda] = useState<{ link?: string; falla?: string; pidiendo?: boolean }>({});
  const [mp, setMp] = useState<{ link?: string; vence?: string; falla?: string; pidiendo?: boolean }>({});
  // Sin el dato (una API que todavía no publicó la turnera), es como siempre: aprobada.
  const [turnera, setTurnera] = useState<{ estado: EstadoDeLaTurnera; falla?: string; pidiendo?: boolean }>({
    estado: ficha.turnera_estado ?? "aprobada",
  });
  const arrancado = useRef(false);

  async function aprobarLaTurnera() {
    if (turnera.estado === "borrador" && !window.confirm("El dueño todavía no la confirmó. ¿Aprobarla igual? El negocio empieza a ofrecer turnos."))
      return;
    setTurnera({ estado: turnera.estado, pidiendo: true });
    try {
      const { estado } = await pedir<{ estado: EstadoDeLaTurnera }>(clave, `${ruta}/turnera/aprobacion`, "POST");
      setTurnera({ estado });
    } catch (e) {
      setTurnera({ estado: turnera.estado, falla: alFallar(e) });
    }
  }

  const pedirAgenda = useCallback(async () => {
    setAgenda({ pidiendo: true });
    try {
      const { link } = await pedir<{ link: string }>(clave, `${ruta}/agenda/link`, "POST");
      // Sin RESERVAS_WEB_URL en la API, el link viene desde «/reservar»: se completa con la dirección de la web.
      setAgenda({ link: link.startsWith("/") ? destinoDeLosLinks(window.location.origin).base + link : link });
    } catch (e) {
      setAgenda({ falla: alFallar(e) });
    }
  }, [clave, ruta, alFallar]);

  const pedirMp = useCallback(async () => {
    setMp({ pidiendo: true });
    try {
      const r = await pedir<{ link: string; vence: string }>(clave, `${ruta}/mercadopago/conexion`, "POST");
      setMp({ link: r.link, vence: r.vence.slice(11, 16) });
    } catch (e) {
      setMp({ falla: alFallar(e) });
    }
  }, [clave, ruta, alFallar]);

  useEffect(() => {
    const d = destinoDeLosLinks(window.location.origin);
    setDestino(d);
    qrEnSvg(linkConVia(d.base, id, "qr"))
      .then((svg) => setQr(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`))
      .catch(() => setQr(null));
  }, [id]);

  useEffect(() => {
    // Una sola vez: pedir otro link de la agenda deja sin andar el que se acaba de mostrar.
    if (!nuevo || arrancado.current) return;
    arrancado.current = true;
    void pedirAgenda();
    void pedirMp();
  }, [nuevo, pedirAgenda, pedirMp]);

  if (!destino) return null;
  const links = {
    reservas: linkConVia(destino.base, id, "link"),
    google: linkConVia(destino.base, id, "google"),
    qr: linkConVia(destino.base, id, "qr"),
  };
  const conSena = ficha.servicios.some((s) => s.sena > 0);

  return (
    <Marco>
      {destino.deprueba && <AvisoDePrueba base={destino.base} />}
      <header className="r-tarjeta px-5 py-5">
        <p className="r-estado r-estado-ok">{nuevo ? "Listo" : ficha.activo ? "Activo" : "Desactivado"}</p>
        <h1 className="titular mt-2 text-[28px] leading-[1.1] font-bold break-words">{ficha.nombre}</h1>
        <p className="mt-2 text-[15px] leading-snug text-(--r-texto-2)">
          {!ficha.activo
            ? "Está desactivado: su link de reservas no abre hasta que lo vuelvas a activar."
            : turnera.estado !== "aprobada"
              ? "Todavía no ofrece turnos: falta aprobar su turnera. Esto es lo que se lleva el dueño."
              : conSena && !ficha.mp_conectado
              ? ficha.servicios.every((s) => s.sena > 0)
                ? "Todavía no toma turnos: todos sus servicios llevan seña. Empieza cuando conecte su Mercado Pago."
                : "Ya se pueden reservar los servicios sin seña. Los que tienen seña, cuando conecte su Mercado Pago."
              : "Ya toma turnos. Esto es lo que se lleva el dueño."}
        </p>
      </header>
      <PrimerosPasos negocioId={id} mpConectado={ficha.mp_conectado} />
      {ficha.avisos.map((a) => (
        <p key={a} role="status" className="r-aviso mt-4 bg-(--r-sena-fondo) text-(--r-sena)">
          {a}
        </p>
      ))}

      <Bloque titulo="Su turnera" ayuda="Los días y los horarios en que atiende.">
        <p className={`r-estado ${TURNERA[turnera.estado].clase}`}>{TURNERA[turnera.estado].chip}</p>
        <p className="mt-2 text-[15px] leading-snug">{TURNERA[turnera.estado].texto}</p>
        {turnera.estado !== "aprobada" && (
          <button type="button" className={`${BOTON_SECUNDARIO} mt-3`} disabled={turnera.pidiendo} onClick={() => void aprobarLaTurnera()}>
            {turnera.pidiendo ? "Aprobando…" : "Aprobar la turnera"}
          </button>
        )}
        <Falla texto={turnera.falla ?? null} />
        <p>
          {/* En esta misma pestaña: «Mis horarios» entra con la clave del panel que quedó guardada acá. */}
          <a className="r-enlace" href={`/reservar/agenda/horarios/?n=${encodeURIComponent(id)}`}>
            Mis horarios (ver y cambiar)
          </a>
        </p>
      </Bloque>

      <Bloque titulo="Su link de reservas" ayuda="Para la bio de Instagram, WhatsApp o donde quiera.">
        <Texto>{links.reservas}</Texto>
        <Copiar texto={links.reservas} que="el link de reservas" />
      </Bloque>

      <Bloque titulo="Su código QR" ayuda="Para el mostrador o la vidriera.">
        {qr && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={qr}
            alt={`Código QR que lleva a ${linkParaLeer(links.qr)}`}
            className="mx-auto block aspect-square w-full max-w-[220px] rounded-2xl border border-(--r-borde) bg-white p-2"
          />
        )}
        <div className="mt-4 grid gap-2 sm:grid-cols-2">
          <Copiar texto={links.qr} que="el link del QR" />
          <button
            type="button"
            className={BOTON_SECUNDARIO}
            onClick={async () => descargar(`qr-reservas-${id}.png`, await qrEnPng(links.qr))}
          >
            <IconoDescargar className="size-5" />
            Descargar el QR
          </button>
        </div>
        <a
          className="r-enlace mt-2"
          href={`/reservar/compartir/?n=${encodeURIComponent(id)}`}
          target="_blank"
          rel="noopener noreferrer"
        >
          Cartel, historia y más links
        </a>
      </Bloque>

      <Bloque titulo="El link privado de su agenda" ayuda="Solo para el dueño: con este link entra a su agenda sin clave.">
        {agenda.link ? (
          <>
            <Texto>{agenda.link}</Texto>
            <Copiar texto={agenda.link} que="el link privado de la agenda" />
            <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
              Copialo ahora: no se vuelve a mostrar. Si se pierde o se filtra, se cambia y el anterior deja de andar.
            </p>
          </>
        ) : (
          <>
            {!nuevo && (
              <p className="mb-3 text-[15px] leading-snug">
                {ficha.tiene_link
                  ? "Ya tiene un link y no se puede volver a ver. Si lo perdió, sacá uno nuevo: el anterior deja de andar al instante."
                  : "Todavía no tiene link."}
              </p>
            )}
            <button
              type="button"
              className={BOTON_SECUNDARIO}
              disabled={agenda.pidiendo}
              onClick={() => {
                if (!ficha.tiene_link || window.confirm("¿Cambiar el link? El que tiene hoy el dueño deja de andar al instante."))
                  void pedirAgenda();
              }}
            >
              {agenda.pidiendo ? "Sacando el link…" : ficha.tiene_link ? "Cambiar el link" : "Sacar el link"}
            </button>
          </>
        )}
        <Falla texto={agenda.falla ?? null} />
      </Bloque>

      <Bloque
        titulo="Conectar su Mercado Pago"
        ayuda="Lo abre el dueño en su celular, entra a su cuenta y acepta. La seña le llega a él."
      >
        {ficha.mp_conectado && <p className="r-estado r-estado-ok mb-3">Ya está conectado</p>}
        {mp.link && (
          <>
            <Texto>{mp.link}</Texto>
            <Copiar texto={mp.link} que="el link para conectar Mercado Pago" />
            <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
              Vence a las {mp.vence} y sirve una sola vez. Si vence, pedí otro.
            </p>
          </>
        )}
        {mp.falla && PARA_EL_EQUIPO.test(mp.falla) ? (
          <>
            <p role="status" className="r-aviso bg-(--r-neutro-fondo) text-(--r-neutro)">
              Mercado Pago todavía no está habilitado. Lo demás ya funciona: se puede conectar después.
            </p>
            <details>
              <summary className="r-enlace cursor-pointer text-[15px]">Por qué (para el equipo de Aparecé)</summary>
              <p className="pb-2 text-[14px] leading-snug break-words text-(--r-texto-2)">{mp.falla}</p>
            </details>
          </>
        ) : (
          <Falla texto={mp.falla ?? null} />
        )}
        <button type="button" className={`${BOTON_SECUNDARIO} mt-3`} disabled={mp.pidiendo} onClick={() => void pedirMp()}>
          {mp.pidiendo ? "Pidiendo el link…" : mp.link ? "Pedir otro" : mp.falla ? "Probar de nuevo" : "Pedir el link"}
        </button>
      </Bloque>

      <GoogleCalendar clave={clave} negocioId={id} alFallar={alFallar} />

      <Bloque titulo="Para Google" ayuda="El link de reservas, marcado para saber quién llega desde Google.">
        <Texto>{links.google}</Texto>
        <Copiar texto={links.google} que="el link para Google" />
        <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
          Pegalo en su Perfil de Negocio de Google, en «Enlaces de citas» (según el rubro, Google lo muestra como
          «Reservas»), y guardá.
        </p>
      </Bloque>

      <button type="button" className={`${BOTON_PRINCIPAL} mt-6`} onClick={alVolver}>
        Volver a los negocios
      </button>
    </Marco>
  );
}
