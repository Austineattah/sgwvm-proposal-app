"""Interactive 6-slide Executive Presentation Deck for NexusVault Developer Console."""

from __future__ import annotations

import textwrap
import streamlit as st

VISION_STATEMENT = (
    "This positioning reinforces that we have built a true indigenous digital sovereignty, "
    "saving the Federal Government billions in foreign software licensing while delivering a "
    "world-class system."
)

PRIMARY_GOAL = (
    "Our primary goal is to present NexusVault Digital Technology not just as a software "
    "platform, but as Nigeria\x27s premier indigenous sovereign digital infrastructure designed "
    "to modernize public sector proposal intake, identity verification, and fiscal reconciliation."
)

EXECUTIVE_DECK_SLIDES: list[dict[str, object]] = [
    {
        "slide_number": 1,
        "badge": "Sovereign Vision",
        "module_tag": "CNA ? OSGF ? NITDA",
        "header_bar": "nexusvault://sovereign-deck/slide-01-vision",
        "status_badge": "INDIGENOUS SOVEREIGN INFRASTRUCTURE",
        "title": "Slide 1: Title & Vision Statement",
        "headline": "NexusVault\u2122 \u2014 Indigenous Super-Intelligence & Agentic AI Sovereign Digital Portal",
        "subheadline": (
            "Transforming Public Sector Intake, Multi-Tenant Governance, and "
            "Cross-Agency Fiscal Reconciliation"
        ),
        "presenter": "NexusVault Digital Technology (Presented to CNA, OSGF, & NITDA)",
        "bullets": [
            f"<b>Vision:</b> {VISION_STATEMENT}",
            f"<b>Primary Goal:</b> {PRIMARY_GOAL}",
            "<b>Audience & Anchor:</b> Presented to CNA, OSGF, & NITDA as domestic sovereign digital infrastructure.",
        ],
        "speaker_notes": (
            "Open by framing NexusVault\u2122 not as an off-the-shelf foreign license, "
            "but as sovereign Nigerian digital infrastructure for public intake, "
            "identity verification, and fiscal reconciliation across CNA, OSGF, and NITDA."
        ),
    },
    {
        "slide_number": 2,
        "badge": "Institutional Bottleneck",
        "module_tag": "Intake ? Silos ? Fiscal Gaps",
        "header_bar": "nexusvault://sovereign-deck/slide-02-core-problem",
        "status_badge": "DIAGNOSTIC BASELINE",
        "title": "Slide 2: The Core Problem (The Institutional Bottleneck)",
        "headline": "Fragmented Filings, Siloed Records, and Opaque Pre-Bidding Reconciliation",
        "subheadline": "Structural friction across MDAs slows oversight and increases leakage risk.",
        "presenter": "NexusVault Digital Technology (Presented to CNA, OSGF, & NITDA)",
        "bullets": [
            "<b>Manual Intake Inefficiencies:</b> Fragmented physical paper filings, delayed committee/departmental routing, and high administrative overhead.",
            "<b>Data Silos & Fraud Risks:</b> Disjointed databases across MDAs that allow duplicate submissions, untracked proposals, and identity spoofing.",
            "<b>Fiscal Reconciliation Gaps:</b> Opaque pre-bidding revenue tracking and manual reconciliation delays across public and private channels.",
        ],
        "speaker_notes": (
            "Highlight how manual routing, disconnected MDA registries, and delayed "
            "reconciliation create audit blind spots and administrative drag."
        ),
    },
    {
        "slide_number": 3,
        "badge": "Platform Architecture",
        "module_tag": "Agentic AI ? Deduplication ? Multi-Tenant",
        "header_bar": "nexusvault://sovereign-deck/slide-03-solution",
        "status_badge": "AGENTIC AI & SOVEREIGN DB",
        "title": "Slide 3: The NexusVault\u2122 Solution & Bottlenecks Solved",
        "headline": "Minutes-Scale Agentic Processing, Cryptographic Uniqueness, and Tenant Isolation",
        "subheadline": "Purpose-built controls that resolve intake speed, duplication, and data separation.",
        "presenter": "NexusVault Digital Technology (Presented to CNA, OSGF, & NITDA)",
        "bullets": [
            "<b>Automated Processing in Minutes:</b> Shift from weeks of manual processing to instant agentic AI intake, parsing, and classification.",
            "<b>Deduplication Engine:</b> Intelligent identity-tethering and cryptographic timestamping to ensure 100% submission uniqueness.",
            "<b>Sovereign Multi-Tenant Isolation:</b> Centralized executive oversight paired with strict data isolation across state governments, federal ministries, and corporate entities (<code>nexus_sovereign.db</code>).",
        ],
        "speaker_notes": (
            "Walk through how agentic AI accelerates intake and classification while "
            "identity-tethered cryptographic timestamps block duplicates and "
            "nexus_sovereign.db enforces tenant boundaries."
        ),
    },
    {
        "slide_number": 4,
        "badge": "Fiscal Rails",
        "module_tag": "Remita ? TSA ? Corporate Reconciliation",
        "header_bar": "nexusvault://sovereign-deck/slide-04-dual-mode-payments",
        "status_badge": "DUAL-MODE RECONCILIATION",
        "title": "Slide 4: Dual-Mode Payment Architecture",
        "headline": "Unified Public Treasury Auditability and Private-Sector Automated Settlement",
        "subheadline": "Tailored payment rails for government compliance and commercial velocity.",
        "presenter": "NexusVault Digital Technology (Presented to CNA, OSGF, & NITDA)",
        "bullets": [
            "<b>Public Sector Route:</b> Seamless integration with Remita and the Treasury Single Account (TSA) for unassailable audit trails on public funds.",
            "<b>Private Sector Route:</b> Fast automated reconciliation for corporate lodgments, vendor onboarding fees, and enterprise subscriptions.",
        ],
        "speaker_notes": (
            "Emphasize Remita and TSA alignment for public-sector accountability "
            "alongside automated reconciliation for private lodgments, onboarding, "
            "and subscriptions."
        ),
    },
    {
        "slide_number": 5,
        "badge": "Governance & Residency",
        "module_tag": "NITDA ? CNA & OSGF ? Galaxy Backbone",
        "header_bar": "nexusvault://sovereign-deck/slide-05-compliance",
        "status_badge": "SOVEREIGN COMPLIANCE",
        "title": "Slide 5: Strategic Alignment & Regulatory Compliance",
        "headline": "Aligned With National Digital Policy, Institutional Leadership, and Domestic Cloud",
        "subheadline": "Built around federal mandates and sovereign infrastructure.",
        "presenter": "NexusVault Digital Technology (Presented to CNA, OSGF, & NITDA)",
        "bullets": [
            "<b>NITDA Alignment:</b> Built to comply with Nigeria\x27s National Digital Economy Policy, cybersecurity mandates, and IT project clearance guidelines.",
            "<b>National Assembly &amp; OSGF Leadership:</b> Positioning the CNA as the legislative anchor and OSGF as the executive policy coordinator.",
            "<b>Data Sovereignty:</b> Native compatibility with Galaxy Backbone cloud infrastructure, guaranteeing domestic data residency.",
        ],
        "speaker_notes": (
            "Connect NITDA policy and IT project clearance, CNA legislative oversight, "
            "OSGF executive coordination, and Galaxy Backbone domestic residency."
        ),
    },
    {
        "slide_number": 6,
        "badge": "Execution Roadmap",
        "module_tag": "Phase I ? Phase II ? Phase III",
        "header_bar": "nexusvault://sovereign-deck/slide-06-roadmap",
        "status_badge": "THREE-PHASE ROLLOUT",
        "title": "Slide 6: The Roadmap to National Launch",
        "headline": "Phased Rollout From Executive PoC to Inter-Agency Alignment and National Commissioning",
        "subheadline": "Structured milestones with core oversight and institutional partners.",
        "presenter": "NexusVault Digital Technology (Presented to CNA, OSGF, & NITDA)",
        "bullets": [
            "<b>Phase I:</b> Closed-Door Executive Proof-of-Concept (CNA, OSGF, NITDA).",
            "<b>Phase II:</b> Technical &amp; Regulatory Inter-Agency Workshop (FIRS, CAC, BPP).",
            "<b>Phase III:</b> National Public-Private Commissioning Summit &amp; Enterprise Onboarding Rollout.",
        ],
        "speaker_notes": (
            "Conclude with the three-phase path: executive PoC with CNA, OSGF, and NITDA; "
            "inter-agency workshop with FIRS, CAC, and BPP; then national commissioning."
        ),
    },
]


def render_executive_presentation_deck() -> None:
    """Render the standalone interactive 6-slide presentation deck in Developer Console."""
    st.markdown("### ?? Executive Presentation Deck ? Sovereign Digital Infrastructure")
    st.markdown(
        "Interactive slide player for **CNA, OSGF, & NITDA** briefings. "
        "Step through slides independently inside the Developer Console."
    )

    st.session_state.setdefault("nv_exec_deck_slide_idx", 0)
    st.session_state.setdefault("nv_exec_deck_show_notes", True)

    total_slides = len(EXECUTIVE_DECK_SLIDES)
    current_idx = max(0, min(int(st.session_state["nv_exec_deck_slide_idx"]), total_slides - 1))
    st.session_state["nv_exec_deck_slide_idx"] = current_idx

    c_prev, c_pos, c_next, c_reset = st.columns([1.3, 3.4, 1.3, 1.1])
    with c_prev:
        if st.button("?? Previous Slide", key="nv_exec_deck_prev_btn", use_container_width=True):
            if current_idx > 0:
                st.session_state["nv_exec_deck_slide_idx"] = current_idx - 1
                st.rerun()
    with c_pos:
        st.progress((current_idx + 1) / total_slides)
        st.caption(
            f"Slide {current_idx + 1} of {total_slides} ? "
            f"**{EXECUTIVE_DECK_SLIDES[current_idx]['title']}**"
        )
    with c_next:
        if st.button("Next Slide ??", key="nv_exec_deck_next_btn", use_container_width=True):
            if current_idx < total_slides - 1:
                st.session_state["nv_exec_deck_slide_idx"] = current_idx + 1
                st.rerun()
    with c_reset:
        if st.button("?? Reset", key="nv_exec_deck_reset_btn", use_container_width=True):
            st.session_state["nv_exec_deck_slide_idx"] = 0
            st.rerun()

    slide = EXECUTIVE_DECK_SLIDES[current_idx]
    bullets_html = "".join(
        f"<li style=\x27margin-bottom: 10px;\x27>{item}</li>" for item in slide["bullets"]
    )

    st.markdown(
        textwrap.dedent(f"""
        <div style="border: 2px solid #38bdf8; border-radius: 14px; background: #090d16; overflow: hidden; margin-top: 12px; margin-bottom: 16px; box-shadow: 0 12px 30px rgba(0,0,0,0.45); font-family: sans-serif;">
            <div style="background: #1e293b; padding: 12px 20px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #334155;">
                <div>
                    <span style="height: 12px; width: 12px; background-color: #ef4444; border-radius: 50%; display: inline-block; margin-right: 6px;"></span>
                    <span style="height: 12px; width: 12px; background-color: #f59e0b; border-radius: 50%; display: inline-block; margin-right: 6px;"></span>
                    <span style="height: 12px; width: 12px; background-color: #10b981; border-radius: 50%; display: inline-block; margin-right: 6px;"></span>
                    <span style="color: #94a3b8; font-size: 13px; margin-left: 10px; font-family: monospace;">{slide['header_bar']}</span>
                </div>
                <div style="background: rgba(56, 189, 248, 0.16); color: #7dd3fc; padding: 3px 10px; border-radius: 6px; font-size: 11px; font-weight: bold; border: 1px solid #38bdf8;">
                    {slide['status_badge']}
                </div>
            </div>
            <div style="padding: 28px; background: linear-gradient(135deg, #020813 0%, #0f172a 55%, #1e1b4b 100%); color: #f8fafc;">
                <div style="display: flex; gap: 10px; margin-bottom: 14px; flex-wrap: wrap;">
                    <span style="background-color: #0284c7; color: #ffffff; padding: 4px 12px; border-radius: 20px; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px;">{slide['badge']}</span>
                    <span style="background-color: #1e293b; color: #facc15; padding: 4px 12px; border-radius: 20px; font-size: 11px; font-weight: 600; border: 1px solid #475569;">{slide['module_tag']}</span>
                </div>
                <div style="color: #facc15; font-size: 13px; font-weight: 700; margin-bottom: 6px;">{slide['title']}</div>
                <h2 style="color: #38bdf8; font-size: 24px; margin: 4px 0 10px 0; font-weight: 700; line-height: 1.3;">{slide['headline']}</h2>
                <p style="color: #cbd5e1; font-size: 15px; margin: 0 0 10px 0;">{slide['subheadline']}</p>
                <p style="color: #94a3b8; font-size: 13px; font-style: italic; margin: 0 0 18px 0;">{slide['presenter']}</p>
                <div style="font-size: 15px; line-height: 1.75; color: #f1f5f9; background: rgba(15, 23, 42, 0.72); padding: 18px 22px; border-radius: 10px; border-left: 4px solid #facc15;">
                    <ul style="margin: 0; padding-left: 20px;">{bullets_html}</ul>
                </div>
            </div>
            <div style="background: #0f172a; padding: 10px 20px; border-top: 1px solid #1e293b; text-align: right; color: #94a3b8; font-size: 12px;">
                NexusVault Sovereign Digital Infrastructure &bull; Interactive Presentation Deck
            </div>
        </div>
        """).strip(),
        unsafe_allow_html=True,
    )

    jump_idx = st.selectbox(
        "Jump to Deck Slide:",
        options=list(range(total_slides)),
        format_func=lambda i: f"Slide {i + 1}: {EXECUTIVE_DECK_SLIDES[i]['headline']}",
        index=current_idx,
        key="nv_exec_deck_jump_select",
    )
    if jump_idx != current_idx:
        st.session_state["nv_exec_deck_slide_idx"] = int(jump_idx)
        st.rerun()

    show_notes = st.checkbox(
        "Show Presenter Speaker Notes",
        value=bool(st.session_state["nv_exec_deck_show_notes"]),
        key="nv_exec_deck_notes_chk",
    )
    st.session_state["nv_exec_deck_show_notes"] = bool(show_notes)
    if show_notes:
        st.info(f"**Presenter Notes:** {slide['speaker_notes']}")
