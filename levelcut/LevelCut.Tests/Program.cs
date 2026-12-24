using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;
using ACadSharp;
using ACadSharp.IO;
using LevelCut.Core;

namespace LevelCut.Tests
{
    internal static class Program
    {
        private static int _checks, _failed;
        private static void Ok(bool c, string what) { _checks++; if (!c) { _failed++; Console.WriteLine("    FAIL " + what); } }
        private static void Near(double got, double want, double tol, string what) => Ok(Math.Abs(got - want) <= tol, $"{what}: got {got}, want {want}");

        private static int Main(string[] args)
        {
            if (args.Length > 0 && args[0] == "serve") { DevServer.Run(int.Parse(args[1]), args.Length > 2 ? args[2] : Path.Combine(Path.GetTempPath(), "levelcut-out")); return 0; }
            foreach (var m in typeof(Program).GetMethods(System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static).Where(m => m.Name.StartsWith("Test")))
            {
                if (args.Length > 0 && m.Name.IndexOf(args[0], StringComparison.OrdinalIgnoreCase) < 0) continue;
                var w = Stopwatch.StartNew(); var before = _failed;
                try { m.Invoke(null, null); } catch (Exception e) { _failed++; Console.WriteLine("    THROW " + (e.InnerException ?? e)); }
                Console.WriteLine($"{(_failed == before ? "ok  " : "FAIL")} {m.Name.Substring(4)} ({w.ElapsedMilliseconds} ms)");
            }
            Console.WriteLine($"{_checks} checks, {_failed} failed");
            return _failed == 0 ? 0 : 1;
        }

        private static byte[] Res(string n) { using var s = typeof(Program).Assembly.GetManifestResourceStream(n)!; using var m = new MemoryStream(); s.CopyTo(m); return m.ToArray(); }
        private static Drawing Load(byte[] b, string name) { var d = DrawingReader.Read(b, name); LevelRecognizer.Run(d); return d; }
        private static Drawing? _sample, _shapes;
        private static Drawing Sample => _sample ??= Load(Res("LevelCut.sample.dxf"), "sample.dxf");
        private static Drawing Shapes => _shapes ??= Load(Res("fixture.shapes"), "shapes.dxf");
        private static List<Item> On(Drawing d, string layer) => d.Items.Where(i => d.Layers[i.Layer].Name == layer).ToList();
        /// <summary>Cuts along world coordinates given in metres.</summary>
        private static SectionResult Cut(Drawing d, CutOptions? o, params double[] m)
        {
            var l = new List<P3>();
            for (int i = 0; i < m.Length; i += 2) l.Add(new P3(m[i] / d.Unit - d.OriginX, m[i + 1] / d.Unit - d.OriginY));
            return SectionCutter.Cut(d, l, o ?? new CutOptions());
        }

        // ------------------------------------------------------------ text

        private static void TestLevelText()
        {
            foreach (var (t, v, k) in new (string, double, LevelTextKind)[] {
                ("+12.50 mPD", 12.5, LevelTextKind.Generic), ("12.50mPD", 12.5, LevelTextKind.Generic), ("+5.2 m.P.D.", 5.2, LevelTextKind.Generic), ("FFL +16.20", 16.2, LevelTextKind.Finished), ("F.F.L. 5.20", 5.2, LevelTextKind.Finished),
                ("S.F.L.+3.150", 3.15, LevelTextKind.Finished), ("SSL: +4.200", 4.2, LevelTextKind.Structural), ("T.O.C. EL".Replace(" EL", "") + " +8.00", 8, LevelTextKind.Structural), ("EL. 12.3", 12.3, LevelTextKind.Generic),
                ("LEVEL +7.5", 7.5, LevelTextKind.Generic), ("I.L. -2.35", -2.35, LevelTextKind.Bottom), ("±0.00", 0, LevelTextKind.Decimal), ("(+12.5)", 12.5, LevelTextKind.Decimal), ("-3.50", -3.5, LevelTextKind.Decimal),
                ("−3.50", -3.5, LevelTextKind.Decimal), ("25", 25, LevelTextKind.Bare), ("標高 +8.80", 8.8, LevelTextKind.Generic), ("E.G.L. +6.10", 6.1, LevelTextKind.Generic), ("1,234.5", 1234.5, LevelTextKind.Decimal), ("FFL\n+4.250", 4.25, LevelTextKind.Finished) })
                Ok(LevelTextParser.TryParse(t, 1, out var l) && Math.Abs(l.Value - v) < 1e-9 && l.Kind == k, $"\"{t}\" -> {v} {k}, got {l.Value} {l.Kind}");
            foreach (var t in new[] { "LEVEL 3", "RL 1:10", "150x300", "GRID A", "DN150 PIPE", "3 NOS.", "SCALE 1:200", "2024-05-01", "ROOM 12", "MODEL 5.0 X 3", "PILE CAP", "", "Ø150", "SLOPE 1:1.5" })
                Ok(!LevelTextParser.TryParse(t, 1, out var l), $"\"{t}\" is not a level, got {l.Value} {l.Kind}");
            Ok(LevelTextParser.TryParse("+3500", 0.001, out var mm) && mm.Value == 3.5, "+3500 on a mm drawing is 3.5 m");
        }

        private static void TestLayerNames()
        {
            foreach (var (n, v, c) in new[] { ("S-SLAB_+21.50", 21.5, 2), ("PLATFORM 12.5mPD", 12.5, 2), ("LEVEL_+3", 3.0, 2), ("SLAB-5.20", 5.2, 1), ("BASE_-2.50", -2.5, 2), ("CONTOUR 25.5", 25.5, 2) })
                Ok(LevelTextParser.TryLayerName(n, out var l, out var conf) && l == v && conf == c, $"{n} -> {v}, got {l} ({conf})");
            foreach (var n in new[] { "LEVEL 1", "L3", "S-LEVEL-01", "CONTOUR_10", "0", "A-WALL-150", "FLOOR-2", "2.5MM TEXT", "R2.0" })
                Ok(!LevelTextParser.TryLayerName(n, out var l, out _), $"{n} has no level, got {l}");
        }

        // ------------------------------------------------------------ recognition

        private static double SampleGround(double x, double y) => 6 + 0.17 * y + 3.2 * Math.Sin(x / 26) * Math.Cos(y / 34) + 5.5 * Math.Exp(-((x - 118) * (x - 118) + (y - 78) * (y - 78)) / 700);

        private static void TestSampleRecognition() => CheckSample(Sample);
        private static void CheckSample(Drawing d)
        {
            Near(d.Unit, 1, 0, "unit");
            var contours = On(d, "TOPO-CONTOUR");
            Ok(contours.Count > 25, "contours read");
            var wrong = 0; var labelled = 0;
            foreach (var c in contours)
            {
                var p = c.Rings[0][c.Rings[0].Length / 3];
                var want = Math.Round(SampleGround(p.X + d.OriginX - 835200, p.Y + d.OriginY - 818400));
                if (!c.HasLevel || Math.Abs(c.Level - want) > 0.01) { wrong++; Console.WriteLine($"      contour {c.Handle}: {c.Source} {c.Level}, true {want}"); }
                if (c.Source == LevelSource.Label) labelled++;
            }
            Ok(wrong == 0, $"{wrong} of {contours.Count} contours have the wrong level");
            Ok(labelled >= 10, $"labelled contours: {labelled}");
            Ok(On(d, "TOPO-SPOT").Count(i => i.Kind == ItemKind.Text && i.Source == LevelSource.Spot && i.AutoRole == Role.Ground) == 10, "ten spot levels");
            var pl = On(d, "PLATFORM"); var ha = On(d, "PLATFORM-HATCH");
            Near(pl[0].Level, 14.5, 0, "platform 1"); Near(pl[1].Level, 16.2, 0, "platform 2"); Ok(!pl[2].HasLevel, "bare platform has no level");
            Near(ha[0].Level, 14.5, 0, "solid hatch 1"); Ok(ha[0].Solid, "solid"); Near(ha[1].Level, 16.2, 0, "hatch 2");
            var slab = On(d, "S-SLAB_+21.50")[0];
            Ok(slab.Source == LevelSource.LayerName && slab.Level == 21.5 && slab.AutoRole == Role.Slab, "slab by layer name");
            Ok(!On(d, "SITE-BOUNDARY")[0].HasLevel, "the site boundary takes no level from text inside it");
            Ok(On(d, "RETAINING-WALL")[0].AutoRole == Role.Mark, "wall is only a mark");
            Ok(On(d, "A-GRID").All(i => !i.HasLevel), "grid bubbles are not levels");
            var road = On(d, "ROAD-CENTRELINE")[0];
            Ok(road.Source == LevelSource.Geometry && road.LevelMax > road.Level, "3D road has varying levels");
        }

        /// <summary>Numbers that are not levels: seen in real building plans.</summary>
        private static void TestNotLevels()
        {
            var d = new Drawing { Name = "x", Unit = 0.001, Width = 50000, HeightY = 50000 };
            foreach (var n in new[] { "EQUIPMENT", "TRAY", "LEVEL-TEXT" }) d.Layers.Add(new LayerInfo { Name = n });
            Item Add(ItemKind k, int layer, string? text, params P3[] p) { var it = new Item { Id = d.Items.Count, Kind = k, Layer = layer, Type = "TEXT", Text = text, Height = 200, Width = 500, Center = p[0], Anchor = p[0] }; it.Rings.Add(p); it.Bound(); d.Items.Add(it); return it; }
            Item Box(double x) => Add(ItemKind.Hatch, 0, null, new P3(x, 0), new P3(x + 5000, 0), new P3(x + 5000, 5000), new P3(x, 5000));
            var rack = Box(0); var kw = Add(ItemKind.Text, 0, "6.6", new P3(2500, 2500)); var slab = Box(10000); Add(ItemKind.Text, 2, "6.6", new P3(12500, 2500)); var signed = Box(20000); Add(ItemKind.Text, 0, "+6.60", new P3(22500, 2500));
            var tray = Add(ItemKind.Curve, 1, null, Enumerable.Range(0, 20).Select(i => new P3(i * 500, 9000 + i % 2)).ToArray()); Add(ItemKind.Text, 1, "19", new P3(5000, 9000));
            LevelRecognizer.Run(d);
            Ok(!rack.HasLevel && !kw.HasLevel, "a plain 6.6 in an equipment box is not a level"); Ok(slab.Level == 6.6, "a plain 6.6 on a level layer is"); Ok(signed.Level == 6.6, "+6.60 is"); Ok(!tray.HasLevel, "one stray number on a line is not a contour label");
        }

        private static void TestShapes() => CheckShapes(Shapes);
        private static void TestBinaryDxf() => CheckShapes(Load(Res("fixture.shapes-binary"), "b.dxf"));
        private static void CheckShapes(Drawing d)
        {
            Near(d.Unit, 0.001, 0, "mm drawing");
            Item One(string l) => On(d, l)[0];
            var arcs = On(d, "ARC-HATCH");
            foreach (var a in arcs) Near(LevelRecognizer.Size(a) / 1e6, Math.PI * 12.5, 0.1, "half-circle hatch area");
            Ok(arcs[0].MaxX > arcs[0].MinX && Math.Abs(arcs[0].MaxX - arcs[1].MaxX) < 50 , "clockwise arc bulges the same way as counter-clockwise");
            Near(One("BULGE").MaxX + d.OriginX, 205000, 20, "bulge goes to the right of an upward line");
            var b = One("BLOCK-LAYER"); // INNER at (5,0) turned 90°, OUTER scaled 2 at (300,0,4): from (310,0,4) to (310,20,6)
            Near(b.Rings[0][1].X + d.OriginX, 310000, 1e-6, "block x"); Near(b.Rings[0][1].Y + d.OriginY, 20000, 1e-6, "block y"); Near(b.LevelMax, 6, 1e-9, "block z"); Near(b.Level, 4, 1e-9, "block z start");
            var mir = One("MIRROR"); Near(mir.MinX + d.OriginX, 400000, 1e-6, "mirrored x"); Near(mir.Level, 5, 1e-9, "mirrored z");
            var ar = On(d, "AREA");
            Near(ar[0].Level, 3.5, 0, "+3500 text"); Near(ar[1].Level, 4.25, 0, "FFL beats SSL"); Ok(!ar[2].HasLevel && ar[2].Note != null, "two different levels inside: not guessed");
            Near(One("平台").Level, 8.8, 0, "Chinese text and layer");
            Ok(One("SOLID2D").Level == 6 && One("SOLID2D").Kind == ItemKind.Hatch, "2D solid");
            Ok(On(d, "DIM").All(i => !i.HasLevel), "dimension text is not a level");
        }

        private static void TestDwgVersions()
        {
            foreach (var v in new[] { ACadVersion.AC1015, ACadVersion.AC1018, ACadVersion.AC1024, ACadVersion.AC1027, ACadVersion.AC1032 })
                foreach (var f in new[] { "LevelCut.sample.dxf", "fixture.shapes" })
                {
                    var doc = DxfReader.Read(new MemoryStream(Res(f)));
                    doc.Header.Version = v; doc.Header.CurrentDimensionStyleName = "Standard"; doc.Header.CodePage = "ANSI_950";
                    var ms = new MemoryStream();
                    using (var w = new DwgWriter(ms, doc)) { w.Configuration.CloseStream = false; w.Write(); }
                    if (v == ACadVersion.AC1032 && f.StartsWith("Level")) { var dir = Path.Combine(Path.GetTempPath(), "levelcut-tests"); Directory.CreateDirectory(dir); File.WriteAllBytes(Path.Combine(dir, "sample.dwg"), ms.ToArray()); }
                    var d = Load(ms.ToArray(), v + ".dwg");
                    var before = _failed;
                    if (f.StartsWith("Level")) CheckSample(d); else CheckShapes(d);
                    if (_failed != before) Console.WriteLine($"      (in {v}, {f})");
                }
        }

        private static void TestBadFiles()
        {
            void Bad(byte[] b, string part) { try { DrawingReader.Read(b, "x"); Ok(false, "should refuse: " + part); } catch (DrawingException e) { Ok(e.Message.Contains(part), "message: " + e.Message); } }
            Bad(Encoding.ASCII.GetBytes("hello there"), "not a DWG or DXF");
            Bad(Encoding.ASCII.GetBytes("AC1012 and the rest"), "R13 or older");
            Bad(Encoding.ASCII.GetBytes("AC1032").Concat(new byte[500]).ToArray(), "could not be read");
        }

        // ------------------------------------------------------------ sections

        private static void TestSampleSection()
        {
            var d = Sample; const double E = 835200, N = 818400;
            var r = Cut(d, null, E + 50, N + 12, E + 50, N + 100);
            Near(r.Length, 88, 1e-6, "length");
            Ok(r.Crossings.Count >= 8, "contours crossed: " + r.Crossings.Count);
            foreach (var c in r.Crossings.Where(c => d.Layers[d.Items[c.Item].Layer].Name == "TOPO-CONTOUR")) Near(c.Z, SampleGround(50, 12 + c.S), 0.15, "crossing at " + c.S);
            Ok(r.Ground.Count > 5, "ground drawn");
            double worst = 0; for (double s = 8; s < 80; s += 0.5) worst = Math.Max(worst, Math.Abs((SheetBuilder.GroundAt(r, s) ?? 99) - SampleGround(50, 12 + s)));
            Ok(worst < 0.5, $"ground within half a contour interval everywhere, worst {worst:0.00} m");
            foreach (var c in r.Crossings) Near(SheetBuilder.GroundAt(r, c.S) ?? -99, c.Z, 0.02, $"ground passes through the crossing at {c.S:0.0}");
            Ok(r.Slabs.Count == 2, "two slabs, hatch and outline counted once: " + r.Slabs.Count);
            Near(r.Slabs[0].S0, 12, 0.001, "platform starts"); Near(r.Slabs[0].S1, 32, 0.001, "platform ends"); Near(r.Slabs[0].Z0, 14.5, 0, "platform level");
            Near(r.Slabs[1].S0, 38, 0.001, "slab starts"); Near(r.Slabs[1].S1, 58, 0.001, "slab ends");
            Ok(r.Marks.Count >= 1 && r.Marks.All(m => double.IsNaN(m.Z)), "wall crossed without level");
            // bent line, and reversed line
            var bent = Cut(d, null, E + 50, N + 12, E + 50, N + 60, E + 100, N + 60);
            Near(bent.Length, 98, 1e-6, "bent length"); Ok(bent.Bends.Count == 1 && Math.Abs(bent.Bends[0] - 48) < 1e-6, "bend");
            Near(bent.Slabs.Where(s => s.Z0 == 21.5).Sum(s => s.S1 - s.S0), 10 + 34, 0.01, "slab carries round the bend");
            var back = Cut(d, null, E + 50, N + 100, E + 50, N + 12);
            Near(SheetBuilder.GroundAt(back, 40) ?? 0, SheetBuilder.GroundAt(r, 48) ?? 1, 0.01, "same ground from the other end");
            var plain = Cut(d, new CutOptions { Surface = false }, E + 50, N + 12, E + 50, N + 100);
            Ok(plain.Ground.Count == plain.Crossings.Count - 1, "crossings only: straight lines between them");
        }

        private static void TestShapeSections()
        {
            var d = Shapes;
            var r = Cut(d, null, -5, 0.001, 830, 0.001); // through everything, 1 mm up
            SecSpan S(double x) => r.Slabs.First(s => s.S0 - 5 <= x && s.S1 - 5 >= x);
            r = Cut(d, null, -5, 10.0 / 3, 830, 10.0 / 3);
            Near(S(2).Z0, 3, 1e-9, "arc hatch"); Near(S(2).S1 - 5, Math.Sqrt(25 - 100.0 / 9), 0.01, "arc edge");
            var hole = Cut(d, null, 90, 10, 130, 10);
            Ok(hole.Slabs.Count == 2, "hole splits the hatch"); Near(hole.Slabs[0].S1, 15, 1e-6, "hole starts"); Near(hole.Slabs[1].S0, 25, 1e-6, "hole ends");
            var face = Cut(d, null, 495, 4, 515, 4).Faces;
            Near(face.Min(f => f.S0), 5, 1e-6, "face starts"); Near(face.Max(f => f.S1), 15, 1e-6, "face ends");
            foreach (var f in face) { Near(f.Z0, f.S0 + 5, 1e-6, "face level"); Near(f.Z1, f.S1 + 5, 1e-6, "face level"); }
            var wall = Cut(d, null, 690, 5, 710, 5);
            Ok(wall.Walls.Count == 1, "extruded wall"); Near(wall.Walls[0].S0, 10, 1e-6, "wall at"); Near(wall.Walls[0].Z1, 4, 1e-9, "wall top");
            Ok(!r.Crossings.Concat(r.Marks).Any(c => d.Layers[d.Items[c.Item].Layer].Name == "OFF-LAYER"), "hidden layer not cut");
            // starting inside an area, and running along an edge
            var inside = Cut(d, null, 605, 5, 700.5, 5); Near(inside.Slabs[0].S0, 0, 1e-9, "starts inside"); Near(inside.Slabs[0].S1, 5, 1e-6, "ends");
            Cut(d, null, 590, 0, 615, 0); Cut(d, null, 600, -5, 600, 20);
            var corner = Cut(d, null, 595, -5, 615, 15); Near(corner.Slabs.Where(s => s.Z0 == 3.5).Sum(s => s.S1 - s.S0), 10 * Math.Sqrt(2), 1e-6, "through both corners");
        }

        private static void TestDelaunay()
        {
            var rnd = new Random(7); const int n = 20000;
            var x = new double[n]; var y = new double[n];
            for (int i = 0; i < n; i++) { x[i] = rnd.NextDouble() * 100; y[i] = i % 3 == 0 ? Math.Round(rnd.NextDouble() * 50) : rnd.NextDouble() * 50; }
            var t = new Delaunay(x, y).Triangles; double area = 0; var used = new HashSet<int>();
            for (int i = 0; i < t.Length; i += 3) { int a = t[i], b = t[i + 1], c = t[i + 2]; area += Math.Abs((x[b] - x[a]) * (y[c] - y[a]) - (x[c] - x[a]) * (y[b] - y[a])) / 2; used.Add(a); used.Add(b); used.Add(c); }
            Near(area, 5000, 25, "triangles cover the box once"); Ok(used.Count > n * 0.999, "all points used");
            Ok(new Delaunay(new double[] { 0, 1, 2, 3 }, new double[] { 0, 0, 0, 0 }).Triangles.Length == 0, "points in a line give no triangles");
            var gx = new double[2500]; var gy = new double[2500]; for (int i = 0; i < 2500; i++) { gx[i] = i % 50; gy[i] = i / 50; }
            t = new Delaunay(gx, gy).Triangles; area = 0; for (int i = 0; i < t.Length; i += 3) { int a = t[i], b = t[i + 1], c = t[i + 2]; area += Math.Abs((gx[b] - gx[a]) * (gy[c] - gy[a]) - (gx[c] - gx[a]) * (gy[b] - gy[a])) / 2; }
            Near(area, 49 * 49, 1e-6, "regular grid");
        }

        // ------------------------------------------------------------ output

        private static Sheet MakeSheet(out SectionResult r, SheetOptions? o = null)
        {
            r = Cut(Sample, null, 835250, 818412, 835250, 818500);
            return SheetBuilder.Build(r, Sample, o ?? new SheetOptions { H = 250, V = 250, Title = "Section A-A' 平台剖面", Source = "sample.dxf", Marks = true });
        }

        private static void TestSheet()
        {
            var s = MakeSheet(out var r);
            Ok(s.Fits && s.W == 420 && s.H == 297, "fits A3");
            Near(s.NeedW, 352, 1e-6, "88 m at 1:250 is 352 mm");
            Ok(!MakeSheet(out _, new SheetOptions { H = 100, V = 100 }).Fits, "too big at 1:100");
            Near(SheetBuilder.FitScale(r, new SheetOptions { H = 1, V = 1 }), 250, 0, "best fit scale on A3");
            var fit = MakeSheet(out _, new SheetOptions { H = 100, V = 100, Paper = "fit" }); Ok(fit.Fits && fit.W > 880, "paper grows to fit");
            var ex = MakeSheet(out _, new SheetOptions { H = 500, V = 100 }); Near(ex.Sy / ex.Sx, 5, 1e-9, "exaggeration");
            foreach (var p in s.Prims) for (int i = 0; i + 1 < p.Pts.Length; i += 2) Ok(p.Pts[i] >= 9.9 && p.Pts[i] <= 410.1 && p.Pts[i + 1] >= 9.9 && p.Pts[i + 1] <= 287.1, $"{p.Layer} inside the border");
        }

        private static void TestExports()
        {
            var s = MakeSheet(out var r);
            var dir = Path.Combine(Path.GetTempPath(), "levelcut-tests"); Directory.CreateDirectory(dir);
            var pdf = Exporters.Pdf(s); File.WriteAllBytes(Path.Combine(dir, "section.pdf"), pdf);
            Ok(Encoding.ASCII.GetString(pdf, 0, 8) == "%PDF-1.4", "pdf");
            Ok(Encoding.ASCII.GetString(pdf).Contains("/MediaBox[0 0 1190.5512 841.8898]"), "A3 page size");
            File.WriteAllText(Path.Combine(dir, "section.svg"), Exporters.Svg(s));
            var png = Exporters.Png(s, 150); File.WriteAllBytes(Path.Combine(dir, "section.png"), png);
            using (var b = new System.Drawing.Bitmap(new MemoryStream(png))) Ok(b.Width == 2480 && b.Height == 1754, $"png {b.Width}x{b.Height}");
            foreach (var mm in new[] { false, true })
            {
                var dxf = Exporters.Dxf(s, mm); var dwg = Exporters.Dwg(s, mm);
                File.WriteAllBytes(Path.Combine(dir, mm ? "section-mm.dxf" : "section.dxf"), dxf); File.WriteAllBytes(Path.Combine(dir, mm ? "section-mm.dwg" : "section.dwg"), dwg);
                foreach (var file in new[] { dxf, dwg })
                {
                    var d = DrawingReader.Read(file, "x"); var u = mm ? 1000 : 1;
                    var slab = On(d, "LC-SLAB").OrderBy(i => i.MinX).First();
                    Near(slab.MinX + d.OriginX, 12 * u, 1e-3 * u, "slab at true chainage"); Near(slab.MinY + d.OriginY, 14.5 * u, 1e-3 * u, "slab at true level"); Near(slab.MaxX + d.OriginX, 32 * u, 1e-3 * u, "slab end");
                    Ok(!d.Layers.Any(l => l.Name.Contains("BORDER")), "no paper border in CAD");
                    Near(d.Unit, mm ? 0.001 : 1, 0, "CAD unit");
                }
            }
            var csv = Encoding.UTF8.GetString(Exporters.Csv(r, Sample)); File.WriteAllText(Path.Combine(dir, "section.csv"), csv);
            Ok(csv.Contains("Slab or area,12.000,32.000,14.500,14.500"), "csv slab row");
            var many = Encoding.UTF8.GetString(Exporters.LevelsCsv(Sample)); Ok(many.Contains("'+") || !many.Contains(",+"), "no spreadsheet formulas");
        }

        // ------------------------------------------------------------ calls from the page

        private sealed class FakeShell : IShell
        {
            public string Dir = Path.Combine(Path.GetTempPath(), "levelcut-api-" + Guid.NewGuid().ToString("N")); public string? Saved;
            public string? PickDrawing() => null; public string? PickSave(string n, string e) { Directory.CreateDirectory(Dir); return Saved = Path.Combine(Dir, Path.GetFileName(n)); }
            public void Reveal(string p) { } public string? TakeStartFile() => null; public string StateFolder => Dir;
        }

        private static void TestApi()
        {
            var shell = new FakeShell(); var api = new Api(shell); var js = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            Dictionary<string, object> Call(string p, object? o = null, int want = 200, byte[]? raw = null)
            {
                var r = api.Handle("/api/" + p, "name=sample.dxf", raw ?? (o == null ? new byte[0] : Encoding.UTF8.GetBytes(js.Serialize(o))));
                var t = Encoding.UTF8.GetString(r.Body); Ok(r.Status == want, $"{p}: {r.Status} {(r.Status != 200 ? t : "")}");
                return js.Deserialize<Dictionary<string, object>>(t);
            }
            Call("section", new { line = new[] { 0, 0, 1, 1 } }, 400);
            Call("open", null, 400, Encoding.ASCII.GetBytes("junk"));
            var scene = Call("open", null, 200, Res("LevelCut.sample.dxf"));
            Ok(((System.Collections.ArrayList)scene["items"]).Count == Sample.Items.Count, "scene items");
            double x = 835250 - Sample.OriginX, y0 = 818412 - Sample.OriginY, y1 = 818500 - Sample.OriginY; var line = new[] { x, y0, x, y1 };
            var sec = Call("section", new { line, scale = 250, paper = "A3" }); Ok((bool)sec["fits"] && ((string)sec["svg"]).StartsWith("<svg"), "section");
            Near(Convert.ToDouble(Call("section", new { line, fit = true, paper = "A4", exaggeration = 2 })["scale"]), 400, 0, "fit scale A4");
            foreach (var f in new[] { "pdf", "svg", "png", "dxf", "dwg", "csv" }) { var r = Call("export", new { line, scale = 250, paper = "A3", format = f, dpi = 100, name = "B/1" }); Ok(File.Exists((string)r["path"]) && Convert.ToInt32(r["size"]) > 500, "export " + f + " " + r["path"]); }
            Call("export", new { line, scale = 50, paper = "A4", format = "pdf" }, 400);
            Call("export", new { line, scale = 250, format = "exe" }, 400); Call("section", new { line, scale = 0 }, 400); Call("section", new { line = new[] { 1, 2 } }, 400);
            Call("section", new { line, hash = "other" }, 400); Call("nothing", new { }, 404); Call("item", new { id = 999999 }, 400);
            // set a level by hand, save, open again: it is still there
            var bare = On(Sample, "PLATFORM")[2].Id;
            Call("level", new { ids = new[] { bare }, level = 11.25 }); Call("layer", new { layer = Sample.Layers.FindIndex(l => l.Name == "PLATFORM"), depth = 0.3 }); Call("state", new { page = new { hello = 1 } });
            scene = Call("open", null, 200, Res("LevelCut.sample.dxf")); Ok(((Dictionary<string, object>)scene["state"]).ContainsKey("hello"), "page state kept");
            Near(Convert.ToDouble(Call("item", new { id = bare })["level"]), 11.25, 0, "level kept");
            Call("reset", new { }); Ok(Call("item", new { id = bare })["level"] == null, "reset");
            var along = Call("along", new { line, start = 100, step = 5 }); Ok(Convert.ToInt32(along["count"]) > 5 && (string)along["layer"] == "TOPO-CONTOUR", "numbered along the line");
            Call("levels.csv", new { }); Ok(File.ReadAllText(shell.Saved!).Contains("set by hand"), "levels csv");
            Directory.Delete(shell.Dir, true);
        }

        private static void TestLargeDrawing()
        {
            // 60,000 contours, 1.2 million points.
            var d = new Drawing { Name = "big", Width = 3000, HeightY = 3000 }; d.Layers.Add(new LayerInfo { Name = "CONTOUR" });
            for (int i = 0; i < 60000; i++)
            {
                double x = i % 245 * 12, y = i / 245 * 12, z = 5 + x * 0.05 + y * 0.02; var r = new P3[20];
                for (int k = 0; k < 20; k++) r[k] = new P3(x + k * 0.6 * 0.4, y + k * 0.6, z + (k * 0.24 * 0.05 + k * 0.6 * 0.02));
                var it = new Item { Id = i, Kind = ItemKind.Curve, Type = "LINE" }; it.Rings.Add(r); it.Bound(); d.Items.Add(it);
            }
            var w = Stopwatch.StartNew(); LevelRecognizer.Run(d); var t1 = w.ElapsedMilliseconds; w.Restart();
            var c = Cut(d, null, 100, 100, 2900, 2900); Console.WriteLine($"      recognise {t1} ms, cut {w.ElapsedMilliseconds} ms");
            Near(SheetBuilder.GroundAt(c, 1000) ?? 0, 5 + (100 + 1000 / Math.Sqrt(2)) * 0.07, 0.05, "plane level"); Ok(w.ElapsedMilliseconds < 20000, "fast enough");
        }
    }
}
