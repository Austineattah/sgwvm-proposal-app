"""Unit tests for the 6-slide Executive Presentation Deck in src/executive_deck.py."""

from __future__ import annotations

import unittest

from src.executive_deck import (
    EXECUTIVE_DECK_SLIDES,
    PRIMARY_GOAL,
    VISION_STATEMENT,
    render_executive_presentation_deck,
)


class ExecutiveDeckTests(unittest.TestCase):
    def test_six_slides_and_sovereign_positioning_present(self):
        self.assertEqual(len(EXECUTIVE_DECK_SLIDES), 6)
        self.assertIn("indigenous digital sovereignty", VISION_STATEMENT.lower())
        self.assertIn("foreign software licensing", VISION_STATEMENT.lower())
        self.assertIn("nexusvault digital technology", PRIMARY_GOAL.lower())

        slide_one = EXECUTIVE_DECK_SLIDES[0]
        slide_one_text = " ".join(
            [
                str(slide_one["title"]),
                str(slide_one["headline"]),
                str(slide_one["subheadline"]),
                str(slide_one["presenter"]),
                " ".join(str(b) for b in slide_one["bullets"]),
            ]
        )
        for token in ("CNA", "OSGF", "NITDA", "NexusVault"):
            self.assertIn(token, slide_one_text)

    def test_dual_mode_payments_and_three_phase_roadmap(self):
        slide_four = EXECUTIVE_DECK_SLIDES[3]
        slide_four_bullets = " ".join(str(b) for b in slide_four["bullets"])
        self.assertIn("Remita", slide_four_bullets)
        self.assertIn("Treasury Single Account (TSA)", slide_four_bullets)
        self.assertIn("Private Sector Route", slide_four_bullets)

        slide_six = EXECUTIVE_DECK_SLIDES[5]
        slide_six_bullets = " ".join(str(b) for b in slide_six["bullets"])
        for phase in ("Phase I", "Phase II", "Phase III", "FIRS", "CAC", "BPP"):
            self.assertIn(phase, slide_six_bullets)

    def test_renderer_callable_exists(self):
        self.assertTrue(callable(render_executive_presentation_deck))


if __name__ == "__main__":
    unittest.main()
