using System;
using System.Collections.Generic;
using System.Linq;

namespace LevelCut.Core
{
    public sealed class CutOptions
    {
        /// <summary>Use spot levels and contours near the line to shape the ground, not only the lines it crosses.</summary>
        public bool Surface = true;
        /// <summary>Ground between data further apart than this (metres) is drawn dashed. 0 = automatic.</summary>
        public double MaxGap;
    }

    public sealed class SecPoint
    {
        public double S, Z;     // chainage and level, metres
        public double X, Y;     // on plan, relative to the drawing origin, drawing units
        public int Item;
    }

    public sealed class SecSpan
    {
        public double S0, Z0, S1, Z1;
        public bool Dashed;
        public double Depth;    // solid below the line, metres
        public int Item = -1;
    }

    public sealed class SectionResult
    {
        public double Length;
        public List<double> Bends = new List<double>();
        public List<SecSpan> Ground = new List<SecSpan>();
        public List<SecPoint> Crossings = new List<SecPoint>();  // where levelled ground lines cross
        public List<SecSpan> Slabs = new List<SecSpan>();
        public List<SecSpan> Faces = new List<SecSpan>();
        public List<SecPoint> Marks = new List<SecPoint>();      // lines with no level, or walls: position only (Z may be NaN)
        public List<SecSpan> Walls = new List<SecSpan>();        // vertical: extruded lines
        public List<string> Warnings = new List<string>();
        public double MinZ, MaxZ;
        public bool HasLevels => MinZ <= MaxZ;
    }

    public static class SectionCutter
    {
        public static SectionResult Cut(Drawing d, IList<P3> line, CutOptions o)
        {
            var res = new SectionResult { MinZ = double.MaxValue, MaxZ = double.MinValue };
            var u = d.Unit;
            double s0 = 0;
            var legs = new List<Leg>();
            for (int i = 0; i + 1 < line.Count; i++)
            {
                var len = P3.Dist2D(line[i], line[i + 1]);
                if (len <= 1e-9) continue;
                legs.Add(new Leg(line[i], line[i + 1], len, s0));
                s0 += len;
                res.Bends.Add(s0 * u);
            }
            if (legs.Count == 0) throw new DrawingException("The section line has no length.");
            res.Bends.RemoveAt(res.Bends.Count - 1);
            res.Length = s0 * u;

            var ground = new List<Item>();
            var pts = new List<double[]>(); // on-line ground points: leg, t, z, for the surface
            var noLevel = 0;
            foreach (var it in d.Items)
            {
                if (!d.Layers[it.Layer].Visible) continue;
                var role = LevelRecognizer.RoleOf(d, it);
                if (role == Role.Ignore) continue;
                if (role == Role.Ground && it.HasLevel) ground.Add(it);
                foreach (var leg in legs)
                {
                    if (!leg.Touches(it)) continue;
                    switch (role)
                    {
                        case Role.Slab when it.Kind == ItemKind.Face && it.PerVertex: Faces(res, d, it, leg); break;
                        case Role.Slab when it.HasLevel: Slab(res, d, it, leg); break;
                        case Role.Ground when it.HasLevel && it.Kind == ItemKind.Face: Faces(res, d, it, leg); break;
                        case Role.Ground when it.HasLevel:
                            foreach (var c in Crossings(d, it, leg)) { res.Crossings.Add(c); pts.Add(new[] { c.X, c.Y, c.Z }); }
                            break;
                        default:
                            foreach (var c in Crossings(d, it, leg))
                            {
                                if (!it.HasLevel) { c.Z = double.NaN; noLevel++; }
                                else if (Math.Abs(it.Thickness) * u > LevelRecognizer.Zero)
                                    res.Walls.Add(new SecSpan { S0 = c.S, S1 = c.S, Z0 = c.Z, Z1 = c.Z + it.Thickness * u, Item = it.Id });
                                res.Marks.Add(c);
                            }
                            break;
                    }
                }
            }
            res.Crossings.Sort((a, b) => a.S.CompareTo(b.S));
            res.Marks.Sort((a, b) => a.S.CompareTo(b.S));
            Dedupe(res.Crossings); Dedupe(res.Marks);
            MergeSlabs(res, d);
            Ground(res, d, legs, ground, o);

            foreach (var g in res.Ground.Concat(res.Slabs).Concat(res.Faces).Concat(res.Walls)) { Grow(res, g.Z0); Grow(res, g.Z1); Grow(res, Math.Min(g.Z0, g.Z1) - g.Depth); }
            foreach (var c in res.Crossings) Grow(res, c.Z);
            foreach (var m in res.Marks) if (!double.IsNaN(m.Z)) Grow(res, m.Z);

            if (!res.HasLevels) res.Warnings.Add("The line crosses nothing that has a level. Move it, or set levels first.");
            else if (res.Ground.Count == 0 && res.Crossings.Count > 0) res.Warnings.Add("Only one ground level was crossed, so no ground line can be drawn.");
            var low = res.Crossings.Select(c => c.Item).Concat(res.Slabs.Select(x => x.Item)).Distinct().Count(i => d.Items[i].Confidence == 1);
            if (low > 0) res.Warnings.Add(low == 1 ? "One object in this section has an uncertain level. Check it before use." : $"{low} objects in this section have uncertain levels. Check them before use.");
            if (noLevel > 0) res.Warnings.Add(noLevel == 1 ? "The line also crosses one line without a level." : $"The line also crosses lines without a level at {noLevel} places.");
            return res;
        }

        private static void Grow(SectionResult r, double z) { if (z < r.MinZ) r.MinZ = z; if (z > r.MaxZ) r.MaxZ = z; }

        private sealed class Leg
        {
            public readonly P3 A, B; public readonly double Len, S0, Dx, Dy;
            public Leg(P3 a, P3 b, double len, double s0) { A = a; B = b; Len = len; S0 = s0; Dx = (b.X - a.X) / len; Dy = (b.Y - a.Y) / len; }
            public double T(P3 p) => (p.X - A.X) * Dx + (p.Y - A.Y) * Dy;
            public double Off(P3 p) => (p.Y - A.Y) * Dx - (p.X - A.X) * Dy;
            public bool Touches(Item i)
            {
                if (Math.Max(A.X, B.X) < i.MinX || Math.Min(A.X, B.X) > i.MaxX || Math.Max(A.Y, B.Y) < i.MinY || Math.Min(A.Y, B.Y) > i.MaxY) return false;
                double a = Off(new P3(i.MinX, i.MinY)), b = Off(new P3(i.MaxX, i.MinY)), c = Off(new P3(i.MaxX, i.MaxY)), d = Off(new P3(i.MinX, i.MaxY));
                return !(a > 0 && b > 0 && c > 0 && d > 0) && !(a < 0 && b < 0 && c < 0 && d < 0);
            }
        }

        /// <summary>Where each ring edge meets the leg's endless line: distance along the leg, and level.</summary>
        private static IEnumerable<KeyValuePair<double, double>> Meets(Drawing d, Item it, P3[] r, bool closed, Leg leg)
        {
            for (int i = 0; i < (closed ? r.Length : r.Length - 1); i++)
            {
                P3 a = r[i], b = r[(i + 1) % r.Length];
                double da = leg.Off(a), db = leg.Off(b);
                // A point exactly on the line counts as just above it, so shared corners are met once and closed shapes an even number of times.
                if ((da >= 0) == (db >= 0)) continue;
                var k = da / (da - db);
                double ta = leg.T(a), tb = leg.T(b);
                yield return new KeyValuePair<double, double>(ta + k * (tb - ta), it.PerVertex ? (a.Z + k * (b.Z - a.Z)) * d.Unit : it.Level);
            }
        }

        private static IEnumerable<SecPoint> Crossings(Drawing d, Item it, Leg leg)
        {
            if (it.Kind == ItemKind.Text || it.Kind == ItemKind.Point) yield break;
            foreach (var r in it.Rings)
                foreach (var m in Meets(d, it, r, it.Closed, leg))
                    if (m.Key >= -1e-9 && m.Key <= leg.Len + 1e-9)
                        yield return new SecPoint { S = (leg.S0 + m.Key) * d.Unit, Z = m.Value, X = leg.A.X + leg.Dx * m.Key, Y = leg.A.Y + leg.Dy * m.Key, Item = it.Id };
        }

        private static void Slab(SectionResult res, Drawing d, Item it, Leg leg)
        {
            var hits = new List<KeyValuePair<double, double>>();
            foreach (var r in it.Rings) if (r.Length >= 3) hits.AddRange(Meets(d, it, r, true, leg));
            hits.Sort((a, b) => a.Key.CompareTo(b.Key));
            var th = it.Thickness * d.Unit;
            var depth = Math.Max(Math.Abs(th), d.Layers[it.Layer].Depth);
            for (int i = 0; i + 1 < hits.Count; i += 2)
            {
                double t0 = hits[i].Key, t1 = hits[i + 1].Key, z0 = hits[i].Value + Math.Max(0, th), z1 = hits[i + 1].Value + Math.Max(0, th);
                double c0 = Math.Max(0, t0), c1 = Math.Min(leg.Len, t1);
                if (c1 - c0 <= 1e-9) continue;
                double L(double t) => z0 + (z1 - z0) * (t - t0) / (t1 - t0);
                res.Slabs.Add(new SecSpan { S0 = (leg.S0 + c0) * d.Unit, S1 = (leg.S0 + c1) * d.Unit, Z0 = L(c0), Z1 = L(c1), Depth = depth, Item = it.Id });
            }
        }

        private static void Faces(SectionResult res, Drawing d, Item it, Leg leg)
        {
            foreach (var r in it.Rings)
                for (int i = 1; i + 1 < r.Length; i++)
                    if (SliceTriangle(leg, r[0], r[i], r[i + 1], out var t0, out var z0, out var t1, out var z1))
                    {
                        if (!Clip(leg.Len, ref t0, ref z0, ref t1, ref z1)) continue;
                        res.Faces.Add(new SecSpan { S0 = (leg.S0 + t0) * d.Unit, S1 = (leg.S0 + t1) * d.Unit, Z0 = z0 * d.Unit, Z1 = z1 * d.Unit, Item = it.Id });
                    }
        }

        private static bool Clip(double len, ref double t0, ref double z0, ref double t1, ref double z1)
        {
            if (t1 < 0 || t0 > len) return false;
            var w = t1 - t0; double a = z0, b = z1, p = t0;
            if (w > 1e-12)
            {
                if (t0 < 0) { z0 = a + (b - a) * (0 - p) / w; t0 = 0; }
                if (t1 > len) { z1 = a + (b - a) * (len - p) / w; t1 = len; }
            }
            return true;
        }

        private static bool SliceTriangle(Leg leg, P3 a, P3 b, P3 c, out double t0, out double z0, out double t1, out double z1) =>
            Slice(leg.Off(a), leg.T(a), a.Z, leg.Off(b), leg.T(b), b.Z, leg.Off(c), leg.T(c), c.Z, out t0, out z0, out t1, out z1);

        /// <summary>Cuts a triangle given each corner's offset from the line, distance along it and level.</summary>
        private static bool Slice(double da, double ta, double za, double db, double tb, double zb, double dc, double tc, double zc, out double t0, out double z0, out double t1, out double z1)
        {
            double at0 = 0, az0 = 0, at1 = 0, az1 = 0; var n = 0;
            void Add(double t, double z)
            {
                if (n == 0) { at0 = at1 = t; az0 = az1 = z; }
                else { if (t < at0) { at0 = t; az0 = z; } if (t > at1 || (n == 1 && t == at0 && t == at1)) { at1 = t; az1 = z; } }
                n++;
            }
            if (da == 0) Add(ta, za);
            if (db == 0) Add(tb, zb);
            if (dc == 0) Add(tc, zc);
            void Edge(double d1, double s1, double q1, double d2, double s2, double q2)
            {
                if (d1 * d2 < 0) { var k = d1 / (d1 - d2); Add(s1 + k * (s2 - s1), q1 + k * (q2 - q1)); }
            }
            Edge(da, ta, za, db, tb, zb); Edge(db, tb, zb, dc, tc, zc); Edge(dc, tc, zc, da, ta, za);
            t0 = at0; z0 = az0; t1 = at1; z1 = az1;
            return n >= 2 && (t1 - t0 > 1e-9 || Math.Abs(z1 - z0) > 1e-9);
        }

        private static void Dedupe(List<SecPoint> l)
        {
            for (int i = l.Count - 1; i > 0; i--)
                if (l[i].S - l[i - 1].S < 1e-4 && (Math.Abs(l[i].Z - l[i - 1].Z) < 1e-4 || double.IsNaN(l[i].Z) && double.IsNaN(l[i - 1].Z))) l.RemoveAt(i);
        }

        /// <summary>Drops the copy when a hatch and its outline give the same slab, and joins pieces across a bend.</summary>
        private static void MergeSlabs(SectionResult res, Drawing d)
        {
            var s = res.Slabs.OrderBy(x => x.S0).ThenBy(x => x.Z0).ThenByDescending(x => x.Depth).ToList();
            var keep = new List<SecSpan>();
            foreach (var x in s)
            {
                var tol = Math.Max(0.01, (x.S1 - x.S0) * 0.01);
                var same = keep.LastOrDefault(k => Math.Abs(k.S0 - x.S0) < tol && Math.Abs(k.S1 - x.S1) < tol && Math.Abs(k.Z0 - x.Z0) < 0.001 && Math.Abs(k.Z1 - x.Z1) < 0.001);
                if (same != null) { if (d.Items[x.Item].Kind == ItemKind.Hatch) same.Item = x.Item; continue; }
                var join = keep.LastOrDefault(k => k.Item == x.Item && Math.Abs(k.S1 - x.S0) < 1e-6 && Math.Abs(k.Z1 - x.Z0) < 1e-6 && Math.Abs((k.Z1 - k.Z0) * (x.S1 - x.S0) - (x.Z1 - x.Z0) * (k.S1 - k.S0)) < 1e-6);
                if (join != null) { join.S1 = x.S1; join.Z1 = x.Z1; continue; }
                keep.Add(x);
            }
            res.Slabs = keep;
        }

        // ------------------------------------------------------------ ground

        private static void Ground(SectionResult res, Drawing d, List<Leg> legs, List<Item> items, CutOptions o)
        {
            var u = d.Unit;
            var gap = o.MaxGap > 0 ? o.MaxGap : Math.Max(10, res.Length / 8);
            if (o.Surface && Surface(res, d, legs, items, gap)) return;
            for (int i = 0; i + 1 < res.Crossings.Count; i++)
            {
                SecPoint a = res.Crossings[i], b = res.Crossings[i + 1];
                res.Ground.Add(new SecSpan { S0 = a.S, Z0 = a.Z, S1 = b.S, Z1 = b.Z, Dashed = b.S - a.S > gap });
            }
        }

        /// <summary>Triangulates the ground points near the line and slices the surface. Every crossing is a corner of it, so the ground line passes exactly through them.</summary>
        private static bool Surface(SectionResult res, Drawing d, List<Leg> legs, List<Item> items, double gap)
        {
            var u = d.Unit; var total = res.Length / u;
            var reach = Math.Max(total * 0.5, 50 / u);
            double x0 = legs.Min(l => Math.Min(l.A.X, l.B.X)) - reach, x1 = legs.Max(l => Math.Max(l.A.X, l.B.X)) + reach;
            double y0 = legs.Min(l => Math.Min(l.A.Y, l.B.Y)) - reach, y1 = legs.Max(l => Math.Max(l.A.Y, l.B.Y)) + reach;
            var step = Math.Max(total, reach) / 150;
            var px = new List<double>(); var py = new List<double>(); var pz = new List<double>(); var line = new List<double>(); // line: chainage if on it, else NaN
            var seen = new HashSet<(long, long)>();
            var q = Math.Max(1e-4 / u, total * 1e-7);

            bool Add(double x, double y, double z, double s)
            {
                if (x < x0 || x > x1 || y < y0 || y > y1) return false;
                if (!seen.Add(((long)Math.Round(x / q), (long)Math.Round(y / q)))) return false;
                px.Add(x); py.Add(y); pz.Add(z); line.Add(s); return true;
            }
            foreach (var c in res.Crossings) Add(c.X, c.Y, c.Z, c.S);
            var onLine = px.Count;
            var coarse = 1;
            long n = items.Sum(i => i.Kind == ItemKind.Text || i.Kind == ItemKind.Point ? 1L : i.Rings.Sum(r => (long)r.Length));
            if (n > 600000) coarse = (int)(n / 600000) + 1;
            foreach (var it in items)
            {
                if (it.Kind == ItemKind.Face || it.MaxX < x0 && it.Kind != ItemKind.Text || it.MinX > x1 && it.Kind != ItemKind.Text) continue;
                if (it.Kind == ItemKind.Text) { Add(it.Anchor.X, it.Anchor.Y, it.Level, double.NaN); continue; }
                foreach (var r in it.Rings)
                    for (int i = 0; i < r.Length; i += (i + coarse < r.Length ? coarse : Math.Max(1, r.Length - 1 - i)))
                    {
                        var a = r[i];
                        Add(a.X, a.Y, it.PerVertex ? a.Z * u : it.Level, double.NaN);
                        if (i + 1 >= r.Length && !it.Closed) break;
                        // Long straight pieces get points along them, so triangles do not cut across the contour.
                        var b = r[(i + 1) % r.Length]; var len = P3.Dist2D(a, b);
                        if (len <= step || coarse > 1) continue;
                        var k = (int)Math.Min(400, len / step);
                        for (int j = 1; j <= k; j++)
                        {
                            var f = (double)j / (k + 1);
                            Add(a.X + (b.X - a.X) * f, a.Y + (b.Y - a.Y) * f, it.PerVertex ? (a.Z + (b.Z - a.Z) * f) * u : it.Level, double.NaN);
                        }
                    }
            }
            if (px.Count < 3) return false;
            var tri = new Delaunay(px.ToArray(), py.ToArray()).Triangles;
            if (tri.Length == 0) return false;

            var spans = new List<SecSpan>();
            foreach (var leg in legs)
            {
                var off = new double[px.Count]; var t = new double[px.Count];
                for (int i = 0; i < off.Length; i++)
                {
                    var p = new P3(px[i], py[i]);
                    off[i] = leg.Off(p); t[i] = leg.T(p);
                    if (i < onLine && line[i] >= leg.S0 * u - 1e-6 && line[i] <= (leg.S0 + leg.Len) * u + 1e-6) { off[i] = 0; t[i] = line[i] / u - leg.S0; }
                }
                var mine = new List<SecSpan>();
                for (int k = 0; k < tri.Length; k += 3)
                {
                    int a = tri[k], b = tri[k + 1], c = tri[k + 2];
                    if (off[a] > 0 && off[b] > 0 && off[c] > 0 || off[a] < 0 && off[b] < 0 && off[c] < 0) continue;
                    if (!Slice(off[a], t[a], pz[a], off[b], t[b], pz[b], off[c], t[c], pz[c], out var t0, out var z0, out var t1, out var z1)) continue;
                    if (!Clip(leg.Len, ref t0, ref z0, ref t1, ref z1) || t1 - t0 < 1e-9) continue;
                    var edge = Math.Max(E(a, b), Math.Max(E(b, c), E(c, a))) * u;
                    mine.Add(new SecSpan { S0 = (leg.S0 + t0) * u, Z0 = z0, S1 = (leg.S0 + t1) * u, Z1 = z1, Dashed = edge > gap });
                }
                // Triangles either side of an edge lying on the line both give it: keep one, and close hairline overlaps.
                mine.Sort((p, r) => p.S0 != r.S0 ? p.S0.CompareTo(r.S0) : r.S1.CompareTo(p.S1));
                var end = double.MinValue;
                foreach (var m in mine)
                {
                    if (m.S1 <= end + 1e-7) continue;
                    if (m.S0 < end - 1e-7) { m.Z0 += (m.Z1 - m.Z0) * (end - m.S0) / (m.S1 - m.S0); m.S0 = end; }
                    spans.Add(m); end = m.S1;
                }
            }
            if (spans.Count == 0) return false;
            // Join straight runs.
            foreach (var m in spans)
            {
                var p = res.Ground.Count > 0 ? res.Ground[res.Ground.Count - 1] : null;
                if (p != null && p.Dashed == m.Dashed && Math.Abs(p.S1 - m.S0) < 1e-6 && Math.Abs((p.Z1 - p.Z0) / Math.Max(1e-9, p.S1 - p.S0) - (m.Z1 - m.Z0) / Math.Max(1e-9, m.S1 - m.S0)) < 1e-6 && Math.Abs(p.Z1 - m.Z0) < 1e-6) { p.S1 = m.S1; p.Z1 = m.Z1; }
                else res.Ground.Add(m);
            }
            return true;

            double E(int a, int b) { double dx = px[a] - px[b], dy = py[a] - py[b]; return Math.Sqrt(dx * dx + dy * dy); }
        }
    }
}
