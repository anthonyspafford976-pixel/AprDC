"""Render the two acceptance views at their native pixel size."""
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1"

from app import App, application


def capture(app, window, path):
    app.processEvents()
    window.chart.canvas.draw()
    app.processEvents()
    image = window.grab()
    if (image.width(), image.height()) != (1440, 880):
        raise RuntimeError(f"Unexpected capture size: {image.size()}")
    if not image.save(str(path)):
        raise OSError(path)


def main():
    app = application()
    dest = ROOT / "work"
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as config:
        os.environ["APRDC_CONFIG_DIR"] = config
        capture_views(app, dest)


def capture_views(app, dest):
    window = App()
    window.resize(1440, 880)
    window.show()
    side = window.sidebar
    side.empty_hint.click()
    side.pages.set_index(0)
    for mechanism in ("B", "PD"):
        side.active[mechanism].click()
    capture(app, window, dest / "preview_calc.png")
    side.active["B"].click()
    side.active["PD"].click()
    side.pages.set_index(2)
    side.fit_button.click()
    if len(side.history) != 1:
        raise RuntimeError("Example fit did not complete")
    capture(app, window, dest / "preview_fit.png")
    window.close()


if __name__ == "__main__":
    main()
