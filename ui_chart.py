"""QtAgg plot, figure navigation and 300 K readouts for the AprDC workbench."""
from pathlib import Path
from itertools import zip_longest

import numpy as np
from matplotlib import rcParams
from matplotlib.backend_bases import MouseButton
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from matplotlib.widgets import RectangleSelector
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QHeaderView, QSplitter, QTableWidget, QTableWidgetItem,
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from dc_core.integrator import conductivity, limits
from ui_theme import Segmented, icon
from ui_helpers import pending_badge, plain_name


PALETTE = ("#B67816", "#2B7BBA", "#258970", "#9D6585", "#7C60B8", "#C86432")
INK = "#40392F"
MUTED = "#766F63"
GRID = "#EFE9DC"
K_UNIT = "W m⁻¹ K⁻¹"

rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Segoe UI", "Microsoft YaHei UI", "DejaVu Sans"],
    "svg.fonttype": "none",
    "axes.formatter.use_mathtext": True,
    "legend.frameon": False,
})


def label(text, role):
    widget = QLabel(text)
    widget.setProperty("role", role)
    return widget


def named_button(text, icon_name, tooltip):
    btn = QPushButton(text)
    btn.setProperty("role", "tool")
    btn.setIcon(icon(icon_name))
    btn.setToolTip(tooltip)
    btn.setAccessibleName(tooltip)
    return btn


def number_entry(text, accessible_name, width=58):
    entry = QLineEdit(text)
    entry.setFixedWidth(width)
    entry.setAlignment(Qt.AlignmentFlag.AlignRight)
    entry.setAccessibleName(accessible_name)
    return entry


class ChartPanel(QWidget):
    optionsChanged = Signal()
    edited = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_view = None
        self._selector = None
        self._resetting = False

        regions = QVBoxLayout(self)
        regions.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setHandleWidth(8)
        self.splitter.setChildrenCollapsible(False)
        regions.addWidget(self.splitter)

        plot_card = QFrame()
        plot_card.setProperty("role", "card")
        self.splitter.addWidget(plot_card)
        stack = QVBoxLayout(plot_card)
        stack.setContentsMargins(16, 13, 16, 10)
        stack.setSpacing(8)

        self.control_bar = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        stack.addLayout(self.control_bar)
        controls = QHBoxLayout()
        self.control_bar.addLayout(controls, 1)
        toolbar = QHBoxLayout()
        self.control_bar.addLayout(toolbar)
        toolbar.setSpacing(7)
        toolbar.addStretch()
        self.pending = pending_badge()
        toolbar.addWidget(self.pending)
        self.home_btn = named_button("", "reset", "复位视图 · 显示完整数据范围")
        self.zoom_btn = named_button("", "zoom", "框选放大 · 拖动选取区域")
        self.zoom_btn.setCheckable(True)
        for item in (self.home_btn, self.zoom_btn):
            item.setFixedSize(32, 30)

        self.home_btn.clicked.connect(self.reset_view)
        self.zoom_btn.toggled.connect(self._toggle_zoom)
        self.log_box = QCheckBox("Log-Log")
        self.refs_box = QCheckBox("参考下限")
        self.refs_box.setChecked(True)
        self.log_box.setToolTip("对数坐标；有晶界曲线或实验数据时自动聚焦")
        self.refs_box.setToolTip("叠加 Cahill 与 Agne 参考下限，图例显示 300 K 数值")
        toolbar.addWidget(self.log_box)
        toolbar.addWidget(self.refs_box)
        toolbar.addWidget(self.zoom_btn)
        toolbar.addWidget(self.home_btn)
        self.log_box.toggled.connect(self._changed)
        self.refs_box.toggled.connect(self._changed)

        controls.setSpacing(8)
        self.segments = Segmented(["κL(T)", "频谱"])
        self.segments.setMinimumWidth(180)
        self.segments.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        controls.addWidget(self.segments)
        controls.addSpacing(5)
        self.temperature_controls = QWidget()
        self.spectral_controls = QWidget()
        self.temp_min = number_entry("100", "绘图温区下限 K")
        self.temp_max = number_entry("800", "绘图温区上限 K")
        self.spectral_temp = number_entry("300", "频谱温度 K")
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("主项 κs,1", "main")
        self.mode_combo.addItem("纯阻性 κs,R", "resistive")
        self.mode_combo.setAccessibleName("频谱定义")
        self.mode_combo.currentIndexChanged.connect(self._changed)
        for edit in (self.temp_min, self.temp_max, self.spectral_temp):
            edit.returnPressed.connect(self._changed)
            edit.textChanged.connect(lambda *_: self.edited.emit())
        for box, caption, children in (
            (self.temperature_controls, "温区", (self.temp_min, label("–", "unit"), self.temp_max, label("K", "unit"))),
            (self.spectral_controls, "温度", (self.spectral_temp, label("K", "unit"), self.mode_combo)),
        ):
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)
            box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            row.addWidget(label(caption, "muted"))
            for child in children:
                row.addWidget(child)
            controls.addWidget(box)
        controls.addStretch(1)
        self.spectral_controls.hide()
        self.segments.changed.connect(self._view_changed)

        self.figure = Figure(figsize=(7, 4.4), dpi=100, facecolor="white", layout="constrained")
        self.ax = self.figure.subplots()
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(180, 130)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.canvas.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.canvas.setAccessibleName("Matplotlib 热导率图")
        self.canvas.mpl_connect("button_press_event", self._press)
        self.canvas.mpl_connect("scroll_event", self._scroll)
        self.canvas.mpl_connect("key_press_event", self._key)
        stack.addWidget(self.canvas, 1)

        self.contributions = label("", "muted")
        self.contributions.setWordWrap(True)
        self.contributions.hide()
        stack.addWidget(self.contributions)

        result_card = QFrame()
        result_card.setProperty("role", "card")
        layout = QVBoxLayout(result_card)
        layout.setContentsMargins(14, 10, 14, 12)
        self.result_title = label("计算结果", "section")
        layout.addWidget(self.result_title)
        table = QTableWidget()
        self.results = table
        table.setAccessibleName("结果表")
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setWordWrap(False)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().setDefaultSectionSize(30)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(table)
        self.splitter.addWidget(result_card)
        self.splitter.setSizes([565, 220])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        direction = QBoxLayout.Direction
        self.control_bar.setDirection(direction.TopToBottom if self.width() < 840 else direction.LeftToRight)

    @property
    def view(self):
        return "temperature" if self.segments.index() == 0 else "spectrum"

    def set_view(self, view):
        if view not in ("temperature", "spectrum"):
            raise ValueError("未知绘图视图。")
        self.segments.set_index(0 if view == "temperature" else 1)

    def _view_changed(self, *_):
        spectral = self.view == "spectrum"
        self.temperature_controls.setVisible(not spectral)
        self.spectral_controls.setVisible(spectral)
        self.refs_box.setEnabled(not spectral)
        self._changed()

    def _changed(self, *_):
        if not self._resetting:
            self.optionsChanged.emit()

    def reset_controls(self):
        """Restore chart defaults silently; the host recalculates once after loading."""
        self._resetting = True
        try:
            self.set_view("temperature")
            self.temp_min.setText("100")
            self.temp_max.setText("800")
            self.spectral_temp.setText("300")
            self.mode_combo.setCurrentIndex(0)
            self.log_box.setChecked(False)
            self.refs_box.setChecked(True)
            self.zoom_btn.setChecked(False)
            self._view_changed()
        finally:
            self._resetting = False

    def options(self):
        try:
            low, high, temp = (float(e.text()) for e in (self.temp_min, self.temp_max, self.spectral_temp))
        except ValueError:
            raise ValueError("温区与频谱温度需要填写数值。") from None
        if not (np.isfinite([low, high, temp]).all() and 0 < low < high and temp > 0):
            raise ValueError("绘图温区需满足 0 < Tmin < Tmax，频谱温度需大于零。")
        grid = np.geomspace(low, high, 151) if self.log_box.isChecked() else np.linspace(low, high, 151)
        return grid, temp, self.mode_combo.currentData()

    def render(self, model, data, samples, history, fit_page=False, target_name=""):
        if self._selector is not None:
            self._selector.disconnect_events()
            self._selector = None
        ax = self.ax
        ax.clear()
        ax.set_facecolor("white")
        ax.set_axisbelow(True)
        ax.grid(True, color=GRID, linestyle=(0, (3, 3)), linewidth=0.75)
        ax.spines[["right", "top"]].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color("#DAD2C2")
            ax.spines[side].set_linewidth(0.8)
        ax.tick_params(axis="both", which="major", colors=MUTED, labelsize=9, length=3.5, pad=4)
        ax.tick_params(axis="both", which="minor", colors=MUTED, length=2)
        spectral = self.view == "spectrum"
        x = data.omega / 1e12 if spectral else data.temperature
        series = data.spectral_y if spectral else data.temperature_y
        bounded = []
        for idx, (combo, values) in enumerate(zip(data.combos, series)):
            y = values * 1e12 if spectral else values
            ax.plot(x, y, color=PALETTE[idx % len(PALETTE)], linewidth=1.65,
                    linestyle=("-", "--", "-.", ":")[idx % 4],
                    marker=(None,"o","s","^","D","v","P","X","<",">","h")[idx % 11],
                    markersize=4, markerfacecolor="white", markevery=(idx*2, max(10,len(x)//8)),
                    label="+".join(combo))
            if "B" in combo:
                bounded.append(y)
        fits = {name: fitted for name, fitted, _, _ in history}
        if spectral:
            xlabel = r"Angular frequency  $\omega$  ($10^{12}$ rad s$^{-1}$)"
            tag = r"$\kappa_{s,1}$" if data.mode == "main" else r"$\kappa_{s,R}$"
            ylabel = tag + r"  (W m$^{-1}$ K$^{-1}$ per $10^{12}$ rad s$^{-1}$)"
        else:
            xlabel = "Temperature  (K)"
            ylabel = r"Lattice thermal conductivity  (W m$^{-1}$ K$^{-1}$)"
            if self.refs_box.isChecked():
                reference_labels = [f"{name} ({value:.3f} W/(m·K) @ 300 K)"
                                    for name, value in zip(("Cahill", "Agne"), limits(model, 300.))]
                for name, y, color, ls in zip(reference_labels, data.references,
                                              ("#877B62", "#857691"), ("--", ":")):
                    ax.plot(x, y, color=color, linestyle=ls, linewidth=1.6, label=name)
            for idx, sample in enumerate(samples):
                if not sample.visible:
                    continue
                color = PALETTE[(idx + 2) % len(PALETTE)]
                ax.scatter(sample.t, sample.k, s=22, color=color, edgecolors="white",
                           linewidths=0.5, alpha=0.9, label=sample.name, zorder=4)
                bounded.append(sample.k)
                fitted = fits.get(sample.name)
                if fitted:
                    prediction = conductivity(fitted.model, x, fitted.mechanisms)
                    ax.plot(x, prediction, color=color, linestyle="--", linewidth=1.4,
                            label=f"{sample.name} · 拟合")
                    if "B" in fitted.mechanisms:
                        bounded.append(prediction)
        ax.set_xlabel(xlabel, labelpad=7, fontsize=10, color=INK)
        ax.set_ylabel(ylabel, labelpad=7, fontsize=10, color=INK)
        if self.log_box.isChecked():
            ax.set_xscale("log")
            ax.set_yscale("log")
        else:
            ax.yaxis.set_major_locator(MaxNLocator(nbins=7))
            ax.set_ylim(bottom=0)
        ax.margins(x=0.025)
        self._full_view = ax.get_xlim(), ax.get_ylim()
        # Only visible measured samples and finite-size branches set the focused scale.
        if self.log_box.isChecked() and not spectral and bounded:
            positive = [np.asarray(v)[np.isfinite(v) & (np.asarray(v) > 0)] for v in bounded]
            maxima = [v.max() for v in positive if v.size]
            if maxima:
                upper = 6.0 * max(maxima)
                bottom, top = self._full_view[1]
                if bottom < upper < top:
                    ax.set_ylim(bottom, upper)
        count = len(ax.lines) + len(ax.collections)
        handles, names = ax.get_legend_handles_labels()
        legend_names = [self.fontMetrics().elidedText(plain_name(name), Qt.TextElideMode.ElideRight, 280)
                        for name in names]
        ax.legend(handles, legend_names, loc="best", ncols=(2 if count > 5 else 1),
                  prop={"family": ["Segoe UI", "Microsoft YaHei UI", "DejaVu Sans"], "size": 8.5},
                  labelcolor=INK, handlelength=2.3, columnspacing=1.1, borderaxespad=0.65)
        self._selector = RectangleSelector(
            ax, self._finish_zoom, useblit=True, button=[MouseButton.LEFT],
            spancoords="pixels", minspanx=5, minspany=5, interactive=False,
            props={"facecolor": "#E6A82E", "edgecolor": "#B87A14", "alpha": 0.3},
        )
        self._toggle_zoom(self.zoom_btn.isChecked())
        self._update_results(model, data, fits if fit_page else {})
        base = data.at_t[0]
        items = [f"+{combo[-1]}  {(prev - cur) / base * 100:.2f}%"
                 for combo, prev, cur in zip(data.combos[1:], data.at_t, data.at_t[1:])]
        self.contributions.setText(f"{data.spectral_t:g} K 逐级降幅 / { '+'.join(data.combos[0]) } 基线     " + "     ".join(items))
        self.contributions.setVisible(spectral and bool(items))
        self.canvas.draw_idle()

    def _update_results(self, model, data, fits):
        table = self.results
        if fits:
            self.result_title.setText("拟合结果")
            headers = ("样品", "拟合机制", "RMSE", "R2", "300 K 降幅 (%)")
            rows = [(plain_name(name), "+".join(f.mechanisms), f"{f.rmse:.5g}",
                     "未定义" if f.r2 is None else f"{f.r2:.5f}", f"{f.reduction:.2f}")
                    for name, f in fits.items()]
        else:
            self.result_title.setText("计算结果")
            headers = ("机制组合", "300 K κL (W/(m·K))", "相对本征降幅 (%)")
            baseline = float(conductivity(model, 300., ("U", "N")))
            rows = [("+".join(combo), f"{k:.5g}", f"{100 * (1 - k / baseline):.2f}")
                    for combo, k in zip(data.combos, data.at_300)]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        for i, values in enumerate(rows):
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setToolTip(value)
                table.setItem(i, j, item)

    def reset_view(self, *_):
        """The manual reset exposes the entire data span, including the intrinsic tail."""
        if self._full_view:
            self.ax.set_xlim(*self._full_view[0])
            self.ax.set_ylim(*self._full_view[1])
            self.canvas.draw_idle()

    def _toggle_zoom(self, enabled):
        if self._selector is not None:
            self._selector.set_active(enabled)
        cursor = Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor
        self.canvas.setCursor(cursor)

    def _finish_zoom(self, press, release):
        if not self.zoom_btn.isChecked() or press.dblclick:
            return
        values = (press.xdata, release.xdata, press.ydata, release.ydata)
        if any(v is None or not np.isfinite(v) for v in values):
            return
        left, right = sorted(values[:2])
        low, high = sorted(values[2:])
        if left < right and low < high:
            self.ax.set_xlim(left, right)
            self.ax.set_ylim(low, high)
            self.zoom_btn.setChecked(False)
            self.canvas.draw_idle()

    def _press(self, event):
        if event.inaxes is self.ax and (event.button == MouseButton.RIGHT or event.dblclick):
            self.zoom_btn.setChecked(False)
            self.reset_view()

    def _key(self, event):
        if event.key == "escape":
            self.zoom_btn.setChecked(False)

    def _scroll(self, event):
        if event.inaxes is not self.ax or event.xdata is None or event.ydata is None:
            return
        factor = 1.2 ** (-float(np.clip(event.step, -12, 12)))
        for axis, center, bounds, setter in (
            (self.ax.xaxis, event.xdata, self.ax.get_xlim(), self.ax.set_xlim),
            (self.ax.yaxis, event.ydata, self.ax.get_ylim(), self.ax.set_ylim),
        ):
            # Scale in display coordinates of each axis; this also anchors a log zoom to the cursor.
            transform = axis.get_transform()
            left, mid, right = transform.transform([bounds[0], center, bounds[1]])
            with np.errstate(over="ignore", under="ignore", invalid="ignore"):
                new = transform.inverted().transform([mid+(left-mid)*factor, mid+(right-mid)*factor])
            if np.isfinite(new).all() and new[0] < new[1] and (axis.get_scale() != "log" or new[0] > 0):
                setter(*new)
        self.canvas.draw_idle()

    def save(self, path, dpi=300):
        """Export the current view, preserving the user's zoom rectangle."""
        self.canvas.draw()
        self.figure.savefig(Path(path), dpi=dpi, facecolor="white")

    def curves_tsv(self):
        """Copy the plotted units, visible lines and independent experimental X/Y pairs."""
        spectral = self.view == "spectrum"
        x_title = "ω (10¹² rad/s)" if spectral else "T (K)"
        y_title = (f"{self.mode_combo.currentText()} @ {self.spectral_temp.text()} K "
                   f"[{K_UNIT} / (10¹² rad s⁻¹)]") if spectral else f"κL ({K_UNIT})"
        lines = [line for line in self.ax.lines if line.get_visible()]
        headers = [x_title]
        columns = [lines[0].get_xdata()]
        for line in lines:
            headers.append(f"{line.get_label()} · {y_title}")
            columns.append(line.get_ydata())
        for sample in self.ax.collections:
            if sample.get_visible():
                headers.extend([f"{sample.get_label()} · {x_title}", f"{sample.get_label()} · {y_title}"])
                columns.extend(sample.get_offsets().T)
        rows = ["\t".join(" ".join(h.split()) for h in headers)]
        for values in zip_longest(*columns):
            rows.append("\t".join("" if v is None else f"{v:.16g}" for v in values))
        return "\n".join(rows)
