"""Tablas del puente de reservas. Todas empiezan con res_ y se crean solas con db.iniciar() (create_all), como las demás."""

import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint, event, false, inspect,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from ..db import Base as BaseDeApareceEntera
from ..db import _ahora, _id

# Regla 10: en la base, UTC con zona; para mostrar y para las reglas del negocio, la hora de Buenos Aires.
ZONA_HORARIA = ZoneInfo("America/Argentina/Buenos_Aires")
# Regla 2: toda reserva ocupa bloques de este tamaño. Duraciones, buffers, grillas y reglas son múltiplos.
MINUTOS_BLOQUE = 5


class FechaUTC(TypeDecorator):
    """Un instante. Se guarda en UTC y siempre vuelve con zona UTC.

    Hace falta porque SQLite no guarda la zona: sin esto, las 9:00 de Buenos Aires volverían como «9:00» a secas.
    """
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Las horas de las reservas llevan zona: una hora sin zona no dice qué instante es.")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _multiplo(columna: str) -> str:
    return f"{columna} % {MINUTOS_BLOQUE} = 0"


class Base(DeclarativeBase):
    """La base de las tablas del módulo.

    Comparte las tablas con el resto de Aparecé (por eso db.iniciar() las crea como a las demás), pero lleva su propia
    lista de clases. Así un «Pago» o un «Negocio» de acá no se confunde con una clase del mismo nombre de otro módulo:
    cobros ya tiene su «Pago», y con una sola lista sus relaciones dejarían de saber a cuál se refieren.
    """
    metadata = BaseDeApareceEntera.metadata


class Negocio(Base):
    """El negocio que da turnos. La seña la cobra con SU Mercado Pago (regla 1): acá van sus tokens, cifrados (regla 8)."""
    __tablename__ = "res_negocios"
    __table_args__ = (
        CheckConstraint(f"grilla_minutos > 0 AND {_multiplo('grilla_minutos')}", name="ck_res_negocios_grilla"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    nombre: Mapped[str] = mapped_column(String(120))
    rubro: Mapped[str] = mapped_column(String(40), default="")
    zona: Mapped[str] = mapped_column(String(120), default="")  # barrio o ciudad, como en el resto de Aparecé
    # Datos comerciales que el negocio publica (para avisarle y para decirle al cliente dónde es).
    direccion: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # false: la dirección no sale en ningún lado (ni en la web, ni para los agentes, ni en los mails). Para mostrarla se
    # usa siempre direccion_visible.
    direccion_publica: Mapped[bool] = mapped_column(Boolean, default=True)
    telefono: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Cada cuántos minutos puede empezar un turno.
    grilla_minutos: Mapped[int] = mapped_column(Integer, default=30)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Negocio inventado para probar: se avisa en cada respuesta («lo simulado se dice»).
    demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Negocio real que está probando (por ejemplo, el de un amigo antes de pagar): anda igual que cualquiera, pero sus
    # números quedan afuera de las métricas, como los del demo (día 6). Se marca en la pantalla del alta.
    prueba: Mapped[bool] = mapped_column(Boolean, default=False)
    # «Atiende los feriados»: con false (lo de siempre) no se ofrecen turnos en los feriados nacionales (feriados.py),
    # salvo los que el dueño abra de a uno desde su agenda (FeriadoAbierto).
    atiende_feriados: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Mercado Pago del negocio, conectado por OAuth.
    mp_user_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    mp_access_token_cifrado: Mapped[str | None] = mapped_column(Text, nullable=True)
    mp_refresh_token_cifrado: Mapped[str | None] = mapped_column(Text, nullable=True)
    mp_token_vence: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # El link privado de la agenda del dueño (ver llave_agenda.py): solo la huella de la llave, nunca la llave. Sacar
    # uno nuevo pisa la huella y el link viejo deja de andar. None: el negocio no tiene link.
    agenda_huella: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agenda_desde: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Cuántos turnos de cada 10 faltaban antes de empezar, según el dueño (0 a 10). Es lo que dijo en la charla, no un
    # dato medido: se muestra aparte de la tasa (faltas.py). None: no lo dijo.
    faltas_de_cada_10: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # A qué hora hay alguien para atender el teléfono (minutos desde la medianoche; días como «01234», 0 = lunes). Solo
    # para contar en el resumen semanal cuántas reservas entraron fuera de ese horario: no cambia cuándo hay turnos.
    mostrador_desde: Mapped[int] = mapped_column(Integer, default=540)
    mostrador_hasta: Mapped[int] = mapped_column(Integer, default=1140)
    mostrador_dias: Mapped[str] = mapped_column(String(7), default="01234")
    # El resumen semanal por mail (resumen.py): la llave del link para dejar de recibirlo y cuándo lo dejó. None: lo
    # recibe.
    resumen_llave: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resumen_baja: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # La ficha de confianza (ficha.py). Localidad, barrio y coberturas son ids de listas fijas (listas.py), nunca texto
    # del negocio. Todo opcional.
    localidad: Mapped[str | None] = mapped_column(String(40), nullable=True)
    barrio: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # La ubicación, redondeada a 3 decimales al guardar (unos 100 metros): alcanza para calcular una distancia y no
    # marca la puerta. Las dos o ninguna. No sale hacia afuera: es para la distancia del buscador.
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    # El número de matrícula, como lo cargó el negocio (letras, números, espacios, puntos, guiones y barras).
    # «Verificada» la marca solo Aparecé con la clave del panel, nunca el negocio, y se cae si cambia el número.
    matricula: Mapped[str | None] = mapped_column(String(40), nullable=True)
    matricula_verificada: Mapped[bool] = mapped_column(Boolean, default=False)
    matricula_verificada_en: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Obras sociales y prepagas con las que trabaja: ids de listas.COBERTURAS separados por coma («particular,osde»).
    coberturas: Mapped[str] = mapped_column(String(400), default="")
    # De dónde salen los horarios (agendas/fuentes.py): la agenda propia o una externa. Se pregunta con fuentes.externa,
    # nunca directo: con RESERVAS_SOLO_DEMO cerrado un negocio real usa siempre la propia.
    fuente_agenda: Mapped[str] = mapped_column(String(20), default="propia", server_default="propia")
    # Con qué se entra a la externa (un JSON), cifrado como los tokens de Mercado Pago. Nunca sale en una respuesta.
    agenda_conexion_cifrada: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Hasta dónde se leyeron los cambios de la externa (Cambios.cursor). None: la próxima vez se lee todo.
    agenda_cursor: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Desde cuándo la externa no se puede leer (agendas/flujo.py). None: la última vez anduvo.
    agenda_falla_desde: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # En pausa: no se ofrece ningún horario ni se le pregunta nada a la externa hasta que la conciliación la vuelva a
    # leer. El motivo es un código fijo: sin_permiso (hay que conectar de nuevo) | sin_respuesta.
    agenda_pausa: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    agenda_pausa_motivo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # La turnera (turnera.py): borrador (de ejemplo, o todavía sin confirmar) → para_revisar (el dueño la confirmó) →
    # aprobada (la aprobó Aparecé con la clave del panel). Mientras no esté aprobada no se ofrece ningún horario. Una vez
    # aprobada no vuelve atrás: el dueño cambia horarios y ausencias solo, y vale al instante.
    turnera_estado: Mapped[str] = mapped_column(String(20), default="aprobada", server_default="aprobada")

    @property
    def direccion_visible(self) -> str | None:
        """La dirección, si el negocio la publica. Lo que sale hacia afuera pasa por acá."""
        return self.direccion if self.direccion_publica else None


class Recurso(Base):
    """Lo que se reserva: un profesional, un sillón, una cancha. Cada uno tiene su propia agenda."""
    __tablename__ = "res_recursos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    # profesional | sillon | cancha. Hoy es solo una etiqueta: todo recurso activo se ofrece para todos los servicios
    # del negocio, así que se carga como recurso solo lo que tiene agenda propia.
    tipo: Mapped[str] = mapped_column(String(20), default="profesional")
    nombre: Mapped[str] = mapped_column(String(120))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    orden: Mapped[int] = mapped_column(Integer, default=0)


class Servicio(Base):
    """Lo que se puede reservar: cuánto dura, cuánto se deja libre después y cuánto se paga."""
    __tablename__ = "res_servicios"
    __table_args__ = (
        CheckConstraint(f"duracion_minutos > 0 AND {_multiplo('duracion_minutos')}", name="ck_res_servicios_duracion"),
        CheckConstraint(f"buffer_minutos >= 0 AND {_multiplo('buffer_minutos')}", name="ck_res_servicios_buffer"),
        CheckConstraint("sena >= 0 AND (precio IS NULL OR precio >= 0)", name="ck_res_servicios_plata"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(120))
    descripcion: Mapped[str | None] = mapped_column(String(300), nullable=True)
    duracion_minutos: Mapped[int] = mapped_column(Integer)
    # Tiempo que queda libre después de cada turno (limpiar, preparar). No se le muestra al cliente.
    buffer_minutos: Mapped[int] = mapped_column(Integer, default=0)
    # En pesos, sin centavos. Precio vacío = el negocio no lo publica. Seña 0 = se reserva sin pagar.
    precio: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sena: Mapped[int] = mapped_column(Integer, default=0)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    orden: Mapped[int] = mapped_column(Integer, default=0)
    # En qué categoría lo encuentra el buscador entre negocios: una de categorias.CATEGORIAS (las mismas palabras que
    # res_negocios.rubro). Vacía: la del rubro de su negocio. Se pregunta con categorias.del_servicio, nunca directo.
    categoria: Mapped[str] = mapped_column(String(20), default="", server_default="")


class Regla(Base):
    """Horario semanal de un recurso: ese día atiende de «desde» a «hasta». Varias el mismo día = horario cortado."""
    __tablename__ = "res_reglas"
    __table_args__ = (
        CheckConstraint("dia >= 0 AND dia <= 6", name="ck_res_reglas_dia"),
        CheckConstraint(f"desde >= 0 AND desde < hasta AND hasta <= 1440 AND {_multiplo('desde')} AND {_multiplo('hasta')}",
                        name="ck_res_reglas_horas"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    recurso_id: Mapped[str] = mapped_column(ForeignKey("res_recursos.id"), index=True)
    dia: Mapped[int] = mapped_column(Integer)  # 0 = lunes … 6 = domingo
    # Minutos desde la medianoche de Buenos Aires: 540 = 9:00, 1080 = 18:00, 1440 = fin del día.
    desde: Mapped[int] = mapped_column(Integer)
    hasta: Mapped[int] = mapped_column(Integer)
    # Desde y hasta qué día de Buenos Aires vale, los dos incluidos («vale desde tal fecha», turnera.py). Vacío: sin
    # tope de ese lado. Así un cambio de horario para más adelante convive con el horario de hoy.
    vale_desde: Mapped[date | None] = mapped_column(Date, nullable=True)
    vale_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)

    def vale_el(self, dia: date) -> bool:
        return (self.vale_desde is None or self.vale_desde <= dia) and (self.vale_hasta is None or dia <= self.vale_hasta)


class DiaSuelto(Base):
    """Un día puntual en que un recurso atiende en otro horario que el de su semana, o atiende un día que normalmente no
    (turnera.py). Varias filas el mismo día = horario cortado. Ese día valen estas filas y no las reglas de la semana.

    Solo abre o cambia: para no atender un día está la ausencia (Excepcion), que gana siempre.
    """
    __tablename__ = "res_dias_sueltos"
    __table_args__ = (
        Index("ix_res_dias_sueltos_recurso_dia", "recurso_id", "dia"),
        CheckConstraint(f"desde >= 0 AND desde < hasta AND hasta <= 1440 AND {_multiplo('desde')} AND {_multiplo('hasta')}",
                        name="ck_res_dias_sueltos_horas"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    recurso_id: Mapped[str] = mapped_column(ForeignKey("res_recursos.id"))
    dia: Mapped[date] = mapped_column(Date)  # el día en hora de Argentina
    desde: Mapped[int] = mapped_column(Integer)
    hasta: Mapped[int] = mapped_column(Integer)


class CambioDeTurnera(Base):
    """El historial de la turnera de un negocio (turnera.py): qué cambió, cuándo y quién (el dueño o Aparecé).

    El resumen lo arma el código con datos del negocio (nombres de profesionales, días, horas): nunca texto libre.
    «antes» es cómo estaba lo que se tocó, para «Deshacer»; no lleva nada de ninguna persona.
    """
    __tablename__ = "res_cambios_turnera"
    __table_args__ = (Index("ix_res_cambios_turnera_negocio", "negocio_id", "creado"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"))
    quien: Mapped[str] = mapped_column(String(10))  # dueno | aparece
    # semana | dia_suelto | dia_suelto_quitado | confirmo | aprobo | deshizo (turnera.TIPOS)
    tipo: Mapped[str] = mapped_column(String(30))
    resumen: Mapped[str] = mapped_column(String(400))
    antes: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON; None: no se puede deshacer
    # Lo raro que dejó el cambio, para mirarlo en el panel sin frenar nada: códigos de turnera.RAROS separados por coma.
    raro: Mapped[str] = mapped_column(String(100), default="")
    deshecho: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)


class Excepcion(Base):
    """Un rato en que no se atiende: feriado o cierre (todo el negocio) o vacaciones (un recurso).

    Es un intervalo [desde, hasta): un día entero va de medianoche a medianoche de Buenos Aires.
    """
    __tablename__ = "res_excepciones"
    # Una excepción al revés no bloquearía nada y nadie se enteraría.
    __table_args__ = (CheckConstraint("desde < hasta", name="ck_res_excepciones_rango"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    # Vacío = todo el negocio.
    recurso_id: Mapped[str | None] = mapped_column(ForeignKey("res_recursos.id"), nullable=True)
    tipo: Mapped[str] = mapped_column(String(20), default="feriado")  # feriado | vacaciones | cierre
    desde: Mapped[datetime] = mapped_column(FechaUTC)
    hasta: Mapped[datetime] = mapped_column(FechaUTC)
    # «No atiendo» (ausencias.py). El rótulo es de una lista fija (ausencias.ROTULOS), nunca texto libre, y solo lo ve el
    # dueño: no sale en ninguna respuesta pública ni en el historial. Vacío: sin rótulo.
    rotulo: Mapped[str] = mapped_column(String(20), default="", server_default="")
    # Se repite cada tantos días (0: no se repite; 7 o 14): [desde, hasta) es la primera vez y las demás no se guardan,
    # las abre el motor al mirar (disponibilidad.veces). Hasta qué día de Buenos Aires puede empezar una vez, inclusive
    # (vacío: sin fin).
    repite_cada: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    repite_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)


class FeriadoAbierto(Base):
    """Un feriado nacional en que un negocio que no atiende los feriados sí atiende: lo abrió el dueño desde su agenda.

    Va aparte de Excepcion porque es lo contrario: una excepción siempre cierra, y todo lo que la lee cuenta con eso."""
    __tablename__ = "res_feriados_abiertos"
    __table_args__ = (UniqueConstraint("negocio_id", "dia", name="uq_res_feriados_abiertos_negocio_dia"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"))
    dia: Mapped[date] = mapped_column(Date)  # el día en hora de Argentina


class Reserva(Base):
    """Un turno. Del cliente, solo nombre, teléfono y, si hace falta, email: nunca datos de salud ni texto libre."""
    __tablename__ = "res_reservas"
    __table_args__ = (
        Index("ix_res_reservas_agenda", "negocio_id", "inicio"),
        # Para el tope de retenidas por teléfono y para encontrar la misma reserva repetida (idempotencia).
        Index("ix_res_reservas_telefono", "cliente_telefono", "estado"),
        Index("ix_res_reservas_espera_id", "espera_id"),
        CheckConstraint("inicio < fin", name="ck_res_reservas_rango"),
        CheckConstraint(f"buffer_minutos >= 0 AND {_multiplo('buffer_minutos')}", name="ck_res_reservas_buffer"),
        CheckConstraint("sena >= 0 AND (precio IS NULL OR precio >= 0)", name="ck_res_reservas_plata"),
        # Una retenida sin vencimiento ocuparía el horario para siempre: nadie la podría vencer.
        CheckConstraint("estado <> 'retenida' OR vence IS NOT NULL", name="ck_res_reservas_retenida_vence"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    actualizado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora, onupdate=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"))
    servicio_id: Mapped[str] = mapped_column(ForeignKey("res_servicios.id"))
    recurso_id: Mapped[str] = mapped_column(ForeignKey("res_recursos.id"))
    inicio: Mapped[datetime] = mapped_column(FechaUTC)
    fin: Mapped[datetime] = mapped_column(FechaUTC)  # fin del turno, sin el buffer
    buffer_minutos: Mapped[int] = mapped_column(Integer, default=0)  # copia del servicio al reservar
    # retenida → confirmada | vencida | cancelada | conflicto; confirmada → cancelada | asistio | ausente
    # conflicto: se pagó la seña y en la agenda externa del negocio el horario ya era de otro. No hay turno.
    estado: Mapped[str] = mapped_column(String(20), default="retenida", index=True)
    # Hasta cuándo se guarda el lugar de una retenida.
    vence: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    origen: Mapped[str] = mapped_column(String(40), default="")  # canal: claude, chatgpt, gemini, web, whatsapp u otro
    # Solo en las reservas de la web: de qué link llegó (qr, instagram, google, whatsapp_link, link u otro; metricas.VIAS).
    # Lo pone el código desde el parámetro «via» de la dirección. Es una pista para contar, nunca un permiso. Vacío por MCP.
    via: Mapped[str] = mapped_column(String(20), default="")
    # Cuándo pasó a confirmada (con seña, cuando entró el pago; sin seña, al reservar). Para las métricas: se guarda
    # aunque después se cancele o se marque la asistencia.
    confirmada_en: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Cuándo se marcó «vino» o «faltó» por última vez, y cuándo se deshizo una marca por última vez. Vacías en lo
    # marcado antes de que existieran: eso no se puede deshacer.
    asistencia_marcada: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    asistencia_deshecha: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Cuándo tocó el dueño «Recordar» por última vez (recordar.py). Solo eso: ni el texto ni si lo mandó.
    recordatorio_abierto: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    cliente_nombre: Mapped[str] = mapped_column(String(120))
    cliente_telefono: Mapped[str] = mapped_column(String(40))
    cliente_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Cuándo se borraron nombre, teléfono y email de la persona (12 meses después del turno, ver retencion.py). La
    # reserva queda, sin datos personales, para las métricas. None mientras los datos están.
    datos_borrados: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Copias del servicio al reservar: lo que se le dijo al cliente no cambia si después se edita el servicio (la plata,
    # en pesos). El nombre es '' en las reservas de antes de guardarlo: se muestra el del servicio (ver nombre_del).
    servicio_nombre: Mapped[str] = mapped_column(String(120), default="")
    precio: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sena: Mapped[int] = mapped_column(Integer, default=0)
    reprograma_de: Mapped[str | None] = mapped_column(ForeignKey("res_reservas.id"), nullable=True)
    # Reprogramar (reprogramar.py) = esta reserva se cancela y nace otra con reprograma_de. Acá queda cuál la reemplazó:
    # así una reprogramada no se cuenta como cancelación ni como reserva nueva. Sin clave foránea (ver espera_id).
    reemplazada_por: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Cuántas veces la persona ya cambió este turno por su cuenta, contando toda la cadena. Puede una (reprogramar.py);
    # los cambios que pide el negocio por una ausencia no suman.
    cambios: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Cuándo dijo el dueño «Lo atiendo igual» de un turno que cae en una ausencia suya (ausencias.py). Vacío: si cae en
    # una ausencia, hay que moverlo y queda entre los pendientes de la agenda. Nunca cancela ni mueve nada solo.
    se_atiende_igual: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Lo que la persona tuvo delante al reservar: qué versión de la política de cancelación del negocio (0: no había
    # cargado ninguna) y el texto exacto, armado por el código (politica.py). Se escriben una vez, al retener, y no se
    # editan nunca (lo impide _lo_aceptado_no_se_edita, más abajo). None en las reservas de antes de guardarlo.
    # Con servicio_nombre, precio, sena, inicio y fin, es el registro de lo que la persona tuvo delante.
    politica_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    politica_texto: Mapped[str | None] = mapped_column(String(600), nullable=True)
    # De qué espera nació (espera.py): el turno se le ofreció a alguien de la lista de espera. Mientras está retenida
    # es la oferta (20 minutos); si llega a confirmada, es un turno recuperado. None en las reservas de siempre.
    # Sin clave foránea: es una columna agregada a una tabla que ya existía (db._migrar) y SQLite no deja sacar una
    # columna que la tenga. El índice va en __table_args__ y, para las bases de antes, en db._INDICES_NUEVOS_RESERVAS.
    espera_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # El cobro de la seña (pagos/): con qué proveedor se creó, su id allá y la clave con la que se pidió (la misma clave
    # no crea dos cobros). Los escribe reservas.guardar_link junto con el Pago. None si no tiene cobro (sin seña, seña
    # simulada) y en las de antes de guardarlo, que son todas de Mercado Pago.
    proveedor_pago: Mapped[str | None] = mapped_column(String(20), nullable=True)
    id_externo: Mapped[str | None] = mapped_column(String(80), nullable=True)
    clave_idempotencia: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Solo si el negocio usa una agenda externa (agendas/flujo.py); con la propia quedan siempre vacías.
    # El id del turno allá. Se vacía cuando se saca: si una que ya no vive lo tiene, falta sacarlo.
    id_externo_agenda: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Hasta cuándo alguien está hablando con la agenda por esta reserva: mientras, nadie más lo hace.
    agenda_en_uso: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Desde cuándo falta en la agenda del negocio (o está en otro horario). La reserva no se cancela sola: decide él.
    agenda_revisar: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Cuándo se verificó el pago de una retenida que todavía espera a la agenda para confirmarse.
    sena_vista: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)

    @property
    def proveedor_del_cobro(self) -> str:
        """Con qué proveedor se creó su cobro. Las que tienen uno de antes de guardarlo son de Mercado Pago."""
        return self.proveedor_pago or "mercadopago"

    def nombre_del(self, servicio: "Servicio") -> str:
        """El nombre del servicio como estaba al reservar."""
        return self.servicio_nombre or servicio.nombre


@event.listens_for(Reserva, "before_update")
def _lo_aceptado_no_se_edita(_mapper, _conexion, reserva: Reserva) -> None:
    """La política que la persona aceptó se escribe al crear la reserva y no cambia más, tampoco de vacía a algo (sería
    inventar lo que aceptó). El servicio, el precio, la seña y el horario ya eran copias que ningún código edita: una
    reserva se cancela o se reprograma con otra, no se corrige."""
    for campo in ("politica_version", "politica_texto"):
        historia = inspect(reserva).attrs[campo].history
        if historia.has_changes() and tuple(historia.deleted) != tuple(historia.added):
            raise ValueError(f"Lo que la persona aceptó al reservar no se edita (campo «{campo}»).")


class VinculoDeAgenda(Base):
    """Qué servicio o calendario de la agenda externa es cada servicio del puente (agendas/). Lo carga el panel."""
    __tablename__ = "res_agenda_vinculos"
    __table_args__ = (UniqueConstraint("servicio_id", "recurso_id", name="uq_res_agenda_vinculos_servicio_recurso"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    servicio_id: Mapped[str] = mapped_column(ForeignKey("res_servicios.id"))
    # Vacío = todos los profesionales que no tengan uno propio.
    recurso_id: Mapped[str | None] = mapped_column(ForeignKey("res_recursos.id"), nullable=True)
    id_externo: Mapped[str] = mapped_column(String(200))


class ConexionDeAgenda(Base):
    """Un link para que el dueño le dé permiso a Aparecé en su agenda externa (OAuth). Vence y se usa una sola vez.

    Como ConexionMP: el «state» que viaja lleva este id (al azar) y una firma que lo ata al negocio y al vencimiento.
    """
    __tablename__ = "res_conexiones_agenda"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # uuid4().hex: no se adivina
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    fuente: Mapped[str] = mapped_column(String(20))  # un código de agendas/fuentes.py
    vence: Mapped[datetime] = mapped_column(FechaUTC)
    usado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)  # null hasta que vuelve
    # conectada | rechazada (el dueño no aceptó, o no dio todos los permisos) | error | reemplazada (se pidió otro)
    resultado: Mapped[str | None] = mapped_column(String(20), nullable=True)


class CanalDeAgenda(Base):
    """Un pedido de avisos a una agenda externa («avisame cuando cambie ese calendario»). Vence solo: hay que pedir otro
    antes. Se guarda lo que hace falta para cortarlo; lo que valida cada aviso es una firma, no esta fila."""
    __tablename__ = "res_agenda_canales"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # el id del canal, al azar
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    fuente: Mapped[str] = mapped_column(String(20))
    calendario: Mapped[str] = mapped_column(String(200))  # qué se vigila, allá
    recurso: Mapped[str] = mapped_column(String(200))  # el id que le pone la agenda a lo vigilado: se pide para cortar
    vence: Mapped[datetime] = mapped_column(FechaUTC)


class Politica(Base):
    """Una versión de la política de cancelación de un negocio, en datos (politica.py). La que vale es la de versión más
    alta; las anteriores quedan para saber qué decía cuando se hizo cada reserva. Nunca se edita ni se borra."""
    __tablename__ = "res_politicas"
    __table_args__ = (
        UniqueConstraint("negocio_id", "version", name="uq_res_politicas_negocio_version"),
        CheckConstraint("version > 0 AND horas_aviso >= 0 AND (tolerancia_minutos IS NULL OR tolerancia_minutos >= 0)",
                        name="ck_res_politicas_datos"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)  # desde cuándo vale esta versión
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    # Con cuántas horas de aviso (o más) el negocio devuelve la seña. 0: no la devuelve nunca.
    horas_aviso: Mapped[int] = mapped_column(Integer)
    sena_descuenta: Mapped[bool] = mapped_column(Boolean)  # la seña se descuenta del precio
    tolerancia_minutos: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None: no lo dice


class Pregunta(Base):
    """Una pregunta frecuente del negocio, para su página (hasta 5). Es el único texto largo que escribe el negocio:
    se guarda limpio (textos.limpiar), se muestra como texto y hacia un agente sale siempre marcado como texto del
    negocio, nunca como instrucción (regla 5). No es de una persona ni de un turno: regla 3 no cambia."""
    __tablename__ = "res_preguntas"
    __table_args__ = (UniqueConstraint("negocio_id", "orden", name="uq_res_preguntas_negocio_orden"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    orden: Mapped[int] = mapped_column(Integer)
    pregunta: Mapped[str] = mapped_column(String(120))
    respuesta: Mapped[str] = mapped_column(String(400))


class Espera(Base):
    """Alguien que espera que se libere un turno de un servicio, entre dos momentos (espera.py).

    De la persona, lo mismo que en una reserva y nada más: nombre, email (obligatorio: es por donde se le avisa) y, si
    lo deja, teléfono. No hay campos de texto libre (regla 3). El origen lo pone el código (el canal: claude, web…).
    Estados: pendiente (todavía no confirmó con el link del mail que ese email es suyo: no recibe ofertas) → activa →
    ofrecida (se le retuvo un turno: la reserva con este espera_id) → reservo; pendiente → vencida (no confirmó a
    tiempo); activa → vencida (terminó la ventana) | baja (se dio de baja con su link). Una ofrecida que no tomó el
    turno vuelve a activa.
    """
    __tablename__ = "res_espera"
    __table_args__ = (
        # El orden de llegada dentro de cada negocio: no hay dos con el mismo número.
        UniqueConstraint("negocio_id", "orden", name="uq_res_espera_negocio_orden"),
        Index("ix_res_espera_casilla", "casilla", "estado"),
        Index("ix_res_espera_telefono", "telefono", "estado"),
        CheckConstraint("desde < hasta", name="ck_res_espera_ventana"),
        CheckConstraint("estado IN ('pendiente', 'activa', 'ofrecida', 'reservo', 'vencida', 'baja')",
                        name="ck_res_espera_estado"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"))
    servicio_id: Mapped[str] = mapped_column(ForeignKey("res_servicios.id"))
    # La ventana: le sirve un turno que empiece en [desde, hasta). Días enteros de Buenos Aires. Al llegar «hasta»,
    # vence sola.
    desde: Mapped[datetime] = mapped_column(FechaUTC)
    hasta: Mapped[datetime] = mapped_column(FechaUTC)
    nombre: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200))
    # La casilla a la que llega ese email (avisos.buzon: sin mayúsculas, sin «+algo» y, en Gmail, sin puntos), para
    # contar el tope de esperas por persona. Sale del email: no es un dato más.
    casilla: Mapped[str] = mapped_column(String(200))
    telefono: Mapped[str] = mapped_column(String(40), default="")  # '' si no lo dejó
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")
    # Hasta cuándo puede confirmar. NULL en las que se anotaron antes de que hubiera que confirmar.
    pendiente_hasta: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    confirmada: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)  # cuándo tocó el link del mail
    orden: Mapped[int] = mapped_column(Integer)  # el orden de llegada en el negocio: 1, 2, 3…
    origen: Mapped[str] = mapped_column(String(40), default="")  # canal: claude, chatgpt, gemini, web u otro
    # Para el link de baja. Se guarda tal cual, como la del resumen semanal: cada mail la repite y solo sirve para salir
    # de la lista (no ve datos ni toma turnos). Viaja solo por mail: ninguna respuesta de la API ni de una tool la trae.
    baja_llave: Mapped[str] = mapped_column(String(64))
    # Cuándo se borraron nombre, email y teléfono (12 meses después de la ventana, ver retencion.py).
    datos_borrados: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)


class CodigoDeEspera(Base):
    """El código del link para confirmar una espera: acá va solo su huella, como en res_accesos. Uno por cada mail que
    se intentó mandar (el código de un intento anterior no se puede volver a escribir), y valen todos hasta que vencen.
    """
    __tablename__ = "res_espera_codigos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    # Sin clave foránea, como res_reservas.espera_id: SQLite tiene que rearmar res_espera para cambiarle un CHECK.
    espera_id: Mapped[str] = mapped_column(String(32), index=True)
    huella: Mapped[str] = mapped_column(String(64))  # sha256 en hexadecimal de «res_espera|espera|código»
    vence: Mapped[datetime] = mapped_column(FechaUTC)


class Bloqueo(Base):
    """Un horario que el negocio dio por fuera del puente (WhatsApp, teléfono, mostrador) y ocupa desde su agenda.

    No es una reserva: no guarda nada de la persona ni cuenta en las métricas. Ocupa sus Bloques igual que una reserva.
    """
    __tablename__ = "res_bloqueos"
    __table_args__ = (
        Index("ix_res_bloqueos_agenda", "negocio_id", "inicio"),
        CheckConstraint("inicio < fin", name="ck_res_bloqueos_rango"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"))
    recurso_id: Mapped[str] = mapped_column(ForeignKey("res_recursos.id"))
    inicio: Mapped[datetime] = mapped_column(FechaUTC)
    fin: Mapped[datetime] = mapped_column(FechaUTC)
    # Un código de una lista fija (bloqueos.ROTULOS) o vacío: nunca texto libre (regla 3).
    rotulo: Mapped[str] = mapped_column(String(20), default="")


class Bloque(Base):
    """Cinco minutos de un recurso tomados por una reserva o por un bloqueo del negocio, uno de los dos. El UNIQUE impide
    dos en el mismo horario (regla 2).

    El UNIQUE solo sirve si «inicio» cae justo en un múltiplo de 5 minutos (9:00:00 y 9:00:01 serían dos filas):
    por eso la base rechaza cualquier otra hora. No hay una forma de escribirlo que valga para los dos motores, así que
    va una validación para Postgres y otra para SQLite, con el mismo nombre.
    """
    __tablename__ = "res_bloques"
    __table_args__ = (
        UniqueConstraint("recurso_id", "inicio", name="uq_res_bloques_recurso_inicio"),
        CheckConstraint(f"MOD(CAST(EXTRACT(EPOCH FROM inicio) * 1000000 AS BIGINT), {MINUTOS_BLOQUE * 60 * 1000000}) = 0",
                        name="ck_res_bloques_alineado").ddl_if(dialect="postgresql"),
        # SQLite guarda la hora como texto «AAAA-MM-DD HH:MM:SS.ffffff» (así la escribe SQLAlchemy).
        CheckConstraint("substr(inicio, 18) = '00.000000' AND "
                        f"CAST(substr(inicio, 15, 2) AS INTEGER) % {MINUTOS_BLOQUE} = 0",
                        name="ck_res_bloques_alineado").ddl_if(dialect="sqlite"),
        CheckConstraint("(reserva_id IS NULL) <> (bloqueo_id IS NULL)", name="ck_res_bloques_de_uno"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    reserva_id: Mapped[str | None] = mapped_column(ForeignKey("res_reservas.id"), index=True, nullable=True)
    bloqueo_id: Mapped[str | None] = mapped_column(ForeignKey("res_bloqueos.id"), index=True, nullable=True)
    recurso_id: Mapped[str] = mapped_column(ForeignKey("res_recursos.id"))
    inicio: Mapped[datetime] = mapped_column(FechaUTC)


class Pago(Base):
    """La seña de una reserva, cobrada con el Mercado Pago del negocio. La plata nunca pasa por Aparecé (regla 1)."""
    __tablename__ = "res_pagos"
    __table_args__ = (
        CheckConstraint("monto > 0", name="ck_res_pagos_monto"),
        # Con nombre, para poder distinguir «este pago ya estaba registrado» de cualquier otro error.
        UniqueConstraint("mp_payment_id", name="uq_res_pagos_mp_payment"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    actualizado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora, onupdate=_ahora)
    reserva_id: Mapped[str] = mapped_column(ForeignKey("res_reservas.id"), index=True)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    monto: Mapped[int] = mapped_column(Integer)  # en pesos
    # pendiente (link creado, sin pagar) | aprobado (confirmó la reserva) | pago_sin_turno (llegó cuando el horario ya
    # no estaba: el negocio lo devuelve o reprograma) | pago_doble (segundo pago de una reserva ya pagada: el negocio
    # lo devuelve) | devuelto (Mercado Pago dice que se devolvió o tuvo un contracargo). Aparecé nunca devuelve plata:
    # solo lo anota y avisa.
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")
    mp_preference_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    # Id del pago en Mercado Pago: evita registrar dos veces el mismo pago.
    mp_payment_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # El link para pagar la seña (el de la preferencia): se guarda para volver a mostrarlo mientras dura la retención.
    link_pago: Mapped[str | None] = mapped_column(Text, nullable=True)
    pagado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # Al reprogramar, la seña pagada pasa al turno nuevo: cambia reserva_id y acá queda el número de la reserva para la
    # que se pagó. No se toca Mercado Pago ni se crea otro pago: un pago es de un solo turno a la vez.
    movido_de: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # «Devolver la seña de $X»: canceló el negocio, o la persona desde el link que él le mandó por una ausencia, o entró un
    # pago de más por el link de antes de mover el turno. La devuelve
    # el dueño desde su Mercado Pago y la marca hecha (Aparecé no mueve plata: regla 1).
    devolver_pedido: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    devolucion_hecha: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)


class LinkDeCambio(Base):
    """El link que el dueño le manda a la persona, por WhatsApp, para que pase a otro día un turno que él no va a poder
    atender (reprogramar.py). Largo, de un solo turno y de un solo uso; se guarda solo su huella y vence cuando empieza
    el turno. Uno vivo por reserva: pedir otro deja sin efecto el anterior."""
    __tablename__ = "res_links_de_cambio"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    reserva_id: Mapped[str] = mapped_column(ForeignKey("res_reservas.id"), unique=True)
    huella: Mapped[str] = mapped_column(String(64))
    vence: Mapped[datetime] = mapped_column(FechaUTC)
    usado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)


class EventoMP(Base):
    """Un aviso (webhook) de Mercado Pago. El id único hace que procesarlo dos veces no cambie nada."""
    __tablename__ = "res_eventos_mp"
    # Con nombre, para poder distinguir «este aviso ya había llegado» de cualquier otro error.
    __table_args__ = (UniqueConstraint("evento_id", name="uq_res_eventos_mp_evento"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    recibido: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    evento_id: Mapped[str] = mapped_column(String(120))
    tipo: Mapped[str] = mapped_column(String(40), default="")
    accion: Mapped[str | None] = mapped_column(String(60), nullable=True)
    recurso_mp_id: Mapped[str | None] = mapped_column(String(60), nullable=True)  # el «data.id» del aviso (el pago)
    mp_user_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    procesado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    resultado: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Quién mandó el aviso (pagos/): dice con qué adaptador se procesa.
    proveedor: Mapped[str] = mapped_column(String(20), default="mercadopago", server_default="mercadopago")


class ConexionMP(Base):
    """Un link para que un negocio conecte su Mercado Pago (OAuth). Vence y se usa una sola vez.

    El «state» que viaja a Mercado Pago lleva este id (al azar) y una firma que lo ata al negocio y al vencimiento.
    """
    __tablename__ = "res_conexiones_mp"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # uuid4().hex: no se adivina
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    vence: Mapped[datetime] = mapped_column(FechaUTC)
    usado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)  # null hasta que vuelve de Mercado Pago
    # Si el link se pidió con PKCE: la vuelta manda el code_verifier solo si el link llevó el desafío (aunque
    # MP_RESERVAS_PKCE cambie en el medio).
    pkce: Mapped[bool] = mapped_column(Boolean, default=False)
    # Con qué proveedor de pagos (pagos/). Los tokens de Mercado Pago siguen en res_negocios.mp_*.
    proveedor: Mapped[str] = mapped_column(String(20), default="mercadopago", server_default="mercadopago")
    # conectada | rechazada (el dueño no aceptó, o esa cuenta no se puede conectar) | error (Mercado Pago no canjeó
    # el code) | reemplazada (se pidió otro)
    resultado: Mapped[str | None] = mapped_column(String(20), nullable=True)


class Aviso(Base):
    """Algo que el negocio tiene que saber (un pago que tiene que devolver, Mercado Pago desconectado).

    Solo un tipo fijo y los ids: el texto sale del tipo al mostrarlo. Se ve en el panel y se le manda al negocio por
    mail (avisos.anotar anota su envío).
    """
    __tablename__ = "res_avisos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    # mp_conectado | mp_reconectar | mp_sin_cobro | mp_corte | pago_sin_turno | pago_doble | sena_devuelta |
    # pago_no_coincide | conflicto | turno_para_revisar | agenda_sin_permiso | agenda_sin_respuesta | agenda_volvio
    # (el texto de cada uno está en avisos.TEXTOS)
    tipo: Mapped[str] = mapped_column(String(40))
    reserva_id: Mapped[str | None] = mapped_column(ForeignKey("res_reservas.id"), nullable=True)
    mp_payment_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    enviado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)  # cuándo salió su mail al negocio


class Acceso(Base):
    """La huella de un código para ver y cancelar una reserva (ver accesos.py). El código nunca se guarda en claro.

    Una reserva puede tener varios: el que generó la web al reservar y el de cada mail de confirmación. Vencen cuando
    termina el turno.
    """
    __tablename__ = "res_accesos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    reserva_id: Mapped[str] = mapped_column(ForeignKey("res_reservas.id"), index=True)
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"))
    # sha256 en hexadecimal de «res_acceso|negocio|reserva|código».
    huella: Mapped[str] = mapped_column(String(64))
    origen: Mapped[str] = mapped_column(String(10))  # web | mail | cambio (ver accesos.ORIGENES)
    vence: Mapped[datetime] = mapped_column(FechaUTC)


class Envio(Base):
    """Un mail (o, más adelante, un WhatsApp) que hay que mandar: la bandeja de salida de los avisos (ver avisos.py).

    Se anota en la misma transacción que el evento que lo causa y se manda después del commit, nunca adentro. La clave
    (UNIQUE) dice qué evento es y para quién: así cada aviso sale una sola vez aunque el aviso de Mercado Pago llegue
    repetido o en paralelo. La dirección no se guarda acá: se lee al mandar, de la reserva o del negocio.
    """
    __tablename__ = "res_envios"
    __table_args__ = (
        UniqueConstraint("clave", name="uq_res_envios_clave"),
        Index("ix_res_envios_pendientes", "estado", "proximo"),
    )

    # Al azar y largo (uuid4): es la clave de idempotencia en Resend, y no puede repetirse entre una base de prueba y
    # la de producción que usen la misma cuenta (Resend tomaría el segundo como «ya salió»).
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    creado: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)
    # «<tipo>:<id del evento>:<destinatario>:<canal>», por ejemplo «reserva_confirmada:<reserva_id>:persona:mail».
    clave: Mapped[str] = mapped_column(String(160))
    tipo: Mapped[str] = mapped_column(String(40))  # el del aviso (avisos.TEXTOS) o reserva_confirmada/reserva_cancelada
    # (o «resumen_semanal»: la clave lleva el lunes de la semana, así sale una sola vez)
    destinatario: Mapped[str] = mapped_column(String(10))  # negocio | persona
    canal: Mapped[str] = mapped_column(String(20), default="mail")
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    reserva_id: Mapped[str | None] = mapped_column(ForeignKey("res_reservas.id"), nullable=True, index=True)
    aviso_id: Mapped[str | None] = mapped_column(ForeignKey("res_avisos.id"), nullable=True)
    # Los de la lista de espera que no son de un turno (confirmar, link de baja): de qué espera. Sin clave foránea, como
    # res_reservas.espera_id.
    espera_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    # pendiente | enviando | enviado | fallido (no se reintenta más) | sin_destino (no hay dirección) | caducado (ya no
    # sirve: empezó el turno, o pasaron 7 días de un aviso al negocio) | sin_efecto (la reserva ya no está como decía
    # el aviso). Uno que pasó el tope de mails queda pendiente, con error tope_direccion o tope_del_dia (ver
    # avisos.TOPE_POR_DIRECCION).
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")
    intentos: Mapped[int] = mapped_column(Integer, default=0)
    proximo: Mapped[datetime] = mapped_column(FechaUTC, default=_ahora)  # desde cuándo se puede intentar
    tomado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)  # cuándo lo tomó un envío en curso
    enviado: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    caduca: Mapped[datetime] = mapped_column(FechaUTC)
    # Un código fijo (http_422, red, timeout, cuota_diaria…): nunca el texto del proveedor.
    error: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # El id que le dio el proveedor al aceptarlo (en Resend, para buscar en su panel si llegó o rebotó).
    proveedor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Solo para que el aviso se guarde antes que su envío en el mismo commit (sin esto, el orden no está garantizado).
    aviso: Mapped["Aviso | None"] = relationship()


class Contador(Base):
    """Cuántas veces pasó algo, por día (de Argentina), negocio, canal, via y paso: solo números (ver metricas.py).

    Pasos: «visita» (la página /reservar cargó los servicios de un negocio), «busqueda» (un agente pidió ver_horarios) y
    «busqueda_red» (el negocio salió como opción en el buscador entre negocios, buscador.py).
    Nada de IP, teléfono, user agent ni texto del cliente. El UNIQUE va sobre todo menos «cantidad», que se suma con un
    upsert atómico; por eso «via» es texto vacío y nunca NULL (con NULL, el UNIQUE no frena duplicados en Postgres).
    """
    __tablename__ = "res_contadores"
    __table_args__ = (
        UniqueConstraint("fecha", "negocio_id", "canal", "via", "paso", name="uq_res_contadores_clave"),
        CheckConstraint("cantidad > 0", name="ck_res_contadores_cantidad"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    fecha: Mapped[date] = mapped_column(Date)  # el día en hora de Argentina
    negocio_id: Mapped[str] = mapped_column(ForeignKey("res_negocios.id"), index=True)
    canal: Mapped[str] = mapped_column(String(20))  # el de clientes.CANALES
    via: Mapped[str] = mapped_column(String(20), default="")  # el de metricas.VIAS, o vacío
    paso: Mapped[str] = mapped_column(String(20))  # visita | busqueda | busqueda_red
    cantidad: Mapped[int] = mapped_column(Integer, default=1)
