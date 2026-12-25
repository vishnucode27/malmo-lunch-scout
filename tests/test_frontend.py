import unittest
from pathlib import Path


FRONTEND = Path(__file__).parents[1] / "index.html"
PREVIEW = Path(__file__).parents[1] / "design-preview.html"


class FrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = FRONTEND.read_text(encoding="utf-8")

    def test_frontend_checks_current_success_and_iso_period_before_display(self) -> None:
        self.assertIn("item.current.status==='success'", self.source)
        self.assertIn("freshness.verified===true", self.source)
        self.assertIn("freshness.iso_year===period.iso_year", self.source)
        self.assertIn("freshness.iso_week===period.iso_week", self.source)

    def test_verified_menus_have_no_success_badge(self) -> None:
        self.assertNotIn("Menu confirmed", self.source)
        self.assertNotIn("Meny bekräftad", self.source)

    def test_category_order_and_registry_driven_rendering_are_present(self) -> None:
        self.assertIn("CATEGORIES=['meat','fish','vegetarian']", self.source)
        self.assertIn(".filter(r=>r.enabled!==false)", self.source)
        self.assertIn("entry.restaurant_id===restaurant.id", self.source)

    def test_structured_failure_reasons_are_used(self) -> None:
        for reason in (
            "source_unavailable",
            "incomplete_source",
            "missing_iso_period",
            "previous_period",
            "wrong_period",
            "holiday_closure",
        ):
            self.assertIn(reason, self.source)
        self.assertNotIn("freshness.reason", self.source)

    def test_weekly_vegetarian_precedence_and_closure_guard_are_present(self) -> None:
        self.assertIn("dayData.status==='closed'", self.source)
        self.assertIn("daily&&daily.state!=='absent'", self.source)
        self.assertIn("weekly&&weekly.state==='confirmed'", self.source)
        self.assertIn("weekly.applies_to.includes(day)", self.source)

    def test_original_swedish_text_is_rendered_without_html_interpretation(self) -> None:
        self.assertIn("item.text_sv||''", self.source)
        self.assertIn("dish.textContent=item.text_sv||''", self.source)

    def test_language_theme_and_weekend_fallback_are_present(self) -> None:
        self.assertIn("localStorage.getItem(KEYS.language)", self.source)
        self.assertIn("localStorage.setItem(KEYS.theme", self.source)
        self.assertIn("matchMedia('(prefers-color-scheme: dark)')", self.source)
        self.assertIn("day===0||day===6?'mon'", self.source)

    def test_header_uses_local_photograph(self) -> None:
        self.assertIn("assets/beijers-bro.jpg", self.source)
        self.assertTrue((FRONTEND.parent / "assets" / "beijers-bro.jpg").is_file())

    def test_synthetic_preview_is_isolated_from_production_data(self) -> None:
        preview = PREVIEW.read_text(encoding="utf-8")
        self.assertIn("synthetic data only", preview)
        self.assertIn("data-demo=\"true\"", preview)
        self.assertNotIn("menus.json", preview)
        self.assertNotIn("design-preview.html", self.source)


if __name__ == "__main__":
    unittest.main()
