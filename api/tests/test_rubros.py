"""Los rubros: cada uno con sus textos propios, y los mismos en la API, en el informe y en la portada."""

import re
from pathlib import Path

import pytest

from app import gestion
from app.analisis import buscar_local, extraer_heuristico, tipo_de_fuente
from app.consultas import RUBROS, consultas_para
from app.lectura import parece_nombre
from app.motores import demo
from app.nombres import es_el_mismo
from app.recomendaciones import ACCIONES, EJEMPLOS_RESENAS
from tests.test_api import cliente  # noqa: F401 (la misma API de prueba, con su base aparte)

WEB = Path(__file__).parents[2] / "web" / "lib"
DE_SIEMPRE = ["gastronomia", "odontologia", "estetica", "ropa", "alojamiento", "abogados", "suplementos"]
NUEVOS = [r for r in RUBROS if r not in DE_SIEMPRE]


def test_cada_rubro_tiene_lo_suyo():
    todas = [c for r in RUBROS.values() for c in r["consultas"]]
    assert len(todas) == len(set(todas)), "una consulta está en dos rubros"
    for rid, r in RUBROS.items():
        assert r["grupo"] and len(r["consultas"]) == 10 and all("{zona}" in c for c in r["consultas"]), rid
        assert " de el " not in " ".join(c["consulta"] for c in consultas_para(rid, "el centro de La Plata", "Local")), rid
        assert rid in EJEMPLOS_RESENAS and rid in gestion.SINGULAR and len(gestion.PREGUNTAS[rid]) == 4, rid
        assert len(set(demo.NEGOCIOS[rid])) >= 8 and demo.FUENTES[rid], rid
    # Ninguno usa los textos de otro (los siete primeros comparten alguna pregunta suelta, no la lista entera).
    for textos in (EJEMPLOS_RESENAS, gestion.SINGULAR, {k: tuple(v) for k, v in gestion.PREGUNTAS.items()},
                   {k: tuple(v) for k, v in demo.NEGOCIOS.items()}):
        assert len(set(textos.values())) == len(textos) == len(RUBROS)


def test_la_portada_y_el_informe_tienen_los_mismos_rubros():
    portada = (WEB / "portada.ts").read_text(encoding="utf-8")
    bloque = portada[portada.index("export const PARA_QUIENES"):]
    listas = re.findall(r"rubros: \[(.*?)\]", bloque[:bloque.index("\n];")], re.S)
    ofrecidos = [n for lista in listas for n in re.findall(r'"([^"]+)"', lista)]
    assert sorted(ofrecidos) == sorted(r["nombre"] for r in RUBROS.values()), "la portada ofrece lo que se mide, ni más ni menos"
    informe = (WEB / "informe.ts").read_text(encoding="utf-8")
    bloque = informe[informe.index("const SUSTANTIVOS"):]
    assert set(re.findall(r"^  (\w+): \{ uno:", bloque[:bloque.index("\n};")], re.M)) == set(RUBROS)


@pytest.mark.parametrize("rubro", NUEVOS)
def test_diagnostico_y_gestion_de_cada_rubro_nuevo(cliente, rubro):  # noqa: F811
    local = demo.NEGOCIOS[rubro][0]
    d = cliente.post("/api/diagnosticos", json={"local": local, "zona": "Tolosa", "rubro": rubro}).json()
    d = cliente.get(f"/api/diagnosticos/{d['id']}").json()
    assert d["estado"] == "listo" and d["rubro_nombre"] == RUBROS[rubro]["nombre"]
    competidores = {c["nombre"] for c in d["resumen"]["competidores"]}
    assert competidores and competidores <= set(demo.NEGOCIOS[rubro]) - {local}
    assert "ideal para ir en grupo" not in " ".join(r["texto"] for r in d["respuestas"])
    c = cliente.post(f"/api/locales/{d['local_id']}/gestion/contenidos").json()
    assert f"{gestion.SINGULAR[rubro]} en Tolosa" in c["descripcion"]
    assert [f["pregunta"] for f in c["faqs"]][1:] == gestion.PREGUNTAS[rubro]


def test_cuidados_de_salud_y_de_asesoramiento():
    for rubro, dice in (("psicologia", "no confirmes que la persona es paciente"), ("kinesiologia", "no prometas curas"),
                        ("veterinarias", "no indiques remedios"), ("contadores", "no des asesoramiento impositivo"),
                        ("gimnasios", "no prometas resultados físicos"), ("inmobiliarias", "no prometas precios")):
        info = {"nombre": "Uno", "rubro": rubro, "rubro_nombre": RUBROS[rubro]["nombre"], "zona": "Tolosa"}
        assert dice in gestion._pedido(info, {}, []), rubro


def test_fuentes_de_los_rubros_nuevos():
    for dominio, tipo in (("colescba.org.ar", "Colegio de Escribanos"), ("colegio-escribanos.org.ar", "Colegio de Escribanos"),
                          ("cpba.com.ar", "Consejo de Ciencias Económicas"), ("zonaprop.com.ar", "Portales inmobiliarios"),
                          ("colegiodeabogados.org.ar", "Colegio de Abogados")):
        assert tipo_de_fuente(dominio) == tipo and tipo in ACCIONES


@pytest.mark.parametrize("local, dicho", [
    ("Escribanía Quiroga", "Quiroga Escribanos"), ("Gimnasio Atlas", "Atlas Gym"), ("Petshop Don Bigote", "Don Bigote Pet Shop"),
    ("Florería Los Aromos", "Los Aromos"), ("Lic. Ana Quiroga", "Psicóloga Ana Quiroga"), ("Taller Peralta", "Mecánica Peralta"),
    ("Arrieta Propiedades", "Inmobiliaria Arrieta"), ("El Taller", "Restaurante El Taller"), ("Peluquería Raíz", "Raíz Peluqueros"),
])
def test_es_el_mismo_negocio(local, dicho):
    assert es_el_mismo(local, dicho, "Palermo")


@pytest.mark.parametrize("local, dicho", [
    ("Escribanía Quiroga", "Escribanía Palermo"), ("Escribanía Quiroga", "Escribanía"), ("Escribanía Peralta", "Peralta Abogados"),
    ("Veterinaria Palermo", "Veterinaria"), ("Taller Mecánico Palermo", "Taller Mecánico"), ("Pet Shop Palermo", "Pet Shop"),
    ("Kinesiología Integral Andar", "Kinesiología Integral Palermo"), ("Librería Tinta Azul", "Café Tinta Azul"),
    ("Veterinaria y Pet Shop Arca", "Veterinaria y Pet Shop Palermo"), ("Lic. Ana Quiroga", "Lic. Martín Quiroga"),
    ("Librería Atlántida", "Veterinaria Atlántida"), ("Dr. E. Paz", "Escribanía Paz"), ("La Esquina", "Veterinaria La Esquina"),
    ("Escribanía Paz", "Dr. Paz"), ("Dr. Juan Pérez", "Psicólogo Juan Pérez"), ("Veterinaria Dr. Paz", "Paz"),
    ("Peluquería Romina", "Café Romina"), ("Barbería y Peluquería Roma", "Barbería y Peluquería Palermo"),
])
def test_no_es_el_mismo_negocio(local, dicho):
    assert not es_el_mismo(local, dicho, "Palermo")


@pytest.mark.parametrize("local, dicho", [
    ("Café Las Flores", "Las Flores"), ("Dra. Flores", "Dra. Ana Flores"), ("Hotel La Joya", "La Joya"), ("La Joya", "Parrilla La Joya"),
    ("Bar Los Mecánicos", "Los Mecánicos"), ("El Notario", "Café El Notario"), ("Estudio Jurídico Flores", "Flores Abogados"),
])
def test_los_rubros_de_antes_no_cambian_por_las_palabras_nuevas(local, dicho):
    """«Joya», «mecánicos» o «flores» son un oficio en un taller o una florería, y un nombre en un bar o un hotel."""
    assert es_el_mismo(local, dicho, "Palermo")
    assert not es_el_mismo("Restaurante Los Mecánicos", "Restaurante El Taller")
    assert not es_el_mismo("Café La Librería", "Café La Papelera")


def test_el_encabezado_de_una_tabla_no_nombra_al_local():
    tabla = "| Marca | Cachorro (15 kg) | Adulto |\n|---|---|---|\n| Dogui | $48.000 | $43.000 |"
    assert buscar_local("Mundo Cachorro Pet Shop", extraer_heuristico(tabla), tabla, "Tolosa") == (False, None)


def test_el_rubro_solo_no_es_un_negocio():
    for titulo in ("Veterinarias 24 Horas", "Taller Mecánico", "Contadores Públicos", "Centro de Kinesiología", "Royal Canin"):
        assert not parece_nombre(titulo), titulo
    for nombre in ("El Taller", "Veterinaria Patitas", "Estudio Contable Quiroga", "Nails Studio", "La Librería Café"):
        assert parece_nombre(nombre), nombre
