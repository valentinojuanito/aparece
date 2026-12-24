import type { Metadata } from "next";
import { Marco } from "../_lib/ui";

// Privacidad de las reservas: solo lo que el código guarda de verdad (api/app/reservas/modelos.py, limites.py,
// metricas.py y web/app/reservar/_lib/api.ts). Si cambia lo que se guarda, cambia esta página. Vive adentro de
// /reservar (regla 6 del módulo: sus pantallas en web/app/reservar/ y web/app/turnos/), sin indexar como el resto.
export const metadata: Metadata = {
  title: "Privacidad de las reservas · Aparecé",
  description: "Qué datos se guardan cuando reservás un turno y para qué.",
  robots: { index: false, follow: false },
};

function Seccion({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <section className="r-tarjeta mt-4 p-5">
      <h2 className="text-[18px] font-bold text-(--r-texto)">{titulo}</h2>
      <div className="mt-2 space-y-2 text-[15px] leading-relaxed text-(--r-texto-2)">{children}</div>
    </section>
  );
}

export default function Privacidad() {
  return (
    <Marco>
      <p className="text-[14px] font-semibold uppercase tracking-wide text-(--r-marca)">Reservas</p>
      <h1 className="mt-1 text-[26px] leading-tight font-bold text-(--r-texto)">Privacidad de las reservas</h1>
      <p className="mt-2 text-[16px] leading-relaxed text-(--r-texto-2)">
        Cuando reservás un turno con Aparecé, esto es lo que se guarda y para qué. Nada más.
      </p>

      <Seccion titulo="Lo que dejás al reservar">
        <ul className="list-disc space-y-1.5 pl-5">
          <li>Tu nombre y tu teléfono.</li>
          <li>Tu email, solo si lo escribís.</li>
          <li>El servicio, el día y el horario, el estado del turno y por dónde llegó la reserva (esta página o un
            asistente de IA).</li>
          <li>El precio y la seña del servicio en ese momento.</li>
        </ul>
        <p>
          No hay ningún lugar para contar el motivo de la consulta ni nada de salud, y no lo pedimos nunca.
        </p>
        <p>
          Se usan para tu turno: reservarlo, mostrártelo y, si dejaste email, mandarte la confirmación.
        </p>
        <p>
          Al negocio le llega un mail con tu nombre y, si lo dejaste, tu email cuando el turno queda confirmado y si
          se cancela: los necesita para atenderte y para avisarte si cambia algo. Tu teléfono no va en ningún mail al
          negocio.
        </p>
        <p>
          Tu teléfono lo ve el negocio en su agenda privada de Aparecé, de a un turno por vez y solo cuando lo pide
          («Ver teléfono»): desde que tu turno queda confirmado, o si pagaste una seña y el turno no se pudo dar. En
          la lista de esa agenda, la que el negocio mira en el mostrador, se ve solo la inicial de tu nombre.
        </p>
        <p>
          Para recordarte el turno, el negocio puede abrir WhatsApp con tu nombre y tu teléfono y escribirte desde su
          celular. Guardamos cuándo lo abrió, no el mensaje.
        </p>
      </Seccion>

      <Seccion titulo="Si el negocio usa Google Calendar">
        <p>
          Algunos negocios conectan su Google Calendar para no dar dos veces el mismo horario. En ese caso tu turno
          se anota en su calendario con el servicio, el día, el horario y el número de reserva. No va tu nombre, tu
          teléfono, tu email ni ningún otro dato tuyo.
        </p>
        <p>
          Del calendario del negocio, Aparecé mira solo si un horario está libre u ocupado: no lee de qué es cada
          evento, con quién ni sus notas, y no guarda nada de eso. Los turnos los anota en un calendario aparte,
          «Turnos de Aparecé», que es el único que puede cambiar. El permiso del negocio se guarda cifrado, se usa
          solo para esto y no se le pasa a nadie. El negocio lo puede quitar cuando quiera, desde su cuenta de Google
          o pidiéndoselo a Aparecé.
        </p>
      </Seccion>

      <Seccion titulo="La lista de espera">
        <p>
          Si no hay turno y te anotás en la lista de espera de un negocio, guardamos tu nombre, tu email y, si lo
          dejás, tu teléfono, junto con el servicio y los días que pediste. Tampoco ahí hay lugar para el motivo de la
          consulta.
        </p>
        <p>
          Se usan para mandarte un mail en el que confirmás que ese email es tuyo y, después, para avisarte si se libera un
          turno esos días. Si no confirmás en 24 horas no quedás en la lista, y esos datos se borran. El negocio no ve tus datos mientras esperás:
          le llegan recién si tomás un turno, y solo para ese turno. Podés salir de la lista cuando quieras, con el
          link que va en cada mail de la lista.
        </p>
      </Seccion>

      <Seccion titulo="La seña">
        <p>
          Si el servicio pide seña, la pagás en Mercado Pago, en la cuenta del negocio. La plata no pasa por
          Aparecé y nunca vemos tu tarjeta ni tu cuenta.
        </p>
        <p>Guardamos el monto, el estado del pago y el número de operación de Mercado Pago, para confirmar el turno.</p>
      </Seccion>

      <Seccion titulo="El link para ver y cancelar">
        <p>
          El código del link va después de «#»: esa parte no viaja en la dirección, así que no queda en los registros
          de los servidores. La página lo manda a Aparecé solo para mostrarte o cancelar tu turno, y en la base queda
          una huella que no se puede dar vuelta, nunca el código. Deja de valer cuando termina el turno.
        </p>
      </Seccion>

      <Seccion titulo="En tu celular o tu compu">
        <ul className="list-disc space-y-1.5 pl-5">
          <li>
            El navegador guarda el código de los turnos que reservaste desde ahí, para que puedas volver a verlos.
            Cuando el turno terminó, se borra la próxima vez que abrís la página de reservas o la de tu turno.
          </li>
          <li>Si abrís el link de un mail, el código queda solo en esa pestaña.</li>
          <li>El teléfono que escribís para ver un turno no se guarda: se olvida al cerrar la página.</li>
          <li>
            En el buscador de turnos, lo que escribís y los filtros que elegís se usan para esa búsqueda y no se guardan.
            Si elegís «Cerca de mí», el navegador te pide permiso y nos manda tu ubicación redondeada a unos 100 metros,
            solo para calcular la distancia a cada negocio: tampoco se guarda.
          </li>
          <li>No usamos cookies de publicidad ni herramientas que te sigan de una página a otra.</li>
        </ul>
      </Seccion>

      <Seccion titulo="Lo que contamos sin saber quién sos">
        <p>
          Contamos cuántas veces por día se abre la página de reservas de cada negocio y cuántas veces salió cada
          negocio en una búsqueda: solo el número, sin tu IP, tu teléfono, lo que buscaste ni nada tuyo.
        </p>
        <p>
          Para frenar abusos, el servidor cuenta los pedidos por minuto de cada conexión. Esa cuenta vive en memoria y
          no se guarda en la base. Como cualquier sitio, el servidor lleva además un registro técnico de los pedidos.
        </p>
      </Seccion>

      <Seccion titulo="Cuánto tiempo se guardan">
        <p>
          Tu nombre, tu teléfono y tu email se borran solos 12 meses después del turno: desde ese momento el negocio
          tampoco puede ver tu teléfono en su agenda. La reserva queda, sin ningún dato tuyo, para que el negocio sepa
          cuántos turnos tuvo.
        </p>
        <p>
          Lo que dejaste en una lista de espera se borra igual: 12 meses después del último día que habías pedido. Si no
          confirmaste tu email, se borra al vencer ese link, a las 24 horas.
        </p>
        <p>
          Los mails del turno (el tuyo, si dejaste email, y el que le avisa al negocio) los manda un proveedor de mails
          (Resend), que guarda una copia de cada mensaje según su propio plazo (hoy, 30 días), no el nuestro. El mail
          que recibió el negocio (con tu nombre y, si lo dejaste, tu email; sin tu teléfono) queda en la casilla del
          negocio: ese no lo podemos borrar nosotros.
        </p>
        <p>
          Hacemos copias de respaldo de la base, que pueden tener tus datos un tiempo más: las viejas se borran a mano.
        </p>
        <p>
          Lo de la seña (el monto, la fecha y el número de operación de Mercado Pago) se guarda más tiempo, porque el
          negocio lo necesita para sus cuentas. No tiene datos tuyos.
        </p>
        <p>Si querés que se borren antes o cancelar un turno sin el link, comunicate con el negocio que te dio el turno.</p>
      </Seccion>

      <Seccion titulo="Dónde se guardan">
        <p>
          Aparecé usa servicios de otras empresas para funcionar, y tus datos pasan por ellos solo para eso: el
          servidor está en Render, la base de datos en Neon y los mails salen por Resend, los tres en Estados Unidos.
          Las conexiones pasan por Cloudflare.
        </p>
      </Seccion>
    </Marco>
  );
}
