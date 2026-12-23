"""La lista de espera antes de abrirla a negocios reales: el email verificado, el pedido repetido y el pago tardío.

- Una espera nueva queda «pendiente» y no recibe ofertas hasta que la persona confirma con el link del mail (un código
  largo, en la base solo su huella, que vence en 24 horas). Sí cuenta para el tope de 3.
- Repetir el pedido responde lo mismo que uno nuevo: ni el link de baja ni ningún dato de la espera que ya estaba. Lo
  que haya que decir va por mail, solo a la dirección guardada.
- Un pago tardío que confirma un turno libera, en la misma transacción, la otra oferta que tenía esa persona, y ese
  turno pasa a la siguiente.
"""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import avisos, catalogo, espera, metricas, pagos_mp, reservas, retencion
from app.reservas.disponibilidad import NoExiste
from app.reservas.modelos import ZONA_HORARIA, Bloque, CodigoDeEspera, Envio, Espera, Negocio, Reserva
from app.reservas.reservas import CodigoVencido

from . import ayudas as A
from .ayudas import AHORA, LUNES, MARTES, bsas
from .test_espera import (ANA, BEA, CARO, DEMO_EMAIL, OFERTA, WEB, _pedido, anotar, c, cancelar, demo,  # noqa: F401
                          estado, ofertas, tomar)

UN_DIA = timedelta(hours=24)
MINUTO = timedelta(minutes=1)


def pedir(c, quien=ANA, servicio="control", desde=LUNES, hasta=LUNES, ahora=AHORA, canal="claude"):
    """Anotarse y nada más, como lo hace un agente o la página: sin confirmar."""
    nombre, email, telefono = quien
    return espera.anotar(c.id, getattr(c, servicio), desde.isoformat(), hasta.isoformat(), nombre, email, telefono,
                         canal=canal, ahora=ahora)


def filas():
    with sesion() as s:
        return s.scalars(select(Espera).order_by(Espera.orden)).all()


def mails(c, para=None):
    return [m for m in c.resend.entregados if para is None or m.para == para]


def link_del_mail(mail):
    """(espera, código) del link para confirmar."""
    encontrado = re.search(rf"{WEB}/reservar/espera/\?e=([0-9a-f]{{32}})#c=([A-Za-z0-9_-]{{32}})", mail.texto)
    assert encontrado, mail.texto
    return encontrado.group(1), encontrado.group(2)


# --- El email verificado ---


def test_una_espera_nueva_queda_pendiente_y_no_recibe_ofertas_hasta_confirmar(c):
    publica = pedir(c)
    [ana] = filas()
    assert publica.estado == ana.estado == "pendiente" and ana.confirmada is None
    assert "te mandamos un mail para confirmar" in publica.proximo_paso.lower()

    cancelar(c, c.nueve)
    espera.tarea_periodica(ahora=AHORA)
    assert ofertas() == [] and estado(ana.id) == "pendiente"  # el casador no la ve
    with sesion() as s:
        assert espera.recuperados(s, c.id, AHORA).esperando == 0

    avisos.despachar(ahora=AHORA)
    [mail] = mails(c, ANA[1])
    assert "confirm" in mail.asunto.lower() and "Consultorio Sonrisas" in mail.texto and "24 horas" in mail.texto
    espera_id, codigo = link_del_mail(mail)
    assert espera_id == ana.id
    hecha = espera.confirmar_email(espera_id, codigo, ahora=AHORA + MINUTO)
    assert hecha.en_la_lista is True
    # Había un turno libre esperando: se le ofrece enseguida.
    [oferta] = ofertas()
    assert oferta.espera_id == ana.id and estado(ana.id) == "ofrecida"
    [fila] = filas()
    assert fila.confirmada == AHORA + MINUTO


def test_la_pendiente_no_le_saca_el_turno_a_la_que_si_confirmo(c):
    """Ana llegó antes pero no confirmó: el turno es de Bea. Cuando confirma, conserva su lugar para el próximo."""
    pedir(c)
    bea = anotar(c, BEA, ahora=AHORA + MINUTO)
    cancelar(c, c.nueve, ahora=AHORA + 2 * MINUTO)
    assert [o.espera_id for o in ofertas()] == [bea.espera_id]


def test_el_codigo_de_confirmacion_se_guarda_solo_como_huella(c):
    pedir(c)
    avisos.despachar(ahora=AHORA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    with sesion() as s:
        [guardado] = s.scalars(select(CodigoDeEspera)).all()
        assert guardado.espera_id == espera_id and guardado.vence == AHORA + UN_DIA
        assert re.fullmatch(r"[0-9a-f]{64}", guardado.huella)
        for fila in (guardado, s.get(Espera, espera_id), *s.scalars(select(Envio)).all()):
            assert codigo not in [getattr(fila, col.name) for col in fila.__table__.columns]


def test_la_confirmacion_vence_a_las_24_horas(c):
    pedir(c)
    avisos.despachar(ahora=AHORA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    with sesion() as s:  # una ventana más larga: lo que vence es la confirmación y no los días pedidos
        s.get(Espera, espera_id).hasta = bsas(LUNES + timedelta(days=20))
        s.commit()
    with pytest.raises(CodigoVencido):
        espera.confirmar_email(espera_id, codigo, ahora=AHORA + UN_DIA)
    assert espera.tarea_periodica(ahora=AHORA + UN_DIA)["vencidas"] == 1
    assert estado(espera_id) == "vencida"
    with pytest.raises(CodigoVencido):
        espera.confirmar_email(espera_id, codigo, ahora=AHORA + UN_DIA + MINUTO)
    # Nadie confirmó que ese email sea de quien se anotó: los datos no se quedan 12 meses.
    [fila] = filas()
    assert (fila.nombre, fila.email, fila.casilla, fila.telefono, fila.baja_llave) == ("", "", "", "", "")
    assert fila.datos_borrados is not None


def test_a_las_23_horas_todavia_se_puede_confirmar(c):
    pedir(c)
    avisos.despachar(ahora=AHORA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    assert espera.confirmar_email(espera_id, codigo, ahora=AHORA + UN_DIA - MINUTO).en_la_lista is True


def test_el_link_de_confirmacion_usado_dos_veces_no_cambia_nada(c):
    pedir(c)
    avisos.despachar(ahora=AHORA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    primera = espera.confirmar_email(espera_id, codigo, ahora=AHORA + MINUTO)
    segunda = espera.confirmar_email(espera_id, codigo, ahora=AHORA + 5 * MINUTO)
    assert primera == segunda and estado(espera_id) == "activa"
    [fila] = filas()
    assert fila.confirmada == AHORA + MINUTO

    # Después de darse de baja, el mismo link no la vuelve a anotar.
    espera.dar_de_baja(espera_id, fila.baja_llave, ahora=AHORA + 6 * MINUTO)
    assert espera.confirmar_email(espera_id, codigo, ahora=AHORA + 7 * MINUTO).en_la_lista is False
    assert estado(espera_id) == "baja"


def test_con_un_codigo_que_no_es_no_se_confirma_ni_se_sabe_si_existe(c):
    pedir(c)
    pedir(c, BEA)
    avisos.despachar(ahora=AHORA)
    ana_id, _ = link_del_mail(mails(c, ANA[1])[0])
    _, de_bea = link_del_mail(mails(c, BEA[1])[0])
    textos = set()
    for espera_id, codigo in ((ana_id, de_bea), (ana_id, "x" * 32), ("0" * 32, de_bea), ("noexiste", de_bea),
                              (ana_id, ""), (ana_id, None), (ana_id, 7)):
        with pytest.raises(NoExiste) as error:
            espera.confirmar_email(espera_id, codigo, ahora=AHORA)
        textos.add(str(error.value))
    assert len(textos) == 1 and estado(ana_id) == "pendiente"


def test_las_pendientes_cuentan_para_el_tope_de_tres_y_las_vencidas_no(c):
    with sesion() as s:
        neg = s.get(Negocio, c.id)
        otros = [A.servicio(s, neg, f"Servicio {n}", 30).id for n in range(4)]
        s.commit()

    def en(n, ahora=AHORA):
        return espera.anotar(c.id, otros[n], LUNES.isoformat(), LUNES.isoformat(), *ANA, canal="web", ahora=ahora)

    for n in range(3):
        en(n)
    with pytest.raises(espera.LimiteDeEsperas, match="3"):
        en(3)
    with sesion() as s:  # a las 24 horas ya no cuentan, aunque la tarea periódica no haya corrido
        for fila in s.scalars(select(Espera)):
            fila.pendiente_hasta = AHORA
        s.commit()
    en(3, ahora=AHORA + MINUTO)


def test_el_mail_de_confirmacion_respeta_los_topes(c, monkeypatch):
    def confirmaciones():
        with sesion() as s:
            return [(e.estado, e.error) for e in s.scalars(select(Envio).where(Envio.tipo == avisos.CONFIRMAR)
                                                           .order_by(Envio.creado, Envio.proximo))]

    monkeypatch.setenv("RESERVAS_MAIL_TOPE_DIARIO", "0")
    pedir(c)
    avisos.despachar(ahora=AHORA)
    assert confirmaciones() == [("pendiente", "tope_del_dia")] and mails(c, ANA[1]) == [] and filas()[0].estado == "pendiente"
    monkeypatch.setenv("RESERVAS_MAIL_TOPE_DIARIO", "1")
    # Espera su turno y sale cuando hay lugar: el código vale 24 horas desde que sale.
    una_hora = AHORA + timedelta(hours=1)
    avisos.despachar(ahora=una_hora)
    assert confirmaciones() == [("enviado", None)]
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    # Ese mail cuenta para el tope de los demás: el de Bea espera.
    pedir(c, BEA, ahora=una_hora)
    avisos.despachar(ahora=una_hora)
    assert sorted(confirmaciones(), key=str) == [("enviado", None), ("pendiente", "tope_del_dia")]
    assert espera.confirmar_email(espera_id, codigo, ahora=una_hora + UN_DIA - MINUTO).en_la_lista is True


def test_los_mails_de_la_lista_no_le_gastan_a_nadie_el_lugar_de_una_oferta(c):
    """Cualquiera puede repetir el pedido con el email de Ana: salen como mucho avisos.TOPE_DE_LA_LISTA por día, menos
    que el tope por dirección, así que la oferta y la confirmación de un turno todavía le llegan."""
    assert avisos.TOPE_DE_LA_LISTA < avisos.TOPE_POR_DIRECCION
    ana = anotar(c)
    for n in range(10):
        pedir(c, ahora=AHORA + n * MINUTO)
        avisos.despachar(ahora=AHORA + n * MINUTO)
    assert len(mails(c, ANA[1])) == avisos.TOPE_DE_LA_LISTA
    cancelar(c, c.nueve, ahora=AHORA + 11 * MINUTO)
    assert [o.espera_id for o in ofertas()] == [ana.espera_id]
    avisos.despachar(ahora=AHORA + 11 * MINUTO)
    assert "Se liberó un turno" in mails(c, ANA[1])[-1].asunto


# --- El interruptor de mails ---


def test_con_el_interruptor_cerrado_no_sale_el_mail_ni_se_ofrece_nada(c, monkeypatch):
    """RESERVAS_SOLO_DEMO en 1: en un negocio real no se anota nadie y, si quedó un mail de confirmación de cuando
    estaba abierto, no sale."""
    pedir(c)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    with pytest.raises(espera.SinListaDeEspera):
        pedir(c, BEA)
    cancelar(c, c.nueve)
    assert avisos.despachar(ahora=AHORA).get("enviado") is None
    assert mails(c) == [] and ofertas() == []
    [ana] = filas()
    assert ana.estado == "pendiente"
    with sesion() as s:
        assert catalogo.lista_de_espera(s.get(Negocio, c.id)) is False
        assert s.scalar(select(func.count()).select_from(CodigoDeEspera)) == 0


def test_en_el_demo_el_mail_de_confirmacion_sale_solo_para_quien_prueba(demo):
    dia = demo.dia.isoformat()
    de_otra = espera.anotar(demo.id, demo.servicio, dia, dia, "Otra Persona", "otra@correo.com.ar", None, canal="claude",
                            ahora=AHORA)
    mia = espera.anotar(demo.id, demo.servicio, dia, dia, "Valen Prueba", DEMO_EMAIL, None, canal="claude", ahora=AHORA)
    # La respuesta es la misma: no delata cuál es el email de quien prueba ni promete un mail.
    iguales = {"email"}
    assert de_otra.model_dump(exclude=iguales) == mia.model_dump(exclude=iguales)
    assert mia.avisa is False and "demostración" in mia.proximo_paso
    while avisos.despachar(ahora=AHORA):  # de a tandas: primero los de las reservas que llenaron el día
        pass
    [mail] = [m for m in demo.resend.entregados if "/reservar/espera/" in m.texto]
    assert mail.para == DEMO_EMAIL and mail.asunto.startswith("[Prueba]")
    espera_id, codigo = link_del_mail(mail)
    espera.confirmar_email(espera_id, codigo, ahora=AHORA + MINUTO)
    reservas.cancelar_por_el_negocio(demo.reservas[0], negocio_id=demo.id, ahora=AHORA + 2 * MINUTO)
    assert [o.espera_id for o in ofertas()] == [espera_id]


# --- El pedido repetido ---


def test_repetir_el_pedido_no_filtra_el_link_de_baja_ni_nada_de_la_espera(c):
    """Antes, con el nombre, el email, el servicio y los días de otra persona se conseguía su link de baja."""
    nueva = pedir(c)
    assert not {"link_baja", "ya_estaba", "espera_id"} & set(nueva.model_dump())
    pendiente = pedir(c, ahora=AHORA + MINUTO)
    assert pendiente == nueva
    avisos.despachar(ahora=AHORA + MINUTO)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[-1])
    espera.confirmar_email(espera_id, codigo, ahora=AHORA + 2 * MINUTO)
    confirmada = pedir(c, ahora=AHORA + 3 * MINUTO)
    assert confirmada == nueva
    [ana] = filas()  # una sola, y sigue como estaba
    assert ana.estado == "activa"
    assert ana.baja_llave not in confirmada.model_dump_json() and ana.id not in confirmada.model_dump_json()


def test_repetir_una_pendiente_reenvia_la_confirmacion_y_una_activa_el_link_de_baja(c):
    pedir(c)
    pedir(c, ahora=AHORA + MINUTO)
    avisos.despachar(ahora=AHORA + MINUTO)
    assert len(mails(c, ANA[1])) == 1  # el primero todavía no había salido: no se junta otro
    pedir(c, ahora=AHORA + 2 * MINUTO)
    avisos.despachar(ahora=AHORA + 2 * MINUTO)
    primero, segundo = mails(c, ANA[1])
    (espera_id, codigo_1), (misma, codigo_2) = link_del_mail(primero), link_del_mail(segundo)
    assert espera_id == misma and codigo_1 != codigo_2
    espera.confirmar_email(espera_id, codigo_1, ahora=AHORA + 3 * MINUTO)  # valen los dos links

    pedir(c, ahora=AHORA + 4 * MINUTO)
    avisos.despachar(ahora=AHORA + 4 * MINUTO)
    de_baja = mails(c, ANA[1])[-1]
    [ana] = filas()
    assert f"{WEB}/reservar/espera/?e={ana.id}#k={ana.baja_llave}" in de_baja.texto and "#c=" not in de_baja.texto
    assert "ya est" in de_baja.asunto.lower()


def test_con_el_mismo_telefono_y_otro_email_el_mail_va_a_cada_direccion_y_no_se_mezcla_nada(c):
    """Con el teléfono y el nombre de Ana y otro email: a Ana le llega lo suyo en su dirección, y la otra dirección
    tiene que confirmar por su cuenta. Así quien solo sabe el teléfono de Ana no recibe nada de ella, y tampoco puede
    dejarla afuera de la lista anotándola antes con un email propio."""
    ana = anotar(c)
    otra = (ANA[0], "otra.casilla@correo.com.ar", ANA[2])
    publica = pedir(c, otra, ahora=AHORA + MINUTO)
    assert publica.estado == "pendiente" and publica.email == "o***@correo.com.ar"
    avisos.despachar(ahora=AHORA + MINUTO)
    [a_ana] = mails(c, ANA[1])
    [a_la_otra] = mails(c, otra[1])
    assert "#k=" in a_ana.texto and "#c=" not in a_ana.texto
    espera_id, _ = link_del_mail(a_la_otra)
    assert espera_id != ana.espera_id and ana.espera_id not in a_la_otra.texto
    assert estado(ana.espera_id) == "activa" and estado(espera_id) == "pendiente"


def test_en_el_tope_repetir_uno_que_esta_responde_lo_mismo_que_uno_que_no(c):
    """Si no, llegando al tope con el email de otra persona se sabría en cuáles listas está."""
    with sesion() as s:
        neg = s.get(Negocio, c.id)
        otros = [A.servicio(s, neg, f"Servicio {n}", 30).id for n in range(4)]
        s.commit()

    def en(n):
        return espera.anotar(c.id, otros[n], LUNES.isoformat(), LUNES.isoformat(), *ANA, canal="web", ahora=AHORA)

    for n in range(3):
        en(n)
    avisos.despachar(ahora=AHORA)
    with pytest.raises(espera.LimiteDeEsperas) as repetida:
        en(0)
    with pytest.raises(espera.LimiteDeEsperas) as nueva:
        en(3)
    assert str(repetida.value) == str(nueva.value)
    with sesion() as s:  # y a su email le vuelve a llegar el de la que ya tenía
        assert s.scalar(select(func.count()).select_from(Envio).where(Envio.tipo == avisos.CONFIRMAR)) == 4


def test_repetir_el_pedido_al_dia_siguiente_sigue_siendo_el_mismo(c):
    """Del domingo al lunes, repetido el lunes a la mañana: el domingo ya pasó, pero el mail es el de la que ya estaba."""
    domingo, lunes_temprano = LUNES - UN_DIA, bsas(LUNES, "7:00")
    ana = anotar(c, desde=domingo, hasta=LUNES)
    espera.anotar(c.id, c.control, domingo.isoformat(), LUNES.isoformat(), *ANA, canal="web", ahora=lunes_temprano)
    with sesion() as s:
        assert s.scalars(select(Espera.id)).all() == [ana.espera_id]
        assert [e.espera_id for e in s.scalars(select(Envio).where(Envio.tipo == avisos.LINK_DE_BAJA))] == [ana.espera_id]


def test_con_horarios_libres_la_repetida_responde_lo_mismo_que_una_nueva(c):
    anotar(c, servicio="consulta")
    with sesion() as s:  # se libera un turno sin pasar por la lista
        s.execute(Bloque.__table__.delete().where(Bloque.reserva_id == c.nueve))
        s.get(Reserva, c.nueve).estado = "cancelada"
        s.commit()
    textos = set()
    for quien in (ANA, BEA):
        with pytest.raises(espera.HayHorarios) as error:
            pedir(c, quien, servicio="consulta")
        textos.add(str(error.value))
    assert len(textos) == 1
    # Y a la que ya estaba le llega igual el mail con el link para salir: si no, no tendría cómo recuperarlo.
    with sesion() as s:
        [reenviado] = s.scalars(select(Envio).where(Envio.tipo == avisos.LINK_DE_BAJA)).all()
        assert reenviado.espera_id == s.scalars(select(Espera.id).where(Espera.casilla == ANA[1])).one()
        assert s.scalar(select(func.count()).select_from(Espera)) == 1


def test_dos_personas_de_una_familia_con_el_mismo_email_se_anotan_las_dos(c):
    pedir(c)
    pedir(c, ("Juan Pérez", ANA[1], ANA[2]))
    assert [f.nombre for f in filas()] == ["Ana Pérez", "Juan Pérez"]


def test_por_la_pagina_se_confirma_con_un_toque_y_la_repetida_tiene_el_mismo_codigo_http(c, cliente):
    ruta = f"/api/reservas/negocios/{c.id}/espera"
    primera, repetida = cliente.post(ruta, json=_pedido(c)), cliente.post(ruta, json=_pedido(c))
    assert primera.status_code == repetida.status_code == 201 and primera.json() == repetida.json()
    avisos.despachar(ahora=AHORA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    confirmar = f"/api/reservas/espera/{espera_id}/confirmacion"
    assert cliente.get(confirmar).status_code == 405  # abrir el link no alcanza: los antivirus lo abren solos
    assert cliente.post(confirmar, json={"codigo": "x" * 32}).status_code == 404
    assert cliente.post(confirmar, json={"codigo": codigo, "motivo": "x"}).status_code == 422
    assert estado(espera_id) == "pendiente"
    hecha = cliente.post(confirmar, json={"codigo": codigo})
    assert hecha.status_code == 200, hecha.text
    datos = hecha.json()
    assert datos["en_la_lista"] is True and datos["negocio"]["nombre"] == "Consultorio Sonrisas"
    assert ANA[1] not in hecha.text and "baja" not in hecha.text
    assert cliente.post(confirmar, json={"codigo": codigo}).json() == datos


def test_por_la_pagina_una_confirmacion_vencida_es_un_410(c, cliente):
    pedir(c, ahora=AHORA - 2 * UN_DIA)
    avisos.despachar(ahora=AHORA - 2 * UN_DIA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    respuesta = cliente.post(f"/api/reservas/espera/{espera_id}/confirmacion", json={"codigo": codigo})
    assert respuesta.status_code == 410 and "24 horas" in respuesta.json()["detail"]


# --- Métricas, retención y la base que ya existe ---


def test_las_metricas_cuentan_solo_las_confirmadas(c):
    pedir(c)
    anotar(c, BEA, ahora=AHORA + MINUTO)
    dia = (LUNES - timedelta(days=1)).isoformat()
    [total] = metricas.calcular(dia, dia, ahora=AHORA + timedelta(hours=1)).totales
    assert total.esperas == 1


def test_a_los_12_meses_se_borran_tambien_las_huellas_de_los_codigos(c):
    anotada = anotar(c)
    retencion.borrar_datos_viejos(ahora=bsas(MARTES) + timedelta(days=367))
    with sesion() as s:
        assert s.get(Espera, anotada.espera_id).email == ""
        assert s.scalar(select(func.count()).select_from(CodigoDeEspera)) == 0


def test_una_base_de_antes_acepta_el_estado_pendiente_y_no_pierde_ninguna_espera(c):
    """El CHECK de res_espera no tenía «pendiente»: db._migrar lo cambia solo y repetirlo no cambia nada. Las que ya
    estaban siguen activas."""
    import os

    from sqlalchemy import inspect, text

    from app import db

    vieja = anotar(c)
    with db._engine.begin() as con:
        viejo = "estado IN ('activa', 'ofrecida', 'reservo', 'vencida', 'baja')"
        if db._engine.dialect.name == "sqlite":
            sql = con.execute(text("SELECT sql FROM sqlite_master WHERE name = 'res_espera'")).scalar()
            indices = con.execute(text("SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = "
                                       "'res_espera' AND sql IS NOT NULL")).all()
            for nombre, _ in indices:
                con.execute(text(f"DROP INDEX {nombre}"))
            con.execute(text("ALTER TABLE res_espera RENAME TO otra"))
            con.exec_driver_sql(re.sub(r"estado IN \([^)]*\)", viejo, sql))
            con.execute(text("INSERT INTO res_espera SELECT * FROM otra"))
            con.execute(text("DROP TABLE otra"))
            for _, indice in indices:
                con.exec_driver_sql(indice)
        else:
            con.execute(text("ALTER TABLE res_espera DROP CONSTRAINT ck_res_espera_estado"))
            con.execute(text(f"ALTER TABLE res_espera ADD CONSTRAINT ck_res_espera_estado CHECK ({viejo})"))
    with pytest.raises(Exception, match="ck_res_espera_estado"):
        with db._engine.begin() as con:
            con.execute(text("UPDATE res_espera SET estado = 'pendiente'"))
    for _ in range(2):
        db.iniciar(os.environ["DATABASE_URL"])
    assert estado(vieja.espera_id) == "activa"
    pedir(c, BEA)
    assert [f.estado for f in filas()] == ["activa", "pendiente"]
    assert {"ix_res_espera_casilla", "ix_res_espera_telefono"} <= {
        i["name"] for i in inspect(db._engine).get_indexes("res_espera")}
    cancelar(c, c.nueve)
    assert [o.espera_id for o in ofertas()] == [vieja.espera_id]


# --- El pago tardío ---


def _con_dos_ofertas(c):
    """Ana dejó vencer la oferta de las 9 (con el link de pago abierto) y tiene guardada la de las 9:30."""
    ana, bea = anotar(c, servicio="consulta"), anotar(c, BEA, servicio="consulta", ahora=AHORA + MINUTO)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    tomar(c)
    # Bea sale de la lista un rato: así el de las 9 queda libre cuando vence y el de las 9:30 es para Ana.
    with sesion() as s:
        s.get(Espera, bea.espera_id).estado = "vencida"
        s.commit()
    vencio = AHORA + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=vencio)
    cancelar(c, c.nueve_y_media, ahora=vencio)
    de_las_9, de_las_9_y_media = ofertas()
    assert (de_las_9.estado, de_las_9_y_media.estado) == ("vencida", "retenida")
    assert de_las_9.espera_id == de_las_9_y_media.espera_id == ana.espera_id
    with sesion() as s:
        s.get(Espera, bea.espera_id).estado = "activa"
        s.commit()
    return ana, bea, de_las_9, de_las_9_y_media, vencio + MINUTO


def test_un_pago_tardio_libera_la_otra_oferta_de_la_misma_persona_y_pasa_a_la_siguiente(c):
    ana, bea, de_las_9, de_las_9_y_media, tarde = _con_dos_ofertas(c)
    assert reservas.registrar_pago(de_las_9.id, "pago-tarde", monto=5000, pagado=tarde, ahora=tarde) == "confirmada"
    assert estado(ana.espera_id) == "reservo"
    with sesion() as s:
        assert s.get(Reserva, de_las_9.id).estado == "confirmada"
        assert s.get(Reserva, de_las_9_y_media.id).estado == "vencida"
        assert s.scalar(select(func.count()).select_from(Bloque)
                        .where(Bloque.reserva_id == de_las_9_y_media.id)) == 0
    # El turno ya es de Bea, sin esperar a la tarea periódica.
    [de_bea] = ofertas(bea.espera_id)
    assert (de_bea.estado, de_bea.inicio) == ("retenida", bsas(LUNES, "9:30")) and estado(bea.espera_id) == "ofrecida"
    # El mail de «se liberó un turno» de Ana, si no había salido, ya no sale.
    avisos.despachar(ahora=tarde)
    assert not [m for m in mails(c, ANA[1]) if "liberó" in m.asunto and "9:30" in m.asunto]


def test_la_otra_oferta_se_libera_en_la_misma_transaccion_que_confirma(c, monkeypatch):
    """Si pasarle el turno a la siguiente falla, la otra oferta ya quedó suelta igual: no depende de eso."""
    ana, bea, de_las_9, de_las_9_y_media, tarde = _con_dos_ofertas(c)
    monkeypatch.setattr(espera, "ofrecer", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("falló")))
    assert reservas.registrar_pago(de_las_9.id, "pago-tarde", monto=5000, pagado=tarde, ahora=tarde) == "confirmada"
    with sesion() as s:
        assert s.get(Reserva, de_las_9_y_media.id).estado == "vencida"
        assert s.scalar(select(func.count()).select_from(Bloque)
                        .where(Bloque.reserva_id == de_las_9_y_media.id)) == 0


def test_tomar_tarde_una_oferta_sin_sena_tambien_libera_la_otra(c):
    ana = anotar(c)
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    de_las_9 = mails(c, ANA[1])[-1]
    vencio = AHORA + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=vencio)
    cancelar(c, c.nueve_y_media, ahora=vencio)
    assert [o.estado for o in ofertas(ana.espera_id)] == ["vencida", "retenida"]
    tomada, _, _ = tomar(c, de_las_9, ahora=vencio + MINUTO)
    assert tomada.estado == "confirmada" and estado(ana.espera_id) == "reservo"
    with sesion() as s:
        vivas = s.scalars(select(Reserva).where(Reserva.espera_id == ana.espera_id,
                                                reservas._viva(vencio + MINUTO))).all()
        assert [r.id for r in vivas] == [tomada.reserva_id]


def test_dos_pagos_a_la_vez_de_las_dos_ofertas_no_se_traban(c):
    """La misma persona paga las dos: se atienden las dos sin error y ningún horario queda con dos dueños ni guardado
    para nadie de más."""
    ana, bea, de_las_9, de_las_9_y_media, tarde = _con_dos_ofertas(c)
    barrera = threading.Barrier(2)

    def pagar(reserva_id, pago):
        barrera.wait()
        return reservas.registrar_pago(reserva_id, pago, monto=5000, pagado=tarde, ahora=tarde)

    with ThreadPoolExecutor(2) as hilos:
        tareas = [hilos.submit(pagar, de_las_9.id, "pago-1"), hilos.submit(pagar, de_las_9_y_media.id, "pago-2")]
        resultados = [t.result() for t in tareas]
    assert resultados[0] == "confirmada" and resultados[1] in ("confirmada", "pago_sin_turno")
    with sesion() as s:
        for hora in ("9:00", "9:30"):
            vivos = s.scalars(select(Reserva).where(Reserva.inicio == bsas(LUNES, hora),
                                                    reservas._viva(tarde))).all()
            duenos = {b.reserva_id for b in s.scalars(select(Bloque).where(Bloque.inicio == bsas(LUNES, hora)))}
            assert len(vivos) == 1 and duenos == {vivos[0].id}
    assert estado(ana.espera_id) == "reservo"


def test_una_oferta_que_se_esta_armando_durante_el_pago_tardio_tambien_se_suelta(c, monkeypatch):
    """Ana paga tarde la de las 9 justo cuando se le está guardando la de las 9:30 (todavía sin commit)."""
    ana = anotar(c, servicio="consulta")
    cancelar(c, c.nueve)
    avisos.despachar(ahora=AHORA)
    tomar(c)
    [de_las_9] = ofertas()
    vencio = AHORA + OFERTA + timedelta(seconds=1)
    espera.tarea_periodica(ahora=vencio)
    armada, seguir = threading.Event(), threading.Event()
    de_verdad = avisos.anotar_oferta

    def despacio(*a, **k):
        armada.set()
        seguir.wait(10)
        return de_verdad(*a, **k)

    monkeypatch.setattr(avisos, "anotar_oferta", despacio)
    with ThreadPoolExecutor(2) as hilos:
        libera = hilos.submit(cancelar, c, c.nueve_y_media, vencio)
        assert armada.wait(10)
        paga = hilos.submit(reservas.registrar_pago, de_las_9.id, "pago-tarde", monto=5000, pagado=vencio, ahora=vencio)
        time.sleep(0.5)
        seguir.set()
        libera.result()
        assert paga.result() == "confirmada"
    assert estado(ana.espera_id) == "reservo"
    assert sorted(o.estado for o in ofertas(ana.espera_id)) == ["confirmada", "vencida"]
    with sesion() as s:
        assert {b.reserva_id for b in s.scalars(select(Bloque).where(Bloque.reserva_id.is_not(None),
                                                                    Bloque.inicio == bsas(LUNES, "9:30")))} == set()


def test_salir_justo_cuando_se_confirma_igual_saca_de_la_lista(c, monkeypatch):
    pedir(c)
    avisos.despachar(ahora=AHORA)
    espera_id, codigo = link_del_mail(mails(c, ANA[1])[0])
    llave = filas()[0].baja_llave
    confirmando, seguir = threading.Event(), threading.Event()
    de_verdad = espera._dias

    def despacio(*a):
        confirmando.set()
        seguir.wait(10)
        return de_verdad(*a)

    monkeypatch.setattr(espera, "_dias", despacio)
    with ThreadPoolExecutor(2) as hilos:
        confirma = hilos.submit(espera.confirmar_email, espera_id, codigo, ahora=AHORA)
        assert confirmando.wait(10)
        sale = hilos.submit(espera.dar_de_baja, espera_id, llave, ahora=AHORA)
        time.sleep(0.5)
        seguir.set()
        confirma.result()
        assert sale.result().en_la_lista is False
    assert estado(espera_id) == "baja"


def test_el_tope_por_direccion_no_vuelve_a_cero_a_medianoche_ni_con_la_baja(c):
    """El tope cuenta con el email de la espera: no se borra antes de que pasen 24 horas del mail."""
    hoy = AHORA.astimezone(ZONA_HORARIA).date()
    pedir(c, desde=hoy, hasta=hoy)
    avisos.despachar(ahora=AHORA)
    pedir(c)
    avisos.despachar(ahora=AHORA)
    [de_hoy, de_lunes] = filas()
    espera.dar_de_baja(de_lunes.id, de_lunes.baja_llave, ahora=AHORA)
    medianoche = de_hoy.hasta + MINUTO
    assert medianoche < AHORA + UN_DIA
    espera.tarea_periodica(ahora=medianoche)
    with sesion() as s:
        assert len([d for _, d in avisos._a_personas_en_un_dia(s, medianoche) if d == ANA[1]]) == 2
    espera.tarea_periodica(ahora=AHORA + UN_DIA)
    assert [(f.estado, f.nombre, f.email, f.casilla, f.telefono) for f in filas()] == [
        ("vencida", "", "", "", ""), ("baja", "", "", "", "")]
    # La llave queda: repetir la baja no es un error.
    assert espera.dar_de_baja(de_lunes.id, de_lunes.baja_llave, ahora=AHORA + UN_DIA).en_la_lista is False


def test_los_mails_para_confirmar_no_gastan_el_tope_del_dia_de_los_turnos(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_MAIL_TOPE_DIARIO", "4")
    for n in range(4):
        pedir(c, (f"Persona {'abcd'[n]}", f"inventada{n}@correo.com.ar", None))
    avisos.despachar(ahora=AHORA)
    with sesion() as s:
        estados = sorted((e.estado, e.error) for e in s.scalars(select(Envio).where(Envio.tipo == avisos.CONFIRMAR)))
        assert [e for e, _ in estados] == ["enviado", "enviado", "pendiente", "pendiente"]
        assert estados[-1][1] == "tope_del_dia"
        assert avisos.con_cupo(s, AHORA)(BEA[1])  # las ofertas y los turnos siguen teniendo lugar


def test_sin_otra_oferta_el_pago_no_mueve_nada_mas(c):
    ana, caro = anotar(c, servicio="consulta"), anotar(c, CARO, servicio="consulta", ahora=AHORA + MINUTO)
    cancelar(c, c.nueve)
    cancelar(c, c.nueve_y_media)
    avisos.despachar(ahora=AHORA)
    [de_ana], [de_caro] = ofertas(ana.espera_id), ofertas(caro.espera_id)
    pagos_mp.tomar_oferta(de_ana.id, _codigo(mails(c, ANA[1])[-1]), None, ahora=AHORA)
    assert reservas.registrar_pago(de_ana.id, "p", monto=5000, pagado=AHORA, ahora=AHORA) == "confirmada"
    assert [(o.id, o.estado) for o in ofertas(caro.espera_id)] == [(de_caro.id, "retenida")]


def _codigo(mail):
    return re.search(r"#o=[A-Za-z0-9]+&c=([A-Za-z0-9_-]{32})", mail.texto).group(1)
