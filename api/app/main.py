"""API de Aparecé: diagnósticos de visibilidad en respuestas de IA."""

import hmac
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import db
from . import motores as M
from .config import config
from .consultas import RUBROS, consultas_para
from .db import Diagnostico, Local, buscar_o_crear_local, sesion
from .servicio import cerrar, ejecutar


@asynccontextmanager
async def ciclo(app: FastAPI):
    db.iniciar()
    yield


app = FastAPI(title="Aparecé API", version="0.2.0", lifespan=ciclo)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


def requiere_clave(x_clave: str | None = Header(default=None)) -> None:
    """En producción, el panel pide ADMIN_CLAVE. Los informes quedan públicos por su link."""
    clave = config().admin_clave
    if clave and not hmac.compare_digest(x_clave or "", clave):
        raise HTTPException(401, "Clave incorrecta")


class NuevoDiagnostico(BaseModel):
    local: str = Field(min_length=2, max_length=120)
    zona: str = Field(min_length=2, max_length=120)
    rubro: str
    direccion: str | None = Field(default=None, max_length=200)
    horario: str | None = Field(default=None, max_length=200)
    motores: list[str] | None = None


class Repeticion(BaseModel):
    motores: list[str] | None = None


class CambioDatos(BaseModel):
    datos: Literal["correctos", "un_error", "varios_errores", "no_lo_conoce"]


def oferta() -> dict:
    cfg = config()
    return {
        "precio_medicion": cfg.precio_medicion,
        "precio_gestion": cfg.precio_gestion,
        "promo": cfg.promo,
        "contacto_whatsapp": cfg.contacto_whatsapp,
        "firma": cfg.firma,
    }


def evolucion(s, local_id: str | None) -> list[dict]:
    if not local_id:
        return []
    filas = s.scalars(
        select(Diagnostico).where(Diagnostico.local_id == local_id, Diagnostico.estado == "listo")
        .order_by(Diagnostico.creado)
    ).all()
    return [
        {"id": x.id, "fecha": x.creado.isoformat(), "puntaje": x.puntaje, "nivel": x.nivel,
         "apariciones": (x.resumen or {}).get("apariciones"), "respuestas": (x.resumen or {}).get("respuestas")}
        for x in filas
    ]


def a_dict(d: Diagnostico, completo: bool = True, s=None) -> dict:
    datos = {
        "id": d.id,
        "local_id": d.local_id,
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
        datos["evolucion"] = evolucion(s, d.local_id) if s is not None else []
        datos["oferta"] = oferta()
    else:
        datos["apariciones"] = (d.resumen or {}).get("apariciones")
        datos["respuestas_base"] = (d.resumen or {}).get("respuestas")
    return datos


def _crear(s, local: Local, motores: list[str]) -> str:
    d = Diagnostico(
        local_id=local.id, local=local.nombre, zona=local.zona, rubro=local.rubro, direccion=local.direccion,
        horario=local.horario, motores=motores,
        total=len(consultas_para(local.rubro, local.zona, local.nombre)) * len(motores),
    )
    s.add(d)
    s.commit()
    return d.id


def _motores_validos(pedidos: list[str] | None) -> list[str]:
    cfg = config()
    disp = M.disponibles(cfg)
    motores = pedidos or M.por_defecto(cfg)
    faltan = [m for m in motores if not disp.get(m)]
    if faltan:
        raise HTTPException(422, f"Estos motores no tienen clave configurada: {', '.join(faltan)}")
    return motores


# ---------- Públicas ----------

@app.get("/api/salud")
def salud() -> dict:
    cfg = config()
    reales = [m for m in ("chatgpt", "gemini", "claude") if M.disponibles(cfg)[m]]
    return {"ok": True, "modo": "real" if reales else "demo", "motores_reales": reales, "ia": cfg.ia_disponible,
            "pide_clave": bool(cfg.admin_clave)}


@app.get("/api/diagnosticos/{diag_id}")
def ver_diagnostico(diag_id: str) -> dict:
    """Pública: es lo que ve el dueño del local cuando abre el link del informe."""
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d is None:
            raise HTTPException(404, "No existe ese diagnóstico")
        return a_dict(d, s=s)


# ---------- Panel (con clave en producción) ----------

@app.get("/api/acceso", dependencies=[Depends(requiere_clave)])
def acceso() -> dict:
    return {"ok": True}


@app.get("/api/motores", dependencies=[Depends(requiere_clave)])
def listar_motores() -> list[dict]:
    cfg = config()
    disp = M.disponibles(cfg)
    defecto = set(M.por_defecto(cfg))
    return [
        {"id": m, "nombre": M.NOMBRES[m], "disponible": disp[m], "simulado": m.startswith("demo"),
         "por_defecto": m in defecto}
        for m in ("chatgpt", "gemini", "claude", *M.MOTORES_DEMO)
    ]


@app.get("/api/rubros", dependencies=[Depends(requiere_clave)])
def listar_rubros() -> list[dict]:
    return [
        {"id": rid, "nombre": r["nombre"], "consultas": consultas_para(rid, "{zona}", "[local]")}
        for rid, r in RUBROS.items()
    ]


@app.post("/api/diagnosticos", status_code=201, dependencies=[Depends(requiere_clave)])
def crear_diagnostico(nuevo: NuevoDiagnostico, tareas: BackgroundTasks) -> dict:
    if nuevo.rubro not in RUBROS:
        raise HTTPException(422, f"Rubro desconocido: {nuevo.rubro}")
    motores = _motores_validos(nuevo.motores)
    with sesion() as s:
        local = buscar_o_crear_local(
            s, nuevo.local.strip(), nuevo.zona.strip(), nuevo.rubro,
            (nuevo.direccion or "").strip() or None, (nuevo.horario or "").strip() or None)
        diag_id = _crear(s, local, motores)
    tareas.add_task(ejecutar, diag_id)
    return {"id": diag_id}


@app.get("/api/diagnosticos", dependencies=[Depends(requiere_clave)])
def listar_diagnosticos() -> list[dict]:
    with sesion() as s:
        filas = s.scalars(select(Diagnostico).order_by(Diagnostico.creado.desc()).limit(100)).all()
        return [a_dict(d, completo=False) for d in filas]


@app.patch("/api/diagnosticos/{diag_id}/datos", dependencies=[Depends(requiere_clave)])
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


@app.delete("/api/diagnosticos/{diag_id}", status_code=204, dependencies=[Depends(requiere_clave)])
def borrar_diagnostico(diag_id: str) -> None:
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d is None:
            raise HTTPException(404, "No existe ese diagnóstico")
        s.delete(d)
        s.commit()


@app.get("/api/locales", dependencies=[Depends(requiere_clave)])
def listar_locales() -> list[dict]:
    with sesion() as s:
        locales = s.scalars(select(Local).order_by(Local.creado.desc())).all()
        salida = []
        for loc in locales:
            evo = evolucion(s, loc.id)
            salida.append({"id": loc.id, "nombre": loc.nombre, "zona": loc.zona, "rubro": loc.rubro,
                           "rubro_nombre": RUBROS.get(loc.rubro, {}).get("nombre", loc.rubro),
                           "mediciones": len(evo), "ultimo": evo[-1] if evo else None,
                           "primero": evo[0] if evo else None})
        return salida


@app.get("/api/locales/{local_id}", dependencies=[Depends(requiere_clave)])
def ver_local(local_id: str) -> dict:
    with sesion() as s:
        loc = s.get(Local, local_id)
        if loc is None:
            raise HTTPException(404, "No existe ese local")
        return {"id": loc.id, "nombre": loc.nombre, "zona": loc.zona, "rubro": loc.rubro,
                "rubro_nombre": RUBROS.get(loc.rubro, {}).get("nombre", loc.rubro),
                "direccion": loc.direccion, "horario": loc.horario, "evolucion": evolucion(s, loc.id)}


@app.post("/api/locales/{local_id}/diagnosticos", status_code=201, dependencies=[Depends(requiere_clave)])
def repetir_diagnostico(local_id: str, pedido: Repeticion, tareas: BackgroundTasks) -> dict:
    """Nueva medición del mismo local: es la que se compara mes a mes en el informe."""
    motores = _motores_validos(pedido.motores)
    with sesion() as s:
        loc = s.get(Local, local_id)
        if loc is None:
            raise HTTPException(404, "No existe ese local")
        diag_id = _crear(s, loc, motores)
    tareas.add_task(ejecutar, diag_id)
    return {"id": diag_id}
