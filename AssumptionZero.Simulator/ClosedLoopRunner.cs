using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;
using AssumptionZero.Infrastructure.Simulation;
using static AssumptionZero.Infrastructure.Simulation.ExchangeProtocol;
namespace AssumptionZero.Simulator;

public static class ClosedLoopRunner
{
    public static async Task<int> Run(string[] args, CancellationToken ct)
    {
        var o = new Dictionary<string, string>();
        for (int i = 0; i < args.Length; i++)
        { if (!args[i].StartsWith("--") || i + 1 == args.Length || !o.TryAdd(args[i], args[++i])) throw new ArgumentException("Options must be unique --name value pairs."); }
        string[] known = ["--max-messages", "--repetitions", "--target-duration-seconds", "--rust-root", "--out", "--recording", "--recording-file", "--csharp-app", "--rust-app", "--language", "--scenario", "--app-cpus", "--check-only", "--threadpool-spin-limit", "--baseline-repetitions", "--first-language", "--client-wrapper", "--validation-repetitions"];
        if (o.Keys.Except(known).Any()) throw new ArgumentException("Unknown option: " + o.Keys.Except(known).First());
        if (o.TryGetValue("--scenario", out var scenario) && scenario is not ("mixed" or "rest")) throw new ArgumentException("Scenario must be mixed or rest.");
        if (o.TryGetValue("--check-only", out var check) && check is not ("true" or "false")) throw new ArgumentException("check-only must be true or false.");
        if (o.ContainsKey("--recording-file") && o.ContainsKey("--recording")) throw new ArgumentException("Choose --recording-file or --recording.");
        if (o.ContainsKey("--app-cpus") && !OperatingSystem.IsLinux()) throw new PlatformNotSupportedException("CPU pinning through this runner is Linux-only; omit --app-cpus on other systems.");
        if (o.TryGetValue("--threadpool-spin-limit", out var spinLimit) && (!int.TryParse(spinLimit, out int spins) || spins < 0 || spins > short.MaxValue)) throw new ArgumentException("Invalid threadpool spin limit.");
        string Get(string k, string value) => o.GetValueOrDefault(k, value);
        int count = int.Parse(Get("--max-messages", "500000")), reps = int.Parse(Get("--repetitions", "5")); double seconds = double.Parse(Get("--target-duration-seconds", "600"), System.Globalization.CultureInfo.InvariantCulture);
        int baselineReps = int.Parse(Get("--baseline-repetitions", "5"));
        int validationReps = int.Parse(Get("--validation-repetitions", "2"));
        if (validationReps is < 0 or > 2 || (Get("--check-only", "false") == "true" && validationReps == 0))
            throw new ArgumentException("validation-repetitions must be 0, 1 or 2; check-only requires validation.");
        if (baselineReps < 0 || count < 100 || reps < 1 || seconds <= 0 || !double.IsFinite(seconds)) throw new ArgumentException("Invalid workload parameters.");
        string root = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../.."));
        string rustRoot = Get("--rust-root", Environment.GetEnvironmentVariable("RUST_ROOT") ?? Path.GetFullPath(Path.Combine(root, "../assumption-zero")));
        string output = Path.GetFullPath(Get("--out", Path.Combine(root, "benchmark-results", DateTime.UtcNow.ToString("yyyyMMddTHHmmssZ") + "-closed-loop-" + Guid.NewGuid().ToString("N")[..6])));
        if (Directory.Exists(output) && Directory.EnumerateFileSystemEntries(output).Any()) throw new IOException("Output directory must be empty.");
        Directory.CreateDirectory(output); Console.WriteLine($"Results: {output}");
        var recording = o.TryGetValue("--recording-file", out var recordingFile) ? RecordingArchive.Read(recordingFile, count) :
            Get("--recording", "fc401a92-7803-486e-8940-5db1eebc790c") == "demo" ? DemoRecording.Create() : await new RecordingRepository(Environment.GetEnvironmentVariable("PG_CONNECTION") ?? AssumptionZero.AppDefaults.ConnectionString).LoadAsync(Guid.Parse(Get("--recording", "fc401a92-7803-486e-8940-5db1eebc790c")), ct, count);
        if (recording.Messages.Count < count) throw new InvalidDataException($"Requested {count} messages but recording has {recording.Messages.Count}.");
        if (recording.Messages.Count > count) recording = new(recording.Id, recording.Messages.Take(count));
        if (recording.DurationNanoseconds <= 0) throw new InvalidDataException("Recording must span positive elapsed time.");
        var symbols = JsonSerializer.Deserialize<string[]>(await File.ReadAllTextAsync(Path.Combine(rustRoot, "src/symbols.json"), ct))!;
        string csharp = Get("--csharp-app", Path.Combine(root, "AssumptionZero.App/bin/Release/net10.0/AssumptionZero.App.dll"));
        string rust = Get("--rust-app", Path.Combine(rustRoot, "target/release/assumption-zero" + (OperatingSystem.IsWindows() ? ".exe" : "")));
        var languages = Get("--language", "both") == "both" ? new[] { "CSharp", "Rust" } : new[] { Get("--language", "CSharp") };
        if (languages.Any(l => l is not ("CSharp" or "Rust"))) throw new ArgumentException("Language must be CSharp, Rust, or both.");
        if (Get("--first-language", "CSharp") is not ("CSharp" or "Rust")) throw new ArgumentException("first-language must be CSharp or Rust.");
        if (languages.Length == 2 && Get("--first-language", "CSharp") == "Rust") Array.Reverse(languages);
        var artifacts = new List<object>(); var measuredRuns = new Dictionary<(string, string), JsonElement>(); string? referenceTrace = null, referenceState = null;
        async Task<JsonElement> Once(string language, string mode, string label)
        {
            var manifest = ClosedLoopSession.Manifest(recording, symbols, mode, Get("--scenario", "mixed"));
            var session = new ClosedLoopSession(recording, manifest, seconds); await using var app = session.Create(); await app.StartAsync(ct);
            string url = app.Urls.Single().Replace("http://", "ws://"), file = Path.Combine(output, $"{label}-{language}.json");
            string dotnet = Environment.GetEnvironmentVariable("DOTNET_HOST_PATH") ?? "dotnet";
            var cmd = language == "CSharp"
                ? (Path.GetExtension(csharp).Equals(".dll", StringComparison.OrdinalIgnoreCase)
                    ? new List<string> { dotnet, csharp } : new List<string> { csharp })
                : new List<string> { rust };
            if (o.TryGetValue("--app-cpus", out var cpus)) cmd.InsertRange(0, new[] { "taskset", "--cpu-list", cpus });
            if (o.TryGetValue("--client-wrapper", out var wrapper)) cmd.Insert(0, wrapper);
            var info = new ProcessStartInfo(cmd[0]) { RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false }; foreach (var a in cmd.Skip(1)) info.ArgumentList.Add(a);
            // The CLI is decimal; .NET's COMPlus/DOTNET numeric switches use hex.
            if (language == "CSharp" && spinLimit is not null)
                info.Environment["DOTNET_ThreadPool_UnfairSemaphoreSpinLimit"] = int.Parse(spinLimit).ToString("x", System.Globalization.CultureInfo.InvariantCulture);
            info.Environment["SIM_MEASURE"] = label.StartsWith("baseline-") || mode == "deterministic" ? "false" : "true";
            info.Environment["EXECUTION_MODE"] = "SimulatedExchange"; info.Environment["SIM_EXCHANGE_URL"] = url; info.Environment["SIM_OUTPUT"] = file;
            info.Environment["AZ_CLIENT_LANGUAGE"] = language;
            await File.WriteAllTextAsync(file + ".launch.json", JsonSerializer.Serialize(new {
                command = cmd, language, mode, label, utc = DateTime.UtcNow,
                environment = info.Environment.Where(p => p.Key.StartsWith("SIM_") || p.Key.StartsWith("AZ_") ||
                    p.Key.StartsWith("DOTNET_") || p.Key.StartsWith("COMPlus_")).ToDictionary(p => p.Key, p => p.Value)
            }, Json), ct);
            using var child = new Process { StartInfo = info }; child.Start(); var stdout = child.StandardOutput.ReadToEndAsync(ct); var stderr = child.StandardError.ReadToEndAsync(ct);
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct); timeout.CancelAfter(TimeSpan.FromSeconds(mode == "deterministic" ? Math.Max(180, recording.Messages.Count / 100.0) : seconds * 3 + 60));
            try
            {
                var serving = session.Run(timeout.Token); var exiting = child.WaitForExitAsync(timeout.Token);
                if (await Task.WhenAny(serving, exiting) == exiting && child.ExitCode != 0) { await timeout.CancelAsync(); try { await serving; } catch { } throw new InvalidOperationException($"{language} exited {child.ExitCode}: {await stderr}"); }
                await serving; await exiting;
                string errors = await stderr; await File.WriteAllTextAsync(Path.Combine(output, $"{label}-{language}.log"), (await stdout) + errors, ct);
                if (child.ExitCode != 0) throw new InvalidOperationException($"{language} exited {child.ExitCode}: {errors}");
                var result = JsonDocument.Parse(await File.ReadAllTextAsync(file, ct)).RootElement.Clone();
                if (result.GetProperty("frames").GetInt64() != count || !result.GetProperty("completed").GetBoolean()) throw new InvalidDataException("Incomplete client workload.");
                if (result.GetProperty("schema_version").GetInt32() < 2) throw new InvalidDataException("Client lacks review-correction telemetry (schema 2 required).");
                if (result.GetProperty("sample_buffers").GetProperty("growth_detected").GetBoolean()) throw new InvalidDataException("Timing sample buffers grew during measurement; increase reserved capacity before accepting a campaign.");
                if (OperatingSystem.IsLinux() && (result.GetProperty("scheduling").GetProperty("start").GetProperty("error").ValueKind != JsonValueKind.Null || result.GetProperty("scheduling").GetProperty("end").GetProperty("error").ValueKind != JsonValueKind.Null)) throw new InvalidDataException("Missing process scheduling telemetry.");
                if (language == "CSharp" && result.GetProperty("gc").GetProperty("dropped_pauses") is { ValueKind: JsonValueKind.Number } dropped && dropped.GetInt32() != 0) throw new InvalidDataException("GC pause buffer overflow.");
                measuredRuns[(label, language)] = result;
                string trace = result.GetProperty("trace_hash").GetString()!, state = Canonical(result.GetProperty("state"));
                if (mode == "deterministic")
                {
                    referenceTrace ??= trace; referenceState ??= state;
                    if (trace != referenceTrace || state != referenceState) throw new InvalidDataException($"{language} deterministic trace/state mismatch; inspect {file}.");
                }
                var expected = session.Exchange.Snapshot(); var balances = result.GetProperty("state").GetProperty("balances");
                for (int i = 0; i < expected.Length; i++)
                    if (balances[i].GetProperty("free").GetString() != expected[i].Free || balances[i].GetProperty("locked").GetString() != expected[i].Locked || balances[i].GetProperty("reserved").GetString() != "0") throw new InvalidDataException("Client/exchange ledger mismatch.");
                if (result.GetProperty("reports").GetInt64() != session.Exchange.Sequence || session.Exchange.OpenOrders != 0) throw new InvalidDataException("Unsettled exchange session.");
                var work = result.GetProperty("total_work");
                if (work.GetProperty("accepted").GetInt64() != session.Exchange.Accepted ||
                    work.GetProperty("fills").GetInt64() != session.Exchange.Fills ||
                    work.GetProperty("rejected").GetInt64() != session.Exchange.Rejected ||
                    work.GetProperty("cancels").GetInt64() != session.Exchange.Cancels)
                    throw new InvalidDataException("Client event counters disagree with exchange counters.");
                var lateness = session.SenderLateness.Order().ToArray();
                var details = new { manifest, accepted = session.Exchange.Accepted, rejected = session.Exchange.Rejected, fills = session.Exchange.Fills, cancels = session.Exchange.Cancels, fees = Money(session.Exchange.Fees), sender_lateness_p99_ns = lateness.Length == 0 ? 0 : lateness[(int)Math.Ceiling(lateness.Length * .99) - 1] };
                await File.WriteAllTextAsync(Path.Combine(output, $"{label}-{language}-exchange.json"), JsonSerializer.Serialize(details, Json), ct);
                artifacts.Add(new { language, mode, label, file = Path.GetFileName(file), trace_hash = trace, commands = result.GetProperty("commands").GetInt64(), reports = session.Exchange.Sequence });
                Console.WriteLine($"{label} {language}: {count} frames, {session.Exchange.Accepted} accepted, {session.Exchange.Fills} fills, reconciled."); return result;
            }
            catch
            {
                if (!child.HasExited) child.Kill(true); await child.WaitForExitAsync(CancellationToken.None);
                string error = await stderr; await File.WriteAllTextAsync(file + ".error.log", (await stdout) + error, CancellationToken.None); throw;
            }
            finally { await app.StopAsync(CancellationToken.None); }
        }
        if (validationReps >= 1) foreach (var language in languages) await Once(language, "deterministic", "correctness");
        if (validationReps >= 2) foreach (var language in languages.Reverse()) await Once(language, "deterministic", "repeat-correctness");
        if (Get("--check-only", "false") != "true")
        {
            for (int n = 1; n <= baselineReps; n++) foreach (var language in n % 2 == 1 ? languages : languages.Reverse()) await Once(language, "async", $"baseline-{n}");
            for (int n = 1; n <= reps; n++) foreach (var language in n % 2 == 1 ? languages : languages.Reverse()) await Once(language, "async", $"run-{n}");
        }
        var coverage = recording.Messages.GroupBy(m => ClosedLoopSession.Metadata(m.Payload).Symbol).ToDictionary(g => g.Key, g => g.LongCount());
        var summary = new
        {
            schema_version = 2,
            kind = "controlled_synthetic_closed_loop",
            recording_id = recording.Id,
            messages = count,
            target_seconds = seconds,
            warmup_messages = count / 10,
            baseline_repetitions = baselineReps,
            validation_repetitions = validationReps,
            requested_threadpool_spin_limit = spinLimit,
            first_language = languages[0],
            client_affinity = o.GetValueOrDefault("--app-cpus"),
            simulator_sha256 = Hash(File.ReadAllBytes(typeof(ClosedLoopRunner).Assembly.Location)),
            simulator_revision = Environment.GetEnvironmentVariable("SIM_SOURCE_REVISION"),
            measured_messages = count - count / 10,
            coverage = symbols.Select(s => new { symbol = s, frames = coverage.GetValueOrDefault(s) }).ToArray(),
            synthetic_delay = new { ack = 0, partial = 2, full = 4, deterministic_units = "replay frames", async_units = "milliseconds" },
            dataset_sha256 = DatasetHash(recording),
            csharp_sha256 = File.Exists(csharp) ? Hash(File.ReadAllBytes(csharp)) : null,
            rust_sha256 = File.Exists(rust) ? Hash(File.ReadAllBytes(rust)) : null,
            exact_deterministic_equivalence = languages.Length == 2 && validationReps > 0,
            performance_ratios_published = false,
            interpretation = "Synthetic execution mechanics, not historical fills. Asynchronous workloads may diverge; compare counts and readiness before resource/latency conclusions.",
            paired_measured_work_differences = Enumerable.Range(1, reps)
                .Where(n => measuredRuns.ContainsKey(($"run-{n}", "CSharp")) && measuredRuns.ContainsKey(($"run-{n}", "Rust")))
                .Select(n => new { pair = n, direction = "Rust minus CSharp", values =
                    measuredRuns[($"run-{n}", "Rust")].GetProperty("measured_work").EnumerateObject().ToDictionary(p => p.Name,
                        p => p.Value.GetInt64() - measuredRuns[($"run-{n}", "CSharp")].GetProperty("measured_work").GetProperty(p.Name).GetInt64()) }).ToArray(),
            runs = artifacts
        };
        await File.WriteAllTextAsync(Path.Combine(output, "closed-loop-comparison.json"), JsonSerializer.Serialize(summary, new JsonSerializerOptions(Json) { WriteIndented = true }), ct);
        Console.WriteLine($"Complete. Return this results directory: {output}"); return 0;
    }
    private static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    private static string Canonical(JsonElement element)
    {
        object? ConvertElement(JsonElement e) => e.ValueKind switch
        {
            JsonValueKind.Object => e.EnumerateObject().OrderBy(x => x.Name).ToDictionary(x => x.Name, x => ConvertElement(x.Value)),
            JsonValueKind.Array => e.EnumerateArray().Select(ConvertElement).ToArray(),
            JsonValueKind.String => e.GetString(),
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            JsonValueKind.Number => e.GetDecimal(),
            _ => null
        };
        return JsonSerializer.Serialize(ConvertElement(element));
    }
    private static string DatasetHash(Recording r)
    { using var h = IncrementalHash.CreateHash(HashAlgorithmName.SHA256); foreach (var m in r.Messages) { h.AppendData(BitConverter.GetBytes(m.SequenceNumber)); h.AppendData(BitConverter.GetBytes(m.ElapsedNanoseconds)); h.AppendData(m.Payload); } return Convert.ToHexString(h.GetHashAndReset()).ToLowerInvariant(); }
}
