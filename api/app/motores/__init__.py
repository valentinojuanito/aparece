"""Motores de IA a los que se les pregunta. Cada uno se usa por su API oficial."""

from ..config import Config
from .base import Contexto, Motor, RespuestaMotor
from .claude_motor import ClaudeMotor
from .demo import DemoMotor
from .gemini_motor import GeminiMotor
from .openai_motor import OpenAIMotor

NOMBRES = {
    "chatgpt": "ChatGPT",
    "gemini": "Gemini",
    "claude": "Claude",
    "demo-chatgpt": "ChatGPT (simulado)",
    "demo-gemini": "Gemini (simulado)",
    "demo-claude": "Claude (simulado)",
}

MOTORES_DEMO = ["demo-chatgpt", "demo-gemini", "demo-claude"]


def disponibles(cfg: Config) -> dict[str, bool]:
    """Qué motores reales tienen clave configurada. Los simulados siempre están."""
    return {
        "chatgpt": bool(cfg.openai_api_key),
        "gemini": bool(cfg.gemini_api_key),
        "claude": bool(cfg.anthropic_api_key),
        **{m: True for m in MOTORES_DEMO},
    }


def por_defecto(cfg: Config) -> list[str]:
    """Motores reales con clave; si no hay ninguno, los simulados."""
    reales = [m for m in ("chatgpt", "gemini", "claude") if disponibles(cfg)[m]]
    return reales or list(MOTORES_DEMO)


def crear(motor_id: str, cfg: Config) -> Motor:
    if motor_id == "chatgpt":
        return OpenAIMotor(cfg.openai_api_key or "", cfg.openai_model)
    if motor_id == "gemini":
        return GeminiMotor(cfg.gemini_api_key or "", cfg.gemini_model)
    if motor_id == "claude":
        return ClaudeMotor(cfg.anthropic_api_key or "", cfg.claude_model)
    if motor_id.startswith("demo"):
        return DemoMotor(motor_id)
    raise ValueError(f"Motor desconocido: {motor_id}")


__all__ = ["Contexto", "Motor", "RespuestaMotor", "NOMBRES", "MOTORES_DEMO", "disponibles", "por_defecto", "crear"]
