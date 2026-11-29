"""Corre un diagnóstico: pregunta a cada motor, lee las respuestas y calcula el puntaje."""

import asyncio

from sqlalchemy import func, select

from . import motores as M
from .analisis import buscar_local, extraer_negocios, juzgar_datos_con_ia, juzgar_datos_simple
from .config import Config, config
from .consultas import RUBROS, consultas_para
from .db import Diagnostico, Respuesta, sesion
from .puntaje import calcular
from .recomendaciones import acciones, competidores, fuentes, mensaje_whatsapp


async def ejecutar(diag_id: str, max_base: int | None = None) -> None:
    """Corre las consultas. max_base limita las consultas sobre el rubro (para pruebas de costo controlado)."""
    cfg = config()
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d is None:
            return
        anteriores = s.scalar(
            select(func.count()).select_from(Diagnostico)
            .where(Diagnostico.local_id == d.local_id, Diagnostico.id != d.id, Diagnostico.creado < d.creado)
        ) if d.local_id else 0
        ctx = M.Contexto(zona=d.zona, rubro=d.rubro, local=d.local, direccion=d.direccion, horario=d.horario,
                         corrida=anteriores or 0)
        consultas = consultas_para(d.rubro, d.zona, d.local)
        if max_base is not None:
            consultas = [c for c in consultas if c["tipo"] == "local" or c["numero"] <= max_base]
        plan = [(c, m) for c in consultas for m in d.motores]
        motores_ids = list(d.motores)
        d.total, d.progreso, d.estado = len(plan), 0, "en_curso"
        s.commit()

    instancias = {m: M.crear(m, cfg) for m in motores_ids}
    limite = asyncio.Semaphore(max(1, cfg.concurrencia))

    async def una(orden: int, consulta: dict, motor_id: str) -> None:
        async with limite:
            try:
                r = await instancias[motor_id].preguntar(consulta["consulta"], ctx)
            except Exception as e:  # un motor caído no frena el diagnóstico
                r = M.RespuestaMotor(texto="", error=f"{motor_id}: {e}")
            negocios: list[str] = []
            aparece, posicion = False, None
            if r.texto and consulta["tipo"] == "base":
                negocios = await extraer_negocios(r.texto, cfg)
                aparece, posicion = buscar_local(ctx.local, negocios, r.texto, ctx.zona)
        with sesion() as s:
            s.add(Respuesta(
                diagnostico_id=diag_id, orden=orden, numero=consulta["numero"], tipo=consulta["tipo"],
                consulta=consulta["consulta"], motor=motor_id, texto=r.texto, negocios=negocios,
                fuentes=r.fuentes, aparece=aparece, posicion=posicion, error=r.error,
            ))
            diag = s.get(Diagnostico, diag_id)
            diag.progreso += 1
            s.commit()

    try:
        await asyncio.gather(*(una(i, c, m) for i, (c, m) in enumerate(plan)))
        await cerrar(diag_id, cfg)
    except Exception as e:
        with sesion() as s:
            diag = s.get(Diagnostico, diag_id)
            diag.estado, diag.error = "error", str(e)
            s.commit()


async def cerrar(diag_id: str, cfg: Config | None = None, juzgar: bool = True) -> None:
    """Calcula exactitud, puntaje y recomendaciones con las respuestas guardadas."""
    cfg = cfg or config()
    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        respuestas = [
            {"tipo": r.tipo, "negocios": r.negocios, "fuentes": r.fuentes, "texto": r.texto, "error": r.error,
             "aparece": r.aparece, "posicion": r.posicion}
            for r in d.respuestas
        ]
        if juzgar and d.datos_origen != "manual":
            textos_local = [r["texto"] for r in respuestas if r["tipo"] == "local" and r["texto"]]
            # Si la IA lo nombra en recomendaciones, sabe que existe: el veredicto no puede decir que no lo conoce.
            nombrado = sum(1 for r in respuestas if r["tipo"] == "base" and not r["error"] and r["aparece"])
            veredicto, detalle, origen = None, "", None
            if cfg.ia_disponible and (d.direccion or d.horario) and textos_local:
                try:
                    veredicto, detalle = await juzgar_datos_con_ia(
                        d.local, RUBROS[d.rubro]["nombre"], d.direccion, d.horario, textos_local, cfg, nombrado)
                    origen = "ia"
                except Exception:
                    veredicto = None
            if veredicto is None:
                veredicto, detalle = juzgar_datos_simple(d.local, d.direccion, d.horario, textos_local, nombrado)
                origen = "auto" if veredicto else None
            d.datos, d.datos_detalle, d.datos_origen = veredicto, detalle, origen

        base = [(r["aparece"], r["posicion"]) for r in respuestas if r["tipo"] == "base" and not r["error"]]
        calc = calcular(base, d.datos)
        comps = competidores(d.local, respuestas, zona=d.zona)
        fts = fuentes(d.local, respuestas)
        accs = acciones(fts, d.datos, calc["apariciones"], d.rubro)
        d.puntaje, d.nivel = calc["puntaje"], calc["nivel"]
        d.resumen = {
            **calc,
            "competidores": comps,
            "fuentes": fts,
            "acciones": accs,
            "whatsapp": mensaje_whatsapp(d.local, calc["apariciones"], calc["respuestas"], comps, accs, cfg.firma),
            "errores": sum(1 for r in respuestas if r["error"]),
        }
        d.estado = "listo"
        s.commit()
