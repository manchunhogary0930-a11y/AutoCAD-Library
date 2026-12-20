using System;
using System.Collections.Concurrent;
using System.Threading;
using System.Threading.Tasks;
using Autodesk.Revit.UI;
using PlanSync.Bridge.Protocol;

namespace PlanSync.Revit
{
    /// <summary>
    /// Runs bridge requests on Revit's main thread. The WebSocket threads queue work here and raise an
    /// <see cref="ExternalEvent"/>; Revit calls <see cref="Execute"/> when it is idle, and each queued job
    /// runs inside it. Revit API calls from any other thread are not allowed.
    /// </summary>
    internal sealed class RevitExecutor : IBridgeExecutor, IExternalEventHandler
    {
        private readonly ConcurrentQueue<Job> _queue = new ConcurrentQueue<Job>();
        private readonly RevitOperations _ops;
        private readonly FileLog _log;
        private ExternalEvent? _event;
        private volatile BridgeStatus _status = new BridgeStatus();

        public RevitExecutor(RevitOperations ops, FileLog log)
        {
            _ops = ops;
            _log = log;
        }

        /// <summary>Must be called from a Revit API context (e.g. OnStartup).</summary>
        public void Attach() => _event = ExternalEvent.Create(this);

        public void Detach()
        {
            _event?.Dispose();
            _event = null;
            while (_queue.TryDequeue(out var job))
                job.Fail(new BridgeException(ErrorCodes.Busy, "Revit is shutting down."));
        }

        public BridgeStatus GetStatus() => _status;

        /// <summary>Called from Revit events (API context) to refresh the snapshot that other threads read.</summary>
        public void RefreshStatus(UIApplication? uiapp)
        {
            _status = uiapp == null ? new BridgeStatus() : RevitOperations.ReadStatus(uiapp);
        }

        public Task<CreateViewResult> CreateViewAsync(CreateViewRequest request, CancellationToken ct) =>
            Post(app => _ops.CreateView(app, request), ct);

        public Task<OpenViewResult> OpenViewAsync(long viewId, CancellationToken ct) =>
            Post(app => _ops.OpenView(app, viewId), ct);

        public Task DeleteViewAsync(long viewId, CancellationToken ct) =>
            Post(app => { _ops.DeleteView(app, viewId); return true; }, ct);

        private Task<T> Post<T>(Func<UIApplication, T> work, CancellationToken ct)
        {
            var ev = _event ?? throw new BridgeException(ErrorCodes.Busy, "The PlanSync add-in is not ready.");
            var tcs = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
            var job = new Job(app => work(app)!, r => tcs.TrySetResult((T)r), e => tcs.TrySetException(e), ct);
            _queue.Enqueue(job);
            var raised = ev.Raise();
            if (raised == ExternalEventRequest.Denied || raised == ExternalEventRequest.TimedOut)
                job.Fail(new BridgeException(ErrorCodes.Busy, "Revit refused the request. Close any open dialog in Revit and try again."));
            ct.Register(() => tcs.TrySetCanceled());
            return tcs.Task;
        }

        public void Execute(UIApplication app)
        {
            while (_queue.TryDequeue(out var job))
            {
                if (job.Cancelled) continue; // the browser already got a timeout
                try
                {
                    job.Succeed(job.Work(app));
                }
                catch (BridgeException e)
                {
                    job.Fail(e);
                }
                catch (Exception e)
                {
                    _log.Write("Request failed: " + e);
                    job.Fail(new BridgeException(ErrorCodes.TransactionFailed, e.Message));
                }
            }
            RefreshStatus(app);
        }

        public string GetName() => "PlanSync bridge";

        private sealed class Job
        {
            private readonly Action<object> _ok;
            private readonly Action<Exception> _fail;
            private readonly CancellationToken _ct;
            public Func<UIApplication, object> Work { get; }

            public Job(Func<UIApplication, object> work, Action<object> ok, Action<Exception> fail, CancellationToken ct)
            {
                Work = work;
                _ok = ok;
                _fail = fail;
                _ct = ct;
            }

            public bool Cancelled => _ct.IsCancellationRequested;
            public void Succeed(object result) => _ok(result);
            public void Fail(Exception e) => _fail(e);
        }
    }
}
