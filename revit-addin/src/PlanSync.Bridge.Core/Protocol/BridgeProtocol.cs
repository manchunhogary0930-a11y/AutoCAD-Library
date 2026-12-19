using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;
using PlanSync.Bridge.Json;
using PlanSync.Bridge.Security;

namespace PlanSync.Bridge.Protocol
{
    /// <summary>State kept for one browser connection.</summary>
    public sealed class BridgeSession
    {
        public string Id { get; } = Guid.NewGuid().ToString("N").Substring(0, 8);
        public bool Paired { get; set; }
        public string? Client { get; set; }
    }

    /// <summary>
    /// Turns one incoming text message into one reply. Transport-free, so it can be tested directly.
    /// Every reply carries the request's <c>id</c> and <c>"ok"</c>; failures add <c>code</c> and <c>message</c>.
    /// </summary>
    public sealed class BridgeProtocol
    {
        public const string Version = "0.1.0";

        private readonly IBridgeExecutor _executor;
        private readonly PairingManager _pairing;
        private readonly Func<DateTime> _localNow;
        private readonly TimeSpan _timeout;

        public Action<string>? Log { get; set; }

        public BridgeProtocol(IBridgeExecutor executor, PairingManager pairing, TimeSpan? requestTimeout = null, Func<DateTime>? localNow = null)
        {
            _executor = executor;
            _pairing = pairing;
            _timeout = requestTimeout ?? TimeSpan.FromSeconds(30);
            _localNow = localNow ?? (() => DateTime.Now);
        }

        public async Task<string> HandleAsync(BridgeSession session, string text, CancellationToken ct)
        {
            Dictionary<string, object?> msg;
            try
            {
                msg = Json.Json.ParseObject(text);
            }
            catch (JsonException e)
            {
                return Error(null, "error", ErrorCodes.BadRequest, "Message is not valid JSON: " + e.Message);
            }

            var type = msg.TryGetValue("type", out var t) ? t as string : null;
            var id = msg.TryGetValue("id", out var i) ? i : null;
            if (id != null && !(id is string) && !(id is double)) id = null;
            var replyType = type == "status" ? "status" : (type ?? "error") + ".result";

            try
            {
                if (string.IsNullOrEmpty(type)) throw new BridgeException(ErrorCodes.BadRequest, "'type' is required.");
                if (type == "hello") return Hello(session, msg, id);
                if (!session.Paired) throw new BridgeException(ErrorCodes.NotPaired, "Send 'hello' with the pairing code shown in Revit first.");

                switch (type)
                {
                    case "status":
                    {
                        var reply = Ok("status", id);
                        foreach (var kv in _executor.GetStatus().ToJson()) reply[kv.Key] = kv.Value;
                        return Json.Json.Write(reply);
                    }
                    case "createView":
                    {
                        var request = CreateViewRequest.Parse(msg, _localNow());
                        var result = await WithTimeout(c => _executor.CreateViewAsync(request, c), ct).ConfigureAwait(false);
                        var warnings = new List<string>(request.Warnings);
                        warnings.AddRange(result.Warnings);
                        var reply = Ok(replyType, id);
                        reply["viewId"] = result.ViewId;
                        reply["viewName"] = result.ViewName;
                        reply["warnings"] = warnings;
                        Log?.Invoke($"[{session.Id}] created view {result.ViewName} ({result.ViewId})");
                        return Json.Json.Write(reply);
                    }
                    case "openView":
                    {
                        var viewId = JsonRead.Id(msg, "viewId");
                        var result = await WithTimeout(c => _executor.OpenViewAsync(viewId, c), ct).ConfigureAwait(false);
                        var reply = Ok(replyType, id);
                        reply["viewId"] = viewId;
                        reply["viewName"] = result.ViewName;
                        reply["foreground"] = result.Foreground;
                        return Json.Json.Write(reply);
                    }
                    case "deleteView":
                    {
                        var viewId = JsonRead.Id(msg, "viewId");
                        await WithTimeout(async c => { await _executor.DeleteViewAsync(viewId, c).ConfigureAwait(false); return true; }, ct).ConfigureAwait(false);
                        var reply = Ok(replyType, id);
                        reply["viewId"] = viewId;
                        Log?.Invoke($"[{session.Id}] deleted view {viewId}");
                        return Json.Json.Write(reply);
                    }
                    default:
                        throw new BridgeException(ErrorCodes.BadRequest, $"Unknown message type '{type}'.");
                }
            }
            catch (BridgeException e)
            {
                if (e.Code != ErrorCodes.BadRequest && e.Code != ErrorCodes.NotPaired)
                    Log?.Invoke($"[{session.Id}] {type} failed: {e.Code} {e.Message}");
                return Error(id, replyType, e.Code, e.Message);
            }
            catch (OperationCanceledException) when (!ct.IsCancellationRequested)
            {
                return Error(id, replyType, ErrorCodes.Timeout, "Revit did not answer in time. It may be busy with a dialog or a long command.");
            }
            catch (Exception e) when (!(e is OperationCanceledException))
            {
                Log?.Invoke($"[{session.Id}] {type} crashed: {e}");
                return Error(id, replyType, ErrorCodes.Internal, e.Message);
            }
        }

        /// <summary>The message pushed to every paired browser when Revit's state changes.</summary>
        public string StatusEvent()
        {
            var reply = new Dictionary<string, object?> { ["type"] = "status", ["event"] = true };
            foreach (var kv in _executor.GetStatus().ToJson()) reply[kv.Key] = kv.Value;
            return Json.Json.Write(reply);
        }

        private string Hello(BridgeSession session, Dictionary<string, object?> msg, object? id)
        {
            session.Client = JsonRead.String(msg, "client", required: false);
            var token = JsonRead.String(msg, "token", required: false);
            var code = JsonRead.String(msg, "pairingCode", required: false);

            string? issued = null;
            if (_pairing.IsValidToken(token))
            {
                issued = token;
            }
            else if (!string.IsNullOrWhiteSpace(code))
            {
                var r = _pairing.TryPair(code);
                switch (r.Outcome)
                {
                    case PairOutcome.Paired: issued = r.Token; break;
                    case PairOutcome.Expired:
                        throw new BridgeException(ErrorCodes.NotPaired, "The pairing code has expired. Press 'New code' in Revit under Add-ins › PlanSync.");
                    case PairOutcome.Locked:
                        throw new BridgeException(ErrorCodes.PairingLocked,
                            $"Too many wrong codes. Wait {Math.Ceiling(r.RetryAfter.TotalSeconds)} s and use the new code shown in Revit.");
                    default:
                        throw new BridgeException(ErrorCodes.NotPaired, "That pairing code is not right. Check the code shown in Revit.");
                }
            }
            else
            {
                throw new BridgeException(ErrorCodes.NotPaired,
                    token != null ? "This browser's pairing has ended (Revit was restarted). Enter the code shown in Revit." : "Enter the pairing code shown in Revit.");
            }

            session.Paired = true;
            Log?.Invoke($"[{session.Id}] paired ({session.Client ?? "unknown client"})");
            var reply = Ok("hello.result", id);
            reply["token"] = issued;
            reply["bridgeVersion"] = Version;
            reply["status"] = _executor.GetStatus().ToJson();
            return Json.Json.Write(reply);
        }

        private async Task<T> WithTimeout<T>(Func<CancellationToken, Task<T>> run, CancellationToken outer)
        {
            using (var cts = CancellationTokenSource.CreateLinkedTokenSource(outer))
            {
                cts.CancelAfter(_timeout);
                var work = run(cts.Token);
                var finished = await Task.WhenAny(work, Task.Delay(Timeout.Infinite, cts.Token)).ConfigureAwait(false);
                if (finished != work)
                {
                    outer.ThrowIfCancellationRequested();
                    throw new OperationCanceledException(cts.Token);
                }
                return await work.ConfigureAwait(false);
            }
        }

        private static Dictionary<string, object?> Ok(string type, object? id) =>
            new Dictionary<string, object?> { ["type"] = type, ["id"] = id, ["ok"] = true };

        private static string Error(object? id, string type, string code, string message) =>
            Json.Json.Write(new Dictionary<string, object?>
            {
                ["type"] = type, ["id"] = id, ["ok"] = false, ["code"] = code, ["message"] = message
            });
    }
}
