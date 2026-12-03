import unittest
from dataclasses import replace
import numpy as np
from dc_core.fitting import fit, power_law
from tests.benchmark_models import preset
from dc_core.integrator import conductivity


def synthetic():
    m = preset()
    truth = replace(m,grain=100e-9,disorder=.03)
    t = np.r_[np.linspace(2,5,50),np.linspace(8,100,65),np.linspace(125,800,45)]
    c = ("U","N","B","PD")
    y = conductivity(truth,t,c)*(1+np.random.default_rng(2026).normal(0,.01,t.size))
    return m,truth,c,t,y

class Fitting(unittest.TestCase):
    def test_same_noisy_sample_staged_and_joint_recovery(self):
        m,truth,c,t,y = synthetic()
        b = {"grain":(1e-8,3e-6),"disorder":(.001,.2)}
        cold = t<=4
        a = fit(m,c[:-1],t[cold],y[cold],{"grain":b["grain"]},previous=c[:2])
        a2 = fit(a.model,c,t,y,{"disorder":b["disorder"]},previous=c[:-1])
        joint = fit(m,c,t,y,b,"B",previous=c[:2])
        self.assertEqual(a.model.grain,a2.model.grain)
        for f in (a,a2,joint):
            self.assertGreater(f.r2,.995)
        for f in (a2,joint):
            self.assertLess(abs(f.model.grain/truth.grain-1),.05)
            self.assertLess(abs(f.model.disorder/truth.disorder-1),.05)
            print(f"mode {f.mode}: d={f.model.grain*1e9:.5f} nm, Gamma={f.model.disorder:.8f}, "
                  f"RMSE={f.rmse:.7f}, R2={f.r2:.8f}")
        self.assertGreater(a2.reduction,0)

    def test_finite_bounds_inactive_parameters_and_powerlaw(self):
        m,_,c,t,y = synthetic()
        with self.assertRaises(ValueError):
            fit(m,c,t,y,{"disorder":(.1,.01)})
        with self.assertRaises(ValueError):
            fit(m,c,t,y,{"omega0":(3e12,5e12)})
        with self.assertRaises(ValueError):
            fit(m,c,[3.,3.],[4.,4.],{"disorder":(.01,.2)})
        y = 3.2*t**(-1.37)
        y[t<100] = 50
        self.assertAlmostEqual(power_law(t,y,120,800),1.37,places=12)

