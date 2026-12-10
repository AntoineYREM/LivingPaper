"""The providers and models in {data}/settings.json, with the keys encrypted by the SecretProtector. This file is never part of a
book export. An existing file that cannot be used is an explicit error, never replaced by empty settings: that would silently throw
away the user's providers and keys. The format is the one of the .NET version (schemaVersion 2).

A file of version 1 (until 0.7.0) is converted when it is read; the first save copies it to settings.v1.json before replacing it, so
an earlier version of the application can be used again. That copy is deleted as soon as it holds a key the user no longer has (a
provider deleted, a key replaced)."""

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from livingpaper.application.settings import SecretProtector, SettingsFileError, preset_at
from livingpaper.domain.limits import ProviderLimits, text_length
from livingpaper.domain.providers import (
    KeptModel,
    LlmSettings,
    ModelKind,
    ProviderAccount,
    ProviderDraft,
    has_control_character,
    validate_provider,
)
from livingpaper.persistence.atomic_file import delete_if_exists, read_bytes, write_atomically

FILE_NAME = "settings.json"
BACKUP_FILE_NAME = "settings.v1.json"
CURRENT_SCHEMA_VERSION = 2
FIRST_SCHEMA_VERSION = 1
# A hundred models with long names are some tens of kilobytes: anything this big is not our file.
MAX_FILE_BYTES = 1_048_576
# The ids the application makes (32 lower-case hexadecimal characters): they appear in forms and addresses.
ID_PATTERN = re.compile(r"[0-9a-f]{32}")


def _broken(problem: str) -> SettingsFileError:
    return SettingsFileError(FILE_NAME, problem)


class _WrongTypeError(Exception):
    pass


def _text(entry: dict[str, Any], name: str) -> str | None:
    value = entry.get(name)
    if value is not None and not isinstance(value, str):
        raise _WrongTypeError
    return value


def _number(entry: dict[str, Any], name: str, whole: bool) -> Any:
    value = entry.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)) or (whole and not isinstance(value, int)):
        raise _WrongTypeError
    return value


def _entries(file: dict[str, Any], name: str) -> list[dict[str, Any]]:
    value = file.get(name)
    if value is None:
        return []
    if not isinstance(value, list) or not all(entry is None or isinstance(entry, dict) for entry in value):
        raise _WrongTypeError
    return [entry or {} for entry in value]


class JsonSettingsRepository:
    def __init__(self, data_directory: Path, protector: SecretProtector) -> None:
        self.path = data_directory / FILE_NAME
        self.backup_path = data_directory / BACKUP_FILE_NAME
        self.protector = protector

    def load(self) -> LlmSettings:
        if not self.path.is_file():
            return LlmSettings()
        if self.path.stat().st_size > MAX_FILE_BYTES:
            raise _broken("the file is too large")
        file = _read_file(self.path)
        try:
            return self._from_first_version(file) if file["schemaVersion"] == FIRST_SCHEMA_VERSION else self._from_file(file)
        except _WrongTypeError:
            raise _broken("the file is not valid JSON (a value has the wrong type)") from None
        except ValueError as error:
            # "Two providers have the same id/name" or "too many models": never a value from the file.
            raise _broken(str(error)) from None

    def save(self, settings: LlmSettings) -> None:
        previous = self._read_previous()
        if previous is not None and previous.get("schemaVersion") == FIRST_SCHEMA_VERSION:
            write_atomically(self.backup_path, read_bytes(self.path))
        # A provider whose key could not be decrypted keeps the text it had in the file: writing it back as "no key" would destroy
        # it on the first unrelated change, and the user could not tell it apart from a provider with no key.
        kept = _stored_keys(previous)
        providers = []
        for account in settings.accounts:
            if account.id in settings.unreadable_account_ids:
                protected = kept.get(account.id)
            else:
                protected = self.protector.protect(account.api_key) if account.api_key else None
            entry = {"id": account.id, "name": account.name, "baseUrl": account.base_url, "protectedApiKey": protected}
            providers.append({name: value for name, value in entry.items() if value is not None})
        file = {
            "schemaVersion": CURRENT_SCHEMA_VERSION,
            "providers": providers,
            "models": [_to_entry(model) for model in settings.models],
            "analysisModelId": settings.analysis_model_id,
            "chatModelId": settings.chat_model_id,
            "embeddingModelId": settings.embedding_model_id,
        }
        document = {name: value for name, value in file.items() if value is not None}
        write_atomically(self.path, json.dumps(document, ensure_ascii=False, indent=2, default=_write_decimal).encode("utf-8"))
        self._drop_outdated_backup(settings, providers)

    def _from_file(self, file: dict[str, Any]) -> LlmSettings:
        unreadable: list[str] = []
        accounts = []
        for index, entry in enumerate(_entries(file, "providers")):
            position = f"provider {index + 1}"
            account_id = _check_id(_text(entry, "id"), position)
            name, base_url = _text(entry, "name"), _text(entry, "baseUrl")
            _check(ProviderDraft(name, base_url, "", None), position, include_model=False)
            key = self._unprotect(account_id, _text(entry, "protectedApiKey"), unreadable)
            accounts.append(ProviderAccount(account_id, (name or "").strip(), (base_url or "").strip(), key))
        models = [_to_model(entry, f"model {index + 1}") for index, entry in enumerate(_entries(file, "models"))]
        return LlmSettings.restore(
            accounts,
            models,
            _text(file, "analysisModelId"),
            _text(file, "chatModelId"),
            _text(file, "embeddingModelId"),
            unreadable,
        )

    def _from_first_version(self, file: dict[str, Any]) -> LlmSettings:
        """Models that share an address and a key come under one provider. Its id is that of the first of them, so reading the file
        again gives the same ids; each model keeps its own, so the choices stay."""
        entries = _entries(file, "providers")
        unreadable: list[str] = []
        old = []
        for index, entry in enumerate(entries):
            position = f"model {index + 1}"
            model_id = _check_id(_text(entry, "id"), position)
            name, base_url, model = _text(entry, "name"), _text(entry, "baseUrl"), _text(entry, "model")
            _check(ProviderDraft(name, base_url, "", model), position, include_model=True)
            protected = _text(entry, "protectedApiKey")
            key = self._unprotect(model_id, protected, unreadable)
            old.append((model_id, (name or "").strip(), (base_url or "").strip(), key, (model or "").strip(), protected))
        # The rules of that version: unique ids and names, and no more models than it allowed.
        if len(old) > ProviderLimits.MAX_PROVIDERS:
            raise _broken(f"there are more than {ProviderLimits.MAX_PROVIDERS} language models")
        LlmSettings.restore([ProviderAccount(i, n, u, "") for i, n, u, *_ in old], [], None, None, None)

        analysis, chat, embedding = (_text(file, f"{use}ProviderId") for use in ("analysis", "chat", "embedding"))
        groups: dict[tuple[str, str], list[tuple[str, str, str, str, str, str | None]]] = {}
        for item in old:
            model_id, _, base_url, key, _, protected = item
            secret = f"unreadable {protected}" if model_id in unreadable else f"key {key}"
            groups.setdefault((base_url.rstrip("/").upper(), secret), []).append(item)

        accounts: list[ProviderAccount] = []
        kept: list[KeptModel] = []
        unreadable_accounts: list[str] = []
        for group in groups.values():
            first_id, first_name, first_url, first_key, _, _ = group[0]
            preset = preset_at(first_url)
            accounts.append(
                ProviderAccount(
                    first_id,
                    _free(preset.name if preset else first_name, accounts),
                    preset.base_url if preset else first_url,
                    first_key,
                )
            )
            if first_id in unreadable:
                unreadable_accounts.append(first_id)
            for model_id, _, _, _, model_name, _ in group:
                only_vectorizes = model_id == embedding and model_id not in (analysis, chat)
                kind = ModelKind.EMBEDDING if only_vectorizes else ModelKind.UNKNOWN
                kept.append(KeptModel(model_id, first_id, model_name, kind=kind))

        # In the order of the file. The same model twice under one provider (two names for it) is kept once, the chosen one first,
        # and the choices follow it.
        order = [item[0] for item in old]
        replaced: dict[str, str] = {}
        unique: list[KeptModel] = []
        for candidate in sorted(kept, key=lambda kept_model: order.index(kept_model.id)):
            same = next((o for o in unique if o.account_id == candidate.account_id and o.model == candidate.model), None)
            if same is not None:
                replaced[candidate.id] = same.id
            else:
                unique.append(candidate)

        def followed(model_id: str | None) -> str | None:
            return replaced.get(model_id, model_id) if model_id else model_id

        return LlmSettings.restore(accounts, unique, followed(analysis), followed(chat), followed(embedding), unreadable_accounts)

    def _unprotect(self, entry_id: str, protected: str | None, unreadable: list[str]) -> str:
        if not protected:
            return ""
        key = self.protector.unprotect(protected)
        if key is None:
            unreadable.append(entry_id)
            return ""
        return key

    def _read_previous(self) -> dict[str, Any] | None:
        """The file as it is now. None when there is none or it cannot be read."""
        try:
            return _read_file(self.path)
        except (SettingsFileError, OSError):
            return None

    def _drop_outdated_backup(self, settings: LlmSettings, written: list[dict[str, Any]]) -> None:
        """The copy of the old file must not keep a key the user deleted or replaced."""
        if not self.backup_path.is_file():
            return
        try:
            copy = _read_file(self.backup_path)
        except SettingsFileError:
            return  # Not a file this application wrote or can read: left alone.
        keys = {account.api_key for account in settings.accounts}
        texts = {entry.get("protectedApiKey") for entry in written}
        for stored in _stored_keys(copy).values():
            key = self.protector.unprotect(stored)
            if (key not in keys) if key is not None else (stored not in texts):
                delete_if_exists(self.backup_path)
                return


def _read_file(path: Path) -> dict[str, Any]:
    try:
        file = json.loads(read_bytes(path), parse_float=Decimal)
    except json.JSONDecodeError as error:
        # Where it broke, never what the file contains: it holds encrypted keys.
        raise _broken(f"the file is not valid JSON (line {error.lineno}, column {error.colno})") from None
    except UnicodeDecodeError:
        raise _broken("the file is not valid JSON (it is not UTF-8 text)") from None
    if file is None:
        raise _broken("the file is empty")
    if not isinstance(file, dict):
        raise _broken("the file is not valid JSON (it is not an object)")
    version = file.get("schemaVersion", 0)
    if isinstance(version, bool) or not isinstance(version, int) or not FIRST_SCHEMA_VERSION <= version <= CURRENT_SCHEMA_VERSION:
        raise _broken(f"unsupported schemaVersion {version} (expected {CURRENT_SCHEMA_VERSION})")
    file["schemaVersion"] = version
    return file


def _stored_keys(file: dict[str, Any] | None) -> dict[str, str]:
    """The encrypted keys of a file, by provider id. In a file of version 1, the id of a provider is that of its first model."""
    keys: dict[str, str] = {}
    providers = (file or {}).get("providers")
    for entry in providers if isinstance(providers, list) else []:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("id"), str)
            and isinstance(entry.get("protectedApiKey"), str)
            and entry["protectedApiKey"]
        ):
            keys.setdefault(entry["id"], entry["protectedApiKey"])
    return keys


def _check_id(value: str | None, position: str) -> str:
    if value is None or not ID_PATTERN.fullmatch(value):
        raise _broken(f"{position}: the id is missing or is not valid")
    return value


def _check(draft: ProviderDraft, position: str, include_model: bool) -> None:
    """The same rules as when it was added. The errors name the field and the code, never what is in the file."""
    errors = validate_provider(draft, [], include_model)
    if errors:
        raise _broken(f"{position}: {', '.join(f'{error.field} ({error.code})' for error in errors)}")


def _is_short_text(text: str) -> bool:
    return text_length(text) <= ProviderLimits.MODEL and not has_control_character(text)


def _to_model(entry: dict[str, Any], position: str) -> KeptModel:
    model_id = _check_id(_text(entry, "id"), position)
    model = (_text(entry, "model") or "").strip()
    if not model or not _is_short_text(model):
        raise _broken(f"{position}: model is missing or is not valid")
    label = _text(entry, "label")
    if label is not None and not _is_short_text(label):
        raise _broken(f"{position}: label is not valid")
    kinds = {None: ModelKind.UNKNOWN, "chat": ModelKind.CHAT, "embedding": ModelKind.EMBEDDING}
    kind_text = _text(entry, "kind")
    if kind_text not in kinds:
        raise _broken(f"{position}: kind is not valid")
    context = _number(entry, "context", whole=True)
    input_price = _number(entry, "inputPrice", whole=False)
    output_price = _number(entry, "outputPrice", whole=False)
    if any(value is not None and value < 0 for value in (context, input_price, output_price)):
        raise _broken(f"{position}: context or price is not valid")
    return KeptModel(
        model_id,
        _text(entry, "providerId") or "",
        model,
        label=label,
        kind=kinds[kind_text],
        context=context,
        input_price=None if input_price is None else Decimal(input_price),
        output_price=None if output_price is None else Decimal(output_price),
    )


def _to_entry(model: KeptModel) -> dict[str, Any]:
    kind = {ModelKind.CHAT: "chat", ModelKind.EMBEDDING: "embedding"}.get(model.kind)
    entry = {
        "id": model.id,
        "providerId": model.account_id,
        "model": model.model,
        "label": model.label,
        "kind": kind,
        "context": model.context,
        "inputPrice": model.input_price,
        "outputPrice": model.output_price,
    }
    return {name: value for name, value in entry.items() if value is not None}


def _write_decimal(value: object) -> object:
    """A price is written as the number it is ("0.15", "2"), never as text."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError


def _free(name: str, accounts: list[ProviderAccount]) -> str:
    candidate = name
    number = 2
    while any(account.name.upper() == candidate.upper() for account in accounts):
        suffix = f" {number}"
        candidate = name[: ProviderLimits.NAME - len(suffix)] + suffix
        number += 1
    return candidate
