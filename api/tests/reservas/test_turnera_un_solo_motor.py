"""Un solo motor: lo que cambia en la turnera se ve igual en ver_horarios (la tool y la web), buscar_turnos, ver_negocio,
la reserva y la lista de espera. Nadie calcula horarios por su cuenta: todos pasan por disponibilidad.horarios_libres.

Y una turnera sin aprobar no se ofrece en ninguno de esos lados, sin decirle a nadie por qué.
"""

import json
from datetime import timedelta

import pytest

from app.db import sesion
from app.reservas import buscador, disponibilidad, espera, ficha, reservas, turnera
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Negocio

from .ayudas import AHORA, LUNES, SABADO, bsas
from .test_espera import anotar, c, estado, ofertas  # noqa: F401  («c» es el consultorio de test_espera)
from .test_mcp_reservas import llamar

DIEZ = [{"desde": "10:00", "hasta": "11:00"}]


def _de_la_tool(c, dia):  # noqa: F811
    resultado = llamar("ver_horarios", {"negocio_id": c.id, "servicio_id": c.control, "desde": dia.isoformat(),
                                        "hasta": dia.isoformat()})
    assert not resultado.is_error, resultado
    return resultado.structured_content, json.dumps(resultado.structured_content, ensure_ascii=False)


def _horas(horarios) -> list[str]:
    return [(h["inicio"] if isinstance(h, dict) else h.inicio.isoformat())[11:16] for h in horarios]


def test_un_dia_suelto_se_ve_igual_en_la_tool_la_web_el_buscador_y_se_puede_reservar(c, cliente):  # noqa: F811
    assert _horas(_de_la_tool(c, SABADO)[0]["horarios"]) == []
    turnera.poner_dia(c.id, c.dra, SABADO, turnera.DiaNuevo(horario=DIEZ), quien="dueno", ahora=AHORA)
    esperado = ["10:00", "10:30"]
    assert _horas(_de_la_tool(c, SABADO)[0]["horarios"]) == esperado
    web = cliente.get(f"/api/reservas/negocios/{c.id}/horarios", params={
        "servicio_id": c.control, "desde": SABADO.isoformat(), "hasta": SABADO.isoformat()}).json()
    assert _horas(web["horarios"]) == esperado
    encontrados = buscador.buscar_turnos("control", desde=SABADO.isoformat(), hasta=SABADO.isoformat(), ahora=AHORA)
    [opcion] = [o for o in encontrados.opciones if o.negocio_id == c.id]
    assert _horas(opcion.horarios) == esperado
    reserva = reservas.retener(armar_horario_id(c.control, c.dra, bsas(SABADO, "10:30")), "Ana Pérez", "11 5555-0001",
                               canal="web", ahora=AHORA)
    assert reserva.estado == "confirmada"
    assert _horas(_de_la_tool(c, SABADO)[0]["horarios"]) == ["10:00"]
    # Fuera del día suelto no se reserva, aunque el id esté bien armado.
    with pytest.raises(reservas.HorarioOcupado):
        reservas.retener(armar_horario_id(c.control, c.dra, bsas(SABADO, "12:00")), "Ana Pérez", "11 5555-0001",
                         canal="web", ahora=AHORA)


def test_la_ficha_muestra_el_primer_horario_que_sale_de_la_turnera(c):  # noqa: F811
    """Mañana (lunes) está lleno de 9 a 10. El dueño estira ese lunes hasta las 11: la ficha lo muestra."""
    primero = lambda: next(sv for sv in ficha.ver_negocio(c.id, ahora=AHORA).servicios  # noqa: E731
                           if sv.servicio_id == c.control).primer_horario_manana
    assert primero() is None
    turnera.poner_dia(c.id, c.dra, LUNES, turnera.DiaNuevo(horario=[{"desde": "09:00", "hasta": "11:00"}]),
                      quien="dueno", ahora=AHORA)
    assert primero().inicio == bsas(LUNES, "10:00")
    turnera.deshacer(c.id, quien="dueno", ahora=AHORA)
    assert primero() is None


def test_abrir_mas_horario_se_lo_ofrece_a_la_lista_de_espera(c):  # noqa: F811
    """Ana espera un «Control» el lunes, que está lleno. El dueño abre una hora más ese lunes: el horario nuevo es para
    Ana, con la oferta de siempre."""
    ana = anotar(c)
    assert ofertas() == []
    momento = AHORA + timedelta(minutes=5)
    turnera.poner_dia(c.id, c.dra, LUNES, turnera.DiaNuevo(horario=[{"desde": "09:00", "hasta": "11:00"}]),
                      quien="dueno", ahora=momento)
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and oferta.inicio == bsas(LUNES, "10:00") and oferta.estado == "retenida"
    assert estado(ana.espera_id) == "ofrecida"


def test_una_turnera_sin_aprobar_no_se_ofrece_en_ningun_lado_y_no_se_dice_por_que(c, cliente):  # noqa: F811
    ana = anotar(c)  # se anotó cuando el negocio ya daba turnos
    with sesion() as s:
        s.get(Negocio, c.id).turnera_estado = "para_revisar"
        s.commit()
    martes = LUNES + timedelta(days=1)  # el martes a las 9 está libre
    datos, texto = _de_la_tool(c, martes)
    assert datos["horarios"] == []
    for palabra in ("turnera", "borrador", "revis", "aprob"):
        assert palabra not in texto.lower(), palabra
    web = cliente.get(f"/api/reservas/negocios/{c.id}/horarios", params={
        "servicio_id": c.control, "desde": martes.isoformat(), "hasta": martes.isoformat()}).json()
    assert web["horarios"] == []
    encontrados = buscador.buscar_turnos("control", desde=martes.isoformat(), hasta=martes.isoformat(), ahora=AHORA)
    assert all(o.negocio_id != c.id for o in encontrados.opciones)
    assert all(sv.primer_horario_hoy is None and sv.primer_horario_manana is None
               for sv in ficha.ver_negocio(c.id, ahora=AHORA).servicios)
    with pytest.raises(reservas.HorarioOcupado):
        reservas.retener(armar_horario_id(c.control, c.dra, bsas(martes, "9:00")), "Ana Pérez", "11 5555-0001",
                         canal="web", ahora=AHORA)
    # La lista de espera tampoco: no anota a nadie más, y un turno que se libera no se le ofrece a nadie hasta que la
    # turnera esté aprobada.
    with sesion() as s:
        assert not espera.habilitada(s.get(Negocio, c.id))
    reservas.cancelar_por_el_negocio(c.nueve, negocio_id=c.id, ahora=AHORA + timedelta(minutes=5))
    assert ofertas() == [] and espera.ofrecer(c.id, ahora=AHORA + timedelta(minutes=6)) == 0
    # Aparecé la aprueba: desde ahí se ofrece todo, y a Ana le llega su turno.
    turnera.aprobar(c.id, ahora=AHORA + timedelta(minutes=10))
    assert _horas(disponibilidad.consultar_horarios(c.id, c.control, martes.isoformat(), martes.isoformat(),
                                                    ahora=AHORA + timedelta(minutes=10)).horarios) == ["09:00"]
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and oferta.inicio == bsas(LUNES, "9:00")


def test_quitar_un_dia_suelto_tambien_le_ofrece_a_la_lista_lo_que_se_abre(c):  # noqa: F811
    """El martes la doctora dejó un día suelto en el que no entra ningún turno. Bea espera ese martes. Al quitarlo vuelve
    el horario de siempre (9:00) y es para ella."""
    martes = LUNES + timedelta(days=1)
    turnera.poner_dia(c.id, c.dra, martes, turnera.DiaNuevo(horario=[{"desde": "07:00", "hasta": "07:05"}]),
                      quien="dueno", ahora=AHORA)
    bea = anotar(c, ("Bea Gómez", "bea.gomez@correo.com.ar", None), desde=martes, hasta=martes)
    assert ofertas() == []
    turnera.quitar_dia(c.id, c.dra, martes, quien="dueno", ahora=AHORA + timedelta(minutes=5))
    [oferta] = ofertas()
    assert oferta.espera_id == bea.espera_id and oferta.inicio == bsas(martes, "9:00")
