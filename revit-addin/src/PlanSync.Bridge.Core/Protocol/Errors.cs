using System;

namespace PlanSync.Bridge.Protocol
{
    /// <summary>Error codes sent to the browser in <c>"code"</c> when <c>"ok": false</c>.</summary>
    public static class ErrorCodes
    {
        public const string NotPaired = "NOT_PAIRED";
        public const string PairingLocked = "PAIRING_LOCKED";
        public const string BadRequest = "BAD_REQUEST";
        public const string NoDocument = "NO_DOCUMENT";
        public const string ReadOnly = "READ_ONLY";
        public const string ViewTypeMissing = "VIEW_TYPE_MISSING";
        public const string TransactionFailed = "TRANSACTION_FAILED";
        public const string NotFound = "NOT_FOUND";
        public const string NotCreatedByBridge = "NOT_CREATED_BY_BRIDGE";
        public const string Timeout = "TIMEOUT";
        public const string Busy = "BUSY";
        public const string Internal = "INTERNAL";
    }

    /// <summary>A failure that is reported to the browser with a code and a readable message.</summary>
    public sealed class BridgeException : Exception
    {
        public string Code { get; }

        public BridgeException(string code, string message) : base(message)
        {
            Code = code;
        }
    }
}
