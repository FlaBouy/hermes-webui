"""PA weather HTTP adapter must not default missing zip to owner home."""

from __future__ import annotations

import unittest
from pathlib import Path

from api.pa_core_weather_location import pa_weather_zip_from_request_body


class PaWeatherZipBoundaryTests(unittest.TestCase):
    def test_blank_zip_raises_weather_location_required(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            pa_weather_zip_from_request_body({"zip": ""})
        self.assertEqual(str(ctx.exception), "weather_location_required")

    def test_explicit_postal_is_preserved(self) -> None:
        self.assertEqual(pa_weather_zip_from_request_body({"postal_code": "98101"}), "98101")

    def test_routes_weather_handler_does_not_default_home_zip(self) -> None:
        routes = Path(__file__).resolve().parents[1] / "api" / "routes.py"
        text = routes.read_text(encoding="utf-8")
        block = text[text.index("def _handle_jarvis_ii_pa_weather"): text.index("def _handle_jarvis_ii_pa_football")]
        self.assertIn("pa_weather_zip_from_request_body", block)
        self.assertNotIn('"32444"', block)


if __name__ == "__main__":
    unittest.main()
