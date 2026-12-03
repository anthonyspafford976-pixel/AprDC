import unittest
from dataclasses import replace
from math import pi, exp, expm1
import numpy as np
from scipy.integrate import quad
from dc_core.constants import KB, HBAR, AMU, EV
from dc_core.integrator import components, conductivity, kernel, limits, spectrum
from tests.benchmark_models import preset, NAMES
from dc_core.scattering import rates, sublattice_disorder
from dc_core.types import ORDER, FULL
from excel_io import curves, lorenz


class Physics(unittest.TestCase):
    def setUp(self):
        self.m = preset()

    def test_constants_units_and_linked_conventions(self):
        m = self.m
        v = (3/(1/m.vl**3+2/m.vt**3))**(1/3)
        d = HBAR/KB*(6*pi*pi/m.volume)**(1/3)*v
        self.assertAlmostEqual(m.speed,v)
        self.assertAlmostEqual(m.theta_d,d)
        self.assertAlmostEqual(m.cutoff,d/5**(1/3))
        self.assertEqual(m.fu,1)
        full = replace(m,convention=FULL)
        self.assertEqual(full.cutoff,full.theta_d)
        self.assertEqual(full.fu,2)
        for p in (m,full):
            ref = p.fu*HBAR*p.gamma**2*1e24*300*exp(-p.cutoff/900)/(p.mass*v*v*p.cutoff)
            self.assertAlmostEqual(rates(p,1e12,300,("U",))["U"]/ref,1)
        with self.assertRaises(ValueError):
            replace(m,atoms=2.1)

    def test_kernel_origin_series_and_large_x(self):
        with np.errstate(over="raise",invalid="raise",divide="raise"):
            y = kernel([0,1e-12,1e-5,1,200,700,701,1e9])
        self.assertEqual(y[0],0)
        self.assertAlmostEqual(y[1]/1e-24,1)
        self.assertAlmostEqual(y[2]/1e-10,1)
        self.assertAlmostEqual(y[3],exp(-1)/expm1(-1)**2)
        self.assertTrue(np.all(y[4:6]>0))
        self.assertTrue(np.all(y[6:]==0))

    def test_divergent_bulk_limits_and_normal_drift(self):
        for enabled in (("PD",),("DC","NP"),("N",)):
            with self.assertRaises(ValueError):
                conductivity(self.m,300,enabled)
        self.assertGreater(conductivity(self.m,300,("N","PD")),0)

    def test_entire_temperature_range_and_cahill_margin(self):
        ts = np.arange(2.,1501.)
        with np.errstate(over="raise",invalid="raise",divide="raise"):
            for name in NAMES:
                m = preset(name)
                for convention in (m.convention,FULL):
                    p = replace(m,convention=convention)
                    for enabled in (("U","N"),ORDER):
                        k = conductivity(p,ts,enabled)
                        self.assertTrue(np.all(np.isfinite(k)&(k>0)),(name,enabled))
                c,d = limits(m,ts)
                self.assertTrue(np.all((c>0)&(d>0)&np.isfinite(c)&np.isfinite(d)))
                hot = (ts>=300)&(ts<=800)
                self.assertTrue(np.all(conductivity(m,ts[hot])>c[hot]),name)

    def test_limits_against_quad_and_high_temperature(self):
        m = self.m
        n = 1/m.volume
        for t in (2.,300.):
            c = d = 0.
            for v,g in ((m.vl,1),(m.vt,2)):
                wd = (6*pi*pi*n)**(1/3)*v
                def cv(w):
                    x = HBAR*w/(KB*t)
                    return x*x*exp(-x)/expm1(-x)**2
                c += g*KB/(6*pi*v)*quad(lambda u:u*cv(u*wd),0,1)[0]*wd**2
                effective = wd*.61/.75
                d += g*KB*n**(1/3)/pi*effective*quad(lambda u:u**3*cv(u*effective),0,1)[0]
            np.testing.assert_allclose(limits(m,t),(c,d),rtol=2e-7)
        c,d = limits(m,1e7)
        self.assertAlmostEqual(c/((pi/6)**(1/3)*KB*n**(2/3)*(m.vl+2*m.vt)/2),1)
        self.assertAlmostEqual(d/(.61*(6*pi*pi)**(1/3)/pi*KB*n**(2/3)*(m.vl+2*m.vt)/3),1)

    def test_strict_spectral_order_on_every_displayed_frequency(self):
        chain = [("U","N"),("U","N","B"),("U","N","B","PD"),("U","N","B","PD","DS")]
        for mode in ("main","resistive"):
            d = curves(self.m,chain,np.array([300.]),300,mode)
            self.assertTrue(np.all(np.diff(d.spectral_y,axis=0)<0),mode)
        k1,k2 = components(self.m,300,chain[-1])
        stop = self.m.cutoff*KB/HBAR
        integrated = quad(lambda u:float(spectrum(self.m,300,u*stop,chain[-1]))*stop,0,1)[0]
        self.assertAlmostEqual(integrated/k1,1,places=7)
        self.assertGreater(k2,0)
        self.assertEqual(components(self.m,300,("U",))[1],0)

    def test_resonance_quadrature_independent_callaway_reference(self):
        m = replace(self.m,resonance=7e34,width=2e9,omega0=4.5e12)
        for t in (25.,300.):
            top = m.cutoff/t
            point = HBAR*m.omega0/(KB*t)
            def values(x):
                w = x*KB*t/HBAR
                u = HBAR*m.gamma**2*w*w*t*exp(-m.cutoff/(3*t))/(m.mass*m.speed**2*m.cutoff)
                resist = u + m.speed/m.grain + m.resonance*w*w/((m.omega0**2-w*w)**2+(m.width*w)**2)
                n = m.beta*u
                tau = 1/(n+resist)
                f = x**4*exp(-x)/expm1(-x)**2
                return f*tau, f*n*tau, f*n*resist*tau
            i1,i2,i3 = [quad(lambda x:values(x)[j],0,top,points=[point],epsabs=1e-40,epsrel=1e-11)[0] for j in range(3)]
            ref = KB/(2*pi*pi*m.speed)*(KB*t/HBAR)**3*np.array([i1,i2*i2/i3])
            actual = components(m,t,("U","N","B","Res"))
            np.testing.assert_allclose(actual,ref,rtol=1e-4,atol=0)
            print(f"quad T={t:g} K: relative error in total = {abs(sum(actual)/sum(ref)-1):.3e}")

    def test_vacancy_correction_and_sublattice_strain(self):
        def site(other):
            return [(2,[(.98,100*AMU,1.5e-10),(.02,other*AMU,1.1e-10)]),(3,[(1,50*AMU,1e-10)])]
        gm,gs = sublattice_disorder(site(0),4)
        simple = sublattice_disorder(site(0),4,False)[0]
        alloy = sublattice_disorder(site(120),4)[0]
        self.assertGreater(gm,4*simple)
        self.assertGreater(gm,10*alloy)
        self.assertGreater(gs,0)
        self.assertEqual(sublattice_disorder([(1,[(1,AMU,1e-10)])],10),(0,0))
        with self.assertRaises(ValueError):
            sublattice_disorder([(1,[(.9,AMU,1)])])

    def test_dislocation_np_boundary_and_four_phonon_rates(self):
        m = self.m
        w = np.array([1e11,1e12])
        a = rates(m,w,300,ORDER)
        b = rates(replace(m,cds=.06),w,300,["DS"])
        np.testing.assert_allclose(a["DS"]/b["DS"],10,rtol=1e-15)
        self.assertEqual(a["B"],m.speed/m.grain)
        self.assertAlmostEqual(a["PD"][1]/a["PD"][0],1e4)
        self.assertAlmostEqual(a["DC"][1]/a["DC"][0],1e3)
        self.assertAlmostEqual(a["SF"][1]/a["SF"][0],100)
        self.assertAlmostEqual(a["4p"][1]/a["4p"][0],100)
        small,large = rates(m,np.array([10.,1e18]),300,["NP"])["NP"]
        geo = m.particles*m.speed*2*pi*m.radius**2
        ray = m.particles*m.speed*4*pi/9*m.radius**2*m.contrast**2*(10*m.radius/m.speed)**4
        np.testing.assert_allclose([small/ray,large/geo],[1,1],rtol=1e-12)
        self.assertEqual(rates(replace(m,specularity=1),w,300,["B"])["B"],0)

    def test_ziman_analytic_and_extreme_band_edges(self):
        m = self.m
        w,t = 1.5e12,300
        x = HBAR*w/(KB*t)
        q = (m.band_mass*m.speed**2/2+(HBAR*w)**2/(8*m.band_mass*m.speed**2)-m.fermi)/(KB*t)
        ref = m.potential**2*m.band_mass**2*KB*t/(2*pi*m.density*m.speed*HBAR**4)*(
              x-np.log((1+exp(q+x/2))/(1+exp(q-x/2))))
        self.assertAlmostEqual(float(rates(m,w,t,["E"])["E"])/ref,1)
        with np.errstate(over="raise",invalid="raise"):
            for ef in (-3*EV,3*EV):
                v = rates(replace(m,fermi=ef),np.array([1e10,1e14]),2,["E"])["E"]
                self.assertTrue(np.all(np.isfinite(v)&(v>=0)))

    def test_ir_floor_and_lorenz(self):
        m = replace(self.m,four=1e-15,ir=True)
        w = m.cutoff*KB/HBAR/2
        x = w*HBAR/(KB*300)
        ref = KB/(2*pi*pi*m.speed)*(KB*300/HBAR)**2*kernel(x)*pi/w
        self.assertAlmostEqual(float(spectrum(m,300,w,("U","N","4p")))/ref,1)
        self.assertEqual(lorenz(200),(1.5+exp(-200/116))*1e-8)
        self.assertEqual(lorenz(-200),lorenz(200))
        print(f"L(±200 μV/K) = {lorenz(200):.12g} W Ω K⁻²")

    def test_default_bi2te3_check_values(self):
        m = self.m
        c,d = limits(m,300)
        k1,k2 = components(m,300)
        np.testing.assert_allclose([m.speed,m.theta_d,m.theta_a,c,k1+k2],
              [1831.367134,168.46850694,98.520980525,.32013278664,2.2367020374],rtol=1e-8)
        print(f"Bi2Te3 300 K: vs={m.speed:.8f}, theta_D={m.theta_d:.8f}, theta_a={m.theta_a:.8f}, "
              f"Cahill={c:.9f}, Agne={d:.9f}, k1={k1:.9f}, k2={k2:.9f}, kL={k1+k2:.9f}")

