using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace LevelCut.Core
{
    /// <summary>What the page needs from the window around it.</summary>
    public interface IShell
    {
        /// <summary>Asks for a drawing; null if cancelled.</summary>
        string? PickDrawing();
        /// <summary>Asks where to save; null if cancelled.</summary>
        string? PickSave(string suggestedName, string extension);
        void Reveal(string path);
        /// <summary>A drawing named on the command line, once.</summary>
        string? TakeStartFile();
        string StateFolder { get; }
    }

    public sealed class ApiReply
    {
        public int Status = 200;
        public string Type = "application/json; charset=utf-8";
        public byte[] Body = new byte[0];
    }

    /// <summary>The page talks to the app through these calls. One drawing is open at a time.</summary>
    public sealed class Api
    {
        private const long MaxFile = 1024L * 1024 * 1024;
        private readonly IShell _shell;
        private readonly object _gate = new object();
        private Drawing? _d;
        private string? _folder;

        public Api(IShell shell) => _shell = shell;

        public ApiReply Handle(string path, string query, byte[] body)
        {
            lock (_gate)
                try
                {
                    var r = Route(path, query, body);
                    return r as ApiReply ?? new ApiReply { Body = Encoding.UTF8.GetBytes(r as string ?? Json(r)) };
                }
                catch (DrawingException e) { return Error(400, e.Message); }
                catch (OutOfMemoryException) { return Error(500, "The PC ran out of memory for this drawing."); }
                catch (UnauthorizedAccessException) { return Error(400, "Windows did not allow access to that file or folder."); }
                catch (IOException e) { return Error(400, e.Message); }
                catch (Exception e) { return Error(500, "Something went wrong: " + e.Message); }
        }

        private static ApiReply Error(int status, string message) => new ApiReply { Status = status, Body = Encoding.UTF8.GetBytes(Json(new Dictionary<string, object?> { ["error"] = message })) };
        private static JavaScriptSerializer Js() => new JavaScriptSerializer { MaxJsonLength = int.MaxValue, RecursionLimit = 64 };
        private static string Json(object? o) => Js().Serialize(o);

        private object? Route(string path, string query, byte[] body)
        {
            switch (path)
            {
                case "/api/open": return Open(body, Uri.UnescapeDataString(query.StartsWith("name=", StringComparison.Ordinal) ? query.Substring(5) : "drawing.dxf"), null);
                case "/api/start": { var f = _shell.TakeStartFile(); return f == null ? (object)new Dictionary<string, object?>() : OpenFile(f); }
                case "/api/pick": { var f = _shell.PickDrawing(); return f == null ? (object)new Dictionary<string, object?>() : OpenFile(f); }
                case "/api/sample":
                    using (var s = typeof(Api).Assembly.GetManifestResourceStream("LevelCut.sample.dxf") ?? throw new DrawingException("The sample is missing from this build."))
                    using (var m = new MemoryStream()) { s.CopyTo(m); return Open(m.ToArray(), "Sample site.dxf", null); }
            }
            var q = body.Length == 0 ? new Args(new Dictionary<string, object>()) : new Args(Js().Deserialize<Dictionary<string, object>>(Encoding.UTF8.GetString(body)));
            var d = _d ?? throw new DrawingException("Open a drawing first.");
            if (q.Str("hash") is string h && h.Length > 0 && h != d.Hash) throw new DrawingException("Another drawing has been opened since.");
            switch (path)
            {
                case "/api/unit":
                    var u = q.Num("unit") ?? 0;
                    if (!(u > 0) || u > 10000) throw new DrawingException("That is not a usable unit.");
                    d.Unit = u; d.UnitSource = "set by you"; LevelRecognizer.Run(d); return Levels(d);
                case "/api/layer":
                    {
                        var l = d.Layers[Index(q.Num("layer"), d.Layers.Count)];
                        if (q.Has("visible")) l.Visible = q.Bool("visible");
                        if (q.Has("role")) l.Role = (Role)Index(q.Num("role"), 5);
                        if (q.Has("level")) l.Level = Level(q.Num("level"));
                        if (q.Has("depth")) l.Depth = Math.Max(0, Math.Min(1000, q.Num("depth") ?? 0));
                        LevelRecognizer.Run(d); return Levels(d);
                    }
                case "/api/visible":
                    {
                        var on = q.Bool("visible");
                        foreach (var l in d.Layers) l.Visible = on;
                        return Levels(d);
                    }
                case "/api/level":
                    {
                        var ids = q.Ints("ids").Select(i => Index(i, d.Items.Count)).ToList();
                        foreach (var id in ids)
                            if (q.Bool("reset")) d.Overrides.Remove(id); else d.Overrides[id] = Level(q.Num("level")) ?? double.NaN;
                        LevelRecognizer.Run(d); return Levels(d);
                    }
                case "/api/along": return Along(d, q);
                case "/api/item": return ItemInfo(d, d.Items[Index(q.Num("id"), d.Items.Count)]);
                case "/api/section":
                    {
                        var r = SectionCutter.Cut(d, Line(q), Cut(q));
                        var o = SheetOf(q, d);
                        if (q.Bool("fit")) { o.H = SheetBuilder.FitScale(r, o); o.V = o.H / Math.Max(0.01, q.Num("exaggeration") ?? 1); }
                        return SectionJson(r, SheetBuilder.Build(r, d, o), d);
                    }
                case "/api/export": return Export(d, q);
                case "/api/levels.csv": return Save(d, Path.GetFileNameWithoutExtension(d.Name) + " levels", "csv", Exporters.LevelsCsv(d));
                case "/api/state": SaveState(d, q); return new Dictionary<string, object?>();
                case "/api/reset":
                    d.Overrides.Clear();
                    foreach (var l in d.Layers) { l.Role = Role.Auto; l.Level = null; l.Depth = 0; }
                    LevelRecognizer.Run(d); return Levels(d);
                case "/api/reveal":
                    if (q.Str("path") is string p && File.Exists(p) && p == _lastSaved) _shell.Reveal(p);
                    return new Dictionary<string, object?>();
            }
            return Error(404, "Unknown request.");
        }

        private static int Index(double? v, int n)
        {
            if (v == null || double.IsNaN(v.Value) || v < 0 || v >= n) throw new DrawingException("That object is not in this drawing.");
            return (int)v.Value;
        }
        private static double? Level(double? v)
        {
            if (v == null) return null;
            if (double.IsNaN(v.Value) || Math.Abs(v.Value) >= 9000) throw new DrawingException("Levels must be between -9000 and 9000 metres.");
            return v;
        }

        // ------------------------------------------------------------ opening

        private object OpenFile(string path)
        {
            var info = new FileInfo(path);
            if (!info.Exists) throw new DrawingException("The file is not there any more: " + path);
            if (info.Length > MaxFile) throw new DrawingException("The file is over 1 GB, which is too big to open here.");
            // AutoCAD may have it open: share everything.
            using var f = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            using var m = new MemoryStream((int)Math.Min(int.MaxValue - 64, info.Length));
            f.CopyTo(m);
            return Open(m.ToArray(), info.Name, info.DirectoryName);
        }

        private object Open(byte[] bytes, string name, string? folder)
        {
            if (bytes.Length == 0) throw new DrawingException("The file is empty.");
            var d = DrawingReader.Read(bytes, name);
            var state = LoadState(d);
            LevelRecognizer.Run(d);
            _d = d; _folder = folder;
            return Scene(d, state);
        }

        private static string Num(double v, int dp = 3) => double.IsNaN(v) || double.IsInfinity(v) ? "null" : Math.Round(v, dp).ToString("R", CultureInfo.InvariantCulture);

        /// <summary>Appends a rounded number; much faster than ToString for the millions of coordinates in a big drawing.</summary>
        private static void Coord(StringBuilder b, double v, long scale)
        {
            var n = (long)Math.Round(v * scale);
            if (n < 0) { b.Append('-'); n = -n; }
            b.Append(n / scale);
            var f = n % scale;
            if (f == 0) return;
            b.Append('.');
            for (var k = scale / 10; k > 0 && f > 0; k /= 10) { b.Append((char)('0' + f / k)); f %= k; }
        }

        private string Scene(Drawing d, object? state)
        {
            // Six or seven significant figures are plenty on screen: keep the text short.
            var dp = Math.Max(0, Math.Min(8, 6 - (int)Math.Floor(Math.Log10(Math.Max(1e-6, Math.Max(d.Width, d.HeightY))))));
            var scale = (long)Math.Pow(10, dp);
            var b = new StringBuilder(d.Items.Count * 60 + 1000);
            b.Append("{\"name\":").Append(Json(d.Name)).Append(",\"hash\":\"").Append(d.Hash).Append("\",\"version\":").Append(Json(d.Version))
             .Append(",\"origin\":[").Append(Num(d.OriginX)).Append(',').Append(Num(d.OriginY)).Append("],\"size\":[").Append(Num(d.Width, dp)).Append(',').Append(Num(d.HeightY, dp))
             .Append("],\"warnings\":").Append(Json(d.Warnings)).Append(",\"state\":").Append(Json(state)).Append(",\"items\":[");
            for (int i = 0; i < d.Items.Count; i++)
            {
                var it = d.Items[i];
                if (i > 0) b.Append(',');
                b.Append('[').Append((int)it.Kind).Append(',').Append(it.Layer).Append(',').Append(it.Color).Append(',').Append(it.Solid ? 1 : 0).Append(",[");
                for (int r = 0; r < it.Rings.Count; r++)
                {
                    b.Append(r > 0 ? ",[" : "[");
                    for (int k = 0; k < it.Rings[r].Length; k++) { if (k > 0) b.Append(','); Coord(b, it.Rings[r][k].X, scale); b.Append(','); Coord(b, it.Rings[r][k].Y, scale); }
                    b.Append(']');
                }
                b.Append(']');
                if (it.Text != null) b.Append(',').Append(Json(it.Text)).Append(',').Append(Num(it.Height, dp + 1)).Append(',').Append(Num(it.Rotation, 4)).Append(',').Append(Num(it.Width, dp + 1));
                b.Append(']');
            }
            b.Append("],\"levels\":").Append(Levels(d)).Append('}');
            return b.ToString();
        }

        /// <summary>Everything that changes when levels or settings change.</summary>
        private static string Levels(Drawing d)
        {
            var n = d.Layers.Count;
            var count = new int[n]; var got = new int[n]; var low = new int[n]; var lo = new double[n]; var hi = new double[n]; var roles = new int[n, 5];
            for (int i = 0; i < n; i++) { lo[i] = double.MaxValue; hi[i] = double.MinValue; }
            var b = new StringBuilder(d.Items.Count * 16 + 1000);
            b.Append("{\"unit\":").Append(d.Unit.ToString("R", CultureInfo.InvariantCulture)).Append(",\"unitSource\":").Append(Json(d.UnitSource)).Append(",\"items\":[");
            for (int i = 0; i < d.Items.Count; i++)
            {
                var it = d.Items[i];
                var role = LevelRecognizer.RoleOf(d, it);
                var levellable = !it.NoLevel && (it.Kind != ItemKind.Text || it.HasLevel) && (it.Kind != ItemKind.Point || it.HasLevel) && !(it.Kind == ItemKind.Curve && !it.HasLevel && it.AutoRole == Role.Ignore);
                if (levellable) { count[it.Layer]++; roles[it.Layer, (int)role] += it.HasLevel ? 1000 : 1; } // what has a level decides how the layer is described
                if (it.HasLevel) { got[it.Layer]++; lo[it.Layer] = Math.Min(lo[it.Layer], it.Level); hi[it.Layer] = Math.Max(hi[it.Layer], it.LevelMax); if (it.Confidence == 1) low[it.Layer]++; }
                if (i > 0) b.Append(',');
                if (!it.HasLevel) b.Append(levellable ? "0" : "1"); // 0: no level found; 1: never has one
                else b.Append('[').Append(Num(it.Level)).Append(',').Append(Num(it.LevelMax)).Append(',').Append((int)it.Source).Append(',').Append(it.Confidence).Append(',').Append((int)role).Append(']');
            }
            b.Append("],\"layers\":[");
            for (int i = 0; i < n; i++)
            {
                var l = d.Layers[i];
                if (i > 0) b.Append(',');
                var main = 0; for (int r = 1; r < 5; r++) if (roles[i, r] > roles[i, main]) main = r;
                b.Append(Json(new Dictionary<string, object?>
                {
                    ["name"] = l.Name, ["color"] = l.Color, ["visible"] = l.Visible, ["role"] = (int)l.Role, ["auto"] = main, ["level"] = l.Level, ["depth"] = l.Depth,
                    ["count"] = count[i], ["found"] = got[i], ["low"] = low[i], ["min"] = got[i] > 0 ? Math.Round(lo[i], 3) : (double?)null, ["max"] = got[i] > 0 ? Math.Round(hi[i], 3) : (double?)null,
                }));
            }
            return b.Append("]}").ToString();
        }

        private static object ItemInfo(Drawing d, Item it) => new Dictionary<string, object?>
        {
            ["id"] = it.Id, ["type"] = it.Type, ["handle"] = it.Handle, ["layer"] = d.Layers[it.Layer].Name, ["block"] = it.Block, ["pattern"] = it.Pattern, ["text"] = it.Text,
            ["source"] = (int)it.Source, ["confidence"] = it.Confidence, ["level"] = it.HasLevel ? it.Level : (double?)null, ["levelMax"] = it.HasLevel ? it.LevelMax : (double?)null,
            ["role"] = (int)LevelRecognizer.RoleOf(d, it), ["note"] = it.Note, ["thickness"] = it.Thickness * d.Unit,
            // Level at each corner, for showing the level of a single segment.
            ["z"] = it.PerVertex && it.LevelMax - it.Level > LevelRecognizer.Zero ? it.Rings.Take(200).Select(r => r.Take(5000).Select(p => Math.Round(p.Z * d.Unit, 3)).ToArray()).ToArray() : null,
        };

        /// <summary>Numbers a run of contours: the line crosses them in order, and each gets the next level.</summary>
        private static object Along(Drawing d, Args q)
        {
            var line = Line(q);
            double start = Level(q.Num("start")) ?? throw new DrawingException("Give the first contour's level."), step = q.Num("step") ?? 1;
            var hits = new List<KeyValuePair<double, Item>>();
            double s0 = 0;
            for (int i = 0; i + 1 < line.Count; i++)
            {
                P3 a = line[i], b = line[i + 1]; var len = P3.Dist2D(a, b);
                if (len <= 0) continue;
                foreach (var it in d.Items)
                {
                    if (it.Kind != ItemKind.Curve && it.Kind != ItemKind.Area || it.NoLevel || !d.Layers[it.Layer].Visible) continue;
                    if (Math.Max(a.X, b.X) < it.MinX || Math.Min(a.X, b.X) > it.MaxX || Math.Max(a.Y, b.Y) < it.MinY || Math.Min(a.Y, b.Y) > it.MaxY) continue;
                    var r = it.Rings[0];
                    for (int k = 0; k < (it.Closed ? r.Length : r.Length - 1); k++)
                    {
                        P3 p = r[k], e = r[(k + 1) % r.Length];
                        double dx = b.X - a.X, dy = b.Y - a.Y, ex = e.X - p.X, ey = e.Y - p.Y, den = dx * ey - dy * ex;
                        if (den == 0) continue;
                        double t = ((p.X - a.X) * ey - (p.Y - a.Y) * ex) / den, w = ((p.X - a.X) * dy - (p.Y - a.Y) * dx) / den;
                        if (t >= 0 && t <= 1 && w >= 0 && w < 1) hits.Add(new KeyValuePair<double, Item>(s0 + t * len, it));
                    }
                }
                s0 += len;
            }
            hits.Sort((x, y) => x.Key.CompareTo(y.Key));
            if (hits.Count == 0) throw new DrawingException("The line crosses no contours.");
            var layer = hits[0].Value.Layer; var seen = new HashSet<int>(); var level = start;
            foreach (var h in hits)
            {
                if (h.Value.Layer != layer || !seen.Add(h.Value.Id)) continue;
                d.Overrides[h.Value.Id] = Math.Round(Level(level)!.Value, 6); level += step;
            }
            LevelRecognizer.Run(d);
            return "{\"count\":" + seen.Count + ",\"last\":" + Num(level - step) + ",\"layer\":" + Json(d.Layers[layer].Name) + ",\"levels\":" + Levels(d) + "}";
        }

        // ------------------------------------------------------------ section

        private static List<P3> Line(Args q)
        {
            var v = q.Nums("line");
            if (v.Count < 4 || v.Count > 400 || v.Any(x => double.IsNaN(x) || Math.Abs(x) > 1e12)) throw new DrawingException("Draw a section line with at least two points.");
            var l = new List<P3>();
            for (int i = 0; i + 1 < v.Count; i += 2) l.Add(new P3(v[i], v[i + 1]));
            return l;
        }

        private static CutOptions Cut(Args q) => new CutOptions { Surface = !q.Has("surface") || q.Bool("surface"), MaxGap = Math.Max(0, q.Num("gap") ?? 0) };

        private static SheetOptions SheetOf(Args q, Drawing d)
        {
            double h = q.Num("scale") ?? 200, ex = q.Num("exaggeration") ?? 1;
            if (!(h >= 1 && h <= 1000000)) throw new DrawingException("The scale must be between 1:1 and 1:1,000,000.");
            if (!(ex >= 0.1 && ex <= 100)) throw new DrawingException("The vertical exaggeration must be between 0.1 and 100.");
            return new SheetOptions
            {
                H = h, V = h / ex, Paper = q.Str("paper") ?? "A3", Landscape = !q.Has("landscape") || q.Bool("landscape"), Title = Cap(q.Str("title"), 80), Name = Cap(q.Str("name") ?? "A", 6),
                Source = Cap(q.Str("source") ?? d.Name, 80), DatumLabel = Cap(q.Str("datumLabel") ?? "mPD", 12), DatumLevel = Level(q.Num("datum")),
                Grid = !q.Has("grid") || q.Bool("grid"), Table = !q.Has("table") || q.Bool("table"), Marks = q.Bool("marks"), Frame = !q.Has("frame") || q.Bool("frame"), FillGround = !q.Has("fill") || q.Bool("fill"),
            };
        }
        private static string Cap(string? s, int n) { s = (s ?? "").Trim(); return s.Length > n ? s.Substring(0, n) : s; }

        private static object SectionJson(SectionResult r, Sheet s, Drawing d) => new Dictionary<string, object?>
        {
            ["svg"] = Exporters.Svg(s), ["w"] = s.W, ["h"] = s.H, ["x0"] = s.X0, ["y0"] = s.Y0, ["sx"] = s.Sx, ["sy"] = s.Sy, ["datum"] = s.Datum,
            ["scale"] = s.ScaleH, ["fits"] = s.Fits, ["need"] = new[] { Math.Round(s.NeedW), Math.Round(s.NeedH) }, ["room"] = new[] { Math.Round(s.RoomW), Math.Round(s.RoomH) },
            ["length"] = r.Length, ["min"] = r.HasLevels ? r.MinZ : (double?)null, ["max"] = r.HasLevels ? r.MaxZ : (double?)null,
            ["ground"] = r.Ground.Select(g => new[] { g.S0, g.Z0, g.S1, g.Z1 }).ToArray(), ["warnings"] = r.Warnings,
            ["crossings"] = r.Crossings.Select(c => new object[] { c.S, c.Z, c.Item, d.Layers[d.Items[c.Item].Layer].Name }).ToArray(),
            ["slabs"] = r.Slabs.Select(g => new object[] { g.S0, g.Z0, g.S1, g.Z1, g.Depth, g.Item, d.Layers[d.Items[g.Item].Layer].Name }).ToArray(),
            ["faces"] = r.Faces.Count, ["walls"] = r.Walls.Count, ["marks"] = r.Marks.Count,
        };

        private object Export(Drawing d, Args q)
        {
            var r = SectionCutter.Cut(d, Line(q), Cut(q));
            var fmt = (q.Str("format") ?? "").ToLowerInvariant();
            if (!r.HasLevels && fmt != "csv") throw new DrawingException("This section has no levels to draw. Move the line, or set levels first.");
            var o = SheetOf(q, d);
            var s = SheetBuilder.Build(r, d, o);
            var paper = fmt == "pdf" || fmt == "svg" || fmt == "png";
            if (paper && !s.Fits) throw new DrawingException($"The section does not fit {o.Paper} at 1:{o.H:0.##}. Choose a smaller scale, bigger paper, or “Fit paper to section”.");
            var mm = q.Bool("mm");
            var bytes = fmt switch
            {
                "pdf" => Exporters.Pdf(s), "svg" => Encoding.UTF8.GetBytes(Exporters.Svg(s)), "png" => Exporters.Png(s, (int)Math.Max(50, Math.Min(1200, q.Num("dpi") ?? 300))),
                "dxf" => Exporters.Dxf(s, mm), "dwg" => Exporters.Dwg(s, mm), "csv" => Exporters.Csv(r, d), _ => throw new DrawingException("Choose an output format."),
            };
            var name = Path.GetFileNameWithoutExtension(d.Name) + " Section " + o.Name + (paper ? " 1-" + o.H.ToString("0.##", CultureInfo.InvariantCulture) : "");
            return Save(d, name, fmt, bytes);
        }

        private string? _lastSaved;
        private object Save(Drawing d, string name, string ext, byte[] bytes)
        {
            foreach (var c in Path.GetInvalidFileNameChars().Concat("\\/:*?\"<>|")) name = name.Replace(c, '-');
            var path = _shell.PickSave(_folder == null ? name + "." + ext : Path.Combine(_folder, name + "." + ext), ext);
            if (path == null) return new Dictionary<string, object?>();
            try { File.WriteAllBytes(path, bytes); }
            catch (IOException e) { throw new DrawingException("The file could not be saved. If it is open in another program, close it there and try again. (" + e.Message + ")"); }
            _lastSaved = path;
            return new Dictionary<string, object?> { ["path"] = path, ["file"] = Path.GetFileName(path), ["size"] = bytes.Length };
        }

        // ------------------------------------------------------------ remembered settings, per drawing

        private string StatePath(Drawing d) => Path.Combine(_shell.StateFolder, d.Hash + ".json");

        private void SaveState(Drawing d, Args q)
        {
            var s = new Dictionary<string, object?>
            {
                ["unit"] = d.UnitSource == "set by you" ? d.Unit : (double?)null,
                ["levels"] = d.Overrides.ToDictionary(k => k.Key.ToString(CultureInfo.InvariantCulture), k => double.IsNaN(k.Value) ? null : (object)k.Value),
                ["layers"] = d.Layers.Select(l => new Dictionary<string, object?> { ["name"] = l.Name, ["visible"] = l.Visible, ["role"] = (int)l.Role, ["level"] = l.Level, ["depth"] = l.Depth }).ToList(),
                ["page"] = q.Raw("page"),
            };
            Directory.CreateDirectory(_shell.StateFolder);
            File.WriteAllText(StatePath(d), Json(s), new UTF8Encoding(false));
        }

        private object? LoadState(Drawing d)
        {
            try
            {
                var p = StatePath(d);
                if (!File.Exists(p)) return null;
                var q = new Args(Js().Deserialize<Dictionary<string, object>>(File.ReadAllText(p)));
                if (q.Num("unit") is double u && u > 0) { d.Unit = u; d.UnitSource = "set by you"; }
                if (q.Raw("levels") is Dictionary<string, object> lv)
                    foreach (var kv in lv)
                        if (int.TryParse(kv.Key, out var id) && id >= 0 && id < d.Items.Count) d.Overrides[id] = kv.Value == null ? double.NaN : Convert.ToDouble(kv.Value, CultureInfo.InvariantCulture);
                if (q.Raw("layers") is IEnumerable ls)
                    foreach (var x in ls.OfType<Dictionary<string, object>>())
                    {
                        var a = new Args(x);
                        var l = d.Layers.FirstOrDefault(y => y.Name == a.Str("name"));
                        if (l == null) continue;
                        l.Visible = a.Bool("visible"); l.Role = (Role)Index(a.Num("role"), 5); l.Level = Level(a.Num("level")); l.Depth = Math.Max(0, a.Num("depth") ?? 0);
                    }
                return q.Raw("page");
            }
            catch (Exception) { return null; } // a damaged settings file must never stop a drawing from opening
        }

        private sealed class Args
        {
            private readonly Dictionary<string, object> _a;
            public Args(Dictionary<string, object>? a) => _a = a ?? new Dictionary<string, object>();
            public bool Has(string k) => _a.ContainsKey(k);
            public object? Raw(string k) => _a.TryGetValue(k, out var v) ? v : null;
            public string? Str(string k) => Raw(k) as string;
            public bool Bool(string k) => Raw(k) is bool b && b;
            private static double D(object? v) => v is int || v is double || v is decimal || v is long ? Convert.ToDouble(v, CultureInfo.InvariantCulture) : throw new DrawingException("A number was expected.");
            public double? Num(string k) => Raw(k) is object v ? D(v) : (double?)null;
            public List<double> Nums(string k) => Raw(k) is IEnumerable e && !(e is string) ? e.Cast<object>().Select(D).ToList() : new List<double>();
            public List<double> Ints(string k) => Nums(k);
        }
    }
}
