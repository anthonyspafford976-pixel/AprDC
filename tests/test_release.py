from dataclasses import asdict
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from time import perf_counter
import unittest
from openpyxl import load_workbook
from tests.benchmark_models import preset
from tests.test_excel import check_metadata

DIST = Path(__file__).resolve().parents[1] / "release" / "Qt6" / "AprDC"
EXE = Path(os.environ.get("APRDC_RELEASE_DIR", DIST)) / "AprDC.exe"


@unittest.skipUnless(os.name=="nt" and EXE.is_file(),"requires built Windows executable")
class WindowsRelease(unittest.TestCase):
    def launch(self,*args,env_add=None):
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
               ("PYTHON","TCL_","TK_","QT_","CONDA","VIRTUAL_ENV","_PYI","QML"))}
        windows = os.environ["SystemRoot"]
        env["PATH"] = str(Path(windows)/"System32")+os.pathsep+windows
        env["QT_QPA_PLATFORM"] = "offscreen"
        folder = Path(args[-1]).parent
        fixture = folder / "benchmark.json"
        fixture.write_text(json.dumps(asdict(preset())), encoding="utf-8")
        env["APRDC_PROBE_MODEL"] = str(fixture)
        env["APRDC_CONFIG_DIR"] = str(folder / "config")
        env.update(env_add or {})
        env["APRDC_LAUNCH_T0"] = str(perf_counter())
        subprocess.run([str(EXE),*map(str,args)],cwd=Path(args[-1]).parent,env=env,check=True,timeout=100)

    def test_packaged_app_from_clean_working_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)/"成品自检.xlsx"
            self.launch("--self-test",out)
            check_metadata(self,out)
            wb = load_workbook(out,read_only=True,data_only=True)
            self.assertEqual(wb.sheetnames,["DC_Params","DC_Summary","DC_kL_T","DC_Spectral"])
            self.assertAlmostEqual(wb["DC_Summary"]["C2"].value,2.2367020374,places=8)
            self.assertGreater(wb["DC_Spectral"]["B4"].value,0)
            wb.close()
        self.assertTrue(list(EXE.parent.rglob("Qt6Core.dll")))
        for unused in ("Qt6Pdf.dll", "qpdf.dll", "qtvirtualkeyboardplugin.dll", "Qt6VirtualKeyboard.dll"):
            self.assertFalse(list(EXE.parent.rglob(unused)))
        self.assertTrue((EXE.parent / "_internal" / "THIRD_PARTY_NOTICE.md").is_file())
        with EXE.open("rb") as f:
            f.seek(0x3c)
            pe_offset = struct.unpack("<I",f.read(4))[0]
            f.seek(pe_offset)
            self.assertEqual(f.read(6),b"PE\x00\x00\x64\x86")
            f.seek(pe_offset+24+68)
            self.assertEqual(struct.unpack("<H",f.read(2))[0],2)
        print("Frozen x64 PE subsystem=2 (Windows GUI), clean PATH, QtAgg + four-sheet export verified")

    def test_packaged_hidpi_widgets_canvas_and_screenshots(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)/"150pct"
            self.launch("--capture",out,env_add={"QT_SCALE_FACTOR":"1.5"})
            report = json.loads((out/"startup.json").read_text(encoding="utf-8"))
            self.assertEqual(report["canvas_dpr"],1.5)
            self.assertEqual(report["window_dpr"],1.5)
            physical = [round(n*1.5) for n in report["logical_size"]]
            for kind in ("temperature","spectrum"):
                self.assertEqual(report["image_pixels"][kind],physical)
                self.assertGreater((out/f"{kind}.png").stat().st_size,20000)
            if dest := os.environ.get("APRDC_ACCEPTANCE_DIR"):
                shutil.copyfile(out/"startup.json",Path(dest)/"hidpi.json")
            print(f"Frozen offscreen at 150%: Qt and QtAgg DPR=1.5, {physical[0]} × {physical[1]} px")

