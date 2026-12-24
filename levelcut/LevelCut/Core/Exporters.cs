using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using ACadSharp;
using ACadSharp.Entities;
using ACadSharp.IO;
using ACadSharp.Tables;
using ACadSharp.Types.Units;
using CSMath;

namespace LevelCut.Core
{
    public static class Exporters
    {
        private const double CapHeight = 0.716; // of the font size, Helvetica and Arial
        private static string N(double v) => Math.Round(v, 4).ToString("0.####", CultureInfo.InvariantCulture);

        // ------------------------------------------------------------ SVG

        public static string Svg(Sheet s)
        {
            var b = new StringBuilder();
            b.Append($"<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{N(s.W)}mm\" height=\"{N(s.H)}mm\" viewBox=\"0 0 {N(s.W)} {N(s.H)}\" font-family=\"Arial, Helvetica, 'Microsoft JhengHei', 'PingFang TC', 'Noto Sans CJK TC', sans-serif\">");
            b.Append($"<title>{Esc(s.Title)}</title><rect width=\"{N(s.W)}\" height=\"{N(s.H)}\" fill=\"#fff\"/>");
            foreach (var p in s.Prims)
            {
                if (p.Text != null)
                {
                    double x = p.Pts[0], y = s.H - p.Pts[1];
                    b.Append($"<text x=\"{N(x)}\" y=\"{N(y)}\" font-size=\"{N(p.Size / CapHeight)}\" fill=\"{Hex(p.Stroke)}\"");
                    if (p.Anchor != Anchor.Start) b.Append(p.Anchor == Anchor.Middle ? " text-anchor=\"middle\"" : " text-anchor=\"end\"");
                    if (p.Vertical) b.Append($" transform=\"rotate(-90 {N(x)} {N(y)})\"");
                    b.Append('>').Append(Esc(p.Text)).Append("</text>");
                    continue;
                }
                b.Append(p.Closed ? "<polygon points=\"" : "<polyline points=\"");
                for (int i = 0; i + 1 < p.Pts.Length; i += 2) b.Append(i > 0 ? " " : "").Append(N(p.Pts[i])).Append(',').Append(N(s.H - p.Pts[i + 1]));
                b.Append($"\" fill=\"{(p.Fill >= 0 ? Hex(p.Fill) : "none")}\"");
                if (p.Stroke >= 0)
                {
                    b.Append($" stroke=\"{Hex(p.Stroke)}\" stroke-width=\"{N(p.Width)}\" stroke-linejoin=\"round\"");
                    if (p.Dashed) b.Append(" stroke-dasharray=\"2.5 1.5\"");
                }
                b.Append("/>");
            }
            return b.Append("</svg>").ToString();
        }

        private static string Hex(int c) => "#" + c.ToString("x6");
        private static string Esc(string t)
        {
            var b = new StringBuilder();
            foreach (var c in t) b.Append(c switch { '&' => "&amp;", '<' => "&lt;", '>' => "&gt;", '"' => "&quot;", _ => c < 32 ? " " : c.ToString() });
            return b.ToString();
        }

        // ------------------------------------------------------------ PDF

        // Helvetica widths for characters 32 to 126, in 1/1000 of the font size.
        private static readonly int[] Helv = {
            278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,
            1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,
            333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,556,556,333,500,278,556,500,722,500,500,500,334,260,334,584 };

        public static byte[] Pdf(Sheet s)
        {
            const double K = 72 / 25.4;
            var c = new StringBuilder("1 J 1 j\n");
            string Rgb(int v) => $"{N((v >> 16 & 255) / 255.0)} {N((v >> 8 & 255) / 255.0)} {N((v & 255) / 255.0)}";
            string P(double v) => N(v * K);
            foreach (var p in s.Prims)
            {
                if (p.Text != null)
                {
                    var fs = p.Size / CapHeight;
                    if (p.Text.All(ch => ch >= 32 && ch < 127))
                    {
                        var w = p.Text.Sum(ch => Helv[ch - 32]) / 1000.0 * fs;
                        var shift = p.Anchor == Anchor.Middle ? -w / 2 : p.Anchor == Anchor.End ? -w : 0;
                        double x = p.Pts[0] + (p.Vertical ? 0 : shift), y = p.Pts[1] + (p.Vertical ? shift : 0);
                        c.Append($"BT {Rgb(p.Stroke)} rg /F1 {P(fs)} Tf {(p.Vertical ? "0 1 -1 0" : "1 0 0 1")} {P(x)} {P(y)} Tm (")
                         .Append(p.Text.Replace("\\", "\\\\").Replace("(", "\\(").Replace(")", "\\)")).Append(") Tj ET\n");
                    }
                    else
                    {
                        // Other scripts are drawn as shapes, so they look right on any PC without the font.
                        using var path = TextPath(p, fs);
                        if (path.PointCount == 0) continue;
                        c.Append(Rgb(p.Stroke)).Append(" rg\n");
                        AppendPath(c, path, P);
                        c.Append("f\n");
                    }
                    continue;
                }
                if (p.Fill >= 0) c.Append(Rgb(p.Fill)).Append(" rg ");
                if (p.Stroke >= 0) c.Append(Rgb(p.Stroke)).Append(" RG ").Append(P(p.Width)).Append(p.Dashed ? $" w [{P(2.5)} {P(1.5)}] 0 d\n" : " w [] 0 d\n");
                for (int i = 0; i + 1 < p.Pts.Length; i += 2) c.Append(P(p.Pts[i])).Append(' ').Append(P(p.Pts[i + 1])).Append(i == 0 ? " m\n" : " l\n");
                c.Append(p.Closed ? (p.Fill >= 0 ? (p.Stroke >= 0 ? "b\n" : "f\n") : "s\n") : "S\n");
            }

            var ms = new MemoryStream(); var at = new List<long>();
            void W(string t) { var q = Encoding.GetEncoding(28591).GetBytes(t); ms.Write(q, 0, q.Length); }
            void Obj(string t) { at.Add(ms.Position); W($"{at.Count} 0 obj\n{t}\nendobj\n"); }
            W("%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n");
            Obj("<</Type/Catalog/Pages 2 0 R/ViewerPreferences<</PrintScaling/None>>>>"); // print at 100 % by default, so the scale holds
            Obj("<</Type/Pages/Kids[3 0 R]/Count 1>>");
            Obj($"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {N(s.W * K)} {N(s.H * K)}]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>");
            Obj("<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>");
            var z = Deflate(Encoding.ASCII.GetBytes(c.ToString()));
            at.Add(ms.Position); W($"5 0 obj\n<</Length {z.Length}/Filter/FlateDecode>>\nstream\n"); ms.Write(z, 0, z.Length); W("\nendstream\nendobj\n");
            Obj("<</Title<FEFF" + string.Concat(s.Title.Select(ch => ((int)ch).ToString("X4"))) + ">/Producer(LevelCut)>>");
            var x0 = ms.Position;
            W($"xref\n0 {at.Count + 1}\n0000000000 65535 f \n" + string.Concat(at.Select(o => o.ToString("0000000000") + " 00000 n \n")));
            W($"trailer\n<</Size {at.Count + 1}/Root 1 0 R/Info 6 0 R>>\nstartxref\n{x0}\n%%EOF\n");
            return ms.ToArray();
        }

        private static byte[] Deflate(byte[] data)
        {
            var ms = new MemoryStream(); ms.WriteByte(0x78); ms.WriteByte(0x9C);
            using (var d = new DeflateStream(ms, CompressionLevel.Optimal, true)) d.Write(data, 0, data.Length);
            uint a = 1, b = 0; foreach (var x in data) { a = (a + x) % 65521; b = (b + a) % 65521; }
            foreach (var v in new[] { b >> 8, b, a >> 8, a }) ms.WriteByte((byte)v);
            return ms.ToArray();
        }

        private static void AppendPath(StringBuilder c, GraphicsPath g, Func<double, string> P)
        {
            var pts = g.PathPoints; var ty = g.PathTypes;
            for (int i = 0; i < pts.Length; i++)
            {
                var k = ty[i] & 7;
                if (k == 0) c.Append($"{P(pts[i].X)} {P(pts[i].Y)} m\n");
                else if (k == 1) c.Append($"{P(pts[i].X)} {P(pts[i].Y)} l\n");
                else if (i + 2 < pts.Length) { c.Append($"{P(pts[i].X)} {P(pts[i].Y)} {P(pts[i + 1].X)} {P(pts[i + 1].Y)} {P(pts[i + 2].X)} {P(pts[i + 2].Y)} c\n"); i += 2; }
                if ((ty[i] & 0x80) != 0) c.Append("h\n");
            }
        }

        // ------------------------------------------------------------ PNG

        private static FontFamily? _latin, _wide;
        private static FontFamily Family(bool wide)
        {
            FontFamily Find(params string[] names)
            {
                foreach (var n in names) try { return new FontFamily(n); } catch (ArgumentException) { }
                return FontFamily.GenericSansSerif;
            }
            return wide ? _wide ??= Find("Microsoft JhengHei", "Microsoft YaHei", "MingLiU", "Noto Sans CJK TC") : _latin ??= Find("Arial", "Liberation Sans");
        }

        /// <summary>The text as shapes, in paper mm with y up.</summary>
        private static GraphicsPath TextPath(Prim p, double fs)
        {
            var fam = Family(p.Text!.Any(ch => ch > 0x2E80));
            var path = new GraphicsPath(FillMode.Winding);
            const float em = 100;
            using (var f = new StringFormat(StringFormat.GenericTypographic) { FormatFlags = StringFormatFlags.NoClip | StringFormatFlags.NoWrap | StringFormatFlags.MeasureTrailingSpaces })
                path.AddString(p.Text, fam, (int)FontStyle.Regular, em, new PointF(0, 0), f);
            if (path.PointCount == 0) return path;
            var asc = em * fam.GetCellAscent(FontStyle.Regular) / fam.GetEmHeight(FontStyle.Regular);
            var box = path.GetBounds();
            var shift = p.Anchor == Anchor.Middle ? -(box.Left + box.Width / 2) : p.Anchor == Anchor.End ? -box.Right : 0;
            var k = (float)(fs / em);
            using var m = new Matrix();
            m.Translate((float)p.Pts[0], (float)p.Pts[1]);
            if (p.Vertical) m.Rotate(90);
            m.Scale(k, -k);
            m.Translate(shift, -asc);
            path.Transform(m);
            return path;
        }

        public static byte[] Png(Sheet s, int dpi)
        {
            var k = dpi / 25.4;
            double w = Math.Round(s.W * k), h = Math.Round(s.H * k);
            if (w * h > 180e6 || w > 30000 || h > 30000) throw new DrawingException($"That picture would be {w:N0} × {h:N0} pixels, which is too big. Choose a lower resolution, or use PDF.");
            using var bmp = new Bitmap((int)w, (int)h, PixelFormat.Format24bppRgb);
            bmp.SetResolution(dpi, dpi);
            using (var g = Graphics.FromImage(bmp))
            {
                g.Clear(System.Drawing.Color.White);
                g.PageUnit = GraphicsUnit.Pixel;
                g.SmoothingMode = SmoothingMode.AntiAlias; g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.Transform = new Matrix((float)k, 0, 0, -(float)k, 0, (float)h);
                foreach (var p in s.Prims)
                {
                    if (p.Text != null)
                    {
                        using var path = TextPath(p, p.Size / CapHeight);
                        using var tb = new SolidBrush(C(p.Stroke));
                        g.FillPath(tb, path);
                        continue;
                    }
                    var pts = new PointF[p.Pts.Length / 2];
                    for (int i = 0; i < pts.Length; i++) pts[i] = new PointF((float)p.Pts[2 * i], (float)p.Pts[2 * i + 1]);
                    if (p.Fill >= 0) { using var fb = new SolidBrush(C(p.Fill)); g.FillPolygon(fb, pts); }
                    if (p.Stroke < 0) continue;
                    var width = (float)Math.Max(p.Width, 1 / k);
                    using var pen = new Pen(C(p.Stroke), width) { LineJoin = LineJoin.Round };
                    if (p.Dashed) pen.DashPattern = new[] { 2.5f / width, 1.5f / width };
                    if (p.Closed) g.DrawPolygon(pen, pts); else g.DrawLines(pen, pts);
                }
            }
            using var ms = new MemoryStream();
            bmp.Save(ms, ImageFormat.Png);
            return ms.ToArray();
        }

        private static System.Drawing.Color C(int rgb) => System.Drawing.Color.FromArgb(255, rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255);

        // ------------------------------------------------------------ DXF, DWG

        /// <summary>
        /// The section as CAD objects at full size: x is chainage and y is level, in metres (or mm). With vertical
        /// exaggeration, y is stretched from the datum line.
        /// </summary>
        public static CadDocument Cad(Sheet s, bool mm)
        {
            var doc = new CadDocument(ACadVersion.AC1027);
            var u = mm ? 1000.0 : 1.0;
            doc.Header.InsUnits = mm ? UnitsType.Millimeters : UnitsType.Meters;
            var k = 1 / s.Sx;                                 // metres per paper mm
            double X(double x) => (x - s.X0) * k * u;
            double Y(double y) => (s.Datum + (y - s.Y0) * k) * u;
            var dash = new LineType("LC-DASHED") { Description = "Dashed __ __ __" };
            dash.AddSegment(new LineType.Segment { Length = 2.5 * k * u }); dash.AddSegment(new LineType.Segment { Length = -1.5 * k * u });
            doc.LineTypes.Add(dash);
            var layers = new Dictionary<string, Layer>();
            foreach (var p in s.Prims)
            {
                if (p.Paper) continue;
                var name = "LC-" + p.Layer;
                if (!layers.TryGetValue(name, out var layer))
                {
                    var c = p.Text == null && p.Fill >= 0 && p.Stroke < 0 ? p.Fill : p.Stroke;
                    layers[name] = layer = new Layer(name) { Color = c == 0x1A1F2B ? new ACadSharp.Color(7) : new ACadSharp.Color((byte)(c >> 16), (byte)(c >> 8), (byte)c), LineWeight = Weight(p.Width) };
                    doc.Layers.Add(layer);
                }
                if (p.Text != null)
                {
                    var t = new TextEntity(p.Text) { Layer = layer, Height = p.Size * k * u, Rotation = p.Vertical ? Math.PI / 2 : 0, InsertPoint = new XYZ(X(p.Pts[0]), Y(p.Pts[1]), 0) };
                    if (p.Anchor != Anchor.Start)
                    {
                        t.HorizontalAlignment = p.Anchor == Anchor.Middle ? TextHorizontalAlignment.Center : TextHorizontalAlignment.Right;
                        t.AlignmentPoint = t.InsertPoint;
                        // The insertion point is the left end; CAD programs recompute it, other readers use it as is.
                        var w = p.Text.Sum(ch => ch >= 32 && ch < 127 ? Helv[ch - 32] : 1000) / 1000.0 * t.Height / CapHeight * (p.Anchor == Anchor.Middle ? 0.5 : 1);
                        t.InsertPoint = p.Vertical ? new XYZ(t.AlignmentPoint.X, t.AlignmentPoint.Y - w, 0) : new XYZ(t.AlignmentPoint.X - w, t.AlignmentPoint.Y, 0);
                    }
                    doc.Entities.Add(t);
                    continue;
                }
                var pts = new List<XY>();
                for (int i = 0; i + 1 < p.Pts.Length; i += 2)
                {
                    var q = new XY(X(p.Pts[i]), Y(p.Pts[i + 1]));
                    if (pts.Count == 0 || Math.Abs(q.X - pts[pts.Count - 1].X) + Math.Abs(q.Y - pts[pts.Count - 1].Y) > 1e-9) pts.Add(q);
                }
                if (pts.Count < 2) continue;
                if (p.Fill >= 0 && pts.Count > 2)
                {
                    var h = new Hatch { Layer = layer, IsSolid = true, Pattern = HatchPattern.Solid };
                    var path = new Hatch.BoundaryPath { Flags = BoundaryPathFlags.External | BoundaryPathFlags.Polyline };
                    path.Edges.Add(new Hatch.BoundaryPath.Polyline(pts.Select(q => new XYZ(q.X, q.Y, 0)), true));
                    h.Paths.Add(path);
                    if (p.Stroke >= 0) h.Color = new ACadSharp.Color((byte)(p.Fill >> 16), (byte)(p.Fill >> 8), (byte)p.Fill);
                    doc.Entities.Add(h);
                }
                if (p.Stroke < 0) continue;
                Entity e = pts.Count == 2 ? new Line(new XYZ(pts[0].X, pts[0].Y, 0), new XYZ(pts[1].X, pts[1].Y, 0)) : new LwPolyline(pts.Select(q => new LwPolyline.Vertex(q))) { IsClosed = p.Closed };
                e.Layer = layer;
                if (p.Dashed) e.LineType = dash;
                doc.Entities.Add(e);
            }
            return doc;
        }

        private static LineWeightType Weight(double mm) => mm >= 0.6 ? LineWeightType.W60 : mm >= 0.5 ? LineWeightType.W50 : mm >= 0.35 ? LineWeightType.W35 : mm >= 0.25 ? LineWeightType.W25 : mm >= 0.18 ? LineWeightType.W18 : LineWeightType.W13;

        public static byte[] Dxf(Sheet s, bool mm)
        {
            var ms = new MemoryStream();
            using (var w = new DxfWriter(ms, Cad(s, mm), false)) w.Write();
            return ms.ToArray();
        }

        public static byte[] Dwg(Sheet s, bool mm)
        {
            var ms = new MemoryStream();
            using (var w = new DwgWriter(ms, Cad(s, mm))) w.Write();
            return ms.ToArray();
        }

        // ------------------------------------------------------------ CSV

        private static string Q(string? s)
        {
            s ??= "";
            // A leading = + - @ would run as a formula in Excel.
            if (s.Length > 0 && "=+-@\t".IndexOf(s[0]) >= 0) s = "'" + s;
            return s.IndexOfAny(new[] { ',', '"', '\n', '\r' }) < 0 ? s : "\"" + s.Replace("\"", "\"\"") + "\"";
        }
        private static string M(double v) => double.IsNaN(v) ? "" : v.ToString("0.000", CultureInfo.InvariantCulture);
        private static byte[] Bom(StringBuilder b) => new byte[] { 0xEF, 0xBB, 0xBF }.Concat(Encoding.UTF8.GetBytes(b.ToString())).ToArray();
        private static readonly string[] Conf = { "", "low", "medium", "high" };

        public static byte[] Csv(SectionResult r, Drawing d)
        {
            var b = new StringBuilder("Kind,Chainage from (m),Chainage to (m),Level from (m),Level to (m),Depth (m),Layer,Object,Handle,Level from source,Confidence,Easting,Northing\r\n");
            void Row(string kind, double s0, double s1, double z0, double z1, double depth, int item, double e, double n)
            {
                var it = item >= 0 ? d.Items[item] : null;
                b.Append(kind).Append(',').Append(M(s0)).Append(',').Append(M(s1)).Append(',').Append(M(z0)).Append(',').Append(M(z1)).Append(',').Append(depth > 0 ? M(depth) : "").Append(',')
                 .Append(Q(it == null ? "" : d.Layers[it.Layer].Name)).Append(',').Append(it?.Type).Append(',').Append(it?.Handle).Append(',').Append(it == null || !it.HasLevel ? "" : Source(it.Source)).Append(',').Append(it == null ? "" : Conf[it.Confidence]).Append(',')
                 .Append(double.IsNaN(e) ? "" : M(e)).Append(',').Append(double.IsNaN(n) ? "" : M(n)).Append("\r\n");
            }
            foreach (var c in r.Crossings) Row("Ground crossing", c.S, c.S, c.Z, c.Z, 0, c.Item, c.X + d.OriginX, c.Y + d.OriginY);
            foreach (var g in r.Ground) Row(g.Dashed ? "Ground line (wide gap)" : "Ground line", g.S0, g.S1, g.Z0, g.Z1, 0, -1, double.NaN, double.NaN);
            foreach (var g in r.Slabs) Row("Slab or area", g.S0, g.S1, g.Z0, g.Z1, g.Depth, g.Item, double.NaN, double.NaN);
            foreach (var g in r.Faces) Row("3D face", g.S0, g.S1, g.Z0, g.Z1, 0, g.Item, double.NaN, double.NaN);
            foreach (var g in r.Walls) Row("Wall", g.S0, g.S1, g.Z0, g.Z1, 0, g.Item, double.NaN, double.NaN);
            foreach (var m in r.Marks) Row("Line crossed", m.S, m.S, m.Z, m.Z, 0, m.Item, m.X + d.OriginX, m.Y + d.OriginY);
            return Bom(b);
        }

        public static byte[] LevelsCsv(Drawing d)
        {
            var b = new StringBuilder("Object,Handle,Layer,Block,Lowest level (m),Highest level (m),Level from source,Confidence,Cut as,Note,Easting,Northing\r\n");
            foreach (var it in d.Items)
            {
                if (it.Kind == ItemKind.Text && !it.HasLevel) continue;
                b.Append(it.Type).Append(',').Append(it.Handle).Append(',').Append(Q(d.Layers[it.Layer].Name)).Append(',').Append(Q(it.Block)).Append(',')
                 .Append(it.HasLevel ? M(it.Level) : "").Append(',').Append(it.HasLevel ? M(it.LevelMax) : "").Append(',').Append(it.HasLevel ? Source(it.Source) : "none").Append(',').Append(Conf[it.Confidence]).Append(',')
                 .Append(LevelRecognizer.RoleOf(d, it).ToString().ToLowerInvariant()).Append(',').Append(Q(it.Note)).Append(',')
                 .Append(M((it.MinX + it.MaxX) / 2 + d.OriginX)).Append(',').Append(M((it.MinY + it.MaxY) / 2 + d.OriginY)).Append("\r\n");
            }
            return Bom(b);
        }

        public static string Source(LevelSource s) => s switch
        {
            LevelSource.Geometry => "Z value", LevelSource.Label => "label on line", LevelSource.TextInside => "text inside", LevelSource.LayerName => "layer name", LevelSource.Connected => "joined line",
            LevelSource.Boundary => "matching outline", LevelSource.Spot => "spot level", LevelSource.Layer => "set for layer", LevelSource.Manual => "set by hand", _ => "none",
        };
    }
}
