using System;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace PlanSync.Bridge.Server
{
    /// <summary>Close codes from RFC 6455.</summary>
    public static class CloseCodes
    {
        public const ushort Normal = 1000;
        public const ushort GoingAway = 1001;
        public const ushort ProtocolError = 1002;
        public const ushort UnsupportedData = 1003;
        public const ushort InvalidPayload = 1007;
        public const ushort TooBig = 1009;
    }

    /// <summary>
    /// The server side of one WebSocket connection (RFC 6455): text messages only, fragments joined,
    /// pings answered, client frames must be masked. Sending is serialised so replies and pushed
    /// status events never interleave.
    /// </summary>
    public sealed class WebSocketConnection : IDisposable
    {
        private static readonly UTF8Encoding StrictUtf8 = new UTF8Encoding(false, true);

        private readonly Stream _stream;
        private readonly int _maxMessageBytes;
        private readonly SemaphoreSlim _sendLock = new SemaphoreSlim(1, 1);
        private bool _closeSent;
        private bool _lingerOnClose;

        public WebSocketConnection(Stream stream, int maxMessageBytes)
        {
            _stream = stream;
            _maxMessageBytes = maxMessageBytes;
        }

        public bool IsClosed { get; private set; }

        /// <summary>Returns the next text message, or null once the connection has closed.</summary>
        public async Task<string?> ReceiveTextAsync(CancellationToken ct)
        {
            var message = new MemoryStream();
            var inMessage = false;
            var header = new byte[2];
            var ext = new byte[8];
            var mask = new byte[4];

            while (!IsClosed)
            {
                if (!await ReadExactAsync(header, 2, ct).ConfigureAwait(false)) { IsClosed = true; return null; }
                var fin = (header[0] & 0x80) != 0;
                var rsv = header[0] & 0x70;
                var opcode = header[0] & 0x0F;
                var masked = (header[1] & 0x80) != 0;
                long length = header[1] & 0x7F;

                if (rsv != 0) { await CloseAsync(CloseCodes.ProtocolError, "Extensions are not supported").ConfigureAwait(false); return null; }
                if (!masked) { await CloseAsync(CloseCodes.ProtocolError, "Client frames must be masked").ConfigureAwait(false); return null; }

                if (length == 126)
                {
                    if (!await ReadExactAsync(ext, 2, ct).ConfigureAwait(false)) { IsClosed = true; return null; }
                    length = (ext[0] << 8) | ext[1];
                }
                else if (length == 127)
                {
                    if (!await ReadExactAsync(ext, 8, ct).ConfigureAwait(false)) { IsClosed = true; return null; }
                    length = 0;
                    for (var i = 0; i < 8; i++) length = (length << 8) | ext[i];
                    if (length < 0) { await CloseAsync(CloseCodes.ProtocolError, "Bad length").ConfigureAwait(false); return null; }
                }

                var isControl = opcode >= 0x8;
                if (isControl && (length > 125 || !fin)) { await CloseAsync(CloseCodes.ProtocolError, "Bad control frame").ConfigureAwait(false); return null; }
                if (!isControl && message.Length + length > _maxMessageBytes) { await CloseAsync(CloseCodes.TooBig, "Message too big").ConfigureAwait(false); return null; }

                if (!await ReadExactAsync(mask, 4, ct).ConfigureAwait(false)) { IsClosed = true; return null; }
                var payload = new byte[length];
                if (length > 0 && !await ReadExactAsync(payload, (int)length, ct).ConfigureAwait(false)) { IsClosed = true; return null; }
                for (var i = 0; i < payload.Length; i++) payload[i] ^= mask[i & 3];

                switch (opcode)
                {
                    case 0x0: // continuation
                        if (!inMessage) { await CloseAsync(CloseCodes.ProtocolError, "Unexpected continuation").ConfigureAwait(false); return null; }
                        message.Write(payload, 0, payload.Length);
                        break;
                    case 0x1: // text
                        if (inMessage) { await CloseAsync(CloseCodes.ProtocolError, "Expected continuation").ConfigureAwait(false); return null; }
                        inMessage = true;
                        message.Write(payload, 0, payload.Length);
                        break;
                    case 0x2:
                        await CloseAsync(CloseCodes.UnsupportedData, "Only text messages are supported").ConfigureAwait(false);
                        return null;
                    case 0x8: // close
                        var code = payload.Length >= 2 ? (ushort)((payload[0] << 8) | payload[1]) : CloseCodes.Normal;
                        await CloseAsync(code == 1005 || code == 1006 ? CloseCodes.Normal : code, "", reply: true).ConfigureAwait(false);
                        IsClosed = true;
                        return null;
                    case 0x9: // ping
                        await SendFrameAsync(0xA, payload, ct).ConfigureAwait(false);
                        continue;
                    case 0xA: // pong
                        continue;
                    default:
                        await CloseAsync(CloseCodes.ProtocolError, "Unknown opcode").ConfigureAwait(false);
                        return null;
                }

                if (fin && inMessage)
                {
                    try
                    {
                        return StrictUtf8.GetString(message.GetBuffer(), 0, (int)message.Length);
                    }
                    catch (DecoderFallbackException)
                    {
                        await CloseAsync(CloseCodes.InvalidPayload, "Text is not valid UTF-8").ConfigureAwait(false);
                        return null;
                    }
                }
            }
            return null;
        }

        public Task SendTextAsync(string text, CancellationToken ct) =>
            SendFrameAsync(0x1, Encoding.UTF8.GetBytes(text), ct);

        /// <summary>Sends a Close frame. <paramref name="reply"/> is true when answering the client's own Close.</summary>
        public async Task CloseAsync(ushort code, string reason, bool reply = false)
        {
            if (_closeSent) { IsClosed = true; return; }
            _closeSent = true;
            _lingerOnClose = !reply;
            var r = Encoding.UTF8.GetBytes(reason ?? "");
            if (r.Length > 123) Array.Resize(ref r, 123);
            var payload = new byte[2 + r.Length];
            payload[0] = (byte)(code >> 8);
            payload[1] = (byte)code;
            Buffer.BlockCopy(r, 0, payload, 2, r.Length);
            try { await SendFrameAsync(0x8, payload, CancellationToken.None).ConfigureAwait(false); }
            catch (IOException) { }
            catch (ObjectDisposedException) { }
            IsClosed = true;
        }

        private async Task SendFrameAsync(int opcode, byte[] payload, CancellationToken ct)
        {
            byte[] head;
            if (payload.Length < 126) head = new[] { (byte)(0x80 | opcode), (byte)payload.Length };
            else if (payload.Length <= 0xFFFF) head = new[] { (byte)(0x80 | opcode), (byte)126, (byte)(payload.Length >> 8), (byte)payload.Length };
            else
            {
                head = new byte[10];
                head[0] = (byte)(0x80 | opcode);
                head[1] = 127;
                long len = payload.Length;
                for (var i = 9; i >= 2; i--) { head[i] = (byte)len; len >>= 8; }
            }

            await _sendLock.WaitAsync(ct).ConfigureAwait(false);
            try
            {
                await _stream.WriteAsync(head, 0, head.Length, ct).ConfigureAwait(false);
                if (payload.Length > 0) await _stream.WriteAsync(payload, 0, payload.Length, ct).ConfigureAwait(false);
                await _stream.FlushAsync(ct).ConfigureAwait(false);
            }
            finally
            {
                _sendLock.Release();
            }
        }

        private async Task<bool> ReadExactAsync(byte[] buffer, int count, CancellationToken ct)
        {
            var read = 0;
            while (read < count)
            {
                int n;
                try { n = await _stream.ReadAsync(buffer, read, count - read, ct).ConfigureAwait(false); }
                catch (IOException) { return false; }
                catch (ObjectDisposedException) { return false; }
                if (n == 0) return false;
                read += n;
            }
            return true;
        }

        /// <summary>
        /// After this side started the close (bad or oversized message), reads and discards what the client
        /// still sends, for a short while, before the socket is closed. Closing a socket with unread data makes
        /// Windows send a reset, and the client would then lose the Close frame and its reason code.
        /// </summary>
        public async Task LingerAsync(TimeSpan max, long maxBytes = 16L * 1024 * 1024)
        {
            if (!_lingerOnClose) return;
            var buf = new byte[16 * 1024];
            var until = DateTime.UtcNow + max;
            long total = 0;
            using (var cts = new CancellationTokenSource())
            {
                try
                {
                    while (total < maxBytes)
                    {
                        var left = until - DateTime.UtcNow;
                        if (left <= TimeSpan.Zero) return;
                        // .NET Framework ignores the token on socket reads, so race the read against a timer as well.
                        var read = _stream.ReadAsync(buf, 0, buf.Length, cts.Token);
                        if (await Task.WhenAny(read, Task.Delay(left)).ConfigureAwait(false) != read) { cts.Cancel(); return; }
                        var n = await read.ConfigureAwait(false);
                        if (n == 0) return;
                        total += n;
                    }
                }
                catch (Exception e) when (e is IOException || e is ObjectDisposedException || e is OperationCanceledException || e is NotSupportedException)
                {
                    // Gone already.
                }
            }
        }

        public void Dispose()
        {
            IsClosed = true;
            _stream.Dispose();
            _sendLock.Dispose();
        }
    }
}
