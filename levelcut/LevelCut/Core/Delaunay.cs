using System;
using System.Collections.Generic;

namespace LevelCut.Core
{
    /// <summary>Delaunay triangulation by the sweep-hull method (after Mapbox's Delaunator, ISC licence).</summary>
    public sealed class Delaunay
    {
        public int[] Triangles = new int[0];
        private readonly double[] _x, _y;
        private int[] _tri = null!, _half = null!, _prev = null!, _next = null!, _hullTri = null!, _hash = null!;
        private int _len, _hashSize;
        private double _cx, _cy;
        private readonly int[] _stack = new int[512];

        public Delaunay(double[] x, double[] y) { _x = x; _y = y; Build(); }

        private void Build()
        {
            var n = _x.Length;
            if (n < 3) return;
            var max = 2 * n - 5;
            _tri = new int[max * 3]; _half = new int[max * 3];
            _hashSize = (int)Math.Ceiling(Math.Sqrt(n));
            _prev = new int[n]; _next = new int[n]; _hullTri = new int[n]; _hash = new int[_hashSize];
            var ids = new int[n]; var dists = new double[n];
            double minX = double.MaxValue, minY = double.MaxValue, maxX = double.MinValue, maxY = double.MinValue;
            for (int i = 0; i < n; i++) { minX = Math.Min(minX, _x[i]); minY = Math.Min(minY, _y[i]); maxX = Math.Max(maxX, _x[i]); maxY = Math.Max(maxY, _y[i]); ids[i] = i; }
            double cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;

            int i0 = 0, i1 = -1, i2 = -1; var md = double.MaxValue;
            for (int i = 0; i < n; i++) { var d = D(cx, cy, _x[i], _y[i]); if (d < md) { i0 = i; md = d; } }
            md = double.MaxValue;
            for (int i = 0; i < n; i++) { if (i == i0) continue; var d = D(_x[i0], _y[i0], _x[i], _y[i]); if (d < md && d > 0) { i1 = i; md = d; } }
            if (i1 < 0) return;
            var mr = double.MaxValue;
            for (int i = 0; i < n; i++) { if (i == i0 || i == i1) continue; var r = Circumradius(i0, i1, i); if (r < mr) { i2 = i; mr = r; } }
            if (i2 < 0 || double.IsInfinity(mr) || mr == double.MaxValue) return; // all in one line
            if (Orient(_x[i0], _y[i0], _x[i1], _y[i1], _x[i2], _y[i2])) { var t = i1; i1 = i2; i2 = t; }
            Circumcentre(i0, i1, i2, out _cx, out _cy);
            for (int i = 0; i < n; i++) dists[i] = D(_x[i], _y[i], _cx, _cy);
            Array.Sort(dists, ids);

            var start = i0;
            _next[i0] = _prev[i2] = i1; _next[i1] = _prev[i0] = i2; _next[i2] = _prev[i1] = i0;
            _hullTri[i0] = 0; _hullTri[i1] = 1; _hullTri[i2] = 2;
            for (int i = 0; i < _hashSize; i++) _hash[i] = -1;
            _hash[Key(_x[i0], _y[i0])] = i0; _hash[Key(_x[i1], _y[i1])] = i1; _hash[Key(_x[i2], _y[i2])] = i2;
            AddTri(i0, i1, i2, -1, -1, -1);

            double xp = 0, yp = 0;
            for (int k = 0; k < n; k++)
            {
                var i = ids[k]; double x = _x[i], y = _y[i];
                if (k > 0 && Math.Abs(x - xp) <= 1e-12 && Math.Abs(y - yp) <= 1e-12) continue;
                xp = x; yp = y;
                if (i == i0 || i == i1 || i == i2) continue;
                var s = 0;
                for (int j = 0, key = Key(x, y); j < _hashSize; j++) { s = _hash[(key + j) % _hashSize]; if (s != -1 && s != _next[s]) break; }
                if (s < 0) s = start;
                s = _prev[s];
                int e = s, q;
                while (true)
                {
                    q = _next[e];
                    if (Orient(x, y, _x[e], _y[e], _x[q], _y[q])) break;
                    e = q;
                    if (e == s) { e = -1; break; }
                }
                if (e == -1) continue; // near-duplicate point
                var t = AddTri(e, i, _next[e], -1, -1, _hullTri[e]);
                _hullTri[i] = Legalize(t + 2); _hullTri[e] = t;
                var nx = _next[e];
                while (true)
                {
                    q = _next[nx];
                    if (!Orient(x, y, _x[nx], _y[nx], _x[q], _y[q])) break;
                    t = AddTri(nx, i, q, _hullTri[i], -1, _hullTri[nx]);
                    _hullTri[i] = Legalize(t + 2);
                    _next[nx] = nx;
                    nx = q;
                }
                if (e == s)
                    while (true)
                    {
                        q = _prev[e];
                        if (!Orient(x, y, _x[q], _y[q], _x[e], _y[e])) break;
                        t = AddTri(q, i, e, -1, _hullTri[e], _hullTri[q]);
                        Legalize(t + 2);
                        _hullTri[q] = t; _next[e] = e; e = q;
                    }
                start = _prev[i] = e; _next[e] = _prev[nx] = i; _next[i] = nx;
                _hash[Key(x, y)] = i; _hash[Key(_x[e], _y[e])] = e;
            }
            Triangles = new int[_len]; Array.Copy(_tri, Triangles, _len);
        }

        private static double D(double ax, double ay, double bx, double by) => (ax - bx) * (ax - bx) + (ay - by) * (ay - by);
        private static bool Orient(double px, double py, double qx, double qy, double rx, double ry) => (qy - py) * (rx - qx) - (qx - px) * (ry - qy) < 0;
        private int Key(double x, double y)
        {
            double dx = x - _cx, dy = y - _cy, l = Math.Abs(dx) + Math.Abs(dy), p = l == 0 ? 0 : dx / l;
            return (int)Math.Floor((dy > 0 ? 3 - p : 1 + p) / 4 * _hashSize) % _hashSize;
        }
        private double Circumradius(int a, int b, int c)
        {
            double dx = _x[b] - _x[a], dy = _y[b] - _y[a], ex = _x[c] - _x[a], ey = _y[c] - _y[a], bl = dx * dx + dy * dy, cl = ex * ex + ey * ey, k = dx * ey - dy * ex;
            if (k == 0) return double.PositiveInfinity;
            k = 0.5 / k; double x = (ey * bl - dy * cl) * k, y = (dx * cl - ex * bl) * k; return x * x + y * y;
        }
        private void Circumcentre(int a, int b, int c, out double x, out double y)
        {
            double dx = _x[b] - _x[a], dy = _y[b] - _y[a], ex = _x[c] - _x[a], ey = _y[c] - _y[a], bl = dx * dx + dy * dy, cl = ex * ex + ey * ey, k = 0.5 / (dx * ey - dy * ex);
            x = _x[a] + (ey * bl - dy * cl) * k; y = _y[a] + (dx * cl - ex * bl) * k;
        }
        private bool InCircle(int a, int b, int c, int p)
        {
            double dx = _x[a] - _x[p], dy = _y[a] - _y[p], ex = _x[b] - _x[p], ey = _y[b] - _y[p], fx = _x[c] - _x[p], fy = _y[c] - _y[p];
            double ap = dx * dx + dy * dy, bp = ex * ex + ey * ey, cp = fx * fx + fy * fy;
            return dx * (ey * cp - bp * fy) - dy * (ex * cp - bp * fx) + ap * (ex * fy - ey * fx) < 0;
        }
        private int AddTri(int i0, int i1, int i2, int a, int b, int c)
        {
            var t = _len; _tri[t] = i0; _tri[t + 1] = i1; _tri[t + 2] = i2; Link(t, a); Link(t + 1, b); Link(t + 2, c); _len += 3; return t;
        }
        private void Link(int a, int b) { _half[a] = b; if (b != -1) _half[b] = a; }

        private int Legalize(int a)
        {
            int i = 0, ar;
            while (true)
            {
                var b = _half[a]; var a0 = a - a % 3; ar = a0 + (a + 2) % 3;
                if (b == -1) { if (i == 0) break; a = _stack[--i]; continue; }
                int b0 = b - b % 3, al = a0 + (a + 1) % 3, bl = b0 + (b + 2) % 3;
                int p0 = _tri[ar], pr = _tri[a], pl = _tri[al], p1 = _tri[bl];
                if (InCircle(p0, pr, pl, p1))
                {
                    _tri[a] = p1; _tri[b] = p0;
                    var hbl = _half[bl];
                    if (hbl == -1)
                    {
                        // The swapped edge is on the hull: find the hull entry that pointed at it. Rare.
                        for (int k = 0; k < _hullTri.Length; k++) if (_hullTri[k] == bl) { _hullTri[k] = a; break; }
                    }
                    Link(a, hbl); Link(b, _half[ar]); Link(ar, bl);
                    var br = b0 + (b + 1) % 3;
                    if (i < _stack.Length) _stack[i++] = br;
                }
                else { if (i == 0) break; a = _stack[--i]; }
            }
            return ar;
        }
    }
}
