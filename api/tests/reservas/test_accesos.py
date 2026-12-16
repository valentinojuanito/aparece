"""El código aparte para ver y cancelar una reserva (punto A del día 4).

Lo genera el navegador al reservar desde la web (la API guarda solo su huella) o el envío del mail de confirmación
(test_avisos_mail.py). Con él se ve y se cancela sin el teléfono; con el teléfono solo se ve, y solo hasta que termina
el turno.
"""

import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import String, func, select, update

from app.db import sesion
from app.reservas import accesos, limites
from app.reservas.disponibilidad import DatoInvalido, NoExiste, armar_horario_id
from app.reservas.modelos import Acceso, Base, Bloque, Reserva
from app.reservas.reservas import (
    HorarioOcupado, TransicionInvalida, cancelar, cancelar_por_el_negocio, retener, ver_reserva,
)

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, bsas

TEL = "11 5555-0001"
OTRO_TEL = "11 5555-0002"
COD = "c0d1g0-de-PRUEBA_para-ver-y-canc"  # 32 caracteres
OTRO_COD = "otro-codigo-de-prueba-0123456789"
NO_ENCONTRADA = "No encontramos una reserva con ese número y ese código."


def mas(minutos: int):
    return AHORA + timedelta(minutes=minutos)


@pytest.fixture()
def c(base):
    """Dos consultorios que atienden los lunes de 9 a 12, con un servicio con seña y otro sin seña, de 30 minutos."""
    with sesion() as s:
        neg = A.negocio(s)
        ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
        con_sena = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        sin_sena = A.servicio(s, neg, "Control", 30, precio=10000)
        otro = A.negocio(s, "Otro consultorio")
        luis = A.recurso(s, otro, "Dr. Luis", horario=((LUN, "9:00", "12:00"),))
        del_otro = A.servicio(s, otro, "Consulta", 30)
        s.commit()
    return SimpleNamespace(negocio=neg, ana=ana, con_sena=con_sena, sin_sena=sin_sena, otro=otro, luis=luis,
                           del_otro=del_otro)


def reservar(c, hora="9:00", *, codigo=COD, telefono=TEL, servicio=None, recurso=None, ahora=AHORA,
             nombre="Ana Pérez"):
    horario = armar_horario_id((servicio or c.con_sena).id, (recurso or c.ana).id, bsas(LUNES, hora))
    return retener(horario, nombre, telefono, None, canal="web", ahora=ahora, codigo=codigo)


def en_base(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


def accesos_de(reserva_id) -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(Acceso).where(Acceso.reserva_id == reserva_id))


def test_con_el_codigo_se_ve_y_se_cancela_sin_el_telefono(c):
    r = reservar(c)
    vista = ver_reserva(r.reserva_id, codigo=COD, ahora=mas(1))
    assert vista.reserva_id == r.reserva_id and vista.estado == "retenida"
    assert vista.model_dump(exclude={"ya_existia"}) == r.model_dump(exclude={"ya_existia"})

    cancelada = cancelar(r.reserva_id, codigo=COD, ahora=mas(2))
    assert cancelada.estado == "cancelada" and en_base(r.reserva_id).estado == "cancelada"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Bloque)) == 0


def test_el_codigo_vence_cuando_termina_el_turno(c):
    r = reservar(c, servicio=c.sin_sena)  # confirmada, de 9:00 a 9:30
    assert ver_reserva(r.reserva_id, codigo=COD, ahora=bsas(LUNES, "9:29")).estado == "confirmada"
    with pytest.raises(TransicionInvalida, match="ya empezó"):  # durante el turno se ve, pero ya no se cancela
        cancelar(r.reserva_id, codigo=COD, ahora=bsas(LUNES, "9:10"))
    for intento in (lambda: ver_reserva(r.reserva_id, codigo=COD, ahora=bsas(LUNES, "9:30")),
                    lambda: cancelar(r.reserva_id, codigo=COD, ahora=bsas(LUNES, "10:00"))):
        with pytest.raises(NoExiste, match="venció cuando terminó el turno"):
            intento()
    assert en_base(r.reserva_id).estado == "confirmada"


def test_el_codigo_de_otra_reserva_no_sirve(c):
    primera = reservar(c, "9:00")
    segunda = reservar(c, "9:30", codigo=OTRO_COD, telefono=OTRO_TEL)
    for intento in (lambda: ver_reserva(primera.reserva_id, codigo=OTRO_COD, ahora=mas(1)),
                    lambda: cancelar(primera.reserva_id, codigo=OTRO_COD, ahora=mas(1)),
                    lambda: ver_reserva(segunda.reserva_id, codigo=COD, ahora=mas(1)),
                    lambda: ver_reserva("f" * 32, codigo=COD, ahora=mas(1)),
                    lambda: cancelar("../../etc", codigo=COD, ahora=mas(1))):
        with pytest.raises(NoExiste) as error:
            intento()
        assert str(error.value) == NO_ENCONTRADA  # el mismo texto: no dice si la reserva existe
    assert en_base(primera.reserva_id).estado == en_base(segunda.reserva_id).estado == "retenida"


def test_el_codigo_de_una_reserva_de_otro_negocio_no_sirve(c):
    ajena = reservar(c, servicio=c.del_otro, recurso=c.luis, codigo=OTRO_COD)  # sin seña: confirmada
    propia = reservar(c)
    with pytest.raises(NoExiste):
        cancelar(propia.reserva_id, codigo=OTRO_COD, ahora=mas(1))
    # Aunque alguien mueva la fila del acceso a otra reserva (o a otro negocio), la huella no coincide: está atada a
    # la reserva y al negocio para los que se generó.
    with sesion() as s:
        s.execute(update(Acceso).where(Acceso.reserva_id == ajena.reserva_id)
                  .values(reserva_id=propia.reserva_id, negocio_id=c.negocio.id))
        s.commit()
    with pytest.raises(NoExiste):
        cancelar(propia.reserva_id, codigo=OTRO_COD, ahora=mas(1))
    assert en_base(propia.reserva_id).estado == "retenida" and en_base(ajena.reserva_id).estado == "confirmada"


def test_el_codigo_despues_de_cancelar_no_abre_la_reserva_nueva_de_ese_horario(c):
    r = reservar(c)
    cancelar(r.reserva_id, codigo=COD, ahora=mas(1))
    assert ver_reserva(r.reserva_id, codigo=COD, ahora=mas(2)).estado == "cancelada"
    otra_vez = cancelar(r.reserva_id, codigo=COD, ahora=mas(2))
    assert otra_vez.estado == "cancelada" and otra_vez.avisos == ["Esa reserva ya estaba cancelada: no cambió nada."]

    nueva = reservar(c, codigo=OTRO_COD, telefono=OTRO_TEL, nombre="Otra Persona", ahora=mas(3))
    assert nueva.reserva_id != r.reserva_id
    for intento in (lambda: ver_reserva(nueva.reserva_id, codigo=COD, ahora=mas(4)),
                    lambda: cancelar(nueva.reserva_id, codigo=COD, ahora=mas(4))):
        with pytest.raises(NoExiste):
            intento()
    assert en_base(nueva.reserva_id).estado == "retenida"


@pytest.mark.parametrize("codigo", ["corto", COD + "x", COD[:-1] + "+", COD[:-1] + "/", COD[:-1] + " ",
                                    COD[:-1] + "ñ", 12345, ["lista"]])
def test_un_codigo_con_mala_forma_es_un_dato_invalido_y_no_dice_nada_de_la_reserva(c, codigo):
    r = reservar(c)
    for intento in (lambda: ver_reserva(r.reserva_id, codigo=codigo, ahora=mas(1)),
                    lambda: cancelar(r.reserva_id, codigo=codigo, ahora=mas(1)),
                    lambda: ver_reserva("f" * 32, codigo=codigo, ahora=mas(1))):
        with pytest.raises(DatoInvalido, match="32 letras"):
            intento()
    # Al reservar tampoco: se rechaza antes de guardar nada.
    with pytest.raises(DatoInvalido, match="32 letras"):
        reservar(c, "10:00", codigo=codigo)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 1


def test_el_numero_como_codigo_da_la_misma_explicacion_exista_o_no_la_reserva(c):
    """Si solo lo dijera cuando la reserva existe, con un número viejo se sabría si existe sin código ni teléfono."""
    r = reservar(c)
    inexistente = "f" * 32
    for numero in (r.reserva_id, inexistente):
        for intento in (lambda: ver_reserva(numero, codigo=numero, ahora=mas(1)),
                        lambda: cancelar(numero, codigo=numero, ahora=mas(1))):
            with pytest.raises(DatoInvalido, match="Eso es el número de reserva"):
                intento()
    assert en_base(r.reserva_id).estado == "retenida"


def test_ver_sin_codigo_ni_telefono_pide_uno_de_los_dos(c):
    r = reservar(c)
    with pytest.raises(DatoInvalido, match="código"):
        ver_reserva(r.reserva_id, ahora=mas(1))


def test_si_vienen_el_codigo_y_el_telefono_vale_el_codigo(c):
    r = reservar(c)
    with pytest.raises(NoExiste, match=NO_ENCONTRADA):
        ver_reserva(r.reserva_id, TEL, codigo=OTRO_COD, ahora=mas(1))
    assert ver_reserva(r.reserva_id, OTRO_TEL, codigo=COD, ahora=mas(1)).reserva_id == r.reserva_id


def test_los_codigos_equivocados_no_traban_nada(c, monkeypatch):
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c)
    for n in range(20):
        with pytest.raises(NoExiste):
            ver_reserva(r.reserva_id, codigo=f"{n:032d}", ahora=mas(1))
    assert not limites.intentos_fallidos.bloqueada(r.reserva_id)
    assert ver_reserva(r.reserva_id, TEL, ahora=mas(1)).reserva_id == r.reserva_id
    assert cancelar(r.reserva_id, codigo=COD, ahora=mas(2)).estado == "cancelada"


def test_5_telefonos_equivocados_no_le_traban_a_la_duena_ver_ni_cancelar_con_su_codigo(c, monkeypatch):
    """Quien sabe el número de reserva puede trabar el camino del teléfono un día (5 equivocados), pero ese camino ya
    solo sirve para ver: con el código, la dueña ve y cancela igual."""
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c)
    for n in range(5):
        with pytest.raises(NoExiste):
            ver_reserva(r.reserva_id, f"11 5555-{9000 + n}", ahora=mas(1))
    with pytest.raises(NoExiste):  # el teléfono correcto quedó trabado por hoy
        ver_reserva(r.reserva_id, TEL, ahora=mas(1))
    assert ver_reserva(r.reserva_id, codigo=COD, ahora=mas(2)).estado == "retenida"
    assert cancelar(r.reserva_id, codigo=COD, ahora=mas(2)).estado == "cancelada"


def test_con_el_telefono_se_ve_pero_no_se_cancela(c):
    r = reservar(c)
    assert ver_reserva(r.reserva_id, TEL, ahora=mas(1)).estado == "retenida"
    with pytest.raises(TypeError):
        cancelar(r.reserva_id, telefono=TEL, ahora=mas(1))  # cancelar ya no recibe teléfono
    with pytest.raises(TypeError):
        cancelar(r.reserva_id, ahora=mas(1))  # y olvidarse el código no cancela nada
    assert en_base(r.reserva_id).estado == "retenida"


def test_con_el_telefono_despues_del_turno_no_se_encuentra_y_no_cuenta_como_intento(c, monkeypatch):
    monkeypatch.setattr(limites, "intentos_fallidos", limites.IntentosFallidos())
    r = reservar(c, servicio=c.sin_sena)
    assert ver_reserva(r.reserva_id, TEL, ahora=bsas(LUNES, "9:29")).estado == "confirmada"
    for _ in range(6):
        with pytest.raises(NoExiste, match="No encontramos una reserva con ese número y ese teléfono."):
            ver_reserva(r.reserva_id, TEL, ahora=bsas(LUNES, "9:30"))
    assert not limites.intentos_fallidos.bloqueada(r.reserva_id)


def test_en_la_base_queda_la_huella_y_el_codigo_no_aparece_en_ningun_lado(c, caplog):
    caplog.set_level(logging.DEBUG)
    r = reservar(c)
    vista = ver_reserva(r.reserva_id, codigo=COD, ahora=mas(1))
    cancelada = cancelar(r.reserva_id, codigo=COD, ahora=mas(2))

    with sesion() as s:
        acceso = s.scalars(select(Acceso)).one()
        assert (acceso.reserva_id, acceso.negocio_id, acceso.origen) == (r.reserva_id, c.negocio.id, "web")
        assert acceso.huella == accesos.huella(c.negocio.id, r.reserva_id, COD) and len(acceso.huella) == 64
        assert acceso.vence == en_base(r.reserva_id).fin
        # Ninguna columna de texto de ninguna tabla res_* tiene el código.
        for tabla in [t for t in Base.metadata.sorted_tables if t.name.startswith("res_")]:
            textos = [col for col in tabla.columns if isinstance(col.type, String)]
            for fila in s.execute(select(*textos)) if textos else ():
                assert not any(COD in str(valor) for valor in fila), tabla.name
    assert COD not in caplog.text
    assert all(COD not in p.model_dump_json() for p in (r, vista, cancelada))


def test_el_pedido_repetido_no_registra_otro_codigo(c):
    """Si no, quien sabe el nombre, el teléfono y el horario de una reserva ajena se agregaría un código para
    cancelarla."""
    r = reservar(c)
    repetida = reservar(c, codigo=OTRO_COD, ahora=mas(1))
    assert repetida.ya_existia and repetida.reserva_id == r.reserva_id
    assert accesos_de(r.reserva_id) == 1
    with pytest.raises(NoExiste):
        cancelar(r.reserva_id, codigo=OTRO_COD, ahora=mas(2))
    assert cancelar(r.reserva_id, codigo=COD, ahora=mas(2)).estado == "cancelada"


def test_el_reintento_con_el_mismo_codigo_devuelve_la_reserva_aunque_cambien_los_datos_o_pase_el_rato(c):
    """La respuesta se perdió (corte de datos) y la persona corrige un dígito o vuelve a tocar «Reservar» más tarde:
    con el código de esa reserva es la dueña, y recibe la suya en vez de «ya no está libre» (si no, la página
    olvidaría el único código de un turno que sí se hizo)."""
    r = reservar(c, servicio=c.sin_sena)
    assert r.estado == "confirmada"
    for cambio in ({"telefono": OTRO_TEL}, {"nombre": "Ana Pérez Gómez"}, {"ahora": mas(40)}):
        repetida = reservar(c, servicio=c.sin_sena, **({"ahora": mas(1)} | cambio))
        assert repetida.ya_existia and repetida.reserva_id == r.reserva_id
    assert accesos_de(r.reserva_id) == 1
    # Con otro código, el horario está ocupado como para cualquiera.
    with pytest.raises(HorarioOcupado):
        reservar(c, servicio=c.sin_sena, codigo=OTRO_COD, telefono=OTRO_TEL, ahora=mas(41))
    # Cancelada, el código ya no la trae: el horario queda libre y es una reserva nueva.
    cancelar(r.reserva_id, codigo=COD, ahora=mas(42))
    nueva = reservar(c, servicio=c.sin_sena, codigo=OTRO_COD, ahora=mas(43))
    assert not nueva.ya_existia and nueva.reserva_id != r.reserva_id


def test_sin_codigo_se_reserva_igual_y_no_queda_ningun_acceso(c):
    r = reservar(c, codigo=None)
    assert r.estado == "retenida" and accesos_de(r.reserva_id) == 0
    with pytest.raises(NoExiste):
        cancelar(r.reserva_id, codigo=COD, ahora=mas(1))


@pytest.mark.parametrize("codigo", [None, ""])
def test_sin_codigo_no_se_cancela_nada_y_el_negocio_tiene_su_propia_funcion(c, codigo):
    """None no quiere decir «el negocio»: un cuerpo vacío o un null que lleguen de afuera dan un error y no cancelan."""
    r = reservar(c)
    with pytest.raises(DatoInvalido):
        cancelar(r.reserva_id, codigo=codigo, ahora=mas(1))
    assert en_base(r.reserva_id).estado == "retenida"
    assert cancelar_por_el_negocio(r.reserva_id, ahora=mas(1)).estado == "cancelada"


@pytest.mark.parametrize("codigo", ["a" * 32, "ab" * 16, "0123456789" * 3 + "01", "abcdefghijk" * 2 + "abcdefghij"])
def test_al_reservar_no_se_acepta_un_codigo_que_se_adivina(c, codigo):
    """Lo elige quien reserva y el camino por código no cuenta intentos: una constante o una secuencia no sirven."""
    with pytest.raises(DatoInvalido, match="al azar"):
        reservar(c, codigo=codigo)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0


def test_los_codigos_nuevos_no_se_repiten_y_sirven_para_registrar():
    codigos = {accesos.nuevo() for _ in range(10_000)}
    assert len(codigos) == 10_000
    assert all(accesos.validar_para_registrar(codigo) == codigo for codigo in codigos)


@pytest.mark.parametrize("vacio", ["", "   "])
def test_un_codigo_vacio_al_ver_es_como_no_mandarlo(c, vacio):
    """Como dice el contrato: en los opcionales, un texto vacío es lo mismo que no mandarlo (los agentes suelen
    llenarlos con «»). Con el teléfono, se ve; sin teléfono, pide uno de los dos."""
    r = reservar(c)
    assert ver_reserva(r.reserva_id, TEL, codigo=vacio, ahora=mas(1)).reserva_id == r.reserva_id
    assert ver_reserva(r.reserva_id, vacio, codigo=COD, ahora=mas(1)).reserva_id == r.reserva_id
    with pytest.raises(DatoInvalido, match="hace falta el código"):
        ver_reserva(r.reserva_id, vacio, codigo=vacio, ahora=mas(1))
    # Para cancelar, el código es obligatorio: vacío no alcanza. Al reservar desde la web, tampoco se acepta.
    with pytest.raises(DatoInvalido):
        cancelar(r.reserva_id, codigo=vacio, ahora=mas(1))
    with pytest.raises(DatoInvalido, match="32 letras"):
        reservar(c, "10:00", codigo=vacio)
