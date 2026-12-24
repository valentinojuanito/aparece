import { useCallback, useEffect, useState } from "react";
import { Bloque, Copiar, Texto } from "../../../reservar/_lib/copiar";
import { BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, Falla } from "../../../reservar/_lib/ui";
import { pedir } from "../_lib/panel";

type Elegido = { recurso_id: string | null; calendario: string };
type Estado = {
  disponible: boolean;
  puede_conectar: boolean;
  conectado: boolean;
  en_uso: boolean;
  elegidos: Elegido[];
  sin_calendario: string[];
  avisos: boolean;
  pausa: "sin_permiso" | "sin_respuesta" | null;
};
type Calendarios = {
  calendarios: { id: string; nombre: string; principal: boolean }[];
  recursos: { id: string; nombre: string }[];
  elegidos: Elegido[];
};

const PAUSA = {
  sin_permiso:
    "Las reservas online están en pausa: Google ya no le da permiso a Aparecé en esa cuenta. Pedí el link de nuevo y pasáselo al dueño.",
  sin_respuesta:
    "Las reservas online están en pausa: Google no responde. Sale sola de la pausa cuando vuelva; si sigue así unas horas, desconectá para volver a la agenda propia.",
};

// «Conectar Google Calendar»: el dueño da el permiso con un link (como con Mercado Pago) y después acá se elige qué
// calendario dice si está ocupado: uno para todo el negocio o uno por profesional. Si la API no tiene cargadas las
// variables de Google (o es una versión anterior, que no tiene la ruta), este bloque no se muestra.
export function GoogleCalendar({
  clave,
  negocioId,
  alFallar,
}: {
  clave: string;
  negocioId: string;
  alFallar: (e: unknown) => string;
}) {
  const ruta = `/negocios/${encodeURIComponent(negocioId)}/agenda/google`;
  const [estado, setEstado] = useState<Estado | null>(null);
  const [link, setLink] = useState<{ link?: string; vence?: string }>({});
  const [lista, setLista] = useState<Calendarios | null>(null);
  const [modo, setModo] = useState<"uno" | "cada-uno">("uno");
  const [uno, setUno] = useState("");
  const [porRecurso, setPorRecurso] = useState<Record<string, string>>({});
  const [ocupado, setOcupado] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);

  // Al entrar: sin la ruta o sin poder leerla, no se muestra nada.
  const mirar = useCallback(async () => {
    try {
      setEstado(await pedir<Estado>(clave, ruta));
    } catch {
      setEstado(null);
    }
  }, [clave, ruta]);

  useEffect(() => {
    void mirar();
  }, [mirar]);

  const hacer = useCallback(
    async (que: () => Promise<void>) => {
      setOcupado(true);
      setFalla(null);
      try {
        await que();
      } catch (e) {
        setFalla(alFallar(e));
      } finally {
        setOcupado(false);
      }
    },
    [alFallar],
  );

  if (!estado?.disponible) return null;

  // Después, si falla, queda lo que había en pantalla (el link incluido) y se dice qué pasó.
  const refrescar = () =>
    hacer(async () => {
      setEstado(await pedir<Estado>(clave, ruta));
    });

  // Con un solo profesional no hay nada que repartir: se guarda lo que muestra el único select.
  const unoSolo = modo === "uno" || (lista?.recursos.length ?? 0) <= 1;
  const sePuedeGuardar = unoSolo ? Boolean(uno) : Object.values(porRecurso).some(Boolean);

  const pedirLink = () =>
    hacer(async () => {
      const r = await pedir<{ link: string; vence: string }>(clave, `${ruta}/conexion`, "POST");
      setLink({ link: r.link, vence: r.vence.slice(11, 16) });
    });

  const verCalendarios = () =>
    hacer(async () => {
      const r = await pedir<Calendarios>(clave, `${ruta}/calendarios`);
      // Un calendario elegido que ya no está en la cuenta (lo borraron) no se arrastra: el select no lo podría mostrar.
      const estan = new Set(r.calendarios.map((c) => c.id));
      const general = r.elegidos.find((e) => e.recurso_id === null)?.calendario;
      setLista(r);
      setModo(r.elegidos.length > 0 && !general ? "cada-uno" : "uno");
      // Con un solo profesional se muestra un único select: arranca en el calendario que ya tenía ese profesional.
      const elDelUnico = r.recursos.length <= 1 ? r.elegidos.find((e) => estan.has(e.calendario))?.calendario : undefined;
      setUno(general && estan.has(general) ? general : (elDelUnico ?? r.calendarios[0]?.id ?? ""));
      setPorRecurso(
        Object.fromEntries(
          r.elegidos.flatMap((e) => (e.recurso_id && estan.has(e.calendario) ? [[e.recurso_id, e.calendario]] : [])),
        ),
      );
    });

  const guardar = () =>
    hacer(async () => {
      const elegidos = Object.fromEntries(Object.entries(porRecurso).filter(([, calendario]) => calendario));
      const cuerpo = unoSolo ? { calendario: uno } : { por_recurso: elegidos };
      setEstado(await pedir<Estado>(clave, `${ruta}/calendarios`, "PUT", cuerpo));
      setLista(null);
      setLink({});
    });

  const desconectar = () =>
    hacer(async () => {
      setEstado(await pedir<Estado>(clave, ruta, "DELETE"));
      setLista(null);
      setLink({});
    });


  return (
    <Bloque
      titulo="Conectar su Google Calendar"
      ayuda="Si el dueño lleva su agenda en Google Calendar: lo que tenga anotado ahí no se ofrece, y los turnos de Aparecé le aparecen en un calendario aparte."
    >
      {estado.en_uso ? (
        <p className="r-estado r-estado-ok mb-3">Conectado: sus horarios dependen de Google Calendar</p>
      ) : estado.conectado ? (
        <p role="status" className="r-aviso mb-3 bg-(--r-sena-fondo) text-(--r-sena)">
          El dueño ya dio el permiso. Falta elegir qué calendario se mira: hasta entonces sigue con la agenda de Aparecé.
        </p>
      ) : null}
      {estado.pausa && (
        <p role="alert" className="r-aviso mb-3 bg-(--r-error-fondo) text-(--r-error)">
          {PAUSA[estado.pausa]}
        </p>
      )}
      {estado.en_uso && estado.sin_calendario.length > 0 && (
        <p role="status" className="r-aviso mb-3 bg-(--r-sena-fondo) text-(--r-sena)">
          Sin calendario elegido, no se ofrecen turnos de: {estado.sin_calendario.join(", ")}. Los que ya tenían
          confirmados no se anotan en Google y quedan «para revisar».
        </p>
      )}
      {estado.en_uso && !estado.pausa && (
        <p className="mb-3 text-[14px] leading-snug text-(--r-texto-2)">
          {estado.avisos
            ? "Google avisa al momento cuando cambia un turno en el calendario de Aparecé."
            : "Los cambios hechos en Google se ven cada 5 minutos."}{" "}
          Si el dueño anota algo en su calendario, ese horario deja de ofrecerse en un minuto.
        </p>
      )}

      {!estado.puede_conectar ? (
        <p role="status" className="r-aviso bg-(--r-neutro-fondo) text-(--r-neutro)">
          Por ahora se conecta solo en el negocio de demostración y en los marcados «de prueba».
        </p>
      ) : (
        <>
          {link.link && (
            <>
              <Texto>{link.link}</Texto>
              <Copiar texto={link.link} que="el link para conectar Google Calendar" />
              <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
                Lo abre el dueño, entra con su cuenta de Google y acepta los tres permisos. Vence a las {link.vence} y
                sirve una sola vez. Cuando avise que aceptó, tocá «Ya dio el permiso».
              </p>
              <button type="button" className={`${BOTON_SECUNDARIO} mt-3`} disabled={ocupado} onClick={() => void refrescar()}>
                Ya dio el permiso
              </button>
            </>
          )}
          {!link.link && (
            <button type="button" className={BOTON_SECUNDARIO} disabled={ocupado} onClick={() => void pedirLink()}>
              {estado.conectado ? "Pedir el link de nuevo (otra cuenta, o venció el permiso)" : "Pedir el link"}
            </button>
          )}

          {estado.conectado && !lista && (
            <button
              type="button"
              className={`${estado.en_uso ? BOTON_SECUNDARIO : BOTON_PRINCIPAL} mt-3`}
              disabled={ocupado}
              onClick={() => void verCalendarios()}
            >
              {estado.en_uso ? "Cambiar qué calendario se mira" : "Elegir calendario"}
            </button>
          )}

          {lista && (
            <fieldset className="mt-4 border-0 p-0">
              <legend className="text-[15px] font-bold">¿Qué calendario dice si está ocupado?</legend>
              {lista.recursos.length > 1 && (
                <div className="mt-2 grid gap-2">
                  {(["uno", "cada-uno"] as const).map((m) => (
                    <label key={m} className="flex items-center gap-2 text-[15px]">
                      <input type="radio" name="modo-google" checked={modo === m} onChange={() => setModo(m)} />
                      {m === "uno" ? "Uno solo para todo el negocio" : "Uno por profesional"}
                    </label>
                  ))}
                </div>
              )}
              {unoSolo ? (
                <label className="mt-3 block text-[14px]">
                  Calendario
                  <select className={`${CAMPO} mt-1`} value={uno} onChange={(e) => setUno(e.target.value)}>
                    {lista.calendarios.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.nombre}
                        {c.principal ? " (principal)" : ""}
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                lista.recursos.map((r) => (
                  <label key={r.id} className="mt-3 block text-[14px]">
                    {r.nombre}
                    <select
                      className={`${CAMPO} mt-1`}
                      value={porRecurso[r.id] ?? ""}
                      onChange={(e) => setPorRecurso({ ...porRecurso, [r.id]: e.target.value })}
                    >
                      <option value="">Sin calendario (no se ofrece)</option>
                      {lista.calendarios.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.nombre}
                          {c.principal ? " (principal)" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                ))
              )}
              <button
                type="button"
                className={`${BOTON_PRINCIPAL} mt-4`}
                disabled={ocupado || !sePuedeGuardar}
                onClick={() => void guardar()}
              >
                {ocupado ? "Guardando…" : "Guardar"}
              </button>
            </fieldset>
          )}
        </>
      )}

      <Falla texto={falla} />

      {(estado.conectado || estado.en_uso) && (
        <button
          type="button"
          className="r-enlace mt-4"
          disabled={ocupado}
          onClick={() => {
            if (
              window.confirm(
                "¿Desconectar Google Calendar? El negocio vuelve a la agenda de Aparecé. Los turnos siguen en pie y lo anotado en su Google no se borra.",
              )
            )
              void desconectar();
          }}
        >
          Desconectar Google Calendar
        </button>
      )}
    </Bloque>
  );
}
