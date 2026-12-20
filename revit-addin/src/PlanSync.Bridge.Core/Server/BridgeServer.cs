using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using PlanSync.Bridge.Protocol;
using PlanSync.Bridge.Security;

namespace PlanSync.Bridge.Server
{
    /// <summary>
    /// Listens on 127.0.0.1 only, upgrades allowed requests to WebSockets and passes each message to
    /// <see cref="BridgeProtocol"/>. Nothing outside this computer can reach it.
    /// </summary>
    public sealed class BridgeServer : IDisposable
    {
        private readonly BridgeOptions _options;
        private readonly BridgeProtocol _protocol;
        private readonly OriginPolicy _origins;
        private readonly ConcurrentDictionary<string, (WebSocketConnection Conn, BridgeSession Session)> _clients =
            new ConcurrentDictionary<string, (WebSocketConnection, BridgeSession)>();
        private TcpListener? _listener;
        private CancellationTokenSource? _cts;
        private Task? _acceptLoop;

        public Action<string>? Log { get; set; }

        public BridgeServer(BridgeOptions options, IBridgeExecutor executor, PairingManager pairing)
        {
            _options = options;
            _origins = new OriginPolicy(options.AllowedOrigins, options.AllowLoopbackOrigins, options.AllowNullOrigin, options.AllowMissingOrigin);
            _protocol = new BridgeProtocol(executor, pairing, options.RequestTimeout) { Log = s => Log?.Invoke(s) };
        }

        public bool IsRunning => _listener != null;

        /// <summary>The port actually in use (useful when the options asked for port 0).</summary>
        public int Port { get; private set; }

        public int ConnectionCount => _clients.Count;
        public int PairedCount => _clients.Values.Count(c => c.Session.Paired);

        public string Address => $"ws://127.0.0.1:{Port}{BridgeOptions.Path}";

        public void Start()
        {
            if (_listener != null) return;
            var listener = new TcpListener(IPAddress.Loopback, _options.Port);
            listener.Start();
            _listener = listener;
            Port = ((IPEndPoint)listener.LocalEndpoint).Port;
            _cts = new CancellationTokenSource();
            _acceptLoop = Task.Run(() => AcceptLoopAsync(listener, _cts.Token));
            Log?.Invoke($"Bridge listening on {Address}");
        }

        public void Stop()
        {
            var listener = _listener;
            if (listener == null) return;
            _listener = null;
            _cts?.Cancel();
            try { listener.Stop(); } catch (SocketException) { }
            foreach (var c in _clients.Values)
            {
                try { c.Conn.CloseAsync(CloseCodes.GoingAway, "Revit stopped the bridge").Wait(500); } catch { /* closing anyway */ }
                c.Conn.Dispose();
            }
            _clients.Clear();
            try { _acceptLoop?.Wait(1000); } catch (AggregateException) { }
            Log?.Invoke("Bridge stopped");
        }

        /// <summary>Sends the current Revit status to every paired browser.</summary>
        public void BroadcastStatus()
        {
            if (_listener == null) return;
            string text;
            try { text = _protocol.StatusEvent(); }
            catch (Exception e) { Log?.Invoke("Status snapshot failed: " + e.Message); return; }
            foreach (var c in _clients.Values.Where(c => c.Session.Paired).ToList())
                _ = SafeSend(c.Conn, text);
        }

        private static async Task SafeSend(WebSocketConnection conn, string text)
        {
            try { await conn.SendTextAsync(text, CancellationToken.None).ConfigureAwait(false); }
            catch (Exception) { /* the receive loop notices the broken connection */ }
        }

        private async Task AcceptLoopAsync(TcpListener listener, CancellationToken ct)
        {
            while (!ct.IsCancellationRequested)
            {
                TcpClient client;
                try { client = await listener.AcceptTcpClientAsync().ConfigureAwait(false); }
                catch (ObjectDisposedException) { return; }
                catch (SocketException) { if (ct.IsCancellationRequested) return; continue; }
                catch (InvalidOperationException) { return; }
                _ = Task.Run(() => HandleClientAsync(client, ct));
            }
        }

        private async Task HandleClientAsync(TcpClient client, CancellationToken ct)
        {
            using (client)
            {
                client.NoDelay = true;
                var stream = client.GetStream();
                HttpRequestHead? head;
                using (var handshakeTimeout = CancellationTokenSource.CreateLinkedTokenSource(ct))
                {
                    handshakeTimeout.CancelAfter(TimeSpan.FromSeconds(10));
                    try { head = await Handshake.ReadAsync(stream, handshakeTimeout.Token).ConfigureAwait(false); }
                    catch (Exception) { return; }
                }
                if (head == null) return;

                var reject = Check(head);
                if (reject != null)
                {
                    Log?.Invoke($"Refused connection: {reject.Value.Reason} (origin {head.Header("Origin") ?? "none"})");
                    try { await Handshake.WriteResponseAsync(stream, reject.Value.Status, reject.Value.Text, null, reject.Value.Reason + "\n", ct).ConfigureAwait(false); }
                    catch (Exception) { }
                    return;
                }

                var accept = new Dictionary<string, string>
                {
                    ["Upgrade"] = "websocket",
                    ["Connection"] = "Upgrade",
                    ["Sec-WebSocket-Accept"] = Handshake.AcceptKey(head.Header("Sec-WebSocket-Key")!),
                };
                try { await Handshake.WriteResponseAsync(stream, 101, "Switching Protocols", accept, null, ct).ConfigureAwait(false); }
                catch (Exception) { return; }

                var conn = new WebSocketConnection(stream, _options.MaxMessageBytes);
                var session = new BridgeSession();
                _clients[session.Id] = (conn, session);
                Log?.Invoke($"[{session.Id}] connected from {head.Header("Origin") ?? "a local tool"}");
                try
                {
                    while (!ct.IsCancellationRequested)
                    {
                        var text = await conn.ReceiveTextAsync(ct).ConfigureAwait(false);
                        if (text == null) break;
                        // Handle each request on its own so a slow Revit call does not block status or pings.
                        _ = RespondAsync(conn, session, text, ct);
                    }
                }
                catch (OperationCanceledException) { }
                catch (IOException) { }
                finally
                {
                    _clients.TryRemove(session.Id, out _);
                    await conn.LingerAsync(TimeSpan.FromSeconds(1)).ConfigureAwait(false);
                    conn.Dispose();
                    Log?.Invoke($"[{session.Id}] disconnected");
                }
            }
        }

        private async Task RespondAsync(WebSocketConnection conn, BridgeSession session, string text, CancellationToken ct)
        {
            try
            {
                var reply = await _protocol.HandleAsync(session, text, ct).ConfigureAwait(false);
                if (!conn.IsClosed) await conn.SendTextAsync(reply, ct).ConfigureAwait(false);
            }
            catch (Exception e) when (e is OperationCanceledException || e is IOException || e is ObjectDisposedException)
            {
                // Connection went away while Revit was working; nothing to report to.
            }
        }

        private (int Status, string Text, string Reason)? Check(HttpRequestHead head)
        {
            if (head.Method != "GET") return (405, "Method Not Allowed", "Only GET upgrades are accepted");
            var path = head.Path.Split('?')[0];
            if (path != BridgeOptions.Path && path != "/") return (404, "Not Found", $"Connect to {BridgeOptions.Path}");
            if (!OriginPolicy.IsLoopbackHostHeader(head.Header("Host"))) return (403, "Forbidden", "Host must be localhost or 127.0.0.1");
            if (!_origins.IsAllowed(head.Header("Origin"))) return (403, "Forbidden", "This web page is not allowed to connect to the PlanSync bridge");
            if (!Handshake.HasToken(head.Header("Upgrade"), "websocket") || !Handshake.HasToken(head.Header("Connection"), "upgrade"))
                return (426, "Upgrade Required", "This address only accepts WebSocket connections");
            if (head.Header("Sec-WebSocket-Version") != "13") return (426, "Upgrade Required", "WebSocket version 13 is required");
            if (string.IsNullOrWhiteSpace(head.Header("Sec-WebSocket-Key"))) return (400, "Bad Request", "Missing Sec-WebSocket-Key");
            if (_clients.Count >= _options.MaxConnections) return (503, "Service Unavailable", "Too many connections");
            return null;
        }

        public void Dispose() => Stop();
    }
}
