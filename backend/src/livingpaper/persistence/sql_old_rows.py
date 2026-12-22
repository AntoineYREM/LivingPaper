"""Rows nobody can use any more: ended sessions, and what names a person or an address after 30 days (locks, e-mail links)."""

from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.domain.students import SESSION_HOURS
from livingpaper.persistence.sql_dates import store_date

KEEP = timedelta(days=30)


def forget_old_rows(sessions: sessionmaker[Session], now: datetime) -> None:
    ended = {"cutoff": store_date(now)}
    old = {"cutoff": store_date(now - KEEP)}
    with sessions() as session:
        session.execute(text("DELETE FROM admin_session WHERE expires_at <= :cutoff"), ended)
        session.execute(text("DELETE FROM teacher_session WHERE expires_at <= :cutoff"), ended)
        session.execute(
            text("DELETE FROM student_session WHERE created_at <= :cutoff"),
            {"cutoff": store_date(now - timedelta(hours=SESSION_HOURS))},
        )
        session.execute(text("DELETE FROM sign_in_lock WHERE updated_at <= :cutoff"), old)
        session.execute(text("DELETE FROM student_lock WHERE updated_at <= :cutoff"), old)
        session.execute(text("DELETE FROM email_link_token WHERE expires_at <= :cutoff"), old)
        session.commit()
