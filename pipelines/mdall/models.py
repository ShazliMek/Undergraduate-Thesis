
from datetime import date

from sqlalchemy import (
    Integer, String, Date, ForeignKey
)
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class Company(Base):
    __tablename__ = "mdall_companies"

    company_id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    company_name: Mapped[str | None] = mapped_column(String)
    company_status: Mapped[str | None] = mapped_column(String(5))

    addr_line_1: Mapped[str | None] = mapped_column(String)
    city: Mapped[str | None] = mapped_column(String)
    country_cd: Mapped[str | None] = mapped_column(String(5))
    postal_code: Mapped[str | None] = mapped_column(String)


class Licence(Base):
    __tablename__ = "mdall_licences"

    original_licence_no: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    licence_name: Mapped[str | None] = mapped_column(String)
    licence_status: Mapped[str | None] = mapped_column(String(5))
    appl_risk_class: Mapped[int | None] = mapped_column(Integer)

    first_licence_status_dt: Mapped[date | None] = mapped_column(Date)
    last_refresh_dt: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)

    licence_type_cd: Mapped[str | None] = mapped_column(String(10))
    licence_type_desc: Mapped[str | None] = mapped_column(String)

    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("mdall_companies.company_id")
    )


class Device(Base):
    __tablename__ = "mdall_devices"

    device_id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    original_licence_no: Mapped[int | None] = mapped_column(
        ForeignKey("mdall_licences.original_licence_no")
    )

    trade_name: Mapped[str | None] = mapped_column(String)

    first_licence_dt: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
