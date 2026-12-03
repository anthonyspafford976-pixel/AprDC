"""Shared presentation helpers for input feedback and experimental data previews."""
import csv
import io
import re
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QMessageBox, QSizePolicy, QStyle, QStyleOptionButton

from excel_io import FIELDS


_PLAIN_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def plain_name(text):
    return text.translate(_PLAIN_DIGITS)


class SampleCheck(QCheckBox):
    def __init__(self, name):
        super().__init__()
        self.name = plain_name(name)
        self.setToolTip(self.name)
        self.setAccessibleName(self.name)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        area = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self)
        self.setText(self.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, area.width()))


def pending_badge():
    badge = QLabel("● 参数已修改，待更新")
    badge.setProperty("role", "notice")
    badge.hide()
    return badge


class InputIssue(ValueError):
    def __init__(self, reason, advice, widget):
        super().__init__(reason)
        self.advice = advice
        self.widget = widget


def error_copy(exc):
    message = str(exc)
    if isinstance(exc, InputIssue):
        return message, exc.advice
    if isinstance(exc, FileExistsError):
        return "目标文件已存在。", "请换一个文件名再保存。"
    if isinstance(exc, OSError):
        return "无法访问所选文件。", "请检查文件路径和读写权限，关闭占用文件的程序后重试。"
    if isinstance(exc, BadZipFile):
        return "无法读取此工作簿。", "请用 Excel 打开原文件，另存为有效的 .xlsx 后重新导入。"
    key, _, rest = message.partition(" ")
    key = key.rstrip(":")
    if key in FIELDS:
        reason = {
            "must be positive": "必须大于零", "must be finite": "必须是有限数值",
            "must be nonnegative": "不能为负数", "has no active mechanism": "对应的散射机制尚未启用",
            "lower bound must be smaller than upper bound": "的下限必须小于上限",
        }.get(rest)
        if reason:
            return FIELDS[key][0] + reason + "。", (
                "请启用对应机制或取消勾选该参数。" if rest == "has no active mechanism"
                else "请核对数值、单位和允许范围后重试。")
    common = {
        "Sound speeds imply a nonpositive bulk modulus": ("声速组合给出的体积模量小于或等于零。", "请核对纵、横波声速，使 vL² > 4vT²/3。"),
        "Nprim must be a positive integer": ("原胞原子数必须是正整数。", "请填写原胞中的原子个数。"),
        "p must lie in [0, 1]": ("镜面反射率 p 超出范围。", "请填写 0 至 1 之间的数值。"),
        "Provide more distinct temperatures than free parameters": ("所选温区内的独立温度点不足。", "请扩大温区或减少自由参数，使不同温度点数多于自由参数数目。"),
        "At least one nonzero resistive process is required": ("当前阻性散射强度为零。", "请核对启用的散射机制和散射参数。"),
        "This bulk limit has divergent or undefined dc conductivity": ("当前体材料极限下热导率发散或无定义。", "请核对阻性散射参数与温区。"),
    }
    if message in common:
        return common[message]
    if re.search(r"[\u4e00-\u9fff]", message):
        return message, "请核对所选数据、单位及参数后重试。"
    return "当前操作未能完成。", "请检查输入数据与操作设置。可展开技术详情查看具体原因。"


def error_dialog(parent, exc):
    reason, advice = error_copy(exc)
    box = QMessageBox(parent)
    box.setWindowTitle("操作未完成")
    box.setIcon(QMessageBox.Icon.Warning)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(reason)
    box.setInformativeText(advice)
    detail = exc.__cause__ or exc
    box.setDetailedText(f"{type(detail).__name__}: {detail}")
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.button(QMessageBox.StandardButton.Ok).setText("确定")
    # Qt's native detail toggle uses the platform language.
    for btn in box.buttons():
        if box.buttonRole(btn) == QMessageBox.ButtonRole.ActionRole:
            btn.setText("技术详情")
            btn.clicked.connect(lambda checked=False, b=btn: b.setText("技术详情"))
    return box


def text_rows(text):
    lines = text.strip("\r\n\ufeff")
    delimiter = next((s for s in ("\t", ",", ";") if s in lines), None)
    if delimiter:
        return list(csv.reader(io.StringIO(lines), delimiter=delimiter))
    return [s.split() for s in lines.splitlines()]


def preview_sources(path):
    """Snapshot once so confirmation always applies to the rows on screen."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = path.read_text(encoding="gb18030")
        return {path.stem: text_rows(text)}
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = {}
        for sheet in book.worksheets:
            rows = list(sheet.values)
            if any(any(v is not None for v in row) for row in rows):
                sheets[sheet.title] = rows
        if not sheets:
            raise ValueError("工作簿没有数据。")
        return sheets
    finally:
        book.close()


TEMPLATE_SHEETS = ("两列样品", "四列样品")


def save_template(path):
    book = Workbook()
    book.properties.creator = book.properties.lastModifiedBy = None
    simple = book.active
    simple.title = TEMPLATE_SHEETS[0]
    raw = book.create_sheet(TEMPLATE_SHEETS[1])
    for sheet, headers, units, values in (
        (simple, ("T", "κL"), ("K", "W m⁻¹ K⁻¹"), [(300, 1.6), (350, 1.4), (400, 1.2)]),
        (raw, ("T", "κtot", "S", "σ"), ("K", "W m⁻¹ K⁻¹", "μV/K", "S/m"),
         [(300, 2.1, -180, 80000), (350, 1.9, -190, 75000), (400, 1.8, -200, 70000)]),
    ):
        sheet.append(headers)
        sheet.append(units)
        for record in values:
            sheet.append(record)
        sheet.freeze_panes = "A3"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="4B3820")
            cell.fill = PatternFill("solid", fgColor="F8DA98")
            sheet.column_dimensions[get_column_letter(cell.column)].width = 19
    with io.BytesIO() as buffer:
        book.save(buffer)
        payload = buffer.getvalue()
    book.close()
    dest = QSaveFile(str(path))
    if not dest.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(dest.errorString())
    if dest.write(payload) != len(payload) or not dest.commit():
        raise OSError(dest.errorString())
