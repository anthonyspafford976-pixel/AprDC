"""Immutable model inputs. Length, mass, energy and angular frequency are SI."""
from dataclasses import dataclass, fields
from math import isfinite, pi

from .constants import HBAR, KB, M0, EV

ORDER = ("U", "N", "B", "PD", "DC", "DS", "NP", "SF", "Res", "E", "4p")
ACOUSTIC = "θa · Morelli–Slack"
FULL = "θD · Slack–Kim"

@dataclass(frozen=True)
class Model:
    name: str
    vl: float
    vt: float
    volume: float                    # volume per atom, not per primitive cell
    mass: float                      # mass per atom
    atoms: int                       # atoms per primitive cell
    gamma: float
    beta: float = 1.0
    grain: float = 1e-6
    specularity: float = 0.0
    disorder: float = 0.01
    dislocations: float = 1e14
    burgers: float = 4.4e-10
    radius: float = 5e-9
    particles: float = 1e22
    contrast: float = 0.2
    faults: float = 1e6
    lattice: float = 4.4e-10
    resonance: float = 1e35          # s^-3
    omega0: float = 4e12
    width: float = 2e11
    band_mass: float = 0.2*M0
    potential: float = 10*EV
    fermi: float = 0.05*EV
    four: float = 1e-22              # s K^-2
    convention: str = ACOUSTIC
    cds: float = 0.6
    ir: bool = False

    def __post_init__(self):
        for f in fields(self):
            if f.name not in ("name", "convention", "ir") and not isfinite(getattr(self, f.name)):
                raise ValueError(f"{f.name} must be finite")
        for key in ("vt", "vl", "volume", "mass", "gamma", "grain", "burgers", "radius",
                    "lattice", "width", "omega0", "band_mass"):
            if getattr(self, key) <= 0:
                raise ValueError(f"{key} must be positive")
        for key in ("beta", "disorder", "dislocations", "particles", "faults", "resonance", "four"):
            if getattr(self, key) < 0:
                raise ValueError(f"{key} must be nonnegative")
        if self.vl**2 <= 4*self.vt**2/3:
            raise ValueError("Sound speeds imply a nonpositive bulk modulus")
        if self.atoms < 1 or int(self.atoms) != self.atoms:
            raise ValueError("Nprim must be a positive integer")
        if not 0 <= self.specularity <= 1:
            raise ValueError("p must lie in [0, 1]")
        if self.cds not in (0.06, 0.6) or self.convention not in (ACOUSTIC, FULL):
            raise ValueError("Unknown scattering convention")

    @property
    def speed(self):
        return ((self.vl**-3 + 2*self.vt**-3)/3)**(-1/3)

    @property
    def theta_d(self):
        return HBAR/KB * (6*pi*pi/self.volume)**(1/3) * self.speed

    @property
    def theta_a(self):
        return self.theta_d * self.atoms**(-1/3)

    @property
    def cutoff(self):
        return self.theta_a if self.convention == ACOUSTIC else self.theta_d

    @property
    def fu(self):
        return 1 if self.convention == ACOUSTIC else 2

    @property
    def poisson(self):
        q = (self.vt/self.vl)**2
        return (1-2*q)/(2-2*q)

    @property
    def density(self):
        return self.mass/self.volume

