import unittest

from instaloader import Instaloader, InstaloaderContext


class BrowserConfigurationTests(unittest.TestCase):
    def tearDown(self):
        if hasattr(self, "loader"):
            self.loader.close()

    def test_context_defaults_to_browser_compatible_access(self):
        context = InstaloaderContext()
        self.assertFalse(context.iphone_support)

    def test_loader_defaults_to_browser_compatible_access(self):
        self.loader = Instaloader()
        self.assertFalse(self.loader.context.iphone_support)


if __name__ == "__main__":
    unittest.main()
