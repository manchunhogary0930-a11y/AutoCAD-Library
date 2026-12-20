using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace PlanSync.Bridge.Server
{
    /// <summary>The HTTP request that opens a WebSocket.</summary>
    public sealed class HttpRequestHead
    {
        public string Method { get; set; } = "";
        public string Path { get; set; } = "";
        public Dictionary<string, string> Headers { get; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        public string? Header(string name) => Headers.TryGetValue(name, out var v) ? v : null;
    }

    public static class Handshake
    {
        private const string Magic = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
        public const int MaxHeadBytes = 16 * 1024;

        /// <summary>Reads up to the blank line that ends the HTTP headers. Returns null on a malformed or oversized request.</summary>
        public static async Task<HttpRequestHead?> ReadAsync(Stream stream, CancellationToken ct)
        {
            var buf = new byte[MaxHeadBytes];
            var len = 0;
            while (true)
            {
                if (len == buf.Length) return null;
                // One byte at a time so nothing after the headers is consumed.
                var n = await stream.ReadAsync(buf, len, 1, ct).ConfigureAwait(false);
                if (n == 0) return null;
                len += n;
                if (len >= 4 && buf[len - 4] == '\r' && buf[len - 3] == '\n' && buf[len - 2] == '\r' && buf[len - 1] == '\n') break;
            }

            var text = Encoding.ASCII.GetString(buf, 0, len);
            var lines = text.Split(new[] { "\r\n" }, StringSplitOptions.None);
            var first = lines[0].Split(' ');
            if (first.Length != 3 || !first[2].StartsWith("HTTP/1.", StringComparison.Ordinal)) return null;

            var head = new HttpRequestHead { Method = first[0], Path = first[1] };
            for (var i = 1; i < lines.Length; i++)
            {
                var line = lines[i];
                if (line.Length == 0) continue;
                var colon = line.IndexOf(':');
                if (colon <= 0) return null;
                var name = line.Substring(0, colon).Trim();
                var value = line.Substring(colon + 1).Trim();
                head.Headers[name] = head.Headers.TryGetValue(name, out var prev) ? prev + ", " + value : value;
            }
            return head;
        }

        public static string AcceptKey(string clientKey)
        {
            using (var sha1 = SHA1.Create())
                return Convert.ToBase64String(sha1.ComputeHash(Encoding.ASCII.GetBytes(clientKey.Trim() + Magic)));
        }

        public static bool HasToken(string? headerValue, string token)
        {
            if (headerValue == null) return false;
            foreach (var part in headerValue.Split(','))
                if (part.Trim().Equals(token, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        public static async Task WriteResponseAsync(Stream stream, int status, string reason, IDictionary<string, string>? headers, string? body, CancellationToken ct)
        {
            var sb = new StringBuilder();
            sb.Append("HTTP/1.1 ").Append(status).Append(' ').Append(reason).Append("\r\n");
            if (headers != null)
                foreach (var kv in headers) sb.Append(kv.Key).Append(": ").Append(kv.Value).Append("\r\n");
            var bodyBytes = body == null ? new byte[0] : Encoding.UTF8.GetBytes(body);
            if (status != 101)
            {
                sb.Append("Content-Type: text/plain; charset=utf-8\r\n");
                sb.Append("Content-Length: ").Append(bodyBytes.Length).Append("\r\n");
                sb.Append("Connection: close\r\n");
            }
            sb.Append("\r\n");
            var headBytes = Encoding.ASCII.GetBytes(sb.ToString());
            await stream.WriteAsync(headBytes, 0, headBytes.Length, ct).ConfigureAwait(false);
            if (bodyBytes.Length > 0) await stream.WriteAsync(bodyBytes, 0, bodyBytes.Length, ct).ConfigureAwait(false);
            await stream.FlushAsync(ct).ConfigureAwait(false);
        }
    }
}
