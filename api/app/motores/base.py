from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Contexto:
    """Datos que ayudan a localizar la búsqueda y a simular respuestas."""

    zona: str
    rubro: str
    local: str
    ciudad: str | None = None
    region: str = "Buenos Aires"
    pais: str = "AR"
    direccion: str | None = None
    horario: str | None = None
    corrida: int = 0  # cuántos diagnósticos anteriores tiene el local (lo usa el motor simulado)


@dataclass
class RespuestaMotor:
    texto: str
    fuentes: list[dict] = field(default_factory=list)  # [{"url": ..., "titulo": ...}]
    error: str | None = None


class Motor(Protocol):
    id: str

    async def preguntar(self, consulta: str, ctx: Contexto) -> RespuestaMotor: ...


def ciudad_de(zona: str) -> str | None:
    """Saca la ciudad de la zona para localizar la búsqueda: «el centro de La Plata» -> «La Plata»."""
    texto = zona.lower()
    for ciudad in ("la plata", "pinamar", "mar del plata", "cariló", "villa gesell", "caba", "buenos aires"):
        if ciudad in texto:
            return {"caba": "Buenos Aires", "buenos aires": "Buenos Aires"}.get(ciudad, ciudad.title())
    return None
