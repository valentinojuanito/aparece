"""Base de datos: SQLite en local; en producción, Postgres con DATABASE_URL (Neon, Supabase, Render o Railway)."""

import re
import unicodedata
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine, inspect, select,
                        text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import config


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _id() -> str:
    return uuid.uuid4().hex[:12]


def clave_local(nombre: str, zona: str, rubro: str) -> str:
    """Identifica a un local aunque cambien mayúsculas, tildes o espacios: «Café del Bosque» = «cafe del bosque»."""
    def limpiar(t: str) -> str:
        t = unicodedata.normalize("NFKD", t.lower())
        t = "".join(c for c in t if not unicodedata.combining(c))
        return re.sub(r"[^a-z0-9]+", " ", t).strip()
    return f"{limpiar(nombre)}|{limpiar(zona)}|{rubro}"


class Base(DeclarativeBase):
    pass


class Local(Base):
    """Un negocio que se mide mes a mes. Cada diagnóstico es una foto; el local junta la evolución."""

    __tablename__ = "locales"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    clave: Mapped[str] = mapped_column(String(400), index=True)
    nombre: Mapped[str] = mapped_column(String(120))
    zona: Mapped[str] = mapped_column(String(120))
    rubro: Mapped[str] = mapped_column(String(40))
    direccion: Mapped[str | None] = mapped_column(String(200), nullable=True)
    horario: Mapped[str | None] = mapped_column(String(200), nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)

    diagnosticos: Mapped[list["Diagnostico"]] = relationship(back_populates="local_ref", order_by="Diagnostico.creado")


class Diagnostico(Base):
    __tablename__ = "diagnosticos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    local_id: Mapped[str | None] = mapped_column(ForeignKey("locales.id"), nullable=True, index=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)
    local: Mapped[str] = mapped_column(String(120))
    zona: Mapped[str] = mapped_column(String(120))
    rubro: Mapped[str] = mapped_column(String(40))
    direccion: Mapped[str | None] = mapped_column(String(200), nullable=True)
    horario: Mapped[str | None] = mapped_column(String(200), nullable=True)
    motores: Mapped[list] = mapped_column(JSON, default=list)
    estado: Mapped[str] = mapped_column(String(20), default="en_curso")  # en_curso | listo | error
    progreso: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    # Exactitud de los datos: correctos | un_error | varios_errores | no_lo_conoce | None (sin revisar)
    datos: Mapped[str | None] = mapped_column(String(20), nullable=True)
    datos_detalle: Mapped[str | None] = mapped_column(Text, nullable=True)
    datos_origen: Mapped[str | None] = mapped_column(String(20), nullable=True)  # ia | auto | manual
    puntaje: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nivel: Mapped[str | None] = mapped_column(String(10), nullable=True)
    resumen: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    local_ref: Mapped[Local | None] = relationship(back_populates="diagnosticos")
    respuestas: Mapped[list["Respuesta"]] = relationship(
        back_populates="diagnostico", cascade="all, delete-orphan", order_by="Respuesta.orden"
    )


class Respuesta(Base):
    __tablename__ = "respuestas"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    diagnostico_id: Mapped[str] = mapped_column(ForeignKey("diagnosticos.id"))
    orden: Mapped[int] = mapped_column(Integer)
    numero: Mapped[int] = mapped_column(Integer)  # número de consulta: 1 a 10 base, 11 y 12 sobre el local
    tipo: Mapped[str] = mapped_column(String(10))  # base | local
    consulta: Mapped[str] = mapped_column(Text)
    motor: Mapped[str] = mapped_column(String(20))
    texto: Mapped[str] = mapped_column(Text, default="")
    negocios: Mapped[list] = mapped_column(JSON, default=list)
    fuentes: Mapped[list] = mapped_column(JSON, default=list)
    aparece: Mapped[bool] = mapped_column(Boolean, default=False)
    posicion: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    diagnostico: Mapped[Diagnostico] = relationship(back_populates="respuestas")


class ChecklistMes(Base):
    """Tareas del Plan Gestión de un local en un mes (YYYY-MM): qué se hizo y cuándo."""
    __tablename__ = "checklists"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    local_id: Mapped[str] = mapped_column(ForeignKey("locales.id"), index=True)
    mes: Mapped[str] = mapped_column(String(7))
    estado: Mapped[dict] = mapped_column(JSON, default=dict)  # {clave: {"hecha": bool, "fecha": iso}}
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora, onupdate=_ahora)


class Contenido(Base):
    """Textos para copiar y pegar del Plan Gestión: descripción de la ficha, preguntas frecuentes y respuestas."""
    __tablename__ = "contenidos"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    local_id: Mapped[str] = mapped_column(ForeignKey("locales.id"), index=True)
    diagnostico_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    origen: Mapped[str] = mapped_column(String(10))  # ia | demo
    datos: Mapped[dict] = mapped_column(JSON, default=dict)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)


def buscar_o_crear_local(s, nombre: str, zona: str, rubro: str, direccion: str | None = None,
                         horario: str | None = None) -> Local:
    clave = clave_local(nombre, zona, rubro)
    local = s.scalar(select(Local).where(Local.clave == clave))
    if local is None:
        local = Local(clave=clave, nombre=nombre, zona=zona, rubro=rubro, direccion=direccion, horario=horario)
        s.add(local)
        s.flush()
    else:  # se guardan los datos reales más nuevos
        local.direccion = direccion or local.direccion
        local.horario = horario or local.horario
    return local


def _url(url: str) -> str:
    """Render y Railway dan URLs «postgres://»; SQLAlchemy con psycopg 3 necesita «postgresql+psycopg://»."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


# Columnas que se sumaron a tablas res_* del puente de reservas que ya existían (día 6): create_all no las agrega a una
# tabla que ya está. (tabla, columna, lo que va después del tipo). Solo se agregan; nunca se borra ni se cambia nada.
_COLUMNAS_NUEVAS_RESERVAS = (
    ("res_reservas", "via", "NOT NULL DEFAULT ''"),
    ("res_reservas", "confirmada_en", ""),
    ("res_negocios", "prueba", "NOT NULL DEFAULT FALSE"),
    ("res_negocios", "agenda_huella", ""),
    ("res_negocios", "agenda_desde", ""),
    ("res_reservas", "datos_borrados", ""),
    ("res_negocios", "direccion_publica", "NOT NULL DEFAULT TRUE"),
    ("res_reservas", "servicio_nombre", "NOT NULL DEFAULT ''"),
    ("res_negocios", "faltas_de_cada_10", ""),
    ("res_negocios", "mostrador_desde", "NOT NULL DEFAULT 540"),
    ("res_negocios", "mostrador_hasta", "NOT NULL DEFAULT 1140"),
    ("res_negocios", "mostrador_dias", "NOT NULL DEFAULT '01234'"),
    ("res_negocios", "resumen_llave", ""),
    ("res_negocios", "resumen_baja", ""),
    ("res_reservas", "asistencia_marcada", ""),
    ("res_reservas", "asistencia_deshecha", ""),
    ("res_reservas", "recordatorio_abierto", ""),
    # La ficha de confianza y la política en datos (mejora 1).
    ("res_negocios", "localidad", ""),
    ("res_negocios", "barrio", ""),
    ("res_negocios", "lat", ""),
    ("res_negocios", "lng", ""),
    ("res_negocios", "matricula", ""),
    ("res_negocios", "matricula_verificada", "NOT NULL DEFAULT FALSE"),
    ("res_negocios", "matricula_verificada_en", ""),
    ("res_negocios", "coberturas", "NOT NULL DEFAULT ''"),
    ("res_reservas", "politica_version", ""),
    ("res_reservas", "politica_texto", ""),
    # La lista de espera (mejora 3): de qué espera nació la reserva. La tabla res_espera es nueva y se crea sola.
    ("res_reservas", "espera_id", ""),
    # La puerta de pagos: con qué proveedor se cobra. Todo lo que ya estaba es de Mercado Pago.
    ("res_reservas", "proveedor_pago", ""),
    ("res_reservas", "id_externo", ""),
    ("res_reservas", "clave_idempotencia", ""),
    ("res_conexiones_mp", "proveedor", "NOT NULL DEFAULT 'mercadopago'"),
    ("res_eventos_mp", "proveedor", "NOT NULL DEFAULT 'mercadopago'"),
    # La lista de espera con el email verificado. Las que ya estaban no tienen que confirmar (quedan en NULL).
    ("res_espera", "pendiente_hasta", ""),
    ("res_espera", "confirmada", ""),
    ("res_envios", "espera_id", ""),
    # La puerta de agendas: de dónde salen los horarios. Todos los que ya estaban siguen con la agenda propia.
    ("res_negocios", "fuente_agenda", "NOT NULL DEFAULT 'propia'"),
    ("res_negocios", "agenda_conexion_cifrada", ""),
    ("res_negocios", "agenda_cursor", ""),
    ("res_negocios", "agenda_falla_desde", ""),
    ("res_negocios", "agenda_pausa", ""),
    ("res_negocios", "agenda_pausa_motivo", ""),
    ("res_reservas", "id_externo_agenda", ""),
    # Los feriados nacionales: nadie los atiende hasta que lo marque. La tabla res_feriados_abiertos se crea sola.
    ("res_negocios", "atiende_feriados", "NOT NULL DEFAULT FALSE"),
    ("res_reservas", "agenda_en_uso", ""),
    ("res_reservas", "agenda_revisar", ""),
    ("res_reservas", "sena_vista", ""),
    # El buscador entre negocios (mejora 2): la categoría de cada servicio. Vacía: la del rubro de su negocio.
    ("res_servicios", "categoria", "NOT NULL DEFAULT ''"),
    # La turnera: las que ya estaban quedan aprobadas (ya se estaban ofreciendo) y sus reglas, sin fechas.
    ("res_negocios", "turnera_estado", "NOT NULL DEFAULT 'aprobada'"),
    ("res_reglas", "vale_desde", ""),
    ("res_reglas", "vale_hasta", ""),
    # «No atiendo» (ausencias.py): el rótulo, la repetición y el «Lo atiendo igual» de un turno.
    ("res_excepciones", "rotulo", "NOT NULL DEFAULT ''"),
    ("res_excepciones", "repite_cada", "NOT NULL DEFAULT 0"),
    ("res_excepciones", "repite_hasta", ""),
    ("res_reservas", "se_atiende_igual", ""),
    ("res_reservas", "reemplazada_por", ""),
    ("res_reservas", "cambios", "NOT NULL DEFAULT 0"),
    ("res_pagos", "movido_de", ""),
    ("res_pagos", "devolver_pedido", ""),
    ("res_pagos", "devolucion_hecha", ""),
)
# Los índices de esas columnas: create_all tampoco agrega índices a una tabla que ya existe.
_INDICES_NUEVOS_RESERVAS = (("ix_res_reservas_espera_id", "res_reservas", "espera_id"),
                            ("ix_res_envios_espera_id", "res_envios", "espera_id"))


def _migrar_reservas(motor) -> None:
    """Agrega las columnas nuevas de las tablas res_* si faltan. Correrla de nuevo no cambia nada."""
    revisor = inspect(motor)
    tablas = set(revisor.get_table_names())
    for tabla, columna, resto in _COLUMNAS_NUEVAS_RESERVAS:
        if tabla not in tablas or columna in {c["name"] for c in revisor.get_columns(tabla)}:
            continue
        tipo = Base.metadata.tables[tabla].c[columna].type.compile(dialect=motor.dialect)
        with motor.begin() as con:
            con.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo} {resto}".rstrip()))
    for indice, tabla, columna in _INDICES_NUEVOS_RESERVAS:
        if tabla in tablas:
            with motor.begin() as con:
                con.execute(text(f"CREATE INDEX IF NOT EXISTS {indice} ON {tabla} ({columna})"))


def _bloques_de_un_bloqueo(motor) -> None:
    """Deja que un bloque sea de un bloqueo del negocio y no de una reserva (res_bloques.bloqueo_id). Las tablas nuevas ya
    nacen así. En Postgres se cambia la tabla en su lugar; SQLite no puede aflojar un NOT NULL, así que se arma de nuevo
    con sus mismas filas. Todo en una transacción; correrla de nuevo no cambia nada."""
    revisor = inspect(motor)
    if "res_bloques" not in revisor.get_table_names() or \
            "bloqueo_id" in {c["name"] for c in revisor.get_columns("res_bloques")}:
        return
    tabla = Base.metadata.tables["res_bloques"]
    with motor.begin() as con:
        if motor.dialect.name == "sqlite":
            for indice in revisor.get_indexes("res_bloques"):
                con.execute(text(f'DROP INDEX "{indice["name"]}"'))
            con.execute(text("ALTER TABLE res_bloques RENAME TO res_bloques_vieja"))
            tabla.create(con)
            con.execute(text("INSERT INTO res_bloques (id, reserva_id, recurso_id, inicio) "
                             "SELECT id, reserva_id, recurso_id, inicio FROM res_bloques_vieja"))
            con.execute(text("DROP TABLE res_bloques_vieja"))
            return
        con.execute(text("ALTER TABLE res_bloques ALTER COLUMN reserva_id DROP NOT NULL"))
        con.execute(text("ALTER TABLE res_bloques ADD COLUMN bloqueo_id VARCHAR(32) REFERENCES res_bloqueos (id)"))
        con.execute(text("ALTER TABLE res_bloques ADD CONSTRAINT ck_res_bloques_de_uno "
                         "CHECK ((reserva_id IS NULL) <> (bloqueo_id IS NULL))"))
        con.execute(text("CREATE INDEX ix_res_bloques_bloqueo_id ON res_bloques (bloqueo_id)"))


def _espera_pendiente(motor) -> None:
    """Deja que una espera esté «pendiente» (sin confirmar el email): el CHECK de los estados de las bases que ya
    existían no lo tenía. En Postgres se cambia el CHECK; SQLite no puede, así que la tabla se arma de nuevo con sus
    mismas filas. Todo en una transacción; correrla de nuevo no cambia nada."""
    revisor = inspect(motor)
    if "res_espera" not in revisor.get_table_names():
        return
    estados = next((c["sqltext"] for c in revisor.get_check_constraints("res_espera")
                    if c["name"] == "ck_res_espera_estado"), "")
    if "pendiente" in estados:
        return
    tabla = Base.metadata.tables["res_espera"]
    with motor.begin() as con:
        if motor.dialect.name == "sqlite":
            columnas = ", ".join(c["name"] for c in revisor.get_columns("res_espera"))
            for indice in revisor.get_indexes("res_espera"):
                con.execute(text(f'DROP INDEX "{indice["name"]}"'))
            con.execute(text("ALTER TABLE res_espera RENAME TO res_espera_vieja"))
            tabla.create(con)
            con.execute(text(f"INSERT INTO res_espera ({columnas}) SELECT {columnas} FROM res_espera_vieja"))
            con.execute(text("DROP TABLE res_espera_vieja"))
            return
        nuevo = next(c for c in tabla.constraints if c.name == "ck_res_espera_estado")
        con.execute(text("ALTER TABLE res_espera DROP CONSTRAINT IF EXISTS ck_res_espera_estado"))
        con.execute(text(f"ALTER TABLE res_espera ADD CONSTRAINT ck_res_espera_estado CHECK ({nuevo.sqltext})"))


def _migrar(motor) -> None:
    """Agrega la columna local_id a bases creadas antes del historial y agrupa los diagnósticos viejos por local, y las
    columnas nuevas del puente de reservas."""
    _migrar_reservas(motor)
    _bloques_de_un_bloqueo(motor)
    _espera_pendiente(motor)
    columnas = {c["name"] for c in inspect(motor).get_columns("diagnosticos")}
    if "local_id" not in columnas:
        with motor.begin() as con:
            con.execute(text("ALTER TABLE diagnosticos ADD COLUMN local_id VARCHAR(32)"))
    with _Session() as s:
        sueltos = s.scalars(select(Diagnostico).where(Diagnostico.local_id.is_(None))).all()
        for d in sueltos:
            d.local_id = buscar_o_crear_local(s, d.local, d.zona, d.rubro, d.direccion, d.horario).id
        if sueltos:
            s.commit()


_engine = None
_Session = None


def iniciar(url: str | None = None) -> None:
    """Crea el motor de base de datos y las tablas. Se puede llamar de nuevo en los tests."""
    global _engine, _Session
    url = _url(url or config().database_url)
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    _engine = create_engine(url, **kwargs)
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    from .reservas import modelos as _reservas  # noqa: F401  (registra las tablas res_* del puente de reservas)
    Base.metadata.create_all(_engine)
    _migrar(_engine)


def sesion():
    if _Session is None:
        iniciar()
    return _Session()
