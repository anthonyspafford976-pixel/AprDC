"""Tabular data and unit conversion at the SI boundary. No Tk dependencies."""
import csv
import io
import os
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from dc_core.constants import AMU, EV, M0

from dc_core.integrator import components, conductivity, limits, spectrum
from dc_core.constants import KB, HBAR

# Label, input unit, factor to SI, SI unit
FIELDS = {
    "vl": ("纵波声速 vL", "m/s", 1, "m/s"), "vt": ("横波声速 vT", "m/s", 1, "m/s"),
    "volume": ("平均单原子体积 V̄", "Å³", 1e-30, "m³"),
    "mass": ("平均单原子质量 M̄", "u", AMU, "kg"),
    "atoms": ("原胞原子数 Nprim", "1", 1, "1"), "gamma": ("Grüneisen γ", "1", 1, "1"),
    "beta": ("N/U 比 β", "1", 1, "1"), "grain": ("晶粒尺寸 d", "μm", 1e-6, "m"),
    "specularity": ("镜面反射率 p", "1", 1, "1"), "disorder": ("点缺陷 Γ", "1", 1, "1"),
    "dislocations": ("位错密度 ND", "cm⁻²", 1e4, "m⁻²"), "burgers": ("柏氏矢量 BD", "Å", 1e-10, "m"),
    "radius": ("析出相半径 R", "nm", 1e-9, "m"), "particles": ("析出相数密度 Np", "m⁻³", 1, "m⁻³"),
    "contrast": ("相对密度差 ΔD/ρ", "1", 1, "1"), "faults": ("面缺陷线密度 NSF", "m⁻¹", 1, "m⁻¹"),
    "lattice": ("层错晶格长度 a", "Å", 1e-10, "m"), "resonance": ("共振强度 Cres", "s⁻³", 1, "s⁻³"),
    "omega0": ("共振角频率 ω₀", "rad/s", 1, "rad/s"), "width": ("共振线宽 Γres", "rad/s", 1, "rad/s"),
    "band_mass": ("单能谷有效质量", "m*/m₀", M0, "kg"), "potential": ("形变势 Ξ", "eV", EV, "J"),
    "fermi": ("带边相对费米能 EF", "eV", EV, "J"), "four": ("四声子 B4p", "s K⁻²", 1, "s K⁻²"),
}
KU = "W m⁻¹ K⁻¹"
WU = "rad s⁻¹"
SU = "W m⁻¹ K⁻¹ (rad s⁻¹)⁻¹"


def display_field(key, grain_unit="μm"):
    if key == "grain" and grain_unit == "nm":
        return (FIELDS[key][0], "nm", 1e-9, "m")
    return FIELDS[key]


def lorenz(seebeck_uv):
    return (1.5+np.exp(-np.abs(seebeck_uv)/116))*1e-8


@dataclass
class Sample:
    name: str
    t: np.ndarray
    k: np.ndarray
    raw: np.ndarray | None = None       # κtot, S (μV/K), σ (S/m)
    visible: bool = True
    sigma_unit: str = "S/m"


def parse_rows(rows, name="样品", raw=False, sigma_unit="S/m"):
    """Repeated T,k or T,kTot,S,sigma groups; optional names row and field headers."""
    rows = [list(row) for row in rows if any(v is not None and str(v).strip() for v in row)]
    if not rows:
        raise ValueError("没有可导入的数据。")
    size = 4 if raw else 2
    if sigma_unit not in ("S/m", "S/cm"):
        raise ValueError("Unknown conductivity unit")
    def blank(v):
        return v is None or str(v).strip() == ""
    width = max(max(i for i,v in enumerate(row) if not blank(v))+1 for row in rows)
    if width % size:
        raise ValueError(f"每个样品需要 {size} 列。请核对导入模式与列数。")
    names = [name if width == size else f"{name} {i+1}" for i in range(width//size)]
    def numeric(v):
        try:
            float(v)
            return True
        except (ValueError, TypeError):
            return False
    headers = 0
    while rows and headers < 3 and not any(numeric(v) for v in rows[0] if not blank(v)):
        row = rows.pop(0)
        for j, old in enumerate(names):
            item = str(row[j*size] or "").strip() if j*size < len(row) else ""
            if headers == 2 and item:
                names[j] = item
            elif "|" in item:
                names[j] = item.split("|")[0].strip() or old
            elif item and item.lower() not in ("t", "temperature", "温度", "k") and not item.lower().startswith(("t ", "t(", "t[", "温度")):
                if headers == 0:
                    names[j] = item
        headers += 1
    groups = [[] for _ in names]
    for number, row in enumerate(rows, headers+1):
        row += [None]*(width-len(row))
        for j, group in enumerate(groups):
            block = row[j*size:(j+1)*size]
            if all(blank(v) for v in block):
                continue
            try:
                values = [float(v) for v in block]
            except (ValueError, TypeError):
                raise ValueError(f"第 {number} 行，{names[j]} 存在空值或非数值。") from None
            if not np.isfinite(values).all() or values[0] <= 0 or values[1] <= 0 or (raw and values[3] < 0):
                raise ValueError(f"第 {number} 行，{names[j]} 的物理量无效。")
            group.append(values)
    samples = []
    for key, group in zip(names, groups):
        if not group:
            raise ValueError(f"{key} 缺少数据。")
        data = np.array(sorted(group, key=lambda row:row[0]), dtype=float)
        t, k = data[:,0], data[:,1]
        original = None
        if raw:
            original = data[:,1:].copy()
            if sigma_unit == "S/cm":
                original[:,2] *= 100
            k = k-lorenz(original[:,1])*original[:,2]*t
            if (k <= 0).any():
                raise ValueError(f"{key} 在 {t[np.where(k<=0)[0][0]]:g} K 剥离后 κL ≤ 0，请核对 σ 单位。")
        samples.append(Sample(key,t,k,original,sigma_unit=sigma_unit))
    return samples


def paste(text, name="样品", raw=False, sigma_unit="S/m"):
    lines = text.strip("\r\n\ufeff")
    sep = "\t" if "\t" in lines else ("," if "," in lines else ";" if ";" in lines else None)
    rows = csv.reader(io.StringIO(lines), delimiter=sep) if sep else [s.split() for s in lines.splitlines()]
    return parse_rows(rows,name,raw,sigma_unit)


def import_file(path, raw=False, sigma_unit="S/m"):
    path = Path(path)
    if path.suffix.lower() == ".csv":
        try:
            s = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            s = path.read_text(encoding="gb18030")
        return paste(s, path.stem, raw, sigma_unit)
    book = load_workbook(path, data_only=True, read_only=True)
    try:
        results = []
        for sheet in book.worksheets:
            matrix = list(sheet.values)
            if any(any(v is not None for v in row) for row in matrix):
                results.extend(parse_rows(matrix,sheet.title,raw,sigma_unit))
        if not results:
            raise ValueError("工作簿没有数据。")
        return results
    finally:
        book.close()


@dataclass
class Curves:
    temperature: np.ndarray
    omega: np.ndarray
    spectral_t: float
    mode: str
    combos: tuple
    temperature_y: list
    spectral_y: list
    references: tuple
    at_t: list
    at_300: list


def curves(model, combos, temperature, spectral_t=300., mode="main"):
    omega = (np.arange(1,502)/501)*(model.cutoff*KB/HBAR)
    return Curves(temperature, omega, spectral_t, mode, tuple(combos),
                  [conductivity(model,temperature,c) for c in combos],
                  [spectrum(model,spectral_t,omega,c,mode) for c in combos],
                  limits(model,temperature), [float(conductivity(model,spectral_t,c)) for c in combos],
                  [float(conductivity(model,300,c)) for c in combos])


def parameter_rows(m, unit="μm"):
    for key in FIELDS:
        label, u, scale, si = display_field(key,unit)
        value = getattr(m,key)
        yield [label, value/scale, u, value, si]
    for label,val,u in (("v_s",m.speed,"m/s"),("θD",m.theta_d,"K"),("θa",m.theta_a,"K"),
                        ("θcut",m.cutoff,"K"),("fU",m.fu,"1"),("CDS",m.cds,"1"),
                        ("ρ",m.density,"kg/m³"),("ν",m.poisson,"1"),
                        ("Vprim",m.volume*m.atoms,"m³")):
        yield [label,None,None,val,u]


def write_table(sheet, columns):
    for row in zip_longest(*columns):
        sheet.append(list(row))
    sheet.freeze_panes = "B4"


def export_excel(path, model, data, samples=(), history=(), grain_unit="μm", extra=()):
    """New workbook only. A same-directory hard link publishes without overwriting."""
    path = Path(path)
    if path.exists():
        raise FileExistsError("目标已存在，请选择新的文件名。")
    book = Workbook()
    book.properties.creator = None
    book.properties.lastModifiedBy = None
    p = book.active
    p.title = "DC_Params"
    p.append(["Parameter","Input","Input unit","SI value","SI unit"])
    for row in parameter_rows(model,grain_unit):
        p.append(row)
    for row in [("Material",model.name),("Convention",model.convention),("Ioffe–Regel",model.ir),
                ("Spectral T (K)",data.spectral_t),("Spectral density",data.mode),
                ("Agne DOS","1L + 2T, effective mean 0.61 ωD,i"),*extra]:
        p.append(list(row))
    p.append(["Enabled scattering", "+".join(data.combos[-1])])
    for sample in samples:
        if sample.raw is not None:
            p.append([sample.name+" · σ input unit",sample.sigma_unit])
    p.append([])
    p.append(["Sample","Mode","Mechanisms","Parameter","Fit value (SI)","Lower (SI)","Upper (SI)",
              "RMSE ("+KU+")","R²","κL at 300 K","Change at 300 K (%)","T start (K)","T end (K)"])
    for sample, f, low, high in history:
        for key,lo,hi in f.bounds:
            p.append([sample,f.mode,"+".join(f.mechanisms),key,getattr(f.model,key),lo,hi,
                      f.rmse,f.r2,f.k300,f.reduction,low,high])
    s = book.create_sheet("DC_Summary")
    s.append(["Combination","T (K)","κL ("+KU+")","κ₁ ("+KU+")","κ₂ ("+KU+")",
              "Δκ from previous ("+KU+")","Δκ / previous (%)","Δκ / initial (%)"])
    for t, k_all in [(300.,data.at_300)]+([] if data.spectral_t==300 else [(data.spectral_t,data.at_t)]):
        prev = k_all[0]
        for c,k in zip(data.combos,k_all):
            one,two = components(model,t,c)
            s.append(["+".join(c),t,k,float(one),float(two),prev-k,100*(prev-k)/prev,100*(prev-k)/k_all[0]])
            prev = k
    def col(title,unit,label,a):
        return [title,unit,label,*a]
    ts = book.create_sheet("DC_kL_T")
    cols = [col("Temperature","K","Model",data.temperature)]
    for c,y in zip(data.combos,data.temperature_y):
        cols.append(col("Lattice thermal conductivity",KU,"+".join(c),y))
    for label,y in zip(("Cahill","Agne (effective Debye DOS)"),data.references):
        cols.append(col("Reference conductivity",KU,label,y))
    for sample in samples:
        latest = next((f for name,f,_,_ in reversed(history) if name==sample.name),None)
        if latest:
            cols.append(col("Fitted κL (model T grid)",KU,sample.name,
                            conductivity(latest.model,data.temperature,latest.mechanisms)))
    # Keep every common-grid Y before the first experimental X for Origin.
    for sample in samples:
        cols.extend([col("Temperature","K",sample.name,sample.t),col("Experimental κL",KU,sample.name,sample.k)])
        if sample.raw is not None:
            for (label,unit),a in zip((("Total conductivity",KU),("Seebeck coefficient","μV/K"),
                                        ("Electrical conductivity","S/m")),sample.raw.T):
                cols.append(col(label,unit,sample.name,a))
            cols.append(col("Lorenz number","W Ω K⁻²",sample.name,lorenz(sample.raw[:,1])))
            if sample.sigma_unit=="S/cm":
                cols.append(col("Electrical conductivity (as entered)","S/cm",sample.name,sample.raw[:,2]/100))
    write_table(ts,cols)
    sp = book.create_sheet("DC_Spectral")
    cols = [col("Angular frequency",WU,f"{data.spectral_t:g} K",data.omega)]
    for c,y in zip(data.combos,data.spectral_y):
        cols.append(col("κs,1" if data.mode=="main" else "κs,R",SU,
                        f"{'+'.join(c)} | {data.spectral_t:g} K",y))
    write_table(sp,cols)
    for sheet in book:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        for cells in sheet.iter_cols():
            for cell in cells:
                if cell.data_type == "f":       # User-provided names are literals.
                    cell.data_type = "s"
            header = cells[:3] if sheet in (ts,sp) else cells[:1]
            for cell in header:
                cell.font = Font(name="Calibri",bold=cell.row==1,color="2E2A24")
                cell.fill = PatternFill("solid",fgColor="FFF4D4" if cell.row==1 else "FCF9F0")
            length = max((len(str(c.value)) for c in cells if c.value is not None),default=10)
            sheet.column_dimensions[get_column_letter(cells[0].column)].width = min(62,max(13,length+3))
    tmp = NamedTemporaryFile(suffix=".xlsx",dir=path.parent,delete=False)
    tmp.close()
    try:
        book.save(tmp.name)
        # Windows rename is atomic and raises FileExistsError; link has the same no-clobber contract on POSIX.
        if os.name == "nt":
            os.rename(tmp.name,path)
        else:
            os.link(tmp.name,path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
        book.close()

