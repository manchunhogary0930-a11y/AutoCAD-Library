using System;
using System.Collections.Generic;
using System.Globalization;
using System.Threading;
using System.Threading.Tasks;
using PlanSync.Bridge.Geometry;

namespace PlanSync.Bridge.Protocol
{
    public enum CoordinateBasis
    {
        /// <summary>Coordinates are relative to Revit's internal origin (the default).</summary>
        Internal,
        /// <summary>Coordinates are in the model's shared (survey) coordinates.</summary>
        Shared
    }

    /// <summary>A <c>createView</c> request, already checked and converted to feet.</summary>
    public sealed class CreateViewRequest
    {
        public string Prefix { get; set; } = ViewNaming.DefaultPrefix;
        public string DateCode { get; set; } = "0101";
        public Vec3 EyeFeet { get; set; }
        public Vec3 Forward { get; set; }
        public Vec3 Up { get; set; }
        public double HorizontalFovDeg { get; set; } = 60;
        public CoordinateBasis Basis { get; set; } = CoordinateBasis.Internal;
        public string? ViewTemplate { get; set; }
        public Vec3? SectionMinFeet { get; set; }
        public Vec3? SectionMaxFeet { get; set; }
        /// <summary>Notes found while reading the request, passed back to the browser.</summary>
        public List<string> Warnings { get; } = new List<string>();

        public static CreateViewRequest Parse(IDictionary<string, object?> msg, DateTime localNow)
        {
            var r = new CreateViewRequest();

            var name = JsonRead.Object(msg, "name", required: false);
            r.Prefix = ViewNaming.SanitizePrefix(name == null ? null : JsonRead.String(name, "prefix", required: false));
            var date = name == null ? null : JsonRead.String(name, "date", required: false);
            if (date != null && !ViewNaming.IsValidDateCode(date))
                throw new BridgeException(ErrorCodes.BadRequest, "name.date must be four digits MMDD.");
            r.DateCode = date ?? ViewNaming.DateCode(localNow);

            var cam = JsonRead.Object(msg, "camera", required: true)!;
            var unit = CameraMath.ParseUnit(JsonRead.String(cam, "units", required: false));
            r.EyeFeet = CameraMath.ToFeet(JsonRead.Vector(cam, "eye", required: true)!.Value, unit);

            var forward = JsonRead.Vector(cam, "forward", required: true)!.Value;
            if (forward.Length < 1e-9) throw new BridgeException(ErrorCodes.BadRequest, "camera.forward must not be zero.");
            r.Forward = forward.Normalized();
            var upHint = JsonRead.Vector(cam, "up", required: false);
            r.Up = CameraMath.PerpendicularUp(r.Forward, upHint);
            if (upHint.HasValue && upHint.Value.Length > 1e-9 && upHint.Value.Normalized().Dot(r.Up) < 0.999)
                r.Warnings.Add("camera.up was not perpendicular to camera.forward and was corrected.");

            var fov = JsonRead.Number(cam, "hfovDeg", required: false) ?? 60;
            if (fov <= 1 || fov >= 179) throw new BridgeException(ErrorCodes.BadRequest, "camera.hfovDeg must be between 1 and 179.");
            r.HorizontalFovDeg = fov;

            var basis = JsonRead.String(cam, "basis", required: false) ?? "internal";
            switch (basis.ToLowerInvariant())
            {
                case "internal": r.Basis = CoordinateBasis.Internal; break;
                case "shared": case "survey": r.Basis = CoordinateBasis.Shared; break;
                default: throw new BridgeException(ErrorCodes.BadRequest, "camera.basis must be 'internal' or 'shared'.");
            }

            var options = JsonRead.Object(msg, "options", required: false);
            if (options != null)
            {
                var tpl = JsonRead.String(options, "viewTemplate", required: false);
                r.ViewTemplate = string.IsNullOrWhiteSpace(tpl) ? null : tpl!.Trim();

                var box = JsonRead.Object(options, "sectionBox", required: false);
                if (box != null)
                {
                    var min = CameraMath.ToFeet(JsonRead.Vector(box, "min", required: true)!.Value, unit);
                    var max = CameraMath.ToFeet(JsonRead.Vector(box, "max", required: true)!.Value, unit);
                    if (min.X >= max.X || min.Y >= max.Y || min.Z >= max.Z)
                        throw new BridgeException(ErrorCodes.BadRequest, "options.sectionBox.min must be below max on every axis.");
                    r.SectionMinFeet = min;
                    r.SectionMaxFeet = max;
                }
                else if (JsonRead.Bool(options, "cropToSectionBox") == true)
                {
                    r.Warnings.Add("cropToSectionBox was set without options.sectionBox, so no section box was applied.");
                }
            }
            return r;
        }
    }

    public sealed class CreateViewResult
    {
        public long ViewId { get; set; }
        public string ViewName { get; set; } = "";
        public List<string> Warnings { get; } = new List<string>();
    }

    public sealed class OpenViewResult
    {
        public string ViewName { get; set; } = "";
        /// <summary>False when Windows refused to bring Revit to the front (it then flashes in the taskbar).</summary>
        public bool Foreground { get; set; }
    }

    /// <summary>A snapshot of what Revit is doing, safe to read from any thread.</summary>
    public sealed class BridgeStatus
    {
        public const string Connected = "connected";
        public const string NoDocument = "no-document";
        public const string Busy = "busy";

        public string State { get; set; } = NoDocument;
        public string? Revit { get; set; }
        public string? Document { get; set; }
        public bool ReadOnly { get; set; }

        public Dictionary<string, object?> ToJson() => new Dictionary<string, object?>
        {
            ["state"] = State,
            ["revit"] = Revit,
            ["document"] = Document,
            ["readOnly"] = ReadOnly,
            ["units"] = "ft",
        };
    }

    /// <summary>What the host application (Revit, or a fake) must do. Calls may arrive on any thread.</summary>
    public interface IBridgeExecutor
    {
        BridgeStatus GetStatus();
        Task<CreateViewResult> CreateViewAsync(CreateViewRequest request, CancellationToken ct);
        Task<OpenViewResult> OpenViewAsync(long viewId, CancellationToken ct);
        Task DeleteViewAsync(long viewId, CancellationToken ct);
    }

    /// <summary>Typed reads from parsed JSON that fail with BAD_REQUEST and a clear field name.</summary>
    public static class JsonRead
    {
        public static IDictionary<string, object?>? Object(IDictionary<string, object?> o, string key, bool required)
        {
            if (!o.TryGetValue(key, out var v) || v == null)
            {
                if (required) throw Missing(key);
                return null;
            }
            return v as IDictionary<string, object?> ?? throw Wrong(key, "an object");
        }

        public static string? String(IDictionary<string, object?> o, string key, bool required)
        {
            if (!o.TryGetValue(key, out var v) || v == null)
            {
                if (required) throw Missing(key);
                return null;
            }
            return v as string ?? throw Wrong(key, "a string");
        }

        public static double? Number(IDictionary<string, object?> o, string key, bool required)
        {
            if (!o.TryGetValue(key, out var v) || v == null)
            {
                if (required) throw Missing(key);
                return null;
            }
            if (v is double d && !double.IsNaN(d) && !double.IsInfinity(d)) return d;
            throw Wrong(key, "a number");
        }

        public static bool? Bool(IDictionary<string, object?> o, string key)
        {
            if (!o.TryGetValue(key, out var v) || v == null) return null;
            return v is bool b ? b : throw Wrong(key, "true or false");
        }

        /// <summary>Reads an id sent either as a number or as a numeric string (JavaScript loses precision past 2^53).</summary>
        public static long Id(IDictionary<string, object?> o, string key)
        {
            if (!o.TryGetValue(key, out var v) || v == null) throw Missing(key);
            if (v is double d && d == Math.Floor(d) && Math.Abs(d) < 9007199254740992d) return (long)d;
            if (v is string s && long.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out var l)) return l;
            throw Wrong(key, "a whole number");
        }

        public static Vec3? Vector(IDictionary<string, object?> o, string key, bool required)
        {
            if (!o.TryGetValue(key, out var v) || v == null)
            {
                if (required) throw Missing(key);
                return null;
            }
            if (v is List<object?> list && list.Count == 3 && list.TrueForAll(x => x is double d && !double.IsNaN(d) && !double.IsInfinity(d)))
                return new Vec3((double)list[0]!, (double)list[1]!, (double)list[2]!);
            throw Wrong(key, "an array of three numbers");
        }

        private static BridgeException Missing(string key) => new BridgeException(ErrorCodes.BadRequest, $"'{key}' is required.");
        private static BridgeException Wrong(string key, string what) => new BridgeException(ErrorCodes.BadRequest, $"'{key}' must be {what}.");
    }
}
