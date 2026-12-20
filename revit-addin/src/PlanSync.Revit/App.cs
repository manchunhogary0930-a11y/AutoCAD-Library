using System;
using System.IO;
using System.Reflection;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.DB.Events;
using Autodesk.Revit.UI;
using Autodesk.Revit.UI.Events;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;

namespace PlanSync.Revit
{
    /// <summary>
    /// Revit entry point. Adds a PlanSync panel to the Add-Ins tab and runs the bridge that lets the
    /// PlanSync web app create, open and delete 3D views in the active project.
    /// </summary>
    public sealed class App : IExternalApplication
    {
        internal static App? Instance { get; private set; }

        private FileLog _log = null!;
        private BridgeOptions _options = null!;
        private RevitExecutor _executor = null!;
        private PairingManager _pairing = null!;
        private BridgeServer? _server;

        internal static string DataFolder =>
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "PlanSync");

        internal static string SettingsPath => Path.Combine(DataFolder, "bridge.json");

        internal FileLog Log => _log;
        internal BridgeServer? Server => _server;
        internal PairingManager Pairing => _pairing;
        internal BridgeOptions Options => _options;
        internal Bridge.Protocol.BridgeStatus Status => _executor.GetStatus();

        public Result OnStartup(UIControlledApplication app)
        {
            Instance = this;
            _log = new FileLog(Path.Combine(DataFolder, "bridge.log"));
            _options = BridgeOptions.Load(SettingsPath, _log.Write);
            _pairing = new PairingManager(_options.PairingCodeLifetime);
            _executor = new RevitExecutor(new RevitOperations(_log), _log);
            _executor.Attach();

            try
            {
                var panel = app.CreateRibbonPanel("PlanSync");
                var button = new PushButtonData("PlanSyncBridge", "PlanSync\n連線 Connect",
                    Assembly.GetExecutingAssembly().Location, typeof(BridgeCommand).FullName)
                {
                    ToolTip = "Connect the PlanSync web app to this Revit session and show the pairing code.\n讓 PlanSync 網頁連線到 Revit，並顯示配對碼。",
                };
                panel.AddItem(button);
            }
            catch (Exception e)
            {
                _log.Write("Could not add the ribbon button: " + e.Message);
            }

            app.ControlledApplication.DocumentOpened += OnDocumentOpened;
            app.ControlledApplication.DocumentClosed += OnDocumentClosed;
            app.ViewActivated += OnViewActivated;

            _log.Write($"PlanSync add-in loaded (bridge {Bridge.Protocol.BridgeProtocol.Version}).");
            if (_options.AutoStart) StartBridge();
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication app)
        {
            app.ControlledApplication.DocumentOpened -= OnDocumentOpened;
            app.ControlledApplication.DocumentClosed -= OnDocumentClosed;
            app.ViewActivated -= OnViewActivated;
            StopBridge();
            _executor.Detach();
            Instance = null;
            return Result.Succeeded;
        }

        internal void StartBridge()
        {
            if (_server != null) return;
            var server = new BridgeServer(_options, _executor, _pairing) { Log = _log.Write };
            try
            {
                server.Start();
                _server = server;
            }
            catch (System.Net.Sockets.SocketException e)
            {
                _log.Write($"Could not listen on port {_options.Port}: {e.Message}");
                throw new InvalidOperationException(
                    $"Port {_options.Port} is already in use (is a second Revit running the bridge?). " +
                    $"Change \"port\" in {SettingsPath} and in the web app.", e);
            }
        }

        internal void StopBridge()
        {
            _server?.Stop();
            _server = null;
        }

        internal void RefreshAndBroadcast(UIApplication? uiapp)
        {
            _executor.RefreshStatus(uiapp);
            _server?.BroadcastStatus();
        }

        private void OnDocumentOpened(object? sender, DocumentOpenedEventArgs e) =>
            RefreshAndBroadcast(sender is Application a ? new UIApplication(a) : null);

        private void OnDocumentClosed(object? sender, DocumentClosedEventArgs e) =>
            RefreshAndBroadcast(sender is Application a ? new UIApplication(a) : null);

        private void OnViewActivated(object? sender, ViewActivatedEventArgs e) =>
            RefreshAndBroadcast(sender as UIApplication);
    }
}
