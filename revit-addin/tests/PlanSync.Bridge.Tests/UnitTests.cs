using System;
using System.Collections.Generic;
using System.IO;
using PlanSync.Bridge.Geometry;
using PlanSync.Bridge.Json;
using PlanSync.Bridge.Protocol;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;
using Xunit;

namespace PlanSync.Bridge.Tests
{
    public class JsonTests
    {
        [Fact]
        public void ParsesNestedValues()
        {
            var o = Json.Json.ParseObject("{\"a\":[1,2.5,-3e2],\"b\":{\"c\":\"x\\\"y\\u00e9\\n\"},\"t\":true,\"n\":null}");
            var a = (List<object?>)o["a"]!;
            Assert.Equal(new object?[] { 1.0, 2.5, -300.0 }, a);
            Assert.Equal("x\"yé\n", ((Dictionary<string, object?>)o["b"]!)["c"]);
            Assert.Equal(true, o["t"]);
            Assert.Null(o["n"]);
        }

        [Fact]
        public void RoundTrips()
        {
            var value = new Dictionary<string, object?>
            {
                ["s"] = "line\u2028sep \"q\" \\ tab\t", ["d"] = 0.1, ["i"] = 451223L, ["l"] = new object?[] { 1, "two", null, false },
            };
            var text = Json.Json.Write(value);
            var back = Json.Json.ParseObject(text);
            Assert.Equal(value["s"], back["s"]);
            Assert.Equal(0.1, back["d"]);
            Assert.Equal(451223.0, back["i"]);
            Assert.DoesNotContain("\u2028", text);
        }

        [Theory]
        [InlineData("{")]
        [InlineData("{\"a\":}")]
        [InlineData("[1,]")]
        [InlineData("01")]
        [InlineData("{\"a\":1} x")]
        [InlineData("\"unterminated")]
        [InlineData("nul")]
        public void RejectsInvalidJson(string text) => Assert.Throws<JsonException>(() => Json.Json.Parse(text));

        [Fact]
        public void RejectsDeepNesting() =>
            Assert.Throws<JsonException>(() => Json.Json.Parse(new string('[', 200) + new string(']', 200)));

        [Fact]
        public void WritesNonFiniteAsNull() => Assert.Equal("[null,null]", Json.Json.Write(new[] { double.NaN, double.PositiveInfinity }));
    }

    public class CameraMathTests
    {
        [Fact]
        public void ConvertsMetresAndMillimetresToFeet()
        {
            Assert.Equal(5.249344, CameraMath.ToFeet(1.6, LengthUnit.Metres), 6);
            Assert.Equal(5.249344, CameraMath.ToFeet(1600, LengthUnit.Millimetres), 6);
            Assert.Equal(3.0, CameraMath.ToFeet(3.0, LengthUnit.Feet));
        }

        [Fact]
        public void UpIsWorldZForLevelCamera()
        {
            var up = CameraMath.PerpendicularUp(new Vec3(1, 1, 0));
            Assert.Equal(0, up.X, 9);
            Assert.Equal(0, up.Y, 9);
            Assert.Equal(1, up.Z, 9);
        }

        [Fact]
        public void UpIsPerpendicularAndPointsUpForTiltedCamera()
        {
            var f = new Vec3(0.94, 0.34, -0.3).Normalized();
            var up = CameraMath.PerpendicularUp(f, new Vec3(0.03, 0.01, 1));
            Assert.Equal(0, f.Dot(up), 9);
            Assert.Equal(1, up.Length, 9);
            Assert.True(up.Z > 0.9);
        }

        [Fact]
        public void StraightDownCameraStillGetsAnUp()
        {
            var up = CameraMath.PerpendicularUp(new Vec3(0, 0, -1));
            Assert.Equal(1, up.Length, 9);
            Assert.Equal(0, up.Z, 9);
        }

        [Fact]
        public void RejectsUnknownUnits() => Assert.Throws<BridgeException>(() => CameraMath.ParseUnit("inches"));
    }

    public class ViewNamingTests
    {
        [Fact]
        public void PicksNextFreeNumber()
        {
            var name = ViewNaming.Next("IM-SAMPLE", "1219", new[] { "IM-SAMPLE-1219-01", "im-sample-1219-02", "Level 1" });
            Assert.Equal("IM-SAMPLE-1219-03", name);
        }

        [Theory]
        [InlineData("IM SAMPLE", "IM-SAMPLE")]
        [InlineData("  a{b}[c]:d  ", "a-b-c-d")]
        [InlineData("", "PLANSYNC")]
        [InlineData("<<>>", "PLANSYNC")]
        public void SanitisesPrefix(string input, string expected) => Assert.Equal(expected, ViewNaming.SanitizePrefix(input));

        [Theory]
        [InlineData("1219", true)]
        [InlineData("0101", true)]
        [InlineData("1301", false)]
        [InlineData("12a9", false)]
        [InlineData("121", false)]
        public void ValidatesDateCode(string code, bool ok) => Assert.Equal(ok, ViewNaming.IsValidDateCode(code));
    }

    public class CreateViewRequestTests
    {
        private static readonly DateTime Now = new DateTime(2026, 12, 19, 10, 0, 0);

        // The exact message the prototype sends.
        private const string Prototype =
            "{\"type\":\"createView\",\"id\":\"req-1\",\"name\":{\"prefix\":\"IM-SAMPLE\",\"date\":\"1219\"}," +
            "\"camera\":{\"eye\":[14.6,1.3,1.6],\"forward\":[-0.7666,0.6409,-0.0699],\"up\":[-0.0537,0.0449,0.9976],\"hfovDeg\":70}," +
            "\"options\":{\"viewTemplate\":\"3D - Presentation\",\"cropToSectionBox\":false}}";

        [Fact]
        public void ParsesPrototypePayload()
        {
            var r = CreateViewRequest.Parse(Json.Json.ParseObject(Prototype), Now);
            Assert.Equal("IM-SAMPLE", r.Prefix);
            Assert.Equal("1219", r.DateCode);
            Assert.Equal(14.6 / 0.3048, r.EyeFeet.X, 6);
            Assert.Equal(1.6 / 0.3048, r.EyeFeet.Z, 6);
            Assert.Equal(1, r.Forward.Length, 9);
            Assert.Equal(0, r.Forward.Dot(r.Up), 9);
            Assert.Equal(70, r.HorizontalFovDeg);
            Assert.Equal("3D - Presentation", r.ViewTemplate);
            Assert.Equal(CoordinateBasis.Internal, r.Basis);
            Assert.Null(r.SectionMinFeet);
        }

        [Fact]
        public void DefaultsDateToToday()
        {
            var r = CreateViewRequest.Parse(Json.Json.ParseObject("{\"camera\":{\"eye\":[0,0,0],\"forward\":[1,0,0]}}"), Now);
            Assert.Equal("1219", r.DateCode);
            Assert.Equal(ViewNaming.DefaultPrefix, r.Prefix);
        }

        [Fact]
        public void ReadsSectionBoxInMillimetres()
        {
            var r = CreateViewRequest.Parse(Json.Json.ParseObject(
                "{\"camera\":{\"units\":\"mm\",\"eye\":[0,0,1600],\"forward\":[1,0,0],\"basis\":\"shared\"}," +
                "\"options\":{\"sectionBox\":{\"min\":[0,0,-200],\"max\":[30000,18000,3400]}}}"), Now);
            Assert.Equal(CoordinateBasis.Shared, r.Basis);
            Assert.Equal(30 / 0.3048, r.SectionMaxFeet!.Value.X, 6);
            Assert.Equal(-0.2 / 0.3048, r.SectionMinFeet!.Value.Z, 6);
        }

        [Fact]
        public void WarnsWhenCropRequestedWithoutBox()
        {
            var r = CreateViewRequest.Parse(Json.Json.ParseObject(
                "{\"camera\":{\"eye\":[0,0,0],\"forward\":[1,0,0]},\"options\":{\"cropToSectionBox\":true}}"), Now);
            Assert.Contains(r.Warnings, w => w.Contains("sectionBox"));
        }

        [Theory]
        [InlineData("{\"camera\":{\"forward\":[1,0,0]}}", "eye")]
        [InlineData("{\"camera\":{\"eye\":[0,0],\"forward\":[1,0,0]}}", "eye")]
        [InlineData("{\"camera\":{\"eye\":[0,0,0],\"forward\":[0,0,0]}}", "forward")]
        [InlineData("{\"camera\":{\"eye\":[0,0,0],\"forward\":[1,0,0],\"hfovDeg\":200}}", "hfovDeg")]
        [InlineData("{\"camera\":{\"eye\":[0,0,0],\"forward\":[1,0,0],\"basis\":\"moon\"}}", "basis")]
        [InlineData("{\"name\":{\"date\":\"9999\"},\"camera\":{\"eye\":[0,0,0],\"forward\":[1,0,0]}}", "date")]
        [InlineData("{\"camera\":{\"eye\":[0,0,0],\"forward\":[1,0,0]},\"options\":{\"sectionBox\":{\"min\":[1,1,1],\"max\":[0,2,2]}}}", "sectionBox")]
        public void RejectsBadRequests(string json, string mention)
        {
            var e = Assert.Throws<BridgeException>(() => CreateViewRequest.Parse(Json.Json.ParseObject(json), Now));
            Assert.Equal(ErrorCodes.BadRequest, e.Code);
            Assert.Contains(mention, e.Message);
        }
    }

    public class OriginPolicyTests
    {
        [Theory]
        [InlineData("http://localhost:5173", true)]
        [InlineData("http://127.0.0.1:8080", true)]
        [InlineData("null", true)]
        [InlineData(null, true)]
        [InlineData("https://plansync.example.com", true)]
        [InlineData("https://plansync.example.com/", true)]
        [InlineData("https://evil.example", false)]
        [InlineData("http://localhost.evil.example", false)]
        [InlineData("ftp://localhost", false)]
        public void DefaultPolicy(string? origin, bool allowed)
        {
            var p = new OriginPolicy(new[] { "https://plansync.example.com" });
            Assert.Equal(allowed, p.IsAllowed(origin));
        }

        [Fact]
        public void StrictPolicyRefusesNullAndLoopback()
        {
            var p = new OriginPolicy(new[] { "https://plansync.example.com" }, allowLoopbackOrigins: false, allowNullOrigin: false, allowMissingOrigin: false);
            Assert.False(p.IsAllowed("null"));
            Assert.False(p.IsAllowed("http://localhost:5173"));
            Assert.False(p.IsAllowed(null));
            Assert.True(p.IsAllowed("https://plansync.example.com"));
        }

        [Theory]
        [InlineData("localhost:47811", true)]
        [InlineData("127.0.0.1:47811", true)]
        [InlineData("[::1]:47811", true)]
        [InlineData("LOCALHOST", true)]
        [InlineData("evil.example:47811", false)]
        [InlineData("127.0.0.1.nip.io", false)]
        [InlineData(null, false)]
        public void HostHeader(string? host, bool ok) => Assert.Equal(ok, OriginPolicy.IsLoopbackHostHeader(host));
    }

    public class PairingTests
    {
        [Fact]
        public void CorrectCodeGivesReusableToken()
        {
            var p = new PairingManager();
            var r = p.TryPair(p.CurrentCode);
            Assert.Equal(PairOutcome.Paired, r.Outcome);
            Assert.True(p.IsValidToken(r.Token));
            Assert.Equal(43, r.Token!.Length);
            Assert.False(p.IsValidToken("nope"));
        }

        [Fact]
        public void CodesAreSixDigits()
        {
            var p = new PairingManager();
            for (var i = 0; i < 50; i++)
                Assert.Matches("^[0-9]{6}$", p.NewCode());
        }

        [Fact]
        public void ExpiredCodeIsRefused()
        {
            var now = new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
            var p = new PairingManager(TimeSpan.FromMinutes(10), utcNow: () => now);
            var code = p.CurrentCode;
            now = now.AddMinutes(11);
            Assert.Equal(PairOutcome.Expired, p.TryPair(code).Outcome);
        }

        [Fact]
        public void TooManyWrongCodesLockAndRotate()
        {
            var now = new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
            var p = new PairingManager(lockout: TimeSpan.FromSeconds(30), utcNow: () => now);
            var original = p.CurrentCode;
            string? announced = null;
            p.CodeChanged += c => announced = c;
            var wrong = original == "000000" ? "111111" : "000000";
            for (var i = 0; i < PairingManager.MaxFailures - 1; i++) Assert.Equal(PairOutcome.WrongCode, p.TryPair(wrong).Outcome);
            Assert.Equal(PairOutcome.Locked, p.TryPair(wrong).Outcome);
            Assert.NotNull(announced);
            Assert.Equal(announced, p.CurrentCode);
            Assert.Equal(PairOutcome.Locked, p.TryPair(p.CurrentCode).Outcome); // even the right code waits
            now = now.AddSeconds(31);
            Assert.Equal(PairOutcome.Paired, p.TryPair(p.CurrentCode).Outcome);
        }

        [Fact]
        public void RevokeAllForgetsBrowsers()
        {
            var p = new PairingManager();
            var t = p.TryPair(p.CurrentCode).Token;
            p.RevokeAll();
            Assert.False(p.IsValidToken(t));
        }
    }

    public class OptionsTests
    {
        [Fact]
        public void LoadsSettingsFile()
        {
            var path = Path.GetTempFileName();
            File.WriteAllText(path, "{\"port\":48000,\"allowedOrigins\":[\"https://a.example\"],\"allowNullOrigin\":false,\"autoStart\":true,\"pairingCodeMinutes\":5}");
            var o = BridgeOptions.Load(path);
            Assert.Equal(48000, o.Port);
            Assert.Equal(new[] { "https://a.example" }, o.AllowedOrigins);
            Assert.False(o.AllowNullOrigin);
            Assert.True(o.AutoStart);
            Assert.Equal(TimeSpan.FromMinutes(5), o.PairingCodeLifetime);
            File.Delete(path);
        }

        [Fact]
        public void BrokenSettingsFallBackToDefaults()
        {
            var path = Path.GetTempFileName();
            File.WriteAllText(path, "{\"port\":80}");
            string? warning = null;
            var o = BridgeOptions.Load(path, w => warning = w);
            Assert.Equal(BridgeOptions.DefaultPort, o.Port);
            Assert.NotNull(warning);
            File.Delete(path);
        }

        [Fact]
        public void MissingFileGivesDefaults() => Assert.Equal(BridgeOptions.DefaultPort, BridgeOptions.Load("/nonexistent/bridge.json").Port);
    }
}
