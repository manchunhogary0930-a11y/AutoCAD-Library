using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using LevelCut.Core;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace LevelCut.App
{
    /// <summary>The window: the page in WebView2. The page's calls are answered inside the process; no port is opened and nothing goes online.</summary>
    internal sealed class MainForm : Form, IShell
    {
        private const string Host = "https://levelcut.example"; // reserved name: never a real site
        private const string WebView2Download = "https://developer.microsoft.com/microsoft-edge/webview2/";
        private readonly WebView2 _web = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.FromArgb(16, 20, 31) };
        private readonly Api _api;
        private readonly string _data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LevelCut");
        private readonly string? _check;
        private string? _start;
        public int ExitCode { get; private set; }

        public MainForm(string? file, string? check)
        {
            _start = file; _check = check;
            if (check != null) { _data = Path.Combine(check, "data"); ExitCode = 1; }
            _api = new Api(this);
            Text = "LevelCut";
            using (var s = typeof(MainForm).Assembly.GetManifestResourceStream("LevelCut.icon.ico")) if (s != null) Icon = new Icon(s);
            Font = SystemFonts.MessageBoxFont;
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            var area = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(1500, area.Width), Math.Min(940, area.Height));
            MinimumSize = new Size(960, 600);
            if (check == null && area.Width <= 1600) WindowState = FormWindowState.Maximized;
            Controls.Add(_web);
        }

        protected override async void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            try
            {
                Directory.CreateDirectory(_data);
                CoreWebView2Environment.SetLoaderDllFolderPath(Libraries.LoaderFolder(_data));
                var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(_data, "WebView2"));
                await _web.EnsureCoreWebView2Async(env);
            }
            catch (WebView2RuntimeNotFoundException)
            {
                if (_check == null && MessageBox.Show(this, "LevelCut needs the Microsoft Edge WebView2 Runtime. It comes with Windows 11 and recent Windows 10, but it is not on this PC.\n\nOpen Microsoft's download page?",
                    "LevelCut", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes) OpenExternal(WebView2Download);
                Close(); return;
            }
            catch (Exception x)
            {
                Fail("LevelCut could not start: " + x.Message); return;
            }
            var core = _web.CoreWebView2;
            var s = core.Settings;
            s.AreDefaultContextMenusEnabled = false; s.AreBrowserAcceleratorKeysEnabled = false; s.IsStatusBarEnabled = false; s.IsGeneralAutofillEnabled = false;
            s.IsPasswordAutosaveEnabled = false; s.AreDevToolsEnabled = false; s.IsZoomControlEnabled = false;
            core.AddWebResourceRequestedFilter(Host + "/*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += OnRequest;
            core.NewWindowRequested += (_, a) => a.Handled = true;
            core.NavigationStarting += (_, a) => { if (!a.Uri.StartsWith(Host + "/", StringComparison.Ordinal)) a.Cancel = true; };
            core.DocumentTitleChanged += (_, __) => Text = core.DocumentTitle;
            core.ProcessFailed += (_, a) => { if (a.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited) BeginInvoke(new Action(() => core.Reload())); };
            core.Navigate(Host + "/");
            if (_check != null) await CheckAsync(core);
        }

        private void Fail(string message)
        {
            if (_check != null) { File.WriteAllText(Path.Combine(_check, "error.txt"), message); Close(); return; }
            MessageBox.Show(this, message, "LevelCut", MessageBoxButtons.OK, MessageBoxIcon.Error); Close();
        }

        private async void OnRequest(object sender, CoreWebView2WebResourceRequestedEventArgs e)
        {
            var hold = e.GetDeferral();
            try
            {
                var uri = new Uri(e.Request.Uri);
                ApiReply reply;
                if (uri.AbsolutePath == "/") reply = Page();
                else if (uri.AbsolutePath.StartsWith("/api/", StringComparison.Ordinal) && e.Request.Method == "POST")
                {
                    var m = new MemoryStream();
                    if (e.Request.Content != null) e.Request.Content.CopyTo(m);
                    reply = await Task.Run(() => _api.Handle(uri.AbsolutePath, uri.Query.TrimStart('?'), m.ToArray()));
                }
                else reply = new ApiReply { Status = 404, Type = "text/plain" };
                e.Response = _web.CoreWebView2.Environment.CreateWebResourceResponse(new MemoryStream(reply.Body), reply.Status, reply.Status == 200 ? "OK" : "Error", "Content-Type: " + reply.Type + "\r\nCache-Control: no-store");
            }
            catch (Exception x) when (!IsDisposed)
            {
                e.Response = _web.CoreWebView2.Environment.CreateWebResourceResponse(new MemoryStream(Encoding.UTF8.GetBytes("{\"error\":\"The request failed.\"}")), 500, "Error", "Content-Type: application/json");
                Debug.WriteLine(x);
            }
            catch (ObjectDisposedException) { } // the window closed meanwhile
            finally { hold.Complete(); }
        }

        private static ApiReply Page()
        {
            using var s = typeof(MainForm).Assembly.GetManifestResourceStream("LevelCut.index.html")!;
            using var m = new MemoryStream(); s.CopyTo(m);
            return new ApiReply { Type = "text/html; charset=utf-8", Body = m.ToArray() };
        }

        // ------------------------------------------------------------ IShell: called on worker threads

        private T Ui<T>(Func<T> f) => (T)Invoke(f);

        public string? PickDrawing() => Ui(() =>
        {
            using var d = new OpenFileDialog { Filter = "Drawings (*.dwg;*.dxf)|*.dwg;*.dxf|All files|*.*", Title = "Open drawing" };
            return d.ShowDialog(this) == DialogResult.OK ? d.FileName : null;
        });

        public string? PickSave(string name, string ext) => _check != null ? Path.Combine(_check, "section." + ext) : Ui(() =>
        {
            using var d = new SaveFileDialog { Filter = $"{ext.ToUpperInvariant()} file|*.{ext}", DefaultExt = ext, AddExtension = true, OverwritePrompt = true, FileName = Path.GetFileName(name) };
            var dir = Path.GetDirectoryName(name);
            if (!string.IsNullOrEmpty(dir)) d.InitialDirectory = dir;
            return d.ShowDialog(this) == DialogResult.OK ? d.FileName : null;
        });

        public void Reveal(string path) => Process.Start("explorer.exe", "/select,\"" + path + "\"");
        public string? TakeStartFile() { var f = _start; _start = null; return f; }
        public string StateFolder => Path.Combine(_data, "drawings");
        private static void OpenExternal(string url) { try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch (Exception) { } }

        // ------------------------------------------------------------ the build's own check

        private async Task CheckAsync(CoreWebView2 core)
        {
            Directory.CreateDirectory(_check!);
            var log = new StringBuilder();
            async Task<string> Js(string js) => await core.ExecuteScriptAsync(js);
            async Task<bool> Until(string js, int seconds)
            {
                for (int i = 0; i < seconds * 5; i++) { if (await Js("(()=>{try{return !!(" + js + ")}catch(e){return false}})()") == "true") return true; await Task.Delay(200); }
                log.AppendLine("Timed out waiting for: " + js); return false;
            }
            var ok = await Until("window.ready&&D&&L", 60);
            log.AppendLine("Opened: " + await Js("D&&D.name+', '+items.length+' objects, '+items.filter(i=>i.v).length+' with levels'"));
            if (ok)
            {
                await Js("secs=[{name:'A',pts:[-D.size[0]*.2,-D.size[1]*.38,D.size[0]*.2,D.size[1]*.38]}];act=0;tabs();cut().then(fitScale).then(()=>window.cutDone=true);draw()");
                ok = await Until("window.cutDone&&!cutting&&sec&&sec.ground.length>3&&sec.slabs.length>0", 30);
                await Js("window.made=[];(async()=>{for(const f of ['pdf','dxf','dwg','png','svg','csv']){try{const r=await api('export',{...body(),format:f});made.push(f+' '+r.size)}catch(e){made.push(f+' FAILED '+e.message)}}window.exported=true})()");
                ok &= await Until("window.exported", 60);
                var made = await Js("made.join(', ')"); log.AppendLine("Exported: " + made);
                ok &= !made.Contains("FAILED");
                // Bytes sent from the page, as a dropped file is.
                await Js("api('open?name=dropped.dxf',null,new TextEncoder().encode('nonsense').buffer).catch(e=>window.dropped=e.message)");
                ok &= await Until("window.dropped&&window.dropped.includes('not a DWG')", 10);
                await Task.Delay(500);
            }
            using (var f = File.Create(Path.Combine(_check!, "window.png"))) await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, f);
            log.AppendLine(ok ? "PASSED" : "FAILED");
            File.WriteAllText(Path.Combine(_check!, "check.txt"), log.ToString());
            ExitCode = ok ? 0 : 1;
            Close();
        }
    }
}
