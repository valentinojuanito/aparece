"""La agenda del puente, como un adaptador más: el motor de horarios (disponibilidad.py) y los bloques (res_bloques).

En la app no hace falta llamarla para apartar ni liberar: con la agenda propia, reservas.py ocupa y suelta los bloques en
la misma transacción que cambia la reserva (regla 2), y flujo.py no hace nada. Está completa para que el contrato de la
interfaz se pruebe igual contra ella que contra cualquier otra.
"""

from datetime import date, datetime

from sqlalchemy import delete

from app.db import sesion
from app.reservas import disponibilidad, reservas
from app.reservas.agendas.base import Agenda, Cambios, Capacidades, Conexion, HorarioTomado, TurnoDelPuente
from app.reservas.disponibilidad import Horario
from app.reservas.modelos import Bloque, Negocio, Servicio


class Propia(Agenda):
    nombre = "propia"
    marca = "la agenda de Aparecé"

    def capacidades(self) -> Capacidades:
        return Capacidades(provisionales=True, avisos=False, profesionales=True)

    def horarios_libres(self, negocio: Negocio, servicio: Servicio, desde: date, hasta: date, *, conexion: Conexion,
                        ahora: datetime) -> list[Horario]:
        with reservas.errores_de_la_base(), sesion() as s:
            return disponibilidad.horarios_libres(s, servicio, desde, hasta, ahora=ahora)

    def apartar(self, reserva: TurnoDelPuente, *, conexion: Conexion) -> str:
        return self._ocupar(reserva)

    def confirmar(self, id_externo: str | None, reserva: TurnoDelPuente, *, conexion: Conexion) -> str:
        return self._ocupar(reserva)

    def _ocupar(self, turno: TurnoDelPuente) -> str:
        """Los bloques de una reserva que ya está guardada, por el camino de siempre. Si ya eran suyos, no cambia nada."""
        with reservas._transaccion() as s:
            reserva = reservas._tomar(s, turno.reserva_id)
            if reserva is None:
                raise HorarioTomado()
            try:
                reservas.ocupar_bloques(s, reserva)
            except reservas.HorarioOcupado:
                raise HorarioTomado() from None
            s.commit()
        return turno.reserva_id

    def liberar(self, id_externo: str, *, conexion: Conexion) -> None:
        """Los bloques de una reserva que ya no ocupa su horario. Los de una viva no se sueltan nunca por acá."""
        with reservas._transaccion() as s:
            reserva = reservas._tomar(s, id_externo)
            if reserva is None:
                return
            if reservas._estado_visible(reserva, reservas._ahora()) in ("retenida", "confirmada"):
                raise ValueError("Esa reserva sigue viva: su horario se suelta al cancelarla o al vencer.")
            s.execute(delete(Bloque).where(Bloque.reserva_id == reserva.id))
            s.commit()

    def cambios_desde(self, cursor: str | None, *, conexion: Conexion) -> Cambios:
        return Cambios(turnos=(), cursor=None)  # lo que cambia en el puente ya lo sabe el puente
