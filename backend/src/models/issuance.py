from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class Issuance(Base):
    __tablename__ = 'issuances'

    run_id: Mapped[int] = mapped_column(ForeignKey('analysis_runs.id'), primary_key=True)
    created_by: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    created_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    segments: Mapped[list] = mapped_column(JSON)
    tallies: Mapped[list] = mapped_column(JSON)
    confirmed: Mapped[dict] = mapped_column(JSON)
    signed_by: Mapped[int | None] = mapped_column(ForeignKey('accounts.id'), nullable=True)
    signed_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    outcome: Mapped[dict | None] = mapped_column(JSON, nullable=True)
