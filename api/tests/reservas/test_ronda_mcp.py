"""Ronda de romper el conector MCP: lo que se arregló el 26/12/2026.

Un asistente que copia con un espacio de más, pone una coma o busca por ciudad no tiene que terminar diciéndole a la
persona algo que no es cierto.
"""

import pytest

from app.db import sesion
from app.reservas import catalogo

from . import ayudas as A
from .test_mcp_reservas import codigo_del_mail, demo, llamar, reservar  # noqa: F401 (demo es una fixture)
from .test_mcp_reservas import COD as COD_DEMO
from .test_mcp_reservas import TEL as TEL_DEMO
from .test_mcp_reservas import horario as horario_demo


def texto(resultado) -> str:
    return resultado.content[0].text


def negocios(**filtros) -> list[str]:
    resultado = llamar("buscar_negocios", filtros)
    assert not resultado.is_error, texto(resultado)
    return [encontrado["negocio_id"] for encontrado in resultado.structured_content["negocios"]]


# --- 1. La zona ---


@pytest.mark.parametrize("filtros", [{"zona": "La Plata"}, {"zona": "La Plata", "rubro": "dentista"}])
def test_buscar_en_la_plata_no_trae_negocios_de_mar_del_plata(base, filtros):
    """Son dos ciudades a más de 300 km: «La» se descarta por corta y «plata» está adentro de «Mar del Plata»."""
    with sesion() as s:
        A.negocio(s, "Dental Centro", zona="La Plata", direccion="Calle 7 1234", id="en-la-plata")
        A.negocio(s, "Dental Costa", zona="Mar del Plata", direccion="Av. Colón 2000", id="en-mar-del-plata")
        s.commit()
    assert negocios(**filtros) == ["en-la-plata"]


@pytest.mark.parametrize("zona, esperados", [
    ("Belgrano, CABA", ["en-belgrano"]), ("Belgrano CABA", ["en-belgrano"]), ("Palermo", ["en-palermo"]),
    ("CABA", ["en-belgrano", "en-palermo"]), ("Capital Federal", ["en-belgrano", "en-palermo"]),
    ("Belgrano, La Plata", ["en-city-bell"]), ("City Bell, La Plata", ["en-city-bell"]), ("La Plata", ["en-city-bell"]),
    ("C.A.B.A.", ["en-belgrano", "en-palermo"]), ("CABA o La Plata", ["en-belgrano", "en-palermo", "en-city-bell"]),
    ("7 y 50", []), ("...", []),
    ("Belgrano, CABA, Argentina", ["en-belgrano"]), ("barrio Palermo", ["en-palermo"]),
    ("Palermo o Belgrano, CABA", ["en-belgrano", "en-palermo"]), ("CABA y alrededores", ["en-belgrano", "en-palermo"]),
    ("cualquier barrio de CABA", ["en-belgrano", "en-palermo"]), ("Palermo, Buenos Aires", ["en-palermo"]),
    ("Provincia de Buenos Aires", []), ("Buenos Aires", []), ("Buenos Aires, Argentina", []), ("Rosario, Buenos Aires", []),
    ("toda CABA", ["en-belgrano", "en-palermo"]), ("Argentina", []),
])
def test_un_barrio_con_su_ciudad_no_es_toda_la_ciudad(base, zona, esperados):
    with sesion() as s:
        A.negocio(s, "Dental Uno", zona="CABA", localidad="caba", barrio="belgrano", id="en-belgrano")
        A.negocio(s, "Dental Dos", zona="CABA", localidad="caba", barrio="palermo", id="en-palermo")
        A.negocio(s, "Dental Tres", zona="City Bell", localidad="la-plata", barrio="city-bell", id="en-city-bell")
        s.commit()
    assert sorted(negocios(zona=zona)) == sorted(esperados)


def test_la_avenida_la_plata_no_es_la_ciudad(base):
    with sesion() as s:
        A.negocio(s, "Dental Boedo", zona="Boedo, CABA", direccion="Av. La Plata 1500", id="boedo")
        A.negocio(s, "Dental Centro", zona="La Plata", direccion="Calle 7 1234", id="platense")
        s.commit()
    for zona in ("La Plata", "La Plata, Buenos Aires", "La Plata, Provincia de Buenos Aires"):
        assert negocios(zona=zona) == ["platense"], zona
    assert negocios(zona="Av. La Plata") == ["boedo"]


@pytest.mark.parametrize("zona, esperados", [
    ("Mar del Plata", ["mdq"]), ("Mar del Plata, Provincia de Buenos Aires", ["mdq"]), ("Avellaneda", []),
    ("Pinamar, provincia de Buenos Aires", ["pinamar"]), ("Pinamar, Buenos Aires", ["pinamar"]),
    ("La Plata o Pinamar", ["pinamar", "platense"]), ("Belgrano, Rosario", []),
    ("Las Cañitas, CABA", ["palermo"]), ("Palermo Hollywood, CABA", ["palermo"]), ("Barrio Chino, CABA", ["belgrano"]),
    ("La Plata, Provincia de Buenos Aires", ["platense"]), ("Belgrano o La Plata", ["belgrano", "platense"]),
    ("CABA, Pinamar", ["belgrano", "palermo", "pinamar"]), ("CABA, GBA", ["belgrano", "palermo"]), ("CABA, Gran Buenos Aires", ["belgrano", "palermo"]),
    ("Belgrano, Pinamar", []), ("Barrio Norte", []), ("Belg", []), ("CABA, zona norte", ["belgrano", "palermo"]), ("CABA 1414", ["belgrano", "palermo"]), ("Palermo, C1414ABC, CABA", ["palermo"]),
    ("CABA, La Plata", ["belgrano", "palermo", "platense"]),
    ("todos los barrios de CABA", ["belgrano", "palermo"]), ("cualquier lugar de CABA", ["belgrano", "palermo"]), ("CABA - todas las zonas", ["belgrano", "palermo"]),
    ("CABA (todos los barrios)", ["belgrano", "palermo"]), ("por CABA", ["belgrano", "palermo"]), ("cerca del bosque, La Plata", ["platense"]), ("Centro, La Plata", []), ("centro de CABA", ["belgrano", "palermo"]), ("Belgrano R, CABA", ["belgrano"]), ("San Martín, La Plata", ["platense"]),
    ("CABA, Rosario", ["belgrano", "palermo"]), ("CABA, Martínez", ["belgrano", "palermo"]), ("Belgrano CABA, Palermo CABA", ["belgrano", "palermo"]),
    ("La Plata, Pcia. de Buenos Aires", ["platense"]), ("La Plata, Prov. de Buenos Aires", ["platense"]), ("Pinamar, Pcia. de Bs. As.", ["pinamar"]),
    ("Belgrano CABA o La Plata", ["belgrano", "platense"]), ("Recoleta, CABA", []), ("Belgrano, La Plata", ["platense"]), ("La Plata, Rosario", ["platense"]), ("Palermo, Belgrano o alrededores", ["belgrano", "palermo"]),
    ("Belgrano, Provincia de Buenos Aires", []), ("Palermo, Belgrano y Recoleta, CABA", ["belgrano", "palermo"]),
])
def test_la_zona_no_mezcla_ciudades_ni_esconde_otras(base, zona, esperados):
    with sesion() as s:
        A.negocio(s, "Uno", zona="La Plata", direccion="Av. San Martín 500", id="platense")
        A.negocio(s, "Dos", zona="Mar del Plata", direccion="Av. Colón 2000", id="mdq")
        A.negocio(s, "Tres", zona="Pinamar", direccion="Av. Bunge 100", id="pinamar")
        A.negocio(s, "Cuatro", zona="CABA", localidad="caba", barrio="palermo", id="palermo")
        A.negocio(s, "Cinco", zona="CABA", localidad="caba", barrio="belgrano", id="belgrano")
        s.commit()
    assert sorted(negocios(zona=zona)) == esperados


def test_la_provincia_al_lado_de_una_ciudad_no_estorba_ni_trae_un_barrio_de_caba(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Rosario, Santa Fe", id="rosario")
        A.negocio(s, "Dos", zona="Palermo", direccion="Av. Santa Fe 3500", id="palermo")
        A.negocio(s, "Tres", zona="Pinamar", direccion="Av. Bunge 100", id="pinamar")
        A.negocio(s, "Cuatro", zona="Gonnet", localidad="la-plata", barrio="gonnet", id="gonnet")
        s.commit()
    assert negocios(zona="Pinamar, Provincia de Buenos Aires") == ["pinamar"]
    assert negocios(zona="Gonnet, Provincia de Buenos Aires") == ["gonnet"]
    assert negocios(zona="Palermo, Provincia de Buenos Aires") == []
    assert negocios(zona="Rosario, Santa Fe") == ["rosario"]  # «Av. Santa Fe 3500» es una calle


def test_un_lugar_adentro_de_otro_y_una_calle_con_nombre_de_ciudad(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Centro, La Plata", localidad="la-plata", barrio="centro", id="centro-lp")
        A.negocio(s, "Dos", zona="Pinamar, centro", id="pinamar")
        A.negocio(s, "Tres", zona="Cariló, Pinamar", id="carilo")
        A.negocio(s, "Cuatro", zona="Rosario, Santa Fe", id="rosario")
        A.negocio(s, "Cinco", zona="CABA", localidad="caba", barrio="belgrano", direccion="Av. Santa Fe 5000", id="belgrano")
        s.commit()
    for zona, esperados in (("Centro de Pinamar", ["pinamar"]), ("Centro de Rosario", []), ("Centro de Mar del Plata", []), ("Centro de Necochea", []),
                            ("Centro de City Bell", []), ("Centro Miramar", []),
                            ("San Carlos de Bariloche", []), ("Belgrano Córdoba", []), ("Cariló, Pinamar", ["carilo"]),
                            ("Santa Fe, CABA", ["belgrano"]), ("Santa Fe CABA", ["belgrano"]), ("Rosario o CABA", ["belgrano", "rosario"]),
                            ("CABA, Rosario", ["belgrano"]), ("Moreno, La Plata", ["centro-lp"]), ("en Belgrano, CABA", ["belgrano"]), ("en Palermo, CABA", []),
                            ("el centro de La Plata", ["centro-lp"]), ("dentro de La Boca, CABA", []), ("barrios de Palermo y Belgrano, CABA", ["belgrano"]), ("en City Bell, La Plata", [])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_las_calles_las_esquinas_y_el_centro(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Palermo, CABA", direccion="Av. Santa Fe 3500 y Callao", id="esquina")
        A.negocio(s, "Dos", zona="Recoleta, CABA", direccion="Av. Callao 1200", id="callao")
        A.negocio(s, "Tres", zona="Rosario, Santa Fe", id="rosario")
        A.negocio(s, "Cuatro", zona="Almagro, CABA", direccion="Av. Corrientes 3800", id="almagro")
        A.negocio(s, "Cinco", zona="Centro, La Plata", localidad="la-plata", barrio="centro", id="centro")
        s.commit()
    for zona, esperados in (("Santa Fe y Callao", ["esquina"]), ("Santa Fe, Palermo", ["esquina"]), ("Corrientes, Almagro", ["almagro"]),
                            ("en el centro", ["centro"]), ("el centro", ["centro"]), ("Centro o Tolosa", ["centro"]),
                            ("Palermo y Recoleta", ["callao", "esquina"])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_un_texto_con_solo_signos_no_trae_a_todos(base):
    with sesion() as s:
        A.negocio(s, "T&T Peluquería", zona="La Plata", id="tyt")
        A.negocio(s, "Dental Costa", zona="La Plata", id="otro")
        s.commit()
    assert negocios(texto="...") == [] and negocios(texto="T&T") == ["tyt"]


# --- 2. El número de reserva mal copiado ---


@pytest.mark.parametrize("cambiar", [lambda i: f" {i}", lambda i: f"{i}\n", str.upper], ids=["espacio", "salto", "mayusculas"])
@pytest.mark.parametrize("con", [{"codigo": COD_DEMO}, {"telefono": TEL_DEMO}], ids=["codigo", "telefono"])
def test_un_numero_de_reserva_con_un_espacio_o_en_mayusculas_no_es_una_reserva_que_no_existe(demo, cambiar, con):  # noqa: F811
    """Vale igual, o el error dice que el número está mal copiado (como ya hace el código): nunca «no encontramos»."""
    hecha = reservar(horario_id=horario_demo("demo-limpieza")).structured_content["reserva_id"]
    codigo_del_mail(hecha)
    vista = llamar("ver_reserva", {"reserva_id": cambiar(hecha), **con})
    assert "No encontramos una reserva" not in texto(vista)


# --- 3. El texto con signos ---


@pytest.mark.parametrize("busqueda", ["Dental Centro, La Plata", "«Dental Centro»", "Dental Centro."])
def test_una_coma_o_unas_comillas_no_esconden_a_un_negocio_que_existe(base, busqueda):
    with sesion() as s:
        A.negocio(s, "Dental Centro", zona="La Plata", direccion="Calle 7 1234", id="en-la-plata")
        s.commit()
    assert negocios(texto=busqueda) == ["en-la-plata"]


def test_un_numero_con_otra_forma_no_se_toca(demo):  # noqa: F811
    assert "No encontramos una reserva" in texto(llamar("ver_reserva", {"reserva_id": "ABC-1", "telefono": TEL_DEMO}))


def test_un_barrio_dicho_de_otra_manera_y_un_negocio_sin_ficha(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="City Bell", id="citybell")
        A.negocio(s, "Dos", zona="Palermo, CABA", id="palermo")
        A.negocio(s, "Tres", zona="Necochea", id="necochea")
        A.negocio(s, "Cuatro", zona="La Plata", id="platense")
        A.negocio(s, "Cinco", zona="CABA", localidad="caba", barrio="parque-avellaneda", id="parque")
        A.negocio(s, "Seis", zona="Avellaneda", id="avellaneda")
        A.negocio(s, "Siete", zona="Zona Norte, GBA", id="gba")
        s.commit()
    for zona, esperados in (("City Bell, Provincia de Buenos Aires", ["citybell"]), ("barrios de Palermo y City Bell", ["citybell", "palermo"]),
                            ("Palermo Hollywood, CABA", ["palermo"]), ("Palermo Soho, CABA", ["palermo"]), ("Avellaneda", ["avellaneda"]),
                            ("La Plata o Necochea", ["citybell", "necochea", "platense"]), ("Parque Avellaneda", ["parque"]), ("zona norte", ["gba"])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_mar_de_la_plata_dos_barrios_con_su_ciudad_y_el_abasto(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="La Plata", id="platense")
        A.negocio(s, "Dos", zona="Mar del Plata", id="mdq")
        A.negocio(s, "Tres", zona="Rosario", direccion="Av. Belgrano 500", id="rosario")
        A.negocio(s, "Cuatro", zona="CABA", localidad="caba", barrio="balvanera", id="balvanera")
        A.negocio(s, "Cinco", zona="CABA", localidad="caba", barrio="palermo", id="palermo")
        A.negocio(s, "Seis", zona="Pinamar, centro", id="pinamar")
        A.negocio(s, "Siete", zona="Tolosa", localidad="la-plata", barrio="tolosa", id="tolosa")
        s.commit()
    for zona, esperados in (("Mar de la Plata", ["mdq"]), ("Belgrano o Palermo, CABA", ["palermo"]), ("Centro o Tolosa, La Plata", ["tolosa"]),
                            ("Palermo, CABA, Provincia de Buenos Aires", ["palermo"]), ("Abasto, CABA", ["balvanera"]),
                            ("Barrio Abasto, Capital Federal", ["balvanera"]), ("Abasto, La Plata", []), ("Tolosa/La Plata", ["tolosa"]), ("Palermo/CABA", ["palermo"]), ("Calle 7 e/ 50", []),
                            ("Tolosa Entre Ríos", []), ("Palermo Necochea", []), ("Palermo Viejo", ["palermo"]), ("Palermo cerca del subte, CABA", ["palermo"]), ("Palermo/Tolosa", ["palermo", "tolosa"]), ("Pinamar o La Plata", ["pinamar", "platense", "tolosa"])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_la_zona_norte_del_gran_buenos_aires_y_las_palabras_cortadas(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="San Isidro, GBA zona norte", id="norte")
        A.negocio(s, "Dos", zona="Quilmes, GBA zona sur", id="sur")
        A.negocio(s, "Tres", zona="Capital Federal", id="capital")
        A.negocio(s, "Cuatro", zona="Barrio Norte, CABA", id="barrio")
        s.commit()
    for zona, esperados in (("zona norte GBA", ["norte"]), ("GBA zona sur", ["sur"]), ("Zona Sur, GBA", ["sur"]), ("GBA", ["norte", "sur"]),
                            ("Cap. Fed.", ["barrio", "capital"]), ("Buenos Aires ciudad", ["barrio", "capital"]), ("ciudad Buenos Aires", ["barrio", "capital"]), ("cap fed", ["barrio", "capital"]), ("Quilm", ["sur"])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_la_ciudad_adelante_de_dos_barrios_y_los_lugares_que_se_llaman_ciudad_o_barrio(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Rosario", direccion="Av. Belgrano 500", id="rosario")
        A.negocio(s, "Dos", zona="La Plata", direccion="Av. Belgrano y 7", id="platense")
        A.negocio(s, "Tres", zona="CABA", localidad="caba", barrio="belgrano", id="belgrano")
        A.negocio(s, "Cuatro", zona="Puerto Madero, CABA", localidad="caba", barrio="puerto-madero", id="madero")
        A.negocio(s, "Cinco", zona="Parque Patricios, CABA", id="patricios")
        A.negocio(s, "Seis", zona="Lanús", direccion="Av. Evita 300", id="lanus")
        A.negocio(s, "Siete", zona="Ciudad Evita, La Matanza", id="evita")
        A.negocio(s, "Ocho", zona="Pinamar, centro", id="pinamar")
        s.commit()
    for zona, esperados in (("CABA, Palermo o Belgrano", ["belgrano"]), ("CABA (Palermo o Belgrano)", ["belgrano"]),
                            ("Capital Federal, Palermo o Belgrano", ["belgrano"]), ("Ciudad Madero", []), ("Barrio Parque", []),
                            ("Ciudad Evita", ["evita"]), ("ciudad de Pinamar", ["pinamar"]), ("ciudad Pinamar", ["pinamar"]), ("barrio Puerto Madero", ["madero"]),
                            ("Centro, Pinamar o La Plata", ["pinamar", "platense"]), ("La Plata o Pinamar", ["pinamar", "platense"])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_dos_barrios_sin_coma_el_centro_de_un_barrio_y_dos_ciudades(base):
    with sesion() as s:
        for barrio in ("palermo", "recoleta", "belgrano", "nunez"):
            A.negocio(s, barrio, zona="CABA", localidad="caba", barrio=barrio, id=barrio)
        A.negocio(s, "Cinco", zona="Gonnet, La Plata", id="gonnet")
        A.negocio(s, "Seis", zona="La Plata", direccion="Calle 7 y 50", id="platense")
        s.commit()
    ciudad = ["belgrano", "nunez", "palermo", "recoleta"]
    for zona, esperados in (("Palermo Recoleta, CABA", ["palermo", "recoleta"]), ("Palermo Belgrano, CABA", ["belgrano", "palermo"]),
                            ("centro de Palermo, CABA", ["palermo"]), ("CABA y Gonnet", [*ciudad[:1], "gonnet", *ciudad[1:]]),
                            ("Palermo y La Plata", ["gonnet", "palermo", "platense"]), ("Palermo, CABA y Gonnet", ["gonnet", "palermo"]),
                            ("Palermo y Belgrano, CABA", ["belgrano", "palermo"]), ("7 y 50, La Plata", ["gonnet", "platense"]),
                            ("CABA y La Plata", [*ciudad[:1], "gonnet", *ciudad[1:3], "platense", "recoleta"])):
        assert sorted(negocios(zona=zona)) == esperados, zona


def test_buenos_aires_ciudad_encuentra_a_ciudad_de_buenos_aires(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Ciudad de Buenos Aires", id="uno")
        A.negocio(s, "Dos", zona="Pinamar, Buenos Aires", id="dos")
        s.commit()
    assert negocios(zona="Buenos Aires ciudad") == negocios(zona="Ciudad Buenos Aires") == ["uno"]


def test_el_centro_es_el_de_la_ciudad_que_se_nombro_y_una_esquina_no_son_dos_lugares(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="La Plata", localidad="la-plata", barrio="centro", id="platense")
        A.negocio(s, "Dos", zona="CABA", localidad="caba", barrio="recoleta", id="recoleta")
        A.negocio(s, "Tres", zona="CABA", localidad="caba", barrio="belgrano", id="belgrano")
        s.commit()
    for zona, prohibido in (("Centro o Retiro, CABA", "platense"), ("Centro y Recoleta, CABA", "platense"), ("Belgrano y 7, La Plata", "belgrano"),
                            ("Belgrano o Centro, CABA", "platense"), ("Av. La Plata y Belgrano, CABA", "platense")):
        assert prohibido not in negocios(zona=zona), zona
    assert negocios(zona="Centro y Tolosa, La Plata") == ["platense"] and "recoleta" in negocios(zona="Centro y Recoleta, CABA")
    assert sorted(negocios(zona="Belgrano y La Plata")) == ["belgrano", "platense"]
    assert sorted(negocios(zona="Gonnet, CABA")) == sorted(negocios(zona="Centro, CABA")) == ["belgrano", "recoleta"]
    assert sorted(negocios(zona="Belgrano, CABA, La Plata")) == ["belgrano", "platense"]


def test_una_calle_con_nombre_de_barrio_no_es_el_barrio(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Gonnet", localidad="la-plata", barrio="gonnet", direccion="Camino Gral. Belgrano 2500", id="gonnet")
        A.negocio(s, "Dos", zona="CABA", localidad="caba", barrio="balvanera", direccion="Av. Belgrano 2200", id="balvanera")
        A.negocio(s, "Tres", zona="CABA", localidad="caba", barrio="belgrano", id="belgrano")
        A.negocio(s, "Cuatro", zona="CABA", direccion="Av. Santa Fe 3500, Palermo", id="palermo")
        A.negocio(s, "Cinco", zona="Mar del Plata", direccion="Belgrano 500", id="mdq")
        A.negocio(s, "Seis", zona="CABA", direccion="Juramento 2100 (Belgrano)", id="juramento")
        s.commit()
    de_belgrano = ["belgrano", "juramento"]
    for zona, esperados in (("Palermo y Belgrano", [*de_belgrano, "palermo"]), ("Belgrano o Palermo, CABA", [*de_belgrano, "palermo"]),
                            ("Belgrano, CABA", de_belgrano), ("Palermo, CABA", ["palermo"])):
        assert sorted(negocios(zona=zona)) == esperados, zona
    for zona in ("Palermo o Belgrano", "Belgrano o Palermo", "Palermo, Belgrano"):
        assert sorted(negocios(zona=zona)) == [*de_belgrano, "palermo"], zona
    assert negocios(zona="Belgrano, Mar del Plata") == ["mdq"]  # ahí es la calle
    assert "balvanera" in negocios(zona="Belgrano")  # la calle, sola y tal cual, se sigue encontrando
    assert negocios(zona="Av. Belgrano 2200") == ["balvanera"]


def test_dos_barrios_que_estan_en_las_dos_ciudades_cada_uno_con_la_suya(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="CABA", localidad="caba", barrio="recoleta", id="recoleta")
        A.negocio(s, "Dos", zona="CABA", localidad="caba", barrio="palermo", id="palermo")
        A.negocio(s, "Tres", zona="Barrio Norte, La Plata", id="norte")
        s.commit()
    assert sorted(negocios(zona="Barrio Norte, La Plata y Palermo, CABA")) == ["norte", "palermo"]


@pytest.mark.parametrize("direccion, barrio", [
    ("Av. Santa Fe 3500 Palermo", True), ("Av. Santa Fe 3500, Palermo", True), ("Palermo, Av. Santa Fe 3500", True),
    ("Palermo Av. Santa Fe 3500", True), ("Honduras 4800 Palermo", True), ("Honduras 4800, Palermo 1414", True),
    ("Av. Santa Fe Palermo", True), ("Calle Honduras 4800 1° B Palermo", True), ("Palermo - Honduras 4800", True),
    ("Honduras 4800 (Palermo)", True), ("Thames y Honduras, Palermo", True), ("Palermo", True),
    ("Av. Palermo 200", False), ("Palermo 200", False), ("Av. Palermo", False), ("Calle Palermo y 7", False),
    ("Palermo y 7", False), ("Camino Gral. Palermo 2500", False), ("Av. Rivadavia y Palermo", False)])
def test_el_barrio_se_lee_despues_de_la_calle_aunque_no_haya_coma(base, direccion, barrio):
    with sesion() as s:
        A.negocio(s, "Uno", zona="CABA", direccion=direccion, id="uno")
        s.commit()
    assert negocios(zona="Palermo, CABA") == (["uno"] if barrio else [])


def test_el_barrio_despues_de_una_esquina_de_la_plata(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="La Plata", direccion="Calle 473 y 14 City Bell", id="uno")
        A.negocio(s, "Dos", zona="La Plata", direccion="Calle 14 entre 473 y 474 City Bell", id="dos")
        s.commit()
    assert sorted(negocios(zona="City Bell, La Plata")) == ["dos", "uno"]


@pytest.mark.parametrize("cargada, pedida", [
    ("Urquiza, CABA", "Villa Urquiza, CABA"), ("Once, CABA", "Balvanera, CABA"), ("Microcentro, CABA", "San Nicolás, CABA"),
    ("Las Cañitas, CABA", "Palermo, CABA"), ("Boca, CABA", "La Boca, CABA"), ("Barrio Norte, CABA", "Recoleta, CABA"),
    ("Villa del Parque / Devoto", "Villa Devoto"), ("Olmos, La Plata", "Lisandro Olmos, La Plata")])
def test_un_barrio_se_encuentra_con_cualquiera_de_sus_nombres(base, cargada, pedida):
    with sesion() as s:
        A.negocio(s, "Uno", zona=cargada, id="uno")
        A.negocio(s, "Dos", zona="Urquiza, Rosario", id="rosario")
        s.commit()
    assert negocios(zona=pedida) == ["uno"]


def test_una_esquina_con_nombre_de_barrio_no_achica(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="CABA", localidad="caba", barrio="recoleta", direccion="Av. Pueyrredón 1500 y Santa Fe", id="recoleta")
        A.negocio(s, "Dos", zona="CABA", localidad="caba", barrio="villa-pueyrredon", id="pueyrredon")
        A.negocio(s, "Tres", zona="CABA", localidad="caba", barrio="monserrat", direccion="Av. Belgrano 1200", id="monserrat")
        s.commit()
    for zona in ("Santa Fe y Pueyrredón, CABA", "Pueyrredón esq. Santa Fe, CABA", "Belgrano y Entre Ríos, CABA", "CABA, Rivadavia y Boedo",
                 "Belgrano al 1200, CABA", "Belgrano 1300, CABA"):
        assert sorted(negocios(zona=zona)) == ["monserrat", "pueyrredon", "recoleta"], zona
    assert negocios(zona="Santa Fe y Pueyrredón") == ["recoleta"]
    assert negocios(zona="Belgrano 1200, CABA") == ["monserrat"]  # con la dirección entera, ese negocio


def test_el_centro_de_buenos_aires_no_es_el_de_la_plata(base):
    with sesion() as s:
        A.negocio(s, "Dental Centro", zona="La Plata", localidad="la-plata", barrio="centro", id="platense")
        A.negocio(s, "Dental Centro", zona="Mar del Plata", id="mdq")
        A.negocio(s, "Tres", zona="CABA", localidad="caba", barrio="san-nicolas", id="porteno")
        s.commit()
    for zona in ("Centro de Buenos Aires", "Centro, Buenos Aires", "centro de Bs As", "Centro Bs. As."):
        assert negocios(zona=zona) == ["porteno"], zona
    assert negocios(zona="Centro, La Plata, Buenos Aires") == ["platense"]
    # Por el nombre pasa lo mismo: «Mar del Plata» tiene adentro las letras de «la» y «plata».
    for texto in ("Dental Centro, La Plata", "dental centro la plata"):
        assert negocios(texto=texto) == ["platense"], texto
    assert negocios(texto="dental centro mar del plata") == negocios(texto="dental centro mar de la plata") == ["mdq"]


def test_buenos_aires_despues_de_otra_ciudad_es_la_provincia(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="CABA", localidad="caba", barrio="palermo", id="porteno")
        A.negocio(s, "Dos", zona="La Plata", localidad="la-plata", barrio="centro", id="platense")
        A.negocio(s, "Tres", zona="Pinamar ciudad, Buenos Aires", id="pinamar")
        s.commit()
    for zona in ("Pinamar centro, Buenos Aires", "Mar del Plata centro, Buenos Aires", "Tandil, centro, Buenos Aires"):
        assert negocios(zona=zona) == [], zona
    for zona in ("La Plata centro, Buenos Aires", "La Plata, Centro, Buenos Aires", "La Plata ciudad, Buenos Aires"):
        assert negocios(zona=zona) == ["platense"], zona
    assert negocios(zona="Pinamar ciudad, Buenos Aires") == ["pinamar"]
    for zona in ("CABA", "Buenos Aires ciudad", "Palermo, Buenos Aires ciudad", "el centro de la ciudad de Buenos Aires"):
        assert negocios(zona=zona) == ["porteno"], zona


def test_bs_as_es_buenos_aires(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Ciudad de Buenos Aires", id="uno")
        A.negocio(s, "Dos", zona="Palermo, Ciudad de Bs. As.", id="dos")
        A.negocio(s, "Tres", zona="Pinamar, Bs. As.", id="tres")
        s.commit()
    for zona in ("Ciudad de Bs. As.", "Ciudad de Bs As", "Ciudad Autónoma de Bs. As.", "CABA", "Ciudad de Buenos Aires"):
        assert sorted(negocios(zona=zona)) == ["dos", "uno"], zona
    assert negocios(zona="Pinamar, Bs. As.") == negocios(zona="Pinamar, Buenos Aires") == ["tres"]


def test_la_zona_se_lee_una_vez_por_busqueda_y_no_una_por_negocio(base, monkeypatch):
    with sesion() as s:
        for n in range(5):
            A.negocio(s, f"Negocio {n}", zona="CABA", id=f"n{n}")
        s.commit()
    leer, veces = catalogo._leer_lugar, []
    monkeypatch.setattr(catalogo, "_leer_lugar", lambda zona: veces.append(zona) or leer(zona))
    catalogo._los_lugares.cache_clear()
    negocios(zona="Palermo Hollywood y una cuadra, CABA")
    assert len(veces) == 1


def test_una_ciudad_que_se_llama_como_un_barrio_no_trae_el_barrio(base):
    with sesion() as s:
        for barrio in ("flores", "parque-chacabuco", "san-nicolas"):
            A.negocio(s, "Uno", zona="CABA", localidad="caba", barrio=barrio, id=barrio)
        A.negocio(s, "Dos", zona="Las Flores, Buenos Aires", id="las-flores")
        s.commit()
    assert negocios(zona="Las Flores") == negocios(zona="en Las Flores, Buenos Aires") == ["las-flores"]
    assert negocios(zona="Chacabuco, Buenos Aires") == negocios(zona="San Nicolás, Buenos Aires") == []
    for zona in ("Flores, CABA", "en el barrio de Flores, CABA", "los alrededores de Flores, CABA"):
        assert negocios(zona=zona) == ["flores"], zona
    assert sorted(negocios(zona="los alrededores de Flores")) == ["flores", "las-flores"]
    assert negocios(zona="Chacabuco, CABA") == negocios(zona="Parque Chacabuco") == ["parque-chacabuco"]
    assert negocios(zona="San Nicolás, CABA") == ["san-nicolas"]


def test_un_negocio_que_solo_dice_su_barrio_es_de_esa_ciudad(base):
    with sesion() as s:
        for zona in ("Caballito", "Palermo", "Gonnet", "Palermo, Buenos Aires", "Abasto", "Centro", "Belgrano, Rosario", "Flores, Pinamar",
                     "Palermo, Provincia de Bs. As."):
            A.negocio(s, "Uno", zona=zona, id=zona)
        s.commit()
    assert negocios(zona="Caballito, CABA") == ["Caballito"] and negocios(zona="Gonnet, La Plata") == ["Gonnet"]
    assert sorted(negocios(zona="CABA")) == ["Caballito", "Palermo", "Palermo, Buenos Aires"]
    assert negocios(zona="La Plata") == ["Gonnet"]
    assert sorted(negocios(zona="Las Cañitas")) == ["Palermo", "Palermo, Buenos Aires"]


def test_un_apodo_no_trae_la_ciudad_que_se_llama_como_su_barrio(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="San Nicolás de los Arroyos, Buenos Aires", id="arroyos")
        A.negocio(s, "Dos", zona="San Nicolás, CABA", id="porteno")
        s.commit()
    for zona in ("Microcentro", "Tribunales", "Microcentro, CABA"):
        assert negocios(zona=zona) == ["porteno"], zona


def test_una_ciudad_de_la_provincia_no_es_la_calle_de_otro_lado(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Rosario", direccion="San Martín 900", id="rosario")
        A.negocio(s, "Dos", zona="Mar del Plata", direccion="Av. Colón 2000", id="mdq")
        A.negocio(s, "Tres", zona="San Martín", direccion="Mitre 100", id="sanmartin")
        s.commit()
    assert negocios(zona="San Martín, Buenos Aires") == negocios(zona="San Martín, Provincia de Buenos Aires") == ["sanmartin"]
    assert negocios(zona="Colón, Buenos Aires") == []
    assert negocios(zona="Av. Colón 2000, Buenos Aires") == ["mdq"]


def test_un_lugar_que_no_esta_en_las_listas_achica_si_algun_negocio_lo_dice(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Manuel B. Gonnet, La Plata", id="gonnet")
        A.negocio(s, "Dos", zona="City Bell, La Plata", id="citybell")
        A.negocio(s, "Tres", zona="Barrio Aeropuerto, La Plata", id="aeropuerto")
        s.commit()
    assert negocios(zona="Manuel B. Gonnet, La Plata") == negocios(zona="Gonnet, La Plata") == ["gonnet"]
    assert negocios(zona="Aeropuerto, La Plata") == ["aeropuerto"]
    assert sorted(negocios(zona="cerca del bosque, La Plata")) == ["aeropuerto", "citybell", "gonnet"]


def test_un_nombre_con_el_signo_suelto_encuentra_solo_a_ese_negocio(base):
    with sesion() as s:
        for nombre in ("T & T Peluquería", "Dental Costa", "Estética Sol"):
            A.negocio(s, nombre, id=nombre)
        s.commit()
    assert negocios(texto="T & T") == ["T & T Peluquería"]


def test_despues_de_una_calle_un_barrio_no_es_parte_de_su_nombre(base):
    estan = ("Av. Santa Fe Palermo local 12", "Av. Scalabrini Ortiz Palermo Piso 3", "Av. Santa Fe Palermo 1° B", "Santa Fe Palermo 3500",
             "Av. Santa Fe y Callao Palermo 3° piso", "Av. Corrientes esq. Medrano Palermo 2° B", "Av. Santa Fe 3500 Palermo 1425",
             "Av. Cabildo Belgrano 1428", "Av. Rivadavia Flores CABA 1406", "Av. San Juan Flores 1232", "Av. San Martín Palermo 1417")
    no_estan = ("Av. Palermo 1500", "Palermo 1500", "Av. Venancio Flores 3500", "Av. Gral. Belgrano 500", "Manuel Belgrano 500",
                "Santa Fe y Palermo 1500", "Belgrano N° 500", "Belgrano al 500", "Belgrano nro. 500", "Belgrano y 7", "Calle Belgrano")
    with sesion() as s:
        for n, direccion in enumerate((*estan, *no_estan)):
            A.negocio(s, "Uno", zona="CABA", direccion=direccion, id=f"n{n}")
        s.commit()
    salen = {*negocios(zona="Palermo, CABA"), *negocios(zona="Belgrano, CABA"), *negocios(zona="Flores, CABA")}
    assert [d for n, d in enumerate((*estan, *no_estan)) if f"n{n}" in salen] == list(estan)


def test_un_apodo_que_es_un_apellido_no_se_busca_en_la_direccion_y_dos_barrios_con_y(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Caballito, CABA", direccion="Av. Honorio Pueyrredón 1200", id="honorio")
        A.negocio(s, "Dos", zona="Recoleta, CABA", direccion="Pueyrredón Nº 1200", id="recoleta")
        A.negocio(s, "Tres", zona="Caballito y Almagro", id="dos")
        s.commit()
    assert negocios(zona="Villa Pueyrredón") == []
    assert sorted(negocios(zona="CABA")) == ["dos", "honorio", "recoleta"] and negocios(zona="Almagro, CABA") == ["dos"]


def test_la_direccion_de_otra_ciudad_no_nombra_un_barrio_y_una_direccion_entera_achica(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="Gonnet, La Plata", direccion="Cno. Belgrano 2500", id="camino")
        A.negocio(s, "Dos", zona="La Plata", direccion="Galería Belgrano", id="galeria")
        A.negocio(s, "Tres", zona="La Plata", direccion="Calle 7 1234", id="siete")
        A.negocio(s, "Cuatro", zona="CABA", direccion="Bvd. Belgrano 100", id="bulevar")
        A.negocio(s, "Cinco", zona="", direccion="Honduras 4800, Palermo", id="palermo")
        s.commit()
    assert negocios(zona="Palermo o Belgrano") == negocios(zona="Belgrano y Palermo") == ["palermo"]
    assert negocios(zona="Belgrano, CABA") == []
    assert negocios(zona="Calle 7 1234, La Plata") == ["siete"]
    assert sorted(negocios(zona="Calle 7 9999, La Plata")) == ["camino", "galeria", "siete"]


def test_el_codigo_postal_no_achica_y_la_ciudad_es_la_de_la_ficha(base):
    with sesion() as s:
        A.negocio(s, "Uno", zona="La Plata", direccion="Calle 7 1234", id="siete")
        A.negocio(s, "Dos", zona="La Plata", direccion="Calle 50 1900", id="cincuenta")
        A.negocio(s, "Tres", zona="San Isidro", direccion="Panamericana km 20, mano a Capital Federal", id="sanisidro")
        A.negocio(s, "Cuatro", zona="CABA", localidad="caba", barrio="boedo", direccion="La Plata 1500", id="boedo")
        A.negocio(s, "Cinco", zona="Consultorio", direccion="Diagonal 74 1500, La Plata 1900", id="diagonal")
        s.commit()
    for zona in ("La Plata", "La Plata 1900", "La Plata (1900)", "La Plata, CP 1900"):
        assert sorted(negocios(zona=zona)) == ["cincuenta", "diagonal", "siete"], zona
    assert negocios(zona="CABA") == ["boedo"]
