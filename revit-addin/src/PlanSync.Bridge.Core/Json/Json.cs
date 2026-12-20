using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace PlanSync.Bridge.Json
{
    /// <summary>
    /// A small JSON reader and writer. Objects become <see cref="Dictionary{TKey,TValue}"/> of string to object,
    /// arrays become <see cref="List{T}"/> of object, numbers become <see cref="double"/>.
    /// It exists so the add-in has no package dependencies that could clash with Revit's own.
    /// </summary>
    public static class Json
    {
        public const int MaxDepth = 64;

        public static object? Parse(string text)
        {
            if (text == null) throw new ArgumentNullException(nameof(text));
            var p = new Parser(text);
            p.SkipWhitespace();
            var value = p.ReadValue(0);
            p.SkipWhitespace();
            if (!p.AtEnd) throw new JsonException("Unexpected text after the JSON value", p.Position);
            return value;
        }

        public static Dictionary<string, object?> ParseObject(string text)
        {
            if (Parse(text) is Dictionary<string, object?> obj) return obj;
            throw new JsonException("Expected a JSON object", 0);
        }

        public static string Write(object? value)
        {
            var sb = new StringBuilder();
            WriteValue(sb, value, 0);
            return sb.ToString();
        }

        private static void WriteValue(StringBuilder sb, object? value, int depth)
        {
            if (depth > MaxDepth) throw new JsonException("Value is nested too deeply", 0);
            switch (value)
            {
                case null: sb.Append("null"); return;
                case string s: WriteString(sb, s); return;
                case bool b: sb.Append(b ? "true" : "false"); return;
                case double d: WriteDouble(sb, d); return;
                case float f: WriteDouble(sb, f); return;
                case int or long or short or byte or uint or ulong or ushort or sbyte:
                    sb.Append(Convert.ToString(value, CultureInfo.InvariantCulture)); return;
                case decimal m: sb.Append(m.ToString(CultureInfo.InvariantCulture)); return;
                case IDictionary<string, object?> dict:
                    sb.Append('{');
                    var first = true;
                    foreach (var kv in dict)
                    {
                        if (!first) sb.Append(',');
                        first = false;
                        WriteString(sb, kv.Key);
                        sb.Append(':');
                        WriteValue(sb, kv.Value, depth + 1);
                    }
                    sb.Append('}');
                    return;
                case IEnumerable list:
                    sb.Append('[');
                    var firstItem = true;
                    foreach (var item in list)
                    {
                        if (!firstItem) sb.Append(',');
                        firstItem = false;
                        WriteValue(sb, item, depth + 1);
                    }
                    sb.Append(']');
                    return;
                default:
                    WriteString(sb, Convert.ToString(value, CultureInfo.InvariantCulture) ?? "");
                    return;
            }
        }

        private static void WriteDouble(StringBuilder sb, double d)
        {
            if (double.IsNaN(d) || double.IsInfinity(d)) { sb.Append("null"); return; }
            sb.Append(d.ToString("R", CultureInfo.InvariantCulture));
        }

        private static void WriteString(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (var c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    default:
                        if (c < 0x20 || c == '\u2028' || c == '\u2029')
                            sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }

        private sealed class Parser
        {
            private readonly string _s;
            private int _i;
            public Parser(string s) { _s = s; }
            public int Position => _i;
            public bool AtEnd => _i >= _s.Length;

            public void SkipWhitespace()
            {
                while (_i < _s.Length)
                {
                    var c = _s[_i];
                    if (c == ' ' || c == '\t' || c == '\n' || c == '\r') _i++;
                    else break;
                }
            }

            public object? ReadValue(int depth)
            {
                if (depth > MaxDepth) throw new JsonException("JSON is nested too deeply", _i);
                if (AtEnd) throw new JsonException("Unexpected end of JSON", _i);
                var c = _s[_i];
                switch (c)
                {
                    case '{': return ReadObject(depth);
                    case '[': return ReadArray(depth);
                    case '"': return ReadString();
                    case 't': Expect("true"); return true;
                    case 'f': Expect("false"); return false;
                    case 'n': Expect("null"); return null;
                    default:
                        if (c == '-' || (c >= '0' && c <= '9')) return ReadNumber();
                        throw new JsonException($"Unexpected character '{c}'", _i);
                }
            }

            private void Expect(string word)
            {
                if (string.CompareOrdinal(_s, _i, word, 0, word.Length) != 0)
                    throw new JsonException($"Expected '{word}'", _i);
                _i += word.Length;
            }

            private Dictionary<string, object?> ReadObject(int depth)
            {
                var obj = new Dictionary<string, object?>(StringComparer.Ordinal);
                _i++; // {
                SkipWhitespace();
                if (!AtEnd && _s[_i] == '}') { _i++; return obj; }
                while (true)
                {
                    SkipWhitespace();
                    if (AtEnd || _s[_i] != '"') throw new JsonException("Expected a property name", _i);
                    var key = ReadString();
                    SkipWhitespace();
                    if (AtEnd || _s[_i] != ':') throw new JsonException("Expected ':'", _i);
                    _i++;
                    SkipWhitespace();
                    obj[key] = ReadValue(depth + 1);
                    SkipWhitespace();
                    if (AtEnd) throw new JsonException("Unexpected end of JSON in object", _i);
                    if (_s[_i] == ',') { _i++; continue; }
                    if (_s[_i] == '}') { _i++; return obj; }
                    throw new JsonException("Expected ',' or '}'", _i);
                }
            }

            private List<object?> ReadArray(int depth)
            {
                var list = new List<object?>();
                _i++; // [
                SkipWhitespace();
                if (!AtEnd && _s[_i] == ']') { _i++; return list; }
                while (true)
                {
                    SkipWhitespace();
                    list.Add(ReadValue(depth + 1));
                    SkipWhitespace();
                    if (AtEnd) throw new JsonException("Unexpected end of JSON in array", _i);
                    if (_s[_i] == ',') { _i++; continue; }
                    if (_s[_i] == ']') { _i++; return list; }
                    throw new JsonException("Expected ',' or ']'", _i);
                }
            }

            private string ReadString()
            {
                _i++; // opening quote
                var sb = new StringBuilder();
                while (true)
                {
                    if (AtEnd) throw new JsonException("Unterminated string", _i);
                    var c = _s[_i++];
                    if (c == '"') return sb.ToString();
                    if (c < 0x20) throw new JsonException("Control character in string", _i - 1);
                    if (c != '\\') { sb.Append(c); continue; }
                    if (AtEnd) throw new JsonException("Unterminated escape", _i);
                    var e = _s[_i++];
                    switch (e)
                    {
                        case '"': sb.Append('"'); break;
                        case '\\': sb.Append('\\'); break;
                        case '/': sb.Append('/'); break;
                        case 'b': sb.Append('\b'); break;
                        case 'f': sb.Append('\f'); break;
                        case 'n': sb.Append('\n'); break;
                        case 'r': sb.Append('\r'); break;
                        case 't': sb.Append('\t'); break;
                        case 'u':
                            if (_i + 4 > _s.Length) throw new JsonException("Bad \\u escape", _i);
                            if (!int.TryParse(_s.Substring(_i, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out var code))
                                throw new JsonException("Bad \\u escape", _i);
                            sb.Append((char)code);
                            _i += 4;
                            break;
                        default: throw new JsonException($"Unknown escape '\\{e}'", _i - 1);
                    }
                }
            }

            private double ReadNumber()
            {
                var start = _i;
                if (_s[_i] == '-') _i++;
                if (AtEnd || !char.IsDigit(_s[_i])) throw new JsonException("Bad number", start);
                if (_s[_i] == '0') _i++;
                else while (!AtEnd && char.IsDigit(_s[_i])) _i++;
                if (!AtEnd && _s[_i] == '.')
                {
                    _i++;
                    if (AtEnd || !char.IsDigit(_s[_i])) throw new JsonException("Bad number", start);
                    while (!AtEnd && char.IsDigit(_s[_i])) _i++;
                }
                if (!AtEnd && (_s[_i] == 'e' || _s[_i] == 'E'))
                {
                    _i++;
                    if (!AtEnd && (_s[_i] == '+' || _s[_i] == '-')) _i++;
                    if (AtEnd || !char.IsDigit(_s[_i])) throw new JsonException("Bad number", start);
                    while (!AtEnd && char.IsDigit(_s[_i])) _i++;
                }
                return double.Parse(_s.Substring(start, _i - start), NumberStyles.Float, CultureInfo.InvariantCulture);
            }
        }
    }

    public sealed class JsonException : Exception
    {
        public int Position { get; }
        public JsonException(string message, int position) : base($"{message} (at {position})") { Position = position; }
    }
}
