"""Bounded fits use SI inputs, absolute κ residuals and explicit stage histories."""
from dataclasses import dataclass, replace
import numpy as np
from scipy.optimize import minimize_scalar, least_squares
from .integrator import conductivity, positive

PARAMETERS = {
    "gamma": "U", "beta": "N", "grain": "B", "specularity": "B", "disorder": "PD",
    "dislocations": "DC DS", "burgers": "DS", "radius": "NP", "particles": "NP",
    "contrast": "NP", "faults": "SF", "resonance": "Res", "omega0": "Res", "width": "Res",
    "band_mass": "E", "potential": "E", "fermi": "E", "four": "4p",
}

@dataclass(frozen=True)
class Fit:
    model: object
    mechanisms: tuple
    parameters: tuple
    rmse: float
    r2: float | None
    reduction: float
    k300: float
    mode: str
    bounds: tuple


def _data(t, y, count):
    t = positive(t, "T")
    y = positive(y, "κL")
    if t.ndim != 1 or y.shape != t.shape or np.unique(t).size <= count:
        raise ValueError("Provide more distinct temperatures than free parameters")
    return t, y


def power_law(t, y, low, high):
    t, y = _data(t, y, 1)
    use = (t >= low) & (t <= high)
    t, y = _data(t[use], y[use], 1)
    slope, _ = np.polyfit(np.log(t), np.log(y), 1)
    return -float(slope)


def fit(model, mechanisms, t, y, bounds, mode="A", previous=None):
    keys = tuple(bounds)
    if mode not in ("A", "B") or not keys or (mode == "A" and len(keys) != 1):
        raise ValueError("模式 A 每步只选一个参数；模式 B 至少选一个参数。")
    t, y = _data(t, y, len(keys))
    scales = []
    for key in keys:
        if key not in PARAMETERS or not set(PARAMETERS[key].split()).intersection(mechanisms):
            raise ValueError(f"{key} has no active mechanism")
        lo, hi = bounds[key]
        if not np.isfinite([lo, hi]).all() or lo >= hi:
            raise ValueError(f"{key}: lower bound must be smaller than upper bound")
        replace(model, **{key:lo})
        replace(model, **{key:hi})
        # Normalize all dimensions to [0,1]; broad positive intervals use log10.
        # A shifted logarithm keeps an exact zero bound reachable.
        shift = hi*1e-6 if lo==0 and 0<=getattr(model,key)<=hi/100 else 0.
        log = lo+shift>0 and (hi+shift)/(lo+shift)>=10
        scales.append((lo, hi, shift, log))

    def decode(z):
        values = {}
        for key, q, (lo, hi, shift, log) in zip(keys, z, scales):
            if log:
                values[key] = (lo+shift)*10**(q*np.log10((hi+shift)/(lo+shift)))-shift
            else:
                values[key] = lo+q*(hi-lo)
            values[key] = float(np.clip(values[key], lo, hi))
        return replace(model, **values)

    def residual(z):
        return conductivity(decode(z), t, mechanisms)-y

    if mode == "A":
        def loss(q):
            r = residual([q])
            return r@r
        grid = np.linspace(0, 1, 41)
        best = int(np.argmin([loss(q) for q in grid]))
        sol = minimize_scalar(loss, bounds=(grid[max(0, best-1)], grid[min(40, best+1)]),
                              method="bounded", options={"xatol":1e-11})
        result = decode([min((sol.x, grid[best]), key=loss)])
    else:
        start = []
        for key, (lo, hi, shift, log) in zip(keys, scales):
            val = np.clip(getattr(model, key), lo, hi)
            q = np.log10((val+shift)/(lo+shift))/np.log10((hi+shift)/(lo+shift)) if log else (val-lo)/(hi-lo)
            start.append(np.clip(q, 0.01, 0.99))
        sol = least_squares(residual, start, bounds=(0., 1.), max_nfev=800)
        if not sol.success:
            raise ValueError(sol.message)
        if np.linalg.matrix_rank(sol.jac) < len(keys):
            raise ValueError("数据无法区分所选参数，请固定其中一个参数。")
        result = decode(sol.x)
    if mode == "A" and np.allclose(loss(0), loss(1), rtol=1e-13, atol=0) and np.allclose(loss(.5), loss(0), rtol=1e-13, atol=0):
        raise ValueError("当前温区内拟合参数对结果无可辨识影响。")
    diff = conductivity(result, t, mechanisms)-y
    sst = np.sum((y-y.mean())**2)
    before = conductivity(model, 300, previous if previous is not None else mechanisms)
    after = conductivity(result, 300, mechanisms)
    return Fit(result, tuple(mechanisms), keys, float(np.sqrt(np.mean(diff**2))),
               float(1-diff@diff/sst) if sst else None, float(100*(1-after/before)),
               float(after), mode, tuple((key, *bounds[key]) for key in keys))

