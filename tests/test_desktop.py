"""Regression checks for the actual Qt tabs, dialogs, fit buttons and exports."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

import numpy as np
from openpyxl import load_workbook
from PIL import Image
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QPushButton, QPlainTextEdit, QTableWidget

from tests.window_case import WindowCase
from tests.benchmark_models import preset
from tests.benchmark_models import NAMES
from excel_io import KU, lorenz
from tests.test_excel import check_metadata
from tests.test_fitting import synthetic


class Desktop(WindowCase):
    def setUp(self):
        super().setUp()
        self.window.activate_matrix(preset())
        self.window.resize(1280,800)
        self.window.show()
        self.qt.processEvents()
        self.sidebar = self.window.sidebar

    def test_qt_import_paste_fit_plot_and_export(self):
        a,s,c = self.window,self.sidebar,self.window.chart
        _,truth,_,t,y = synthetic()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder/"Synthetic B.csv"
            source.write_text("T,kL\n280,1.85\n350,1.47\n405,1.29",encoding="utf-8")
            with patch("ui_panels.QFileDialog.getOpenFileName",return_value=(str(source),"")):
                preview = s.open_samples()
                self.assertFalse(s.samples)
                preview.findChild(QPushButton,"confirmImport").click()
            s.pages.set_index(1)
            raw = "\n".join(f"{T:.16g}\t{k+lorenz(200)*1e4*T:.16g}\t200\t100" for T,k in zip(t,y))
            # Exercise the real paste dialog using the offscreen platform clipboard.
            contents = "Synthetic A\t\t\t\nT\tkTot\tS\tsigma\n"+raw
            if self.qt.platformName()=="offscreen":
                QApplication.clipboard().setText(contents)
            dialog = s.paste_dialog()
            box = dialog.findChild(QPlainTextEdit,"pasteData")
            if self.qt.platformName()=="offscreen":
                self.assertEqual(box.toPlainText(),contents)
            else:
                box.setPlainText(contents)
            dialog.findChild(QPushButton,"pasteApply").click()
            preview = dialog.findChild(QDialog)
            preview.findChild(QComboBox, "importMode").setCurrentIndex(1)
            next(box for box in preview.findChildren(QComboBox)
                 if box.accessibleName() == "预览电导率单位").setCurrentText("S/cm")
            self.assertEqual(len(s.samples),1)
            preview.findChild(QPushButton,"confirmImport").click()
            self.assertEqual([sample.name for sample in s.samples],["Synthetic B","Synthetic A"])
            np.testing.assert_allclose(s.samples[1].k,y)
            s.pages.set_index(2)
            s.fit_select.setCurrentText("Synthetic A")
            self.assertEqual(s.sample_select.currentText(),"Synthetic A")
            s.fit_hi.setText("4")
            first = s.run_fit()
            s.fit_vars["grain"][0].setChecked(False)
            s.fit_vars["disorder"][0].setChecked(True)
            s.stage_mech.setCurrentText("PD")
            s.fit_hi.setText("800")
            second = s.run_fit()
            self.assertEqual(first.model.grain,second.model.grain)
            self.assertGreater(second.r2,.995)
            s.fit_mode.set_index(1)
            s.fit_vars["grain"][0].setChecked(True)
            joint = s.run_fit()
            self.assertLess(abs(joint.model.grain/truth.grain-1),.05)
            self.assertLess(abs(joint.model.disorder/truth.disorder-1),.05)
            self.assertEqual("RMSE", c.results.horizontalHeaderItem(2).text())
            self.assertAlmostEqual(joint.r2, float(c.results.item(0, 3).text()), places=5)
            s.fit_lo.setText("300")
            s.show_alpha()
            self.assertIn("α =",s.alpha.text())
            s.pages.set_index(0)
            s.inputs["dislocations"].setText("1e12")
            s.active["DS"].setChecked(True)
            a.refresh()
            self.assertEqual(len(c.ax.collections),2)
            s.sample_checks[0].click()
            self.assertEqual(len(c.ax.collections),1)
            s.sample_checks[0].click()
            c.temp_min.setText("2")
            c.log_box.setChecked(True)
            self.assertEqual(c.ax.get_yscale(),"log")
            c.save(folder/"temperature_300dpi.png",300)
            c.log_box.setChecked(False)
            c.set_view("spectrum")
            c.save(folder/"spectrum_600dpi.png",600)
            c.save(folder/"spectrum.svg")
            self.assertEqual(len(c.ax.collections),0)
            self.assertIn("Angular",c.ax.get_xlabel())
            for name,dpi in (("temperature_300dpi.png",300),("spectrum_600dpi.png",600)):
                with Image.open(folder/name) as im:
                    self.assertAlmostEqual(im.info["dpi"][0],dpi,places=1)
                    self.assertGreater(im.width,1800)
            self.assertIn("<svg",(folder/"spectrum.svg").read_text(encoding="utf-8"))
            path = folder/"AprDC_synthetic.xlsx"
            a.export(path)
            check_metadata(self,path)
            book = load_workbook(path,data_only=True)
            self.assertEqual(book.sheetnames,["DC_Params","DC_Summary","DC_kL_T","DC_Spectral"])
            self.assertEqual(book["DC_Spectral"]["B2"].value,"W m⁻¹ K⁻¹ (rad s⁻¹)⁻¹")
            sheet = book["DC_kL_T"]
            names = list(next(sheet.values))
            idx = names.index("Fitted κL (model T grid)")+1
            self.assertLess(idx-1,names.index("Temperature",1))
            self.assertEqual(sheet.cell(2,idx).value,KU)
            self.assertEqual(sheet.cell(3,idx).value,"Synthetic A")
            self.assertTrue(any(r[0]=="Synthetic A" and r[1]=="B" for r in book["DC_Params"].values))
            book.close()
            if target := os.environ.get("APRDC_ACCEPTANCE_DIR"):
                for item in folder.iterdir():
                    if item.suffix!=".csv":
                        shutil.copyfile(item,Path(target)/item.name)
            print("Qt Widgets + QtAgg: CSV + paste, Kim–Snyder, A/B fits, toggles, 300/600 DPI, SVG and XLSX: OK")

    def test_preset_resets_units_inputs_and_fit_selections(self):
        s,c = self.sidebar,self.window.chart
        start = float(s.inputs["grain"].text())
        s.grain_unit.setCurrentText("nm")
        self.assertAlmostEqual(float(s.inputs["grain"].text()),1000*start)
        s.inputs["grain"].setText("275")
        self.assertAlmostEqual(s.read_model().grain/275e-9,1)
        s.extra_section.header.setChecked(True)
        s.active["Res"].setChecked(True)
        s.ir.setChecked(True)
        s.cds.setCurrentText("0.06")
        c.set_view("spectrum")
        c.mode_combo.setCurrentIndex(1)
        c.log_box.setChecked(True)
        self.window.activate_matrix(preset(NAMES[-1]))
        self.assertEqual(self.window.model.name,NAMES[-1])
        self.assertEqual(s.grain_unit.currentText(),"μm")
        self.assertFalse(s.active["Res"].isChecked() or s.ir.isChecked() or s.extra_section.header.isChecked())
        self.assertEqual(c.view,"temperature")
        self.assertFalse(c.log_box.isChecked())
        self.assertEqual(s.combinations(),[("U","N")])
        self.assertEqual(s.history,[])
        self.assertEqual(s.model.cds,.6)
        dialog = s.show_si()
        self.assertGreater(dialog.findChild(QTableWidget).rowCount(),30)
        dialog.close()
