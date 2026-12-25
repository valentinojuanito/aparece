"""Los textos de los avisos: el mail en HTML y en texto plano, y los mismos datos sueltos para otros canales.

Todo lo que viene de afuera (el nombre de quien reservó, y lo que cargó el negocio: su nombre, el del servicio, la
dirección) pasa por limpiar (una línea, sin marcado) y por _sin_links, y en el HTML además por html.escape. Así un
nombre como «<b>Ana</b>» o «ana.com» llega como texto: sin etiquetas y sin que el programa de mail lo convierta en un
link. Solo los links que arma Aparecé son links.

Nunca va un dato de salud ni un texto libre (no hay de dónde sacarlos: regla 3), y el asunto no lleva el servicio:
se ve en la notificación del teléfono sin abrir el mail.
"""

import html
from dataclasses import dataclass
from datetime import datetime, timedelta

from .canales import Mensaje
from .direccion import web_url
from .disponibilidad import DIAS_SEMANA
from .modelos import ZONA_HORARIA
from .textos import limpiar

# Un punto y una barra que se ven igual pero no arman un dominio ni una dirección («ana.com» o «http://ana» no se
# vuelven link en Gmail ni en el teléfono).
_PUNTO = "\u2024"
_BARRA = "\u2044"


# Los puntos y la barra «anchos» que un navegador también lee como punto o barra en una dirección.
_COMO_LINK = str.maketrans({".": _PUNTO, "\u3002": _PUNTO, "\uff0e": _PUNTO, "\uff61": _PUNTO, "/": _BARRA,
                            "\uff0f": _BARRA})


def _sin_links(texto: str | None, largo: int = 120) -> str:
    return limpiar(texto, largo).translate(_COMO_LINK)


def pesos(monto: int) -> str:
    """5000 → «$5.000»."""
    return f"${monto:,}".replace(",", ".")


def link_del_turno(reserva_id: str, codigo: str) -> str | None:
    """La pantalla para ver y cancelar. El código va después del «#»: el navegador no lo manda a ningún servidor (ni
    queda en el registro de accesos de nadie)."""
    base = web_url()
    return f"{base}/turnos/#r={reserva_id}&c={codigo}" if base else None


def link_para_ver(reserva_id: str) -> str | None:
    """La pantalla del turno sin el código: la persona pone su teléfono y lo ve, pero no lo cancela."""
    base = web_url()
    return f"{base}/turnos/?r={reserva_id}" if base else None


def link_de_reservas(negocio_id: str) -> str | None:
    """La página pública de reservas del negocio."""
    base = web_url()
    return f"{base}/reservar/?n={negocio_id}" if base else None


def link_de_la_oferta(negocio_id: str, reserva_id: str, codigo: str) -> str | None:
    """La página de reservas del negocio, abierta en el turno que se le ofreció a alguien de la lista de espera. El
    número y el código van después del «#», como en link_del_turno: no llegan a ningún servidor."""
    base = web_url()
    return f"{base}/reservar/?n={negocio_id}#o={reserva_id}&c={codigo}" if base else None


def link_de_baja_de_espera(espera_id: str, llave: str) -> str | None:
    """La página para salir de la lista de espera. La llave va después del «#» y solo sirve para eso."""
    base = web_url()
    return f"{base}/reservar/espera/?e={espera_id}#k={llave}" if base and llave else None


def link_para_confirmar_espera(espera_id: str, codigo: str) -> str | None:
    """La misma página, para confirmar que el email es de quien se anotó. El código va después del «#»."""
    base = web_url()
    return f"{base}/reservar/espera/?e={espera_id}#c={codigo}" if base else None


@dataclass(frozen=True)
class Turno:
    """Lo que dicen los avisos de un turno, ya limpio (ver _sin_links)."""
    reserva_id: str
    negocio_id: str
    negocio: str
    negocio_telefono: str | None
    negocio_direccion: str | None
    negocio_zona: str
    servicio: str
    recurso: str
    dia: str  # «lunes 14/12»
    hora: str  # «9:00»
    sena: int
    sena_pagada: bool
    cliente_nombre: str
    cliente_email: str | None
    canal: str
    demo: bool
    reemplaza: str | None = None  # «lunes 14/12 a las 9:00»: el horario que tenía este turno antes de cambiarse


def turno(*, reserva, negocio, servicio, recurso, sena_pagada: bool, antes: datetime | None = None) -> Turno:
    """antes: cuándo era este turno antes de pasarse de horario (reprogramar.py), si es uno que se cambió."""
    inicio: datetime = reserva.inicio.astimezone(ZONA_HORARIA)
    era = antes.astimezone(ZONA_HORARIA) if antes is not None else None
    # El teléfono de la persona no entra acá a propósito: ningún mail lo lleva (el negocio lo ve en su agenda, con
    # «Ver teléfono»; ver ver_telefono.py).
    return Turno(
        reserva_id=reserva.id, negocio_id=negocio.id, negocio=_sin_links(negocio.nombre),
        negocio_telefono=limpiar(negocio.telefono, 40) or None,
        negocio_direccion=_sin_links(negocio.direccion_visible, 200) or None, negocio_zona=_sin_links(negocio.zona),
        servicio=_sin_links(reserva.nombre_del(servicio)), recurso=_sin_links(recurso.nombre),
        dia=f"{DIAS_SEMANA[inicio.weekday()]} {inicio:%d/%m}", hora=f"{inicio.hour}:{inicio:%M}",
        sena=reserva.sena, sena_pagada=sena_pagada, cliente_nombre=_sin_links(reserva.cliente_nombre, 80),
        # El email ya pasó por validar_email (solo letras, números y ._%+-): queda como es, para poder escribirle.
        cliente_email=reserva.cliente_email or None,
        canal=limpiar(reserva.origen, 40), demo=negocio.demo,
        reemplaza=f"{DIAS_SEMANA[era.weekday()]} {era:%d/%m} a las {era.hour}:{era:%M}" if era else None)


# --- El armado ---

_PRUEBA = "Es una prueba con un negocio inventado: no hay ningún turno real."


def link_de_baja(negocio_id: str, llave: str) -> str | None:
    """La página para dejar de recibir el resumen semanal. La llave va después del «#»: no llega a ningún servidor."""
    web = web_url()
    return f"{web}/reservar/resumen/?n={negocio_id}#k={llave}" if web else None


def _armar(*, asunto: str, titulo: str, filas: list[tuple[str, str]], parrafos: list[str],
           boton: tuple[str, str] | None = None, pie: list[str], demo: bool, datos: dict[str, str],
           responder_a: str | None = None, link_del_pie: tuple[str, str] | None = None) -> Mensaje:
    """El mail en HTML (escapado) y en texto. Todo lo que entra ya viene limpio; acá se escapa para el HTML."""
    if demo:
        asunto = "[Prueba] " + asunto
        parrafos = [_PRUEBA, *parrafos]
    e = html.escape
    celdas = "".join(f'<tr><td style="padding:4px 12px 4px 0;color:#6b6b6b;vertical-align:top">{e(nombre)}</td>'
                     f'<td style="padding:4px 0;color:#141414"><strong>{e(valor)}</strong></td></tr>'
                     for nombre, valor in filas)
    cuerpo = "".join(f'<p style="margin:0 0 12px">{e(p)}</p>' for p in parrafos)
    enlace = ""
    if boton:
        texto_boton, url = boton
        enlace = (f'<p style="margin:20px 0"><a href="{e(url, quote=True)}" style="background:#141414;color:#ffffff;'
                  f'padding:12px 18px;border-radius:999px;text-decoration:none;display:inline-block">'
                  f'{e(texto_boton)}</a></p>')
    abajo = "".join(f'<p style="margin:0 0 6px">{e(p)}</p>' for p in pie)
    if link_del_pie:
        texto_link, url = link_del_pie
        abajo += (f'<p style="margin:0 0 6px"><a href="{e(url, quote=True)}" style="color:#6b6b6b">{e(texto_link)}</a>'
                  '</p>')
    html_final = (
        '<!doctype html><html lang="es"><body style="margin:0;background:#f6f4ef">'
        '<div style="max-width:520px;margin:0 auto;padding:24px 20px;font-family:-apple-system,Segoe UI,Roboto,'
        'Helvetica,Arial,sans-serif;font-size:15px;line-height:1.5;color:#141414">'
        f'<h1 style="font-size:20px;margin:0 0 16px">{e(titulo)}</h1>{cuerpo}'
        f'<table style="border-collapse:collapse;margin:8px 0 4px">{celdas}</table>{enlace}'
        f'<div style="margin-top:24px;padding-top:12px;border-top:1px solid #e3ded3;color:#6b6b6b;font-size:13px">'
        f'{abajo}</div></div></body></html>')
    lineas = [titulo, "", *parrafos, "", *(f"{nombre}: {valor}" for nombre, valor in filas)]
    if boton:
        lineas += ["", f"{boton[0]}: {boton[1]}"]
    lineas += ["", "--", *pie]
    if link_del_pie:
        lineas.append(f"{link_del_pie[0]}: {link_del_pie[1]}")
    return Mensaje(asunto=asunto, html=html_final, texto="\n".join(lineas) + "\n", datos=datos,
                   responder_a=responder_a)


def _datos(t: Turno, link: str | None = None) -> dict[str, str]:
    """Los campos sueltos, para un canal con plantillas (WhatsApp)."""
    return {"negocio": t.negocio, "servicio": t.servicio, "dia": t.dia, "hora": t.hora,
            "sena": pesos(t.sena) if t.sena else "", "link": link or "", "reserva": t.reserva_id}


def _donde(t: Turno) -> list[tuple[str, str]]:
    filas = [("Negocio", t.negocio), ("Servicio", t.servicio), ("Con", t.recurso),
             ("Día", t.dia), ("Hora", f"{t.hora} (hora de Argentina)")]
    if t.negocio_direccion:
        filas.append(("Dirección", t.negocio_direccion + (f", {t.negocio_zona}" if t.negocio_zona else "")))
    elif t.negocio_zona:
        filas.append(("Zona", t.negocio_zona))
    return filas


def _contacto_del_negocio(t: Turno, responder_a: str | None) -> str:
    if responder_a:
        return "Si respondés este mail, la respuesta le llega al negocio."
    if t.negocio_telefono:
        return f"Este mail no recibe respuestas: para hablar con el negocio, llamá o escribí al {t.negocio_telefono}."
    return "Este mail no recibe respuestas: para hablar con el negocio, comunicate con ellos directamente."


# La dirección la ve también el negocio, en el mail de la reserva: no se promete más que eso.
_NO_FUISTE = "Si no reservaste vos, ignorá este mail: tu dirección quedó solo en esta reserva."
_ENVIA = "Lo manda Aparecé, el sistema de reservas del negocio."


def a_la_persona_confirmada(t: Turno, *, codigo: str, responder_a: str | None) -> Mensaje:
    link = link_del_turno(t.reserva_id, codigo)
    filas = [*_donde(t)]
    if t.sena:
        filas.append(("Seña", pesos(t.sena) + (" (pagada)" if t.sena_pagada else "")))
    filas += [("Número de reserva", t.reserva_id), ("Código para ver y cancelar", codigo)]
    parrafos = [f"Hola, {t.cliente_nombre}. Tu turno quedó confirmado."]
    if t.reemplaza:
        parrafos = [f"Hola, {t.cliente_nombre}. Tu turno del {t.reemplaza} pasó a este horario y quedó confirmado. El de "
                    "antes ya no corre." + (" La seña que pagaste vale para este: no hay que pagar de nuevo."
                                            if t.sena and t.sena_pagada else "")]
    if link:
        parrafos.append("Con el botón de abajo ves el turno y, si no podés ir, lo cancelás y el horario se libera.")
    else:
        parrafos.append("Para ver el turno o cancelarlo vas a necesitar el número de reserva y el código para ver y "
                        "cancelar.")
    parrafos.append("No reenvíes este mail: con este código se cancela el turno. El código vence cuando termina el "
                    "turno.")
    return _armar(asunto=f"Tu turno del {t.dia} a las {t.hora} en {t.negocio}",
                  titulo="Tu turno cambió de horario" if t.reemplaza else "Tu turno está confirmado",
                  filas=filas, parrafos=parrafos, boton=("Ver o cancelar el turno", link) if link else None,
                  pie=[_contacto_del_negocio(t, responder_a), _NO_FUISTE, _ENVIA], demo=t.demo,
                  datos=_datos(t, link) | {"codigo": codigo}, responder_a=responder_a)


_NO_TE_ANOTASTE = ("Si no te anotaste vos en esta lista de espera, ignorá este mail: el turno se libera solo y tu "
                   "dirección quedó solo en esa lista.")
_NO_RESPONDE = "Este mail no recibe respuestas."


def _que_espera(e, *, negocio, servicio) -> list[tuple[str, str]]:
    """Qué se está esperando: lo que cargó el negocio y los días. Sin el nombre ni el teléfono que escribió quien se
    anotó: mientras nadie confirme, el mail le puede estar llegando a otra persona."""
    primero = e.desde.astimezone(ZONA_HORARIA)
    ultimo = (e.hasta - timedelta(microseconds=1)).astimezone(ZONA_HORARIA)
    dia = f"{DIAS_SEMANA[primero.weekday()]} {primero:%d/%m}"
    if ultimo.date() != primero.date():
        dia = f"del {dia} al {DIAS_SEMANA[ultimo.weekday()]} {ultimo:%d/%m}"
    return [("Negocio", _sin_links(negocio.nombre)), ("Servicio", _sin_links(servicio.nombre)), ("Días", dia)]


def _datos_de_espera(filas: list[tuple[str, str]], link: str) -> dict[str, str]:
    campos = dict(filas)
    return {"negocio": campos["Negocio"], "servicio": campos["Servicio"], "dia": campos["Días"], "link": link}


def a_la_persona_confirmar_espera(e, *, negocio, servicio, codigo: str, hasta: datetime,
                                  link_baja: str | None) -> Mensaje | None:
    """El link para confirmar que quien se anotó en la lista de espera recibe este mail. None si no hay web."""
    link = link_para_confirmar_espera(e.id, codigo)
    if link is None:
        return None
    filas = _que_espera(e, negocio=negocio, servicio=servicio)
    limite = hasta.astimezone(ZONA_HORARIA)
    parrafos = [
        f"Hola. Alguien pidió anotarse con este email en la lista de espera de {filas[0][1]}. Si fuiste vos, confirmalo "
        "con el botón de abajo: hasta que no lo confirmes no te guardamos ningún turno.",
        f"El link vale 24 horas como mucho: hasta las {limite.hour}:{limite:%M} (hora de Argentina) del {limite:%d/%m}.",
        "No es una reserva: todavía no hay turno. Si se libera uno para esos días y te toca, te llega otro mail con el "
        "link para tomarlo. Puede que no se libere ninguno."]
    return _armar(asunto=f"Confirmá tu lugar en la lista de espera de {filas[0][1]}",
                  titulo="Confirmá que querés estar en la lista de espera", filas=filas, parrafos=parrafos,
                  boton=("Confirmar y quedar en la lista", link),
                  pie=[_NO_RESPONDE, "Si no fuiste vos, ignorá este mail: sin tu confirmación, el pedido se borra solo.",
                       _ENVIA],
                  demo=negocio.demo, datos=_datos_de_espera(filas, link),
                  link_del_pie=("Salir de la lista de espera", link_baja) if link_baja else None)


def a_la_persona_ya_en_la_lista(e, *, negocio, servicio, link_baja: str | None) -> Mensaje | None:
    """Alguien repitió el pedido de una espera ya confirmada: se le dice a su dirección (nunca a quien lo repitió), con
    el link para salir. None si no hay web."""
    if link_baja is None:
        return None
    filas = _que_espera(e, negocio=negocio, servicio=servicio)
    parrafos = [
        f"Hola. Alguien pidió de nuevo anotarte en la lista de espera de {filas[0][1]}. Ya estás en la lista para esos días y "
        "seguís en el mismo lugar: no hace falta que hagas nada.",
        "No es una reserva: todavía no hay turno. Si se libera uno y te toca, te llega otro mail con el link para tomarlo.",
        "Si ya no querés esperar, salí de la lista con el botón de abajo."]
    return _armar(asunto=f"Ya estás en la lista de espera de {filas[0][1]}", titulo="Ya estás en la lista de espera",
                  filas=filas, parrafos=parrafos, boton=("Salir de la lista de espera", link_baja),
                  pie=[_NO_RESPONDE, "Si no fuiste vos quien lo pidió de nuevo, ignorá este mail: no cambió nada.", _ENVIA],
                  demo=negocio.demo, datos=_datos_de_espera(filas, link_baja))


def a_la_persona_oferta(t: Turno, *, codigo: str, hasta: datetime, politica: str | None, link_baja: str | None,
                        responder_a: str | None) -> Mensaje | None:
    """A quien estaba en la lista de espera: se liberó un turno y lo tiene guardado hasta «hasta». Lleva el link para
    tomarlo (pagando la seña ahí, si tiene), la política de cancelación como la ve antes de pagar y cómo salir de la
    lista. None si no hay web configurada: sin link no hay forma de tomarlo."""
    link = link_de_la_oferta(t.negocio_id, t.reserva_id, codigo)
    if link is None:
        return None
    limite = hasta.astimezone(ZONA_HORARIA)
    filas = [*_donde(t)]
    parrafos = [f"Hola, {t.cliente_nombre}. Estabas en la lista de espera de {t.negocio} y se liberó este turno. Te lo "
                f"guardamos hasta las {limite.hour}:{limite:%M} (hora de Argentina) del {limite:%d/%m}."]
    if t.sena:
        filas.append(("Seña", pesos(t.sena)))
        parrafos.append(f"Para quedártelo, entrá con el botón de abajo y pagá la seña de {pesos(t.sena)} con Mercado "
                        "Pago, en la cuenta del negocio. El turno queda confirmado cuando se acredita el pago.")
    else:
        parrafos.append("Para quedártelo, entrá con el botón de abajo y confirmalo. No hay que pagar nada.")
    parrafos.append("Si no lo tomás a tiempo, el turno pasa a la siguiente persona y vos seguís en la lista.")
    if politica:
        # El texto de la política lo arma el código con los datos del negocio (politica.py): no trae nada escrito a mano.
        parrafos.append(f"Política de cancelación del negocio: {limpiar(politica, 600)}")
    parrafos.append("No reenvíes este mail: con este link se toma el turno a tu nombre.")
    return _armar(asunto=f"Se liberó un turno en {t.negocio}: {t.dia} a las {t.hora}", titulo="Se liberó un turno",
                  filas=filas, parrafos=parrafos, boton=("Ver el turno y tomarlo", link),
                  pie=[_contacto_del_negocio(t, responder_a), _NO_TE_ANOTASTE, _ENVIA], demo=t.demo,
                  datos=_datos(t, link), responder_a=responder_a,
                  link_del_pie=("Salir de la lista de espera", link_baja) if link_baja else None)


def a_la_persona_cancelada(t: Turno, *, responder_a: str | None) -> Mensaje:
    parrafos = [f"Hola, {t.cliente_nombre}. Tu turno quedó cancelado y el horario se liberó."]
    if t.sena_pagada:
        parrafos.append(f"La seña de {pesos(t.sena)} está en la cuenta de Mercado Pago del negocio: si corresponde "
                        "devolverla, lo arreglás directamente con el negocio.")
    return _armar(asunto=f"Se canceló tu turno del {t.dia} a las {t.hora} en {t.negocio}", titulo="Tu turno se canceló",
                  filas=[*_donde(t), ("Número de reserva", t.reserva_id)], parrafos=parrafos,
                  pie=[_contacto_del_negocio(t, responder_a), _NO_FUISTE, _ENVIA], demo=t.demo, datos=_datos(t),
                  responder_a=responder_a)


def a_la_persona_en_conflicto(t: Turno, *, responder_a: str | None) -> Mensaje:
    """Pagó la seña y no hay turno: el horario ya era de otra persona en la agenda del negocio. La seña la devuelve el
    negocio, que es quien la tiene."""
    parrafos = [
        f"Hola, {t.cliente_nombre}. Recibimos el pago de tu seña, pero en la agenda de {t.negocio} ese horario ya lo había "
        "tomado otra persona. Tu turno NO quedó confirmado: no vayas a ese horario.",
        f"La seña de {pesos(t.sena)} está en la cuenta de Mercado Pago del negocio, que ya fue avisado para devolvértela o "
        "acordar con vos otro horario. Aparecé no tiene esa plata. Comunicate con el negocio para arreglarlo."]
    return _armar(asunto=f"No pudimos confirmar tu turno del {t.dia} a las {t.hora} en {t.negocio}",
                  titulo="Tu turno no se pudo confirmar",
                  filas=[*_donde(t), ("Seña", pesos(t.sena)), ("Número de reserva", t.reserva_id)], parrafos=parrafos,
                  pie=[_contacto_del_negocio(t, responder_a), _NO_FUISTE, _ENVIA], demo=t.demo, datos=_datos(t),
                  responder_a=responder_a)


def _cliente(t: Turno) -> list[tuple[str, str]]:
    """Lo que el mail le dice al negocio de la persona: el nombre y, si lo dejó, el email. El teléfono no."""
    filas = [("Nombre", t.cliente_nombre)]
    if t.cliente_email:
        filas.append(("Email", t.cliente_email))
    return filas


# Dónde está el teléfono, sin el link privado de la agenda: un mail se reenvía y queda en la casilla para siempre.
# Dice qué hacer si el negocio no tiene el link (se perdió o se borró): antes el teléfono le llegaba igual.
_TELEFONO_EN_LA_AGENDA = ("El teléfono no va por mail: lo ves en tu agenda de Aparecé, que abrís con tu link privado. "
                          "Tocá «Ver teléfono» en el turno o buscalo ahí con el número de reserva. Si no tenés tu link, "
                          "pedíselo a Aparecé.")
_TELEFONO_EN_UN_DEMO = "En un negocio de demostración el teléfono de quien prueba no se muestra."


def _donde_esta_el_telefono(demo: bool) -> str:
    return _TELEFONO_EN_UN_DEMO if demo else _TELEFONO_EN_LA_AGENDA


_AL_NEGOCIO = ("Te lo manda Aparecé, el sistema de reservas de tu negocio. Los datos de la persona son para atender su "
               "turno.")


def al_negocio_reserva(t: Turno, tipo: str) -> Mensaje:
    """reserva_confirmada o reserva_cancelada, para el negocio."""
    link = link_de_reservas(t.negocio_id)
    filas = [("Servicio", t.servicio), ("Con", t.recurso), ("Día", t.dia), ("Hora", t.hora), *_cliente(t)]
    if t.sena:
        filas.append(("Seña", pesos(t.sena) + (" (pagada, en tu Mercado Pago)" if t.sena_pagada else "")))
    filas += [("Reservó por", t.canal or "-"), ("Número de reserva", t.reserva_id)]
    if tipo == "reserva_confirmada":
        asunto, titulo = f"Turno confirmado: {t.dia} a las {t.hora}", "Tenés un turno nuevo confirmado"
        parrafos = []
        if t.reemplaza:
            asunto, titulo = f"Turno cambiado: {t.dia} a las {t.hora}", "Un turno cambió de horario"
            parrafos = [f"Antes era el {t.reemplaza}: ese horario quedó libre otra vez. No es un turno nuevo ni una "
                        "cancelación." + (" La seña ya pagada vale para este horario." if t.sena and t.sena_pagada
                                          else "")]
    else:
        asunto, titulo = f"Turno cancelado: {t.dia} a las {t.hora}", "Se canceló un turno"
        parrafos = ["El horario quedó libre otra vez para reservar."]
        if t.sena_pagada:
            parrafos.append(f"La seña de {pesos(t.sena)} está en tu cuenta de Mercado Pago: si corresponde devolverla, "
                            "hacelo desde ahí (Aparecé no mueve plata).")
    parrafos.append(_donde_esta_el_telefono(t.demo))
    return _armar(asunto=asunto, titulo=titulo, filas=filas, parrafos=parrafos,
                  boton=("Tu página de reservas", link) if link else None, pie=[_AL_NEGOCIO], demo=t.demo,
                  datos=_datos(t, link))


def al_negocio_resumen(r, *, negocio) -> Mensaje | None:
    """El resumen semanal (resumen.Resumen), solo con números. None si no hay cómo darse de baja: sin eso no se manda."""
    baja = link_de_baja(negocio.id, negocio.resumen_llave)
    if baja is None:
        return None
    fechas = f"del {r.desde.day}/{r.desde.month} al {r.hasta.day}/{r.hasta.month}"
    cuantas = f"{r.reservas} {'reserva' if r.reservas == 1 else 'reservas'}"
    filas = [("Reservas", str(r.reservas)), ("Por IA", str(r.por_ia)), ("Por tu link", str(r.por_link)),
             ("Por el QR", str(r.por_qr)), ("Por Google", str(r.por_google)),
             ("Fuera del horario del mostrador", str(r.fuera_del_mostrador)),
             ("Señas cobradas", f"{r.senas} ({pesos(r.senas_pesos)})" if r.senas else "0")]
    filas.append(("Recordatorios que abriste en WhatsApp", str(r.recordatorios)))
    if r.faltas is not None:
        tasa = f"{r.faltas:g}".replace(".", ",")
        filas.append(("Faltas", f"{tasa}% ({r.ausente} de {r.asistio + r.ausente} turnos marcados)"))
    return _armar(
        asunto=f"Tu semana en {_sin_links(negocio.nombre)}: {cuantas}", titulo=f"Tu semana {fechas}", filas=filas,
        parrafos=["Cuenta las reservas que se hicieron esa semana, aunque el turno sea más adelante."],
        pie=["Te lo manda Aparecé, el sistema de reservas de tu negocio, los lunes. Las señas van directo a tu Mercado "
             "Pago."],
        link_del_pie=("No quiero recibir más este resumen", baja), demo=bool(negocio.demo),
        datos={"semana": fechas, "reservas": str(r.reservas)})


_ASUNTOS = {
    "mp_conectado": "Mercado Pago conectado",
    "mp_sin_cobro": "Dejaste de tomar reservas con seña",
    "mp_reconectar": "Tenés que volver a conectar Mercado Pago",
    "mp_corte": "Dejaste de tomar reservas con seña",
    "pago_sin_turno": "Entró una seña sin turno: hay que devolverla",
    "pago_doble": "Entró una seña dos veces: hay que devolver una",
    "sena_devuelta": "Se devolvió una seña",
    "pago_no_coincide": "Entró un pago que no coincide con la seña",
    "conflicto": "Se pagó una seña y el horario ya estaba ocupado: hay que devolverla",
    "turno_para_revisar": "Hay un turno para revisar en tu agenda",
    "agenda_sin_permiso": "Tus reservas online están en pausa: hay que volver a conectar tu agenda",
    "agenda_sin_respuesta": "Tus reservas online están en pausa: tu agenda no responde",
    "agenda_volvio": "Tus reservas online volvieron a andar",
}
_RECONECTAR = "Para volver a tomar señas, volvé a conectar tu Mercado Pago: pedile el link a Aparecé."
# Los textos del panel (avisos.TEXTOS) están escritos para Aparecé; estos le hablan al dueño del negocio.
_AL_NEGOCIO_POR_TIPO = {
    "mp_conectado": "Conectaste tu cuenta de Mercado Pago: desde ahora las señas de tus turnos se cobran ahí, en tu "
                    "cuenta. Si no fuiste vos, avisale a Aparecé.",
    "mp_sin_cobro": "Mercado Pago no renovó el permiso para cobrar las señas, así que dejaste de tomar reservas con "
                    "seña. Las reservas sin seña siguen andando. " + _RECONECTAR,
    "mp_reconectar": "Mercado Pago no dejó renovar el permiso para cobrar las señas. Tenés que volver a conectar tu "
                     "Mercado Pago{antes}: si no, desde ese momento dejás de tomar reservas con seña. Pedile el link a "
                     "Aparecé.",
    "mp_corte": "Llegó la fecha de corte: como Mercado Pago no dejó renovar el permiso, dejaste de tomar reservas con "
                "seña. Las reservas sin seña siguen andando. " + _RECONECTAR,
    "pago_sin_turno": "Entró el pago de una seña cuando el horario ya no estaba disponible (venció el tiempo para "
                      "pagar y otra persona tomó el horario, o la reserva estaba cancelada). No hay turno. La plata "
                      "está en tu cuenta de Mercado Pago: devolvésela a la persona desde ahí, o acordá con ella otro "
                      "horario.",
    "pago_doble": "Entró un segundo pago de seña para un turno que ya tenía la seña paga. Vale una sola seña: la otra "
                  "devolvela desde tu cuenta de Mercado Pago. Da lo mismo cuál de las dos devuelvas (el número de "
                  "operación de abajo es el del segundo pago).",
    "sena_devuelta": "Se devolvió la seña de un turno confirmado, o tuvo un contracargo: esa plata ya no está en tu "
                     "cuenta de Mercado Pago. El turno sigue confirmado; si preferís cancelarlo, pedíselo a Aparecé.",
    "pago_no_coincide": "Entró un pago en tu cuenta de Mercado Pago con la referencia de un turno, pero el monto o la "
                        "moneda no coinciden con la seña, así que el turno NO se confirmó. Revisalo en tu Mercado "
                        "Pago y devolvelo si corresponde.",
    "conflicto": "Una persona pagó la seña, pero en tu agenda ese horario ya lo tenía otro turno, así que la reserva NO se "
                 "confirmó. La plata está en tu cuenta de Mercado Pago: devolvésela a la persona desde ahí, o acordá con "
                 "ella otro horario.",
    "turno_para_revisar": "Este turno está confirmado acá, pero en tu agenda ya no está o figura a otra hora. No lo "
                          "cancelamos: la persona sigue esperando que la atiendas. Si lo mantenés, volvé a anotarlo en tu "
                          "agenda a la misma hora: el cartel «Revisá tu agenda» queda hasta que pase el turno, y si después "
                          "se cancela lo tenés que sacar vos. Si no lo mantenés, cancelalo desde tu agenda de Aparecé y "
                          "avisale.",
    "agenda_sin_permiso": "Aparecé ya no puede leer tu agenda: el permiso venció, lo quitaste, o se borró el calendario "
                          "donde anotamos los turnos. Como no podemos saber qué horarios tenés libres, pusimos tus "
                          "reservas online en pausa: nadie puede reservar hasta que la conectes de nuevo. Los turnos ya "
                          "confirmados siguen en pie. Para volver a conectarla, pedile el link a Aparecé.",
    "agenda_sin_respuesta": "Hace varios minutos que tu agenda no nos responde. Como no podemos saber qué horarios tenés "
                            "libres, pusimos tus reservas online en pausa: nadie puede reservar hasta que vuelva a "
                            "responder. Los turnos ya confirmados siguen en pie. No tenés que hacer nada: seguimos "
                            "probando y te avisamos cuando vuelva. Si pasan unas horas y sigue igual, avisale a Aparecé.",
    "agenda_volvio": "Tu agenda volvió a responder, así que tus reservas online andan de nuevo. No tenés que hacer nada.",
}


def al_negocio_aviso(tipo: str, *, negocio, t: Turno | None, mp_payment_id: str | None,
                     corte: datetime | None = None) -> Mensaje:
    """Un aviso de res_avisos (plata o Mercado Pago), para el negocio. «corte»: desde cuándo deja de tomar señas si no
    vuelve a conectar (para mp_reconectar)."""
    nombre = _sin_links(negocio.nombre)
    antes = f" antes del {corte.astimezone(ZONA_HORARIA):%d/%m a las %H:%M} (hora de Argentina)" if corte else ""
    texto = _AL_NEGOCIO_POR_TIPO.get(tipo, "Hay un aviso sobre tus reservas.").replace("{antes}", antes)
    filas: list[tuple[str, str]] = []
    if t is not None:
        filas += [("Servicio", t.servicio), ("Día", t.dia), ("Hora", t.hora), *_cliente(t)]
        if t.sena:
            filas.append(("Seña", pesos(t.sena)))
        filas.append(("Número de reserva", t.reserva_id))
    if mp_payment_id:
        filas.append(("Operación en Mercado Pago", limpiar(mp_payment_id, 40)))
    link = link_de_reservas(negocio.id)
    datos = {"negocio": nombre, "aviso": tipo, "operacion": mp_payment_id or ""} | (_datos(t, link) if t else {})
    parrafos = [texto] + ([_donde_esta_el_telefono(t.demo)] if t is not None else [])
    return _armar(asunto=f"{_ASUNTOS.get(tipo, 'Aviso de tus reservas')} ({nombre})",
                  titulo=_ASUNTOS.get(tipo, "Aviso de tus reservas"), filas=filas, parrafos=parrafos,
                  boton=("Tu página de reservas", link) if link and t else None, pie=[_AL_NEGOCIO], demo=negocio.demo,
                  datos=datos)
