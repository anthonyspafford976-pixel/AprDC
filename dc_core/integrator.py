"""Vectorized Gauss–Legendre quadrature. Spectra are densities per rad/s."""
from math import pi
import numpy as np
from numpy.polynomial.legendre import leggauss
from .constants import HBAR, KB
from .scattering import rates

GL64 = leggauss(64)
GL32 = leggauss(32)


def kernel(x):
    x = np.asarray(x, dtype=float)
    result = np.zeros_like(x)
    small = x < 1e-5
    y = x[small]
    result[small] = y*y*(1-y*y/12)
    mid = (~small) & (x <= 700)
    y = x[mid]
    result[mid] = y**4*np.exp(-y)/np.expm1(-y)**2
    return result


def positive(values, what):
    a = np.asarray(values, dtype=float)
    if not a.size or not np.isfinite(a).all() or (a <= 0).any():
        raise ValueError(f"{what} must be positive and finite")
    return a


def mesh(model, enabled):
    stop = model.cutoff*KB/HBAR
    # Extra shoulders resolve narrow resonances and the crossover back to background.
    breaks = {0., stop}
    if "Res" in enabled and model.omega0 < stop:
        center = model.omega0
        breaks.add(center)
        width = model.width
        while width < 4*stop:
            for b in (center-width, center+width):
                if 0 < b < stop:
                    breaks.add(b)
            width *= 8
    bounds = sorted(breaks)
    nodes, weights = GL64
    pairs = [(lo+(nodes+1)*(hi-lo)/2, weights*(hi-lo)/2)
             for lo, hi in zip(bounds, bounds[1:])]
    return tuple(np.concatenate(v) for v in zip(*pairs))


def lifetimes(model, omega, t, enabled):
    terms = rates(model, omega, t, enabled)
    normal = terms.pop("N", 0.)
    resist = sum(terms.values())
    if np.any(np.asarray(resist) <= 0):
        raise ValueError("At least one nonzero resistive process is required")
    total = normal+resist
    tau = 1/total
    if model.ir:
        # Preserve the N:R rate ratio when saturating the total rate.
        tau = np.maximum(tau, pi/omega)
        scale = (1/tau)/total
        return tau, normal/total, resist*scale
    return tau, normal/total, resist


def components(model, temperature, mechanisms=("U", "N")):
    t = positive(temperature, "T")[..., None]
    enabled = frozenset(mechanisms)
    if "U" not in enabled:
        # For modes with only ω³/ω⁴ scattering, Fτ has a divergent integral at zero.
        regular = (("N" in enabled and model.beta>0) or
                   ("B" in enabled and model.specularity<1) or
                   ("DS" in enabled and model.dislocations>0) or
                   ("SF" in enabled and model.faults>0) or
                   ("4p" in enabled and model.four>0) or
                   ("Res" in enabled and model.resonance>0) or
                   ("E" in enabled and model.potential!=0))
        if not regular:
            raise ValueError("This bulk limit has divergent or undefined dc conductivity")
    w, weights = mesh(model, enabled)
    x = w*HBAR/(KB*t)
    dxf = weights*HBAR/(KB*t)*kernel(x)
    tau, fraction, resist = lifetimes(model, w, t, enabled)
    i1 = np.sum(dxf*tau, axis=-1)
    i2 = np.sum(dxf*fraction, axis=-1)
    i3 = np.sum(dxf*fraction*resist, axis=-1)
    corr = i2*np.divide(i2, i3, out=np.zeros_like(i2), where=i3>0)
    pref = KB/(2*pi*pi*model.speed)*(KB*t[..., 0]/HBAR)**3
    return pref*i1, pref*corr


def conductivity(model, temperature, mechanisms=("U", "N")):
    k1, k2 = components(model, temperature, mechanisms)
    return k1+k2


def spectrum(model, temperature, omega, mechanisms=("U", "N"), mode="main"):
    t = float(positive(temperature, "T"))
    w = positive(omega, "ω")
    if mode not in ("main", "resistive"):
        raise ValueError("Unknown spectrum")
    enabled = set(mechanisms)
    if mode == "resistive":
        enabled.discard("N")
    tau, _, _ = lifetimes(model, w, t, enabled)
    x = HBAR*w/(KB*t)
    density = KB/(2*pi*pi*model.speed)*(KB*t/HBAR)**2 * kernel(x)*tau
    return np.where(w <= model.cutoff*KB/HBAR, density, 0.)


def limits(model, temperature):
    """Cahill (1L+2T); Agne normalized effective Debye DOS with mean 0.61 ωD,i."""
    t = positive(temperature, "T")[..., None]
    # u=z² resolves the narrow occupied low-frequency tail at cryogenic T.
    z = (GL32[0]+1)/2
    u = z*z
    weights = GL32[1]*z
    n = 1/model.volume
    cahill = 0.
    diffuson = 0.
    for v, multiplicity in ((model.vl, 1), (model.vt, 2)):
        wd = (6*pi*pi*n)**(1/3)*v
        x = (HBAR*wd/KB)*u/t
        heat = kernel(x)/x**2
        cahill += multiplicity*(pi/6)**(1/3)*KB*n**(2/3)*v*np.sum(weights*u*heat, axis=-1)
        # Normalized per-branch DOS is 3u² du. Effective cutoff fixes its first moment.
        wd_eff = wd*0.61/0.75
        y = x*0.61/0.75
        diffuson += multiplicity*n**(1/3)*KB/pi*wd_eff*np.sum(weights*u**3*kernel(y)/y**2, axis=-1)
    return cahill, diffuson

