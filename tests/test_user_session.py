"""Exercise the first-run UI, configuration boundary, and opt-in example."""
from dataclasses import asdict, replace
import json
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QPushButton, QPlainTextEdit

from app import App
from dc_core.integrator import conductivity
from tests.benchmark_models import preset
from tests.window_case import WindowCase
from user_store import empty_settings


class UserSession(WindowCase):
    def import_sample_first(self):
        s = self.window.sidebar
        preview = s.preview_import({"Independent sample": [[300, 2], [400, 1.5]]})
        preview.findChild(QPushButton, "confirmImport").click()
        self.assertEqual(len(s.samples), 1)
        return s.samples[0]

    def restart(self):
        self.window.close()
        self.window.deleteLater()
        self.qt.processEvents()
        self.window = App()
        return self.window

    def test_empty_start_sample_first_then_create_and_save(self):
        w, s = self.window, self.window.sidebar
        self.assertEqual(w.store.load(), empty_settings())
        self.assertIsNone(w.data)
        self.assertEqual(s.material.count(), 0)
        for key in ("vl", "vt", "volume", "mass", "atoms", "gamma"):
            self.assertEqual(s.inputs[key].text(), "")
        self.assertFalse(any(b.isEnabled() for b in (s.update_button, s.fit_button, w.export_button,
                                                      w.save_matrix_button)))
        dialog = s.composition()
        editor = dialog.findChild(QPlainTextEdit)
        self.assertEqual(editor.toPlainText(), "")
        self.assertIn("质量 (u)", editor.placeholderText())
        dialog.reject()
        sample = self.import_sample_first()
        self.assertFalse(s.fit_button.isEnabled())
        welcome = w.chart_pages.currentWidget()
        next(b for b in welcome.findChildren(QPushButton) if b.text() == "新建基体").click()
        s.matrix_name.setText("Lab matrix")
        for key, value in dict(vl=4200, vt=2400, volume=24, mass=60, atoms=2, gamma=1.6).items():
            s.inputs[key].setText(str(value))
        self.assertTrue(all(b.isEnabled() for b in (s.update_button, s.fit_button, w.export_button)))
        s.update_button.click()
        self.assertIsNotNone(w.data)
        w.save_matrix_button.click()
        self.assertIs(s.samples[0], sample)
        self.assertEqual(w.store.load()["library"][0]["params"]["name"], "Lab matrix")
        s.inputs["gamma"].setText("-1")
        self.assertFalse(any(b.isEnabled() for b in (s.update_button, s.fit_button, w.export_button)))

    def test_import_si_then_restore_library_selection_and_preferences(self):
        w, s, c = self.window, self.window.sidebar, self.window.chart
        folder = w.store.path.parent
        sample = self.import_sample_first()
        for name in ("First", "Second"):
            path = folder / (name + ".json")
            path.write_text(json.dumps(asdict(replace(preset(), name=name))), encoding="utf-8")
            with patch("app.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                w.import_matrix()
            w.save_matrix_button.click()
            self.assertIs(s.samples[0], sample)
        s.active["B"].click()
        s.grain_unit.setCurrentText("nm")
        s.import_mode, s.import_unit = 1, "S/cm"
        s.fit_lo.setText("150")
        s.fit_hi.setText("900")
        c.temp_min.setText("120")
        c.temp_max.setText("780")
        c.spectral_temp.setText("425")
        c.set_view("spectrum")
        c.mode_combo.setCurrentIndex(1)
        c.log_box.setChecked(True)
        c.refs_box.setChecked(False)
        s.inputs["gamma"].setText("2.8")
        prefs, selected = w.preferences(), w.selected_id
        w = self.restart()
        self.assertEqual(w.sidebar.material.count(), 2)
        self.assertEqual(w.sidebar.material.currentData(), selected)
        self.assertEqual(w.model.name, "Second")
        self.assertEqual(w.model.gamma, 2.8)
        self.assertEqual(w.preferences(), prefs)
        self.assertEqual(w.data.mode, "resistive")
        np.testing.assert_array_equal(w.data.temperature[[0, -1]], [120, 780])

    def test_example_preserves_personal_session_and_can_be_saved_explicitly(self):
        w = self.window
        w.activate_matrix(replace(preset(), name="Personal"))
        w.save_matrix_button.click()
        selected = w.selected_id
        before = w.store.load()
        w.sidebar.empty_hint.click()
        self.assertTrue(w.temporary_example)
        sample = w.sidebar.target()
        expected = conductivity(replace(w.model, disorder=.04), sample.t, ("U", "N", "PD"))
        np.testing.assert_array_equal(sample.k, expected)
        w.sidebar.run_fit()
        self.assertAlmostEqual(w.model.disorder, .04, places=8)
        w = self.restart()
        self.assertEqual(w.store.load(), before)
        self.assertEqual(w.sidebar.material.currentData(), selected)
        self.assertFalse(w.sidebar.samples)
        w.sidebar.empty_hint.click()
        w.save_matrix_button.click()
        w = self.restart()
        self.assertEqual(w.model.name, "Synthetic Matrix A")
        self.assertFalse(w.temporary_example)
        self.assertEqual(len(w.store.load()["library"]), 2)

    def test_example_only_restart_is_blank(self):
        self.window.sidebar.empty_hint.click()
        w = self.restart()
        self.assertEqual(w.store.load(), empty_settings())
        self.assertIsNone(w.model)

    def test_failed_atomic_replace_leaves_original_settings(self):
        w = self.window
        w.activate_matrix(preset())
        w.save_matrix()
        before = w.store.path.read_bytes()
        with patch("user_store.os.replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                w.save_matrix()
        self.assertEqual(w.store.path.read_bytes(), before)
        self.assertEqual(list(w.store.path.parent.iterdir()), [w.store.path])
