"""Chooses a language model among those of the Settings page (the same list, data/settings.json), and adds one from the terminal
(ProviderChooser, ProviderAdder and ConsoleTerminal in .NET). It only reads the list: what the site chose for its own chat and
analysis is never changed. Nothing typed in the key field is ever printed."""

import getpass
import sys
from typing import Protocol

from livingpaper.application.settings import SettingsRepository
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.errors import FieldError
from livingpaper.domain.providers import LlmProvider, ProviderDraft
from livingpaper.evals.files import EvalError, is_blank

_MODELS_SHOWN = 40


class Terminal(Protocol):
    """The keyboard and the screen, behind a protocol so the menus can be tested."""

    @property
    def is_interactive(self) -> bool:
        """False when the input is redirected (a script, a CI job): nobody can answer a question."""
        ...

    def write_line(self, text: str = "") -> None: ...

    def read_line(self, prompt: str) -> str | None:
        """None when the input ends."""
        ...

    def read_secret(self, prompt: str) -> str | None:
        """Like read_line, but what is typed is not shown (an API key)."""
        ...


class ConsoleTerminal:
    @property
    def is_interactive(self) -> bool:
        return sys.stdin.isatty()

    def write_line(self, text: str = "") -> None:
        print(text, flush=True)

    def read_line(self, prompt: str) -> str | None:
        try:
            return input(prompt)
        except EOFError:
            return None

    def read_secret(self, prompt: str) -> str | None:
        try:
            return getpass.getpass(prompt)
        except EOFError:
            return None


def _compact(text: str) -> str:
    return text.replace(" ", "").upper()


class ProviderAdder:
    """Name, address and key, then one of the models the provider offers, or a typed name when it has no list. The model is tried
    with a real call, then saved with its provider in the list of the site."""

    def __init__(self, terminal: Terminal, settings: SettingsService) -> None:
        self.terminal = terminal
        self.settings = settings

    async def add(self) -> bool:
        """True when a model was saved. A refusal is explained and the caller shows its menu again."""
        name = self.terminal.read_line("Name (for example OpenAI): ")
        base_url = self.terminal.read_line("Base URL (for example https://api.openai.com/v1): ")
        key = self.terminal.read_secret("API key (empty for a local server, not shown): ")
        if name is None or base_url is None or key is None:
            return False
        connected = await self.settings.connect(ProviderDraft(name, base_url, key))
        if connected.provider is None:
            self._explain(connected.errors, connected.failure, connected.http_status)
            return False
        account_id = connected.provider.id
        listed = await self.settings.get_models(account_id)
        names = sorted((model.id for model in listed.models), key=str.lower) if listed is not None else []
        model = self._ask_model(names)
        if model is None:
            return False
        kept = await (self.settings.keep(account_id, model) if model in names else self.settings.keep_typed(account_id, model))
        if kept is not None and kept.kept is not None:
            self.terminal.write_line(f"Added {kept.kept.name}. It is now in the list of the Settings page too.")
            return True
        if kept is not None:
            connection = kept.connection
            self._explain(kept.errors, connection.failure if connection else None, connection.http_status if connection else None)
        return False

    def _ask_model(self, models: list[str]) -> str | None:
        if not models:
            return self.terminal.read_line("This provider has no list of models. Model name: ")
        self.terminal.write_line("Models offered:")
        shown = min(_MODELS_SHOWN, len(models))
        for index in range(shown):
            self.terminal.write_line(f"  {index + 1}) {models[index]}")
        if len(models) > _MODELS_SHOWN:
            self.terminal.write_line(f"  ... and {len(models) - _MODELS_SHOWN} more: type the exact name.")
        answer = self.terminal.read_line("Model (number or name): ")
        if answer is None:
            return None
        answer = answer.strip()
        if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= shown:
            return models[int(answer) - 1]
        return answer

    def _explain(self, errors: list[FieldError], failure: object | None, http_status: int | None) -> None:
        """The codes only, never what was typed: a field error or a failure is a stable key, not the text of the user."""
        for error in errors:
            self.terminal.write_line(f"Not accepted: {error.field or 'the list'} ({error.code}).")
        if failure is not None:
            status = f" (HTTP {http_status})" if http_status is not None else ""
            self.terminal.write_line(f"The provider could not be used: {failure}{status}.")


class ProviderChooser:
    """With a name (--chat, --judge or the EVAL_* variables) it asks nothing; without one it shows the list and lets the user pick a
    model or add one."""

    def __init__(self, terminal: Terminal, repository: SettingsRepository, adder: ProviderAdder) -> None:
        self.terminal = terminal
        self.repository = repository
        self.adder = adder

    async def choose(self, role: str, requested_name: str | None) -> LlmProvider:
        """role: "chat", "judge" or "embedding", as the option and the variable (EVAL_CHAT_PROVIDER) are named."""
        if not is_blank(requested_name):
            return self._find_by_name(requested_name or "")
        if not self.terminal.is_interactive:
            raise EvalError(
                f"There is no terminal to ask which language model to use for the {role}: give --{role} <name> or set "
                f"EVAL_{role.upper()}_PROVIDER (a name from the Settings page)."
            )
        while True:
            settings = self.repository.load()
            providers = settings.providers
            unreadable = set(settings.unreadable_key_model_ids)
            self.terminal.write_line()
            self.terminal.write_line(f"Language model for the {role}:")
            for index, provider in enumerate(providers):
                note = " - key unreadable, add it again" if provider.id in unreadable else ""
                self.terminal.write_line(f"  {index + 1}) {provider.name} ({provider.model}){note}")
            self.terminal.write_line(f"  {len(providers) + 1}) Add a language model")
            if not providers:
                # The usual cause: the tool reads another data folder than the site. DATA_DIRECTORY points it at the right one.
                self.terminal.write_line(
                    "  (No language model is saved in the data folder above. If your site keeps its models elsewhere, set "
                    "DATA_DIRECTORY to its data folder.)"
                )
            answer = self.terminal.read_line("Your choice: ")
            if answer is None:
                raise EvalError("No answer was given: the choice of the language model was cancelled.")
            text = answer.strip()
            number = int(text) if text.isascii() and text.isdigit() else 0
            if not 1 <= number <= len(providers) + 1:
                self.terminal.write_line(f"Type a number from 1 to {len(providers) + 1}.")
            elif number == len(providers) + 1:
                await self.adder.add()
            elif providers[number - 1].id in unreadable:
                self.terminal.write_line("The key of this model cannot be read: choose another one, or add it again.")
            else:
                return providers[number - 1]

    def _find_by_name(self, name: str) -> LlmProvider:
        """By the name of the model, by "provider: model", or by the name of a provider that has one model only."""
        settings = self.repository.load()
        providers = settings.providers
        asked = _compact(name)
        found = [
            candidate
            for candidate in providers
            if _compact(candidate.model) == asked or _compact(f"{candidate.name}:{candidate.model}") == asked
        ]
        if len(found) != 1:
            found = [candidate for candidate in providers if _compact(candidate.name) == asked]
        if len(found) != 1:
            names = ", ".join(_full_name(candidate, providers) for candidate in providers) if providers else "none saved yet"
            raise EvalError(f"No language model, or more than one, has that name. Available: {names}.")
        provider = found[0]
        if provider.id in settings.unreadable_key_model_ids:
            raise EvalError(
                f"The key of {provider.name} cannot be read (the encryption keys of the application changed). Replace the key on the "
                "Settings page."
            )
        return provider


def _full_name(provider: LlmProvider, providers: list[LlmProvider]) -> str:
    """The name that designates this model alone: that of its provider, or "provider: model" when the provider has several."""
    same = sum(1 for other in providers if other.name == provider.name)
    return f"{provider.name}: {provider.model}" if same > 1 else provider.name
