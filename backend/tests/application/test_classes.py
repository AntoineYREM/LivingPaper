"""Creating classes, their codes, the limits, and whether the chat of a class is on."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from livingpaper.application.budgets import BudgetService, MemoryBudgetStore
from livingpaper.application.classes import ClassChat, ClassService, MemoryClassStore
from livingpaper.application.platform_offer import MemoryOfferStore, OfferService
from livingpaper.application.teachers import TeacherAccount
from livingpaper.domain.classes import CODE_ALPHABET, code_is_valid
from livingpaper.domain.costs import CostLine


class FrozenClock:
    def __init__(self) -> None:
        self._now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def set(self, moment: datetime) -> None:
        self._now = moment


class Books:
    def exists_done(self, book_id: str) -> bool:
        return book_id in {"alice", "cyrano", "bovary"}

    def has_character(self, book_id: str, position: int) -> bool:
        return self.exists_done(book_id) and position == 1

    def positions(self, book_id: str) -> tuple[int, ...]:
        return (1,) if self.exists_done(book_id) else ()


class Teachers:
    def __init__(self) -> None:
        self.accounts: dict[str, TeacherAccount] = {}

    def get_account(self, teacher_id: str) -> TeacherAccount | None:
        return self.accounts.get(teacher_id)


class Moderator:
    def __init__(self, ready: bool = True) -> None:
        self._ready = ready

    def ready(self) -> bool:
        return self._ready


def _teacher(teacher_id: str = "t1", disabled: bool = False) -> TeacherAccount:
    return TeacherAccount(
        id=teacher_id,
        name="Ada",
        email="ada@example.com",
        school="West",
        password_hash="hash",
        language="en",
        disabled=disabled,
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )


def _world() -> tuple[ClassService, ClassChat, OfferService, BudgetService, Teachers, FrozenClock, MemoryClassStore]:
    clock = FrozenClock()
    store = MemoryClassStore()
    offer = OfferService(MemoryOfferStore(), Books())
    offer.offer("alice", public=False, classes=True)
    offer.offer("cyrano", public=False, classes=True)
    budgets = BudgetService(MemoryBudgetStore(), clock)
    teachers = Teachers()
    teachers.accounts["t1"] = _teacher()
    teachers.accounts["t2"] = _teacher("t2")
    classes = ClassService(store, offer, budgets, clock)
    chat = ClassChat(store, teachers, offer, budgets, Moderator(), clock)
    return classes, chat, offer, budgets, teachers, clock, store


def test_a_class_code_comes_from_the_alphabet_and_is_unique() -> None:
    classes, _chat, _offer, _budgets, _teachers, _clock, store = _world()
    first = classes.create("t1", "4e B", ["alice", "cyrano"], informed=True)
    second = classes.create("t1", "3e A", ["alice"], informed=True)

    assert first is not None and second is not None
    assert code_is_valid(first.code) and code_is_valid(second.code)
    assert first.code != second.code
    assert all(character in CODE_ALPHABET for character in first.code)
    assert store.by_code(first.code) is not None


def test_creating_a_class_needs_the_informed_tick_and_stores_the_date() -> None:
    classes, _chat, _offer, _budgets, _teachers, clock, _store = _world()

    refused = classes.create("t1", "4e B", ["alice"], informed=False)
    created = classes.create("t1", "4e B", ["alice"], informed=True)

    assert refused is None
    assert created is not None
    assert created.informed_at == clock.now()


def test_a_forged_or_withdrawn_book_is_refused() -> None:
    classes, _chat, offer, _budgets, _teachers, _clock, _store = _world()
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None

    forged = classes.create("t1", "3e A", ["not-a-book"], informed=True)
    offer.offer("alice", public=False, classes=False)
    withdrawn = classes.update("t1", created.id, "4e B", ["alice"])
    usable = classes.usable_books(created.id)

    assert forged is None
    assert withdrawn is False
    assert usable == ()


def test_the_eleventh_class_of_a_teacher_is_refused() -> None:
    classes, _chat, _offer, _budgets, _teachers, _clock, _store = _world()
    for index in range(10):
        assert classes.create("t1", f"Class {index}", ["alice"], informed=True) is not None

    refused = classes.create("t1", "Class 10", ["alice"], informed=True)

    assert refused is None
    assert len(classes.of_teacher("t1")) == 10


def test_a_teacher_does_not_see_another_teachers_class() -> None:
    classes, _chat, _offer, _budgets, _teachers, _clock, _store = _world()
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None

    assert classes.owned("t2", created.id) is None
    assert classes.update("t2", created.id, "Stolen", ["alice"]) is False
    assert classes.close("t2", created.id) is False
    assert classes.new_code("t2", created.id) is None


def test_closing_and_a_new_code_change_the_class() -> None:
    classes, chat, _offer, _budgets, _teachers, _clock, _store = _world()
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None
    old = created.code

    assert classes.close("t1", created.id) is True
    closed = classes.owned("t1", created.id)
    assert closed is not None and closed.closed
    assert chat.state(created.id).on is False
    assert chat.state(created.id).reason == "closed"

    assert classes.reopen("t1", created.id) is True
    renewed = classes.new_code("t1", created.id)
    assert renewed is not None and renewed != old
    opened = classes.owned("t1", created.id)
    assert opened is not None and opened.code == renewed and not opened.closed


def test_a_disabled_teachers_class_chat_is_off() -> None:
    classes, chat, _offer, _budgets, teachers, _clock, _store = _world()
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None
    teachers.accounts["t1"] = _teacher(disabled=True)

    state = chat.state(created.id)

    assert state.on is False
    assert state.reason == "teacher_disabled"


def test_class_costs_do_not_count_in_the_site_budget_and_visitor_costs_do_not_count_in_a_class() -> None:
    classes, chat, offer, budgets, _teachers, clock, _store = _world()
    offer.choose_class_model("model")
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None
    now = clock.now()
    budgets.add_line(
        CostLine(
            at=now,
            day="2026-06-15",
            visitor_id="visitor",
            ip_hash="a" * 64,
            kind="reply",
            model_id="m",
            input_tokens=1,
            cached_input_tokens=0,
            output_tokens=1,
            cost=Decimal("5"),
        )
    )
    budgets.add_class_line(created.id, Decimal("0.10"), now)

    assert budgets.today().cost == Decimal("5")
    assert budgets.spent_by_class(created.id) == Decimal("0.10")
    assert chat.state(created.id).on is True


def test_the_class_cap_and_the_all_classes_cap_turn_the_chat_off_until_the_first() -> None:
    classes, chat, offer, budgets, _teachers, clock, _store = _world()
    offer.choose_class_model("model")
    first = classes.create("t1", "4e B", ["alice"], informed=True)
    second = classes.create("t1", "3e A", ["cyrano"], informed=True)
    assert first is not None and second is not None
    now = clock.now()
    budgets.add_class_line(first.id, Decimal("2"), now)

    class_spent = chat.state(first.id)
    other_open = chat.state(second.id)

    assert class_spent.on is False
    assert class_spent.reason == "class_budget"
    assert other_open.on is True

    budgets.add_class_line(second.id, Decimal("18"), now)
    all_spent = chat.state(second.id)
    assert all_spent.on is False
    assert all_spent.reason == "all_classes_budget"

    clock.set(datetime(2026, 7, 1, 0, 0, tzinfo=UTC) + timedelta(hours=1))
    assert chat.state(first.id).on is True
    assert chat.state(second.id).on is True


def test_without_a_class_model_or_moderation_the_chat_is_off() -> None:
    classes, _chat, offer, budgets, teachers, clock, store = _world()
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None
    no_model = ClassChat(store, teachers, offer, budgets, Moderator(), clock)
    missing = no_model.state(created.id)
    offer.choose_class_model("model")
    no_moderation = ClassChat(store, teachers, offer, budgets, Moderator(ready=False), clock)

    assert missing.reason == "no_class_model"
    assert no_moderation.state(created.id).reason == "no_moderation"


def test_the_chat_state_names_a_calm_text_for_each_reason() -> None:
    classes, chat, offer, _budgets, _teachers, _clock, _store = _world()
    created = classes.create("t1", "4e B", ["alice"], informed=True)
    assert created is not None
    classes.close("t1", created.id)

    closed = chat.state(created.id)
    offer.choose_class_model("model")
    classes.reopen("t1", created.id)
    opened = chat.state(created.id)

    assert closed.text_key == "classChat.closed"
    assert opened.on is True
    assert opened.text_key == ""
