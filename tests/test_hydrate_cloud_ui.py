import unittest

from engine.hydrate_original_site import AI_BRIDGE_SCRIPT


class TestHydrateCloudUi(unittest.TestCase):
    def test_apply_cloud_css_rejects_dangerous_directives(self):
        self.assertIn("function applyCloudCss(styleRows)", AI_BRIDGE_SCRIPT)
        self.assertIn(
            r"/@import|url\s*\(|expression\s*\(|javascript\s*:|behavior\s*:|-moz-binding/i",
            AI_BRIDGE_SCRIPT,
        )
        self.assertIn("!dangerousCss.test(r.css_code || '')", AI_BRIDGE_SCRIPT)


if __name__ == "__main__":
    unittest.main()
