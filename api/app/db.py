"""Base de datos: SQLite para la demo. Con DATABASE_URL apuntando a Postgres funciona igual."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import config


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _id() -> str:
    return uuid.uuid4().hex[:12]


class Base(DeclarativeBase):
    pass


class Diagnostico(Base):
    __tablename__ = "diagnosticos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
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
    datos_origen: Mapped[str | None] = mapped_column(String(20), nullable=True)  # ia | demo | manual
    puntaje: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nivel: Mapped[str | None] = mapped_column(String(10), nullable=True)
    resumen: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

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


_engine = None
_Session = None


def iniciar(url: str | None = None) -> None:
    """Crea el motor de base de datos y las tablas. Se puede llamar de nuevo en los tests."""
    global _engine, _Session
    url = url or config().database_url
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    _engine = create_engine(url, **kwargs)
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)


def sesion():
    if _Session is None:
        iniciar()
    return _Session()
