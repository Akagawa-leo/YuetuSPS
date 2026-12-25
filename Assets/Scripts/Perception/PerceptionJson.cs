using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

/// <summary>
/// Minimal dependency-free JSON reader/writer for the perception service payloads.
/// Objects become Dictionary&lt;string, object&gt;, arrays List&lt;object&gt;, numbers double.
/// </summary>
public static class PerceptionJson
{
    public static object Deserialize(string json)
    {
        if (json == null) return null;
        int index = 0;
        object value = ParseValue(json, ref index);
        SkipWhitespace(json, ref index);
        if (index != json.Length)
            throw new FormatException("Unexpected trailing JSON content at " + index.ToString(CultureInfo.InvariantCulture));
        return value;
    }

    private static object ParseValue(string s, ref int i)
    {
        SkipWhitespace(s, ref i);
        if (i >= s.Length) throw new FormatException("Unexpected end of JSON");
        char c = s[i];
        if (c == '{') return ParseObject(s, ref i);
        if (c == '[') return ParseArray(s, ref i);
        if (c == '"') return ParseString(s, ref i);
        if (c == 't') { Expect(s, ref i, "true"); return true; }
        if (c == 'f') { Expect(s, ref i, "false"); return false; }
        if (c == 'n') { Expect(s, ref i, "null"); return null; }
        return ParseNumber(s, ref i);
    }

    private static Dictionary<string, object> ParseObject(string s, ref int i)
    {
        var result = new Dictionary<string, object>();
        i++; // {
        while (true)
        {
            SkipWhitespace(s, ref i);
            if (i >= s.Length) throw new FormatException("Unterminated JSON object");
            if (s[i] == '}') { i++; return result; }
            if (s[i] != '"') throw new FormatException("Expected JSON object key");
            string key = ParseString(s, ref i);
            SkipWhitespace(s, ref i);
            if (i >= s.Length || s[i] != ':') throw new FormatException("Expected ':' in JSON object");
            i++;
            result[key] = ParseValue(s, ref i);
            SkipWhitespace(s, ref i);
            if (i >= s.Length) throw new FormatException("Unterminated JSON object");
            if (s[i] == ',') { i++; continue; }
            if (s[i] == '}') { i++; return result; }
            throw new FormatException("Expected ',' or '}' in JSON object");
        }
    }

    private static List<object> ParseArray(string s, ref int i)
    {
        var result = new List<object>();
        i++; // [
        while (true)
        {
            SkipWhitespace(s, ref i);
            if (i >= s.Length) throw new FormatException("Unterminated JSON array");
            if (s[i] == ']') { i++; return result; }
            result.Add(ParseValue(s, ref i));
            SkipWhitespace(s, ref i);
            if (i >= s.Length) throw new FormatException("Unterminated JSON array");
            if (s[i] == ',') { i++; continue; }
            if (s[i] == ']') { i++; return result; }
            throw new FormatException("Expected ',' or ']' in JSON array");
        }
    }

    private static string ParseString(string s, ref int i)
    {
        var sb = new StringBuilder();
        i++; // opening quote
        while (true)
        {
            if (i >= s.Length) throw new FormatException("Unterminated JSON string");
            char c = s[i++];
            if (c == '"') return sb.ToString();
            if (c != '\\') { sb.Append(c); continue; }
            if (i >= s.Length) throw new FormatException("Unterminated JSON escape");
            char esc = s[i++];
            switch (esc)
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
                    if (i + 4 > s.Length) throw new FormatException("Invalid unicode escape");
                    int code;
                    if (!int.TryParse(s.Substring(i, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out code))
                        throw new FormatException("Invalid unicode escape");
                    sb.Append((char)code);
                    i += 4;
                    break;
                default:
                    throw new FormatException("Invalid JSON escape");
            }
        }
    }

    private static object ParseNumber(string s, ref int i)
    {
        int start = i;
        if (i < s.Length && s[i] == '-') i++;
        while (i < s.Length && char.IsDigit(s[i])) i++;
        if (i < s.Length && s[i] == '.')
        {
            i++;
            while (i < s.Length && char.IsDigit(s[i])) i++;
        }
        if (i < s.Length && (s[i] == 'e' || s[i] == 'E'))
        {
            i++;
            if (i < s.Length && (s[i] == '+' || s[i] == '-')) i++;
            while (i < s.Length && char.IsDigit(s[i])) i++;
        }
        if (i == start) throw new FormatException("Invalid JSON number");
        double value;
        if (!double.TryParse(s.Substring(start, i - start), NumberStyles.Float, CultureInfo.InvariantCulture, out value))
            throw new FormatException("Invalid JSON number");
        return value;
    }

    private static void Expect(string s, ref int i, string token)
    {
        if (i + token.Length > s.Length || string.CompareOrdinal(s, i, token, 0, token.Length) != 0)
            throw new FormatException("Invalid JSON token");
        i += token.Length;
    }

    private static void SkipWhitespace(string s, ref int i)
    {
        while (i < s.Length && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) i++;
    }

    public static string Serialize(object value)
    {
        var sb = new StringBuilder();
        WriteValue(sb, value);
        return sb.ToString();
    }

    private static void WriteValue(StringBuilder sb, object value)
    {
        if (value == null) { sb.Append("null"); return; }
        if (value is string) { WriteString(sb, (string)value); return; }
        if (value is bool) { sb.Append((bool)value ? "true" : "false"); return; }
        if (value is double || value is float || value is int || value is long)
        {
            double d = Convert.ToDouble(value, CultureInfo.InvariantCulture);
            if (double.IsNaN(d) || double.IsInfinity(d)) sb.Append("null");
            else sb.Append(d.ToString("R", CultureInfo.InvariantCulture));
            return;
        }
        var dict = value as IDictionary<string, object>;
        if (dict != null)
        {
            sb.Append('{');
            bool first = true;
            foreach (var kv in dict)
            {
                if (!first) sb.Append(',');
                first = false;
                WriteString(sb, kv.Key);
                sb.Append(':');
                WriteValue(sb, kv.Value);
            }
            sb.Append('}');
            return;
        }
        var list = value as IList;
        if (list != null)
        {
            sb.Append('[');
            for (int i = 0; i < list.Count; i++)
            {
                if (i > 0) sb.Append(',');
                WriteValue(sb, list[i]);
            }
            sb.Append(']');
            return;
        }
        WriteString(sb, Convert.ToString(value, CultureInfo.InvariantCulture));
    }

    private static void WriteString(StringBuilder sb, string text)
    {
        sb.Append('"');
        foreach (char c in text)
        {
            switch (c)
            {
                case '"': sb.Append("\\\""); break;
                case '\\': sb.Append("\\\\"); break;
                case '\b': sb.Append("\\b"); break;
                case '\f': sb.Append("\\f"); break;
                case '\n': sb.Append("\\n"); break;
                case '\r': sb.Append("\\r"); break;
                case '\t': sb.Append("\\t"); break;
                default:
                    if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                    else sb.Append(c);
                    break;
            }
        }
        sb.Append('"');
    }

    public static Dictionary<string, object> AsObject(object value)
    {
        return value as Dictionary<string, object>;
    }

    public static List<object> AsList(object value)
    {
        return value as List<object>;
    }

    public static object GetField(Dictionary<string, object> obj, string key)
    {
        if (obj == null) return null;
        object value;
        return obj.TryGetValue(key, out value) ? value : null;
    }

    public static Dictionary<string, object> GetObject(Dictionary<string, object> obj, string key)
    {
        return AsObject(GetField(obj, key));
    }

    public static List<object> GetList(Dictionary<string, object> obj, string key)
    {
        return AsList(GetField(obj, key));
    }

    public static string GetString(Dictionary<string, object> obj, string key)
    {
        object value = GetField(obj, key);
        return value as string;
    }

    public static string FormatScalar(object value)
    {
        if (value == null) return "null";
        if (value is string) return (string)value;
        if (value is bool) return (bool)value ? "true" : "false";
        if (value is double)
        {
            double d = (double)value;
            if (double.IsNaN(d) || double.IsInfinity(d)) return "null";
            return d.ToString("0.######", CultureInfo.InvariantCulture);
        }
        if (value is float)
        {
            float f = (float)value;
            if (float.IsNaN(f) || float.IsInfinity(f)) return "null";
            return f.ToString("0.######", CultureInfo.InvariantCulture);
        }
        return Convert.ToString(value, CultureInfo.InvariantCulture);
    }
}
