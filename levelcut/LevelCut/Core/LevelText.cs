using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text.RegularExpressions;

namespace LevelCut.Core
{
    public enum LevelTextKind
    {
        Bare = 0,        // just a number: a level only if something else says so
        Decimal = 1,     // a number with decimals, or a sign
        Generic = 2,     // "EL. 12.5", "+12.50 mPD"
        Structural = 3,  // SSL, TOC, T.O.S.
        Finished = 4,    // FFL, SFL
        Bottom = 5,      // invert, bottom of excavation, soffit
    }

    public struct LevelText
    {
        public double Value;      // metres
        public LevelTextKind Kind;
        public string Match;
        public bool Marked => Kind >= LevelTextKind.Generic;
    }

    /// <summary>Finds a level in a piece of drawing text, or in a layer name.</summary>
    public static class LevelTextParser
    {
        private const string Num = @"(?<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)";
        private const string Sign = @"(?<s>\+/-|±|[+\-\u2212\u2013]|\(-\)|\(\+\))?";
        private const RegexOptions O = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled;

        private static readonly Regex Finished = new Regex(@"(?<![A-Z])(?:F\.?\s?F\.?\s?L|S\.?\s?F\.?\s?L|F\.?\s?S\.?\s?L|F\.?\s?G\.?\s?L|FIN(?:ISHED)?\.?\s*(?:FLOOR|GROUND)?\s*L(?:EVEL|VL)|完成面|裝修完成面)\.?\s*(?:LEVEL|LVL|標高|水平)?\s*[:=@]?\s*" + Sign + @"\s*" + Num, O);
        private static readonly Regex Structural = new Regex(@"(?<![A-Z])(?:S\.?\s?S\.?\s?L|T\.?\s?O\.?\s?[CSWP]|S\.?\s?L|T\.?\s?/\s?[CSW]|TOP\s+OF\s+[A-Z ]{3,20}|結構面)\.?\s*(?:LEVEL|LVL|標高|水平)?\s*[:=@]?\s*" + Sign + @"\s*" + Num, O);
        private static readonly Regex Bottom = new Regex(@"(?<![A-Z])(?:I\.?\s?L|INV(?:ERT)?|B\.?\s?O\.?\s?[EFPW]|BOTTOM(?:\s+OF\s+[A-Z ]{3,20})?|BOT|SOFFIT|FORMATION|F\.?\s?E\.?\s?L|坑底|底部)\.?\s*(?:LEVEL|LVL|EL|標高|水平)?\s*[:=@]?\s*" + Sign + @"\s*" + Num, O);
        private static readonly Regex Marker = new Regex(@"(?<![A-Z])(?:E\.?\s?L|ELEV(?:ATION)?|LEVEL|LVL|LEV|R\.?\s?L|G\.?\s?L|E\.?\s?G\.?\s?L|C\.?\s?L|W\.?\s?L|TOP|標高|標髙|高程|水平|地面|平台)\.?\s*[:=@]?\s*" + Sign + @"\s*" + Num, O);
        private static readonly Regex Datum = new Regex(Sign + @"\s*" + Num + @"\s*(?:m\s*)?(?:\(?\s*m?\.?P\.?D\.?\s*\)?|m\s*P\.?D|A\.?O\.?D|A\.?H\.?D|A\.?S\.?L|主水平基準)(?![A-Z])", O);
        private static readonly Regex Whole = new Regex(@"^\s*[\(\[]?\s*" + Sign + @"\s*" + Num + @"\s*m?\s*[\)\]]?\s*$", O);

        public static bool TryParse(string text, double unit, out LevelText level)
        {
            level = default;
            if (string.IsNullOrWhiteSpace(text) || text.Length > 400) return false;
            var one = text.Replace('\n', ' ').Replace('＋', '+').Replace('－', '-').Replace('：', ':').Replace('．', '.');
            // "LEVEL 3" is a floor number and "RL 1:10" a ratio: a marker needs a sign or decimals too.
            if (Try(Finished, one, LevelTextKind.Finished, unit, false, out level)) return true;
            if (Try(Structural, one, LevelTextKind.Structural, unit, false, out level)) return true;
            if (Try(Bottom, one, LevelTextKind.Bottom, unit, false, out level)) return true;
            if (Try(Datum, one, LevelTextKind.Generic, unit, true, out level)) return true;
            if (Try(Marker, one, LevelTextKind.Generic, unit, false, out level)) return true;
            var w = Whole.Match(one);
            if (w.Success && Value(w, unit, out var v))
            {
                var n = w.Groups["n"].Value;
                var signed = w.Groups["s"].Value.Length > 0;
                level = new LevelText { Value = v, Match = w.Value.Trim(), Kind = signed || n.IndexOf('.') >= 0 ? LevelTextKind.Decimal : LevelTextKind.Bare };
                return true;
            }
            return false;
        }

        private static bool Try(Regex r, string s, LevelTextKind kind, double unit, bool plainOk, out LevelText level)
        {
            level = default;
            foreach (Match m in r.Matches(s))
            {
                var n = m.Groups["n"].Value;
                var after = m.Index + m.Length;
                if (!plainOk && m.Groups["s"].Value.Length == 0 && n.IndexOf('.') < 0) continue;
                if (after < s.Length && (s[after] == ':' || s[after] == '/' || s[after] == '%') && !plainOk) continue;
                if (!Value(m, unit, out var v)) continue;
                level = new LevelText { Value = v, Kind = kind, Match = m.Value.Trim() };
                return true;
            }
            return false;
        }

        private static bool Value(Match m, double unit, out double v)
        {
            var n = m.Groups["n"].Value;
            if (!double.TryParse(n.Replace(",", ""), NumberStyles.Float, CultureInfo.InvariantCulture, out v)) return false;
            // "+3500" on a millimetre drawing is 3.5 m.
            if (n.IndexOf('.') < 0 && v >= 1000 && unit < 0.0011) v /= 1000;
            var s = m.Groups["s"].Value;
            if (s == "-" || s == "\u2212" || s == "\u2013" || s == "(-)") v = -v;
            return Math.Abs(v) < 9000;
        }

        // ------------------------------------------------------------ layer names

        private static readonly Regex LayerDatum = new Regex(@"(?<sep>^|[^\d.])(?<s>[+\-])?(?<n>\d+(?:[.p]\d+)?)\s*_?\s*m?PD(?![A-Z])", O);
        private static readonly Regex LayerSigned = new Regex(@"(?<sep>^|[^\d.])(?<s>\+)\s*(?<n>\d+(?:\.\d+)?)(?!\d)", O);
        private static readonly Regex LayerDecimal = new Regex(@"(?<![A-Z])(?:LEVEL|LVL|LEV|EL|RL|FFL|SFL|SSL|SLAB|PLATFORM|CONTOUR|CONT|FLOOR|平台|標高|等高線)[ _@=]*(?<s>-)?[ _@=]*(?<n>\d+\.\d+)(?!\d)", O);
        private static readonly Regex LayerNegative = new Regex(@"[ _@=(](?<s>-)(?<n>\d+\.\d+)(?!\d)", O);

        public static bool TryLayerName(string name, out double level, out int confidence)
        {
            level = 0; confidence = 0;
            foreach (var r in new[] { LayerDatum, LayerSigned, LayerNegative, LayerDecimal })
            {
                var m = r.Match(name);
                if (!m.Success) continue;
                if (!double.TryParse(m.Groups["n"].Value.Replace('p', '.').Replace('P', '.'), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) || v >= 9000) continue;
                var minus = m.Groups["s"].Value == "-";
                // In "SLAB-5.20" the dash joins two words; in "SLAB_-5.20" it is a minus sign.
                var joined = minus && (r == LayerDecimal ? char.IsLetter(name[m.Groups["s"].Index - 1]) : m.Groups["sep"].Success && m.Groups["sep"].Length > 0 && char.IsLetter(m.Groups["sep"].Value[0]));
                level = minus && !joined ? -v : v;
                confidence = joined ? 1 : 2;
                return true;
            }
            return false;
        }

        private static readonly Regex GroundWords = new Regex(@"CONTOUR|(?<![A-Z])CONT(?![A-Z])|TOPO|TERRAIN|SPOT|GROUND|(?<![A-Z])(?:EGL|GL|DTM|TIN|SURVEY|SLOPE|ISOHYPSE)(?![A-Z])|等高|地形|地面|高程|點高|斜坡", O);
        private static readonly Regex SkipAreaWords = new Regex(@"BOUNDARY|(?<![A-Z])BDY|(?<![A-Z])(?:SITE|LOT|GRID|FRAME|BORDER|TITLE|SHEET|LEGEND|VIEWPORT|VPORT|DEFPOINTS|DIM|DIMS|TEXT|ANNO)(?![A-Z])|界線|圖框|軸線", O);
        private static readonly Regex MarkWords = new Regex(@"WALL|BEAM|COLUMN|(?<![A-Z])(?:COL|DOOR|WINDOW|PIPE|DRAIN|FENCE|TREE|GRID|DIM|DIMS|TEXT|ANNO|TITLE|BORDER|FRAME|HATCH|PILE)(?![A-Z])|牆|梁|柱|門|窗|管", O);
        private static readonly Regex SpotWords = new Regex(@"SPOT|點高|高程點", O);
        public static bool IsSpotName(string n) => SpotWords.IsMatch(n);
        private static readonly Regex LevelWords = new Regex(@"SPOT|(?<![A-Z])(?:LEVELS?|LVLS?|ELEV|ELEVATION|EL|RL|FFL|SFL|SSL|MPD|PD|Z|HEIGHT)(?![A-Z])|標高|水平|高程|點高", O);
        /// <summary>A layer, block or attribute whose name says its numbers are levels.</summary>
        public static bool IsLevelName(string? n) => n != null && LevelWords.IsMatch(n);
        public static bool IsGroundName(string n) => GroundWords.IsMatch(n);
        public static bool IsSkipAreaName(string n) => SkipAreaWords.IsMatch(n);
        public static bool IsMarkName(string n) => MarkWords.IsMatch(n);
    }
}
