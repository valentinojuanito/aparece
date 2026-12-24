"""Piso de precisión del diagnóstico: corre en cada PR y no puede bajar.

Lee los casos de tests/datos/diagnostico (respuestas de ejemplo con negocios inventados) con la lectura
determinística, sin llamar a ninguna IA. Si un cambio hace que el diagnóstico se equivoque más que el tope de
abajo, este test falla. Los topes solo se bajan (cuando se arregla algo); para subir uno hay que explicarlo en el PR.
"""

import pytest

from tests.precision import cargar, medir

# Errores tolerados sobre todos los casos. Decirle «aparecés» a quien no aparece es el peor: ahí el tope es cero.
# Los demás son los errores que hoy quedan (están listados en docs/precision-diagnostico.md): ni uno más.
TOPES = {
    "falsos_aparece": 0,
    "falsos_no_aparece": 0,
    "puestos_mal": 2,
    "inventados": 6,
    # 6 de los rubros de siempre y 2 del apartado de la tanda de suplementos (sup-011), que entró con esos 2 y no
    # se mira: el tope subió con los 30 casos nuevos, no porque algo de antes se lea peor.
    "faltan": 8,
}
# Lo mismo sobre el 30 % apartado. De ese apartado, lo de la cuarta tanda y lo de suplementos no se mira al ajustar
# las reglas.
TOPES_APARTADO = {**TOPES, "faltan": 7}

NOMBRES = {
    "falsos_aparece": "falsos «aparecés»",
    "falsos_no_aparece": "falsos «no aparecés»",
    "puestos_mal": "puestos equivocados",
    "inventados": "competidores inventados",
    "faltan": "competidores que faltan",
}


@pytest.fixture(scope="module")
def casos():
    return cargar()


def _fallas(medida: dict) -> str:
    return "; ".join(d["caso"].id for d in medida["detalle"])


def test_el_dataset_esta_completo(casos):
    assert len(casos) >= 430
    assert sum(c.rubro == "suplementos" for c in casos) >= 30
    apartados = [c for c in casos if c.apartado]
    assert 0.2 <= len(apartados) / len(casos) <= 0.4, "el apartado tiene que rondar el 30 %"
    # Los dos resultados tienen que estar bien representados, en todo y en el apartado.
    for grupo in (casos, apartados):
        assert sum(c.aparece for c in grupo) >= len(grupo) * 0.3
        assert sum(not c.aparece for c in grupo) >= len(grupo) * 0.3
    for c in casos:
        assert c.texto.strip() or c.categoria == "nadie", f"{c.id}: sin texto"
        assert not (c.aparece and c.local in c.otros), f"{c.id}: el local no va entre los otros"


@pytest.mark.parametrize("clave", list(TOPES))
def test_piso_sobre_todos_los_casos(casos, clave):
    medida = medir(casos)
    assert medida[clave] <= TOPES[clave], (
        f"{medida[clave]} {NOMBRES[clave]} (el tope es {TOPES[clave]}). Casos con errores: {_fallas(medida)}")


@pytest.mark.parametrize("clave", list(TOPES_APARTADO))
def test_piso_sobre_el_apartado(casos, clave):
    medida = medir([c for c in casos if c.apartado])
    assert medida[clave] <= TOPES_APARTADO[clave], (
        f"{medida[clave]} {NOMBRES[clave]} en el apartado (el tope es {TOPES_APARTADO[clave]}). "
        f"Casos con errores: {_fallas(medida)}")


def test_la_medicion_con_ia_no_llama_a_nadie_en_los_tests(casos, monkeypatch):
    """El script con IA (scripts/medir_precision_ia.py) se prueba con una IA de mentira: acá no se gasta nada."""
    import asyncio

    from app import analisis
    from app.config import config
    from scripts import medir_precision_ia as script

    llamadas = []

    async def ia_de_mentira(texto, _cfg):
        llamadas.append(texto)
        if len(llamadas) == 1:
            raise RuntimeError("se cayó")  # una falla de la IA no frena la medición: ese caso se lee sin IA
        return analisis.extraer_heuristico(texto) + ["Negocio Que No Está En La Respuesta"]

    monkeypatch.setattr(analisis, "extraer_con_ia", ia_de_mentira)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-de-prueba")
    muestra = [c for c in casos if c.texto.strip()][:25]
    leidos, fallas = asyncio.run(script.leer_todos(muestra, config()))
    assert len(llamadas) == len(muestra) and fallas == 1
    medida = medir(muestra, lector=lambda c: leidos[c.id])
    assert medida["inventados"] == 0, "lo que la IA agrega y no está en la respuesta se descarta"
    assert 0 < script.estimar(casos) < 2, "leer todo el dataset con IA tiene que costar menos de 2 dólares"
