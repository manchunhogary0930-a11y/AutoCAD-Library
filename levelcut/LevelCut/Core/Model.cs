using System;
using System.Collections.Generic;

namespace LevelCut.Core
{
    public struct P3
    {
        public double X, Y, Z;
        public P3(double x, double y, double z = 0) { X = x; Y = y; Z = z; }
        public static double Dist2D(P3 a, P3 b) { double dx = a.X - b.X, dy = a.Y - b.Y; return Math.Sqrt(dx * dx + dy * dy); }
        public bool IsFinite => Ok(X) && Ok(Y) && Ok(Z);
        private static bool Ok(double v) => !double.IsNaN(v) && Math.Abs(v) < 1e12;
    }

    /// <summary>A 3x4 affine transform. (A * B).Apply(p) == A.Apply(B.Apply(p)).</summary>
    public sealed class Mat
    {
        private readonly double[] _m; // row major, 3 rows of 4
        private Mat(double[] m) => _m = m;
        public static readonly Mat Identity = new Mat(new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0 });
        public static Mat Translate(double x, double y, double z) => new Mat(new[] { 1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z });
        public static Mat Scale(double x, double y, double z) => new Mat(new[] { x, 0, 0, 0, 0, y, 0, 0, 0, 0, z, 0 });
        public static Mat RotateZ(double a) { double c = Math.Cos(a), s = Math.Sin(a); return new Mat(new[] { c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0 }); }

        /// <summary>Object coordinate system to world, by the DXF arbitrary axis rule.</summary>
        public static Mat Ocs(double nx, double ny, double nz)
        {
            var len = Math.Sqrt(nx * nx + ny * ny + nz * nz);
            if (len < 1e-12) return Identity;
            nx /= len; ny /= len; nz /= len;
            if (Math.Abs(nx) < 1e-12 && Math.Abs(ny) < 1e-12 && nz > 0) return Identity;
            double ax, ay, az;
            if (Math.Abs(nx) < 1.0 / 64 && Math.Abs(ny) < 1.0 / 64) { ax = nz; ay = 0; az = -nx; }  // Y x N
            else { ax = -ny; ay = nx; az = 0; }                                                     // Z x N
            var al = Math.Sqrt(ax * ax + ay * ay + az * az);
            ax /= al; ay /= al; az /= al;
            double bx = ny * az - nz * ay, by = nz * ax - nx * az, bz = nx * ay - ny * ax;
            return new Mat(new[] { ax, bx, nx, 0, ay, by, ny, 0, az, bz, nz, 0 });
        }

        public static Mat operator *(Mat a, Mat b)
        {
            var r = new double[12];
            for (int i = 0; i < 3; i++)
                for (int j = 0; j < 4; j++)
                    r[i * 4 + j] = a._m[i * 4] * b._m[j] + a._m[i * 4 + 1] * b._m[4 + j] + a._m[i * 4 + 2] * b._m[8 + j] + (j == 3 ? a._m[i * 4 + 3] : 0);
            return new Mat(r);
        }

        public P3 Apply(P3 p) => new P3(
            _m[0] * p.X + _m[1] * p.Y + _m[2] * p.Z + _m[3],
            _m[4] * p.X + _m[5] * p.Y + _m[6] * p.Z + _m[7],
            _m[8] * p.X + _m[9] * p.Y + _m[10] * p.Z + _m[11]);
        /// <summary>Transforms a direction (no translation).</summary>
        public P3 Dir(P3 p) => new P3(
            _m[0] * p.X + _m[1] * p.Y + _m[2] * p.Z,
            _m[4] * p.X + _m[5] * p.Y + _m[6] * p.Z,
            _m[8] * p.X + _m[9] * p.Y + _m[10] * p.Z);
    }

    public enum ItemKind { Curve = 0, Area = 1, Hatch = 2, Text = 3, Point = 4, Face = 5 }
    public enum LevelSource { None = 0, Geometry = 1, Label = 2, TextInside = 3, LayerName = 4, Connected = 5, Boundary = 6, Spot = 7, Layer = 8, Manual = 9 }
    public enum Role { Auto = 0, Ground = 1, Slab = 2, Mark = 3, Ignore = 4 }

    /// <summary>One drawn thing after blocks are opened up: a curve, closed area, hatch, text, point or 3D face.</summary>
    public sealed class Item
    {
        public int Id;
        public ItemKind Kind;
        public int Layer;
        public int Color;          // 0xRRGGBB, or -1 for "black/white" (ACI 7)
        public string Type = "";   // AutoCAD object name
        public string Handle = "";
        public string? Block;      // name of the block it came from
        public List<P3[]> Rings = new List<P3[]>();
        public bool Solid;         // hatch with solid fill
        public string? Pattern;
        public double Thickness;   // extrusion, drawing units
        public bool NoLevel;       // dimension parts and so on: never given a level
        // text
        public string? Text;
        public string? Tag;        // attribute name
        public double Height, Rotation, Width; // drawing units, radians
        public P3 Center;          // middle of the text
        public P3 Anchor;          // the point the text refers to (insertion point of its block, or of the text)

        // recognised
        public LevelSource Source;
        public double Level;       // metres; for geometry with varying Z this is the lowest
        public double LevelMax;
        public int Confidence;     // 3 high, 2 medium, 1 low
        public Role AutoRole;
        public string? Note;
        public bool HasLevel => Source != LevelSource.None;
        /// <summary>Levels come from each vertex's own Z, not one number for the whole object.</summary>
        public bool PerVertex => Source == LevelSource.Geometry;

        public double MinX, MinY, MaxX, MaxY;
        public void Bound()
        {
            MinX = MinY = double.MaxValue; MaxX = MaxY = double.MinValue;
            foreach (var r in Rings) foreach (var p in r)
                {
                    if (p.X < MinX) MinX = p.X; if (p.X > MaxX) MaxX = p.X;
                    if (p.Y < MinY) MinY = p.Y; if (p.Y > MaxY) MaxY = p.Y;
                }
        }
        public bool Closed => Kind == ItemKind.Area || Kind == ItemKind.Hatch;
    }

    public sealed class LayerInfo
    {
        public string Name = "";
        public int Color;
        public bool Visible = true;      // hidden layers are neither drawn nor cut
        public Role Role = Role.Auto;    // user's choice
        public double? Level;            // user's level for the whole layer, metres
        public double Depth;             // slab depth below its level, metres
        public bool GroundName, SkipAreaName, MarkName;
        public double? NameLevel; public int NameConfidence;
    }

    public sealed class Drawing
    {
        public string Name = "";
        public string Version = "";
        public string Hash = "";
        public List<Item> Items = new List<Item>();
        public List<LayerInfo> Layers = new List<LayerInfo>();
        public List<string> Warnings = new List<string>();
        /// <summary>World coordinates of the local origin; item coordinates are relative to it.</summary>
        public double OriginX, OriginY;
        public double Width, HeightY;
        public double Unit = 1;          // metres per drawing unit
        public string UnitSource = "";
        /// <summary>Per item level set by the user, metres. NaN means "no level".</summary>
        public Dictionary<int, double> Overrides = new Dictionary<int, double>();
    }
}
