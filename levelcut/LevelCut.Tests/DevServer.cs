using System;
using System.IO;
using System.Net;
using System.Text;
using LevelCut.Core;

namespace LevelCut.Tests
{
    /// <summary>For UI tests only: serves the page from the source folder and answers its calls. Saves go to a folder, without asking.</summary>
    internal sealed class DevServer : IShell
    {
        private readonly string _out;
        private DevServer(string dir) { _out = dir; Directory.CreateDirectory(dir); }
        public string? PickDrawing() => null;
        public string? PickSave(string name, string ext) => Path.Combine(_out, Path.GetFileName(name));
        public void Reveal(string path) => Console.WriteLine("reveal " + path);
        public string? TakeStartFile() => null;
        public string StateFolder => Path.Combine(_out, "state");

        public static void Run(int port, string dir)
        {
            var web = AppDomain.CurrentDomain.BaseDirectory;
            while (!File.Exists(Path.Combine(web, "LevelCut", "web", "index.html"))) web = Path.GetDirectoryName(web) ?? throw new FileNotFoundException("index.html");
            var page = Path.Combine(web, "LevelCut", "web", "index.html");
            var api = new Api(new DevServer(dir));
            var l = new HttpListener(); l.Prefixes.Add($"http://127.0.0.1:{port}/"); l.Start();
            Console.WriteLine("ready");
            while (true)
            {
                var c = l.GetContext();
                try
                {
                    var p = c.Request.Url.AbsolutePath; ApiReply r;
                    if (p.StartsWith("/api/")) { using var m = new MemoryStream(); c.Request.InputStream.CopyTo(m); r = api.Handle(p, c.Request.Url.Query.TrimStart('?'), m.ToArray()); }
                    else if (p == "/") r = new ApiReply { Type = "text/html; charset=utf-8", Body = File.ReadAllBytes(page) };
                    else r = new ApiReply { Status = 404 };
                    c.Response.StatusCode = r.Status; c.Response.ContentType = r.Type; c.Response.ContentLength64 = r.Body.Length;
                    c.Response.OutputStream.Write(r.Body, 0, r.Body.Length); c.Response.Close();
                }
                catch (Exception e) { Console.WriteLine(e.Message); }
            }
        }
    }
}
