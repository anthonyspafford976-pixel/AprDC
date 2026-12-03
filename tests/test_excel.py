import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import numpy as np
from openpyxl import Workbook,load_workbook
from tests.benchmark_models import preset
from excel_io import (FIELDS, KU, SU, WU, curves, display_field, export_excel, import_file,
                      lorenz, parameter_rows, paste)


def check_metadata(test,path):
    with ZipFile(path) as z:
        for part in ("docProps/core.xml","docProps/app.xml"):
            root = ET.fromstring(z.read(part))
            for node in root.iter():
                if node.tag.split("}")[-1] in ("creator","lastModifiedBy","Company","Manager"):
                    test.assertFalse((node.text or "").strip(),node.tag)


class Excel(unittest.TestCase):
    def test_multigroup_paste_independent_temperatures(self):
        samples = paste("A\t\tB\t\nT\tkL\tT\tkL\n300\t2\t285\t1.9\n400\t1.5\t\n")
        self.assertEqual([s.name for s in samples],["A","B"])
        np.testing.assert_equal(samples[1].t,[285])
        origin = paste("Temperature\tκL\tTemperature\tκL\nK\tW/mK\tK\tW/mK\nLeft\tLeft\tRight\tRight\n300\t2\t270\t1.9")
        self.assertEqual([s.name for s in origin],["Left","Right"])
        for bad in ("300\t2\t285\t\n400\t1.5\t300\t1.4",
                    "300\tNaN","0,1","300,1,200,2000000"):
            with self.assertRaises(ValueError):
                paste(bad,raw=bad.startswith("300,1,200"))
        s = paste("T,ktot,S,sigma\n300,2,-200,100",raw=True,sigma_unit="S/cm")[0]
        self.assertAlmostEqual(s.k[0],2-lorenz(200)*1e4*300)
        self.assertEqual(s.raw[0,2],1e4)

    def test_xlsx_and_csv_import_preserve_source(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            book = Workbook()
            for j,sheet in enumerate([book.active,book.create_sheet()]):
                sheet.title = f"Sample {j}"
                sheet.append(["T","kL"])
                sheet.append([300+j*10,2.0])
            src = base/"raw.xlsx"
            book.save(src)
            old = src.read_bytes()
            obs = import_file(src)
            self.assertEqual([s.t[0] for s in obs],[300,310])
            self.assertEqual(src.read_bytes(),old)
            csv = base/"data.csv"
            csv.write_text("T,kL\n250,1.8",encoding="utf-8-sig")
            self.assertEqual(import_file(csv)[0].k[0],1.8)

    def test_origin_headers_units_values_metadata_and_no_overwrite(self):
        m = preset()
        data = curves(m,[("U","N"),("U","N","B")],np.array([300.,500.]))
        obs = paste("300,2,200,10000",name="=measured",raw=True)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"dc.xlsx"
            export_excel(path,m,data,obs)
            before = path.read_bytes()
            with self.assertRaises(FileExistsError):
                export_excel(path,m,data,obs)
            self.assertEqual(before,path.read_bytes())
            check_metadata(self,path)
            book = load_workbook(path)
            self.assertEqual(book.sheetnames,["DC_Params","DC_Summary","DC_kL_T","DC_Spectral"])
            s,p = book["DC_kL_T"],book["DC_Spectral"]
            for sheet in (s,p):
                for row in sheet.iter_rows(max_row=3):
                    self.assertTrue(all(c.value is not None for c in row))
            self.assertEqual((s["A2"].value,s["B2"].value,p["A2"].value,p["B2"].value),("K",KU,WU,SU))
            self.assertEqual(s["F3"].data_type,"s")
            self.assertAlmostEqual(s["B4"].value,data.at_300[0])
            self.assertAlmostEqual(p["B4"].value/data.spectral_y[0][0],1)
            self.assertEqual(s["F4"].value,300)
            self.assertAlmostEqual(s["G4"].value,obs[0].k[0])
            book.close()

    def test_input_parameter_coverage_and_si_conversion(self):
        rows = list(parameter_rows(preset(),"nm"))
        self.assertEqual(len({r[0] for r in rows}),len(rows))
        for row in rows[:len(FIELDS)]:
            self.assertIsNotNone(row[4])
        self.assertEqual(display_field("grain","nm")[2],1e-9)
        self.assertEqual(FIELDS["dislocations"][2],1e4)
        self.assertAlmostEqual(rows[list(FIELDS).index("dislocations")][1],1e10)

