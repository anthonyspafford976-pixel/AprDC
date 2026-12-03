"""Offscreen QtAgg tests with the same plot and event callbacks used on Windows."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from matplotlib.backend_bases import MouseButton, MouseEvent
from PIL import Image
from PySide6.QtWidgets import QApplication

from dc_core.integrator import conductivity, limits
from tests.benchmark_models import preset
from dc_core.types import FULL
from excel_io import Sample, curves
from ui_chart import ChartPanel
from ui_theme import install_theme


class ChartQt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication(["AprDC chart tests", "-platform", "offscreen"])
        install_theme(cls.qapp)

    def setUp(self):
        self.panel = ChartPanel()
        self.panel.resize(900, 640)  # right column of the 1280 × 800 layout
        self.panel.show()
        self.qapp.processEvents()
        self.model = preset()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.qapp.processEvents()

    def draw(self, combos=(("U", "N"),), samples=(), history=(), fit_page=False, target_name=""):
        bundle = curves(self.model, combos, *self.panel.options())
        self.panel.render(self.model, bundle, samples, history, fit_page, target_name)
        self.qapp.processEvents()
        self.panel.canvas.draw()
        return bundle

    def mouse(self, name, x, y, **kwargs):
        canvas = self.panel.canvas
        px, py = self.panel.ax.transData.transform((x, y))
        event = MouseEvent(name, canvas, px, py, **kwargs)
        canvas.callbacks.process(name, event)

    def test_log_focus_on_boundary_curves_and_full_reset(self):
        p = self.panel
        p.temp_min.setText("2")
        p.log_box.setChecked(True)
        d = self.draw((("U", "N"), ("U", "N", "B"), ("U", "N", "B", "PD")))
        peak = max(np.max(d.temperature_y[i]) for i in (1, 2))
        self.assertAlmostEqual(p.ax.get_ylim()[1], 6 * peak)
        full = p._full_view[1][1]
        self.assertGreater(full, 1e7)
        p.home_btn.click()
        self.assertAlmostEqual(p.ax.get_ylim()[1], full)

    def test_log_focus_on_visible_samples_without_boundary(self):
        p = self.panel
        p.temp_min.setText("2")
        p.log_box.setChecked(True)
        seen = Sample("visible", np.array([25., 150.]), np.array([4., 12.]))
        unseen = Sample("hidden", np.array([30., 160.]), np.array([2e6, 1e6]), visible=False)
        self.draw(samples=[seen, unseen])
        self.assertEqual(p.ax.get_ylim()[1], 72.)
        seen.visible = False
        self.draw(samples=[seen, unseen])
        self.assertEqual(p.ax.get_ylim(), p._full_view[1])

    def test_pointer_zoom_on_both_scales_box_selection_and_reset(self):
        p = self.panel
        for log in (False, True):
            p.log_box.setChecked(log)
            self.draw()
            full_x, full_y = p._full_view
            center = 350., 2.
            self.mouse("scroll_event", *center, button="up", step=1)
            self.assertGreater(p.ax.get_xlim()[0], full_x[0])
            self.assertLess(p.ax.get_xlim()[1], full_x[1])
            self.mouse("button_press_event", *center, button=MouseButton.RIGHT)
            np.testing.assert_allclose(p.ax.get_xlim(), full_x)
            np.testing.assert_allclose(p.ax.get_ylim(), full_y)

        p.zoom_btn.click()
        self.mouse("button_press_event", 250., 1.5, button=MouseButton.LEFT)
        self.mouse("motion_notify_event", 550., 3., buttons={MouseButton.LEFT})
        self.mouse("button_release_event", 550., 3., button=MouseButton.LEFT)
        np.testing.assert_allclose(p.ax.get_xlim(), [250., 550.], rtol=.01)
        np.testing.assert_allclose(p.ax.get_ylim(), [1.5, 3.], rtol=.01)
        self.assertFalse(p.zoom_btn.isChecked())
        self.mouse("button_press_event", 300., 2., button=MouseButton.LEFT, dblclick=True)
        np.testing.assert_allclose(p.ax.get_xlim(), full_x)
        np.testing.assert_allclose(p.ax.get_ylim(), full_y)

    def test_fixed_300_k_table_intrinsic_baseline_and_fitted_sample(self):
        p = self.panel
        p.set_view("spectrum")
        p.spectral_temp.setText("550")
        p.mode_combo.setCurrentIndex(1)
        self.model = replace(self.model, convention=FULL)
        combos = (("U",), ("U", "B"))
        data = self.draw(combos)
        table = p.results
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(table.item(1, 0).text(), "U+B")
        self.assertAlmostEqual(float(table.item(1, 1).text()) / data.at_300[-1], 1, places=4)
        intrinsic = conductivity(self.model, 300., ("U", "N"))
        pct = 100 * (1 - data.at_300[-1] / intrinsic)
        self.assertAlmostEqual(float(table.item(1, 2).text()), pct, delta=.0051)
        self.assertIn("550 K", p.contributions.text())
        self.assertEqual(data.mode, "resistive")
        self.assertFalse(p.refs_box.isEnabled())
        fitted = SimpleNamespace(rmse=.039, r2=.99854, mechanisms=("U", "B"), reduction=pct)
        self.draw(combos, history=[("Measured", fitted, 30, 800)], fit_page=True, target_name="Measured")
        self.assertEqual(table.horizontalHeaderItem(2).text(), "RMSE")
        self.assertEqual(table.item(0, 0).text(), "Measured")
        self.assertEqual(float(table.item(0, 2).text()), fitted.rmse)
        self.assertEqual(float(table.item(0, 3).text()), fitted.r2)

    def test_reference_toggle_shows_values_only_with_overlay(self):
        self.draw()
        legends = [item.get_text() for item in self.panel.ax.get_legend().get_texts()]
        for name, value in zip(("Cahill", "Agne"), limits(self.model, 300.)):
            self.assertTrue(any(name in line and f"{value:.3f}" in line for line in legends))
        self.panel.refs_box.setChecked(False)
        self.draw()
        self.assertFalse(any("Cahill" in line.get_label() or "Agne" in line.get_label()
                             for line in self.panel.ax.lines))

    def test_qtagg_export_preserves_view_and_physical_resolution(self):
        p = self.panel
        self.draw()
        p.ax.set_xlim(300., 500.)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            p.save(folder / "preview.png", 300)
            p.save(folder / "preview.svg")
            with Image.open(folder / "preview.png") as img:
                self.assertAlmostEqual(img.info["dpi"][0], 300, places=1)
                np.testing.assert_allclose(img.size, p.figure.get_size_inches() * 300, atol=1.1)
            self.assertIn("<svg", (folder / "preview.svg").read_text(encoding="utf-8"))
        self.assertEqual(tuple(p.ax.get_xlim()), (300., 500.))
        for width in (900, 630, 430):
            p.resize(width, 640)
            self.qapp.processEvents()
            table = p.results
            widths = [table.columnWidth(i) for i in range(table.columnCount())]
            self.assertLessEqual(max(widths) - min(widths), 1)
            self.assertEqual(sum(widths), table.viewport().width())
            self.assertEqual(table.rowHeight(0), 30)
