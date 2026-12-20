using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using PlanSync.Bridge.Protocol;

namespace PlanSync.Bridge.Testing
{
    /// <summary>
    /// A stand-in for Revit that keeps views in memory. Used by the tests and the developer host,
    /// so the web app can be built against a real bridge without Revit installed.
    /// </summary>
    public sealed class InMemoryExecutor : IBridgeExecutor
    {
        public sealed class FakeView
        {
            public long Id;
            public string Name = "";
            public bool CreatedByBridge;
            public CreateViewRequest? Request;
        }

        private readonly object _gate = new object();
        private readonly List<FakeView> _views = new List<FakeView>();
        private long _nextId = 451200;

        public BridgeStatus Status { get; set; } = new BridgeStatus
        {
            State = BridgeStatus.Connected, Revit = "Dev host", Document = "Sample Tower.rvt"
        };

        /// <summary>Delay before each answer, to mimic Revit being busy.</summary>
        public TimeSpan Delay { get; set; } = TimeSpan.Zero;

        public InMemoryExecutor(params string[] existingViewNames)
        {
            foreach (var n in existingViewNames) _views.Add(new FakeView { Id = _nextId++, Name = n });
        }

        public IReadOnlyList<FakeView> Views { get { lock (_gate) return _views.ToList(); } }

        public BridgeStatus GetStatus() => Status;

        public async Task<CreateViewResult> CreateViewAsync(CreateViewRequest request, CancellationToken ct)
        {
            await Wait(ct).ConfigureAwait(false);
            EnsureDocument(writable: true);
            lock (_gate)
            {
                var name = ViewNaming.Next(request.Prefix, request.DateCode, _views.Select(v => v.Name));
                var view = new FakeView { Id = _nextId++, Name = name, CreatedByBridge = true, Request = request };
                _views.Add(view);
                var result = new CreateViewResult { ViewId = view.Id, ViewName = name };
                result.Warnings.Add("Field of view kept at Revit's default (dev host).");
                if (request.ViewTemplate != null) result.Warnings.Add($"View template '{request.ViewTemplate}' applied (dev host).");
                return result;
            }
        }

        public async Task<OpenViewResult> OpenViewAsync(long viewId, CancellationToken ct)
        {
            await Wait(ct).ConfigureAwait(false);
            EnsureDocument(writable: false);
            lock (_gate)
            {
                var v = _views.FirstOrDefault(x => x.Id == viewId) ?? throw new BridgeException(ErrorCodes.NotFound, $"View {viewId} does not exist.");
                return new OpenViewResult { ViewName = v.Name, Foreground = true };
            }
        }

        public async Task DeleteViewAsync(long viewId, CancellationToken ct)
        {
            await Wait(ct).ConfigureAwait(false);
            EnsureDocument(writable: true);
            lock (_gate)
            {
                var v = _views.FirstOrDefault(x => x.Id == viewId) ?? throw new BridgeException(ErrorCodes.NotFound, $"View {viewId} does not exist.");
                if (!v.CreatedByBridge) throw new BridgeException(ErrorCodes.NotCreatedByBridge, "Only views made by PlanSync in this Revit session can be deleted.");
                _views.Remove(v);
            }
        }

        private void EnsureDocument(bool writable)
        {
            if (Status.State == BridgeStatus.NoDocument) throw new BridgeException(ErrorCodes.NoDocument, "Open a project in Revit first.");
            if (writable && Status.ReadOnly) throw new BridgeException(ErrorCodes.ReadOnly, "The open project is read-only.");
        }

        private Task Wait(CancellationToken ct) => Delay > TimeSpan.Zero ? Task.Delay(Delay, ct) : Task.CompletedTask;
    }
}
