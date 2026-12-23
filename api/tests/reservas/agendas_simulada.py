"""Una agenda externa de mentira para los tests: prueba que lo común (agendas/flujo.py) anda sin la agenda propia.

Vive en los tests y la registra cada test que la usa: la app no la tiene. Guarda en memoria los turnos de un negocio y
contesta por la interfaz, como cualquier adaptador. Se le puede poner latencia, hacerla caer entera o en una operación, y
cortarle la respuesta después de haber hecho lo pedido (lo peor que puede pasar con una red).
"""

import hashlib
import hmac
import itertools
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from app.reservas.agendas.base import (
    Agenda, AvisoDeAgenda, Cambios, Capacidades, CursorVencido, ErrorDeLaAgenda, FirmaInvalida, HorarioTomado, Limites,
    NoSoportado, QuePaso, TurnoAfuera,
)
from app.reservas.disponibilidad import Horario
from app.reservas.modelos import ZONA_HORARIA

CLAVE = b"clave-de-los-avisos-de-la-agenda-simulada"


def firmar(cuerpo: bytes) -> str:
    return hmac.new(CLAVE, cuerpo, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class TurnoSimulado:
    id: str
    recurso_id: str
    inicio: datetime
    hasta: datetime
    firme: bool
    reserva_id: str | None  # None: lo anotó el negocio


class Simulada(Agenda):
    nombre = "simulada"
    marca = "la agenda simulada"
    campos_de_conexion = ("usuario", "clave")

    def __init__(self, recursos: list[str], *, provisionales: bool = True, dias_por_consulta: int | None = None) -> None:
        self.recursos = recursos
        self.provisionales, self.dias_por_consulta = provisionales, dias_por_consulta
        self.latencia = 0.0  # segundos que tarda cada llamada
        self.caida: set[str] = set()  # operaciones que fallan; «todo», todas
        self.cortada: set[str] = set()  # operaciones que se hacen, pero cuya respuesta se pierde
        self.turnos: dict[str, TurnoSimulado] = {}
        self.cambios: list[TurnoAfuera] = []
        self.cursor_minimo = 0  # los cursores de antes ya no valen
        self.llamadas: list[tuple] = []  # (operación, lo que recibió)
        self._candado = threading.Lock()
        self._ids = itertools.count(1)

    # --- Lo que hace el test, «del lado» del negocio ---

    def ocupar(self, inicio: datetime, minutos: int = 30, recurso_id: str | None = None) -> str:
        """El negocio anota un turno por su cuenta."""
        with self._candado:
            return self._crear(recurso_id or self.recursos[0], inicio, inicio + timedelta(minutes=minutos), True, None)

    def borrar(self, id_externo: str) -> None:
        with self._candado:
            turno = self.turnos.pop(id_externo)
            self.cambios.append(TurnoAfuera(id_externo, QuePaso.BORRADO, reserva_id=turno.reserva_id))

    def mover(self, id_externo: str, inicio: datetime) -> None:
        with self._candado:
            t = self.turnos[id_externo]
            self.turnos[id_externo] = replace(t, inicio=inicio, hasta=inicio + (t.hasta - t.inicio))
            self.cambios.append(TurnoAfuera(id_externo, QuePaso.MOVIDO, inicio, t.reserva_id))

    def de(self, reserva_id: str) -> list[TurnoSimulado]:
        return [t for t in self.turnos.values() if t.reserva_id == reserva_id]

    def cuantas(self, operacion: str) -> int:
        return sum(ll[0] == operacion for ll in self.llamadas)

    # --- La interfaz ---

    def capacidades(self) -> Capacidades:
        return Capacidades(provisionales=self.provisionales, avisos=True, profesionales=True,
                           limites=Limites(dias_por_consulta=self.dias_por_consulta))

    def horarios_libres(self, negocio, servicio, desde, hasta, *, conexion, ahora):
        self._llamar("horarios_libres", desde, hasta, conexion=conexion)
        dura = timedelta(minutes=servicio.duracion_minutos + servicio.buffer_minutos)
        with self._candado:
            ocupados = list(self.turnos.values())
        libres = []
        for n in range((hasta - desde).days + 1):
            dia = datetime.combine(desde, datetime.min.time(), ZONA_HORARIA) + timedelta(days=n)
            for media_hora in range(16, 40):  # de 8 a 20: más de lo que atiende el negocio según el puente
                inicio = dia + timedelta(minutes=30 * media_hora)
                libres += [Horario(servicio_id=servicio.id, recurso_id=r, recurso_nombre="", inicio=inicio,
                                   fin=inicio + timedelta(minutes=servicio.duracion_minutos))
                           for r in self.recursos if not any(
                               t.recurso_id == r and t.inicio < inicio + dura and inicio < t.hasta for t in ocupados)]
        self._responder("horarios_libres")
        return libres

    def apartar(self, reserva, *, conexion):
        if not self.provisionales:
            raise NoSoportado(self.marca)
        return self._anotar("apartar", None, reserva, conexion, firme=False)

    def confirmar(self, id_externo, reserva, *, conexion):
        return self._anotar("confirmar", id_externo, reserva, conexion, firme=True)

    def _anotar(self, operacion, id_externo, reserva, conexion, *, firme):
        self._llamar(operacion, reserva, conexion=conexion)
        assert conexion.externo_de(reserva.servicio_id, reserva.recurso_id), "sin vincular"
        with self._candado:
            suyo = self.turnos.get(id_externo) or next(
                (t for t in self.turnos.values() if t.reserva_id == reserva.reserva_id), None)
            if suyo is not None and suyo.inicio == reserva.inicio:
                self.turnos[suyo.id] = replace(suyo, firme=suyo.firme or firme, reserva_id=reserva.reserva_id)
                id_nuevo = suyo.id
            elif any(t.recurso_id == reserva.recurso_id and t.inicio < reserva.ocupa_hasta and reserva.inicio < t.hasta
                     for t in self.turnos.values()):
                raise HorarioTomado()
            else:
                id_nuevo = self._crear(reserva.recurso_id, reserva.inicio, reserva.ocupa_hasta, firme, reserva.reserva_id)
        self._responder(operacion)
        return id_nuevo

    def liberar(self, id_externo, *, conexion):
        self._llamar("liberar", id_externo, conexion=conexion)
        with self._candado:
            if self.turnos.pop(id_externo, None) is not None:
                self.cambios.append(TurnoAfuera(id_externo, QuePaso.BORRADO))
        self._responder("liberar")

    def cambios_desde(self, cursor, *, conexion):
        self._llamar("cambios_desde", cursor, conexion=conexion)
        with self._candado:
            hasta = str(len(self.cambios))
            if cursor is None:
                return Cambios(tuple(TurnoAfuera(t.id, QuePaso.CREADO, t.inicio, t.reserva_id)
                                     for t in self.turnos.values()), hasta, completo=True)
            if int(cursor) < self.cursor_minimo:
                raise CursorVencido()
            return Cambios(tuple(self.cambios[int(cursor):]), hasta)

    def leer_aviso(self, encabezados, cuerpo, *, query, ahora):
        if not hmac.compare_digest(encabezados.get("x-firma", ""), firmar(cuerpo)):
            raise FirmaInvalida()
        return AvisoDeAgenda(negocio_id=cuerpo.decode()) if cuerpo else None

    # --- Por dentro ---

    def _crear(self, recurso_id, inicio, hasta, firme, reserva_id) -> str:
        nuevo = f"ext-{next(self._ids)}"
        self.turnos[nuevo] = TurnoSimulado(nuevo, recurso_id, inicio, hasta, firme, reserva_id)
        self.cambios.append(TurnoAfuera(nuevo, QuePaso.CREADO, inicio, reserva_id))
        return nuevo

    def _llamar(self, operacion, *datos, conexion) -> None:
        self.llamadas.append((operacion, *datos))
        time.sleep(self.latencia)
        if self.caida & {operacion, "todo"}:
            raise ErrorDeLaAgenda(f"simulada: {operacion} no contesta")
        assert dict(conexion.datos) == {"usuario": "sonrisas", "clave": "secreto-de-la-agenda"}

    def _responder(self, operacion) -> None:
        if operacion in self.cortada:
            raise ErrorDeLaAgenda(f"simulada: se cortó la respuesta de {operacion}")
