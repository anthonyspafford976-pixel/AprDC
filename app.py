"""AprDC desktop shell. All model calculations and workbook I/O use the verified APIs."""
from dataclasses import asdict, replace
import json
import sys
from uuid import uuid4

import numpy as np
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from dc_core.constants import AMU
from dc_core.integrator import conductivity
from dc_core.types import Model
from excel_io import Sample, curves, export_excel
from user_store import UserStore, empty_settings, model_from_dict
from ui_theme import BRAND_PNG, icon, install_theme
from ui_chart import ChartPanel
from ui_panels import Sidebar


def application(argv=None):
    if app := QApplication.instance():
        return app
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv if argv is not None else sys.argv[:1])
    app.setApplicationName("AprDC")
    install_theme(app)
    return app


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.store = UserStore()
        self.settings = empty_settings()
        self.selected_id = None
        self.temporary_example = False
        self.setWindowTitle("AprDC")
        self.setWindowIcon(icon("aprdc"))
        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)
        page = QVBoxLayout(workspace)
        page.setContentsMargins(16, 9, 16, 7)
        page.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(1, 0, 1, 0)
        head.setSpacing(10)
        page.addLayout(head)

        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo.setScaledContents(True)
        logo.setPixmap(QPixmap(str(BRAND_PNG)))
        head.addWidget(logo)
        brand = QLabel("AprDC")
        brand.setObjectName("brandTitle")
        head.addWidget(brand)
        head.addSpacing(3)
        divider = QFrame()
        divider.setObjectName("mastDivider")
        divider.setFixedSize(1,28)
        head.addWidget(divider)
        head.addSpacing(2)
        self.sidebar = Sidebar()
        head.addWidget(self.sidebar.material)
        self.sidebar.material.setFixedWidth(180)
        manage = QPushButton("基体操作")
        menu = QMenu(manage)
        menu.addAction("新建基体", lambda: self.guarded(self.new_matrix))
        menu.addAction("导入基体参数…", lambda: self.guarded(self.import_matrix))
        menu.addAction("载入通用合成示例", lambda: self.guarded(self.load_example))
        manage.setMenu(menu)
        head.addWidget(manage)
        self.save_matrix_button = QPushButton("保存为我的基体")
        self.save_matrix_button.clicked.connect(lambda: self.guarded(self.save_matrix))
        head.addWidget(self.save_matrix_button)
        importer = QPushButton(icon("upload"), "导入样品")
        self.import_menu = QMenu(importer)
        self.import_menu.addAction("导入文件…", lambda: self.guarded(self.sidebar.open_samples))
        self.import_menu.addAction("粘贴数据…", lambda: self.guarded(self.sidebar.paste_dialog))
        self.import_menu.addSeparator()
        self.import_menu.addAction("另存标准导入模板…", lambda: self.guarded(self.sidebar.choose_template))
        importer.setProperty("popup", True)
        importer.setMenu(self.import_menu)
        head.addWidget(importer)
        head.addStretch()
        save = QPushButton(icon("download"), "导出")
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_button = save
        self.export_menu = QMenu(save)
        self.export_menu.addAction("导出 Excel 工作簿", lambda: self.guarded(self.choose_workbook))
        images = self.export_menu.addMenu("导出论文高清图")
        for caption, ext, dpi in (("PNG · 300 DPI", "png", 300), ("PNG · 600 DPI", "png", 600),
                                  ("SVG · 矢量图", "svg", 300)):
            images.addAction(caption).triggered.connect(
                lambda checked=False, typ=ext, quality=dpi: self.guarded(lambda: self.choose_image(typ, quality)))
        self.export_menu.addSeparator()
        self.export_menu.addAction("复制当前曲线数据（Origin TSV）", lambda: self.guarded(self.copy_curves))
        save.setProperty("popup", True)
        save.setMenu(self.export_menu)
        head.addWidget(save)
        self.chart = ChartPanel()
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(8)
        self.splitter.setChildrenCollapsible(False)
        self.sidebar.setMinimumWidth(304)
        self.sidebar.setMaximumWidth(455)
        self.splitter.addWidget(self.sidebar)
        self.chart_pages = QStackedWidget()
        welcome = QWidget()
        guidance = QVBoxLayout(welcome)
        guidance.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("新建基体 / 导入基体参数")
        title.setProperty("role", "section")
        guidance.addWidget(title)
        guidance.addWidget(QLabel("填写基体参数后即可计算。样品数据可提前导入。"))
        for caption, action in (("新建基体", self.new_matrix), ("导入基体参数", self.import_matrix),
                                ("载入通用合成示例", self.load_example)):
            btn = QPushButton(caption)
            btn.clicked.connect(lambda checked=False, fn=action: self.guarded(fn))
            guidance.addWidget(btn)
        self.chart_pages.addWidget(welcome)
        self.chart_pages.addWidget(self.chart)
        self.splitter.addWidget(self.chart_pages)
        self.splitter.setStretchFactor(0,0)
        self.splitter.setStretchFactor(1,1)
        self.splitter.setSizes([340,1060])
        page.addWidget(self.splitter,1)

        footer = QHBoxLayout()
        footer.setContentsMargins(4,0,4,0)
        footer.setSpacing(7)
        dot = QLabel()
        dot.setObjectName("statusDot")
        dot.setFixedSize(6,6)
        footer.addWidget(dot)
        self.status = QLabel()
        self.status.setObjectName("workStatus")
        footer.addWidget(self.status)
        self.last_file = None
        self.open_file = QPushButton("打开文件")
        self.open_folder = QPushButton("打开所在文件夹")
        for btn, folder in ((self.open_file, False), (self.open_folder, True)):
            btn.setProperty("role","quiet")
            btn.clicked.connect(lambda checked=False, directory=folder: self.guarded(lambda: self.open_result(directory)))
            footer.addWidget(btn)
            btn.hide()
        footer.addStretch()
        self.model_status = QLabel()
        self.model_status.setObjectName("modelStatus")
        footer.addWidget(self.model_status)
        page.addLayout(footer)
        self.model = self.data = None
        self.dirty = False
        self.sidebar.edited.connect(self.mark_pending)
        self.chart.edited.connect(self.mark_pending)
        self.sidebar.changed.connect(lambda: self.guarded(self.refresh_if_ready))
        self.sidebar.tabChanged.connect(self._change_page)
        self.sidebar.material.activated.connect(lambda i: self.guarded(lambda: self.switch_matrix(i)))
        self.sidebar.statusMessage.connect(self.set_status)
        self.sidebar.fileSaved.connect(self.file_saved)
        self.sidebar.exampleRequested.connect(lambda: self.guarded(self.load_example))
        self.chart.optionsChanged.connect(lambda: self.guarded(self.refresh_if_ready))
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440,screen.width()-30),min(880,screen.height()-55))
        self.sync_actions()
        self.set_status("填写基体参数，或先导入样品")
        try:
            self.settings = self.store.load()
            self.populate_library()
            ids = self.settings["selected_ids"]
            entry = next((r for r in self.settings["library"] if r["id"] in ids), None)
            if entry:
                model = model_from_dict(self.settings["last_params"] or entry["params"])
                self.activate_matrix(model, entry["id"], preferences=self.settings["preferences"])
        except (OSError, ValueError, TypeError, IndexError) as exc:
            self.set_status(f"读取本地配置失败 · {exc}")

    def populate_library(self):
        combo = self.sidebar.material
        combo.clear()
        combo.setPlaceholderText("临时合成示例" if self.temporary_example else "我的基体库")
        for entry in self.settings["library"]:
            combo.addItem(entry["params"]["name"], entry["id"])
        combo.setCurrentIndex(combo.findData(self.selected_id) if self.selected_id else -1)

    def sync_actions(self):
        s = self.sidebar
        try:
            s.read_model()
            valid = True
        except ValueError as exc:
            valid = False
            s.update_button.setToolTip(str(exc))
        else:
            s.update_button.setToolTip("")
        self.save_matrix_button.setEnabled(valid)
        self.export_button.setEnabled(valid)
        s.update_button.setEnabled(valid)
        s.fit_button.setEnabled(valid and bool(s.samples))
        return valid

    def refresh_if_ready(self):
        if self.sync_actions():
            self.refresh()
        elif self.data is None:
            self.set_status(f"请填写有效基体参数   ·   {len(self.sidebar.samples)} 个样品")
        else:
            self.mark_pending()

    def preferences(self):
        s, c = self.sidebar, self.chart
        return dict(active=list(s.combinations()[-1]), grain_unit=s.grain_unit.currentText(),
                    import_mode=s.import_mode, import_unit=s.import_unit,
                    fit_range=[s.fit_lo.text(), s.fit_hi.text()], view=c.view,
                    temperatures=[e.text() for e in (c.temp_min, c.temp_max, c.spectral_temp)],
                    spectral_mode=c.mode_combo.currentData(), log=c.log_box.isChecked(),
                    references=c.refs_box.isChecked())

    def restore_preferences(self, prefs):
        s, c = self.sidebar, self.chart
        for key, box in s.active.items():
            box.setChecked(key == "U" or key in prefs.get("active", ["U", "N"]))
        s.grain_unit.setCurrentText(prefs.get("grain_unit", "μm"))
        s.import_mode = int(prefs.get("import_mode") == 1)
        s.import_unit = "S/cm" if prefs.get("import_unit") == "S/cm" else "S/m"
        s.fit_lo.setText(prefs.get("fit_range", ["2", "800"])[0])
        s.fit_hi.setText(prefs.get("fit_range", ["2", "800"])[1])
        for edit, value in zip((c.temp_min, c.temp_max, c.spectral_temp),
                               prefs.get("temperatures", ["100", "800", "300"])):
            edit.setText(value)
        c.mode_combo.setCurrentIndex(int(prefs.get("spectral_mode") == "resistive"))
        c.log_box.setChecked(prefs.get("log", False))
        c.refs_box.setChecked(prefs.get("references", True))
        c.set_view(prefs.get("view", "temperature"))

    def activate_matrix(self, model, selected_id=None, *, example=False, preferences=None):
        s, c = self.sidebar, self.chart
        self.selected_id = selected_id
        self.temporary_example = example
        self.save_matrix_button.setText("保存到我的基体库" if example else "保存为我的基体")
        self.model = self.data = None
        self.chart_pages.setCurrentIndex(0)
        with QSignalBlocker(s), QSignalBlocker(c):
            s.reset_form(model)
            c.reset_controls()
            if preferences:
                self.restore_preferences(preferences)
            s.pages.set_index(0)
        s.initial_settings = s.settings_snapshot()
        self.populate_library()
        self.dirty = False
        s.set_pending(False)
        c.pending.hide()
        s.parameter_summary.setText("请填写基体物理量")
        self.model_status.clear()
        self.refresh_if_ready()

    def confirm_change(self, *, replacing_samples=False):
        s = self.sidebar
        if s.history or s.settings_snapshot() != s.initial_settings or (replacing_samples and s.samples):
            msg = "继续将重置当前参数和拟合记录。"
            if replacing_samples:
                msg += "当前样品也将被替换。"
            return QMessageBox.question(self, "更换基体", msg) == QMessageBox.StandardButton.Yes
        return True

    def switch_matrix(self, index):
        s = self.sidebar
        selected = s.material.itemData(index)
        if selected == self.selected_id:
            return
        if not self.confirm_change(replacing_samples=self.model is not None):
            self.populate_library()
            return
        entry = next(r for r in self.settings["library"] if r["id"] == selected)
        if self.model is not None:
            s.samples.clear()
        self.activate_matrix(model_from_dict(entry["params"]), selected)

    def new_matrix(self):
        if self.confirm_change():
            self.remember_session()
            self.activate_matrix(None)
            self.sidebar.matrix_name.setFocus()

    def import_matrix(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入基体参数（SI）", "", "基体参数 (*.json)")
        if path:
            model = model_from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))
            if self.confirm_change():
                self.remember_session()
                self.activate_matrix(model)

    def remember_session(self, *, save_to_library=False):
        if not save_to_library and (self.temporary_example or not self.selected_id):
            return
        s = self.sidebar
        try:
            model = s.read_model()
        except ValueError:
            if save_to_library or self.model is None:
                raise
            model = self.model
        prefs = self.preferences()
        # Preserve the last usable ranges if the window closes during an edit.
        for validate, field, default in ((self.chart.options, "temperatures", ["100", "800", "300"]),
                                         (s._temperature_range, "fit_range", ["2", "800"])):
            try:
                validate()
            except ValueError:
                prefs[field] = self.settings["preferences"].get(field, default)
        selected = self.selected_id or str(uuid4())
        self.settings = self.store.save_session(selected, asdict(model), prefs, save_to_library=save_to_library)
        self.selected_id = selected

    def save_matrix(self):
        self.remember_session(save_to_library=True)
        self.temporary_example = False
        self.save_matrix_button.setText("保存为我的基体")
        self.populate_library()
        self.refresh()
        self.sidebar.initial_settings = self.sidebar.settings_snapshot()
        self.set_status("已保存到我的基体库")

    def closeEvent(self, event):
        try:
            self.remember_session()
        except (ValueError, OSError) as exc:
            answer = QMessageBox.question(self, "本地配置保存失败", f"{exc}\n仍要退出？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        super().closeEvent(event)

    def guarded(self, action):
        try:
            return action()
        except Exception as exc:
            self.sidebar.show_error(exc)
            return None

    def mark_pending(self):
        self.sync_actions()
        self.dirty = True
        self.sidebar.set_pending(True)
        self.chart.pending.show()

    def load_example(self):
        if not self.confirm_change(replacing_samples=True):
            return
        self.remember_session()
        s = self.sidebar
        model = Model("Synthetic Matrix A", vl=4200., vt=2400., volume=24e-30,
                      mass=60*AMU, atoms=2, gamma=1.6)
        t = np.linspace(300., 600., 16)
        s.samples.clear()
        self.activate_matrix(model, example=True)
        k = conductivity(replace(self.model, disorder=.04), t, ("U", "N", "PD"))
        with QSignalBlocker(s):
            s.add_samples([Sample("Synthetic A", t, k)])
            s.stage_mech.setCurrentText("PD")
            s.fit_lo.setText("300")
            s.fit_hi.setText("600")
            s.pages.set_index(2)
        self.chart.temp_min.setText("280")
        self.chart.temp_max.setText("620")
        self.refresh()
        self.set_status("临时合成示例 · 点击“拟合并保存此步”反演点缺陷 Γ")

    def _change_page(self, *_):
        if self.data is not None:
            self.draw()

    def draw(self):
        s = self.sidebar
        self.chart.render(self.model,self.data,s.samples,s.history,s.pages.index()==2,
                          s.selected_sample_name())

    def refresh(self):
        s = self.sidebar
        try:
            model = s.read_model()
            temperature,st,mode = self.chart.options()
            data = curves(model,s.combinations(),temperature,st,mode)
            self.model,self.data = model,data
            self.chart_pages.setCurrentWidget(self.chart)
            self.draw()
        except Exception:
            self.mark_pending()
            raise
        self.sync_actions()
        self.dirty = False
        self.sidebar.set_pending(False)
        self.chart.pending.hide()
        self.sidebar._highlight(None)
        self.set_status(f"{len(data.combos)} 组模型   ·   {len(s.samples)} 个样品   ·   {len(s.history)} 个拟合步骤")
        s.parameter_summary.setText(f"{model.name}   ·   截止温度 {model.cutoff:.2f} K")
        self.model_status.setText(("临时合成示例 · " if self.temporary_example else "") + model.name)

    def export(self,path):
        # Use the same numerical snapshot for screen and workbook.
        self.refresh()
        s,c = self.sidebar,self.chart
        extra = [("Display temperature min (K)",float(c.temp_min.text())),
                 ("Display temperature max (K)",float(c.temp_max.text())),
                 ("Log axes",c.log_box.isChecked()),("Reference overlay",c.refs_box.isChecked())]
        for name,(low,high,alpha) in s.power_results.items():
            extra.append((f"{name} · α ({low:g}–{high:g} K)",alpha))
        if s.site_info:
            text,epsilon,bonds,gm,gs = s.site_info
            from math import isclose
            if isclose(gm+gs,self.model.disorder,rel_tol=1e-12):
                extra.extend([("Composition (site,count,fraction,u,Å)",text),("ε",float(epsilon)),
                              ("Vacancy −2",bonds),("ΓM",gm),("ΓS",gs)])
        export_excel(path,self.model,self.data,s.samples,s.history,s.grain_unit.currentText(),extra)

    def choose_workbook(self):
        path,_ = QFileDialog.getSaveFileName(self,"导出 Excel","AprDC.xlsx","Excel 工作簿 (*.xlsx)",
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            dest = Path(path)
            if not dest.suffix:
                dest = dest.with_suffix(".xlsx")
            self.export(dest)
            self.file_saved(dest)

    def choose_image(self,extension,dpi):
        dest,_ = QFileDialog.getSaveFileName(self,"导出当前视图",f"AprDC_{self.chart.view}.{extension}",
                                              f"{extension.upper()} (*.{extension})")
        if dest:
            path = Path(dest)
            if not path.suffix:
                path = path.with_suffix("."+extension)
            if self.dirty:
                self.refresh()
            self.chart.save(path,dpi)
            self.file_saved(path)

    def copy_curves(self):
        if self.dirty:
            self.refresh()
        QApplication.clipboard().setText(self.chart.curves_tsv())
        self.set_status("当前曲线数据已复制，可直接粘贴到 Origin")

    def set_status(self, message):
        self.status.setText(message)
        self.open_file.hide()
        self.open_folder.hide()

    def file_saved(self, path):
        self.last_file = Path(path).resolve()
        self.status.setText(f"已保存 · {self.last_file.name}")
        for btn in (self.open_file, self.open_folder):
            btn.setToolTip(str(self.last_file if btn is self.open_file else self.last_file.parent))
            btn.show()

    def open_result(self, directory):
        path = self.last_file.parent if directory else self.last_file
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            raise ValueError("无法打开导出位置，请检查文件是否已移动或删除。")


def main():
    qt = application()
    window = App()
    if sys.argv[1:2] == ["--capture"] and qt.platformName() == "offscreen":
        window.resize(1360,830)
    window.show()
    if len(sys.argv)==3 and sys.argv[1] in ("--self-test","--capture"):
        from tests.qt_probe import run_probe
        def verify():
            try:
                run_probe(window,sys.argv[1],Path(sys.argv[2]))
            except Exception:
                import traceback
                error_file = Path(sys.argv[2]).with_suffix(".error.txt")
                error_file.write_text(traceback.format_exc(),encoding="utf-8")
                qt.exit(1)
                return
            qt.quit()
        QTimer.singleShot(0,verify)
    return qt.exec()


if __name__=="__main__":
    sys.exit(main())
