from src.locale_profile import LocaleProfile, resolve_locale_profile


def build_dossier_executive_summary_prompt(
    dossier_text: str,
    profile: LocaleProfile,
    max_words: int = 350,
) -> str:
    """Build an LLM prompt that requests a dossier executive summary in the profile's language."""
    cleaned_text = dossier_text.strip() or "[No dossier text extracted]"

    return (
        f"You are an institutional compliance and proposal analyst reviewing a dossier "
        f"under country scope: {profile.country}.\n"
        f"Write the entire executive summary in {profile.output_language}.\n"
        f"Keep the summary concise (target up to {max_words} words) and structure it into:\n"
        f"1. Overview & Applicant/Entity Profile\n"
        f"2. Key Deliverables, Scope & Financial Figures\n"
        f"3. Compliance, Regulatory & Risk Observations\n"
        f"4. Recommended Next Step\n\n"
        f"Rules:\n"
        f"- Output strictly in {profile.output_language} (headings, bullets, and narrative).\n"
        f"- Preserve exact numbers, currencies, dates, and official registration or statutory IDs.\n"
        f"- Do not invent facts missing from the dossier; explicitly flag missing or unclear items.\n\n"
        f"Dossier Content:\n{cleaned_text}"
    )
