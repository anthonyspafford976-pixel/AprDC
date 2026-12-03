# -*- mode: python ; coding: utf-8 -*-
from importlib.metadata import distribution
from pathlib import Path
import sys

project = Path(SPECPATH)
datas = [
    (str(project / "assets"), "assets"),
    (str(project / "THIRD_PARTY_NOTICE.md"), "."),
    (str(project / "LICENSE"), "."),
    (str(project / "licenses"), "licenses"),
    (str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/CPython"),
]

# Preserve each installed wheel's copyright notices, including bundled native libraries.
for package in ("PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6",
                "numpy", "scipy", "matplotlib", "openpyxl", "et_xmlfile", "contourpy",
                "cycler", "fonttools", "kiwisolver", "packaging", "pillow", "pyparsing",
                "python-dateutil", "tzdata", "pyinstaller"):
    dist = distribution(package)
    for file in dist.files or ():
        if ".." in file.parts:
            continue
        if ("licenses" in file.parts or
                file.name.lower().startswith(("license", "licence", "copying", "notice", "authors"))):
            datas.append((str(dist.locate_file(file)), str(Path("licenses") / package / file.parent)))

analysis = Analysis(
    [str(project / "app.py")],
    pathex=[str(project)],
    binaries=[],
    datas=datas,
    hiddenimports=["matplotlib.backends.backend_qtagg", "PySide6.QtSvg"],
    hooksconfig={"matplotlib": {"backends": ["QtAgg"]}},
    excludes=["IPython", "pytest", "notebook", "tkinter", "_tkinter",
              "PyQt5", "PyQt6", "PySide2", "PySide6.QtPdf", "PySide6.QtPdfWidgets"],
)

# The Qt widget canvas uses the raster Agg renderer. Desktop and offscreen QPA
# plugins are both kept so the same executable can be tested and distributed.
unused = {"opengl32sw.dll", "qpdf.dll", "qt6pdf.dll",
          "qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll"}
binaries = [entry for entry in analysis.binaries if Path(entry[0]).name.lower() not in unused]

archive = PYZ(analysis.pure)
exe = EXE(
    archive, analysis.scripts, [], exclude_binaries=True,
    name="AprDC", icon=str(project / "assets" / "aprdc.ico"),
    console=False, debug=False, upx=False,
)

app_dir = COLLECT(exe, binaries, analysis.datas, name="AprDC", upx=False)
