using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;

namespace PlanSync.Host
{
    /// <summary>
    /// Serves the PlanSync web app on 127.0.0.1 only. One page, read-only, one request per connection.
    /// </summary>
    public sealed class WebHost : IDisposable
    {
        public const string HealthPath = "/plansync-portable";
        public const string HealthText = "PlanSync Portable";

        private readonly byte[] _page;
        private readonly IReadOnlyDictionary<string, byte[]> _files;
        private readonly CancellationTokenSource _cts = new CancellationTokenSource();
        private TcpListener? _listener;

        /// <param name="html">The app page.</param>
        /// <param name="files">Read-only files served under their path, such as "/vendor/pdfjs/build/pdf.min.mjs".</param>
        public WebHost(string html, IReadOnlyDictionary<string, byte[]>? files = null)
        {
            _page = Encoding.UTF8.GetBytes(html);
            _files = files ?? new Dictionary<string, byte[]>();
        }

        public int Port { get; private set; }
        public string Url => $"http://127.0.0.1:{Port}/";
        public Action<string>? Log { get; set; }

        /// <summary>Starts on the given port; throws SocketException if it is taken.</summary>
        public void Start(int port)
        {
            var listener = new TcpListener(IPAddress.Loopback, port);
            listener.Start();
            _listener = listener;
            Port = ((IPEndPoint)listener.LocalEndpoint).Port;
            _ = Task.Run(() => AcceptLoopAsync(listener, _cts.Token));
        }

        private async Task AcceptLoopAsync(TcpListener listener, CancellationToken ct)
        {
            while (!ct.IsCancellationRequested)
            {
                TcpClient client;
                try { client = await listener.AcceptTcpClientAsync().ConfigureAwait(false); }
                catch (ObjectDisposedException) { return; }
                catch (SocketException) { if (ct.IsCancellationRequested) return; continue; }
                _ = Task.Run(() => ServeAsync(client, ct));
            }
        }

        private async Task ServeAsync(TcpClient client, CancellationToken stop)
        {
            using (client)
            using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(stop))
            {
                timeout.CancelAfter(TimeSpan.FromSeconds(10));
                var ct = timeout.Token;
                try
                {
                    var stream = client.GetStream();
                    var head = await Handshake.ReadAsync(stream, ct).ConfigureAwait(false);
                    if (head == null) { await TextAsync(stream, 400, "Bad Request", "Bad request", ct).ConfigureAwait(false); return; }

                    // Only answer requests addressed to this computer: blocks DNS-rebinding pages.
                    if (!OriginPolicy.IsLoopbackHostHeader(head.Header("Host")))
                    { await TextAsync(stream, 403, "Forbidden", "Forbidden", ct).ConfigureAwait(false); return; }

                    var isHead = head.Method == "HEAD";
                    if (head.Method != "GET" && !isHead)
                    { await TextAsync(stream, 405, "Method Not Allowed", "Method not allowed", ct, "Allow: GET, HEAD\r\n").ConfigureAwait(false); return; }

                    var path = head.Path;
                    var q = path.IndexOfAny(new[] { '?', '#' });
                    if (q >= 0) path = path.Substring(0, q);

                    switch (path)
                    {
                        case "/":
                        case "/index.html":
                            await WriteAsync(stream, 200, "OK", "text/html; charset=utf-8", _page, isHead, ct).ConfigureAwait(false);
                            break;
                        case HealthPath:
                            await TextAsync(stream, 200, "OK", HealthText, ct).ConfigureAwait(false);
                            break;
                        case "/favicon.ico":
                            await WriteAsync(stream, 204, "No Content", null, Array.Empty<byte>(), true, ct).ConfigureAwait(false);
                            break;
                        default:
                            if (_files.TryGetValue(path, out var file))
                                await WriteAsync(stream, 200, "OK", ContentType(path), file, isHead, ct, "Cache-Control-Vendor: 1\r\n").ConfigureAwait(false);
                            else
                                await TextAsync(stream, 404, "Not Found", "Not found", ct).ConfigureAwait(false);
                            break;
                    }
                }
                catch (Exception e) when (e is IOException || e is SocketException || e is OperationCanceledException || e is ObjectDisposedException)
                {
                    // Browser went away or was too slow; nothing to do.
                }
            }
        }

        private static string ContentType(string path)
        {
            var ext = Path.GetExtension(path).ToLowerInvariant();
            switch (ext)
            {
                case ".mjs": case ".js": return "text/javascript; charset=utf-8";
                case ".wasm": return "application/wasm";
                case ".json": return "application/json";
                case ".txt": return "text/plain; charset=utf-8";
                case ".icc": case ".bcmap": case ".pfb": case ".ttf": default: return "application/octet-stream";
            }
        }

        private static Task TextAsync(Stream s, int status, string reason, string text, CancellationToken ct, string extraHeaders = "") =>
            WriteAsync(s, status, reason, "text/plain; charset=utf-8", Encoding.UTF8.GetBytes(text), false, ct, extraHeaders);

        private static async Task WriteAsync(Stream s, int status, string reason, string? type, byte[] body, bool headOnly, CancellationToken ct, string extraHeaders = "")
        {
            var sb = new StringBuilder();
            sb.Append("HTTP/1.1 ").Append(status).Append(' ').Append(reason).Append("\r\n");
            if (type != null) sb.Append("Content-Type: ").Append(type).Append("\r\n");
            sb.Append("Content-Length: ").Append(status == 204 ? 0 : body.Length).Append("\r\n");
            var vendor = extraHeaders.StartsWith("Cache-Control-Vendor", StringComparison.Ordinal);
            if (vendor) extraHeaders = "";
            sb.Append(vendor ? "Cache-Control: max-age=86400\r\n" : "Cache-Control: no-store\r\n");
            sb.Append("X-Content-Type-Options: nosniff\r\n");
            sb.Append("X-Frame-Options: DENY\r\n");
            sb.Append("Referrer-Policy: no-referrer\r\n");
            sb.Append("Connection: close\r\n");
            sb.Append(extraHeaders);
            sb.Append("\r\n");
            var headBytes = Encoding.ASCII.GetBytes(sb.ToString());
            await s.WriteAsync(headBytes, 0, headBytes.Length, ct).ConfigureAwait(false);
            if (!headOnly && body.Length > 0) await s.WriteAsync(body, 0, body.Length, ct).ConfigureAwait(false);
            await s.FlushAsync(ct).ConfigureAwait(false);
        }

        /// <summary>True when a PlanSync Portable page server already answers on this port.</summary>
        public static bool IsRunningOn(int port)
        {
            try
            {
                using var client = new TcpClient();
                if (!client.ConnectAsync(IPAddress.Loopback, port).Wait(800)) return false;
                var stream = client.GetStream();
                stream.ReadTimeout = 1500;
                var req = Encoding.ASCII.GetBytes($"GET {HealthPath} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
                stream.Write(req, 0, req.Length);
                var buf = new byte[1024];
                var sb = new StringBuilder();
                int n;
                while ((n = stream.Read(buf, 0, buf.Length)) > 0 && sb.Length < 4096) sb.Append(Encoding.ASCII.GetString(buf, 0, n));
                var text = sb.ToString();
                return text.StartsWith("HTTP/1.1 200", StringComparison.Ordinal) && text.EndsWith(HealthText, StringComparison.Ordinal);
            }
            catch (Exception) { return false; }
        }

        public void Dispose()
        {
            _cts.Cancel();
            try { _listener?.Stop(); } catch (SocketException) { }
        }
    }
}
