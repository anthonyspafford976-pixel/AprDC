import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from openpyxl import load_workbook
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QMessageBox, QPushButton, QTableWidget

from tests.window_case import WindowCase
from tests.benchmark_models import preset
from excel_io import Sample, lorenz
from tests.test_excel import check_metadata
from ui_helpers import error_copy


class UIWorkflows(WindowCase):
    def setUp(self):
        super().setUp()
        self.window.activate_matrix(preset())
        self.window.resize(1200, 800)
        self.window.show()
        self.qt.processEvents()
        self.side = self.window.sidebar
        self.chart = self.window.chart

    def test_pending_until_successful_refresh(self):
        edit = self.side.inputs["gamma"]
        edit.selectAll()
        QTest.keyClicks(edit, "2.6")
        self.assertTrue(self.side.pending.isVisible() and self.chart.pending.isVisible())
        self.assertNotEqual(self.window.model.gamma, 2.6)
        QTest.keyClick(edit, Qt.Key.Key_Return)
        self.assertFalse(self.window.dirty)
        self.assertFalse(self.side.pending.isVisible() or self.chart.pending.isVisible())
        self.assertEqual(self.window.model.gamma, 2.6)
        self.side.fit_vars["grain"][1].setText("0.2")
        self.assertTrue(self.window.dirty)
        next(b for b in self.side.findChildren(QPushButton) if b.text()=="更新计算").click()
        self.assertFalse(self.window.dirty)

    def test_image_actions_refresh_or_block_before_saving(self):
        with tempfile.TemporaryDirectory() as folder:
            menu = self.window.export_menu.actions()[1].menu()
            for action, suffix in zip(menu.actions(), ("png", "png", "svg")):
                path = Path(folder)/f"{action.text().split()[0]}.{suffix}"
                self.side.inputs["gamma"].setText("3.1")
                with patch("app.QFileDialog.getSaveFileName", return_value=(str(path),"")):
                    action.trigger()
                self.assertTrue(path.exists())
                self.assertEqual(self.window.model.gamma, 3.1)
                self.assertFalse(self.window.dirty)
                self.assertTrue(self.window.open_file.isVisible() and self.window.open_folder.isVisible())
                self.assertEqual(self.window.last_file, path)
                with patch("app.QDesktopServices.openUrl", return_value=True) as launch:
                    self.window.open_file.click()
                    self.window.open_folder.click()
                    opened = [Path(call.args[0].toLocalFile()) for call in launch.call_args_list]
                    self.assertEqual(opened, [path, path.parent])
                self.side.inputs["gamma"].setText("3.2")
            bad = Path(folder)/"invalid.svg"
            self.side.inputs["gamma"].setText("-1")
            with patch("app.QFileDialog.getSaveFileName", return_value=(str(bad),"")):
                menu.actions()[-1].trigger()
            self.assertTrue(self.window.dirty)
            self.assertFalse(bad.exists())
            box = self.side.findChild(QMessageBox)
            self.assertIn("大于零", box.text())
            self.assertIn("gamma must be positive", box.detailedText())
            box.accept()

    def test_example_ready_to_fit_using_button(self):
        self.side.pages.set_index(1)
        self.assertTrue(self.side.empty_hint.isVisible())
        buttons = {b.text(): b for b in self.side.findChildren(QPushButton)}
        buttons["载入通用合成示例"].click()
        self.assertEqual(self.side.current_page(), 2)
        self.assertEqual(len(self.side.target().k), 16)
        self.assertFalse(self.side.empty_hint.isVisible())
        self.assertEqual(self.side.history, [])
        buttons["拟合并保存此步"].click()
        name, result, lo, hi = self.side.history[0]
        self.assertEqual(result.parameters, ("disorder",))
        self.assertEqual((lo, hi), (300, 600))
        self.assertGreater(result.r2, .9)
        self.assertIn("点缺陷", self.side.fit_text.text())
        self.assertEqual("RMSE", self.chart.results.horizontalHeaderItem(2).text())
        self.assertEqual(self.chart.results.horizontalHeaderItem(3).text(), "R2")
        self.assertNotIn("RMSE", self.side.fit_text.text())
        with patch("ui_panels.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            self.window.load_example()
        self.assertIs(self.side.latest(name), result)

    def test_template_both_sheets_can_be_imported(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)/"标准模板.xlsx"
            with patch("ui_panels.QFileDialog.getSaveFileName", return_value=(str(dest),"")):
                self.side.choose_template()
            check_metadata(self, dest)
            book = load_workbook(dest, read_only=True)
            try:
                self.assertEqual([next(s.values) for s in book], [("T","κL"),("T","κtot","S","σ")])
            finally:
                book.close()
            for mode in range(2):
                preview = self.side.open_samples(dest)
                preview.findChild(QComboBox, "importMode").setCurrentIndex(mode)
                preview.findChild(QPushButton, "confirmImport").click()
                last = self.side.samples[-1]
                self.assertEqual(len(last.k), 3)
                self.assertEqual(last.raw is not None, bool(mode))

    def test_preview_unit_corrects_invalid_deduction_and_cancel_is_atomic(self):
        self.side.import_mode = 1
        self.side.import_unit = "S/cm"
        rows = [["T","κtot","S","σ"]*2, [300,2,200,10000,380,1.5,180,10000]]
        def open_preview():
            return self.side.preview_import({"样品":rows})
        preview = open_preview()
        self.assertEqual(preview.findChild(QTableWidget).item(1,3).text(),"10000")
        self.assertFalse(preview.findChild(QPushButton,"confirmImport").isEnabled())
        def fix_unit(dialog):
            unit = next(b for b in dialog.findChildren(QComboBox) if b.accessibleName()=="预览电导率单位")
            unit.setCurrentText("S/m")
        fix_unit(preview)
        preview.reject()
        self.assertEqual(self.side.samples, [])
        self.assertEqual(self.side.import_unit, "S/cm")
        preview = open_preview()
        fix_unit(preview)
        preview.findChild(QPushButton,"confirmImport").click()
        self.assertEqual(len(self.side.samples), 2)
        self.assertAlmostEqual(self.side.samples[0].k[0], 2-lorenz(200)*10000*300)

    def test_clipboard_visible_curves_and_spectral_units(self):
        self.side.add_samples([Sample("测量", np.array([310.,390.]), np.array([2.,1.])),
                               Sample("隐藏", np.array([300.]), np.array([3.]), visible=False)])
        self.side.inputs["gamma"].setText("3.0")
        self.window.export_menu.actions()[-1].trigger()
        lines = QApplication.clipboard().text().splitlines()
        self.assertFalse(self.window.dirty)
        self.assertIn("测量 · T (K)", lines[0])
        self.assertNotIn("隐藏",lines[0])
        self.assertEqual(lines[1].split("\t")[-2:], ["310","2"])
        self.assertEqual(lines[3].split("\t")[-2:], ["",""])
        self.assertEqual(len(lines),152)
        self.assertAlmostEqual(float(lines[1].split("\t")[1]),self.window.data.temperature_y[0][0])
        self.chart.set_view("spectrum")
        self.window.copy_curves()
        lines = QApplication.clipboard().text().splitlines()
        self.assertEqual(len(lines), 502)
        self.assertIn("10¹² rad/s", lines[0])
        self.assertNotIn("测量", lines[0])
        x, y = map(float, lines[1].split("\t"))
        self.assertAlmostEqual(x,self.window.data.omega[0]/1e12)
        self.assertAlmostEqual(y,self.window.data.spectral_y[0][0]*1e12)

    def test_fit_error_feedback_and_highlight(self):
        self.window.load_example()
        high = self.side.fit_vars["disorder"][2]
        high.setText("abc")
        self.side.guard(self.side.run_fit)
        box = self.side.findChild(QMessageBox)
        self.assertIn("点缺陷", box.text())
        self.assertIn("上限", box.text())
        self.assertTrue(box.informativeText() and box.detailedText())
        self.assertTrue(high.property("invalid"))
        box.accept()
        self.qt.processEvents()
        self.assertTrue(high.hasFocus())
        high.setText("1")
        self.side.run_fit()
        self.assertFalse(high.property("invalid"))
        for technical, term in (("grain: lower bound must be smaller than upper bound","晶粒尺寸"),
                                ("disorder has no active mechanism","点缺陷"),
                                ("Provide more distinct temperatures than free parameters","温度点")):
            reason, advice = error_copy(ValueError(technical))
            self.assertIn(term,reason)
            self.assertTrue(advice)

    def test_print_styles_distinguish_cumulative_branches_in_both_views(self):
        for key in ("B","PD","DS","NP","SF"):
            self.side.active[key].setChecked(True)
        self.window.refresh()
        for view in ("temperature","spectrum"):
            self.chart.set_view(view)
            count = len(self.window.data.combos)
            curves = self.chart.ax.lines[:count]
            styles = {(line.get_linestyle(),line.get_marker()) for line in curves}
            self.assertEqual(len(styles), count)

    def test_multisheet_preview_commits_only_when_every_selected_sheet_is_valid(self):
        preview = self.side.preview_import({"甲":[[300,1.5]], "乙":[[310,None]]})
        ok = preview.findChild(QPushButton,"confirmImport")
        self.assertFalse(ok.isEnabled())
        self.assertFalse(self.side.samples)
        scope = next(b for b in preview.findChildren(QComboBox) if b.findText("全部工作表") >= 0)
        scope.setCurrentText("甲")
        self.assertTrue(ok.isEnabled())
        ok.click()
        self.assertEqual([s.name for s in self.side.samples], ["甲"])

    def test_material_switch_cancel_and_confirm_from_header(self):
        side = self.side
        self.window.activate_matrix(preset("Sb₂Te₃"))
        self.window.save_matrix()
        self.window.load_example()
        self.window.save_matrix()
        side.run_fit()
        original = side.material.currentData()
        self.assertEqual(side.material.currentText(), "Synthetic Matrix A")
        self.assertFalse(side.isAncestorOf(side.material))
        self.assertEqual(self.window.windowTitle(), "AprDC")
        for answer in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
            side.material.setCurrentIndex(0)
            with patch("ui_panels.QMessageBox.question", return_value=answer) as confirm:
                side.material.activated.emit(0)
                confirm.assert_called_once()
            if answer == QMessageBox.StandardButton.No:
                self.assertEqual(side.material.currentData(), original)
                self.assertEqual(len(side.history), 1)
            else:
                self.assertEqual(side.material.currentText(), "Sb₂Te₃")
                self.assertFalse(side.samples or side.history)
                self.assertIn("Sb₂Te₃", side.parameter_summary.text())
                self.assertEqual(self.chart.results.columnCount(), 3)

    def test_step_choices_bounds_and_joint_selection(self):
        s = self.side
        s.pages.set_index(2)
        self.assertFalse(s.update_button.isVisible())
        self.assertTrue(s.fit_button.isVisible())
        self.assertFalse(s.bounds_section.body.isVisible())
        self.assertEqual([s.stage_parameter.itemData(i) for i in range(s.stage_parameter.count())],
                         ["grain", "specularity"])
        s.stage_mech.setCurrentText("DS")
        s.active["DC"].setChecked(True)
        self.assertEqual(s._free_parameters(), ["burgers"])
        self.assertEqual(s.stage_parameter.count(), 1)
        s.bounds_section.header.click()
        self.assertTrue(s.fit_vars["burgers"][1].isVisible())
        self.assertFalse(s.fit_vars["grain"][1].isVisible())
        s.fit_mode.set_index(1)
        s.fit_vars["disorder"][0].click()
        self.assertEqual(s._free_parameters(), ["grain", "disorder"])
        self.assertTrue(s.fit_vars["grain"][1].isVisible())
        self.assertFalse(s.stage_parameter.isVisible())

    def test_sample_row_reelides_and_keeps_count_at_right(self):
        name = "Bi₂Te₃ · " + "高温热压样品" * 20
        self.side.add_samples([Sample(name, np.array([300., 400.]), np.array([1., .8]))])
        self.side.pages.set_index(1)
        self.qt.processEvents()
        check = self.side.sample_checks[0]
        item = check.parentWidget()
        count = item.findChild(QLabel)
        self.assertEqual(item.height(), 34)
        self.assertEqual(check.toolTip(), name.replace("₂", "2").replace("₃", "3"))
        self.assertEqual(count.text(), "2 点")
        small = check.text()
        self.assertTrue(small.endswith("…"))
        self.window.splitter.setSizes([450, 750])
        self.qt.processEvents()
        self.assertGreater(len(check.text()), len(small))
        self.assertLess(check.geometry().right(), count.geometry().left())
        self.assertLess(item.width() - count.geometry().right(), 12)
        check.click()
        self.assertFalse(self.side.samples[0].visible)
        self.assertEqual(len(self.chart.ax.collections), 0)

    def test_native_layout_and_result_alignment(self):
        self.window.resize(1440, 880)
        self.qt.processEvents()
        s = self.side
        self.assertFalse(s.conventions_section.body.isVisible())
        for key in ("vl", "vt", "volume", "mass", "atoms", "gamma", "beta"):
            self.assertTrue(s.inputs[key].isVisible())
        self.assertIn("98.52 K", s.parameter_summary.text())
        a, b = self.chart.splitter.sizes()
        self.assertAlmostEqual(a / (a + b), .72, delta=.02)
        self.assertEqual(self.chart.splitter.orientation(), Qt.Orientation.Vertical)
        table = self.chart.results
        self.assertEqual(table.horizontalHeader().defaultAlignment(), Qt.AlignmentFlag.AlignCenter)
        self.assertEqual(table.item(0, 1).textAlignment(), Qt.AlignmentFlag.AlignCenter)
        self.assertEqual(table.font().pixelSize(), 14)
        self.assertEqual(s.fit_button.font().pixelSize(), 15)
        self.assertEqual(s.parameter_summary.font().pixelSize(), 13)

    def test_two_column_preview_hides_unit_until_four_columns_selected(self):
        preview = self.side.preview_import({"样品": [[300, 2.1, -180, 80000]]})
        mode = preview.findChild(QComboBox, "importMode")
        unit = next(b for b in preview.findChildren(QComboBox) if b.accessibleName() == "预览电导率单位")
        self.assertFalse(unit.isVisible())
        mode.setCurrentIndex(1)
        self.assertTrue(unit.isVisible())
        preview.reject()
        self.assertEqual(self.side.import_mode, 0)
        self.assertEqual(self.side.samples, [])
