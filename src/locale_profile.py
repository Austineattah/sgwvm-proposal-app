from dataclasses import dataclass


@dataclass(frozen=True)
class LocaleProfile:
    country: str
    output_language: str
    tesseract_lang: str
    easyocr_langs: tuple[str, ...]


LANG_OCR_CONFIG: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "en": ("English", "eng", ("en",)),
    "fr": ("French (Français)", "fra+eng", ("fr", "en")),
    "de": ("German (Deutsch)", "deu+eng", ("de", "en")),
}

COUNTRY_PROFILES: dict[str, LocaleProfile] = {
    "Germany": LocaleProfile(
        country="Germany",
        output_language="German (Deutsch)",
        tesseract_lang="deu+eng",
        easyocr_langs=("de", "en"),
    ),
    "France": LocaleProfile(
        country="France",
        output_language="French (Français)",
        tesseract_lang="fra+eng",
        easyocr_langs=("fr", "en"),
    ),
    "Côte d'Ivoire": LocaleProfile(
        country="Côte d'Ivoire",
        output_language="French (Français)",
        tesseract_lang="fra+eng",
        easyocr_langs=("fr", "en"),
    ),
    "Cameroon": LocaleProfile(
        country="Cameroon",
        output_language="French (Français)",
        tesseract_lang="fra+eng",
        easyocr_langs=("fr", "en"),
    ),
    "Nigeria": LocaleProfile(
        country="Nigeria",
        output_language="English",
        tesseract_lang="eng",
        easyocr_langs=("en",),
    ),
}


def resolve_locale_profile(
    country_scope: str | None,
    ui_lang: str = "en",
) -> LocaleProfile:
    if country_scope and country_scope in COUNTRY_PROFILES:
        return COUNTRY_PROFILES[country_scope]

    output_lang, tess_lang, easy_langs = LANG_OCR_CONFIG.get(
        ui_lang, LANG_OCR_CONFIG["en"]
    )
    return LocaleProfile(
        country=country_scope or "Global",
        output_language=output_lang,
        tesseract_lang=tess_lang,
        easyocr_langs=easy_langs,
    )
