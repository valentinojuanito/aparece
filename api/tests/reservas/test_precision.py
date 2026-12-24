"""El piso de precisión: corre en CI con todo el dataset (tests/reservas/datos/) y no puede bajar.

Qué se mide y cómo, en precision.py; la tabla de antes y después y los errores que quedan, en
docs/reservas/precision.md. Es todo determinístico: ni IA ni red.

Si un cambio en el buscador o en «Pasame tu horario» hace fallar este archivo, empeoró algo que antes andaba: se
arregla el cambio, no el piso. El piso solo se toca para subirlo (cuando algo mejora) o cuando el dataset crece, y nunca
se cambia lo esperado de un caso para que dé verde.
"""

import json
import re
from collections import Counter

import pytest

from app.db import sesion
from app.reservas import categorias, disponibilidad, listas

from . import precision

# (aciertos como mínimo, equivocados como máximo). Un «equivocado» es ofrecer algo que no era: es peor que no ofrecer.
PISO_DE_PEDIDOS = {
    "ajuste": (191, 0),     # tanda 1, el 70 % con el que se ajustó: 191 de 191
    "apartado": (84, 0),    # tanda 1, el 30 % que no se miró: 84 de 84
    "tanda 2": (52, 3),     # los más difíciles, escritos después: 52 de 61, con 3 equivocados y 6 vacíos
}
PISO_DE_HORARIOS = {
    "ajuste": (46, 0),      # 46 de 46
    "apartado": (19, 2),    # 19 de 21: los 2 que fallan dan un horario cuando había que preguntar
}
PARTES = {"ajuste": (False, 1), "apartado": (True, 1), "tanda 2": (True, 2)}


@pytest.fixture()
def catalogo(base, monkeypatch):
    """El catálogo de negocios inventados, con el reloj quieto en el día de referencia del dataset."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: precision.AHORA)
    with sesion() as s:
        assert precision.sembrar_catalogo(s) == len(precision.ZONAS_CON_NEGOCIOS) * len(precision.SERVICIOS_DEL_RUBRO)
        s.commit()
    return base


def _contar(resultados) -> Counter:
    return Counter(r.veredicto for r in resultados)


def _los_que_fallan(resultados) -> str:
    return "\n".join(f"{r.caso['id']} ({r.veredicto}): «{r.caso['texto']}» → {r.entendido or r.aviso}"
                     for r in resultados if r.veredicto != "acierto")


@pytest.mark.parametrize("parte", list(PISO_DE_PEDIDOS))
def test_los_pedidos_no_bajan_del_piso(catalogo, parte):
    apartado, tanda = PARTES[parte]
    resultados = precision.medir(precision.pedidos(apartado, tanda))
    cuenta, (aciertos, equivocados) = _contar(resultados), PISO_DE_PEDIDOS[parte]
    assert cuenta["acierto"] >= aciertos, _los_que_fallan(resultados)
    assert cuenta["equivocado"] <= equivocados, _los_que_fallan(resultados)


@pytest.mark.parametrize("parte", list(PISO_DE_HORARIOS))
def test_los_horarios_no_bajan_del_piso(parte):
    resultados = precision.medir_horarios(precision.horarios(PARTES[parte][0]))
    cuenta, (aciertos, equivocados) = _contar(resultados), PISO_DE_HORARIOS[parte]
    assert cuenta["acierto"] >= aciertos, _los_que_fallan(resultados)
    assert cuenta["equivocado"] <= equivocados, _los_que_fallan(resultados)


def test_lo_que_no_hay_que_ofrecer_no_se_ofrece_nunca(catalogo):
    """Un síntoma, un lugar fuera de las listas o un servicio que no existe: en la tanda 1 entera, ni uno se ofrece."""
    casos = [c for c in precision.pedidos(None, 1) if c["nada"]]
    assert len(casos) >= 48
    resultados = precision.medir(casos)
    assert [r.caso["texto"] for r in resultados if r.ofrecio] == []


# --- El dataset: que siga siendo lo que dice ser ---

TIPOS = {"sinonimo", "tipeo", "sin_tildes", "zona", "fecha", "franja", "combinado", "no_existe", "zona_sin_negocios",
         "orden", "sintoma"}


def test_el_dataset_de_pedidos_tiene_la_forma_que_dice():
    todos = precision.pedidos(None, 1) + precision.pedidos(None, 2)
    assert len(precision.pedidos(None, 1)) >= 200 and len(precision.pedidos(None, 2)) >= 50
    assert len({c["id"] for c in todos}) == len(todos) == len({c["texto"] for c in todos})
    servicios = {conocido.clave: conocido.categoria for conocido in categorias.SERVICIOS_CONOCIDOS}
    for c in todos:
        assert c["tipo"] in TIPOS and c["tanda"] in (1, 2) and isinstance(c["apartado"], bool), c
        if c["nada"]:
            assert c["nada"] in ("servicio", "zona", "orden", "sintoma"), c
            assert c["categoria"] is None and c["servicio"] is None, c
            continue
        assert c["categoria"] is None or c["categoria"] in categorias.CATEGORIAS, c
        assert c["servicio"] is None or servicios[c["servicio"]] == c["categoria"], c
        if c["zona"]:
            localidad, _, barrio = c["zona"].partition("/")
            assert localidad in listas.LOCALIDADES and (not barrio or barrio in listas.BARRIOS[localidad]), c
        precision._dias_esperados(c["dias"]), precision._horas_esperadas(c["horas"])  # se pueden leer
    # La tanda 2 no se usa para ajustar: está toda apartada.
    assert all(c["apartado"] for c in precision.pedidos(None, 2))


def test_el_30_por_ciento_esta_apartado_en_cada_tipo():
    for casos in (precision.pedidos(None, 1), precision.horarios()):
        por_tipo: dict[str, list[bool]] = {}
        for c in casos:
            por_tipo.setdefault(c["tipo"], []).append(c["apartado"])
        for tipo, apartados in por_tipo.items():
            assert sum(apartados) == round(len(apartados) * 0.30), tipo
    assert len(precision.horarios()) >= 60


def test_el_dataset_no_trae_datos_de_personas():
    """Ni teléfonos, ni mails, ni documentos: son frases inventadas."""
    crudo = (precision.DATOS / "pedidos.json").read_text(encoding="utf-8") + \
        (precision.DATOS / "horarios.json").read_text(encoding="utf-8")
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+", crudo)
    assert not re.search(r"\b\d{2}[.\s]?\d{3}[.\s]?\d{3}\b", crudo)  # un DNI
    assert not re.search(r"(?:\+54|\b011|\b0221|\b15)[\s-]?\d{4}[\s-]?\d{4}", crudo)
    for caso in json.loads((precision.DATOS / "horarios.json").read_text(encoding="utf-8"))["horarios"]:
        assert set(caso) == {"id", "tipo", "apartado", "texto", "preguntar", "horario", "grilla", "preguntar_grilla"}
        assert caso["preguntar"] == (caso["horario"] is None)


# --- El script que usa IA (scripts/medir_precision_ia.py): aparte, y no gasta solo ---

def _script_de_ia():
    import importlib.util
    from pathlib import Path

    ruta = Path(__file__).resolve().parents[2] / "scripts" / "medir_precision_ia.py"
    origen = importlib.util.spec_from_file_location("medir_precision_ia", ruta)
    modulo = importlib.util.module_from_spec(origen)
    origen.loader.exec_module(modulo)
    return modulo


def test_el_script_de_ia_no_llama_a_nadie_sin_gastar(base, monkeypatch, capsys):
    import anthropic

    def nadie(*_, **__):
        raise AssertionError("Sin --gastar no se arma ningún cliente de la API.")

    monkeypatch.setattr(anthropic, "Anthropic", nadie)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    script = _script_de_ia()
    assert script.main([]) == 0 and script.main(["--parte", "tanda2", "--tope", "500"]) == 0
    salida = capsys.readouterr().out
    assert "Sin --gastar no se llama a nadie" in salida and "serían 61 llamadas" in salida
    assert script.TOPE <= 20  # y por defecto, pocas


def test_el_script_de_ia_cuenta_con_la_misma_vara(catalogo):
    """Con un modelo de mentira: lo que «llama» se corre contra el buscador de verdad y se cuenta igual."""
    from types import SimpleNamespace

    pedidos_hechos = []

    class DeMentira:
        def __init__(self):
            self.messages = self

        def create(self, **pedido):
            pedidos_hechos.append(pedido)
            texto = pedido["messages"][0]["content"]
            if "muela" in texto:  # un síntoma: no busca
                return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="…")])
            llamada = {"que": "limpieza dental", "barrio": "Palermo"} if "Palermo" in texto else {"que": "corte de pelo"}
            return SimpleNamespace(stop_reason="tool_use", content=[
                SimpleNamespace(type="tool_use", name="buscar_turnos", input=llamada | {"lat": None})])

    def caso(texto, **esperado):
        return {"id": "x", "tanda": 1, "tipo": "prueba", "apartado": False, "texto": texto, "nada": None,
                "categoria": None, "servicio": None, "zona": None, "dias": None, "horas": None} | esperado

    script = _script_de_ia()
    resultados = script.medir_con_ia([
        caso("limpieza dental en Palermo", categoria="odontologia", servicio="limpieza-dental", zona="caba/palermo"),
        caso("blanqueamiento en Palermo", categoria="odontologia", servicio="blanqueamiento", zona="caba/palermo"),
        caso("me duele una muela", nada="sintoma"),
        caso("una muela, sin zona", categoria="odontologia"),
        caso("una muela en Belgrano", categoria="odontologia", zona="caba/belgrano"),
    ], DeMentira(), "modelo-de-mentira")
    assert [veredicto for _, veredicto, _ in resultados] == ["acierto", "equivocado", "acierto", "pregunto", "vacio"]
    assert resultados[0][2] == {"que": "limpieza dental", "barrio": "Palermo"}
    # Al modelo le llega la tool como la publica el servidor, y el pedido tal cual: nada más.
    assert pedidos_hechos[0]["tools"][0]["name"] == "buscar_turnos" and "síntoma" in pedidos_hechos[0]["tools"][0]["description"]
    assert pedidos_hechos[0]["messages"] == [{"role": "user", "content": "limpieza dental en Palermo"}]
    assert "| total | 5 | 2 | 1 | 1 | 1 |" in script.tabla(resultados)
