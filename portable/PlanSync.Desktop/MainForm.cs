using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using PlanSync.Host;

namespace PlanSync.Desktop
{
    /// <summary>The app window: menu bar, the web app in WebView2, and a status bar showing the Revit link.</summary>
    internal sealed class MainForm : Form
    {
        private const string AppName = "PlanSync";
        private const string WebView2Download = "https://developer.microsoft.com/microsoft-edge/webview2/";

        private readonly AppHostOptions _options;
        private AppHost? _host;
        private readonly WebView2 _web = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.White };
        private readonly MenuStrip _menu = new MenuStrip();
        private readonly StatusStrip _status = new StatusStrip();
        private readonly ToolStripStatusLabel _dot = new ToolStripStatusLabel("●") { ForeColor = Color.SeaGreen };
        private readonly ToolStripStatusLabel _revitLabel = new ToolStripStatusLabel { Spring = true, TextAlign = ContentAlignment.MiddleLeft };
        private readonly ToolStripStatusLabel _codeLabel = new ToolStripStatusLabel();
        private readonly ToolStripStatusLabel _addrLabel = new ToolStripStatusLabel { ForeColor = SystemColors.GrayText };
        private readonly ToolStripMenuItem _revitInfo = new ToolStripMenuItem { Enabled = false };
        private readonly ToolStripMenuItem _stateOpen;
        private readonly ToolStripMenuItem _stateNone;
        private readonly ToolStripMenuItem _stateReadOnly;
        private readonly ToolStripMenuItem _views;
        private readonly ToolStripMenuItem _newCode;
        private LogForm? _logForm;
        private bool _fullScreen;
        private FormWindowState _beforeFullScreen;

        public MainForm(AppHostOptions options)
        {
            _options = options;
            Text = AppName;
            Icon = LoadIcon();
#if NETFRAMEWORK
            Font = SystemFonts.MessageBoxFont; // the .NET 8 build sets Segoe UI 9 for the whole app
#endif
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            Size = new Size(1440, 900);
            MinimumSize = new Size(900, 600);

            _stateOpen = Item("模型已開啟 Model open", Keys.None, (_, __) => { _host?.SetDemoState(DemoRevitState.ModelOpen); UpdateStatus(); });
            _stateNone = Item("未開啟模型 No model open", Keys.None, (_, __) => { _host?.SetDemoState(DemoRevitState.NoModel); UpdateStatus(); });
            _stateReadOnly = Item("模型唯讀 Model read-only", Keys.None, (_, __) => { _host?.SetDemoState(DemoRevitState.ReadOnly); UpdateStatus(); });
            _views = Item("示範 Revit 的視圖 Demo Revit &views…", Keys.None, (_, __) => ShowViews());
            _newCode = Item("新配對碼 New &pairing code…", Keys.None, (_, __) => NewCode());
            BuildMenu();

            _status.Items.AddRange(new ToolStripItem[] { _dot, _revitLabel, _codeLabel, _addrLabel });
            _revitLabel.Text = "啟動中… Starting…";

            // Docking runs from the last control added, so: menu (top), status (bottom), then the page fills the rest.
            Controls.Add(_web);
            Controls.Add(_status);
            Controls.Add(_menu);
            MainMenuStrip = _menu;

            WindowPlacement.Restore(this);
        }

        // ---------------------------------------------------------------- start-up

        protected override async void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            try
            {
                var host = new AppHost(_options);
                host.LogLine += line => _logForm?.Append(line);
                host.CodeChanged += _ => OnUi(UpdateStatus);
                host.Start();
                _host = host;
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "PlanSync could not start.\n\n" + ex.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
                return;
            }
            UpdateStatus();
            await StartWebViewAsync();
        }

        private async Task StartWebViewAsync()
        {
            try
            {
                // The page's own settings (Revit token, saved views) live here, not next to the exe.
#if NETFRAMEWORK
                CoreWebView2Environment.SetLoaderDllFolderPath(LiteBootstrap.ExtractLoader());
#endif
                var env = await CoreWebView2Environment.CreateAsync(null, AppData("WebView2"));
                await _web.EnsureCoreWebView2Async(env);
            }
            catch (WebView2RuntimeNotFoundException)
            {
                RuntimeMissing();
                return;
            }
            catch (Exception ex)
            {
                ShowPanel("PlanSync could not start its web view: " + ex.Message, browserButton: true);
                return;
            }

            var core = _web.CoreWebView2;
            var s = core.Settings;
            s.AreDefaultContextMenusEnabled = false;   // no Back / Reload / Inspect menu: this is an app, not a browser
            s.AreBrowserAcceleratorKeysEnabled = false; // no Ctrl+P, Ctrl+F and so on; the app menu has its own keys
            s.IsStatusBarEnabled = false;
            s.IsGeneralAutofillEnabled = false;
            s.IsPasswordAutosaveEnabled = false;
            s.AreDevToolsEnabled = true;               // View > Developer tools, for reviewers
            s.IsZoomControlEnabled = true;

            core.DocumentTitleChanged += (_, __) => Text = string.IsNullOrWhiteSpace(core.DocumentTitle) ? AppName : core.DocumentTitle;
            // Keep the window on the app: anything else opens in the normal browser.
            core.NewWindowRequested += (_, a) => { a.Handled = true; OpenExternal(a.Uri); };
            core.NavigationStarting += (_, a) => { if (!IsAppUrl(a.Uri)) { a.Cancel = true; OpenExternal(a.Uri); } };
            core.ContainsFullScreenElementChanged += (_, __) => SetFullScreen(core.ContainsFullScreenElement);
            core.ProcessFailed += (_, a) =>
            {
                if (a.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited ||
                    a.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive)
                    OnUi(() => _web.CoreWebView2?.Reload());
            };

            core.Navigate(_host!.Url);
        }

        private void RuntimeMissing()
        {
            var r = MessageBox.Show(this,
                "PlanSync needs the Microsoft Edge WebView2 Runtime. It comes with Windows 11 and recent Windows 10, but it is not on this PC.\n\n" +
                "Yes: open Microsoft's download page (install the Evergreen runtime, then start PlanSync again).\n" +
                "No: use PlanSync in your web browser for now.",
                AppName, MessageBoxButtons.YesNoCancel, MessageBoxIcon.Warning);
            if (r == DialogResult.Cancel) { Close(); return; }
            if (r == DialogResult.Yes) OpenExternal(WebView2Download);
            else OpenExternal(_host!.Url);
            ShowPanel("PlanSync is running in your web browser. Keep this window open while you use it; closing it stops PlanSync.", browserButton: true);
        }

        /// <summary>Replaces the web view with a message, for when it cannot run.</summary>
        private void ShowPanel(string message, bool browserButton)
        {
            Controls.Remove(_web);
            _web.Dispose();
            var panel = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, BackColor = SystemColors.Window, Padding = new Padding(40) };
            panel.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            panel.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            var label = new Label { Text = message, AutoSize = true, MaximumSize = new Size(640, 0), Font = new Font(Font.FontFamily, 11f), Anchor = AnchorStyles.None };
            var flow = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.TopDown, Anchor = AnchorStyles.None };
            flow.Controls.Add(label);
            if (browserButton && _host != null)
            {
                var b = new Button { Text = "在瀏覽器開啟 Open in browser", AutoSize = true, Margin = new Padding(0, 16, 0, 0) };
                b.Click += (_, __) => OpenExternal(_host.Url);
                flow.Controls.Add(b);
            }
            panel.Controls.Add(flow, 0, 1);
            Controls.Add(panel);
            panel.BringToFront();
        }

        // ---------------------------------------------------------------- menu

        private void BuildMenu()
        {
            var file = new ToolStripMenuItem("檔案 &File");
            file.DropDownItems.AddRange(new ToolStripItem[]
            {
                Item("重新載入 &Reload", Keys.F5, (_, __) => _web.CoreWebView2?.Reload()),
                Item("在瀏覽器開啟 Open in &browser", Keys.None, (_, __) => { if (_host != null) OpenExternal(_host.Url); }),
                new ToolStripSeparator(),
                Item("結束 E&xit", Keys.None, (_, __) => Close(), "Alt+F4"),
            });

            var view = new ToolStripMenuItem("檢視 &View");
            view.DropDownItems.AddRange(new ToolStripItem[]
            {
                Item("放大 Zoom &in", Keys.Control | Keys.Oemplus, (_, __) => Zoom(+1), "Ctrl++"),
                Item("縮小 Zoom &out", Keys.Control | Keys.OemMinus, (_, __) => Zoom(-1), "Ctrl+-"),
                Item("實際大小 &Actual size", Keys.Control | Keys.D0, (_, __) => Zoom(0), "Ctrl+0"),
                new ToolStripSeparator(),
                Item("全螢幕 &Full screen", Keys.F11, (_, __) => SetFullScreen(!_fullScreen)),
                Item("開發人員工具 &Developer tools", Keys.F12, (_, __) => _web.CoreWebView2?.OpenDevToolsWindow()),
            });

            var revit = new ToolStripMenuItem("&Revit");
            revit.DropDownOpening += (_, __) => UpdateStatus();
            revit.DropDownItems.AddRange(new ToolStripItem[]
            {
                _revitInfo,
                new ToolStripSeparator(),
                _stateOpen, _stateNone, _stateReadOnly,
                new ToolStripSeparator(),
                _views, _newCode,
                new ToolStripSeparator(),
                Item("活動紀錄 Activity &log…", Keys.Control | Keys.L, (_, __) => ShowLog()),
            });

            var help = new ToolStripMenuItem("說明 &Help");
            help.DropDownItems.Add(Item("關於 PlanSync &About PlanSync", Keys.None, (_, __) => ShowAbout()));

            _menu.Items.AddRange(new ToolStripItem[] { file, view, revit, help });
        }

        private static ToolStripMenuItem Item(string text, Keys keys, EventHandler click, string? keyText = null)
        {
            var item = new ToolStripMenuItem(text, null, click);
            if (keys != Keys.None) item.ShortcutKeys = keys;
            if (keyText != null) item.ShortcutKeyDisplayString = keyText;
            return item;
        }

        private void Zoom(int step)
        {
            if (_web.CoreWebView2 == null) return;
            _web.ZoomFactor = step == 0 ? 1.0 : Math.Max(0.25, Math.Min(4.0, Math.Round(_web.ZoomFactor + step * 0.1, 2)));
        }

        private void SetFullScreen(bool on)
        {
            if (on == _fullScreen) return;
            _fullScreen = on;
            SuspendLayout();
            if (on)
            {
                _beforeFullScreen = WindowState;
                _menu.Visible = _status.Visible = false;
                FormBorderStyle = FormBorderStyle.None;
                if (WindowState == FormWindowState.Maximized) WindowState = FormWindowState.Normal; // so Maximized covers the taskbar too
                WindowState = FormWindowState.Maximized;
            }
            else
            {
                FormBorderStyle = FormBorderStyle.Sizable;
                WindowState = _beforeFullScreen;
                _menu.Visible = _status.Visible = true;
            }
            ResumeLayout();
        }

        // ---------------------------------------------------------------- Revit menu actions

        private void UpdateStatus()
        {
            var h = _host;
            if (h == null) return;
            var demo = h.DemoRunning;
            if (demo)
            {
                var doc = h.DemoState switch
                {
                    DemoRevitState.NoModel => "未開啟模型 No model open",
                    DemoRevitState.ReadOnly => AppHost.DemoDocument + " (唯讀 read-only)",
                    _ => AppHost.DemoDocument,
                };
                _dot.ForeColor = h.DemoState == DemoRevitState.NoModel ? Color.DarkGoldenrod : Color.SeaGreen;
                _revitLabel.Text = "示範 Revit Demo Revit · " + doc;
                _codeLabel.Text = "配對碼 Pairing code " + SpacedCode(h.PairingCode);
                _revitInfo.Text = "內建示範 Revit Built-in demo Revit";
            }
            else
            {
                _dot.ForeColor = Color.SteelBlue;
                _revitLabel.Text = "Revit 外掛 Revit add-in · 在「送到 Revit」配對 Pair in Send to Revit";
                _revitInfo.Text = "使用 Revit 外掛 Using the Revit add-in";
            }
            _codeLabel.Visible = demo;
            _addrLabel.Text = h.Url.Replace("http://", "").TrimEnd('/');
            foreach (var i in new[] { _stateOpen, _stateNone, _stateReadOnly, _views, _newCode }) i.Enabled = demo;
            _stateOpen.Checked = demo && h.DemoState == DemoRevitState.ModelOpen;
            _stateNone.Checked = demo && h.DemoState == DemoRevitState.NoModel;
            _stateReadOnly.Checked = demo && h.DemoState == DemoRevitState.ReadOnly;
        }

        private void ShowViews()
        {
            if (_host?.Revit == null) return;
            var sb = new StringBuilder();
            foreach (var v in _host.Revit.Views)
                sb.Append(v.Id).Append("   ").Append(v.Name).Append(v.CreatedByBridge ? "   (PlanSync)" : "").Append('\n');
            MessageBox.Show(this, sb.ToString(), "示範 Revit 的視圖 Demo Revit views", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void NewCode()
        {
            var code = _host?.NewPairingCode();
            if (code == null) return;
            UpdateStatus();
            MessageBox.Show(this,
                "新配對碼 New pairing code:  " + SpacedCode(code) + "\n\n" +
                "Use it to pair another browser with the demo Revit. This window stays paired.",
                AppName, MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void ShowLog()
        {
            if (_host == null) return;
            if (_logForm == null || _logForm.IsDisposed)
            {
                _logForm = new LogForm(_host.LogHistory, Icon);
                _logForm.Show(this);
                _logForm.Location = new Point(Right - _logForm.Width - 24, Bottom - _logForm.Height - 48);
            }
            _logForm.Activate();
        }

        private void ShowAbout()
        {
            var h = _host;
            var web = "";
            try { web = _web.CoreWebView2?.Environment.BrowserVersionString ?? ""; } catch (ObjectDisposedException) { }
            MessageBox.Show(this,
                $"PlanSync {AppHost.Version}\n圖模同步 Drawings and model workspace (prototype, sample data)\n\n" +
                $"App page:  {h?.Url}\n" +
                $"Revit bridge:  {h?.BridgeUrl} ({(h?.DemoRunning == true ? "demo Revit" : "Revit add-in")})\n" +
                $"Web view:  Microsoft Edge WebView2 {web}\n" +
                $"App data:  {AppData("")}",
                "關於 About PlanSync", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        // ---------------------------------------------------------------- helpers

        private bool IsAppUrl(string uri) =>
            Uri.TryCreate(uri, UriKind.Absolute, out var u) && u.Scheme == Uri.UriSchemeHttp &&
            u.Host == "127.0.0.1" && _host != null && u.Port == _host.PagePort;

        private static void OpenExternal(string uri)
        {
            if (!Uri.TryCreate(uri, UriKind.Absolute, out var u) || (u.Scheme != Uri.UriSchemeHttp && u.Scheme != Uri.UriSchemeHttps)) return;
            try { using var p = Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true }); }
            catch (Exception) { /* no default browser; nothing more to do */ }
        }

        private static string SpacedCode(string? code) =>
            code != null && code.Length == 6 ? code.Substring(0, 3) + " " + code.Substring(3) : code ?? "";

        internal static string AppData(string sub) =>
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PlanSync", sub);

        private void OnUi(Action a)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try { BeginInvoke((MethodInvoker)(() => a())); }
            catch (InvalidOperationException) { /* closing */ }
        }

        private static Icon? LoadIcon()
        {
            using var s = typeof(MainForm).Assembly.GetManifestResourceStream("PlanSync.icon.ico");
            return s == null ? null : new Icon(s);
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            WindowPlacement.Save(this, _fullScreen);
            base.OnFormClosing(e);
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            _logForm?.Close();
            _host?.Dispose();
            base.OnFormClosed(e);
        }
    }
}
