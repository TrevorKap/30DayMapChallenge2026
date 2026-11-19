"""Corrected geomagnetic latitude on a 1-degree grid, from real IGRF-14 field lines (no compiler / aacgmv2 needed).

Trace each point's field line (110 km altitude) out to its apex radius r_a; the dipole-equivalent latitude is
    cos^2(L) = (R + h) / r_a      (the invariant / apex latitude that AACGM and 'CGM' approximate).
"""
import datetime as dt
import numpy as np
import ppigrf

RE, H = 6371.2, 110.0
DATE = dt.datetime(2028, 7, 1)          # middle of the Sep 2026 - Sep 2031 window


def field(r, th, ph):
    br, bt, bp = ppigrf.igrf_gc(r, th, ph, DATE)
    return br[0], bt[0], bp[0]


def direction(r, th, ph, sgn):
    """Unit field-line direction in (r, theta, phi), pointing equatorward-and-outward for the N hemisphere."""
    br, bt, bp = field(r, th, ph)
    n = np.sqrt(br**2 + bt**2 + bp**2)
    return sgn * br / n, sgn * bt / n, sgn * bp / n


def step(r, th, ph, ds, sgn):
    """One RK4 step of length ds (km) along the field line, in spherical coords."""
    def f(r_, th_, ph_):
        dr, dth, dph = direction(r_, th_, ph_, sgn)
        s = np.sin(np.radians(th_))
        return dr, np.degrees(dth / r_), np.degrees(dph / (r_ * np.maximum(s, 1e-6)))
    k1 = f(r, th, ph)
    k2 = f(r + .5*ds*k1[0], th + .5*ds*k1[1], ph + .5*ds*k1[2])
    k3 = f(r + .5*ds*k2[0], th + .5*ds*k2[1], ph + .5*ds*k2[2])
    k4 = f(r + ds*k3[0], th + ds*k3[1], ph + ds*k3[2])
    return tuple(x + ds/6 * (a + 2*b + 2*c + d) for x, a, b, c, d in zip((r, th, ph), k1, k2, k3, k4))


def cgm_lat(lat, lon):
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    r = np.full(lat.shape, RE + H); th = 90 - lat; ph = lon.copy()
    br, _, _ = field(r, th, ph)
    sgn = np.where(br < 0, -1.0, 1.0)             # N hemisphere: B points down, so walk against it (up and equatorward)
    rmax = r.copy(); alive = np.ones(lat.shape, bool)
    hist = [r.copy(), r.copy()]
    for _ in range(400):
        ds = 0.04 * r
        r, th, ph = step(r, th, ph, ds, sgn)
        alive &= r >= rmax - 1e-6                  # radius stopped growing -> passed the apex
        rmax = np.where(alive, r, rmax)
        if not alive.any(): break
    return np.degrees(np.arccos(np.sqrt((RE + H) / rmax)))


if __name__ == "__main__":
    cities = [("Fairbanks",64.8,-147.7,65.2),("Tromso",69.6,19,66.6),("Reykjavik",64.1,-21.9,65.0),("Edinburgh",55.95,-3.2,57.5),
              ("London",51.5,-0.1,53.5),("Boston",42.4,-71.1,51.5),("Minneapolis",45,-93.3,55.5),("Moscow",55.75,37.6,51.0)]
    out = cgm_lat([c[1] for c in cities], [c[2] for c in cities])
    for c, v in zip(cities, out):
        print(f"{c[0]:12s} geographic {c[1]:5.1f}  CGM (this) {v:5.1f}   typical published ~{c[3]}")
