"""Configuración leída del entorno (.env). Sin claves de API, todo corre en modo demo."""

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _lista(valor: str) -> list[str]:
    """Separa por comas. Saca la barra final de cada dirección: el navegador manda el origen sin barra."""
    return [v.strip().rstrip("/") for v in valor.split(",") if v.strip()]


@dataclass(frozen=True)
class Config:
    database_url: str
    anthropic_api_key: str | None
    openai_api_key: str | None
    gemini_api_key: str | None
    claude_model: str
    claude_modelo_extraccion: str
    openai_model: str
    gemini_model: str
    concurrencia: int
    claude_modelo_contenidos: str = "claude-sonnet-5-5"
    cors_origins: list[str] = field(default_factory=list)
    # Clave para usar el panel en producción. Vacía = sin clave (solo para correrlo en tu compu).
    admin_clave: str = ""
    # Datos comerciales para el informe y el mensaje de WhatsApp
    firma: str = "Valentino, de Aparecé"
    contacto_whatsapp: str = ""
    precio_medicion: str = "$45.000"
    precio_gestion: str = "$150.000"
    # Los planes son mes a mes, sin mínimo; pagando el año, 12 meses por el precio de 10 (lo calcula la web).
    promo: str = "50% de descuento el primer mes para los primeros 10 clientes, en el plan mensual"

    @property
    def ia_disponible(self) -> bool:
        """Hay una clave de Claude para extraer negocios y juzgar los datos."""
        return bool(self.anthropic_api_key)


def config() -> Config:
    return Config(
        database_url=os.getenv("DATABASE_URL", "sqlite:///./aparece.db"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        gemini_api_key=os.getenv("GEMINI_API_KEY") or None,
        claude_model=os.getenv("CLAUDE_MODEL", "claude-haiku-5-5"),
        claude_modelo_extraccion=os.getenv("CLAUDE_MODELO_EXTRACCION", "claude-haiku-5-5"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-6-luna"),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-flash-latest"),
        concurrencia=int(os.getenv("CONCURRENCIA", "4")),
        claude_modelo_contenidos=os.getenv("CLAUDE_MODELO_CONTENIDOS", "claude-sonnet-5-5"),
        cors_origins=_lista(os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")),
        admin_clave=os.getenv("ADMIN_CLAVE", "").strip(),  # el encabezado llega sin los espacios de los costados
        firma=os.getenv("FIRMA", "Valentino, de Aparecé"),
        contacto_whatsapp=os.getenv("CONTACTO_WHATSAPP", ""),
        precio_medicion=os.getenv("PRECIO_MEDICION", "$45.000"),
        precio_gestion=os.getenv("PRECIO_GESTION", "$150.000"),
        promo=os.getenv("PROMO", "50% de descuento el primer mes para los primeros 10 clientes, en el plan mensual"),
    )
