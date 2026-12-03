import os
import tempfile
import unittest
from unittest.mock import patch

from app import App, application


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = application()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = patch.dict(os.environ, APRDC_CONFIG_DIR=folder.name)
        config.start()
        self.addCleanup(config.stop)
        self.window = App()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.qt.processEvents()
