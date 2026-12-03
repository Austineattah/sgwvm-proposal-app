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

REGULATORY_CONTEXT_MAP: dict[str, str] = {
    "NG": "Nigerian Sovereign (NDPA 2023 / NITDA / GAID)",
    "DE": "EU/German DSGVO & GWB + NDPA/GAID Cross-Border Transfer",
    "FR": "EU/French RGPD & CCP + NDPA/GAID Cross-Border Transfer",
    "GB": "UK GDPR / Data Protection Act & Procurement Act + NDPA/GAID Cross-Border",
    "US": "US Commercial / FAR & SOC2 + NDPA/GAID Cross-Border Transfer",
    "GH": "Ghana Data Protection Act & PPA + NDPA/GAID Cross-Border Transfer",
    "KE": "Kenya ODPC / PPADA + NDPA/GAID Cross-Border Transfer",
    "ZA": "South Africa POPIA & PFMA + NDPA/GAID Cross-Border Transfer",
    "CI": "Cote d'Ivoire ARTCI / UEMOA CMP + NDPA/GAID Cross-Border Transfer",
    "AE": "UAE PDPL + NDPA/GAID Cross-Border Transfer",
    "SN": "Senegal CDP / UEMOA CMP + NDPA/GAID Cross-Border Transfer",
    "CM": "Cameroon CEMAC / CPPA + NDPA/GAID Cross-Border Transfer",
    "RW": "Rwanda Data Protection Law 058/2021 & RPPA + NDPA/GAID Cross-Border",
    "EG": "Egypt Law No. 151/2020 (PDPL) + NDPA/GAID Cross-Border Transfer",
}

CODE_TO_LOCALE_PROFILE: dict[str, LocaleProfile] = {
    "DE": COUNTRY_PROFILES["Germany"],
    "FR": COUNTRY_PROFILES["France"],
    "CI": COUNTRY_PROFILES["C\u00f4te d'Ivoire"],
    "NG": COUNTRY_PROFILES["Nigeria"],
}

def get_regulatory_context(country_code: str | None) -> str:
    from src.international_staging import AU_AFRICA_FALLBACK_SPECS, AU_ALIASES
    raw = str(country_code or "NG").strip().upper()
    code = AU_ALIASES.get(raw, raw)
    if code in REGULATORY_CONTEXT_MAP:
        return REGULATORY_CONTEXT_MAP[code]
    if code in AU_AFRICA_FALLBACK_SPECS:
        name, _, _, _, _, _, _, _, bloc = AU_AFRICA_FALLBACK_SPECS[code]
        return f"{name} ({bloc} / AU Malabo) + NDPA/GAID Cross-Border Transfer"
    return "International / Cross-Border + NDPA/GAID Sovereign Notice"

