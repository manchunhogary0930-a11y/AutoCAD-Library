using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace LevelCut.Core
{
    public enum Anchor { Start, Middle, End }

    /// <summary>One thing on the sheet. Coordinates are paper millimetres, y up from the bottom left corner.</summary>
    public sealed class Prim
    {
        public string Layer = "";
        public double[] Pts = new double[0];   // x, y pairs
        public bool Closed;
        public int Stroke = -1;                // 0xRRGGBB, -1 = none
        public double Width = 0.18;
        public bool Dashed;
        public int Fill = -1;
        public string? Text;
        public double Size;                    // text height (capitals), mm
        public Anchor Anchor;
        public bool Vertical;                  // text reads upwards
        public bool Paper;                     // border and title: left out of CAD files
    }

    public sealed class SheetOptions
    {
        public double H = 200, V = 200;        // scale denominators
        public string Paper = "A3";            // A4 to A0, or "fit"
        public bool Landscape = true;
        public string Title = "";
        public string Name = "A";
        public string Source = "";
        public string DatumLabel = "mPD";
        public double? DatumLevel;             // bottom of the drawing, metres
        public bool Grid = true, Table = true, Marks, FillGround = true, Frame = true;
    }

    public sealed class Sheet
    {
        public double W, H;
        public List<Prim> Prims = new List<Prim>();
        public bool Fits = true;
        public double NeedW, NeedH;            // room the section takes, mm
        public double RoomW, RoomH;
        // Maps section to paper: x = X0 + s * Sx, y = Y0 + (z - Datum) * Sy
        public double X0, Y0, Sx, Sy, Datum;
        public double ScaleH, ScaleV;
        public string Title = "";
    }

    public static class SheetBuilder
    {
        private const double Margin = 10, Left = 24, Right = 12, Top = 14, TitleH = 18;
        private const int Ink = 0x1A1F2B, Grey = 0x8A93A5, Light = 0xD5DAE3, Brown = 0x7A4E1D, Earth = 0xF1E7D8, Blue = 0x1D4ED8, SlabFill = 0xC9D6F5, Red = 0xB42318;

        public static readonly Dictionary<string, double[]> Papers = new Dictionary<string, double[]>
        {
            ["A4"] = new[] { 297.0, 210 }, ["A3"] = new[] { 420.0, 297 }, ["A2"] = new[] { 594.0, 420 }, ["A1"] = new[] { 841.0, 594 }, ["A0"] = new[] { 1189.0, 841 },
        };

        public static readonly double[] Scales = { 10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 600, 750, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000, 20000, 25000, 50000, 100000 };

        /// <summary>The largest usual scale at which the section fits the paper, keeping the vertical exaggeration.</summary>
        public static double FitScale(SectionResult r, SheetOptions o)
        {
            var ex = o.H / o.V;
            foreach (var s in Scales)
                if (Build(r, null, new SheetOptions { H = s, V = s / ex, Paper = o.Paper, Landscape = o.Landscape, DatumLevel = o.DatumLevel, Table = o.Table }).Fits) return s;
            return Scales[Scales.Length - 1];
        }

        public static double Nice(double v)
        {
            var p = Math.Pow(10, Math.Floor(Math.Log10(v)));
            foreach (var k in new[] { 1.0, 2, 5, 10 }) if (k * p >= v * 0.9999) return k * p;
            return 10 * p;
        }

        public static Sheet Build(SectionResult r, Drawing? d, SheetOptions o)
        {
            if (!(o.H > 0) || !(o.V > 0)) throw new DrawingException("The scale must be a number above zero.");
            var sh = new Sheet { Sx = 1000 / o.H, Sy = 1000 / o.V, ScaleH = o.H, ScaleV = o.V };
            var has = r.HasLevels;
            double lo = has ? r.MinZ : 0, hi = has ? r.MaxZ : 10;
            var stepZ = Nice(8 / sh.Sy);
            var datum = o.DatumLevel ?? Math.Floor((lo - 0.6 * stepZ) / stepZ) * stepZ;
            var top = Math.Ceiling((hi + 0.3 * stepZ) / stepZ) * stepZ;
            if (top <= datum) top = datum + stepZ;
            sh.Datum = datum;
            var tableH = o.Table ? 34.0 : 8.0;
            double secW = r.Length * sh.Sx, secH = (top - datum) * sh.Sy;
            sh.NeedW = secW; sh.NeedH = secH;

            if (o.Paper == "fit" || !Papers.TryGetValue(o.Paper, out var size))
            {
                sh.W = Math.Max(150, Math.Ceiling(secW + 2 * Margin + Left + Right));
                sh.H = Math.Ceiling(secH + 2 * Margin + TitleH + tableH + Top + 6);
                // PDF viewers stop at 200 inches.
                if (sh.W > 5080 || sh.H > 5080) sh.Fits = false;
            }
            else { sh.W = o.Landscape ? size[0] : size[1]; sh.H = o.Landscape ? size[1] : size[0]; }
            sh.RoomW = sh.W - 2 * Margin - Left - Right; sh.RoomH = sh.H - 2 * Margin - TitleH - tableH - Top - 4;
            if (secW > sh.RoomW + 0.01 || secH > sh.RoomH + 0.01) sh.Fits = false;
            sh.X0 = Margin + Left + Math.Max(0, (sh.RoomW - secW) / 2);
            sh.Y0 = Margin + TitleH + 2 + tableH + Math.Max(0, (sh.RoomH - secH) / 2);
            if (d == null) return sh;

            var p = sh.Prims;
            double X(double s) => sh.X0 + s * sh.Sx;
            double Y(double z) => sh.Y0 + (z - datum) * sh.Sy;
            double xa = X(0), xb = X(r.Length), yt = Y(top);
            string F(double v, string f) => v.ToString(f, CultureInfo.InvariantCulture);
            string Lv(double z) => F(Math.Abs(z) < 0.005 ? 0 : z, "+0.00;-0.00;0.00");
            var dec = stepZ >= 1 ? "0" : stepZ >= 0.1 ? "0.0" : "0.00";

            // ground fill first, so everything sits on top of it
            if (o.FillGround)
                foreach (var run in Runs(r.Ground))
                {
                    var pts = new List<double> { X(run[0].S0), Y(datum) };
                    pts.Add(X(run[0].S0)); pts.Add(Math.Max(Y(datum), Y(run[0].Z0)));
                    foreach (var g in run) { pts.Add(X(g.S0)); pts.Add(Math.Max(Y(datum), Y(g.Z0))); pts.Add(X(g.S1)); pts.Add(Math.Max(Y(datum), Y(g.Z1))); }
                    pts.Add(X(run[run.Count - 1].S1)); pts.Add(Y(datum));
                    p.Add(new Prim { Layer = "GROUND-FILL", Pts = pts.ToArray(), Closed = true, Fill = Earth });
                }

            // level grid and axis
            for (var z = datum; z <= top + 1e-9; z += stepZ)
            {
                var y = Y(z);
                if (o.Grid) p.Add(Ln("GRID", Light, 0.1, xa, y, xb, y));
                p.Add(Ln("AXIS", Ink, 0.18, xa - 1.5, y, xa, y));
                p.Add(Tx("AXIS-TEXT", Ink, 2, xa - 2.5, y - 1, F(z, dec), Anchor.End));
            }
            p.Add(Ln("AXIS", Ink, 0.25, xa, Y(datum), xa, yt));
            p.Add(Ln("AXIS", Ink, 0.25, xb, Y(datum), xb, yt));
            p.Add(Ln("AXIS", Ink, 0.35, xa, Y(datum), xb, Y(datum)));
            p.Add(new Prim { Layer = "AXIS-TEXT", Text = "LEVEL (" + o.DatumLabel + ")", Stroke = Ink, Size = 2, Pts = new[] { xa - 14.5, (Y(datum) + yt) / 2 }, Anchor = Anchor.Middle, Vertical = true });
            p.Add(Tx("NAME", Ink, 5, xa, yt + 5, o.Name, Anchor.Middle));
            p.Add(Tx("NAME", Ink, 5, xb, yt + 5, o.Name + "'", Anchor.Middle));
            foreach (var b in r.Bends) { p.Add(Ln("AXIS", Grey, 0.18, X(b), Y(datum), X(b), yt, true)); p.Add(Tx("AXIS-TEXT", Grey, 1.8, X(b), yt + 1.5, "BEND", Anchor.Middle)); }

            // slabs
            foreach (var s in r.Slabs)
            {
                if (s.Depth > 0) p.Add(new Prim { Layer = "SLAB-FILL", Closed = true, Fill = SlabFill, Stroke = Blue, Width = 0.18, Pts = new[] { X(s.S0), Y(s.Z0), X(s.S1), Y(s.Z1), X(s.S1), Y(s.Z1 - s.Depth), X(s.S0), Y(s.Z0 - s.Depth) } });
                p.Add(Ln("SLAB", Blue, 0.5, X(s.S0), Y(s.Z0), X(s.S1), Y(s.Z1)));
            }
            foreach (var s in r.Faces) p.Add(Ln("FACE", Blue, 0.35, X(s.S0), Y(s.Z0), X(s.S1), Y(s.Z1)));
            foreach (var s in r.Walls) p.Add(Ln("WALL", Ink, 0.5, X(s.S0), Y(s.Z0), X(s.S1), Y(s.Z1)));

            // ground line: whole runs as one polyline each
            foreach (var run in Runs(r.Ground, true))
            {
                var pts = new List<double> { X(run[0].S0), Y(run[0].Z0) };
                foreach (var g in run)
                {
                    // A vertical step keeps both its points.
                    if (Math.Abs(Y(g.Z0) - pts[pts.Count - 1]) > 1e-6) { pts.Add(X(g.S0)); pts.Add(Y(g.Z0)); }
                    pts.Add(X(g.S1)); pts.Add(Y(g.Z1));
                }
                p.Add(new Prim { Layer = run[0].Dashed ? "GROUND-INFERRED" : "GROUND", Pts = pts.ToArray(), Stroke = Brown, Width = 0.6, Dashed = run[0].Dashed });
            }

            // slab labels, skipping any that would sit on another
            var used = new List<double[]>();
            foreach (var s in r.Slabs.OrderByDescending(s => s.S1 - s.S0))
            {
                var text = Lv(s.Z0) + (Math.Abs(s.Z1 - s.Z0) > 0.005 ? " / " + Lv(s.Z1) : "");
                double w = text.Length * 1.6, x = (X(s.S0) + X(s.S1)) / 2, y = Y((s.Z0 + s.Z1) / 2) + 1;
                if (X(s.S1) - X(s.S0) < w * 0.8) continue;
                var box = new[] { x - w / 2, y, x + w / 2, y + 2.6 };
                if (used.Any(b => b[0] < box[2] && b[2] > box[0] && b[1] < box[3] && b[3] > box[1])) continue;
                used.Add(box);
                p.Add(Tx("SLAB-TEXT", Blue, 2, x, y, text, Anchor.Middle));
            }

            // lines crossed that have no level: where they are, not how high
            if (o.Marks)
            {
                var last = double.MinValue;
                foreach (var m in r.Marks)
                {
                    p.Add(Ln("CROSSING", Red, 0.13, X(m.S), Y(datum), X(m.S), yt, true));
                    if (X(m.S) - last < 2.6) continue;
                    last = X(m.S);
                    p.Add(new Prim { Layer = "CROSSING-TEXT", Text = d.Layers[d.Items[m.Item].Layer].Name, Stroke = Red, Size = 1.5, Pts = new[] { X(m.S) - 0.5, yt - 1 }, Anchor = Anchor.End, Vertical = true });
                }
            }

            // chainage and level table
            var chStep = Nice(20 / sh.Sx);
            var baseY = Y(datum);
            if (o.Table)
            {
                double y1 = baseY - 2, y2 = y1 - 15, y3 = y2 - 15;
                foreach (var y in new[] { y1, y2, y3 }) p.Add(Ln("TABLE", Ink, 0.18, xa - 22, y, xb, y));
                p.Add(Ln("TABLE", Ink, 0.18, xa - 22, y1, xa - 22, y3)); p.Add(Ln("TABLE", Ink, 0.18, xa, y1, xa, y3)); p.Add(Ln("TABLE", Ink, 0.18, xb, y1, xb, y3));
                p.Add(Tx("TABLE-TEXT", Ink, 1.8, xa - 21, y1 - 6.5, "GROUND", Anchor.Start)); p.Add(Tx("TABLE-TEXT", Ink, 1.8, xa - 21, y1 - 10, "LEVEL (" + o.DatumLabel + ")", Anchor.Start));
                p.Add(Tx("TABLE-TEXT", Ink, 1.8, xa - 21, y2 - 8.5, "CHAINAGE (m)", Anchor.Start));
                // Ends first, then every crossing that has room, then round chainages in the empty stretches.
                var at = new List<double[]>();
                void Put(double s, bool cross)
                {
                    if (at.Any(a => Math.Abs(a[0] - s) * sh.Sx < 3.4)) return;
                    at.Add(new[] { s, cross ? 1 : 0 });
                }
                Put(0, false); Put(r.Length, false);
                foreach (var c in r.Crossings) Put(c.S, true);
                for (double s = chStep; s < r.Length; s += chStep) if (!at.Any(a => Math.Abs(a[0] - s) * sh.Sx < 10)) Put(s, false);
                foreach (var a in at.OrderBy(a => a[0]))
                {
                    var x = X(a[0]);
                    var z = GroundAt(r, a[0]);
                    p.Add(Ln("TABLE", Grey, 0.1, x, y1, x, y1 - 1.2));
                    var tx = Math.Max(xa + 2.4, Math.Min(xb - 0.6, x + 0.9));
                    p.Add(new Prim { Layer = "TABLE-TEXT", Text = z.HasValue ? F(Math.Abs(z.Value) < 0.005 ? 0 : z.Value, "0.00") : "-", Stroke = Ink, Size = 1.8, Pts = new[] { tx, (y1 + y2) / 2 }, Anchor = Anchor.Middle, Vertical = true });
                    p.Add(new Prim { Layer = "TABLE-TEXT", Text = F(a[0], "0.00"), Stroke = Ink, Size = 1.8, Pts = new[] { tx, (y2 + y3) / 2 }, Anchor = Anchor.Middle, Vertical = true });
                }
            }
            else
                for (double s = 0; s <= r.Length + 1e-9; s += chStep)
                {
                    p.Add(Ln("AXIS", Ink, 0.18, X(s), baseY, X(s), baseY - 1.5));
                    p.Add(Tx("AXIS-TEXT", Ink, 1.8, X(s), baseY - 4.5, F(s, "0.##"), Anchor.Middle));
                }

            // border and title
            var scale = o.H == o.V ? "SCALE 1:" + F(o.H, "0.##") : $"SCALE  H 1:{F(o.H, "0.##")}   V 1:{F(o.V, "0.##")}";
            sh.Title = string.IsNullOrWhiteSpace(o.Title) ? $"SECTION {o.Name}-{o.Name}'" : o.Title.Trim();
            if (!o.Frame) return sh;
            double W = sh.W, H = sh.H, ty = Margin + TitleH;
            p.Add(new Prim { Layer = "BORDER", Paper = true, Closed = true, Stroke = Ink, Width = 0.5, Pts = new[] { Margin, Margin, W - Margin, Margin, W - Margin, H - Margin, Margin, H - Margin } });
            p.Add(new Prim { Layer = "BORDER", Paper = true, Stroke = Ink, Width = 0.35, Pts = new[] { Margin, ty, W - Margin, ty } });
            void T(double size, double x, double y, string t, Anchor a) => p.Add(new Prim { Layer = "TITLE", Paper = true, Text = t, Stroke = Ink, Size = size, Pts = new[] { x, y }, Anchor = a });
            T(4, Margin + 4, Margin + 10.5, sh.Title, Anchor.Start);
            T(2, Margin + 4, Margin + 4, string.IsNullOrEmpty(o.Source) ? "Levels in metres" : o.Source + ".  Levels in metres" + (string.IsNullOrEmpty(o.DatumLabel) ? "" : " (" + o.DatumLabel + ")"), Anchor.Start);
            T(3, W - Margin - 4, Margin + 10.5, scale + (Papers.ContainsKey(o.Paper) ? " @ " + o.Paper : ""), Anchor.End);
            // Scale bar: proves the print is true to scale.
            var bar = Nice(Math.Min(30, sh.W / 8) / sh.Sx); if (bar * sh.Sx > 50) bar /= 2;
            double bx = W - Margin - 4 - bar * sh.Sx, by = Margin + 4;
            p.Add(new Prim { Layer = "TITLE", Paper = true, Closed = true, Stroke = Ink, Width = 0.18, Fill = Ink, Pts = new[] { bx, by, bx + bar * sh.Sx / 2, by, bx + bar * sh.Sx / 2, by + 1.2, bx, by + 1.2 } });
            p.Add(new Prim { Layer = "TITLE", Paper = true, Closed = true, Stroke = Ink, Width = 0.18, Pts = new[] { bx + bar * sh.Sx / 2, by, bx + bar * sh.Sx, by, bx + bar * sh.Sx, by + 1.2, bx + bar * sh.Sx / 2, by + 1.2 } });
            T(1.6, bx, by + 2, "0", Anchor.Middle); T(1.6, bx + bar * sh.Sx, by + 2, F(bar, "0.###") + " m", Anchor.End);
            return sh;
        }

        public static double? GroundAt(SectionResult r, double s)
        {
            foreach (var g in r.Ground)
                if (s >= g.S0 - 1e-6 && s <= g.S1 + 1e-6)
                    return g.S1 - g.S0 < 1e-9 ? g.Z0 : g.Z0 + (g.Z1 - g.Z0) * Math.Max(0, Math.Min(1, (s - g.S0) / (g.S1 - g.S0)));
            return null;
        }

        private static List<List<SecSpan>> Runs(List<SecSpan> spans, bool splitDash = false)
        {
            var runs = new List<List<SecSpan>>();
            SecSpan? last = null;
            foreach (var g in spans)
            {
                if (last == null || g.S0 - last.S1 > 1e-6 || splitDash && g.Dashed != last.Dashed) runs.Add(new List<SecSpan>());
                runs[runs.Count - 1].Add(g); last = g;
            }
            return runs;
        }

        private static Prim Ln(string layer, int c, double w, double x0, double y0, double x1, double y1, bool dash = false) =>
            new Prim { Layer = layer, Stroke = c, Width = w, Pts = new[] { x0, y0, x1, y1 }, Dashed = dash };
        private static Prim Tx(string layer, int c, double size, double x, double y, string t, Anchor a) =>
            new Prim { Layer = layer, Stroke = c, Size = size, Pts = new[] { x, y }, Text = t, Anchor = a };
    }
}
