using System;
using System.Collections.Generic;
using System.IO;
using PlanSync.Bridge.Protocol;

namespace PlanSync.Bridge.Server
{
    /// <summary>
    /// Bridge settings. Read from an optional JSON file, for example:
    /// <code>{ "port": 47811, "allowedOrigins": ["https://plansync.example.com"], "allowNullOrigin": false, "autoStart": true }</code>
    /// </summary>
    public sealed class BridgeOptions
    {
        public const int DefaultPort = 47811;
        public const string Path = "/plansync";

        public int Port { get; set; } = DefaultPort;
        public List<string> AllowedOrigins { get; set; } = new List<string>();
        public bool AllowLoopbackOrigins { get; set; } = true;
        public bool AllowNullOrigin { get; set; } = true;
        public bool AllowMissingOrigin { get; set; } = true;
        public bool AutoStart { get; set; }
        public int MaxMessageBytes { get; set; } = 1024 * 1024;
        public int MaxConnections { get; set; } = 8;
        public TimeSpan RequestTimeout { get; set; } = TimeSpan.FromSeconds(30);
        public TimeSpan PairingCodeLifetime { get; set; } = TimeSpan.FromMinutes(10);

        /// <summary>Loads settings; a missing file gives the defaults, a broken one is reported through <paramref name="warn"/>.</summary>
        public static BridgeOptions Load(string path, Action<string>? warn = null)
        {
            var o = new BridgeOptions();
            if (!File.Exists(path)) return o;
            try
            {
                var j = Json.Json.ParseObject(File.ReadAllText(path));
                var port = JsonRead.Number(j, "port", required: false);
                if (port.HasValue)
                {
                    if (port < 1024 || port > 65535 || port != Math.Floor(port.Value)) throw new BridgeException(ErrorCodes.BadRequest, "'port' must be a whole number from 1024 to 65535.");
                    o.Port = (int)port.Value;
                }
                if (j.TryGetValue("allowedOrigins", out var list) && list is List<object?> items)
                    foreach (var item in items)
                        if (item is string s && s.Length > 0) o.AllowedOrigins.Add(s);
                o.AllowLoopbackOrigins = JsonRead.Bool(j, "allowLoopbackOrigins") ?? o.AllowLoopbackOrigins;
                o.AllowNullOrigin = JsonRead.Bool(j, "allowNullOrigin") ?? o.AllowNullOrigin;
                o.AllowMissingOrigin = JsonRead.Bool(j, "allowMissingOrigin") ?? o.AllowMissingOrigin;
                o.AutoStart = JsonRead.Bool(j, "autoStart") ?? o.AutoStart;
                var timeout = JsonRead.Number(j, "requestTimeoutSeconds", required: false);
                if (timeout.HasValue && timeout > 0) o.RequestTimeout = TimeSpan.FromSeconds(timeout.Value);
                var life = JsonRead.Number(j, "pairingCodeMinutes", required: false);
                if (life.HasValue && life > 0) o.PairingCodeLifetime = TimeSpan.FromMinutes(life.Value);
            }
            catch (Exception e)
            {
                warn?.Invoke($"Could not read {path}, using defaults: {e.Message}");
                return new BridgeOptions();
            }
            return o;
        }
    }
}
