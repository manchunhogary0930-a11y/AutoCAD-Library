using System;
using System.Collections.Generic;
using System.Linq;

namespace PlanSync.Bridge.Security
{
    /// <summary>
    /// Decides which web pages may open a connection. Browsers always send an Origin header with a
    /// WebSocket handshake, so a random website is refused here before it can even try a pairing code.
    /// </summary>
    public sealed class OriginPolicy
    {
        private readonly HashSet<string> _exact;

        /// <summary>Allow pages served from this computer (http://localhost:any-port, http://127.0.0.1:any-port).</summary>
        public bool AllowLoopbackOrigins { get; }

        /// <summary>
        /// Allow the "null" origin, which file:// pages send. Sandboxed iframes on any site also send it,
        /// so pairing is still required; turn this off once the web app is served from a real origin.
        /// </summary>
        public bool AllowNullOrigin { get; }

        /// <summary>Allow clients that send no Origin at all (local tools and scripts, never browsers).</summary>
        public bool AllowMissingOrigin { get; }

        public OriginPolicy(IEnumerable<string>? allowedOrigins = null, bool allowLoopbackOrigins = true,
            bool allowNullOrigin = true, bool allowMissingOrigin = true)
        {
            _exact = new HashSet<string>((allowedOrigins ?? Enumerable.Empty<string>()).Select(Normalise),
                StringComparer.OrdinalIgnoreCase);
            AllowLoopbackOrigins = allowLoopbackOrigins;
            AllowNullOrigin = allowNullOrigin;
            AllowMissingOrigin = allowMissingOrigin;
        }

        public bool IsAllowed(string? origin)
        {
            if (string.IsNullOrEmpty(origin)) return AllowMissingOrigin;
            if (origin == "null") return AllowNullOrigin;
            var o = Normalise(origin!);
            if (_exact.Contains(o)) return true;
            if (!AllowLoopbackOrigins) return false;
            if (!Uri.TryCreate(o, UriKind.Absolute, out var uri)) return false;
            if (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps) return false;
            return IsLoopbackHost(uri.Host);
        }

        /// <summary>
        /// Rejects requests whose Host header is not this computer. This blocks DNS-rebinding, where a
        /// website points its own domain name at 127.0.0.1 to look like a local page.
        /// </summary>
        public static bool IsLoopbackHostHeader(string? host)
        {
            if (string.IsNullOrEmpty(host)) return false;
            var h = host!.Trim();
            if (h.StartsWith("[", StringComparison.Ordinal))
            {
                var end = h.IndexOf(']');
                if (end < 0) return false;
                return h.Substring(1, end - 1) == "::1";
            }
            var colon = h.IndexOf(':');
            if (colon >= 0) h = h.Substring(0, colon);
            return IsLoopbackHost(h);
        }

        private static bool IsLoopbackHost(string host) =>
            host.Equals("localhost", StringComparison.OrdinalIgnoreCase) || host == "127.0.0.1" || host == "[::1]" || host == "::1";

        private static string Normalise(string origin) => origin.Trim().TrimEnd('/');
    }
}
