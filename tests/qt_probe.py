"""Exercise the same native window and rendering paths from a frozen build."""
from pathlib import Path
import json
import os
from time import perf_counter
from PySide6.QtCore import qVersion
from PySide6.QtWidgets import QApplication


def run_probe(window, command, target):
    app = QApplication.instance()
    app.processEvents()
    if fixture := os.environ.get("APRDC_PROBE_MODEL"):
        from user_store import model_from_dict
        window.activate_matrix(model_from_dict(json.loads(Path(fixture).read_text(encoding="utf-8"))))
    else:
        window.load_example()
    chart = window.chart
    chart.canvas.draw()
    app.processEvents()
    first_draw = perf_counter()
    if command=="--self-test":
        window.export(target)
        return

    target.mkdir(parents=True,exist_ok=True)
    # Show a reference comparison with editable, visible settings. No fabricated measurements.
    for key in ("B","PD","DS"):
        window.sidebar.active[key].setChecked(True)
    window.sidebar.inputs["grain"].setText("0.35")
    window.sidebar.inputs["disorder"].setText("0.035")
    window.sidebar.inputs["dislocations"].setText("8e11")
    window.refresh()
    files = {}
    for name in ("temperature","spectrum"):
        chart.set_view(name)
        window.refresh()
        app.processEvents()
        chart.canvas.draw()
        app.processEvents()
        pixmap = window.grab()
        path = target/f"{name}.png"
        if not pixmap.save(str(path)):
            raise OSError(f"Cannot save {path}")
        files[name] = [pixmap.width(),pixmap.height()]
    handle = window.windowHandle()
    report = {
        "qt": qVersion(), "platform":app.platformName(), "surface_exposed":handle.isExposed(),
        "window_dpr":window.devicePixelRatioF(),"canvas_dpr":chart.canvas.device_pixel_ratio,
        "dpi_awareness":"Qt6 per-monitor DPI", "logical_size":[window.width(),window.height()],
        "image_pixels":files, "first_paint_seconds": (
            round(first_draw-float(os.environ["APRDC_LAUNCH_T0"]),3) if "APRDC_LAUNCH_T0" in os.environ else None),
    }
    if os.name == "nt" and app.platformName() == "windows":
        import ctypes
        from ctypes import wintypes
        api = ctypes.windll.user32
        api.GetWindowDpiAwarenessContext.argtypes = [wintypes.HWND]
        api.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
        api.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p,ctypes.c_void_p]
        api.GetDpiForWindow.argtypes = [wintypes.HWND]
        hwnd = int(window.winId())
        report["per_monitor_v2"] = bool(api.AreDpiAwarenessContextsEqual(
            api.GetWindowDpiAwarenessContext(hwnd),ctypes.c_void_p(-4)))
        report["native_dpi"] = api.GetDpiForWindow(hwnd)
    (target/"startup.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")

