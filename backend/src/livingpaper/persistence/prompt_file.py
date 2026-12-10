"""data/prompts.json: every prompt sent to the AI, which users can read and edit by hand. Everything read from it is checked, and
every problem is reported with the file name and the key, never with the text of a prompt."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from livingpaper.application.prompts import PromptFileError, PromptKeys, variables_of
from livingpaper.domain.template import Template
from livingpaper.persistence.atomic_file import read_bytes, write_atomically
from livingpaper.persistence.replaced_defaults import normalize_line_endings, was_shipped

PROMPTS_FILE_NAME = "prompts.json"
SCHEMA_VERSION = 1


def read_prompt_file(path: Path, file_name: str = PROMPTS_FILE_NAME) -> dict[str, Any]:
    """The prompts of the file, keyed by prompt key ("chat.system"). Keys this version does not know are kept."""
    if not path.is_file():
        raise PromptFileError(file_name, None, "the file was not found (it is created when the application starts)")
    try:
        document = json.loads(read_bytes(path))
    except json.JSONDecodeError as error:
        # Where it broke, never what the file contains.
        raise PromptFileError(
            file_name, None, f"the file is not valid JSON (line {error.lineno}, column {error.colno})"
        ) from None
    except UnicodeDecodeError:
        raise PromptFileError(file_name, None, "the file is not valid JSON (it is not UTF-8 text)") from None
    if not isinstance(document, dict) or not isinstance(document.get("prompts"), dict):
        raise PromptFileError(file_name, None, 'the file must contain a "prompts" object')
    if document.get("schemaVersion") != SCHEMA_VERSION:
        raise PromptFileError(
            file_name, None, f"unsupported schemaVersion {document.get('schemaVersion')} (expected {SCHEMA_VERSION})"
        )
    prompts: dict[str, Any] = document["prompts"]
    return prompts


def _write_prompt_file(path: Path, prompts: Mapping[str, Any]) -> None:
    """Indented, with apostrophes, < and > written as they are ("don't", not "don\\u0027t")."""
    document = {"schemaVersion": SCHEMA_VERSION, "prompts": {key: _entry(value) for key, value in prompts.items()}}
    write_atomically(path, json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8"))


def _entry(value: object) -> dict[str, str] | None:
    """An entry holds a description and a template; another field is not kept, and a missing one is not written (as .NET)."""
    if not isinstance(value, dict):
        return None
    return {name: value[name] for name in ("description", "template") if isinstance(value.get(name), str)}


def ensure_prompt_file(data_directory: Path, defaults_path: Path) -> None:
    """Called at start. Copies every default prompt to data/prompts.json the first time, and after an update adds the prompts the
    file does not have yet. A prompt still exactly an earlier default was never edited: it is replaced by the new default. A prompt
    the user edited is never changed. To go back to the defaults, the user deletes the file.

    Raises PromptFileError when the existing file cannot be read: it is left untouched, so the user can fix it."""
    data_directory.mkdir(parents=True, exist_ok=True)
    path = data_directory / PROMPTS_FILE_NAME
    defaults = read_prompt_file(defaults_path, defaults_path.name)
    if not path.exists():
        _write_prompt_file(path, defaults)
        return

    existing = read_prompt_file(path)
    changed = False
    for key, entry in defaults.items():
        current = existing.get(key)
        template = current.get("template") if isinstance(current, dict) else None
        if key not in existing or (
            isinstance(template, str) and template != entry.get("template") and was_shipped(key, template)
        ):
            existing[key] = entry
            changed = True
    if changed:
        _write_prompt_file(path, existing)


class FilePromptProvider:
    """Reads the prompts from {data}/prompts.json at every call, so an edit is used without restarting. Only the asked prompt is
    checked: a mistake in the analysis prompts does not stop the chat. A file other than the one of the data folder can be given
    (the evaluation tool tries another set of prompts without touching yours)."""

    def __init__(self, data_directory: Path, file_path: Path | None = None) -> None:
        self.path = file_path or data_directory / PROMPTS_FILE_NAME

    def render(self, key: str, variables: Mapping[str, str]) -> str:
        allowed = variables_of(key)
        prompts = read_prompt_file(self.path)
        entry = prompts.get(key)
        if not isinstance(entry, dict):
            raise PromptFileError(PROMPTS_FILE_NAME, key, "the prompt is missing from the file")
        text = entry.get("template")
        if not isinstance(text, str) or not text.strip():
            raise PromptFileError(PROMPTS_FILE_NAME, key, "the prompt is empty")
        template = Template.parse(text)
        unknown = template.find_unknown_variables(allowed)
        if unknown:
            usable = ", ".join(f"{{{name}}}" for name in allowed) or "none"
            names = ", ".join(f"{{{name}}}" for name in unknown)
            raise PromptFileError(PROMPTS_FILE_NAME, key, f"unknown variable {names}; this prompt may use: {usable}")
        return template.render(variables)

    def chat_fingerprint(self) -> str:
        """A short signature of the prompts that make the character speak: two runs with the same signature were made with the same
        prompts. Line endings do not count. Twelve hex digits are plenty to tell versions apart."""
        prompts = read_prompt_file(self.path)
        text = ""
        for key in (PromptKeys.CHAT_SYSTEM, PromptKeys.CHAT_STORY):
            entry = prompts.get(key)
            template = entry.get("template") if isinstance(entry, dict) else None
            text += f"{key}\n{normalize_line_endings(template or '')}\n"
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
