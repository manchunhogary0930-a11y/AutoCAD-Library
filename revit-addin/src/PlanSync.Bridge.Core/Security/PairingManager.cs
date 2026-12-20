using System;
using System.Collections.Generic;
using System.Security.Cryptography;

namespace PlanSync.Bridge.Security
{
    public enum PairOutcome { Paired, WrongCode, Expired, Locked }

    public sealed class PairResult
    {
        public PairOutcome Outcome { get; set; }
        public string? Token { get; set; }
        public TimeSpan RetryAfter { get; set; }
    }

    /// <summary>
    /// One-time pairing between a browser and Revit.
    /// Revit shows a six-digit code; the browser sends it once and gets back a long random token,
    /// which it stores and sends on later connections. Codes expire, and too many wrong guesses
    /// lock pairing for a while and replace the code.
    /// Tokens live only as long as this Revit session.
    /// </summary>
    public sealed class PairingManager
    {
        public const int MaxFailures = 5;

        private readonly object _gate = new object();
        private readonly HashSet<string> _tokens = new HashSet<string>(StringComparer.Ordinal);
        private readonly Func<DateTime> _utcNow;
        private readonly TimeSpan _codeLifetime;
        private readonly TimeSpan _lockout;
        private string _code = "";
        private DateTime _expiresUtc;
        private DateTime _lockedUntilUtc;
        private int _failures;

        /// <summary>Raised when the code changes, so the Revit dialog can show the new one.</summary>
        public event Action<string>? CodeChanged;

        public PairingManager(TimeSpan? codeLifetime = null, TimeSpan? lockout = null, Func<DateTime>? utcNow = null)
        {
            _codeLifetime = codeLifetime ?? TimeSpan.FromMinutes(10);
            _lockout = lockout ?? TimeSpan.FromSeconds(30);
            _utcNow = utcNow ?? (() => DateTime.UtcNow);
            NewCode();
        }

        public string CurrentCode { get { lock (_gate) return _code; } }
        public DateTime CodeExpiresUtc { get { lock (_gate) return _expiresUtc; } }
        public int TokenCount { get { lock (_gate) return _tokens.Count; } }

        /// <summary>Makes a fresh code that is valid for the code lifetime. Existing tokens stay valid.</summary>
        public string NewCode()
        {
            string code;
            lock (_gate)
            {
                _code = code = RandomDigits(6);
                _expiresUtc = _utcNow() + _codeLifetime;
                _failures = 0;
            }
            CodeChanged?.Invoke(code);
            return code;
        }

        /// <summary>Sets a known code; used by the developer host and tests.</summary>
        public void SetCode(string code)
        {
            lock (_gate)
            {
                _code = code;
                _expiresUtc = _utcNow() + _codeLifetime;
                _failures = 0;
            }
            CodeChanged?.Invoke(code);
        }

        public PairResult TryPair(string? code)
        {
            string? rotated = null;
            PairResult result;
            lock (_gate)
            {
                var now = _utcNow();
                if (now < _lockedUntilUtc)
                    return new PairResult { Outcome = PairOutcome.Locked, RetryAfter = _lockedUntilUtc - now };
                if (now > _expiresUtc)
                    return new PairResult { Outcome = PairOutcome.Expired };
                if (code != null && FixedTimeEquals(code.Trim(), _code))
                {
                    var token = RandomToken();
                    _tokens.Add(token);
                    _failures = 0;
                    return new PairResult { Outcome = PairOutcome.Paired, Token = token };
                }
                _failures++;
                result = new PairResult { Outcome = PairOutcome.WrongCode };
                if (_failures >= MaxFailures)
                {
                    _lockedUntilUtc = now + _lockout;
                    _code = rotated = RandomDigits(6);
                    _expiresUtc = now + _codeLifetime;
                    _failures = 0;
                    result = new PairResult { Outcome = PairOutcome.Locked, RetryAfter = _lockout };
                }
            }
            if (rotated != null) CodeChanged?.Invoke(rotated);
            return result;
        }

        public bool IsValidToken(string? token)
        {
            if (string.IsNullOrEmpty(token)) return false;
            lock (_gate) return _tokens.Contains(token!);
        }

        public void RevokeAll()
        {
            lock (_gate) _tokens.Clear();
        }

        private static string RandomDigits(int count)
        {
            var chars = new char[count];
            var buf = new byte[1];
            using (var rng = RandomNumberGenerator.Create())
            {
                for (var i = 0; i < count; i++)
                {
                    // Rejection sampling keeps every digit equally likely.
                    do rng.GetBytes(buf); while (buf[0] >= 250);
                    chars[i] = (char)('0' + buf[0] % 10);
                }
            }
            return new string(chars);
        }

        private static string RandomToken()
        {
            var bytes = new byte[32];
            using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            return Convert.ToBase64String(bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_');
        }

        private static bool FixedTimeEquals(string a, string b)
        {
            if (a.Length != b.Length) return false;
            var diff = 0;
            for (var i = 0; i < a.Length; i++) diff |= a[i] ^ b[i];
            return diff == 0;
        }
    }
}
