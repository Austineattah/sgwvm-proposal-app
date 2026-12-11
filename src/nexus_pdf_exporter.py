"""Generate tenant-scoped executive PDF briefings."""

import logging
import math
import re
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import streamlit as st

from database import get_connection, init_db


_SEVERITY_RULES = {
    "CRITICAL": ("BREACH", "TAMPER", "UNAUTHORIZED"),
    "HIGH": ("LOGIN_FAILED", "ACCESS_DENIED", "LOCKOUT", "REVOKED"),
    "MEDIUM": ("SESSION_EXPIRED", "DENIED", "FAILED"),
}


def _authorized_report_scope(tenant_slug: str | None) -> str | None:
    if tenant_slug is not None:
        if not isinstance(tenant_slug, str) or not tenant_slug.strip():
            raise ValueError("tenant_slug must be a non-empty string.")
        normalized_slug = tenant_slug.strip().lower()
    else:
        normalized_slug = None

    if st.session_state.get("dev_authenticated") is True:
        return normalized_slug

    if normalized_slug is None:
        raise PermissionError("Only a platform administrator can export global reports.")

    executive_slug = st.session_state.get("tenant_exec_auth_slug")
    if (
        st.session_state.get("tenant_exec_auth") is True
        and isinstance(executive_slug, str)
        and executive_slug.strip().lower() == normalized_slug
    ):
        return normalized_slug

    for key in st.session_state.keys():
        if not isinstance(key, str) or not key.endswith(":identity"):
            continue
        identity = st.session_state.get(key)
        if not isinstance(identity, Mapping):
            continue
        identity_slug = identity.get("tenant_slug")
        role = identity.get("role") or identity.get("user_role")
        if (
            isinstance(identity_slug, str)
            and identity_slug.strip().lower() == normalized_slug
            and role == "executive"
        ):
            return normalized_slug

    raise PermissionError(
        "PDF briefing export requires platform or matching-tenant "
        "executive authentication."
    )


def _audit_severity(action_type: object) -> str:
    normalized_action = str(action_type or "").strip().upper()
    for severity, indicators in _SEVERITY_RULES.items():
        if any(indicator in normalized_action for indicator in indicators):
            return severity
    return "INFO"


def _pdf_text(value: object, fallback: str = "") -> str:
    if value is None or type(value).__name__ in {"NAType", "NaTType"}:
        text = fallback
    elif isinstance(value, float) and math.isnan(value):
        text = fallback
    else:
        text = str(value)
        if text.strip().casefold() in {"nan", "none", "nat"}:
            text = fallback
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _wrap_pdf_text(pdf: Any, value: object, width: float, font_size: int = 9) -> list[str]:
    text = _pdf_text(value, "Unspecified")
    if not text:
        return [""]
    pdf.set_font("Helvetica", size=font_size)
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            if current and pdf.get_string_width(candidate) > width:
                lines.append(current)
                current = ""
            while pdf.get_string_width(word) > width:
                split_at = max(1, len(word) - 1)
                while split_at > 1 and pdf.get_string_width(word[:split_at]) > width:
                    split_at -= 1
                lines.append(word[:split_at])
                word = word[split_at:]
            current = word if not current else f"{current} {word}"
        if current:
            lines.append(current)
    return lines or [""]


def _table_widths(pdf: Any, frame: Any, columns: list[str]) -> list[float]:
    available = pdf.w - pdf.l_margin - pdf.r_margin
    weights = []
    for column in columns:
        values = frame[column].tolist() if column in frame else []
        longest = max(
            [len(_pdf_text(column))]
            + [len(_pdf_text(value, "Unspecified")) for value in values[:100]]
        )
        weights.append(min(max(longest, 8), 42))
    total = sum(weights) or len(columns)
    return [available * weight / total for weight in weights]


def _write_table(pdf: Any, frame: Any, columns: list[str]) -> None:
    if frame.empty:
        pdf.set_font("Helvetica", size=10)
        pdf.cell(0, 8, "No records for this period.", new_x="LMARGIN", new_y="NEXT")
        return

    widths = _table_widths(pdf, frame, columns)
    line_height = 5

    def write_header() -> None:
        pdf.set_font("Helvetica", "B", 9)
        header_lines = [
            _wrap_pdf_text(pdf, column, width - 2, 9)
            for column, width in zip(columns, widths)
        ]
        header_height = line_height * max(map(len, header_lines))
        pdf.set_font("Helvetica", "B", 9)
        for width, lines in zip(widths, header_lines):
            pdf.multi_cell(
                width,
                line_height,
                "\n".join(lines),
                border=1,
                align="L",
                new_x="RIGHT",
                new_y="TOP",
            )
        pdf.set_y(pdf.get_y() + header_height)

    write_header()
    for row in frame[columns].itertuples(index=False, name=None):
        row_lines = [
            _wrap_pdf_text(pdf, value, width - 2, 9)
            for value, width in zip(row, widths)
        ]
        row_height = line_height * max(map(len, row_lines))
        if pdf.get_y() + row_height > pdf.h - pdf.b_margin:
            pdf.add_page()
            write_header()
        start_y = pdf.get_y()
        pdf.set_x(pdf.l_margin)
        for width, lines in zip(widths, row_lines):
            pdf.set_xy(pdf.get_x(), start_y)
            pdf.multi_cell(
                width,
                line_height,
                "\n".join(lines),
                border=1,
                align="L",
                new_x="RIGHT",
                new_y="TOP",
            )
        pdf.set_y(start_y + row_height)


def _read_optional_frame(pd: Any, connection: Any, query: str, params: tuple[str, ...]) -> Any:
    from pandas.errors import DatabaseError

    if isinstance(connection, sqlite3.Connection):
        table_match = re.search(r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)", query, re.IGNORECASE)
        if table_match:
            table_exists = connection.execute(
                """
                SELECT 1 FROM sqlite_master
                WHERE type IN ('table', 'view') AND name = ?
                """,
                (table_match.group(1),),
            ).fetchone()
            if table_exists is None:
                logging.info(
                    "Optional PDF report source %s was unavailable.",
                    table_match.group(1),
                )
                return pd.DataFrame()

    try:
        return pd.read_sql_query(query, connection, params=params)
    except (DatabaseError, sqlite3.Error, ValueError):
        logging.info("Optional PDF report source was unavailable.", exc_info=True)
        return pd.DataFrame()


def _scoped_query(table: str, columns: str, order_by: str, scope: str | None) -> tuple[str, tuple[str, ...]]:
    clause = " WHERE tenant_slug = ?" if scope is not None else ""
    return (
        f"SELECT {columns} FROM {table}{clause} ORDER BY {order_by}",
        (scope,) if scope is not None else (),
    )


def _sqlite_table_columns(connection: Any, table: str) -> set[str] | None:
    if not isinstance(connection, sqlite3.Connection):
        return None
    table_exists = connection.execute(
        """
        SELECT 1 FROM sqlite_master
        WHERE type IN ('table', 'view') AND name = ?
        """,
        (table,),
    ).fetchone()
    if table_exists is None:
        return set()
    return {
        row[1]
        for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    }


def _write_section_heading(pdf: Any, title: str) -> None:
    if pdf.get_y() + 18 > pdf.h - pdf.b_margin:
        pdf.add_page()
    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 9, _pdf_text(title), new_x="LMARGIN", new_y="NEXT")


def generate_executive_pdf_briefing(tenant_slug: str | None = None) -> bytes:
    """
    Create an authorized executive briefing with audit severity and ticket metrics.

    Audit severities are classified from action_type because the tenant audit
    schema does not store a separate severity field.
    """
    import pandas as pd
    from fpdf import FPDF
    report_scope = _authorized_report_scope(tenant_slug)
    scope_clause = " WHERE tenant_slug = ?" if report_scope is not None else ""
    scope_params: tuple[str, ...] = (report_scope,) if report_scope is not None else ()

    init_db()
    with get_connection() as connection:
        audit = pd.read_sql_query(
            """
            SELECT action_type, actor_role, timestamp
            FROM tenant_audit_logs
            """
            + scope_clause
            + " ORDER BY timestamp DESC, log_id DESC LIMIT 1000",
            connection,
            params=scope_params,
        )
        tickets = _read_optional_frame(
            pd,
            connection,
            """
            SELECT status, is_auto_responded, created_at, responded_at
            FROM tenant_support_tickets
            """
            + scope_clause
            + " ORDER BY created_at DESC, ticket_id DESC LIMIT 1000",
            scope_params,
        )
        governance_query, governance_params = _scoped_query(
            "proposal_governance",
            "tracking_id, status, updated_at, updated_by",
            "updated_at DESC",
            report_scope,
        )
        governance = _read_optional_frame(
            pd,
            connection,
            governance_query + " LIMIT 1000",
            governance_params,
        )
        compliance_query, compliance_params = _scoped_query(
            "statutory_compliance_checks",
            "check_name, verification_status",
            "check_name, verification_status",
            report_scope,
        )
        compliance = _read_optional_frame(
            pd,
            connection,
            compliance_query + " LIMIT 5000",
            compliance_params,
        )
        appraisal_query, appraisal_params = _scoped_query(
            "departmental_appraisals",
            "signoff_status",
            "updated_at DESC",
            report_scope,
        )
        appraisals = _read_optional_frame(
            pd,
            connection,
            appraisal_query + " LIMIT 1000",
            appraisal_params,
        )
        coi_query, coi_params = _scoped_query(
            "tenant_committee_coi_signoffs",
            "declaration_status",
            "timestamp DESC",
            report_scope,
        )
        coi_signoffs = _read_optional_frame(
            pd,
            connection,
            coi_query + " LIMIT 5000",
            coi_params,
        )
        intake_frames = []
        intake_compliance_frames = []
        for table, source, identifier, status_expression in (
            ("physical_proposals", "Physical", "tracking_id", "'RECEIVED'"),
            ("unsolicited_proposals", "Unsolicited", "submission_id", "'RECEIVED'"),
            ("clearance_passes", "Solicited", "qr_pass_id", "clearance_status"),
        ):
            available_columns = _sqlite_table_columns(connection, table)
            if available_columns == set():
                continue
            column_fallbacks = {
                "cac_registration_number": ("cac_registration_number",),
                "tin_number": ("tin_number", "tax_identification_number"),
                "sector": ("sector",),
                "statutory_declaration_accepted": (
                    "statutory_declaration_accepted",
                ),
            }
            select_parts = [
                f"{identifier} AS tracking_id",
                f"{status_expression} AS status",
            ]
            for output_column, candidates in column_fallbacks.items():
                matched_column = next(
                    (
                        candidate
                        for candidate in candidates
                        if available_columns is None
                        or candidate in available_columns
                    ),
                    None,
                )
                select_parts.append(
                    f"{matched_column} AS {output_column}"
                    if matched_column
                    else f"NULL AS {output_column}"
                )
            intake_query, intake_params = _scoped_query(
                table,
                ", ".join(select_parts),
                identifier,
                report_scope,
            )
            intake_frame = _read_optional_frame(
                pd,
                connection,
                intake_query + " LIMIT 1000",
                intake_params,
            )
            if not intake_frame.empty:
                intake_frame["source"] = source
                intake_frames.append(intake_frame[["source", "status", "tracking_id"]])
                intake_compliance_frames.append(
                    intake_frame[
                        [
                            "source",
                            "tracking_id",
                            "cac_registration_number",
                            "tin_number",
                            "sector",
                            "statutory_declaration_accepted",
                        ]
                    ].copy()
                )
        tender_query, tender_params = _scoped_query(
            "tenant_tenders",
            "tender_id, publishing_status",
            "created_at DESC",
            report_scope,
        )
        tenders = _read_optional_frame(
            pd,
            connection,
            tender_query + " LIMIT 1000",
            tender_params,
        )

    audit = audit.reindex(
        columns=["action_type", "actor_role", "timestamp", "severity"]
    )
    audit["action_type"] = audit["action_type"].map(
        lambda value: _pdf_text(value, "Unspecified") or "Unspecified"
    )
    audit["actor_role"] = audit["actor_role"].map(
        lambda value: _pdf_text(value, "Unspecified") or "Unspecified"
    )
    audit["timestamp"] = audit["timestamp"].map(
        lambda value: _pdf_text(value, "Not recorded") or "Not recorded"
    )
    audit["severity"] = audit["action_type"].map(_audit_severity)
    if not audit.empty:
        severity_metrics = (
            audit.groupby("severity", as_index=False)
            .size()
            .rename(columns={"size": "event_count"})
            .sort_values("severity")
        )
    else:
        severity_metrics = pd.DataFrame(columns=["severity", "event_count"])

    if not tickets.empty:
        tickets["status"] = tickets["status"].fillna("Unspecified")
        ticket_metrics = (
            tickets.groupby("status", as_index=False)
            .size()
            .rename(columns={"size": "ticket_count"})
            .sort_values("status")
        )
    else:
        ticket_metrics = pd.DataFrame(columns=["status", "ticket_count"])

    if not governance.empty:
        for column in ("tracking_id", "status", "updated_by", "updated_at"):
            governance[column] = governance[column].map(
                lambda value: _pdf_text(value, "Not recorded") or "Not recorded"
            )
        governance_metrics = (
            governance.groupby("status", as_index=False)
            .size()
            .rename(columns={"size": "action_count"})
            .sort_values("status")
        )
    else:
        governance_metrics = pd.DataFrame(columns=["status", "action_count"])

    if not compliance.empty:
        for column in ("check_name", "verification_status"):
            compliance[column] = compliance[column].map(
                lambda value: _pdf_text(value, "Not recorded") or "Not recorded"
            )
        compliance_metrics = (
            compliance.groupby(
                ["check_name", "verification_status"],
                as_index=False,
            )
            .size()
            .rename(columns={"size": "record_count"})
            .sort_values(["check_name", "verification_status"])
        )
    else:
        compliance_metrics = pd.DataFrame(
            columns=["check_name", "verification_status", "record_count"]
        )

    if not appraisals.empty:
        appraisals["signoff_status"] = appraisals["signoff_status"].map(
            lambda value: _pdf_text(value, "Not recorded") or "Not recorded"
        )
        appraisal_metrics = (
            appraisals.groupby("signoff_status", as_index=False)
            .size()
            .rename(columns={"size": "appraisal_count"})
            .sort_values("signoff_status")
        )
    else:
        appraisal_metrics = pd.DataFrame(
            columns=["signoff_status", "appraisal_count"]
        )

    if not coi_signoffs.empty:
        coi_signoffs["declaration_status"] = coi_signoffs[
            "declaration_status"
        ].map(lambda value: _pdf_text(value, "Not recorded") or "Not recorded")
        coi_metrics = (
            coi_signoffs.groupby("declaration_status", as_index=False)
            .size()
            .rename(columns={"size": "signoff_count"})
            .sort_values("declaration_status")
        )
    else:
        coi_metrics = pd.DataFrame(columns=["declaration_status", "signoff_count"])

    intake = (
        pd.concat(intake_frames, ignore_index=True)
        if intake_frames
        else pd.DataFrame(columns=["source", "tracking_id"])
    )
    if not intake.empty:
        intake["source"] = intake["source"].fillna("Unspecified")
        intake["status"] = intake["status"].fillna("Not recorded")
        intake_metrics = (
            intake.groupby(["source", "status"], as_index=False)
            .size()
            .rename(columns={"size": "proposal_count"})
            .sort_values(["source", "status"])
        )
    else:
        intake_metrics = pd.DataFrame(columns=["source", "status", "proposal_count"])

    intake_compliance = (
        pd.concat(intake_compliance_frames, ignore_index=True)
        if intake_compliance_frames
        else pd.DataFrame(
            columns=[
                "source",
                "tracking_id",
                "cac_registration_number",
                "tin_number",
                "sector",
                "statutory_declaration_accepted",
            ]
        )
    )
    if not intake_compliance.empty:
        intake_compliance["sector"] = intake_compliance["sector"].map(
            lambda value: _pdf_text(value, "Unspecified").strip() or "Unspecified"
        )
        declaration_values = intake_compliance[
            "statutory_declaration_accepted"
        ].map(
            lambda value: _pdf_text(value).strip().casefold()
            in {"1", "true", "yes", "accepted"}
        )
        compliance_summary_rows = []
        for source, rows in intake_compliance.groupby("source", sort=True):
            declarations_recorded = int(declaration_values.loc[rows.index].sum())
            total_submissions = len(rows)
            compliance_summary_rows.extend(
                [
                    {
                        "category": "Submissions",
                        "source": source,
                        "value": "All",
                        "record_count": total_submissions,
                    },
                    {
                        "category": "CAC captured",
                        "source": source,
                        "value": "Captured",
                        "record_count": int(
                            rows["cac_registration_number"]
                            .map(lambda value: bool(_pdf_text(value).strip()))
                            .sum()
                        ),
                    },
                    {
                        "category": "TIN captured",
                        "source": source,
                        "value": "Captured",
                        "record_count": int(
                            rows["tin_number"]
                            .map(lambda value: bool(_pdf_text(value).strip()))
                            .sum()
                        ),
                    },
                    {
                        "category": "Statutory / NDPA declaration",
                        "source": source,
                        "value": "Recorded",
                        "record_count": declarations_recorded,
                    },
                    {
                        "category": "Statutory / NDPA declaration",
                        "source": source,
                        "value": "Pending / not captured",
                        "record_count": total_submissions - declarations_recorded,
                    },
                ]
            )
        for (source, sector_name), rows in intake_compliance.groupby(
            ["source", "sector"],
            sort=True,
        ):
            compliance_summary_rows.append(
                {
                    "category": "Sector",
                    "source": source,
                    "value": sector_name,
                    "record_count": len(rows),
                }
            )
        intake_compliance_metrics = pd.DataFrame(compliance_summary_rows)
    else:
        intake_compliance_metrics = pd.DataFrame(
            columns=["category", "source", "value", "record_count"]
        )

    if not tenders.empty:
        tenders["publishing_status"] = tenders["publishing_status"].fillna("Unspecified")
        tender_metrics = (
            tenders.groupby("publishing_status", as_index=False)
            .size()
            .rename(columns={"size": "tender_count"})
            .sort_values("publishing_status")
        )
    else:
        tender_metrics = pd.DataFrame(columns=["publishing_status", "tender_count"])

    pdf = FPDF()
    pdf.set_title("NexusVault Executive PDF Briefing")
    pdf.set_author("NexusVault Digital Technologies")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(
        0,
        12,
        _pdf_text("NexusVault Executive PDF Briefing"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_font("Helvetica", size=10)
    scope_label = report_scope or "Global platform"
    pdf.cell(
        0,
        7,
        _pdf_text(f"Tenant scope: {scope_label}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(
        0,
        7,
        _pdf_text(
            "Generated: "
            + datetime.now(timezone.utc).isoformat(timespec="seconds")
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )

    _write_section_heading(pdf, "Security Audit Severity Summary")
    _write_table(pdf, severity_metrics, ["severity", "event_count"])

    _write_section_heading(pdf, "Statutory & Regulatory Compliance")
    _write_table(
        pdf,
        compliance_metrics,
        ["check_name", "verification_status", "record_count"],
    )

    _write_section_heading(pdf, "Departmental Appraisal Sign-offs")
    _write_table(
        pdf,
        appraisal_metrics,
        ["signoff_status", "appraisal_count"],
    )

    _write_section_heading(pdf, "Committee COI Sign-offs")
    _write_table(
        pdf,
        coi_metrics,
        ["declaration_status", "signoff_count"],
    )

    _write_section_heading(pdf, "Support Ticket Status Summary")
    _write_table(pdf, ticket_metrics, ["status", "ticket_count"])

    for title, frame, columns in (
        (
            "Proposal Intake Summary",
            intake_metrics,
            ["source", "status", "proposal_count"],
        ),
        (
            "Proposal Governance Actions",
            governance_metrics,
            ["status", "action_count"],
        ),
        ("Tender Status Summary", tender_metrics, ["publishing_status", "tender_count"]),
    ):
        _write_section_heading(pdf, title)
        _write_table(pdf, frame, columns)

    _write_section_heading(pdf, "Intake Compliance & Sector Readiness")
    _write_table(
        pdf,
        intake_compliance_metrics,
        ["category", "source", "value", "record_count"],
    )

    _write_section_heading(pdf, "Recent Security Audit Actions")
    audit_detail = audit.head(50)[
        ["severity", "action_type", "actor_role", "timestamp"]
    ]
    _write_table(
        pdf,
        audit_detail,
        ["severity", "action_type", "actor_role", "timestamp"],
    )

    _write_section_heading(pdf, "Recent Governance Records")
    governance_detail = governance.head(50).reindex(
        columns=["tracking_id", "status", "updated_by", "updated_at"]
    )
    _write_table(
        pdf,
        governance_detail,
        ["tracking_id", "status", "updated_by", "updated_at"],
    )

    output = BytesIO()
    output.write(pdf.output())
    return output.getvalue()


def render_pdf_export_widget(tenant_slug: str | None = None) -> None:
    """Render a download widget for an authorized global or tenant report."""
    try:
        report_scope = _authorized_report_scope(tenant_slug)
    except (PermissionError, ValueError) as exc:
        st.error(str(exc))
        return

    st.markdown("### Executive PDF Briefing")
    st.markdown(
        "Compile audit severity and support ticket status metrics for the "
        "authorized report scope."
    )

    button_scope = report_scope or "global"
    if st.button(
        "Compile Executive PDF Briefing",
        type="primary",
        key=f"btn_export_pdf_{button_scope}",
    ):
        try:
            pdf_data = generate_executive_pdf_briefing(report_scope)
        except (
            ImportError,
            OSError,
            PermissionError,
            RuntimeError,
            sqlite3.Error,
            ValueError,
        ) as exc:
            logging.exception(
                "Could not generate an executive PDF briefing for scope %s.",
                button_scope,
            )
            st.error(f"Failed to generate PDF briefing: {exc}")
            return

        st.download_button(
            label="Download Executive PDF Briefing",
            data=pdf_data,
            file_name=f"NexusVault_Executive_Briefing_{button_scope}.pdf",
            mime="application/pdf",
            key=f"download_export_pdf_{button_scope}",
        )
        st.success("Executive PDF briefing compiled successfully.")
