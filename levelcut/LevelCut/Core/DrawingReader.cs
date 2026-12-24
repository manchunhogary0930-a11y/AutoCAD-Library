using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using ACadSharp;
using ACadSharp.Entities;
using ACadSharp.IO;
using ACadSharp.Tables;
using ACadSharp.Types.Units;
using CSMath;

namespace LevelCut.Core
{
    public sealed class DrawingException : Exception
    {
        public DrawingException(string message, Exception? inner = null) : base(message, inner) { }
    }

    /// <summary>Reads a DWG or DXF and flattens model space (blocks opened, curves turned into short segments).</summary>
    public sealed class DrawingReader
    {
        private const int MaxItems = 1500000;
        private const int MaxDepth = 16;

        private readonly Drawing _d = new Drawing();
        private readonly Dictionary<string, int> _layerIndex = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        private readonly SortedDictionary<string, int> _skipped = new SortedDictionary<string, int>();
        private bool _full;
        private int _badCoords;
        private double _fine;       // allowed error of a curve, drawing units
        private double _scale = 1;  // of the block being read

        public static Drawing Read(byte[] bytes, string name)
        {
            CadDocument doc;
            var problems = 0;
            NotificationEventHandler note = (_, e) => { if (e.NotificationType == NotificationType.Error) problems++; };
            var sig = Encoding.ASCII.GetString(bytes, 0, Math.Min(6, bytes.Length));
            var isDwg = sig.StartsWith("AC10", StringComparison.Ordinal);
            if (isDwg && string.CompareOrdinal(sig, "AC1014") < 0)
                throw new DrawingException("This DWG was saved by AutoCAD R13 or older, which can't be read. Open it in AutoCAD and save it as a 2000 or later DWG, or as DXF.");
            try
            {
                using var ms = new MemoryStream(bytes, false);
                if (isDwg) doc = DwgReader.Read(ms, new DwgReaderConfiguration { Failsafe = true, KeepUnknownEntities = true }, note);
                else if (LooksLikeDxf(bytes)) doc = DxfReader.Read(ms, new DxfReaderConfiguration { Failsafe = true, KeepUnknownEntities = true }, note);
                else throw new DrawingException("This is not a DWG or DXF file.");
            }
            catch (DrawingException) { throw; }
            catch (Exception e)
            {
                throw new DrawingException("The drawing could not be read (" + e.Message.TrimEnd('.') + "). In AutoCAD, try AUDIT, then save it as a 2018 DWG or DXF.", e);
            }
            var r = new DrawingReader();
            r._d.Name = name;
            using (var sha = SHA256.Create()) r._d.Hash = BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").Substring(0, 32).ToLowerInvariant();
            r.Build(doc);
            if (problems > 0) r._d.Warnings.Insert(0, $"{problems} damaged or unsupported records were skipped while reading the file.");
            return r._d;
        }

        private static bool LooksLikeDxf(byte[] b)
        {
            var head = Encoding.ASCII.GetString(b, 0, Math.Min(b.Length, 4096));
            if (head.StartsWith("AutoCAD Binary DXF", StringComparison.Ordinal)) return true;
            return head.IndexOf("SECTION", StringComparison.Ordinal) >= 0 || head.TrimStart('\uFEFF', '?', ' ', '\r', '\n', '\t').StartsWith("999", StringComparison.Ordinal);
        }

        private void Build(CadDocument doc)
        {
            _d.Version = VersionName(doc.Header.Version);
            foreach (var l in doc.Layers) LayerOf(l);

            P3 e0 = V(doc.Header.ModelSpaceExtMin), e1 = V(doc.Header.ModelSpaceExtMax);
            if (e0.IsFinite && e1.IsFinite && e1.X > e0.X && e1.Y > e0.Y && e1.X - e0.X < 1e8) _fine = Math.Max(e1.X - e0.X, e1.Y - e0.Y) * 1e-6;
            AddAll(doc.ModelSpace.Entities, Mat.Identity, -1, null, -1, false, 0);

            if (_full) _d.Warnings.Add($"The drawing is very large: only the first {MaxItems:N0} objects are shown.");
            if (_badCoords > 0) _d.Warnings.Add($"{_badCoords} objects have invalid coordinates and were skipped.");
            foreach (var kv in _skipped) _d.Warnings.Add($"{kv.Value} × {kv.Key} not used: {SkipReason(kv.Key)}");
            var xrefs = doc.BlockRecords.Where(b => (b.Flags & (ACadSharp.Blocks.BlockTypeFlags.XRef | ACadSharp.Blocks.BlockTypeFlags.XRefOverlay)) != 0).Select(b => b.Name).ToList();
            if (xrefs.Count > 0) _d.Warnings.Add("External references are not included: " + string.Join(", ", xrefs.Take(8)) + (xrefs.Count > 8 ? "…" : "") + ". Bind them in AutoCAD if you need them.");
            if (_d.Items.Count == 0) throw new DrawingException("Model space is empty, so there is nothing to cut. Drawings kept only in paper space layouts can't be used.");

            Recentre();
            GuessUnit(doc);
        }

        private static string SkipReason(string type) => type switch
        {
            "3DSOLID" or "REGION" or "SURFACE" or "BODY" => "solid models are stored in a closed format. Use FLATSHOT, or EXPLODE / CONVTOMESH, in AutoCAD first.",
            "IMAGE" or "PDFUNDERLAY" or "OLE2FRAME" => "pictures have no lines to cut.",
            _ => "this object type is not supported.",
        };

        private int LayerOf(Layer? l)
        {
            var name = l?.Name ?? "0";
            if (_layerIndex.TryGetValue(name, out var i)) return i;
            i = _d.Layers.Count;
            _layerIndex[name] = i;
            _d.Layers.Add(new LayerInfo
            {
                Name = name,
                Color = l == null ? -1 : Rgb(l.Color, -1),
                Visible = l == null || (l.IsOn && (l.Flags & LayerFlags.Frozen) == 0),
            });
            return i;
        }

        private static int Rgb(ACadSharp.Color c, int byBlock)
        {
            if (c.IsByBlock) return byBlock;
            if (!c.IsTrueColor && (c.Index == 7 || c.Index <= 0 || c.Index > 255)) return -1;
            return c.R << 16 | c.G << 8 | c.B;
        }

        // ------------------------------------------------------------ entities

        private void AddAll(IEnumerable<Entity> list, Mat m, int parentLayer, string? block, int blockColor, bool noLevel, int depth)
        {
            Insert? last = null;
            foreach (var e in list)
            {
                if (e is Insert i) last = i;
                // From DXF files, a block's attributes arrive as loose objects after it.
                if (e is AttributeEntity a) { if (last != null && !a.IsInvisible) AddAttribute(a, last, m, LayerFor(last, parentLayer), blockColor, noLevel); continue; }
                Add(e, m, parentLayer, block, blockColor, noLevel, depth);
            }
        }

        /// <summary>Things on layer 0 inside a block take the layer the block is on.</summary>
        private int LayerFor(Entity e, int parentLayer) => parentLayer >= 0 && (e.Layer?.Name ?? "0") == "0" ? parentLayer : LayerOf(e.Layer);

        private void Add(Entity e, Mat m, int parentLayer, string? block, int blockColor, bool noLevel, int depth)
        {
            if (_full || e.IsInvisible) return;
            if (_d.Items.Count >= MaxItems) { _full = true; return; }

            var layer = LayerFor(e, parentLayer);
            var color = e.Color.IsByLayer ? _d.Layers[layer].Color : Rgb(e.Color, blockColor);

            Item New(ItemKind k) => new Item { Kind = k, Layer = layer, Color = color, Type = e.ObjectName, Handle = e.Handle.ToString("X"), Block = block, NoLevel = noLevel };

            switch (e)
            {
                case Line l:
                    {
                        var it = New(ItemKind.Curve); it.Thickness = l.Thickness;
                        Ring(it, m, new[] { V(l.StartPoint), V(l.EndPoint) });
                        Push(it); break;
                    }
                case LwPolyline lw:
                    {
                        var om = m * Ocs(lw.Normal);
                        var pts = new List<P3>();
                        var n = lw.Vertices.Count;
                        for (int i = 0; i < n; i++)
                        {
                            var a = lw.Vertices[i];
                            pts.Add(new P3(a.Location.X, a.Location.Y, lw.Elevation));
                            if (Math.Abs(a.Bulge) > 1e-9 && (i + 1 < n || lw.IsClosed))
                            {
                                var b = lw.Vertices[(i + 1) % n];
                                Bulge(pts, new P3(a.Location.X, a.Location.Y, lw.Elevation), new P3(b.Location.X, b.Location.Y, lw.Elevation), a.Bulge);
                            }
                        }
                        Poly(New, pts, lw.IsClosed, om, lw.Thickness);
                        break;
                    }
                case PolyfaceMesh pf:
                    {
                        var vs = pf.Vertices.Select(v => V(v.Location)).ToArray();
                        var it = New(ItemKind.Face);
                        foreach (var f in pf.Faces)
                        {
                            var idx = new int[] { f.Index1, f.Index2, f.Index3, f.Index4 }.Where(i => i != 0).Select(i => Math.Abs(i) - 1).Where(i => i < vs.Length).ToArray();
                            if (idx.Length >= 3) Ring(it, m, idx.Select(i => vs[i]).ToArray());
                        }
                        Push(it); break;
                    }
                case PolygonMesh pm:
                    {
                        var vs = pm.Vertices.Where(v => (v.Flags & VertexFlags.SplineFrameControlPoint) == 0).Select(v => V(v.Location)).ToArray();
                        int M = pm.MVertexCount, N = pm.NVertexCount;
                        if (M * N != vs.Length && pm.MSmoothSurfaceDensity * pm.NSmoothSurfaceDensity == vs.Length) { M = pm.MSmoothSurfaceDensity; N = pm.NSmoothSurfaceDensity; }
                        if (M < 2 || N < 2 || M * N > vs.Length) { Skip("POLYGON MESH"); break; }
                        bool cm = (pm.Flags & PolylineFlags.ClosedPolylineOrClosedPolygonMeshInM) != 0, cn = (pm.Flags & PolylineFlags.ClosedPolygonMeshInN) != 0;
                        var it = New(ItemKind.Face);
                        for (int i = 0; i < (cm ? M : M - 1); i++)
                            for (int j = 0; j < (cn ? N : N - 1); j++)
                                Ring(it, m, new[] { vs[i * N + j], vs[(i + 1) % M * N + j], vs[(i + 1) % M * N + (j + 1) % N], vs[i * N + (j + 1) % N] });
                        Push(it); break;
                    }
                case Polyline3D p3:
                    Poly(New, p3.Vertices.Where(v => (v.Flags & VertexFlags.SplineFrameControlPoint) == 0).Select(v => V(v.Location)).ToList(), p3.IsClosed, m, p3.Thickness);
                    break;
                case Polyline2D p2:
                    {
                        var vs = p2.Vertices.Where(v => (v.Flags & VertexFlags.SplineFrameControlPoint) == 0).ToList();
                        var pts = new List<P3>();
                        for (int i = 0; i < vs.Count; i++)
                        {
                            var a = new P3(vs[i].Location.X, vs[i].Location.Y, p2.Elevation);
                            pts.Add(a);
                            if (Math.Abs(vs[i].Bulge) > 1e-9 && (i + 1 < vs.Count || p2.IsClosed))
                            {
                                var b = vs[(i + 1) % vs.Count].Location;
                                Bulge(pts, a, new P3(b.X, b.Y, p2.Elevation), vs[i].Bulge);
                            }
                        }
                        Poly(New, pts, p2.IsClosed, m * Ocs(p2.Normal), p2.Thickness);
                        break;
                    }
                case Arc a: // before Circle: Arc derives from it
                    {
                        var pts = new List<P3>();
                        var sweep = a.EndAngle - a.StartAngle;
                        while (sweep <= 1e-9) sweep += 2 * Math.PI;
                        ArcPts(pts, a.Center.X, a.Center.Y, a.Center.Z, a.Radius, a.StartAngle, sweep);
                        Poly(New, pts, false, m * Ocs(a.Normal), a.Thickness);
                        break;
                    }
                case Circle c:
                    {
                        var pts = new List<P3>();
                        ArcPts(pts, c.Center.X, c.Center.Y, c.Center.Z, c.Radius, 0, 2 * Math.PI);
                        pts.RemoveAt(pts.Count - 1);
                        Poly(New, pts, true, m * Ocs(c.Normal), c.Thickness);
                        break;
                    }
                case Ellipse el:
                    {
                        var pts = new List<P3>();
                        P3 mj = V(el.MajorAxisEndPoint), nrm = Unit(V(el.Normal));
                        var mn = new P3((nrm.Y * mj.Z - nrm.Z * mj.Y) * el.RadiusRatio, (nrm.Z * mj.X - nrm.X * mj.Z) * el.RadiusRatio, (nrm.X * mj.Y - nrm.Y * mj.X) * el.RadiusRatio);
                        double s = el.StartParameter, sw = el.EndParameter - s;
                        while (sw <= 1e-9) sw += 2 * Math.PI;
                        var full = sw > 2 * Math.PI - 1e-6;
                        const int n = 72;
                        for (int i = 0; i <= (full ? n - 1 : n); i++)
                        {
                            double t = s + sw * i / n, ct = Math.Cos(t), st = Math.Sin(t);
                            pts.Add(new P3(el.Center.X + mj.X * ct + mn.X * st, el.Center.Y + mj.Y * ct + mn.Y * st, el.Center.Z + mj.Z * ct + mn.Z * st));
                        }
                        Poly(New, pts, full, m, 0);
                        break;
                    }
                case Spline sp:
                    {
                        List<XYZ>? pts = null;
                        var n = Math.Min(2000, Math.Max(16, 8 * Math.Max(sp.ControlPoints.Count, sp.FitPoints.Count)));
                        try { if (!sp.TryPolygonalVertexes(n, out pts)) pts = null; } catch (Exception) { pts = null; }
                        pts ??= sp.FitPoints.Count > 1 ? sp.FitPoints : sp.ControlPoints;
                        Poly(New, pts.Select(V).ToList(), sp.IsClosed, m, 0);
                        break;
                    }
                case Face3D f:
                    {
                        var it = New(ItemKind.Face);
                        Ring(it, m, new[] { V(f.FirstCorner), V(f.SecondCorner), V(f.ThirdCorner), V(f.FourthCorner) });
                        Push(it); break;
                    }
                case Mesh me:
                    {
                        var it = New(ItemKind.Face);
                        foreach (var f in me.Faces)
                        {
                            var ring = f.Where(i => i >= 0 && i < me.Vertices.Count).Select(i => V(me.Vertices[i])).ToArray();
                            if (ring.Length >= 3) Ring(it, m, ring);
                        }
                        Push(it); break;
                    }
                case Solid so: // a filled 2D quad; its corners run 1, 2, 4, 3
                    {
                        var it = New(ItemKind.Hatch); it.Solid = true; it.Pattern = "SOLID"; it.Thickness = so.Thickness;
                        Ring(it, m * Ocs(so.Normal), new[] { V(so.FirstCorner), V(so.SecondCorner), V(so.FourthCorner), V(so.ThirdCorner) });
                        Push(it); break;
                    }
                case Hatch h: AddHatch(New(ItemKind.Hatch), h, m); break;
                case Point p:
                    {
                        var it = New(ItemKind.Point);
                        Ring(it, m, new[] { V(p.Location) });
                        Push(it); break;
                    }
                case AttributeDefinition _: break; // the template inside a block, not a value
                case TextEntity t: AddText(New(ItemKind.Text), t, m, null); break;
                case MText mt:
                    {
                        var ax = V(mt.AlignmentPoint);
                        var rot = Math.Abs(ax.X) + Math.Abs(ax.Y) > 1e-9 ? Math.Atan2(ax.Y, ax.X) : mt.Rotation;
                        MText(New(ItemKind.Text), mt.PlainText, mt.InsertPoint, mt.Height, rot, (int)mt.AttachmentPoint, m * Mat.Identity);
                        break;
                    }
                case MultiLeader ml:
                    {
                        var cx = ml.ContextData;
                        if (cx == null) break;
                        foreach (var root in cx.LeaderRoots)
                            foreach (var ln in root.Lines)
                                if (ln.Points.Count > 0)
                                {
                                    var it = New(ItemKind.Curve); it.NoLevel = true;
                                    Ring(it, m, ln.Points.Select(V).Concat(new[] { V(root.ConnectionPoint) }).ToArray());
                                    Push(it);
                                }
                        if (cx.HasTextContents && !string.IsNullOrEmpty(cx.TextLabel))
                        {
                            var it = New(ItemKind.Text);
                            var tip = cx.LeaderRoots.SelectMany(r => r.Lines).SelectMany(r => r.Points.Take(1)).Cast<XYZ?>().FirstOrDefault();
                            MText(it, new MText(cx.TextLabel).PlainText, cx.TextLocation, cx.TextHeight, cx.TextRotation, (int)AttachmentPointType.TopLeft, m, tip);
                        }
                        break;
                    }
                case Leader ld:
                    {
                        var it = New(ItemKind.Curve); it.NoLevel = true;
                        Ring(it, m, ld.Vertices.Select(V).ToArray());
                        Push(it); break;
                    }
                case MLine mln:
                    Poly(New, mln.Vertices.Select(v => V(v.Position)).ToList(), (mln.Flags & MLineFlags.Closed) != 0, m, 0);
                    break;
                case Dimension dim:
                    if (dim.Block != null && depth < MaxDepth)
                        AddAll(dim.Block.Entities, m, layer, block, color, true, depth + 1);
                    break;
                case Insert ins: AddInsert(ins, m, layer, color, noLevel, depth); break;
                case Wipeout _: case Viewport _: break;
                default: Skip(e is UnknownEntity u ? u.DxfClass?.DxfName ?? "unknown object" : e.ObjectName); break;
            }
        }

        private void Skip(string type) { _skipped.TryGetValue(type, out var n); _skipped[type] = n + 1; }

        private void AddInsert(Insert ins, Mat m, int layer, int color, bool noLevel, int depth)
        {
            foreach (var a in ins.Attributes) AddAttribute(a, ins, m, layer, color, noLevel);
            var b = ins.Block;
            if (b == null) return;
            if (depth >= MaxDepth) { Skip("deeply nested block"); return; }
            var bp = b.BlockEntity?.BasePoint ?? default;
            var ocs = m * Ocs(ins.Normal) * Mat.Translate(ins.InsertPoint.X, ins.InsertPoint.Y, ins.InsertPoint.Z) * Mat.RotateZ(ins.Rotation);
            int cols = Math.Max(1, (int)ins.ColumnCount), rows = Math.Max(1, (int)ins.RowCount);
            var outer = _scale;
            _scale *= Math.Max(Math.Abs(ins.XScale), Math.Abs(ins.YScale));
            for (int r = 0; r < rows && !_full; r++)
                for (int c = 0; c < cols && !_full; c++)
                {
                    var bm = ocs * Mat.Translate(c * ins.ColumnSpacing, r * ins.RowSpacing, 0) * Mat.Scale(ins.XScale, ins.YScale, ins.ZScale) * Mat.Translate(-bp.X, -bp.Y, -bp.Z);
                    AddAll(b.Entities, bm, layer, b.Name, color, noLevel, depth + 1);
                }
            _scale = outer;
        }

        private void AddAttribute(AttributeEntity a, Insert ins, Mat m, int layer, int color, bool noLevel)
        {
            if ((a.Flags & AttributeFlags.Hidden) != 0) return;
            var it = new Item { Kind = ItemKind.Text, Type = "ATTRIB", Tag = a.Tag, Handle = a.Handle.ToString("X"), Block = ins.Block?.Name, NoLevel = noLevel };
            it.Layer = (a.Layer?.Name ?? "0") == "0" ? layer : LayerOf(a.Layer);
            it.Color = a.Color.IsByLayer ? _d.Layers[it.Layer].Color : Rgb(a.Color, color);
            AddText(it, a, m, (m * Ocs(ins.Normal)).Apply(V(ins.InsertPoint)));
        }

        private void Poly(Func<ItemKind, Item> make, List<P3> pts, bool closed, Mat m, double thickness)
        {
            // A polyline drawn back to its start point is closed in all but name.
            if (!closed && pts.Count > 3 && Math.Abs(pts[0].Z - pts[pts.Count - 1].Z) < 1e-9)
            {
                double len = 0;
                for (int i = 1; i < pts.Count; i++) len += P3.Dist2D(pts[i - 1], pts[i]);
                closed = len > 0 && P3.Dist2D(pts[0], pts[pts.Count - 1]) < len * 1e-6;
            }
            if (closed && pts.Count > 1 && P3.Dist2D(pts[0], pts[pts.Count - 1]) < 1e-9) pts.RemoveAt(pts.Count - 1);
            if (closed && pts.Count < 3) closed = false;
            var it = make(closed ? ItemKind.Area : ItemKind.Curve);
            it.Thickness = thickness;
            Ring(it, m, pts.ToArray());
            Push(it);
        }

        private void AddHatch(Item it, Hatch h, Mat m)
        {
            it.Solid = h.IsSolid;
            it.Pattern = h.Pattern?.Name;
            var om = m * Ocs(h.Normal);
            foreach (var path in h.Paths)
            {
                if ((path.Flags & BoundaryPathFlags.Textbox) != 0) continue;
                var ring = HatchRing(path, h.Elevation);
                if (ring.Count >= 3) Ring(it, om, ring.ToArray());
            }
            Push(it);
        }

        private List<P3> HatchRing(Hatch.BoundaryPath path, double z)
        {
            var ring = new List<P3>();
            // Each edge may be stored in either direction, and clockwise arcs with mirrored angles, so
            // every edge offers its possible readings and the one that joins on best is taken.
            var edges = new List<List<List<P3>>>();
            foreach (var e in path.Edges)
            {
                switch (e)
                {
                    case Hatch.BoundaryPath.Polyline p:
                        {
                            var pts = new List<P3>();
                            for (int i = 0; i < p.Vertices.Count; i++)
                            {
                                var a = p.Vertices[i];
                                pts.Add(new P3(a.X, a.Y, z));
                                if (Math.Abs(a.Z) > 1e-9) // Z holds the bulge
                                {
                                    var b = p.Vertices[(i + 1) % p.Vertices.Count];
                                    Bulge(pts, new P3(a.X, a.Y, z), new P3(b.X, b.Y, z), a.Z);
                                }
                            }
                            edges.Add(new List<List<P3>> { pts });
                            break;
                        }
                    case Hatch.BoundaryPath.Line l:
                        edges.Add(new List<List<P3>> { new List<P3> { new P3(l.Start.X, l.Start.Y, z), new P3(l.End.X, l.End.Y, z) } });
                        break;
                    case Hatch.BoundaryPath.Arc a:
                        {
                            var opts = new List<List<P3>>();
                            foreach (var sign in a.CounterClockWise ? new[] { 1 } : new[] { -1, 1 })
                            {
                                double s = a.StartAngle * sign, sw = (a.EndAngle - a.StartAngle);
                                while (sw <= 1e-9) sw += 2 * Math.PI;
                                while (sw > 2 * Math.PI + 1e-9) sw -= 2 * Math.PI;
                                var pts = new List<P3>();
                                ArcPts(pts, a.Center.X, a.Center.Y, z, a.Radius, s, sw * sign);
                                opts.Add(pts);
                            }
                            edges.Add(opts);
                            break;
                        }
                    case Hatch.BoundaryPath.Ellipse el:
                        {
                            var opts = new List<List<P3>>();
                            double mx = el.MajorAxisEndPoint.X, my = el.MajorAxisEndPoint.Y, k = el.RadiusRatio;
                            foreach (var sign in el.CounterClockWise ? new[] { 1 } : new[] { -1, 1 })
                            {
                                double s = el.StartAngle * sign, sw = el.EndAngle - el.StartAngle;
                                while (sw <= 1e-9) sw += 2 * Math.PI;
                                while (sw > 2 * Math.PI + 1e-9) sw -= 2 * Math.PI;
                                var pts = new List<P3>();
                                for (int i = 0; i <= 64; i++)
                                {
                                    double t = s + sign * sw * i / 64, c = Math.Cos(t), q = Math.Sin(t);
                                    pts.Add(new P3(el.Center.X + mx * c - my * k * q, el.Center.Y + my * c + mx * k * q, z));
                                }
                                opts.Add(pts);
                            }
                            edges.Add(opts);
                            break;
                        }
                    case Hatch.BoundaryPath.Spline s:
                        {
                            List<P3> pts;
                            try { pts = s.PolygonalVertexes(Math.Max(16, 8 * s.ControlPoints.Count)).Select(v => new P3(v.X, v.Y, z)).ToList(); }
                            catch (Exception) { pts = s.ControlPoints.Select(v => new P3(v.X, v.Y, z)).ToList(); }
                            edges.Add(new List<List<P3>> { pts });
                            break;
                        }
                }
            }
            edges.RemoveAll(o => o.All(p => p.Count == 0));
            if (edges.Count == 0) return ring;
            for (int i = 0; i < edges.Count; i++)
            {
                List<P3>? best = null; double bd = double.MaxValue;
                foreach (var o in edges[i])
                    foreach (var rev in new[] { false, true })
                    {
                        P3 s = rev ? o[o.Count - 1] : o[0], e = rev ? o[0] : o[o.Count - 1];
                        double d = 0;
                        if (i > 0) d += P3.Dist2D(ring[ring.Count - 1], s);
                        if (edges.Count > 1 && (i == 0 || edges[(i + 1) % edges.Count].Count == 1))
                            d += edges[(i + 1) % edges.Count].Min(n => Math.Min(P3.Dist2D(e, n[0]), P3.Dist2D(e, n[n.Count - 1])));
                        if (d < bd - 1e-9) { bd = d; best = rev ? Enumerable.Reverse(o).ToList() : o; }
                    }
                if (best != null) ring.AddRange(ring.Count > 0 && P3.Dist2D(ring[ring.Count - 1], best[0]) < 1e-9 ? best.Skip(1) : best);
            }
            if (ring.Count > 1 && P3.Dist2D(ring[0], ring[ring.Count - 1]) < 1e-9) ring.RemoveAt(ring.Count - 1);
            return ring;
        }

        private void AddText(Item it, TextEntity t, Mat m, P3? anchor)
        {
            var s = CleanText(t.Value);
            if (s.Length == 0 || t.Height <= 0) return;
            var om = m * Ocs(t.Normal);
            var w = WidthOf(s) * t.Height * (t.WidthFactor > 0 ? t.WidthFactor : 1);
            int ha = 0, va = 0; // 0 left/baseline, 1 middle, 2 right/top
            var at = t.InsertPoint;
            var vert = t is AttributeBase ab ? ab.VerticalAlignment : t.VerticalAlignment;
            if (t.HorizontalAlignment != TextHorizontalAlignment.Left || vert != TextVerticalAlignmentType.Baseline)
            {
                if (t.HorizontalAlignment == TextHorizontalAlignment.Aligned || t.HorizontalAlignment == TextHorizontalAlignment.Fit) { }
                else
                {
                    at = t.AlignmentPoint;
                    ha = t.HorizontalAlignment == TextHorizontalAlignment.Right ? 2 : t.HorizontalAlignment == TextHorizontalAlignment.Left ? 0 : 1;
                    va = t.HorizontalAlignment == TextHorizontalAlignment.Middle || vert == TextVerticalAlignmentType.Middle ? 1 : vert == TextVerticalAlignmentType.Top ? 2 : 0;
                }
            }
            PlaceText(it, s, V(at), t.Height, w, t.Height, t.Rotation, ha, va, om, anchor);
        }

        private void MText(Item it, string plain, XYZ at, double height, double rot, int attach, Mat m, XYZ? anchor = null)
        {
            var s = CleanText(plain);
            if (s.Length == 0 || height <= 0) return;
            var lines = s.Split('\n');
            attach -= 1; // TopLeft is 1 in the DXF numbering
            if (attach < 0 || attach > 8) attach = 0;
            var h = height * (1 + (lines.Length - 1) * 1.66);
            PlaceText(it, s, V(at), height, lines.Max(WidthOf) * height, h, rot, attach % 3, 2 - attach / 3, m, anchor.HasValue ? m.Apply(V(anchor.Value)) : (P3?)null);
        }

        private void PlaceText(Item it, string s, P3 at, double height, double w, double h, double rot, int ha, int va, Mat m, P3? anchor)
        {
            double cx = (ha == 0 ? w / 2 : ha == 2 ? -w / 2 : 0), cy = (va == 0 ? h / 2 : va == 2 ? -h / 2 : 0), c = Math.Cos(rot), q = Math.Sin(rot);
            var dir = m.Dir(new P3(c, q)); var up = m.Dir(new P3(-q, c));
            var k = Math.Sqrt(up.X * up.X + up.Y * up.Y);
            if (k < 1e-12) return;
            it.Text = s;
            it.Height = height * k;
            it.Width = w * Math.Sqrt(dir.X * dir.X + dir.Y * dir.Y);
            it.Rotation = Math.Atan2(dir.Y, dir.X);
            it.Center = m.Apply(new P3(at.X + cx * c - cy * q, at.Y + cx * q + cy * c, at.Z));
            it.Anchor = anchor ?? m.Apply(at);
            it.Rings.Add(new[] { it.Center });
            if (!it.Center.IsFinite || !it.Anchor.IsFinite) { _badCoords++; return; }
            Push(it);
        }

        private static double WidthOf(string s) { double w = 0; foreach (var ch in s) w += ch > 0x2E80 ? 1.0 : 0.7; return w; }

        public static string CleanText(string? s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            s = s!.Replace("%%p", "±").Replace("%%P", "±").Replace("%%d", "°").Replace("%%D", "°").Replace("%%c", "Ø").Replace("%%C", "Ø")
                 .Replace("%%u", "").Replace("%%U", "").Replace("%%o", "").Replace("%%O", "").Replace("\r\n", "\n").Replace('\r', '\n').Replace("\\P", "\n");
            return s.Trim();
        }

        private void Ring(Item it, Mat m, P3[] pts)
        {
            if (pts.Length == 0) return;
            for (int i = 0; i < pts.Length; i++)
            {
                pts[i] = m.Apply(pts[i]);
                if (!pts[i].IsFinite) { _badCoords++; return; }
            }
            it.Rings.Add(pts);
        }

        private void Push(Item it)
        {
            if (it.Rings.Count == 0) return;
            it.Id = _d.Items.Count;
            _d.Items.Add(it);
        }

        // ------------------------------------------------------------ helpers

        private static P3 V(XYZ p) => new P3(p.X, p.Y, p.Z);
        private static P3 Unit(P3 p) { var l = Math.Sqrt(p.X * p.X + p.Y * p.Y + p.Z * p.Z); return l < 1e-12 ? new P3(0, 0, 1) : new P3(p.X / l, p.Y / l, p.Z / l); }
        private static Mat Ocs(XYZ n) => Mat.Ocs(n.X, n.Y, n.Z);

        /// <summary>Pieces for an arc: 5 degrees each, or fewer where the error stays under a millionth of the drawing's size.</summary>
        private int Steps(double r, double sweep)
        {
            var a = Math.PI / 36;
            if (_fine > 0 && r > 0) a = Math.Max(a, Math.Min(Math.PI / 6, 2 * Math.Acos(Math.Max(0, 1 - _fine / r))));
            return Math.Max(2, (int)Math.Ceiling(Math.Abs(sweep) / a - 1e-9));
        }

        private void ArcPts(List<P3> pts, double cx, double cy, double cz, double r, double start, double sweep)
        {
            var n = Steps(r * _scale, sweep);
            for (int i = 0; i <= n; i++) { var a = start + sweep * i / n; pts.Add(new P3(cx + r * Math.Cos(a), cy + r * Math.Sin(a), cz)); }
        }

        /// <summary>Adds the points strictly between a and b on a bulged polyline segment.</summary>
        private void Bulge(List<P3> pts, P3 a, P3 b, double bulge)
        {
            double dx = b.X - a.X, dy = b.Y - a.Y, chord = Math.Sqrt(dx * dx + dy * dy);
            if (chord < 1e-12) return;
            double ang = 4 * Math.Atan(bulge), k = (1 - bulge * bulge) / (4 * bulge); // centre offset along the left normal, in chords
            double cx = (a.X + b.X) / 2 - dy * k, cy = (a.Y + b.Y) / 2 + dx * k;
            double r = Math.Sqrt((a.X - cx) * (a.X - cx) + (a.Y - cy) * (a.Y - cy)), s = Math.Atan2(a.Y - cy, a.X - cx);
            var n = Steps(r * _scale, ang);
            for (int i = 1; i < n; i++) { var t = s + ang * i / n; pts.Add(new P3(cx + r * Math.Cos(t), cy + r * Math.Sin(t), a.Z)); }
        }

        /// <summary>Moves everything near 0,0 so large grid coordinates keep their precision on screen.</summary>
        private void Recentre()
        {
            foreach (var it in _d.Items) it.Bound();
            // Ignore the odd stray object far away: take the middle 98 % of the objects.
            var xs = _d.Items.Select(i => (i.MinX + i.MaxX) / 2).OrderBy(v => v).ToList();
            var ys = _d.Items.Select(i => (i.MinY + i.MaxY) / 2).OrderBy(v => v).ToList();
            int lo = xs.Count / 100, hi = xs.Count - 1 - lo;
            double ox = Math.Floor((xs[lo] + xs[hi]) / 2), oy = Math.Floor((ys[lo] + ys[hi]) / 2);
            double x0 = double.MaxValue, x1 = double.MinValue, y0 = double.MaxValue, y1 = double.MinValue;
            foreach (var it in _d.Items)
            {
                double mx = (it.MinX + it.MaxX) / 2, my = (it.MinY + it.MaxY) / 2;
                if (mx >= xs[lo] && mx <= xs[hi] && my >= ys[lo] && my <= ys[hi])
                {
                    x0 = Math.Min(x0, it.MinX); x1 = Math.Max(x1, it.MaxX); y0 = Math.Min(y0, it.MinY); y1 = Math.Max(y1, it.MaxY);
                }
            }
            if (x1 < x0) { x0 = xs[0]; x1 = xs[xs.Count - 1]; y0 = ys[0]; y1 = ys[ys.Count - 1]; }
            _d.OriginX = ox; _d.OriginY = oy; _d.Width = x1 - x0; _d.HeightY = y1 - y0;
            foreach (var it in _d.Items)
            {
                foreach (var r in it.Rings) for (int i = 0; i < r.Length; i++) { r[i].X -= ox; r[i].Y -= oy; }
                it.Center.X -= ox; it.Center.Y -= oy; it.Anchor.X -= ox; it.Anchor.Y -= oy;
                it.Bound();
            }
        }

        private void GuessUnit(CadDocument doc)
        {
            var size = Math.Max(_d.Width, _d.HeightY);
            bool hkGrid = _d.OriginX > 790000 && _d.OriginX < 870000 && _d.OriginY > 795000 && _d.OriginY < 850000 && size < 80000;
            var u = doc.Header.InsUnits;
            double? f = u switch
            {
                UnitsType.Millimeters => 0.001, UnitsType.Centimeters => 0.01, UnitsType.Meters => 1, UnitsType.Kilometers => 1000,
                UnitsType.Inches => 0.0254, UnitsType.Feet => 0.3048, _ => (double?)null,
            };
            if (hkGrid) { _d.Unit = 1; _d.UnitSource = "HK1980 Grid coordinates"; }
            else if (f.HasValue && size * f.Value >= 2 && size * f.Value <= 50000) { _d.Unit = f.Value; _d.UnitSource = "drawing setting"; }
            else { _d.Unit = size > 3000 ? 0.001 : 1; _d.UnitSource = "guessed from size"; }
            if (hkGrid && f.HasValue && f.Value != 1) _d.Warnings.Add($"The drawing says its unit is {u.ToString().ToLowerInvariant()}, but its coordinates are Hong Kong grid metres. Metres are used.");
        }

        private static string VersionName(ACadVersion v) => v switch
        {
            ACadVersion.AC1009 => "R12", ACadVersion.AC1012 => "R13", ACadVersion.AC1014 => "R14", ACadVersion.AC1015 => "2000", ACadVersion.AC1018 => "2004",
            ACadVersion.AC1021 => "2007", ACadVersion.AC1024 => "2010", ACadVersion.AC1027 => "2013", ACadVersion.AC1032 => "2018", _ => v.ToString(),
        };
    }
}
