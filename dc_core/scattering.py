"""Angular-frequency rates (s^-1). N is kept separate from resistive rates."""
from math import pi
import numpy as np
from .constants import KB, HBAR
from .types import ORDER


def sublattice_disorder(sites, epsilon=0.0, broken_bonds=True):
    """sites: (multiplicity, [(fraction, mass_kg, radius_m), ...]); mass=0 is a vacancy."""
    if not sites or not np.isfinite(epsilon) or epsilon < 0:
        raise ValueError("Supply occupied sublattices and nonnegative strain weighting")
    rows = []
    for count, species in sites:
        a = np.asarray(species, dtype=float)
        if not np.isfinite(count) or count <= 0 or a.ndim != 2 or a.shape[1] != 3:
            raise ValueError("Invalid sublattice")
        f, m, r = a.T
        if (not np.isfinite(a).all() or (a < 0).any() or
                not np.isclose(sum(f), 1, atol=1e-8, rtol=0) or f@m <= 0):
            raise ValueError("Each site's occupancies must sum to one and contain mass")
        rows.append((count, f, m, r, f@m, f@r))
    counts = sum(row[0] for row in rows)
    mean_m = sum(row[0]*row[4] for row in rows)/counts
    mean_r = sum(row[0]*row[5] for row in rows)/counts
    if epsilon and mean_r <= 0:
        raise ValueError("Supply atomic radii for strain disorder")
    gm = gs = 0.
    for count, f, m, r, site_mass, site_radius in rows:
        dm = m-site_mass
        if broken_bonds:
            dm = np.where(m == 0, dm-2*mean_m, dm)
        gm += count/counts * (f @ (dm/mean_m)**2)
        if epsilon:
            gs += count/counts * epsilon * (f @ ((r-site_radius)/mean_r)**2)
    return float(gm), float(gs)


def rates(m, omega, temperature, mechanisms):
    enabled = frozenset(mechanisms)
    if not enabled <= set(ORDER):
        raise ValueError("Unknown scattering mechanism")
    v = m.speed
    w = np.asarray(omega, dtype=float)
    t = np.asarray(temperature, dtype=float)
    w2 = w*w
    out = {}
    if enabled & {"U", "N"}:
        bu = m.fu * HBAR*m.gamma**2/(m.mass*v*v*m.cutoff)
        u = bu*w2*t*np.exp(-m.cutoff/(3*t))
        if "U" in enabled:
            out["U"] = u
        if "N" in enabled:
            out["N"] = m.beta*u
    if "B" in enabled:
        out["B"] = (1-m.specularity)/(1+m.specularity)*v/m.grain
    if "PD" in enabled:
        out["PD"] = m.volume*m.disorder/(4*pi*v**3)*w2*w2
    if "DC" in enabled:
        out["DC"] = m.dislocations*m.volume**(4/3)/v**2*w2*w
    if "DS" in enabled:
        nu = m.poisson
        elastic = 0.5 + ((1-2*nu)/(1-nu)*(1+np.sqrt(2)*m.vl/m.vt))**2/24
        out["DS"] = m.cds*m.dislocations*m.burgers**2*m.gamma**2*elastic*w
    if "NP" in enabled:
        geo = 2*pi*m.radius**2
        ray = (4*pi/9)*m.radius**2*m.contrast**2*(w*m.radius/v)**4
        out["NP"] = m.particles*v*geo*(ray/(geo+ray))
    if "SF" in enabled:
        out["SF"] = 0.7*m.lattice**2*m.gamma**2*m.faults/v*w2
    if "Res" in enabled:
        out["Res"] = m.resonance*w2 / (((m.omega0-w)*(m.omega0+w))**2 + (m.width*w)**2)
    if "E" in enabled:
        mass = m.band_mass
        x = HBAR*w/(KB*t)
        # log[(1+exp(a+x))/(1+exp(a))] = log[1+sigmoid(a)expm1(x)].
        a = (m.fermi - (HBAR*w/(2*v) + mass*v)**2/(2*mass))/(KB*t)
        # log(expm1(x)) = x + log(1-exp(-x)), stable even in the degenerate limit.
        with np.errstate(divide="ignore", under="ignore"):
            log_ratio = np.logaddexp(0., -np.logaddexp(0., -a) + x + np.log(-np.expm1(-x)))
        out["E"] = m.potential**2*mass**2*KB*t/(2*pi*m.density*v*HBAR**4)*log_ratio
    if "4p" in enabled:
        out["4p"] = m.four*w2*t*t
    return out

