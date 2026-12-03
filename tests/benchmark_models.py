"""Explicit regression inputs retained from the original numerical benchmark."""
from dc_core.types import Model
from dc_core.constants import AMU

# vL, vT (m/s), volume/atom (m³), mass/atom (kg), Nprim, gamma, a (m).
_ROWS = {
    "Bi₂Te₃": (2850, 1650, 33.9e-30, (2*208.9804+3*127.60)/5*AMU, 5, 2.3, 4.386e-10),
    "Sb₂Te₃": (3150, 1850, 31.9e-30, (2*121.760+3*127.60)/5*AMU, 5, 1.7, 4.26e-10),
    "PbTe": (3200, 1650, 33.7e-30, (207.2+127.60)/2*AMU, 2, 1.8, 6.46e-10),
    "Mg₃Sb₂": (4180, 2150, 26.1e-30, (3*24.305+2*121.760)/5*AMU, 5, 1.4, 4.56e-10),
    "CoSb₃": (5100, 2800, 23.1e-30, (58.933+3*121.760)/4*AMU, 16, 1.25, 9.04e-10),
    "GeTe": (3450, 1900, 26.8e-30, (72.630+127.60)/2*AMU, 2, 1.6, 4.16e-10),
    "SnSe": (3250, 1700, 26.6e-30, (118.710+78.971)/2*AMU, 8, 1.55, 4.15e-10),
    "ZrNiSn": (5500, 3100, 18.9e-30, (91.224+58.6934+118.710)/3*AMU, 3, 1.4, 6.12e-10),
}
NAMES = tuple(_ROWS)

def preset(name=NAMES[0]):
    vl, vt, v, m, atoms, gamma, a = _ROWS[name]
    return Model(name, vl, vt, v, m, atoms, gamma, lattice=a)

