using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace LevelCut.Core
{
    /// <summary>
    /// Gives every object a level where the drawing shows one. In order of trust: the user's own value, the object's Z,
    /// a label written on the line, level text inside the area, the layer name, then lines joined to a levelled one.
    /// </summary>
    public sealed class LevelRecognizer
    {
        public const double Zero = 0.0005;       // below half a millimetre counts as "drawn flat"
        private const double MaxLevel = 9000;    // metres; anything beyond is a drafting accident
        private readonly Drawing _d;
        private readonly double _u;
        private SegmentGrid? _grid;
        private readonly HashSet<int> _usedText = new HashSet<int>();

        private LevelRecognizer(Drawing d) { _d = d; _u = d.Unit; }
        public static void Run(Drawing d) => new LevelRecognizer(d).Run();

        private void Run()
        {
            foreach (var l in _d.Layers)
            {
                l.GroundName = LevelTextParser.IsGroundName(l.Name);
                l.SkipAreaName = LevelTextParser.IsSkipAreaName(l.Name);
                l.MarkName = LevelTextParser.IsMarkName(l.Name) && !l.GroundName;
                l.NameLevel = LevelTextParser.TryLayerName(l.Name, out var v, out var c) ? v : (double?)null;
                l.NameConfidence = c;
            }
            foreach (var it in _d.Items) { it.Source = LevelSource.None; it.Level = it.LevelMax = 0; it.Confidence = 0; it.Note = null; it.AutoRole = Role.Mark; }

            FromGeometry();
            var texts = ParseTexts();
            FromLabels(texts);
            FromTextInside(texts);
            PairBoundaries();
            FromLayerNames();
            FromConnected();
            SpotLevels(texts);
            FromUser();
            Roles();
        }

        private static void Set(Item it, LevelSource s, double level, int conf, string? note = null)
        {
            it.Source = s; it.Level = it.LevelMax = level; it.Confidence = conf; it.Note = note;
        }

        // ------------------------------------------------------------ Z values

        private void FromGeometry()
        {
            var flat = new List<Item>();
            var withZ = new int[_d.Layers.Count]; var total = new int[_d.Layers.Count];
            foreach (var it in _d.Items)
            {
                if (it.Kind == ItemKind.Text) continue;
                double lo = double.MaxValue, hi = double.MinValue;
                foreach (var r in it.Rings) foreach (var p in r) { var z = p.Z * _u; if (z < lo) lo = z; if (z > hi) hi = z; }
                if (Math.Abs(lo) > MaxLevel || Math.Abs(hi) > MaxLevel) { it.Note = "Its Z value is not a believable level, so it was ignored."; continue; }
                if (it.NoLevel) continue;
                total[it.Layer]++;
                if (it.Kind != ItemKind.Face && Math.Abs(lo) < Zero && Math.Abs(hi) < Zero) { flat.Add(it); continue; }
                withZ[it.Layer]++;
                it.Source = LevelSource.Geometry; it.Level = lo; it.LevelMax = hi; it.Confidence = 3;
            }
            // Zero is a real level when the rest of the layer is drawn at real heights.
            foreach (var it in flat)
                if (withZ[it.Layer] >= 3 && withZ[it.Layer] * 2 >= total[it.Layer])
                { it.Source = LevelSource.Geometry; it.Confidence = 2; it.Note = "Drawn at Z = 0 on a layer where other objects have heights."; }
        }

        // ------------------------------------------------------------ text

        private sealed class Lt { public Item Item = null!; public LevelText Level; }

        private List<Lt> ParseTexts()
        {
            var list = new List<Lt>();
            foreach (var it in _d.Items)
                if (it.Kind == ItemKind.Text && !it.NoLevel && LevelTextParser.TryParse(it.Text!, _u, out var l)) list.Add(new Lt { Item = it, Level = l });
            return list;
        }

        /// <summary>Contour labels: a number lying on a line, or in a gap left in it.</summary>
        private void FromLabels(List<Lt> texts)
        {
            var curves = _d.Items.Where(i => (i.Kind == ItemKind.Curve || i.Kind == ItemKind.Area) && !i.HasLevel && !i.NoLevel).ToList();
            if (curves.Count == 0 || texts.Count == 0) return;
            _grid = new SegmentGrid(curves);
            var found = new Dictionary<int, List<KeyValuePair<double, Lt>>>();
            foreach (var t in texts)
            {
                if (t.Level.Kind > LevelTextKind.Generic) continue;
                // A spot height that happens to sit on a contour says nothing about that contour.
                if (t.Item.Type == "ATTRIB" || LevelTextParser.IsSpotName(_d.Layers[t.Item.Layer].Name)) continue;
                var x = t.Item; var h = x.Height;
                double dx = Math.Cos(x.Rotation), dy = Math.Sin(x.Rotation);
                var reach = x.Width / 2 + 2.5 * h;
                int on = -1; double best = 0.8 * h;
                var gap = new Dictionary<int, double>();
                foreach (var s in _grid.Near(x.Center.X - reach, x.Center.Y - reach, x.Center.X + reach, x.Center.Y + reach))
                {
                    var it = _d.Items[s.Item];
                    if (!Plausible(it, t)) continue;
                    var ring = it.Rings[s.Ring];
                    P3 a = ring[s.Index], b = ring[(s.Index + 1) % ring.Length];
                    var len = P3.Dist2D(a, b);
                    if (len > 0)
                    {
                        var d = DistToSegment(x.Center.X, x.Center.Y, a, b);
                        // Short pieces of a curve turn quickly: allow more angle there.
                        var cos = Math.Abs((b.X - a.X) * dx + (b.Y - a.Y) * dy) / len;
                        if (d < best && cos > (len > 2 * h ? 0.94 : 0.80)) { best = d; on = it.Id; }
                    }
                    if (it.Kind == ItemKind.Curve)
                        foreach (var end in new[] { s.Index == 0, s.Index == ring.Length - 2 }.Select((ok, k) => ok ? (k == 0 ? a : b) : (P3?)null))
                            if (end.HasValue)
                            {
                                double ex = end.Value.X - x.Center.X, ey = end.Value.Y - x.Center.Y;
                                double along = Math.Abs(ex * dx + ey * dy), off = Math.Abs(-ex * dy + ey * dx);
                                if (off < 0.8 * h && along < reach && along > x.Width * 0.25) gap[it.Id] = off;
                            }
                }
                var hits = on >= 0 ? new List<int> { on } : gap.OrderBy(g => g.Value).Take(2).Select(g => g.Key).ToList();
                foreach (var id in hits)
                {
                    if (!found.TryGetValue(id, out var l)) found[id] = l = new List<KeyValuePair<double, Lt>>();
                    l.Add(new KeyValuePair<double, Lt>(on >= 0 ? best : gap[id], t));
                }
            }
            // Off the usual contour layers, one stray number on a line proves nothing: a set of different ones does.
            bool Sure(Item line, Lt t) => t.Level.Marked || _d.Layers[line.Layer].GroundName || _d.Layers[t.Item.Layer].GroundName;
            var variety = new Dictionary<int, HashSet<double>>();
            foreach (var kv in found) foreach (var v in kv.Value)
                {
                    var layer = _d.Items[kv.Key].Layer;
                    if (!variety.TryGetValue(layer, out var set)) variety[layer] = set = new HashSet<double>();
                    set.Add(v.Value.Level.Value);
                }
            foreach (var kv in found)
            {
                var it = _d.Items[kv.Key];
                var sure = kv.Value.Any(v => Sure(it, v.Value));
                if (!sure && variety[it.Layer].Count < 4) continue;
                var values = kv.Value.Select(v => v.Value.Level.Value).Distinct().ToList();
                var closest = kv.Value.OrderBy(v => v.Key).First().Value;
                foreach (var v in kv.Value) _usedText.Add(v.Value.Item.Id);
                if (values.Count == 1) Set(it, LevelSource.Label, values[0], sure ? 3 : 1, $"Label “{Short(closest.Item.Text!)}” on the line.");
                else Set(it, LevelSource.Label, closest.Level.Value, 1, "Different labels touch this line: " + string.Join(", ", values.Select(F)) + ". Check it.");
            }
        }

        private static bool Signed(Lt t) => "+-±(\u2212\u2013".IndexOf(t.Item.Text![0]) >= 0;

        private bool Plausible(Item it, Lt t)
        {
            var line = _d.Layers[it.Layer]; var text = _d.Layers[t.Item.Layer];
            if (line.GroundName) return true;
            if (line.MarkName || line.SkipAreaName) return false;
            if (text.GroundName) return true;
            if (it.Kind == ItemKind.Area) return false;             // inside an area is handled by FromTextInside
            if (t.Level.Marked) return true;
            return it.Rings[0].Length >= 8;                         // a bare number on a wiggly line reads as a contour
        }

        /// <summary>Level text inside a closed line or hatch gives that area its level.</summary>
        private void FromTextInside(List<Lt> texts)
        {
            var areas = _d.Items.Where(i => i.Closed && !i.HasLevel && !i.NoLevel && !_d.Layers[i.Layer].GroundName && !_d.Layers[i.Layer].SkipAreaName)
                .Select(i => new { Item = i, Size = Size(i) }).Where(a => a.Size > 0).OrderBy(a => a.Size).ToList();
            if (areas.Count == 0) return;
            var boxes = new BoxGrid(areas.Select(a => a.Item).ToList());
            var rank = new Dictionary<int, int>(); for (int i = 0; i < areas.Count; i++) rank[areas[i].Item.Id] = i;
            var inside = new Dictionary<int, List<Lt>>();
            foreach (var t in texts)
            {
                if (_usedText.Contains(t.Item.Id) || t.Level.Kind == LevelTextKind.Bare || _d.Layers[t.Item.Layer].GroundName && !t.Level.Marked) continue;
                // A plain "6.6" may be a load, a size or a power rating: it needs a sign, or a layer or tag that says "level".
                if (t.Level.Kind == LevelTextKind.Decimal && !Signed(t) && (t.Item.Type == "ATTRIB" || !LevelTextParser.IsLevelName(_d.Layers[t.Item.Layer].Name))) continue;
                var c = t.Item.Center;
                Item? home = null;
                foreach (var a in boxes.At(c.X, c.Y).OrderBy(i => rank[i.Id]))
                {
                    if (!Inside(a, c.X, c.Y)) continue;
                    // A box or bubble drawn round the text itself is not the area it describes.
                    if (a.MaxX - a.MinX < 2.2 * Math.Max(t.Item.Width, 2 * t.Item.Height) && a.MaxY - a.MinY < 2.2 * Math.Max(t.Item.Width, 2 * t.Item.Height)) continue;
                    home = a; break;
                }
                if (home == null) continue;
                if (!inside.TryGetValue(home.Id, out var l)) inside[home.Id] = l = new List<Lt>();
                l.Add(t);
            }
            foreach (var kv in inside)
            {
                var it = _d.Items[kv.Key];
                // The top surface wins: finished, then general, then structural, then plain numbers, then bottoms.
                int Rank(LevelTextKind k) => k switch { LevelTextKind.Finished => 5, LevelTextKind.Generic => 4, LevelTextKind.Structural => 3, LevelTextKind.Decimal => 2, _ => 1 };
                var top = kv.Value.GroupBy(t => Rank(t.Level.Kind)).OrderByDescending(g => g.Key).First().ToList();
                var values = top.Select(t => t.Level.Value).Distinct().OrderBy(v => v).ToList();
                foreach (var t in kv.Value) _usedText.Add(t.Item.Id);
                if (values.Count == 1) Set(it, LevelSource.TextInside, values[0], Rank(top[0].Level.Kind) >= 3 ? 3 : 2, $"Text “{Short(top[0].Item.Text!)}” inside.");
                else
                {
                    it.Note = "Several level texts inside (" + string.Join(", ", values.Take(5).Select(F)) + (values.Count > 5 ? "…" : "") + "), so none was used. Set the level yourself.";
                    foreach (var t in kv.Value) if (t.Level.Kind == LevelTextKind.Generic || t.Level.Kind == LevelTextKind.Decimal) _usedText.Remove(t.Item.Id);
                }
            }
        }

        /// <summary>A hatch and the closed line round it are the same area: if one has a level, so does the other.</summary>
        private void PairBoundaries()
        {
            var groups = new Dictionary<string, List<Item>>();
            foreach (var it in _d.Items.Where(i => i.Closed && !i.NoLevel))
            {
                var tol = Math.Max(it.MaxX - it.MinX, it.MaxY - it.MinY) * 0.02;
                if (tol <= 0) continue;
                var bucket = (long)Math.Round(Math.Log(tol) * 4);
                // Nearby cells too, so rounding does not split a pair.
                foreach (var k in new[] { 0, 1 })
                {
                    var key = $"{bucket + k}|{Math.Round((it.MinX + it.MaxX) / 2 / Math.Exp((bucket + k) / 4.0))}|{Math.Round((it.MinY + it.MaxY) / 2 / Math.Exp((bucket + k) / 4.0))}";
                    if (!groups.TryGetValue(key, out var l)) groups[key] = l = new List<Item>();
                    l.Add(it);
                }
            }
            foreach (var g in groups.Values)
            {
                if (g.Count < 2 || g.Count > 200) continue;
                foreach (var it in g)
                {
                    if (it.HasLevel) continue;
                    var twin = g.FirstOrDefault(o => o.HasLevel && !ReferenceEquals(o, it) && Same(o, it));
                    if (twin == null || Math.Abs(twin.LevelMax - twin.Level) > Zero) continue;
                    Set(it, LevelSource.Boundary, twin.Level, Math.Min(2, twin.Confidence), $"Same outline as a {twin.Type} at this level.");
                }
            }
        }

        private static bool Same(Item a, Item b)
        {
            var tol = Math.Max(a.MaxX - a.MinX, a.MaxY - a.MinY) * 0.01;
            return Math.Abs(a.MinX - b.MinX) < tol && Math.Abs(a.MaxX - b.MaxX) < tol && Math.Abs(a.MinY - b.MinY) < tol && Math.Abs(a.MaxY - b.MaxY) < tol
                && Math.Abs(Size(a, true) - Size(b, true)) < 0.02 * Size(a, true);
        }

        private void FromLayerNames()
        {
            foreach (var it in _d.Items)
            {
                var l = _d.Layers[it.Layer];
                if (it.HasLevel || it.NoLevel || it.Kind == ItemKind.Text || l.NameLevel == null) continue;
                Set(it, LevelSource.LayerName, l.NameLevel.Value, l.NameConfidence, $"From the layer name “{l.Name}”.");
            }
        }

        /// <summary>Contours are often broken into pieces: a piece joined end to end to a levelled one on its layer has the same level.</summary>
        private void FromConnected()
        {
            var tol = Math.Max(0.005 / _u, 1e-6);
            var ends = new Dictionary<(int, long, long), List<int>>();
            var open = _d.Items.Where(i => i.Kind == ItemKind.Curve && !i.NoLevel && i.Rings[0].Length > 1 && _d.Layers[i.Layer].GroundName).ToList();
            foreach (var it in open)
                foreach (var e in Ends(it))
                {
                    var key = (it.Layer, (long)Math.Round(e.X / tol / 2), (long)Math.Round(e.Y / tol / 2));
                    if (!ends.TryGetValue(key, out var l)) ends[key] = l = new List<int>();
                    l.Add(it.Id);
                }
            var queue = new Queue<Item>(open.Where(i => i.HasLevel && i.LevelMax - i.Level < Zero));
            while (queue.Count > 0)
            {
                var it = queue.Dequeue();
                foreach (var e in Ends(it))
                {
                    long kx = (long)Math.Round(e.X / tol / 2), ky = (long)Math.Round(e.Y / tol / 2);
                    for (long ix = kx - 1; ix <= kx + 1; ix++)
                        for (long iy = ky - 1; iy <= ky + 1; iy++)
                            if (ends.TryGetValue((it.Layer, ix, iy), out var l))
                                foreach (var id in l)
                                {
                                    var o = _d.Items[id];
                                    if (o.HasLevel || !Ends(o).Any(q => P3.Dist2D(q, e) <= tol)) continue;
                                    Set(o, LevelSource.Connected, it.Level, Math.Min(2, it.Confidence), "Joined end to end to a line at this level.");
                                    queue.Enqueue(o);
                                }
                }
            }
        }

        private static P3[] Ends(Item i) => new[] { i.Rings[0][0], i.Rings[0][i.Rings[0].Length - 1] };

        /// <summary>Level text not used as a label is a spot level at its point.</summary>
        private void SpotLevels(List<Lt> texts)
        {
            foreach (var t in texts)
            {
                var it = t.Item;
                if (_usedText.Contains(it.Id)) { Set(it, LevelSource.Spot, t.Level.Value, 3, "Label text."); it.AutoRole = Role.Ignore; continue; }
                var ground = _d.Layers[it.Layer].GroundName;
                if (t.Level.Kind == LevelTextKind.Bare && !ground) continue;
                if (t.Level.Kind == LevelTextKind.Decimal && !ground && !Signed(t) && !(it.Type == "ATTRIB" && (LevelTextParser.IsLevelName(it.Tag) || LevelTextParser.IsLevelName(it.Block)))) continue;
                Set(it, LevelSource.Spot, t.Level.Value, ground || t.Level.Marked ? 3 : 2, "Spot level.");
                it.AutoRole = t.Level.Kind == LevelTextKind.Finished || t.Level.Kind == LevelTextKind.Structural || t.Level.Kind == LevelTextKind.Bottom ? Role.Ignore : Role.Ground;
            }
        }

        private void FromUser()
        {
            foreach (var it in _d.Items)
            {
                var l = _d.Layers[it.Layer];
                if (l.Level.HasValue && it.Kind != ItemKind.Text && !it.NoLevel) Set(it, LevelSource.Layer, l.Level.Value, 3, "Level you set for the layer.");
                if (_d.Overrides.TryGetValue(it.Id, out var v))
                {
                    if (double.IsNaN(v)) Set(it, LevelSource.None, 0, 0, "You cleared its level.");
                    else Set(it, LevelSource.Manual, v, 3, "Level you set.");
                }
            }
        }

        private void Roles()
        {
            var open = new int[_d.Layers.Count]; var closed = new int[_d.Layers.Count]; var verts = new long[_d.Layers.Count];
            foreach (var it in _d.Items)
            {
                if (!it.HasLevel) continue;
                if (it.Kind == ItemKind.Curve) open[it.Layer]++;
                if (it.Kind == ItemKind.Area) { closed[it.Layer]++; verts[it.Layer] += it.Rings[0].Length; }
            }
            foreach (var it in _d.Items)
            {
                var l = _d.Layers[it.Layer]; var i = it.Layer;
                if (it.Kind == ItemKind.Text) { if (!it.HasLevel) it.AutoRole = Role.Ignore; else if (it.Source == LevelSource.Manual) it.AutoRole = Role.Ground; continue; }
                if (it.Kind == ItemKind.Face) { it.AutoRole = Role.Slab; continue; }
                if (it.NoLevel) { it.AutoRole = Role.Ignore; continue; }
                if (it.Kind == ItemKind.Point) { it.AutoRole = it.HasLevel ? Role.Ground : Role.Ignore; continue; }
                if (!it.HasLevel) { it.AutoRole = it.Kind == ItemKind.Hatch || LevelTextParser.IsSpotName(l.Name) ? Role.Ignore : Role.Mark; continue; }
                if (it.Kind == ItemKind.Hatch) it.AutoRole = l.GroundName && it.Source != LevelSource.Geometry && it.Source != LevelSource.TextInside ? Role.Ignore : Role.Slab;
                else if (it.Kind == ItemKind.Area)
                    it.AutoRole = l.GroundName ? Role.Ground
                        : it.Source == LevelSource.TextInside || it.Source == LevelSource.Boundary || it.Thickness != 0 ? Role.Slab
                        : open[i] >= closed[i] && open[i] > 0 || closed[i] >= 3 && verts[i] / closed[i] >= 24 ? Role.Ground : Role.Slab;
                else it.AutoRole = l.MarkName || it.Thickness != 0 ? Role.Mark : Role.Ground;
            }
        }

        public static Role RoleOf(Drawing d, Item it)
        {
            var r = d.Layers[it.Layer].Role;
            if (r == Role.Auto) return it.AutoRole;
            if (it.NoLevel || it.Kind == ItemKind.Text && (it.AutoRole == Role.Ignore || r != Role.Ground)) return Role.Ignore;
            if (r == Role.Slab && it.Kind == ItemKind.Curve) return Role.Mark; // an open line covers no area
            if (r == Role.Ground && it.Kind == ItemKind.Hatch) return Role.Ignore; // its outline does the job
            return r;
        }

        // ------------------------------------------------------------ geometry helpers

        public static string F(double v) => v.ToString("+0.00#;-0.00#;0.00", CultureInfo.InvariantCulture);
        private static string Short(string s) { s = s.Replace('\n', ' '); return s.Length > 40 ? s.Substring(0, 40) + "…" : s; }

        public static double Size(Item it, bool outerOnly = false)
        {
            double t = 0;
            foreach (var r in it.Rings)
            {
                double a = 0;
                for (int i = 0, j = r.Length - 1; i < r.Length; j = i++) a += (r[j].X - r[i].X) * (r[j].Y + r[i].Y);
                t = outerOnly ? Math.Max(t, Math.Abs(a / 2)) : t + Math.Abs(a / 2);
            }
            return t;
        }

        public static bool Inside(Item it, double x, double y)
        {
            var c = false;
            foreach (var r in it.Rings)
                for (int i = 0, j = r.Length - 1; i < r.Length; j = i++)
                    if ((r[i].Y > y) != (r[j].Y > y) && x < (r[j].X - r[i].X) * (y - r[i].Y) / (r[j].Y - r[i].Y) + r[i].X) c = !c;
            return c;
        }

        public static double DistToSegment(double x, double y, P3 a, P3 b)
        {
            double dx = b.X - a.X, dy = b.Y - a.Y, l = dx * dx + dy * dy;
            var t = l <= 0 ? 0 : Math.Max(0, Math.Min(1, ((x - a.X) * dx + (y - a.Y) * dy) / l));
            double ex = a.X + t * dx - x, ey = a.Y + t * dy - y;
            return Math.Sqrt(ex * ex + ey * ey);
        }
    }

    public struct SegRef { public int Item, Ring, Index; }

    /// <summary>Line segments sorted into square cells, to find the ones near a point quickly.</summary>
    public sealed class SegmentGrid
    {
        private readonly Dictionary<(int, int), List<SegRef>> _cells = new Dictionary<(int, int), List<SegRef>>();
        private readonly List<SegRef> _big = new List<SegRef>();
        private readonly double _s;

        public SegmentGrid(List<Item> items)
        {
            double sum = 0; long n = 0;
            foreach (var it in items) foreach (var r in it.Rings) for (int i = 0; i + 1 < r.Length; i++) { sum += P3.Dist2D(r[i], r[i + 1]); n++; }
            _s = Math.Max(n == 0 ? 1 : sum / n * 3, 1e-9);
            foreach (var it in items)
                for (int k = 0; k < it.Rings.Count; k++)
                {
                    var r = it.Rings[k];
                    for (int i = 0; i < (it.Closed ? r.Length : r.Length - 1); i++)
                    {
                        P3 a = r[i], b = r[(i + 1) % r.Length];
                        var s = new SegRef { Item = it.Id, Ring = k, Index = i };
                        long x0 = C(Math.Min(a.X, b.X)), x1 = C(Math.Max(a.X, b.X)), y0 = C(Math.Min(a.Y, b.Y)), y1 = C(Math.Max(a.Y, b.Y));
                        if ((x1 - x0 + 1) * (y1 - y0 + 1) > 400) { _big.Add(s); continue; }
                        for (long x = x0; x <= x1; x++) for (long y = y0; y <= y1; y++)
                            {
                                var key = ((int)x, (int)y);
                                if (!_cells.TryGetValue(key, out var l)) _cells[key] = l = new List<SegRef>(4);
                                l.Add(s);
                            }
                    }
                }
        }

        private long C(double v) => (long)Math.Max(int.MinValue, Math.Min(int.MaxValue, Math.Floor(v / _s)));

        public IEnumerable<SegRef> Near(double x0, double y0, double x1, double y1)
        {
            var seen = new HashSet<(int, int, int)>();
            foreach (var s in _big) yield return s;
            long cx0 = C(x0), cx1 = C(x1), cy0 = C(y0), cy1 = C(y1);
            if ((double)(cx1 - cx0 + 1) * (cy1 - cy0 + 1) > _cells.Count)
            {
                foreach (var kv in _cells)
                    if (kv.Key.Item1 >= cx0 && kv.Key.Item1 <= cx1 && kv.Key.Item2 >= cy0 && kv.Key.Item2 <= cy1)
                        foreach (var s in kv.Value) if (seen.Add((s.Item, s.Ring, s.Index))) yield return s;
                yield break;
            }
            for (long x = cx0; x <= cx1; x++) for (long y = cy0; y <= cy1; y++)
                    if (_cells.TryGetValue(((int)x, (int)y), out var l))
                        foreach (var s in l) if (seen.Add((s.Item, s.Ring, s.Index))) yield return s;
        }
    }

    /// <summary>Finds the closed areas whose box holds a point.</summary>
    public sealed class BoxGrid
    {
        private const int N = 64;
        private readonly List<Item>[] _cells = new List<Item>[N * N];
        private readonly double _x, _y, _sx, _sy;
        public BoxGrid(List<Item> items)
        {
            _x = items.Min(i => i.MinX); _y = items.Min(i => i.MinY);
            _sx = Math.Max((items.Max(i => i.MaxX) - _x) / N, 1e-9); _sy = Math.Max((items.Max(i => i.MaxY) - _y) / N, 1e-9);
            foreach (var it in items)
                for (int x = Cx(it.MinX); x <= Cx(it.MaxX); x++) for (int y = Cy(it.MinY); y <= Cy(it.MaxY); y++)
                        (_cells[y * N + x] ??= new List<Item>()).Add(it);
        }
        private int Cx(double v) => Math.Max(0, Math.Min(N - 1, (int)((v - _x) / _sx)));
        private int Cy(double v) => Math.Max(0, Math.Min(N - 1, (int)((v - _y) / _sy)));
        public IEnumerable<Item> At(double x, double y) =>
            (_cells[Cy(y) * N + Cx(x)] ?? new List<Item>()).Where(i => x >= i.MinX && x <= i.MaxX && y >= i.MinY && y <= i.MaxY);
    }
}
