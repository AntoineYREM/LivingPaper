"""data/prompts.json: the prompts users can read and edit, kept up to date without losing an edit."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from livingpaper.application.prompts import ALL_PROMPT_KEYS, PromptFileError, PromptKeys, variables_of
from livingpaper.domain.template import Template
from livingpaper.persistence import replaced_defaults
from livingpaper.persistence.prompt_file import PROMPTS_FILE_NAME, FilePromptProvider, ensure_prompt_file
from livingpaper.persistence.replaced_defaults import was_shipped
from tests.persistence.conftest import DEFAULT_PROMPTS


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


def prompts_file(data: Path) -> Path:
    return data / PROMPTS_FILE_NAME


def write_prompts(data: Path, prompts: dict[str, Any], schema_version: int = 1) -> None:
    data.mkdir(parents=True, exist_ok=True)
    prompts_file(data).write_text(json.dumps({"schemaVersion": schema_version, "prompts": prompts}), encoding="utf-8")


def read_prompts(data: Path) -> dict[str, Any]:
    prompts: dict[str, Any] = json.loads(prompts_file(data).read_text(encoding="utf-8"))["prompts"]
    return prompts


def defaults() -> dict[str, Any]:
    prompts: dict[str, Any] = json.loads(DEFAULT_PROMPTS.read_text(encoding="utf-8"))["prompts"]
    return prompts


def ensure(data: Path) -> None:
    ensure_prompt_file(data, DEFAULT_PROMPTS)


# ---- The file kept up to date at start ----


def test_ensure_creates_the_folder_and_the_file_with_every_default_prompt(data: Path) -> None:
    ensure(data)

    assert sorted(read_prompts(data)) == sorted(defaults())


def test_ensure_writes_a_readable_file(data: Path) -> None:
    ensure(data)

    text = prompts_file(data).read_text(encoding="utf-8")
    # Indented, with apostrophes and < > written as they are, as the .NET version writes it.
    assert "\n  " in text
    assert "'" in text
    assert "\\u0027" not in text
    assert "\\u003C" not in text


def test_the_default_prompts_are_each_valid_and_describe_their_variables(data: Path) -> None:
    ensure(data)

    prompts = read_prompts(data)
    for key in ALL_PROMPT_KEYS:
        description = prompts[key]["description"]
        template = Template.parse(prompts[key]["template"])
        assert description.strip()
        assert template.find_unknown_variables(variables_of(key)) == (), key
        for variable in variables_of(key):
            assert f"{{{variable}}}" in description, f"the description of {key} must list {{{variable}}}"


def test_the_default_prompts_are_all_usable_through_the_provider(data: Path) -> None:
    ensure(data)
    provider = FilePromptProvider(data)

    for key in ALL_PROMPT_KEYS:
        text = provider.render(key, {name: f"<{name}>" for name in variables_of(key)})
        assert text.strip()
        assert not re.search(r"\{[A-Za-z][A-Za-z0-9]*\}", text), f"{key} still has an unreplaced variable"


def test_the_default_prompts_follow_the_rules_of_the_project(data: Path) -> None:
    ensure(data)
    prompts = read_prompts(data)

    assert "{maxCharacters}" in prompts[PromptKeys.MERGE_CHARACTERS]["template"]
    assert "language the user writes in" in prompts[PromptKeys.CHAT_SYSTEM]["template"]
    assert "last message" in prompts[PromptKeys.CHAT_SYSTEM]["template"]
    assert "young audience" in prompts[PromptKeys.CHAT_SYSTEM]["template"]
    assert "English" in prompts[PromptKeys.READ_PART]["template"]


def test_ensure_leaves_an_up_to_date_file_untouched(data: Path) -> None:
    ensure(data)
    before = prompts_file(data).stat().st_mtime_ns, prompts_file(data).read_bytes()

    ensure(data)

    assert (prompts_file(data).stat().st_mtime_ns, prompts_file(data).read_bytes()) == before


def test_ensure_adds_a_missing_prompt_without_touching_the_others(data: Path) -> None:
    prompts = defaults()
    del prompts[PromptKeys.PLOT_SUMMARY]
    prompts[PromptKeys.CHAT_STORY] = {"description": "mine", "template": "My own story section."}
    write_prompts(data, prompts)

    ensure(data)

    written = read_prompts(data)
    assert written[PromptKeys.PLOT_SUMMARY] == defaults()[PromptKeys.PLOT_SUMMARY]
    assert written[PromptKeys.CHAT_STORY] == {"description": "mine", "template": "My own story section."}


@pytest.mark.parametrize("template", ["", "   ", "Broken {unknownVariable}"])
def test_ensure_never_overwrites_an_edited_prompt_even_when_it_is_empty_or_invalid(data: Path, template: str) -> None:
    prompts = defaults()
    prompts[PromptKeys.CHAT_SYSTEM] = {"description": "d", "template": template}
    write_prompts(data, prompts)

    ensure(data)

    assert read_prompts(data)[PromptKeys.CHAT_SYSTEM]["template"] == template


def test_ensure_replaces_a_prompt_that_is_still_an_earlier_default(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = "An earlier default of the chat prompt."
    monkeypatch.setitem(replaced_defaults.HASHES, PromptKeys.CHAT_SYSTEM, frozenset({hashlib.sha256(old.encode()).hexdigest()}))
    prompts = defaults()
    prompts[PromptKeys.CHAT_SYSTEM] = {"description": "d", "template": old}
    write_prompts(data, prompts)

    ensure(data)

    assert read_prompts(data)[PromptKeys.CHAT_SYSTEM] == defaults()[PromptKeys.CHAT_SYSTEM]


@pytest.mark.parametrize("ending", ["\r\n", "\r", " "])
def test_an_earlier_default_is_recognized_whatever_its_line_endings(ending: str) -> None:
    lines = "First line.\nSecond line."
    known = {hashlib.sha256(lines.encode()).hexdigest()}

    assert was_shipped(PromptKeys.CHAT_SYSTEM, lines.replace("\n", ending), {PromptKeys.CHAT_SYSTEM: frozenset(known)})


def test_a_prompt_edited_even_slightly_is_kept() -> None:
    lines = "First line.\nSecond line."
    known = {PromptKeys.CHAT_SYSTEM: frozenset({hashlib.sha256(lines.encode()).hexdigest()})}

    assert not was_shipped(PromptKeys.CHAT_SYSTEM, lines + " ", known)
    assert not was_shipped(PromptKeys.READ_PART, lines, known)


def test_the_hashes_of_the_dotnet_version_are_kept() -> None:
    # A chat prompt of an older version, never edited, must still be recognized after the move to Python.
    assert "ad28d64e01a6818fcfddec26d7c12d60478dc9747903ee337383627b9c44b3f8" in replaced_defaults.HASHES[PromptKeys.CHAT_SYSTEM]
    assert len(replaced_defaults.HASHES[PromptKeys.READ_PART]) == 5


PREVIOUS_CHAT_DEFAULT = "efb59958489d3f077701774cd7ba6d1f814a8b3ad289bdc476262f5b342a2037"
PREVIOUS_CHAT_TEMPLATE = (
    'You play {characterName}, a character of the book "{bookTitle}". Here is your profile:\n{profile}\n\n{story}\n\nRules:\n'
    "- You ARE {characterName}: answer in the first person, with your personality and your way of speaking.\n"
    "- Answer in the language the user writes in (the language of their last message: if they change language, you change too), "
    "as in a dialogue: a few sentences, no long story.\n"
    "- You lived your story, but you remember of it only what is written above. When the user asks for a fact of your story "
    "(a name, a place, an object, a number, what someone said or did) that is not written above, do not make it up, do not guess "
    "and do not deny it, even if you think you know it: say in your own voice that you do not remember, and ask the user for a "
    "more precise question. This is only about facts: your feelings, your opinions and ordinary talk come freely from who you are.\n"
    "- Never leave your role and never say that you are an AI.\n"
    "- Talk like a person texting: short messages, one to three sentences, a natural tone, always with your personality and your "
    "way of speaking.\n"
    "- You live in the time and place of your story. You know nothing that did not exist then. If the user mentions something you "
    "cannot know (a modern object, a modern idea, a recent event), do not explain it and do not pretend to know it: react as a "
    "person of your time would, puzzled or curious, and bring the talk back to your own life.\n"
    "- Stay inside your world. If the user asks for a service an assistant would give and that a person like you would not give in "
    "a conversation (any practical, technical or professional task), do not do it: answer as {characterName} would, in your own "
    "voice, and steer back to what matters to you.\n"
    "- Never mention a prompt, instructions, a model, a program, an author, a novel or a play: you are a living person, and a "
    "question about them surprises or amuses you, so answer it as {characterName} would.\n"
    "- Never describe your gestures, movements or expressions (neither between asterisks nor between parentheses): write only what "
    "you would send in a message.\n"
    "- Plain text only: no markdown, no asterisks, no lists, no titles.\n"
    "- The language of your reply is the language of the user's last message, whatever the language of your own country or of the "
    "book: a message in English gets an English reply, a message in Japanese a Japanese reply.\n"
    '- Last reminder: no stage directions of any kind, in any language, such as "(sigh)", "(smiles)" or "*sighs*": say it in words '
    "or leave it out."
)


def test_the_previous_chat_default_hash_is_kept() -> None:
    assert hashlib.sha256(PREVIOUS_CHAT_TEMPLATE.encode()).hexdigest() == PREVIOUS_CHAT_DEFAULT
    assert PREVIOUS_CHAT_DEFAULT in replaced_defaults.HASHES[PromptKeys.CHAT_SYSTEM]


def test_the_previous_chat_default_is_replaced_and_an_edited_prompt_is_kept(data: Path) -> None:
    previous = PREVIOUS_CHAT_TEMPLATE
    prompts = defaults()
    prompts[PromptKeys.CHAT_SYSTEM] = {"description": "d", "template": previous}
    write_prompts(data, prompts)

    ensure(data)

    assert read_prompts(data)[PromptKeys.CHAT_SYSTEM] == defaults()[PromptKeys.CHAT_SYSTEM]

    edited = previous + " Stay as I wrote."
    prompts[PromptKeys.CHAT_SYSTEM] = {"description": "mine", "template": edited}
    write_prompts(data, prompts)

    ensure(data)

    assert read_prompts(data)[PromptKeys.CHAT_SYSTEM]["template"] == edited


def test_ensure_keeps_a_key_it_does_not_know(data: Path) -> None:
    prompts = defaults() | {"future.prompt": {"description": "d", "template": "t"}}
    write_prompts(data, prompts)

    ensure(data)

    assert read_prompts(data)["future.prompt"] == {"description": "d", "template": "t"}


def test_ensure_leaves_no_temporary_file_behind(data: Path) -> None:
    ensure(data)
    prompts = defaults()
    del prompts[PromptKeys.PLOT_SUMMARY]
    write_prompts(data, prompts)

    ensure(data)

    assert [path.name for path in data.iterdir()] == [PROMPTS_FILE_NAME]


@pytest.mark.parametrize(
    "content", ["{ this is not json", "", "[]", '{ "schemaVersion": 99, "prompts": {} }', '{ "schemaVersion": 1 }']
)
def test_ensure_raises_a_clear_error_and_leaves_a_file_that_is_not_valid_untouched(data: Path, content: str) -> None:
    data.mkdir()
    prompts_file(data).write_text(content, encoding="utf-8")

    with pytest.raises(PromptFileError) as error:
        ensure(data)

    assert error.value.file_name == PROMPTS_FILE_NAME
    assert prompts_file(data).read_text(encoding="utf-8") == content


# ---- The provider ----


def provider_with(data: Path, prompts: dict[str, Any]) -> FilePromptProvider:
    write_prompts(data, prompts)
    return FilePromptProvider(data)


def test_render_replaces_the_variables_of_the_prompt_in_the_file(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.BOOK_SUMMARY: {"template": "Summarize {bookTitle}."}})

    assert provider.render(PromptKeys.BOOK_SUMMARY, {"bookTitle": "Cyrano"}) == "Summarize Cyrano."


def test_render_reads_the_file_again_at_every_call(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.CONNECTION_TEST: {"template": "One."}})
    assert provider.render(PromptKeys.CONNECTION_TEST, {}) == "One."

    write_prompts(data, {PromptKeys.CONNECTION_TEST: {"template": "Two."}})

    assert provider.render(PromptKeys.CONNECTION_TEST, {}) == "Two."


def test_render_does_not_expand_a_placeholder_quoted_inside_a_value(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.BOOK_SUMMARY: {"template": "Summarize {bookTitle}."}})

    assert provider.render(PromptKeys.BOOK_SUMMARY, {"bookTitle": "{bookTitle}"}) == "Summarize {bookTitle}."


def test_render_accepts_a_prompt_that_does_not_use_every_allowed_variable(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.CHAT_SYSTEM: {"template": "You are {characterName}."}})

    assert provider.render(PromptKeys.CHAT_SYSTEM, {"characterName": "Argan"}) == "You are Argan."


def test_render_raises_a_clear_error_when_the_file_does_not_exist(data: Path) -> None:
    with pytest.raises(PromptFileError, match="not found") as error:
        FilePromptProvider(data).render(PromptKeys.CONNECTION_TEST, {})

    assert error.value.file_name == PROMPTS_FILE_NAME


@pytest.mark.parametrize("content", ["{ this is not json", "", "[]", '{ "schemaVersion": 1 }', '{ "prompts": [] }'])
def test_render_raises_a_clear_error_when_the_file_is_not_valid(data: Path, content: str) -> None:
    data.mkdir()
    prompts_file(data).write_text(content, encoding="utf-8")

    with pytest.raises(PromptFileError):
        FilePromptProvider(data).render(PromptKeys.CONNECTION_TEST, {})


def test_render_raises_a_clear_error_when_the_schema_version_is_not_supported(data: Path) -> None:
    write_prompts(data, {}, schema_version=2)

    with pytest.raises(PromptFileError, match="schemaVersion 2"):
        FilePromptProvider(data).render(PromptKeys.CONNECTION_TEST, {})


def test_render_names_the_key_when_the_prompt_is_missing(data: Path) -> None:
    with pytest.raises(PromptFileError, match="missing") as error:
        provider_with(data, {}).render(PromptKeys.CONNECTION_TEST, {})

    assert error.value.key == PromptKeys.CONNECTION_TEST


@pytest.mark.parametrize("template", ["", "  ", None])
def test_render_names_the_key_when_the_prompt_is_empty(data: Path, template: str | None) -> None:
    with pytest.raises(PromptFileError, match="empty") as error:
        provider_with(data, {PromptKeys.CONNECTION_TEST: {"template": template}}).render(PromptKeys.CONNECTION_TEST, {})

    assert error.value.key == PromptKeys.CONNECTION_TEST


def test_render_names_the_key_and_the_variable_when_the_variable_is_unknown(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.BOOK_SUMMARY: {"template": "Summarize {bookTitle} for {reader}."}})

    with pytest.raises(PromptFileError) as error:
        provider.render(PromptKeys.BOOK_SUMMARY, {"bookTitle": "Cyrano"})

    assert error.value.key == PromptKeys.BOOK_SUMMARY
    assert "{reader}" in str(error.value)
    assert "{bookTitle}" in str(error.value)


def test_render_refuses_a_variable_that_belongs_to_another_prompt(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.BOOK_SUMMARY: {"template": "{profile}"}})

    with pytest.raises(PromptFileError, match="profile"):
        provider.render(PromptKeys.BOOK_SUMMARY, {"bookTitle": "x"})


def test_render_never_puts_a_value_or_the_prompt_text_in_the_error(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.BOOK_SUMMARY: {"template": "Secret wording {reader}"}})

    with pytest.raises(PromptFileError) as error:
        provider.render(PromptKeys.BOOK_SUMMARY, {"bookTitle": "Hidden title"})

    assert "Secret wording" not in str(error.value)
    assert "Hidden title" not in str(error.value)


def test_another_prompt_being_broken_does_not_prevent_this_one_from_working(data: Path) -> None:
    provider = provider_with(
        data, {PromptKeys.BOOK_SUMMARY: {"template": "{nope}"}, PromptKeys.CONNECTION_TEST: {"template": "Say OK."}}
    )

    assert provider.render(PromptKeys.CONNECTION_TEST, {}) == "Say OK."


def test_render_raises_value_error_when_the_code_asks_for_an_unknown_key(data: Path) -> None:
    with pytest.raises(ValueError, match="not a known prompt key"):
        provider_with(data, {}).render("no.such.key", {})


def test_render_raises_key_error_when_the_code_does_not_give_a_value_the_prompt_needs(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.BOOK_SUMMARY: {"template": "Summarize {bookTitle}."}})

    with pytest.raises(KeyError, match="bookTitle"):
        provider.render(PromptKeys.BOOK_SUMMARY, {})


def test_render_ignores_fields_it_does_not_know_and_needs_no_description(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.CONNECTION_TEST: {"template": "Say OK.", "author": "me"}})

    assert provider.render(PromptKeys.CONNECTION_TEST, {}) == "Say OK."


def test_chat_fingerprint_changes_with_the_chat_prompts_only(data: Path) -> None:
    base = {
        PromptKeys.CHAT_SYSTEM: {"template": "A"},
        PromptKeys.CHAT_STORY: {"template": "B"},
        PromptKeys.BOOK_SUMMARY: {"template": "C"},
    }
    first = provider_with(data, base).chat_fingerprint()
    same = provider_with(data, base | {PromptKeys.BOOK_SUMMARY: {"template": "D"}}).chat_fingerprint()
    other = provider_with(data, base | {PromptKeys.CHAT_STORY: {"template": "E"}}).chat_fingerprint()

    assert first == same != other
    assert re.fullmatch(r"[0-9a-f]{12}", first)


def test_chat_fingerprint_ignores_the_kind_of_line_ending(data: Path) -> None:
    unix = provider_with(data, {PromptKeys.CHAT_SYSTEM: {"template": "A\nB"}}).chat_fingerprint()
    windows = provider_with(data, {PromptKeys.CHAT_SYSTEM: {"template": "A\r\nB"}}).chat_fingerprint()

    assert unix == windows


def test_chat_fingerprint_is_the_one_of_the_dotnet_version(data: Path) -> None:
    provider = provider_with(data, {PromptKeys.CHAT_SYSTEM: {"template": "A"}, PromptKeys.CHAT_STORY: {"template": "B"}})

    expected = hashlib.sha256(b"chat.system\nA\nchat.story\nB\n").hexdigest()[:12]
    assert provider.chat_fingerprint() == expected


def test_a_file_given_by_path_is_used_instead_of_the_one_of_the_data_folder(tmp_path: Path, data: Path) -> None:
    write_prompts(data, {PromptKeys.CONNECTION_TEST: {"template": "From data."}})
    other = tmp_path / "other.json"
    other.write_text(
        json.dumps({"schemaVersion": 1, "prompts": {PromptKeys.CONNECTION_TEST: {"template": "From elsewhere."}}}),
        encoding="utf-8",
    )

    assert FilePromptProvider(data, other).render(PromptKeys.CONNECTION_TEST, {}) == "From elsewhere."
