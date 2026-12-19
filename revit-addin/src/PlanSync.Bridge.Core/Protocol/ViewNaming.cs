using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace PlanSync.Bridge.Protocol
{
    /// <summary>
    /// View names follow <c>&lt;prefix&gt;-&lt;MMDD&gt;-&lt;nn&gt;</c>, e.g. <c>IM-SAMPLE-1219-02</c>.
    /// The add-in picks the next free number and never overwrites an existing view.
    /// </summary>
    public static class ViewNaming
    {
        public const string DefaultPrefix = "PLANSYNC";
        public const int MaxPrefixLength = 60;

        // Characters Revit does not allow in view names.
        private const string Illegal = "{}[]:\\|;<>?`~";

        public static string SanitizePrefix(string? prefix)
        {
            if (string.IsNullOrWhiteSpace(prefix)) return DefaultPrefix;
            var sb = new StringBuilder();
            foreach (var c in prefix!.Trim())
            {
                var bad = Illegal.IndexOf(c) >= 0 || char.IsWhiteSpace(c) || char.IsControl(c);
                var ch = bad ? '-' : c;
                if (ch == '-' && sb.Length > 0 && sb[sb.Length - 1] == '-') continue;
                sb.Append(ch);
            }
            var s = sb.ToString().Trim('-');
            if (s.Length == 0) return DefaultPrefix;
            return s.Length > MaxPrefixLength ? s.Substring(0, MaxPrefixLength) : s;
        }

        public static string DateCode(DateTime localNow) => localNow.ToString("MMdd", CultureInfo.InvariantCulture);

        public static bool IsValidDateCode(string? s)
        {
            if (s == null || s.Length != 4) return false;
            foreach (var c in s) if (c < '0' || c > '9') return false;
            var month = int.Parse(s.Substring(0, 2), CultureInfo.InvariantCulture);
            var day = int.Parse(s.Substring(2, 2), CultureInfo.InvariantCulture);
            return month >= 1 && month <= 12 && day >= 1 && day <= 31;
        }

        public static string Next(string prefix, string dateCode, IEnumerable<string> existingNames)
        {
            var taken = new HashSet<string>(existingNames, StringComparer.OrdinalIgnoreCase);
            for (var n = 1; n <= 999; n++)
            {
                var name = string.Format(CultureInfo.InvariantCulture, "{0}-{1}-{2:00}", prefix, dateCode, n);
                if (!taken.Contains(name)) return name;
            }
            throw new BridgeException(ErrorCodes.BadRequest, $"No free view name left for {prefix}-{dateCode}.");
        }
    }
}
