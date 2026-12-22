import unittest
from pathlib import Path

BRIDGE_JS = Path(__file__).resolve().parent.parent / "engine" / "v2_bridge_ui.js"


class TestHydrateCloudUi(unittest.TestCase):
    def test_apply_cloud_css_rejects_dangerous_directives(self):
        bridge_script = BRIDGE_JS.read_text(encoding="utf-8")
        self.assertIn("function applyCloudCss(styleRows)", bridge_script)
        self.assertIn(
            r"/@import|url\s*\(|expression\s*\(|javascript\s*:|behavior\s*:|-moz-binding/i",
            bridge_script,
        )
        self.assertIn("!dangerousCss.test(r.css_code || '')", bridge_script)


if __name__ == "__main__":
    unittest.main()
