from __future__ import annotations

from typing import Any

NG_CORE_EXTRA_MINISTERIAL_OFFICES: tuple[tuple[str, str], ...] = (
    ("OHCSF", "Office of the Head of the Civil Service of the Federation (OHCSF)"),
    ("OSGF", "Office of the Secretary to the Government of the Federation (OSGF)"),
    ("OAuGF", "Office of the Auditor-General for the Federation (OAuGF)"),
    ("OAGF", "Office of the Accountant-General of the Federation (OAGF)"),
    ("STATE_HOUSE", "State House (The Presidency)"),
)

NG_CONSTITUTIONAL_COMMISSIONS: tuple[tuple[str, str], ...] = (
    ("INEC", "Independent National Electoral Commission (INEC)"),
    ("NPC", "National Population Commission (NPC)"),
    ("FCSC", "Federal Civil Service Commission (FCSC)"),
    ("RMAFC", "Revenue Mobilisation Allocation and Fiscal Commission (RMAFC)"),
)

CATEGORY_OPTIONS_BY_COUNTRY: dict[str, list[dict[str, Any]]] = {
    "NG": [
        {"code": "NG_MINISTRY", "label": "Federal Ministry (Line Ministry)", "tier": "memd_line"},
        {
            "code": "NG_EXTRA_MINISTERIAL_CORE",
            "label": "Extra-Ministerial Office / Department (Core 5)",
            "tier": "memd_extra_ministerial",
            "offices": NG_CORE_EXTRA_MINISTERIAL_OFFICES,
        },
        {
            "code": "NG_CONSTITUTIONAL_COMMISSION",
            "label": "Constitutional / Executive Commission (Extra-Ministerial)",
            "tier": "constitutional_body",
            "offices": NG_CONSTITUTIONAL_COMMISSIONS,
        },
        {"code": "NG_AGENCY_PARASTATAL", "label": "Federal Agency, Bureau, or Parastatal", "tier": "agency"},
        {"code": "NG_SUBNATIONAL_MDA", "label": "Subnational / State or Local MDA", "tier": "subnational"},
    ],
    "_FALLBACK": [
        {"code": "INTL_EXECUTIVE_OFFICE", "label": "Executive Office / Presidency / Cabinet Secretariat", "tier": "memd_extra_ministerial"},
        {"code": "INTL_AUDIT_TREASURY", "label": "Supreme Audit / Central Treasury Office", "tier": "memd_extra_ministerial"},
        {"code": "INTL_CONSTITUTIONAL_BODY", "label": "Independent / Constitutional Commission", "tier": "constitutional_body"},
        {"code": "INTL_MINISTRY", "label": "Line Ministry / Department", "tier": "memd_line"},
        {"code": "INTL_AGENCY", "label": "Statutory Agency / Public Body", "tier": "agency"},
    ],
}


def get_country_category_entries(country_code: str | None) -> list[dict[str, Any]]:
    code = str(country_code or "NG").strip().upper() or "NG"
    return CATEGORY_OPTIONS_BY_COUNTRY.get(code) or CATEGORY_OPTIONS_BY_COUNTRY["_FALLBACK"]


def get_entity_category_labels(country_code: str | None) -> list[str]:
    return [entry["label"] for entry in get_country_category_entries(country_code)]


def get_specific_office_options(country_code: str | None, selected_label: str) -> list[tuple[str, str]]:
    for entry in get_country_category_entries(country_code):
        if entry["label"] == selected_label:
            return list(entry.get("offices") or ())
    return []


def resolve_entity_category_metadata(
    country_code: str | None,
    selected_label: str,
    specific_office_code: str = "",
) -> dict[str, str]:
    norm_country = str(country_code or "NG").strip().upper() or "NG"
    entries = get_country_category_entries(norm_country)
    matched = next((e for e in entries if e["label"] == selected_label), None)
    offices = dict(matched.get("offices") or ()) if matched else {}
    office_code = specific_office_code if specific_office_code in offices else ""
    return {
        "country_code": norm_country,
        "entity_category_code": matched["code"] if matched else "CUSTOM_ENTITY",
        "entity_tier": matched["tier"] if matched else "custom",
        "specific_office_code": office_code,
        "specific_office_label": offices.get(office_code, ""),
    }
