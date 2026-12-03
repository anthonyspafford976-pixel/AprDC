"""PySide6 model controls, experimental samples and bounded fitting."""
from dataclasses import MISSING, replace
import csv
import io
from math import isfinite
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)
from dc_core.constants import AMU
from dc_core.fitting import PARAMETERS, fit, power_law
from dc_core.scattering import sublattice_disorder
from dc_core.types import ACOUSTIC, FULL, ORDER, Model
from excel_io import FIELDS, display_field, parameter_rows, parse_rows
from ui_helpers import (InputIssue, TEMPLATE_SHEETS, error_copy, error_dialog, pending_badge,
                        preview_sources, save_template, text_rows, plain_name, SampleCheck)
from ui_theme import Segmented, icon

MECH = dict(zip(ORDER, ("倒逆","正常","晶界","点缺陷","位错核心","位错应变","纳米析出相","层错","局域共振","电–声子","四声子")))
DEFAULT_BOUNDS = {
    "gamma":(.5,5), "beta":(.01,20), "grain":(.01,100), "specularity":(0,.99),
    "disorder":(.00001,1), "dislocations":(1e6,1e13), "burgers":(.5,20),
    "radius":(.2,100), "particles":(1e16,1e24), "contrast":(.001,2), "faults":(1e3,1e9),
    "resonance":(1e30,1e39), "omega0":(1e11,2e13), "width":(1e9,1e13),
    "band_mass":(.01,5), "potential":(.1,50), "fermi":(-.5,1), "four":(1e-25,1e-17),
}
FIT_LABELS = dict(zip(PARAMETERS, ("γ","β","粒径 d","反射率 p","点缺陷 Γ","位错 ND","BD","半径 R",
                                   "数密度 Np","ΔD/ρ","NSF","Cres","ω0","Γres","能谷质量","形变势 Ξ","EF","B4p")))


def label(text,role=None,wrap=False):
    widget = QLabel(plain_name(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role",role)
    widget.setWordWrap(wrap)
    return widget


def selector(values):
    widget = QComboBox()
    widget.addItems(values)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    return widget


def number(value=""):
    edit = QLineEdit(value)
    edit.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return edit


def button(title,action,role="secondary",image=None):
    widget = QPushButton(title)
    widget.setProperty("role",role)
    if image:
        widget.setIcon(icon(image,16))
    widget.clicked.connect(lambda checked=False: action())
    return widget


def row(layout,*widgets):
    line = QHBoxLayout()
    line.setSpacing(7)
    for widget in widgets:
        line.addWidget(widget)
    layout.addLayout(line)


class Section(QWidget):
    def __init__(self,title,opened=True):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(4)
        self.header = QPushButton(title)
        self.header.setProperty("role","group")
        self.header.setCheckable(True)
        layout.addWidget(self.header)
        self.body = QWidget()
        self.form = QVBoxLayout(self.body)
        self.form.setContentsMargins(2,4,2,6)
        self.form.setSpacing(7)
        layout.addWidget(self.body)
        self.header.toggled.connect(self._toggle)
        self.header.setChecked(opened)
        self._toggle(opened)

    def _toggle(self,opened):
        self.header.setIcon(icon("chevron-down" if opened else "chevron-right",13))
        self.body.setVisible(opened)


class Sidebar(QFrame):
    changed = Signal()
    edited = Signal()
    fileSaved = Signal(str)
    exampleRequested = Signal()
    tabChanged = Signal(int)
    statusMessage = Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.model = None
        self.samples,self.history = [],[]
        self.power_results = {}
        self.site_info = None
        self.inputs,self.active,self.fit_vars,self.fit_units = {},{},{},{}
        self.sample_checks = []
        self._ranges = []
        self._dialogs = set()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        self.material = selector(())
        self.material.setPlaceholderText("我的基体库")
        self.material.setAccessibleName("基体材料")
        self.pages = Segmented(["参数","样品","拟合"])
        outer.addWidget(self.pages)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack,1)
        self._make_parameters(self._scroll_page())
        self._make_samples(self._scroll_page())
        self._make_fit(self._scroll_page())
        self.pages.changed.connect(self.stack.setCurrentIndex)
        self.pages.changed.connect(self.tabChanged.emit)
        self.pending = pending_badge()
        self.update_area = QFrame()
        self.update_area.setProperty("role", "card")
        actions = QHBoxLayout(self.update_area)
        actions.setContentsMargins(12, 10, 12, 10)
        self.update_button = button("更新计算", self.changed.emit, "primary")
        actions.addWidget(self.update_button, 1)
        actions.addWidget(self.pending)
        self.fit_button = button("拟合并保存此步", lambda: self.guard(self.run_fit), "primary")
        actions.addWidget(self.fit_button, 1)
        outer.addWidget(self.update_area)
        self.fit_button.hide()
        self.pages.changed.connect(lambda page: self.update_area.setVisible(page != 1))
        self.pages.changed.connect(lambda page: self.update_button.setVisible(page == 0))
        self.pages.changed.connect(lambda page: self.pending.setVisible(page == 0 and self._pending_update))
        self._pending_update = False
        self.pages.changed.connect(lambda page: self.fit_button.setVisible(page == 2))
        for edit in self.findChildren(QLineEdit):
            edit.textChanged.connect(lambda *_: self.edited.emit())
            edit.returnPressed.connect(self.changed.emit)
        for box in (self.convention, self.cds):
            box.currentIndexChanged.connect(lambda *_: self.edited.emit())
        self.ir.toggled.connect(lambda *_: self.edited.emit())
        self._invalid = None
        self.reset_form(None)

    def _scroll_page(self):
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.viewport().setAutoFillBackground(False)
        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setProperty("role", "card")
        column.addWidget(card)
        column.addStretch()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(9)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(panel)
        self.stack.addWidget(scroll)
        return layout

    def _make_parameters(self,layout):
        self.parameter_summary = label("", "muted")
        row(layout, self.parameter_summary, button("核对 SI", lambda: self.guard(self.show_si)))
        self.matrix_name = QLineEdit()
        self.matrix_name.setAccessibleName("基体名称")
        self.matrix_name.setPlaceholderText("输入基体名称")
        row(layout, label("名称"), self.matrix_name)
        layout.addWidget(label("散射机制", "section"))
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        grid.setHorizontalSpacing(8)
        layout.addLayout(grid)
        for i, key in enumerate(ORDER):
            grid.addWidget(self._mechanism(key), i // 2, i % 2)
        self.active["U"].setEnabled(False)
        layout.addWidget(label("基体物理量", "section"))
        self._field_rows(layout, ("vl", "vt", "volume", "mass", "atoms", "gamma", "beta"))
        self.conventions_section = Section("截止口径与 Ioffe–Regel 截断", False)
        layout.addWidget(self.conventions_section)
        content = self.conventions_section.form
        self.convention = selector((ACOUSTIC,FULL))
        self.convention.setAccessibleName("截止温度及倒逆散射口径")
        content.addWidget(self.convention)
        self.cds = selector(("0.6","0.06"))
        self.cds.setFixedWidth(80)
        self.cds.setToolTip("0.6 · Kim 2015\n0.06 · Klemens 1955")
        self.ir = QCheckBox("Ioffe–Regel 截断")
        row(content,label("位错 CDS"),self.cds,self.ir)
        self.defect_section = Section("缺陷参数",False)
        layout.addWidget(self.defect_section)
        self._field_rows(self.defect_section.form,("grain","specularity","disorder","dislocations","burgers",
                                                  "radius","particles","contrast","faults","lattice"))
        self.defect_section.form.addWidget(button("由子晶格计算 Γ",lambda: self.guard(self.composition)))
        self.extra_section = Section("扩展散射",False)
        layout.addWidget(self.extra_section)
        for key,names in (("Res",("resonance","omega0","width")),("E",("band_mass","potential","fermi")),("4p",("four",))):
            self.extra_section.form.addWidget(label(MECH[key], "section"))
            self._field_rows(self.extra_section.form,names)

    def _mechanism(self,key):
        switch = QCheckBox(f"{key}  {MECH[key]}")
        self.active[key] = switch
        switch.clicked.connect(lambda checked=False: self.changed.emit())
        return switch

    def _field_rows(self,layout,keys):
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0,1)
        layout.addLayout(grid)
        for i,key in enumerate(keys):
            title,unit,_,_ = FIELDS[key]
            edit = number()
            edit.setObjectName("input_"+key)
            edit.setAccessibleName(title)
            edit.setFixedWidth(102)
            self.inputs[key] = edit
            grid.addWidget(label(title),i,0)
            grid.addWidget(edit,i,1)
            if key=="grain":
                self.grain_unit = selector(("μm","nm"))
                self.grain_unit.setFixedWidth(75)
                self.grain_unit.currentTextChanged.connect(self._grain_changed)
                grid.addWidget(self.grain_unit,i,2)
            else:
                suffix = label("" if unit=="1" else unit,"unit")
                suffix.setMinimumWidth(45)
                grid.addWidget(suffix,i,2)

    def _make_samples(self,layout):
        self.import_mode = 0
        self.import_unit = "S/m"
        layout.addWidget(label("样品列表", "section"))
        self.empty_hint = button("载入通用合成示例", self.exampleRequested.emit)
        self.empty_hint.setToolTip("使用模型公式生成一组合成样品，进入临时示例会话")
        layout.addWidget(self.empty_hint)
        self.sample_rows = QVBoxLayout()
        self.sample_rows.setSpacing(0)
        layout.addLayout(self.sample_rows)
        self.power_section = Section("幂律分析", False)
        layout.addWidget(self.power_section)
        layout = self.power_section.form
        self.sample_select = selector(())
        self.sample_select.setAccessibleName("幂律分析样品")
        layout.addWidget(self.sample_select)
        self._range_row(layout)
        layout.addWidget(button("计算幂律指数 α",lambda: self.guard(self.show_alpha)))
        self.alpha = label("","muted",True)
        layout.addWidget(self.alpha)

    def _range_row(self,layout):
        low,high = number("2"),number("800")
        low.setAccessibleName("拟合温度下限")
        high.setAccessibleName("拟合温度上限")
        low.setMaximumWidth(73)
        high.setMaximumWidth(73)
        row(layout,label("温区"),low,label("–","unit"),high,label("K","unit"))
        self._ranges.append((low,high))
        return low,high

    def _make_fit(self,layout):
        layout.addWidget(label("拟合样品","section"))
        self.fit_select = selector(())
        self.fit_select.setAccessibleName("拟合样品")
        for box in (self.sample_select, self.fit_select):
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(8)
        layout.addWidget(self.fit_select)
        self.sample_select.currentIndexChanged.connect(lambda index: self._select_sample(self.fit_select, index))
        self.fit_select.currentIndexChanged.connect(lambda index: self._select_sample(self.sample_select, index))
        self.fit_mode = Segmented(["逐级锁定","联合拟合"])
        layout.addWidget(self.fit_mode)
        stage_row = QWidget()
        line = QHBoxLayout(stage_row)
        line.setContentsMargins(0,0,0,0)
        line.addWidget(label("本步机制"))
        self.stage_mech = selector(ORDER[1:])
        line.addWidget(self.stage_mech)
        layout.addWidget(stage_row)
        self.fit_mode.changed.connect(lambda idx: stage_row.setVisible(idx==0))
        self.fit_lo,self.fit_hi = self._range_row(layout)
        for a,b in zip(*self._ranges):
            a.textChanged.connect(b.setText)
            b.textChanged.connect(a.setText)
        layout.addWidget(label("自由参数", "section"))
        self.stage_parameter = selector(())
        self.stage_parameter.setAccessibleName("本步自由参数")
        layout.addWidget(self.stage_parameter)
        self.joint_parameters = QWidget()
        choices = QGridLayout(self.joint_parameters)
        choices.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.joint_parameters)
        self.bounds_section = Section("调整范围", False)
        layout.addWidget(self.bounds_section)
        self.bound_labels = {}
        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        self.bounds_section.form.addLayout(grid)
        for col, title in enumerate(("参数", "下限", "上限", "单位")):
            grid.addWidget(label(title, "muted"), 0, col)
        for i, key in enumerate(PARAMETERS):
            selected = QCheckBox(FIT_LABELS[key])
            selected.setToolTip(FIELDS[key][0])
            choices.addWidget(selected, i // 2, i % 2)
            lo, hi = number(), number()
            for edge, edit in (("下限", lo), ("上限", hi)):
                edit.setAccessibleName(f"{FIELDS[key][0]} {edge}")
                edit.setMinimumWidth(46)
                edit.setMaximumWidth(74)
            self.fit_vars[key] = selected, lo, hi
            unit = FIELDS[key][1]
            self.fit_units[key] = label("" if unit == "1" else unit, "unit")
            self.bound_labels[key] = label(FIT_LABELS[key])
            for col, widget in enumerate((self.bound_labels[key], lo, hi, self.fit_units[key])):
                grid.addWidget(widget, i + 1, col)
            selected.toggled.connect(self._show_bounds)
        self.fit_text = label("", "muted", True)
        layout.addWidget(self.fit_text)
        self.stage_parameter.currentIndexChanged.connect(self._show_bounds)
        self.fit_mode.changed.connect(self._fit_choices)
        self.stage_mech.currentIndexChanged.connect(self._fit_choices)
        for switch in self.active.values():
            switch.toggled.connect(self._fit_choices)

    def _fit_choices(self, *_):
        stage = self.stage_mech.currentText()
        active = {key for key, box in self.active.items() if box.isChecked()}
        previous = self.stage_parameter.currentData()
        with QSignalBlocker(self.stage_parameter):
            self.stage_parameter.clear()
            for key, groups in PARAMETERS.items():
                mechanisms = set(groups.split())
                if stage in mechanisms and not mechanisms.intersection(active - {stage}):
                    self.stage_parameter.addItem(FIT_LABELS[key], key)
            idx = self.stage_parameter.findData(previous)
            if idx >= 0:
                self.stage_parameter.setCurrentIndex(idx)
        staged = self.fit_mode.index() == 0
        self.joint_parameters.setVisible(not staged)
        self.stage_parameter.setVisible(staged)
        self._show_bounds()

    def _free_parameters(self):
        if self.fit_mode.index() == 0:
            key = self.stage_parameter.currentData()
            return [key] if key else []
        return [key for key, (check, _, _) in self.fit_vars.items() if check.isChecked()]

    def _show_bounds(self, *_):
        keys = self._free_parameters()
        for key, (_, lo, hi) in self.fit_vars.items():
            for widget in (self.bound_labels[key], lo, hi, self.fit_units[key]):
                widget.setVisible(key in keys)

    def set_pending(self, pending):
        self._pending_update = pending
        self.pending.setVisible(pending and self.current_page() == 0)

    def current_page(self):
        return self.pages.index()

    def selected_sample_name(self):
        return self.sample_select.currentData() or ""

    def _select_sample(self, other, index):
        with QSignalBlocker(other):
            other.setCurrentIndex(index)
        self._sync_results()
        self.tabChanged.emit(self.current_page())

    def _sync_results(self):
        name = self.selected_sample_name()
        result = self.power_results.get(name)
        self.alpha.setText(f"α = {result[2]:.5g}  ·  {result[0]:g}–{result[1]:g} K" if result else "")
        f = self.latest(name)
        if not f:
            self.fit_text.clear()
            return
        vals = []
        for key in f.parameters:
            _,unit,factor,_ = display_field(key,self.grain_unit.currentText())
            vals.append(f"{FIELDS[key][0]} = {getattr(f.model,key)/factor:.5g}{' '+unit if unit!='1' else ''}")
        self.fit_text.setText(plain_name("已保存   ·   " + "，".join(vals)))

    def guard(self,action):
        try:
            return action()
        except Exception as exc:
            self.show_error(exc)
            return None

    def _highlight(self, widget):
        for field, invalid in ((self._invalid, False), (widget, True)):
            if field is not None:
                field.setProperty("invalid", invalid)
                field.style().unpolish(field)
                field.style().polish(field)
        self._invalid = widget

    def show_error(self, exc):
        field = getattr(exc, "widget", None)
        self._highlight(field)
        if field is not None:
            for index in range(self.stack.count()):
                scroll = self.stack.widget(index)
                if scroll.isAncestorOf(field):
                    self.pages.set_index(index)
                    for section in scroll.findChildren(Section):
                        if section.isAncestorOf(field):
                            section.header.setChecked(True)
                    scroll.ensureWidgetVisible(field)
                    break
        box = error_dialog(QApplication.activeModalWidget() or self, exc)
        if field is not None:
            field.setFocus()
            def focus_field():
                field.window().activateWindow()
                field.setFocus(Qt.FocusReason.OtherFocusReason)
            box.finished.connect(lambda *_: QTimer.singleShot(0, field, focus_field))
        return self._open_dialog(box)

    def _open_dialog(self,dialog):
        self._dialogs.add(dialog)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda *_: self._dialogs.discard(dialog))
        dialog.open()
        return dialog

    def reset_form(self, model):
        """Initialize the parameter controls independently of the sample collection."""
        self.model = model
        self.matrix_name.setText(model.name if model else "")
        self.history.clear()
        self.power_results.clear()
        self.site_info = None
        self._last_grain_unit = "μm"
        with QSignalBlocker(self.grain_unit):
            self.grain_unit.setCurrentText("μm")
        self.fit_units["grain"].setText("μm")
        self.set_inputs(model)
        for key,on in self.active.items():
            on.setChecked(key in ("U","N"))
        for key,(on,lo,hi) in self.fit_vars.items():
            on.setChecked(key=="grain")
            lo.setText(f"{DEFAULT_BOUNDS[key][0]:g}")
            hi.setText(f"{DEFAULT_BOUNDS[key][1]:g}")
        self.import_mode = 0
        self.import_unit = "S/m"
        self.bounds_section.header.setChecked(False)
        self.stage_mech.setCurrentText("B")
        self.fit_mode.set_index(0)
        self.fit_lo.setText("2")
        self.fit_hi.setText("800")
        self.conventions_section.header.setChecked(False)
        self._fit_choices()
        self.stage_parameter.setCurrentIndex(0)
        self.defect_section.header.setChecked(False)
        self.extra_section.header.setChecked(False)
        self.rebuild_samples()
        self.initial_settings = self.settings_snapshot()

    def set_inputs(self,model):
        for key,edit in self.inputs.items():
            scale = display_field(key,self.grain_unit.currentText())[2]
            value = getattr(model, key) if model else Model.__dataclass_fields__[key].default
            edit.setText("" if value is MISSING else f"{value/scale:.16g}")
            edit.setPlaceholderText("必填" if value is MISSING else "")
        self.convention.setCurrentText(model.convention if model else ACOUSTIC)
        self.cds.setCurrentText(str(model.cds) if model else "0.6")
        self.ir.setChecked(model.ir if model else False)

    def _grain_changed(self,new_unit):
        old_unit = self._last_grain_unit
        edits = (self.inputs["grain"],*self.fit_vars["grain"][1:])
        try:
            ratio = display_field("grain",old_unit)[2]/display_field("grain",new_unit)[2]
            values = [float(edit.text())*ratio for edit in edits]
        except ValueError:
            with QSignalBlocker(self.grain_unit):
                self.grain_unit.setCurrentText(old_unit)
            self.statusMessage.emit("请先填写有效的晶粒尺寸与拟合上下限。")
            return
        for edit,value in zip(edits,values):
            edit.setText(f"{value:.14g}")
        self.fit_units["grain"].setText(new_unit)
        self._last_grain_unit = new_unit
        self._sync_results()

    def read_model(self):
        name = self.matrix_name.text().strip()
        if not name:
            raise InputIssue("请输入基体名称。", "在参数页填写名称和基体物理量。", self.matrix_name)
        values = {}
        for key,edit in self.inputs.items():
            try:
                values[key] = float(edit.text())*display_field(key,self.grain_unit.currentText())[2]
            except ValueError as exc:
                raise InputIssue(f"{FIELDS[key][0]} 无法读作数值。","请按右侧单位填写数值。",edit) from exc
        try:
            return Model(name=name, **values,convention=self.convention.currentText(),
                           cds=float(self.cds.currentText()),ir=self.ir.isChecked())
        except ValueError as exc:
            key = str(exc).split()[0]
            key = {"Sound":"vl","Nprim":"atoms","p":"specularity"}.get(key,key)
            raise InputIssue(*error_copy(exc), self.inputs.get(key)) from exc

    def combinations(self):
        enabled = tuple(k for k in ORDER if self.active[k].isChecked())
        first = 2 if "N" in enabled else 1
        return [enabled[:i] for i in range(first,len(enabled)+1)]

    def latest(self,name):
        return next((f for n,f,_,_ in reversed(self.history) if n==name),None)

    def fit_score(self):
        return self.latest(self.selected_sample_name())

    def rebuild_samples(self):
        self.empty_hint.setVisible(not self.samples)
        self.power_section.setVisible(bool(self.samples))
        while self.sample_rows.count():
            old = self.sample_rows.takeAt(0).widget()
            old.setParent(None)
            old.deleteLater()
        self.sample_checks = []
        for sample in self.samples:
            item_row = QWidget()
            item_row.setFixedHeight(34)
            line = QHBoxLayout(item_row)
            line.setContentsMargins(3, 0, 6, 0)
            check = SampleCheck(sample.name)
            line.addWidget(check, 1)
            count = label(f"{len(sample.t)} 点", "muted")
            count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(count)
            check.setChecked(sample.visible)
            def change(checked,item=sample):
                item.visible = checked
                self.changed.emit()
            check.toggled.connect(change)
            self.sample_rows.addWidget(item_row)
            self.sample_checks.append(check)
        names = [s.name for s in self.samples]
        selected = self.selected_sample_name()
        for box in (self.sample_select,self.fit_select):
            with QSignalBlocker(box):
                box.clear()
                for name in names:
                    box.addItem(plain_name(name), name)
                if selected in names:
                    box.setCurrentIndex(names.index(selected))
        self._sync_results()

    def add_samples(self,items):
        names = {s.name for s in self.samples}
        for sample in items:
            base,i = sample.name,2
            while sample.name in names:
                sample.name = f"{base} ({i})"
                i += 1
            names.add(sample.name)
            self.samples.append(sample)
        self.rebuild_samples()
        self.changed.emit()

    def open_samples(self,path=None):
        if path is None:
            path,_ = QFileDialog.getOpenFileName(self,"导入实验数据","","实验数据 (*.xlsx *.csv)")
        if path:
            return self.preview_import(preview_sources(path))

    def preview_import(self, sources, editor=None):
        dialog = QDialog(editor or self)
        dialog.setWindowTitle("确认导入实验数据")
        dialog.resize(620, 380)
        layout = QVBoxLayout(dialog)
        mode = selector(("两列 · T, κL", "四列 · T, κtot, S, σ"))
        mode.setObjectName("importMode")
        mode.setCurrentIndex(self.import_mode)
        unit = selector(("S/m", "S/cm"))
        unit.setAccessibleName("预览电导率单位")
        unit.setCurrentText(self.import_unit)
        unit_label = label("电导率 σ 单位", "notice")
        row(layout, label("列序"), mode, unit_label, unit)
        scope = selector(["全部工作表", *(plain_name(name) for name in sources)])
        if len(sources) > 1:
            row(layout, label("导入范围"), scope)
        else:
            scope.setParent(dialog)
            scope.hide()
        if tuple(sources) == TEMPLATE_SHEETS:
            scope.setCurrentIndex(mode.currentIndex()+1)
            mode.currentIndexChanged.connect(lambda idx: scope.setCurrentIndex(idx + 1))
            scope.currentIndexChanged.connect(lambda idx: mode.setCurrentIndex(idx-1) if idx else None)
        tables = QTabWidget()
        layout.addWidget(tables, 1)
        for title, rows in sources.items():
            table = QTableWidget()
            first = rows[:6]
            table.setRowCount(len(first))
            table.setColumnCount(max((len(r) for r in first), default=0))
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setAlternatingRowColors(True)
            table.horizontalHeader().setMinimumSectionSize(135)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
            for i, record in enumerate(first):
                for j, value in enumerate(record):
                    if value is not None:
                        item = QTableWidgetItem(plain_name(str(value)))
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        table.setItem(i, j, item)
            tables.addTab(table, plain_name(title))
        summary = label("", "muted", True)
        layout.addWidget(summary)
        candidates = []
        def confirm():
            self.import_mode = mode.currentIndex()
            if mode.currentIndex():
                self.import_unit = unit.currentText()
            self.add_samples(candidates)
            self.pages.set_index(1)
            dialog.accept()
            if editor is not None:
                editor.accept()
        ok = button("确认导入", confirm, "primary")
        ok.setObjectName("confirmImport")
        row(layout, button("取消", dialog.reject), ok)

        def preview():
            raw = mode.currentIndex() == 1
            fields = ("T (K)", "κtot (W/m/K)", "S (μV/K)", f"σ ({unit.currentText()})") if raw else ("T (K)", "κL (W/m/K)")
            unit.setVisible(raw)
            unit_label.setVisible(raw)
            candidates.clear()
            problem = ""
            for i, (name, records) in enumerate(sources.items()):
                included = scope.currentIndex() in (0, i+1)
                tables.setTabVisible(i, included)
                if included:
                    table = tables.widget(i)
                    table.setHorizontalHeaderLabels([f"{j//len(fields)+1}组 · {fields[j%len(fields)]}"
                                                     for j in range(table.columnCount())])
                    try:
                        candidates.extend(parse_rows(records, name, raw, unit.currentText()))
                    except ValueError as exc:
                        problem = f"{name} · {error_copy(exc)[0]}"
            summary.setText(problem or "识别到的样品：" + "、".join(f"{plain_name(s.name)}（{len(s.t)} 点）" for s in candidates))
            ok.setEnabled(bool(candidates) and not problem)
        for box in (mode, unit, scope):
            box.currentIndexChanged.connect(preview)
        preview()
        return self._open_dialog(dialog)

    def paste_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("粘贴实验数据")
        dialog.resize(550,400)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("样品名","section"))
        name = QLineEdit(f"样品 {len(self.samples)+1}")
        name.setObjectName("pasteName")
        layout.addWidget(name)
        box = QPlainTextEdit(QApplication.clipboard().text())
        box.setObjectName("pasteData")
        box.setPlaceholderText("粘贴 Excel / Origin 数据；多组样品可在首行给出各组名称。")
        layout.addWidget(box,1)
        def commit():
            self.preview_import({name.text().strip() or "样品": text_rows(box.toPlainText())}, dialog)
        ok = button("预览粘贴内容",lambda: self.guard(commit),"primary")
        ok.setObjectName("pasteApply")
        layout.addWidget(ok,0,Qt.AlignmentFlag.AlignRight)
        return self._open_dialog(dialog)

    def choose_template(self):
        path, _ = QFileDialog.getSaveFileName(self, "另存标准导入模板", "AprDC_样品模板.xlsx", "Excel 工作簿 (*.xlsx)")
        if path:
            dest = Path(path)
            if not dest.suffix:
                dest = dest.with_suffix(".xlsx")
            save_template(dest)
            self.fileSaved.emit(str(dest))

    def settings_snapshot(self):
        return (self.matrix_name.text(), tuple(e.text() for e in self.inputs.values()), self.combinations(),
                self.convention.currentText(), self.cds.currentText(), self.ir.isChecked(),
                self.grain_unit.currentText(), self.fit_mode.index(), self.stage_mech.currentText(),
                self.fit_lo.text(), self.fit_hi.text(), self.stage_parameter.currentData(),
                tuple((on.isChecked(), lo.text(), hi.text()) for on,lo,hi in self.fit_vars.values()))

    def target(self):
        for sample in self.samples:
            if sample.name==self.selected_sample_name():
                return sample
        raise InputIssue("尚未选择实验样品。", "请在样品页导入数据，或载入通用合成示例。", self.fit_select)

    def _numeric(self, edit):
        try:
            value = float(edit.text())
            if not isfinite(value):
                raise ValueError(edit.text())
            return value
        except ValueError as exc:
            raise InputIssue(f"{edit.accessibleName()} 需要填写有限数值。", "可使用小数或科学计数法。", edit) from exc

    def _temperature_range(self):
        low, high = self._numeric(self.fit_lo), self._numeric(self.fit_hi)
        if not 0 < low < high:
            raise InputIssue("温区必须满足 0 < 下限 < 上限。", "请按 K 填写温度范围。", self.fit_lo)
        return low, high

    def show_alpha(self):
        sample = self.target()
        low,high = self._temperature_range()
        alpha = power_law(sample.t,sample.k,low,high)
        self.power_results[sample.name] = (low,high,alpha)
        self._sync_results()
        return alpha

    def run_fit(self):
        sample = self.target()
        model = self.read_model()
        mode = ("A","B")[self.fit_mode.index()]
        bounds = {}
        for key in self._free_parameters():
            _, lo, hi = self.fit_vars[key]
            scale = display_field(key,self.grain_unit.currentText())[2]
            edges = []
            for edit in (lo, hi):
                value = self._numeric(edit)*scale
                try:
                    replace(model, **{key:value})
                except ValueError as exc:
                    raise InputIssue(error_copy(exc)[0], f"请修改{edit.accessibleName()}。", edit) from exc
                edges.append(value)
            if edges[0] >= edges[1]:
                raise InputIssue(f"{FIELDS[key][0]} 的下限必须小于上限。", "请核对该行的上下限和单位。", lo)
            bounds[key] = tuple(edges)
        active = set(self.combinations()[-1])
        prev = self.latest(sample.name)
        if mode=="A":
            stage = self.stage_mech.currentText()
            if not bounds:
                raise InputIssue("该机制没有可单独放开的参数。", "请选择其他本步机制或使用联合拟合。", self.stage_mech)
            if prev and (stage in prev.mechanisms or not set(prev.mechanisms)<=active):
                raise InputIssue("逐级拟合需保留前序机制，且每步新增一种机制。","请核对已启用机制与本步机制。",self.stage_mech)
            if prev:
                if active-{stage}!=set(prev.mechanisms):
                    raise InputIssue("本步仅可添加一种机制。","请核对参数页的机制与上一步拟合结果。",self.stage_mech)
                new_fields = [k for k,groups in PARAMETERS.items() if stage in groups.split()
                              and not set(groups.split()).intersection(prev.mechanisms)]
                if stage=="SF":
                    new_fields.append("lattice")
                model = replace(prev.model,**{k:getattr(model,k) for k in new_fields})
            before = tuple(k for k in ORDER if k in active and k!=stage)
            if set(PARAMETERS[next(iter(bounds))].split()).intersection(before):
                raise InputIssue("此参数也影响已启用的机制。","请选择独立参数或使用联合拟合。",self.fit_vars[next(iter(bounds))][0])
            active.add(stage)
        else:
            if not bounds:
                raise InputIssue("请选择自由参数。", "请勾选至少一个已启用机制的参数。", self.joint_parameters)
            before = self.combinations()[0]
        use = tuple(k for k in ORDER if k in active)
        low,high = self._temperature_range()
        mask = (sample.t>=low)&(sample.t<=high)
        try:
            result = fit(model,use,sample.t[mask],sample.k[mask],bounds,mode,before)
        except ValueError as exc:
            key = str(exc).split()[0].rstrip(":")
            reason, advice = error_copy(exc)
            field = self.fit_vars.get(key, self.fit_vars[next(iter(bounds), "grain")])[0]
            if "温度点" in reason:
                field = self.fit_lo
            raise InputIssue(reason, advice, field) from exc
        self.model = result.model
        self.set_inputs(result.model)
        for key,on in self.active.items():
            on.setChecked(key in use)
        self.history.append((sample.name,result,low,high))
        self._sync_results()
        self.changed.emit()
        return result

    def show_si(self):
        model = self.read_model()
        rows = [*parameter_rows(model,self.grain_unit.currentText()),
                ("口径",model.convention,"","",""),("Ioffe–Regel",model.ir,"","","")]
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{plain_name(model.name)} · 当前 SI 参数")
        dialog.resize(800,580)
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(rows),5)
        table.setObjectName("siTable")
        table.setHorizontalHeaderLabels(["参数","输入","单位","SI 数值","SI 单位"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().hide()
        table.setShowGrid(False)
        for i,values in enumerate(rows):
            for j,value in enumerate(values):
                formatted = "" if value is None else f"{value:.9g}" if isinstance(value,float) else str(value)
                item = QTableWidgetItem(plain_name(formatted))
                item.setToolTip(item.text())
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(i, j, item)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(table)
        return self._open_dialog(dialog)

    def composition(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("子晶格点缺陷")
        dialog.resize(540,360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("每行输入位点名、多重度、占比、质量 (u)、半径 (Å)。同一位点的占比之和为 1，空位质量填 0。","muted",True))
        box = QPlainTextEdit(self.site_info[0] if self.site_info else "")
        box.setPlaceholderText("位点名, 多重度, 占比, 质量 (u), 半径 (Å)")
        box.setObjectName("compositionData")
        layout.addWidget(box)
        eps = number(str(self.site_info[1]) if self.site_info else "0")
        eps.setMaximumWidth(75)
        bonds = QCheckBox("空位 −2 断键修正")
        bonds.setChecked(self.site_info[2] if self.site_info else True)
        row(layout,label("应变权重 ε"),eps,bonds)
        def apply():
            source = box.toPlainText().strip()
            sites = {}
            for idx,parts in enumerate(csv.reader(io.StringIO(source.replace("\t",","))),1):
                if len(parts)!=5:
                    raise ValueError(f"第 {idx} 行需 5 列。")
                site = parts[0].strip()
                n,f,m,r = map(float,parts[1:])
                if site in sites and n!=sites[site][0]:
                    raise ValueError("同一位点的多重度应一致。")
                sites.setdefault(site,(n,[]))[1].append((f,m*AMU,r*1e-10))
            gm,gs = sublattice_disorder(list(sites.values()),float(eps.text()),bonds.isChecked())
            self.inputs["disorder"].setText(f"{gm+gs:.16g}")
            self.site_info = source,eps.text(),bonds.isChecked(),gm,gs
            self.changed.emit()
            dialog.accept()
            self.statusMessage.emit(f"子晶格计算  ·  ΓM = {gm:.7g}    ΓS = {gs:.7g}    Γ = {gm+gs:.7g}")
        layout.addWidget(button("计算并应用 Γ",lambda: self.guard(apply),"primary"),0,Qt.AlignmentFlag.AlignRight)
        return self._open_dialog(dialog)
