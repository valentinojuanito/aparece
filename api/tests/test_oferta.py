"""Los precios y la promo están escritos en varios lados: la portada (web/lib/portada.ts), la API (config.py), el
ejemplo de variables (.env.example) y la guía de deploy. Si cambian, cambian juntos: acá se controla que digan lo mismo.

El informe de un cliente muestra los de la API; la portada y el informe de ejemplo, los de la web."""
import dataclasses
import re
from pathlib import Path

from app.config import Config, config

RAIZ = Path(__file__).resolve().parents[2]
CAMPOS = {"precio_medicion": "PRECIO_MEDICION", "precio_gestion": "PRECIO_GESTION", "promo": "PROMO"}


def _de_la_portada() -> dict[str, str]:
    portada = (RAIZ / "web" / "lib" / "portada.ts").read_text(encoding="utf-8")
    oferta = re.search(r"OFERTA_PUBLICA: Oferta = \{(.*?)\n\};", portada, re.S)
    assert oferta, "no encontré OFERTA_PUBLICA en web/lib/portada.ts"
    campos = dict(re.findall(r'^\s*(\w+): "([^"]*)",$', oferta.group(1), re.M))
    assert set(CAMPOS) <= set(campos), f"a OFERTA_PUBLICA le faltan campos: {sorted(set(CAMPOS) - set(campos))}"
    return {campo: campos[campo] for campo in CAMPOS}


def test_los_precios_de_la_api_son_los_de_la_portada(monkeypatch):
    portada = _de_la_portada()
    por_defecto = {c.name: c.default for c in dataclasses.fields(Config)}
    assert {campo: por_defecto[campo] for campo in CAMPOS} == portada, "los valores por defecto de Config"
    # Sin las variables puestas, la API usa los mismos.
    for variable in CAMPOS.values():
        monkeypatch.delenv(variable, raising=False)
    cfg = config()
    assert {campo: getattr(cfg, campo) for campo in CAMPOS} == portada, "config() sin variables de entorno"


def test_el_ejemplo_de_variables_y_la_guia_de_deploy_dicen_lo_mismo():
    portada = _de_la_portada()
    ejemplo = (RAIZ / "api" / ".env.example").read_text(encoding="utf-8")
    en_el_ejemplo = dict(re.findall(r"^(PRECIO_MEDICION|PRECIO_GESTION|PROMO)=(.*)$", ejemplo, re.M))
    assert en_el_ejemplo == {variable: portada[campo] for campo, variable in CAMPOS.items()}, "api/.env.example"

    guia = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    fila = next((linea for linea in guia.splitlines() if "`PRECIO_MEDICION`" in linea), "")
    for valor in portada.values():
        assert f"`{valor}`" in fila, f"docs/deploy.md no da {valor!r} como valor por defecto"
