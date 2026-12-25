"use client";

// El inicio de la portada. La agenda de la semana es la fachada de un edificio de noche: cada ventana es un horario y
// las prendidas son turnos. Cada dos segundos se prende una y se apaga la más vieja: siempre hay 17, a propósito, para
// no insinuar que la agenda se llena. Al bajar, la ventana del miércoles a las 10:00 crece hasta llenar la pantalla.
// Es un dibujo con datos inventados (lo dice el texto de abajo): no llama a la API. El primer estado ya viene en el
// HTML; acá solo está lo que se mueve.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { QUIETO, useConsulta, useReloj } from "./movimiento";

const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"];
const HORAS = ["09:00", "10:00", "11:00", "12:00", "15:00", "16:00", "17:00", "18:00"];
/** El miércoles a las 10:00 («día-hora»): siempre prendida y en coral. Es la ventana que crece al bajar. */
const META = "2-1";
/** En el celular se ven tres días (martes, miércoles y jueves) y los horarios desde las 10:00: así la ventana coral
 * queda arriba, a la vista. El resto solo se dibuja en la compu. */
const soloEnCompu = (dia: number, hora = 1) => dia === 0 || dia > 3 || hora === 0;

type Luz = { id: string; color: 1 | 2 | 3; turno: string };
const luz = (id: string, color: 1 | 2 | 3, turno: string): Luz => ({ id, color, turno });

/** Las ventanas que se van turnando, en orden. Están prendidas PRENDIDAS seguidas; en cada paso se apaga la primera
 * y se prende la que sigue a la última, así que la cantidad no cambia nunca. */
const RONDA: Luz[] = [
  luz("0-0", 1, "Consulta, QR"),
  luz("1-1", 3, "Limpieza, Instagram"),
  luz("3-0", 2, "Control, Link"),
  luz("3-2", 1, "Consulta, WhatsApp"),
  luz("4-1", 1, "Limpieza, QR"),
  luz("5-0", 3, "Consulta, Claude"),
  luz("5-2", 2, "Limpieza, Link"),
  luz("0-2", 2, "Control, Instagram"),
  luz("1-3", 1, "Consulta, Link"),
  luz("4-3", 3, "Limpieza, QR"),
  luz("2-5", 1, "Consulta, Link"),
  luz("0-6", 2, "Control, QR"),
  luz("3-5", 3, "Limpieza, Link"),
  luz("5-6", 1, "Consulta, QR"),
  luz("1-2", 1, "Consulta, QR"),
  luz("0-3", 2, "Control, WhatsApp"),
  luz("3-1", 3, "Limpieza, Link"),
  luz("4-2", 1, "Consulta, Claude"),
  luz("2-3", 2, "Limpieza, QR"),
  luz("5-1", 3, "Control, Instagram"),
  luz("1-0", 1, "Limpieza, Link"),
  luz("3-3", 2, "Consulta, Claude"),
  luz("4-0", 3, "Control, QR"),
  luz("0-1", 1, "Limpieza, WhatsApp"),
  luz("5-3", 2, "Consulta, Link"),
  luz("2-2", 3, "Control, Instagram"),
];
/** Con la del miércoles a las 10:00, 17. */
const PRENDIDAS = 16;
const CADA = 2200;

/** Sin zoom: con «reducir movimiento» y en un celular acostado, que no tiene alto para la parte fija.
 * Las mismas condiciones están en portada.css, que además lo deja así cuando no hay JavaScript. */
const SIN_ZOOM = `${QUIETO}, (max-height: 599px) and (orientation: landscape)`;

const entre0y1 = (x: number) => Math.max(0, Math.min(1, x));

export function Inicio({ barra, children }: { barra: ReactNode; children: ReactNode }) {
  const [pasos, setPasos] = useState(0);
  const quieto = useConsulta(QUIETO);
  const sinZoom = useConsulta(SIN_ZOOM);
  const inicio = useRef<HTMLElement>(null);
  const fija = useRef<HTMLDivElement>(null);
  const fachada = useRef<HTMLDivElement>(null);
  const texto = useRef<HTMLDivElement>(null);
  const capa = useRef<HTMLDivElement>(null);
  const numero = useRef<HTMLSpanElement>(null);
  /** La capa coral ya tapa la fachada: no hace falta seguir prendiendo ventanas. */
  const tapada = useRef(false);

  useReloj(fija, !quieto, CADA, () => {
    if (!tapada.current) setPasos((n) => n + 1);
  });

  // El zoom. Las medidas se toman al cargar y al cambiar el tamaño, nunca en cada cuadro; al bajar solo cambian
  // transform y opacity, dentro de requestAnimationFrame. El scroll no pasa por el estado de React.
  useEffect(() => {
    const [hero, marco, fach, txt, ov, num] = [inicio.current, fija.current, fachada.current, texto.current, capa.current, numero.current];
    const meta = fach?.querySelector<HTMLElement>("[data-meta]");
    const letra = meta?.querySelector<HTMLElement>(".p-ini-letra");
    const barraDelMenu = marco?.querySelector(".p-ini-barra");
    if (!hero || !marco || !fach || !txt || !ov || !num || !meta) return;

    let medidas: { arriba: number; largo: number; dx: number; dy: number; escala: number } | null = null;
    let pedido = 0;
    let vivo = true;
    /** El tamaño de la parte fija en la última medida. */
    let medido = "";
    const tamano = () => `${marco.offsetWidth}x${marco.offsetHeight}`;

    // El texto, cuando se desvanece, tampoco agarra el foco. Si el foco estaba ahí, se pierde: se anota dónde estaba
    // y, al volver a verse, se le devuelve, salvo que la persona ya lo haya llevado a otro lado.
    let conFoco: HTMLElement | null = null;
    let menuTapado = false;
    const esconder = (parte: HTMLElement, si: boolean) => {
      if (parte.inert === si) return;
      const activo = document.activeElement;
      if (si && activo instanceof HTMLElement && parte.contains(activo)) conFoco = activo;
      parte.inert = si;
      if (!si && conFoco && parte.contains(conFoco) && !conFoco.closest("[inert]")) {
        const volver = conFoco;
        conFoco = null;
        if (document.activeElement === document.body) volver.focus({ preventScroll: true });
      }
    };
    const olvidarElFoco = () => {
      conFoco = null;
    };
    // El menú, cuando lo tapa la capa coral, sigue en el recorrido de Tab y en el lector de pantalla: si recibe el
    // foco, la página vuelve al principio del inicio, donde se ve.
    const alEnfocar = (e: FocusEvent) => {
      conFoco = null;
      if (menuTapado && medidas && e.target instanceof Node && barraDelMenu?.contains(e.target)) {
        window.scrollTo({ top: medidas.arriba });
      }
    };

    const soltar = () => {
      medidas = null;
      medido = "";
      tapada.current = false;
      fach.style.transform = fach.style.transformOrigin = fach.style.willChange = "";
      delete fach.dataset.lejos;
      txt.style.opacity = txt.style.transform = "";
      esconder(txt, false);
      conFoco = null;
      menuTapado = false;
      ov.style.opacity = "";
      num.style.fontSize = num.style.transform = "";
      if (letra) letra.style.left = letra.style.top = "";
    };

    const cuadro = () => {
      pedido = 0;
      if (!medidas) return;
      const p = entre0y1((window.scrollY - medidas.arriba) / Math.max(1, medidas.largo));
      const q = entre0y1(p / 0.74);
      const z = q * q * (3 - 2 * q);
      const m = 1 - (1 - z) * (1 - z);
      fach.style.willChange = p > 0 && p < 1 ? "transform" : "auto";
      fach.style.transform = `translate(${medidas.dx * m}px,${medidas.dy * m}px) scale(${Math.pow(medidas.escala, z)})`;
      // De lejos, los renglones chicos de cada ventana no se leen: se esconden mientras dura el zoom.
      if (z > 0.03) fach.dataset.lejos = "";
      else delete fach.dataset.lejos;
      txt.style.opacity = String(entre0y1(1 - z * 4));
      txt.style.transform = `translateY(${-z * 160}px)`;
      esconder(txt, z > 0.2);
      // La ventana agrandada se ve borrosa: al final la tapa la capa coral, con el 10:00 del mismo tamaño y en el mismo lugar.
      const tapa = entre0y1((p - 0.7) / 0.08);
      ov.style.opacity = String(tapa);
      tapada.current = tapa === 1;
      menuTapado = tapa >= 0.5;
    };

    const medir = () => {
      if (!vivo) return;
      delete hero.dataset.apretado;
      if (sinZoom) return soltar();
      // Se mide con todo en su lugar, sin el zoom puesto; cuadro() lo vuelve a poner. Con decimales: un píxel de error
      // en el centro de la ventana, agrandado doce veces, descoloca el final.
      fach.style.transform = txt.style.transform = "";
      // Si el texto no entra debajo de la barra (una pantalla muy chica, o la letra agrandada), no hay parte fija que
      // valga: el inicio queda sin zoom, como con «reducir movimiento», y se lee entero.
      const primero = txt.firstElementChild;
      if (primero && barraDelMenu && primero.getBoundingClientRect().top < barraDelMenu.getBoundingClientRect().bottom + 6) {
        hero.dataset.apretado = "";
        soltar();
        medido = tamano();
        return;
      }
      medido = tamano();
      const pantalla = marco.getBoundingClientRect();
      const ancho = pantalla.width;
      const alto = pantalla.height;
      const renglon = (de: HTMLElement) => de.querySelector(".p-ini-renglon")?.getBoundingClientRect() ?? de.getBoundingClientRect();

      // El 10:00 de la capa coral tiene que caer justo sobre el de la ventana agrandada, y no alcanza con centrar los
      // dos. El navegador dibuja la letra chica en píxeles enteros: si su lugar da con decimales, la corre hasta medio
      // píxel, que agrandado doce veces se nota. Entonces el 10:00 de la ventana se acomoda antes en un píxel entero...
      if (letra) {
        letra.style.left = letra.style.top = "";
        const rango = document.createRange();
        rango.selectNodeContents(letra.firstChild ?? letra);
        const [donde, origen] = [rango.getBoundingClientRect(), fach.getBoundingClientRect()];
        letra.style.left = `${Math.round(donde.left - origen.left) - (donde.left - origen.left)}px`;
        letra.style.top = `${Math.round(donde.top - origen.top) - (donde.top - origen.top)}px`;
      }
      const ventana = meta.getBoundingClientRect();
      const chico = renglon(meta);
      const origen = fach.getBoundingClientRect();
      const x = ventana.left + ventana.width / 2 - origen.left;
      const y = ventana.top + ventana.height / 2 - origen.top;
      // La ventana crece hasta tapar la pantalla, pero no tanto que el 10:00 se salga por los costados.
      const anchoLetra = letra?.getBoundingClientRect().width || ventana.width;
      const escala = Math.min(Math.max(alto / ventana.height, ancho / ventana.width) * 1.08, (ancho * 0.94) / anchoLetra);
      medidas = {
        arriba: hero.offsetTop,
        largo: hero.offsetHeight - alto,
        dx: pantalla.left + ancho / 2 - (ventana.left + ventana.width / 2),
        dy: pantalla.top + alto / 2 - (ventana.top + ventana.height / 2),
        escala,
      };
      fach.style.transformOrigin = `${x}px ${y}px`;

      // ...y el de la capa es esa misma letra chica, agrandada con la misma escala: no una letra grande. Así las dos
      // se arman igual en cualquier navegador (con la letra chica, algunos redondean el ancho de cada número, y una
      // letra grande aparte quedaba hasta 13 px corrida). Después se corre hasta que los dos renglones terminan y
      // apoyan en el mismo punto (la marca «p-ini-renglon», al final de cada uno).
      const agrandar = `translateY(-50%) scale(${escala})`;
      num.style.fontSize = getComputedStyle(meta).fontSize;
      num.style.transform = agrandar;
      const lienzo = ov.getBoundingClientRect();
      const grande = renglon(num);
      const corrX = (chico.left - ventana.left - ventana.width / 2) * escala - (grande.left - lienzo.left - lienzo.width / 2);
      const corrY = (chico.bottom - ventana.top - ventana.height / 2) * escala - (grande.bottom - lienzo.top - lienzo.height / 2);
      num.style.transform = `translate(${corrX}px, ${corrY}px) ${agrandar}`;
      cuadro();
    };

    const alBajar = () => {
      if (!pedido) pedido = requestAnimationFrame(cuadro);
    };
    window.addEventListener("scroll", alBajar, { passive: true });
    // En el celular, «resize» también salta cuando la barra del navegador se esconde al bajar. La parte fija no cambia
    // con eso (mide lvh): si mide lo mismo, no se vuelve a medir en medio de la bajada.
    const alCambiarElTamano = () => {
      if (sinZoom || tamano() !== medido) medir();
    };
    window.addEventListener("resize", alCambiarElTamano);
    document.addEventListener("focusin", alEnfocar);
    document.addEventListener("pointerdown", olvidarElFoco);
    // Con la letra ya cargada, las medidas son las definitivas.
    document.fonts?.ready.then(medir);
    medir();
    return () => {
      vivo = false;
      window.removeEventListener("scroll", alBajar);
      window.removeEventListener("resize", alCambiarElTamano);
      document.removeEventListener("focusin", alEnfocar);
      document.removeEventListener("pointerdown", olvidarElFoco);
      cancelAnimationFrame(pedido);
      delete hero.dataset.apretado;
      soltar();
    };
  }, [sinZoom]);

  const desde = pasos % RONDA.length;
  const prendidas = new Map<string, Luz>();
  for (let i = 0; i < PRENDIDAS; i++) {
    const l = RONDA[(desde + i) % RONDA.length];
    prendidas.set(l.id, l);
  }
  const nueva = pasos > 0 ? RONDA[(desde + PRENDIDAS - 1) % RONDA.length].id : "";

  return (
    <header ref={inicio} className="p-ini p-oscuro">
      <div ref={fija} className="p-ini-fija">
        <div className="p-ini-vista">
          {barra}
          {/* Las ventanas son un adorno: no se tocan, no agarran el foco y los lectores de pantalla las saltean. */}
          <div ref={fachada} className="p-ini-fach" aria-hidden="true">
            {DIAS.map((dia, d) => (
              <div key={dia} className={`p-ini-dia${soloEnCompu(d) ? " p-ini-compu" : ""}`}>
                {dia}
              </div>
            ))}
            {HORAS.map((hora, h) =>
              DIAS.map((dia, d) => {
                const id = `${d}-${h}`;
                const l = prendidas.get(id);
                const color = id === META ? 4 : (l?.color ?? 0);
                return (
                  <div
                    key={id}
                    data-meta={id === META ? "" : undefined}
                    className={`p-ini-v p-ini-v${color}${id === nueva ? " p-ini-nueva" : ""}${soloEnCompu(d, h) ? " p-ini-compu" : ""}`}
                  >
                    {id === META ? (
                      <span className="p-ini-letra">
                        {hora}
                        <i className="p-ini-renglon" />
                      </span>
                    ) : (
                      hora
                    )}
                    <span className="p-ini-s">{id === META ? "Limpieza, Link" : (l?.turno ?? "")}</span>
                  </div>
                );
              }),
            )}
          </div>
          <div ref={texto} className="p-ini-txt">
            {children}
          </div>
        </div>
        <div ref={capa} className="p-ini-ov">
          <p className="p-ini-ov-arriba">Turno nuevo, miércoles 6 de enero. Limpieza con la Dra. Ana.</p>
          <span ref={numero} className="p-ini-num" aria-hidden="true">
            10:00
            <i className="p-ini-renglon" />
          </span>
          <p className="p-ini-frase">Entró a las 23:47, con el consultorio cerrado.</p>
        </div>
      </div>
    </header>
  );
}
