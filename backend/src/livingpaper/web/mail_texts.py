"""The texts of the e-mails, from the translation files, in the language of the recipient."""

from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.localizer import Localizer


class CatalogMailTexts:
    def __init__(self, catalog: TranslationCatalog) -> None:
        self._catalog = catalog

    def text(self, language: str, key: str) -> str:
        return Localizer(self._catalog, language)(key)
