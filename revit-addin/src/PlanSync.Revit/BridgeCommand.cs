using System;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace PlanSync.Revit
{
    /// <summary>The ribbon button: starts the bridge if needed and shows the pairing code.</summary>
    [Transaction(TransactionMode.ReadOnly)]
    public sealed class BridgeCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
        {
            var app = App.Instance;
            if (app == null)
            {
                message = "PlanSync did not start correctly. See %AppData%\\PlanSync\\bridge.log.";
                return Result.Failed;
            }

            app.RefreshAndBroadcast(commandData.Application);
            if (app.Server == null)
            {
                try
                {
                    app.StartBridge();
                    app.Pairing.NewCode();
                }
                catch (InvalidOperationException e)
                {
                    TaskDialog.Show("PlanSync", e.Message);
                    return Result.Failed;
                }
            }

            while (true)
            {
                var server = app.Server;
                var running = server != null;
                var dialog = new TaskDialog("PlanSync")
                {
                    TitleAutoPrefix = false,
                    MainInstruction = running
                        ? $"配對碼 Pairing code: {Spaced(app.Pairing.CurrentCode)}"
                        : "PlanSync 連線已關閉 · The bridge is off",
                    MainContent = running
                        ? "在 PlanSync 網頁的「送到 Revit › 更多選項」輸入此配對碼。\n" +
                          "Enter this code in the web app under Send to Revit › More options.\n\n" +
                          $"Code valid until {app.Pairing.CodeExpiresUtc.ToLocalTime():HH:mm}. A browser only needs it once per Revit session.\n" +
                          $"Address: {server!.Address}\n" +
                          $"Browsers connected: {server.ConnectionCount} (paired: {server.PairedCount})\n" +
                          $"Project: {app.Status.Document ?? "none open"}"
                        : "Turn it on to let the web app create 3D views in this Revit session.",
                    FooterText = $"Settings: {App.SettingsPath}  ·  Log: {app.Log.Path}",
                    CommonButtons = TaskDialogCommonButtons.Close,
                    DefaultButton = TaskDialogResult.Close,
                };
                if (running)
                {
                    dialog.AddCommandLink(TaskDialogCommandLinkId.CommandLink1, "產生新配對碼 New code", "The old code stops working. Paired browsers stay paired.");
                    dialog.AddCommandLink(TaskDialogCommandLinkId.CommandLink2, "中斷所有瀏覽器 Disconnect browsers", "Stops the bridge and forgets every paired browser.");
                }
                else
                {
                    dialog.AddCommandLink(TaskDialogCommandLinkId.CommandLink1, "開啟連線 Turn on");
                }

                var choice = dialog.Show();
                if (choice == TaskDialogResult.CommandLink1)
                {
                    if (running) app.Pairing.NewCode();
                    else
                    {
                        try { app.StartBridge(); app.Pairing.NewCode(); }
                        catch (InvalidOperationException e) { TaskDialog.Show("PlanSync", e.Message); return Result.Failed; }
                    }
                    continue;
                }
                if (choice == TaskDialogResult.CommandLink2)
                {
                    app.StopBridge();
                    app.Pairing.RevokeAll();
                    continue;
                }
                return Result.Succeeded;
            }
        }

        private static string Spaced(string code) => code.Length == 6 ? code.Substring(0, 3) + " " + code.Substring(3) : code;
    }
}
