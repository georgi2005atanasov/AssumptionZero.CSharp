using System.Diagnostics;
using System.Reflection;
using System.Runtime;
using System.Runtime.InteropServices;

namespace AssumptionZero.Infrastructure.Benchmarking;

/// <summary>Observed runtime facts and requested switches; missing internal values stay null.</summary>
public static class RuntimeEvidence
{
    public static object Capture()
    {
        string[] names = ["TieredCompilation", "TieredPGO", "ReadyToRun", "gcConcurrent", "gcServer",
            "ThreadPool_UnfairSemaphoreSpinLimit", "ThreadPool_UseWindowsThreadPool"];
        object? Read(FieldInfo? field)
        {
            try { return field?.GetValue(null); }
            catch { return null; }
        }
        var threadPoolFields = typeof(ThreadPool).GetFields(BindingFlags.Static | BindingFlags.NonPublic)
            .Where(f => f.Name.Contains("UseWindowsThreadPool", StringComparison.Ordinal))
            .ToDictionary(f => f.Name, Read);
        string? status = OperatingSystem.IsLinux() ? File.ReadAllText("/proc/self/status") : null;
        return new
        {
            captured_monotonic_ns = HostClock.TimestampNanoseconds(), process_id = Environment.ProcessId,
            framework = RuntimeInformation.FrameworkDescription, processor_count = Environment.ProcessorCount,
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
