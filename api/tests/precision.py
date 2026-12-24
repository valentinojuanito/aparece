"""Mide la precisión del diagnóstico contra los casos de tests/datos/diagnostico.

Cada caso es una respuesta de ejemplo de un asistente, con negocios inventados, y lo que el diagnóstico
tiene que decir de ella: si el local aparece, en qué puesto y qué otros negocios nombra. Acá no se llama
a ninguna IA: se mide la lectura determinística (la que corre cuando no hay clave o falla la extracción).

El formato de los casos y las reglas para decidir el resultado esperado están en docs/precision-diagnostico.md.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

CARPETA = Path(__file__).parent / "datos" / "diagnostico"

# Palabras que no cambian de qué negocio se habla: sirven solo para comparar nombres al medir.
_RELLENO = {
    "de", "del", "la", "el", "los", "las", "y", "e", "restaurante", "resto", "bar", "cafe", "pizzeria", "parrilla",
    "bodegon", "hotel", "hosteria", "cabanas", "apart", "estudio", "juridico", "consultorio", "clinica", "centro",
    "odontologia", "odontologico", "dental", "estetica", "medicina", "dr", "dra", "tienda", "boutique", "spa",
}


@dataclass
class Caso:
    id: str
    categoria: str
    rubro: str
    zona: str
    local: str
    aparece: bool
    puesto: int | None
    otros: list[str]
    texto: str
    opcionales: list[str] = field(default_factory=list)  # nombres que da igual si salen o no (están solo en un link)

    @property
    def apartado(self) -> bool:
        """El 30 % que no se mira al ajustar. Sale del nombre del caso, así nadie lo elige a mano."""
        return int(hashlib.sha256(self.id.encode()).hexdigest(), 16) % 10 < 3


def _lista(valor: str) -> list[str]:
    return [v.strip() for v in valor.split("|") if v.strip() not in ("", "-")]


def cargar(carpeta: Path = CARPETA) -> list[Caso]:
    casos: list[Caso] = []
    for archivo in sorted(carpeta.glob("casos-*.txt")):
        bloques = re.split(r"^=== caso: *(\S+) *$", archivo.read_text(encoding="utf-8"), flags=re.M)
        for nombre, cuerpo in zip(bloques[1::2], bloques[2::2]):
            cabecera, _, texto = cuerpo.partition("\n---\n")
            campos = dict(linea.split(":", 1) for linea in cabecera.strip().splitlines())
            campos = {k.strip(): v.strip() for k, v in campos.items()}
            if campos["aparece"] not in ("si", "no"):
                raise ValueError(f"{nombre}: «aparece» tiene que ser si o no")
            casos.append(Caso(
                id=nombre, categoria=campos["categoria"], rubro=campos["rubro"], zona=campos["zona"],
                local=campos["local"], aparece=campos["aparece"] == "si",
                puesto=None if campos["puesto"] == "-" else int(campos["puesto"]),
                otros=_lista(campos.get("otros", "")), opcionales=_lista(campos.get("opcionales", "")),
                texto=texto.strip("\n"),
            ))
    ids = [c.id for c in casos]
    if len(ids) != len(set(ids)):
        raise ValueError("Hay casos con el mismo nombre")
    for c in casos:
        if not c.aparece and c.puesto is not None:
            raise ValueError(f"{c.id}: no aparece pero tiene puesto")
    return casos


def _palabras(nombre: str) -> frozenset[str]:
    texto = unicodedata.normalize("NFKD", nombre)
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch)).lower()
    return frozenset(re.findall(r"[a-z0-9]+", texto))


def mismo_nombre(dicho: str, esperado: str) -> bool:
    """El nombre que leyó el diagnóstico es el esperado, completo o sin las palabras de relleno («Costa Azul»)."""
    a, b = _palabras(dicho), _palabras(esperado)
    if not a or not b:
        return False
    return a == b or (a - _RELLENO == b - _RELLENO and bool(a - _RELLENO))


def leer(caso: Caso) -> dict:
    """Lo que dice hoy el diagnóstico de una respuesta, sin IA: las mismas funciones que usa servicio.py."""
    from app.analisis import buscar_local, extraer_heuristico
    from app.recomendaciones import competidores

    negocios = extraer_heuristico(caso.texto)
    aparece, puesto = buscar_local(caso.local, negocios, caso.texto, caso.zona)
    otros = competidores(caso.local, [{"tipo": "base", "negocios": negocios}], maximo=99, zona=caso.zona)
    return {"aparece": aparece, "puesto": puesto, "otros": [o["nombre"] for o in otros]}


def comparar(caso: Caso, dicho: dict) -> dict:
    inventados = [n for n in dicho["otros"]
                  if not any(mismo_nombre(n, e) for e in caso.otros + caso.opcionales)]
    faltan = [e for e in caso.otros if not any(mismo_nombre(n, e) for n in dicho["otros"])]
    return {
        "falso_aparece": dicho["aparece"] and not caso.aparece,
        "falso_no_aparece": caso.aparece and not dicho["aparece"],
        "puesto_mal": caso.aparece and dicho["aparece"] and dicho["puesto"] != caso.puesto,
        "inventados": inventados,
        "faltan": faltan,
    }


def medir(casos: list[Caso], lector=leer) -> dict:
    """Cuenta los cuatro errores que importan. «detalle» trae, por caso, lo que salió mal."""
    total = {"casos": len(casos), "aparecen": sum(c.aparece for c in casos),
             "no_aparecen": sum(not c.aparece for c in casos),
             "falsos_aparece": 0, "falsos_no_aparece": 0, "puestos_mal": 0,
             "inventados": 0, "casos_con_inventados": 0, "faltan": 0, "esperados": sum(len(c.otros) for c in casos),
             "perfectos": 0, "detalle": []}
    for caso in casos:
        dicho = lector(caso)
        r = comparar(caso, dicho)
        total["falsos_aparece"] += r["falso_aparece"]
        total["falsos_no_aparece"] += r["falso_no_aparece"]
        total["puestos_mal"] += r["puesto_mal"]
        total["inventados"] += len(r["inventados"])
        total["casos_con_inventados"] += bool(r["inventados"])
        total["faltan"] += len(r["faltan"])
        mal = r["falso_aparece"] or r["falso_no_aparece"] or r["puesto_mal"] or r["inventados"] or r["faltan"]
        total["perfectos"] += not mal
        if mal:
            total["detalle"].append({"caso": caso, "dicho": dicho, **r})
    return total
