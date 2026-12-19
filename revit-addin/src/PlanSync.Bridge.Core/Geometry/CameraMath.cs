using System;
using PlanSync.Bridge.Protocol;

namespace PlanSync.Bridge.Geometry
{
    public enum LengthUnit { Metres, Millimetres, Feet }

    /// <summary>Unit conversion and camera vector clean-up for Revit's perspective views.</summary>
    public static class CameraMath
    {
        public const double MetresPerFoot = 0.3048;

        public static LengthUnit ParseUnit(string? unit)
        {
            switch ((unit ?? "m").Trim().ToLowerInvariant())
            {
                case "m": case "metre": case "metres": case "meter": case "meters": return LengthUnit.Metres;
                case "mm": case "millimetre": case "millimetres": return LengthUnit.Millimetres;
                case "ft": case "feet": case "foot": return LengthUnit.Feet;
                default: throw new BridgeException(ErrorCodes.BadRequest, $"Unknown unit '{unit}'. Use m, mm or ft.");
            }
        }

        /// <summary>Revit stores every length in decimal feet.</summary>
        public static double ToFeet(double value, LengthUnit unit)
        {
            switch (unit)
            {
                case LengthUnit.Metres: return value / MetresPerFoot;
                case LengthUnit.Millimetres: return value / 1000.0 / MetresPerFoot;
                default: return value;
            }
        }

        public static Vec3 ToFeet(Vec3 v, LengthUnit unit) =>
            new Vec3(ToFeet(v.X, unit), ToFeet(v.Y, unit), ToFeet(v.Z, unit));

        /// <summary>
        /// Returns a unit up vector that is exactly perpendicular to <paramref name="forward"/>,
        /// as <c>ViewOrientation3D</c> requires. It keeps as much of <paramref name="upHint"/> as it can
        /// (world Z when no hint is given). When the camera looks straight up or down, the hint is useless,
        /// so world Y is used instead.
        /// </summary>
        public static Vec3 PerpendicularUp(Vec3 forward, Vec3? upHint = null)
        {
            var f = forward.Normalized();
            var hint = upHint.HasValue && upHint.Value.Length > 1e-9 ? upHint.Value.Normalized() : Vec3.UnitZ;
            var up = hint - f * f.Dot(hint);
            if (up.Length < 1e-6)
            {
                // Forward is parallel to the hint (e.g. a top-down view with a Z hint).
                var fallback = Math.Abs(f.Dot(Vec3.UnitY)) < 0.99 ? Vec3.UnitY : Vec3.UnitX;
                up = fallback - f * f.Dot(fallback);
            }
            return up.Normalized();
        }
    }
}
