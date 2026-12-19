using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using PlanSync.Bridge.Protocol;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;
using PlanSync.Bridge.Testing;
using Xunit;

namespace PlanSync.Bridge.Tests
{
    /// <summary>End-to-end tests over real sockets, with .NET's own WebSocket client as the browser.</summary>
    public sealed class ServerTests : IDisposable
    {
        private const string Code = "482913";
        private readonly InMemoryExecutor _revit = new InMemoryExecutor("{3D}", "Level 1");
        private readonly PairingManager _pairing = new PairingManager();
        private readonly BridgeServer _server;
        private readonly List<string> _log = new List<string>();

        public ServerTests()
        {
            _pairing.SetCode(Code);
            _server = new BridgeServer(new BridgeOptions { Port = 0, RequestTimeout = TimeSpan.FromSeconds(2), MaxMessageBytes = 64 * 1024 }, _revit, _pairing)
            {
                Log = s => { lock (_log) _log.Add(s); },
            };
            _server.Start();
        }

        public void Dispose() => _server.Dispose();

        private Uri Url => new Uri($"ws://127.0.0.1:{_server.Port}/plansync");

        private async Task<ClientWebSocket> Connect(string? origin = "http://localhost:5173")
        {
            var ws = new ClientWebSocket();
            if (origin != null) ws.Options.SetRequestHeader("Origin", origin);
            using var cts = new CancellationTokenSource(5000);
            await ws.ConnectAsync(Url, cts.Token);
            return ws;
        }

        private static async Task Send(ClientWebSocket ws, object msg)
        {
            var bytes = Encoding.UTF8.GetBytes(msg as string ?? Json.Json.Write(msg));
            await ws.SendAsync(bytes, WebSocketMessageType.Text, true, CancellationToken.None);
        }

        private static async Task<Dictionary<string, object?>> Receive(ClientWebSocket ws, int timeoutMs = 5000)
        {
            using var cts = new CancellationTokenSource(timeoutMs);
            var buffer = new byte[64 * 1024];
            var ms = new MemoryStream();
            WebSocketReceiveResult r;
            do
            {
                r = await ws.ReceiveAsync(buffer, cts.Token);
                if (r.MessageType == WebSocketMessageType.Close) throw new IOException($"closed: {r.CloseStatus} {r.CloseStatusDescription}");
                ms.Write(buffer, 0, r.Count);
            } while (!r.EndOfMessage);
            return Json.Json.ParseObject(Encoding.UTF8.GetString(ms.ToArray()));
        }

        private async Task<ClientWebSocket> Paired()
        {
            var ws = await Connect();
            await Send(ws, new Dictionary<string, object?> { ["type"] = "hello", ["id"] = "h", ["client"] = "test", ["pairingCode"] = Code });
            var reply = await Receive(ws);
            Assert.Equal(true, reply["ok"]);
            return ws;
        }

        private static Dictionary<string, object?> CreateViewMsg(string id) => Json.Json.ParseObject(
            "{\"type\":\"createView\",\"id\":\"" + id + "\",\"name\":{\"prefix\":\"IM-SAMPLE\",\"date\":\"1219\"}," +
            "\"camera\":{\"eye\":[14.6,1.3,1.6],\"forward\":[-0.77,0.64,-0.07],\"hfovDeg\":70},\"options\":{\"viewTemplate\":\"3D - Presentation\"}}");

        [Fact]
        public async Task PairsThenCreatesOpensAndDeletesAView()
        {
            var ws = await Connect();
            await Send(ws, new Dictionary<string, object?> { ["type"] = "hello", ["id"] = "1", ["client"] = "test", ["pairingCode"] = Code });
            var hello = await Receive(ws);
            Assert.Equal("hello.result", hello["type"]);
            Assert.Equal("1", hello["id"]);
            Assert.Equal(true, hello["ok"]);
            var token = (string)hello["token"]!;
            Assert.Equal("connected", ((Dictionary<string, object?>)hello["status"]!)["state"]);

            await Send(ws, CreateViewMsg("2"));
            var created = await Receive(ws);
            Assert.Equal("createView.result", created["type"]);
            Assert.Equal(true, created["ok"]);
            Assert.Equal("IM-SAMPLE-1219-01", created["viewName"]);
            var viewId = (double)created["viewId"]!;
            Assert.Contains((List<object?>)created["warnings"]!, w => ((string)w!).Contains("template"));

            var stored = _revit.Views.Single(v => v.Id == (long)viewId);
            Assert.Equal(1.6 / 0.3048, stored.Request!.EyeFeet.Z, 6);

            await Send(ws, new Dictionary<string, object?> { ["type"] = "openView", ["id"] = "3", ["viewId"] = viewId });
            var opened = await Receive(ws);
            Assert.Equal(true, opened["ok"]);
            Assert.Equal("IM-SAMPLE-1219-01", opened["viewName"]);

            await Send(ws, new Dictionary<string, object?> { ["type"] = "deleteView", ["id"] = "4", ["viewId"] = viewId.ToString(System.Globalization.CultureInfo.InvariantCulture) });
            var deleted = await Receive(ws);
            Assert.Equal(true, deleted["ok"]);
            Assert.DoesNotContain(_revit.Views, v => v.Id == (long)viewId);

            // A second connection can reuse the token without the code.
            var ws2 = await Connect();
            await Send(ws2, new Dictionary<string, object?> { ["type"] = "hello", ["id"] = "5", ["token"] = token });
            Assert.Equal(true, (await Receive(ws2))["ok"]);
        }

        [Fact]
        public async Task SecondViewGetsNextNumber()
        {
            var ws = await Paired();
            await Send(ws, CreateViewMsg("a"));
            await Send(ws, CreateViewMsg("b"));
            var names = new[] { await Receive(ws), await Receive(ws) }.Select(r => (string)r["viewName"]!).OrderBy(n => n).ToArray();
            Assert.Equal(new[] { "IM-SAMPLE-1219-01", "IM-SAMPLE-1219-02" }, names);
        }

        [Fact]
        public async Task RequestsBeforePairingAreRefused()
        {
            var ws = await Connect();
            await Send(ws, CreateViewMsg("x"));
            var r = await Receive(ws);
            Assert.Equal(false, r["ok"]);
            Assert.Equal(ErrorCodes.NotPaired, r["code"]);
            Assert.DoesNotContain(_revit.Views, v => v.CreatedByBridge);
        }

        [Fact]
        public async Task WrongCodeIsRefused()
        {
            var ws = await Connect();
            await Send(ws, new Dictionary<string, object?> { ["type"] = "hello", ["id"] = "1", ["pairingCode"] = "000000" });
            var r = await Receive(ws);
            Assert.Equal(ErrorCodes.NotPaired, r["code"]);
        }

        [Fact]
        public async Task CannotDeleteViewsItDidNotCreate()
        {
            var ws = await Paired();
            var existing = _revit.Views.First(v => v.Name == "Level 1");
            await Send(ws, new Dictionary<string, object?> { ["type"] = "deleteView", ["id"] = "d", ["viewId"] = existing.Id });
            var r = await Receive(ws);
            Assert.Equal(ErrorCodes.NotCreatedByBridge, r["code"]);
            Assert.Contains(_revit.Views, v => v.Name == "Level 1");
        }

        [Fact]
        public async Task ReportsNoDocumentAndBadRequests()
        {
            var ws = await Paired();
            await Send(ws, "{not json");
            Assert.Equal(ErrorCodes.BadRequest, (await Receive(ws))["code"]);
            await Send(ws, new Dictionary<string, object?> { ["type"] = "launchRockets", ["id"] = "x" });
            Assert.Equal(ErrorCodes.BadRequest, (await Receive(ws))["code"]);

            _revit.Status = new BridgeStatus { State = BridgeStatus.NoDocument, Revit = "Dev host" };
            await Send(ws, CreateViewMsg("n"));
            var r = await Receive(ws);
            Assert.Equal(ErrorCodes.NoDocument, r["code"]);
            Assert.Equal("n", r["id"]);
        }

        [Fact]
        public async Task SlowRevitTimesOut()
        {
            _revit.Delay = TimeSpan.FromSeconds(10);
            var ws = await Paired();
            await Send(ws, CreateViewMsg("slow"));
            var r = await Receive(ws, 8000);
            Assert.Equal(ErrorCodes.Timeout, r["code"]);
        }

        [Fact]
        public async Task StatusIsPushedToPairedBrowsers()
        {
            var ws = await Paired();
            var unpaired = await Connect();
            _revit.Status = new BridgeStatus { State = BridgeStatus.Connected, Revit = "Dev host", Document = "Other.rvt" };
            _server.BroadcastStatus();
            var evt = await Receive(ws);
            Assert.Equal("status", evt["type"]);
            Assert.Equal(true, evt["event"]);
            Assert.Equal("Other.rvt", evt["document"]);

            // The unpaired connection gets nothing; its next reply is to its own request.
            await Send(unpaired, new Dictionary<string, object?> { ["type"] = "status", ["id"] = "s" });
            Assert.Equal(ErrorCodes.NotPaired, (await Receive(unpaired))["code"]);
        }

        [Fact]
        public async Task JoinsFragmentedMessages()
        {
            var ws = await Paired();
            var bytes = Encoding.UTF8.GetBytes(Json.Json.Write(CreateViewMsg("frag")));
            var half = bytes.Length / 2;
            await ws.SendAsync(new ArraySegment<byte>(bytes, 0, half), WebSocketMessageType.Text, false, CancellationToken.None);
            await ws.SendAsync(new ArraySegment<byte>(bytes, half, bytes.Length - half), WebSocketMessageType.Text, true, CancellationToken.None);
            var r = await Receive(ws);
            Assert.Equal("frag", r["id"]);
            Assert.Equal(true, r["ok"]);
        }

        [Fact]
        public async Task ClosesOnOversizedMessage()
        {
            var ws = await Paired();
            await ws.SendAsync(new byte[70 * 1024], WebSocketMessageType.Text, true, CancellationToken.None);
            var ex = await Assert.ThrowsAsync<IOException>(() => Receive(ws));
            Assert.Contains("MessageTooBig", ex.Message);
        }

        [Fact]
        public async Task RefusesForeignOrigin()
        {
            var ws = new ClientWebSocket();
            ws.Options.SetRequestHeader("Origin", "https://evil.example");
            await Assert.ThrowsAnyAsync<WebSocketException>(() => ws.ConnectAsync(Url, CancellationToken.None));
            Assert.Contains(_log, l => l.Contains("not allowed"));
        }

        [Fact]
        public async Task AllowsFilePagesWithNullOrigin()
        {
            var ws = await Connect("null");
            Assert.Equal(WebSocketState.Open, ws.State);
        }

        [Theory]
        [InlineData("evil.example", 403)]
        [InlineData("127.0.0.1", 426)]
        public async Task RawHandshakeChecks(string host, int expectedStatus)
        {
            // A DNS-rebinding page would send its own host name; a plain GET is not a WebSocket.
            using var tcp = new TcpClient();
            await tcp.ConnectAsync("127.0.0.1", _server.Port);
            var s = tcp.GetStream();
            var upgrade = host == "evil.example"
                ? "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                : "";
            var req = Encoding.ASCII.GetBytes($"GET /plansync HTTP/1.1\r\nHost: {host}\r\n{upgrade}\r\n");
            await s.WriteAsync(req);
            var buf = new byte[512];
            var n = await s.ReadAsync(buf);
            Assert.StartsWith($"HTTP/1.1 {expectedStatus}", Encoding.ASCII.GetString(buf, 0, n));
        }

        [Fact]
        public void AcceptKeyMatchesRfcExample() =>
            Assert.Equal("s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", Handshake.AcceptKey("dGhlIHNhbXBsZSBub25jZQ=="));

        [Fact]
        public async Task StopClosesConnections()
        {
            var ws = await Paired();
            _server.Stop();
            await Assert.ThrowsAnyAsync<Exception>(() => Receive(ws, 3000));
            Assert.False(_server.IsRunning);
        }
    }
}
