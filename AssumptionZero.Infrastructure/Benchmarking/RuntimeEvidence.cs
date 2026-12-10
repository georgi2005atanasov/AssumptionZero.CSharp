using System.Diagnostics;
using System.Reflection;
using System.Runtime;
using System.Runtime.InteropServices;
using System.Runtime.CompilerServices;

namespace AssumptionZero.Infrastructure.Benchmarking;

/// <summary>Observed runtime facts and requested switches; missing internal values stay null.</summary>
public static class RuntimeEvidence
{
    public static RuntimeSnapshot Capture()
    {
        string[] names = ["TieredCompilation", "TieredPGO", "ReadyToRun", "gcConcurrent", "gcServer",
            "ThreadPool_UnfairSemaphoreSpinLimit", "ThreadPool_UseWindowsThreadPool"];
        object? Read(FieldInfo? field)
        {
            try { return field?.GetValue(null); }
            catch { return null; }
        }
        var threadPoolFields = RuntimeFeature.IsDynamicCodeSupported ? typeof(ThreadPool).GetFields(BindingFlags.Static | BindingFlags.NonPublic)
            .Where(f => f.Name.Contains("UseWindowsThreadPool", StringComparison.Ordinal))
            .ToDictionary(f => f.Name, Read) : new Dictionary<string, object?>();
        string? status = OperatingSystem.IsLinux() ? File.ReadAllText("/proc/self/status") : null;
        return new RuntimeSnapshot
        {
            captured_monotonic_ns = HostClock.TimestampNanoseconds(), process_id = Environment.ProcessId,
            framework = RuntimeInformation.FrameworkDescription, processor_count = Environment.ProcessorCount,
            dynamic_code_supported = RuntimeFeature.IsDynamicCodeSupported,
            dynamic_code_compiled = RuntimeFeature.IsDynamicCodeCompiled,
            server_gc = GCSettings.IsServerGC, latency_mode = GCSettings.LatencyMode.ToString(),
            gc_configuration = GC.GetConfigurationVariables(), threadpool_internal_fields = threadPoolFields,
            threadpool_thread_count = ThreadPool.ThreadCount,
            stopwatch_frequency = Stopwatch.Frequency, stopwatch_high_resolution = Stopwatch.IsHighResolution,
            affinity_list = status?.Split('\n').FirstOrDefault(s => s.StartsWith("Cpus_allowed_list:"))?.Split(':')[1].Trim(),
            requested_environment = names.SelectMany(n => new[] { "DOTNET_" + n, "COMPlus_" + n })
                .ToDictionary(n => n, Environment.GetEnvironmentVariable),
            app_context = names.ToDictionary(n => n, n => AppContext.GetData("System.Runtime." + n)?.ToString()),
            tiering_pgo_readytorun_scope = "Requested overrides and runtimeconfig are retained; null is not an observed effective default. Profiling supplies JIT events separately."
        };
    }
}

public sealed class RuntimeSnapshot
{
    public long captured_monotonic_ns { get; init; }
    public int process_id { get; init; }
    public string framework { get; init; } = "";
    public int processor_count { get; init; }
    public bool dynamic_code_supported { get; init; }
    public bool dynamic_code_compiled { get; init; }
    public bool server_gc { get; init; }
    public string latency_mode { get; init; } = "";
    public IReadOnlyDictionary<string, object> gc_configuration { get; init; } = new Dictionary<string, object>();
    public Dictionary<string, object?> threadpool_internal_fields { get; init; } = new();
    public int threadpool_thread_count { get; init; }
    public long stopwatch_frequency { get; init; }
    public bool stopwatch_high_resolution { get; init; }
    public string? affinity_list { get; init; }
    public Dictionary<string, string?> requested_environment { get; init; } = new();
    public Dictionary<string, string?> app_context { get; init; } = new();
    public string tiering_pgo_readytorun_scope { get; init; } = "";
}
