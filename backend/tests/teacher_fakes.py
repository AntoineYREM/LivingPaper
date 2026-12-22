"""In-memory teacher store and a one-admin stand-in, for the use-case tests."""

from datetime import datetime

from livingpaper.application.accounts import AdminAccount
from livingpaper.application.teachers import TeacherAccount, TeacherRequest, TeacherSession
from livingpaper.domain.accounts import LOCK_AFTER, LOCK_MINUTES, normalize_email


class MemoryAdmin:
    def __init__(self, email: str | None) -> None:
        self._email = email

    def get(self) -> AdminAccount | None:
        if self._email is None:
            return None
        return AdminAccount(self._email, "hash", "secret", None, ())


class MemoryTeacherStore:
    def __init__(self) -> None:
        self.requests: dict[str, TeacherRequest] = {}
        self.accounts: dict[str, TeacherAccount] = {}
        self.sessions: dict[str, TeacherSession] = {}
        self.locks: dict[tuple[str, str], tuple[int, datetime | None]] = {}

    def add_request(self, request: TeacherRequest) -> None:
        self.requests[request.id] = request

    def list_requests(self) -> tuple[TeacherRequest, ...]:
        return tuple(sorted(self.requests.values(), key=lambda item: item.created_at, reverse=True))

    def get_request(self, request_id: str) -> TeacherRequest | None:
        return self.requests.get(request_id)

    def request_by_email(self, email: str) -> TeacherRequest | None:
        wanted = normalize_email(email)
        return next((item for item in self.requests.values() if item.email == wanted), None)

    def delete_request(self, request_id: str) -> bool:
        return self.requests.pop(request_id, None) is not None

    def add_account(self, account: TeacherAccount) -> None:
        self.accounts[account.id] = account

    def list_accounts(self) -> tuple[TeacherAccount, ...]:
        return tuple(sorted(self.accounts.values(), key=lambda item: item.created_at, reverse=True))

    def get_account(self, teacher_id: str) -> TeacherAccount | None:
        return self.accounts.get(teacher_id)

    def account_by_email(self, email: str) -> TeacherAccount | None:
        wanted = normalize_email(email)
        return next((item for item in self.accounts.values() if item.email == wanted), None)

    def replace_account(self, account: TeacherAccount) -> None:
        self.accounts[account.id] = account

    def delete_account(self, teacher_id: str) -> None:
        self.accounts.pop(teacher_id, None)

    def create_session(self, session: TeacherSession) -> None:
        self.sessions[session.id_hash] = session

    def get_session(self, id_hash: str) -> TeacherSession | None:
        return self.sessions.get(id_hash)

    def delete_session(self, id_hash: str) -> None:
        self.sessions.pop(id_hash, None)

    def delete_sessions_of(self, teacher_id: str) -> None:
        self.sessions = {key: item for key, item in self.sessions.items() if item.teacher_id != teacher_id}

    def is_locked(self, kind: str, key: str, now: datetime) -> bool:
        found = self.locks.get((kind, key))
        if found is None or found[1] is None:
            return False
        return found[1] > now

    def record_failure(self, kind: str, key: str, now: datetime) -> None:
        from datetime import timedelta

        failures, locked_until = self.locks.get((kind, key), (0, None))
        if locked_until is not None and locked_until <= now:
            failures = 0
        failures += 1
        locked = now + timedelta(minutes=LOCK_MINUTES) if failures >= LOCK_AFTER else None
        self.locks[(kind, key)] = (failures, locked)

    def clear_failures(self, kind: str, key: str) -> None:
        self.locks.pop((kind, key), None)
