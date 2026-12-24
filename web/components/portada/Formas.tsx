// «Tres formas de reservar»: el link, el QR y la IA, cada una con su ilustración en HTML y SVG.
// El QR es de verdad: abre el Consultorio Demo (lib/reservas.ts). Sin RESERVAS_WEB_URL no se dibuja ninguno.
import { LINK_CONSULTORIO_DEMO, QR_CONSULTORIO_DEMO } from "@/lib/reservas";

const MARCO = "relative mb-[14px] h-[410px] overflow-hidden rounded-[30px]";

function Forma({ titulo, children, dibujo }: { titulo: string; children: React.ReactNode; dibujo: React.ReactNode }) {
  return (
    // En tablet tres columnas quedan apretadas: cada forma va en una fila, con el dibujo a la izquierda.
    <div className="grid content-start gap-2 min-[640px]:max-[959px]:grid-cols-[320px_1fr] min-[640px]:max-[959px]:items-center min-[640px]:max-[959px]:gap-x-8">
      {dibujo}
      <div className="grid content-start gap-2">
        <h3 className="p-h3">{titulo}</h3>
        <p className="m-0 text-tinta-2">{children}</p>
      </div>
    </div>
  );
}

export function Formas() {
  return (
    <div className="mt-[clamp(36px,4.6vw,62px)] grid gap-x-6 gap-y-11 max-[959px]:gap-y-8 min-[960px]:grid-cols-3">
      <Forma
        titulo="Un link para Instagram y WhatsApp"
        dibujo={
          <div className={`${MARCO} bg-[#d9c8fb]`} role="img" aria-label="La página de reservas del Consultorio Demo, con el botón «Reservá tu turno»">
            <div className="absolute top-[46px] left-1/2 box-border h-[400px] w-[min(300px,84%)] -translate-x-1/2 rounded-t-[26px] bg-white p-6 text-[16px] leading-[1.4] shadow-[0_24px_50px_-12px_rgba(76,29,149,0.45)]">
              <div className="grid size-[70px] place-items-center rounded-full bg-marca text-[24px] font-[750] text-white">CD</div>
              <div className="mt-[14px] font-bold">Consultorio Demo</div>
              <div className="text-tinta-2">Odontología en Palermo</div>
              <div className="mt-4 rounded-[14px] bg-marca-claro px-[14px] py-[13px] font-bold text-marca shadow-[0_0_0_4px_var(--color-coral)]">
                Reservá tu turno
              </div>
              <div className="mx-[-24px] mt-[22px] grid grid-cols-3 gap-1">
                <div className="h-[100px] bg-[#e6def5]" />
                <div className="h-[100px] bg-[#d3c4ef]" />
                <div className="h-[100px] bg-[#e6def5]" />
              </div>
            </div>
          </div>
        }
      >
        Lo pegás en tu perfil o en una respuesta. Tu paciente elige servicio, día y hora.
      </Forma>

      <Forma
        titulo="Un QR para el mostrador"
        dibujo={
          <div className={`${MARCO} bg-coral`}>
            <div className="absolute inset-x-0 bottom-0 h-[74px] bg-[#ffe3da]" />
            <div className="absolute bottom-[66px] left-1/2 ml-[-131px] h-4 w-[262px] rounded-[5px] bg-tinta" />
            <div className="absolute bottom-[82px] left-1/2 box-border w-[216px] -translate-x-1/2 rounded-t-2xl bg-white p-5 text-center text-[19px] leading-[1.2] font-[750] text-tinta shadow-[16px_0_0_#d94a2b]">
              Sacá tu próximo turno
              {QR_CONSULTORIO_DEMO && LINK_CONSULTORIO_DEMO ? (
                <>
                  <svg
                    viewBox={`0 0 ${QR_CONSULTORIO_DEMO.lado} ${QR_CONSULTORIO_DEMO.lado}`}
                    role="img"
                    aria-label="Código QR que abre el Consultorio Demo, para probar una reserva"
                    shapeRendering="crispEdges"
                    data-qr={LINK_CONSULTORIO_DEMO}
                    className="mx-auto mt-[14px] mb-3 block w-[150px]"
                  >
                    <path fill="#1c1530" d={QR_CONSULTORIO_DEMO.trazo} />
                  </svg>
                  <div className="text-[14px] font-medium text-tinta-2">Apuntá con la cámara</div>
                </>
              ) : (
                // Sin la dirección de las reservas no hay QR: en su lugar va la marca, que no parece un código.
                <svg viewBox="0 0 64 64" aria-hidden="true" className="mx-auto mt-[22px] mb-[18px] block w-[112px]">
                  <path d="M16 0H48A16 16 0 0 1 64 16V48A16 16 0 0 1 48 64H16A16 16 0 0 1 0 48V16A16 16 0 0 1 16 0Z" fill="#5b21b6" />
                  <path d="M32 54C32 54 17 39.5 17 28.5A15 15 0 1 1 47 28.5C47 39.5 32 54 32 54Z" fill="#ffffff" />
                  <path d="M32 19.5Q33.3 27.2 41 28.5Q33.3 29.8 32 37.5Q30.7 29.8 23 28.5Q30.7 27.2 32 19.5Z" fill="#5b21b6" />
                </svg>
              )}
            </div>
          </div>
        }
      >
        Lo imprimís y lo dejás en la recepción. El próximo control queda agendado antes de irse.
      </Forma>

      <Forma
        titulo="Su asistente de IA"
        dibujo={
          <div className={`${MARCO} bg-tinta`}>
            <div className="absolute inset-0 box-border flex flex-col justify-center gap-[14px] px-6 py-7 text-[17px] leading-[1.4]">
              <p className="p-globo p-globo-mio">Buscame turno para una limpieza dental en Palermo</p>
              <p className="p-globo">Consultorio Demo tiene lugar el miércoles a las 10:00. ¿Te lo reservo?</p>
              <p className="p-globo p-globo-mio">Dale, a nombre de Lucía</p>
            </div>
          </div>
        }
      >
        Lo pide hablando y la IA reserva en tu agenda. Hoy funciona con Claude, cuando la persona conecta Aparecé una vez.
      </Forma>
    </div>
  );
}
