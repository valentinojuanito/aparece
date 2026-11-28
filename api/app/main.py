"""API de Aparecé: diagnósticos de visibilidad en respuestas de IA."""

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import db
from . import motores as M
from .config import config
from .consultas import RUBROS, consultas_para
from .db import Diagnostico, sesion
from .servicio import cerrar, ejecutar


@asynccontextmanager
async def ciclo(app: FastAPI):
    db.iniciar()
    yield


app = FastAPI(title="Aparecé API", version="0.1.0", lifespan=ciclo)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


class NuevoDiagnostico(BaseModel):
    local: str = Field(min_length=2, max_length=120)
    zona: str = Field(min_length=2, max_length=120)
    rubro: str
    direccion: str | None = Field(default=None, max_length=200)
    horario: str | None = Field(default=None, max_length=200)
    motores: list[str] | None = None


class CambioDatos(BaseModel):
    datos: Literal["correctos", "un_error", "varios_errores", "no_lo_conoce"]


def a_dict(d: Diagnostico, completo: bool = True) -> dict:
    datos = {
        "id": d.id,
        "creado": d.creado.isoformat() if d.creado else None,
        "local": d.local,
        "zona": d.zona,
        "rubro": d.rubro,
        "rubro_nombre": RUBROS.get(d.rubro, {}).get("nombre", d.rubro),
        "direccion": d.direccion,
        "horario": d.horario,
        "motores": [{"id": m, "nombre": M.NOMBRES.get(m, m)} for m in d.motores],
        "estado": d.estado,
        "progreso": d.progreso,
        "total": d.total,
        "puntaje": d.puntaje,
        "nivel": d.nivel,
        "datos": d.datos,
        "datos_detalle": d.datos_detalle,
        "datos_origen": d.datos_origen,
        "error": d.error,
    }
    if completo:
        datos["resumen"] = d.resumen or {}
        datos["respuestas"] = [
            {
                "numero": r.numero, "tipo": r.tipo, "consulta": r.consulta, "motor": r.motor, "texto": r.texto,
                "negocios": r.negocios, "fuentes": r.fuentes, "aparece": r.aparece, "posicion": r.posicion,
                "error": r.error,
            }
            for r in sorted(d.respuestas, key=lambda r: (r.numero, r.motor))
        ]
    else:
        datos["apariciones"] = (d.resumen or {}).get("apariciones")
        datos["respuestas_base"] = (d.resumen or {}).get("respuestas")
    return datos


@app.get("/api/salud")
def salud() -> dict:
    cfg = config()
    reales = [m for m in ("chatgpt", "gemini", "claude") if M.disponibles(cfg)[m]]
    return {"ok": True, "modo": "real" if reales else "demo", "motores_reales": reales, "ia": cfg.ia_disponible}


@app.get("/api/motores")
def listar_motores() -> list[dict]:
    cfg = config()
    disp = M.disponibles(cfg)
    defecto = set(M.por_defecto(cfg))
    return [
        {"id": m, "nombre": M.NOMBRES[m], "disponible": disp[m], "simulado": m.startswith("demo"),
         "por_defecto": m in defecto}
        for m in ("chatgpt", "gemini", "claude", *M.MOTORES_DEMO)
    ]


@app.get("/api/rubros")
def listar_rubros() -> list[dict]:
    return [
        {"id": rid, "nombre": r["nombre"], "consultas": consultas_para(rid, "{zona}", "[local]")}
        for rid, r in RUBROS.items()
    ]


@app.post("/api/diagnosticos", status_code=201)
def crear_diagnostico(nuevo: NuevoDiagnostico, tareas: BackgroundTasks) -> dict:
    cfg = config()
    if nuevo.rubro not in RUBROS:
        raise HTTPException(422, f"Rubro desconocido: {nuevo.rubro}")
    disp = M.disponibles(cfg)
    motores = nuevo.motores or M.por_defecto(cfg)
    faltan = [m for m in motores if not disp.get(m)]
    if faltan:
        raise HTTPException(422, f"Estos motores no tienen clave configurada: {', '.join(faltan)}")
    with sesion() as s:
        d = Diagnostico(
            local=nuevo.local.strip(), zona=nuevo.zona.strip(), rubro=nuevo.rubro,
            direccion=(nuevo.direccion or "").strip() or None, horario=(nuevo.horario or "").strip() or None,
            motores=motores, total=len(consultas_para(nuevo.rubro, nuevo.zona, nuevo.local)) * len(motores),
        )
        s.add(d)
        s.commit()
        diag_id = d.id
    tareas.add_task(ejecutar, diag_id)
    return {"id": diag_id}


@app.get("/api/diagnosticos")
def listar_diagnosticos() -> list[dict]:
    with sesion() as s:
        filas = s.scalars(select(Diagnostico).order_by(Diagnostico.creado.desc()).limit(100)).all()
        return [a_dict(d, completo=False) for d in filas]


@app.get("/api/diagnosticos/{diag_id}")
def ver_diagnostico(diag_id: str) -> dict:
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d is None:
            raise HTTPException(404, "No existe ese diagnóstico")
        return a_dict(d)


@app.patch("/api/diagnosticos/{diag_id}/datos")
async def cambiar_datos(diag_id: str, cambio: CambioDatos) -> dict:
    """Marca a mano la exactitud de los datos (como en la planilla) y recalcula el puntaje."""
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d is None:
            raise HTTPException(404, "No existe ese diagnóstico")
        if d.estado != "listo":
            raise HTTPException(409, "El diagnóstico todavía está corriendo")
        d.datos, d.datos_origen, d.datos_detalle = cambio.datos, "manual", "Marcado a mano."
        s.commit()
    await cerrar(diag_id, juzgar=False)
    return ver_diagnostico(diag_id)


@app.delete("/api/diagnosticos/{diag_id}", status_code=204)
def borrar_diagnostico(diag_id: str) -> None:
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d is None:
            raise HTTPException(404, "No existe ese diagnóstico")
        s.delete(d)
        s.commit()
