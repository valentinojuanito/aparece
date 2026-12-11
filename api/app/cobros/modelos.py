"""Tablas de cobros. Se crean solas con db.iniciar() (create_all), igual que las demás."""

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base, _ahora, _id


class Cliente(Base):
    """Quien paga un plan. Se da de alta solo cuando entra el primer pago."""
    __tablename__ = "clientes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)
    negocio: Mapped[str] = mapped_column(String(120))
    zona: Mapped[str] = mapped_column(String(120))
    rubro: Mapped[str] = mapped_column(String(40))
    nombre: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200))
    whatsapp: Mapped[str] = mapped_column(String(40))
    pais: Mapped[str] = mapped_column(String(60), default="Argentina")
    # Para la factura: CUIT o DNI (opcional) y condición frente al IVA. Sin documento, consumidor final.
    documento: Mapped[str | None] = mapped_column(String(20), nullable=True)
    condicion_iva: Mapped[str] = mapped_column(String(30), default="consumidor_final")
    razon_social: Mapped[str | None] = mapped_column(String(200), nullable=True)
    domicilio: Mapped[str | None] = mapped_column(String(200), nullable=True)
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")  # pendiente | activo | baja
    alta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    baja: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    local_id: Mapped[str | None] = mapped_column(ForeignKey("locales.id"), nullable=True)

    suscripciones: Mapped[list["Suscripcion"]] = relationship(back_populates="cliente", order_by="Suscripcion.creado")


class Suscripcion(Base):
    __tablename__ = "suscripciones"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora, onupdate=_ahora)
    cliente_id: Mapped[str] = mapped_column(ForeignKey("clientes.id"), index=True)
    plan: Mapped[str] = mapped_column(String(20))  # medicion | gestion
    periodo: Mapped[str] = mapped_column(String(10))  # mensual | anual
    moneda: Mapped[str] = mapped_column(String(3))  # ARS | USD | EUR
    metodo: Mapped[str] = mapped_column(String(20))  # mercadopago | payoneer | transferencia | demo
    # pendiente (no pagó) | activa | pausada | cancelada | vencida (alta abandonada: más de 7 días sin pagar)
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")
    monto_lista: Mapped[float] = mapped_column(Float)  # precio del período sin promo
    monto_actual: Mapped[float] = mapped_column(Float)  # lo que se cobra en el próximo cobro
    promo: Mapped[bool] = mapped_column(Boolean, default=False)  # 50% del primer mes
    mp_preapproval_id: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    # Si Mercado Pago no aceptó el mail, el alta va por un plan propio: el preapproval llega cuando el cliente paga.
    mp_plan_id: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    # Último cobro rechazado del que ya se avisó al cliente por mail (para no repetir el aviso).
    mp_ultimo_rechazo: Mapped[str | None] = mapped_column(String(40), nullable=True)
    mp_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    proximo_cobro: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Alta sin pagar: cuándo se le mandó el mail de «¿te quedó algo pendiente?» (una sola vez).
    recordada: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelada: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    cliente: Mapped[Cliente] = relationship(back_populates="suscripciones")
    pagos: Mapped[list["Pago"]] = relationship(back_populates="suscripcion", order_by="Pago.creado")


class Pago(Base):
    """Un cobro. En Mercado Pago llega aprobado por el webhook; afuera nace pendiente y se confirma en el panel."""
    __tablename__ = "pagos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)
    suscripcion_id: Mapped[str] = mapped_column(ForeignKey("suscripciones.id"), index=True)
    origen: Mapped[str] = mapped_column(String(20))  # mercadopago | payoneer | transferencia | demo
    # Id del cobro en Mercado Pago (authorized_payment): evita registrar dos veces el mismo pago.
    externo_id: Mapped[str | None] = mapped_column(String(60), nullable=True, unique=True)
    monto: Mapped[float] = mapped_column(Float)
    moneda: Mapped[str] = mapped_column(String(3))
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")  # pendiente | aprobado | rechazado
    pagado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    desde: Mapped[date] = mapped_column(Date)  # período que paga
    hasta: Mapped[date] = mapped_column(Date)
    avisado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Afuera: el cliente tocó «Ya pagué» (y opcionalmente dejó el número de operación). Falta que lo confirme Valentino.
    informado: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    comprobante: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Afuera: recordatorios mandados después del vencimiento (0: ninguno; 1: el día que vence; 2: a los 3 días).
    recordatorios: Mapped[int] = mapped_column(Integer, default=0)

    suscripcion: Mapped[Suscripcion] = relationship(back_populates="pagos")
    factura: Mapped["Factura | None"] = relationship(back_populates="pago", uselist=False)


class Factura(Base):
    """Factura C (Argentina, automática) o E (afuera, borrador para emitir y marcar en el panel)."""
    __tablename__ = "facturas"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)
    pago_id: Mapped[str] = mapped_column(ForeignKey("pagos.id"), unique=True)
    tipo: Mapped[str] = mapped_column(String(1))  # C | E
    # emitida | simulada (modo demo) | pendiente (Factura E por hacer) | error
    estado: Mapped[str] = mapped_column(String(20))
    origen: Mapped[str] = mapped_column(String(20))  # afipsdk | demo | manual
    punto_venta: Mapped[int] = mapped_column(Integer)
    numero: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cae: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cae_vto: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha: Mapped[date] = mapped_column(Date)
    monto: Mapped[float] = mapped_column(Float)
    moneda: Mapped[str] = mapped_column(String(3))
    datos: Mapped[dict] = mapped_column(JSON, default=dict)  # receptor, concepto y período
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    intentos: Mapped[int] = mapped_column(Integer, default=0)

    pago: Mapped[Pago] = relationship(back_populates="factura")


class Pedido(Base):
    """Botón de baja y botón de arrepentimiento (Disposición 954/2025): cada pedido recibe un código en el momento."""
    __tablename__ = "pedidos_baja"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_ahora)
    tipo: Mapped[str] = mapped_column(String(20))  # baja | arrepentimiento
    codigo: Mapped[str] = mapped_column(String(20), unique=True)
    email: Mapped[str] = mapped_column(String(200))
    negocio: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # resuelta (se canceló sola) | revisar (no encontramos el plan o hay que devolver plata)
    estado: Mapped[str] = mapped_column(String(20))
    detalle: Mapped[str | None] = mapped_column(Text, nullable=True)
