using System.Text.Json.Serialization;
using AssumptionZero.Infrastructure.Benchmarking;
using AssumptionZero.Infrastructure.Simulation;

namespace AssumptionZero.App;

// Explicit report shapes preserve the existing JSON contract without runtime
// reflection. Report construction and serialization remain outside measurement.
internal sealed class ClosedLoopReport
{
    public int schema_version { get; init; }
    public bool classification_enabled { get; init; }
    public int process_id { get; init; }
    public MeasurementWindow measurement_window { get; init; } = null!;
    public RuntimeBoundaries runtime_evidence { get; init; } = null!;
    public bool instrumented { get; init; }
    public string language { get; init; } = "";
    public string mode { get; init; } = "";
    public bool completed { get; init; }
    public long frames { get; init; }
    public long commands { get; init; }
    public long reports { get; init; }
    public long decisions { get; init; }
    public long ready_decisions { get; init; }
    public string trace_hash { get; init; } = "";
    public TradingSnapshot state { get; init; } = null!;
    public long cpu_nanoseconds { get; init; }
    public TradingWork measured_work { get; init; } = null!;
    public TradingWork warmup_work { get; init; } = null!;
    public TradingWork drain_work { get; init; } = null!;
    public TradingWork total_work { get; init; } = null!;
    public string work_scope { get; init; } = "";
    public SchedulingReport scheduling { get; init; } = null!;
    public RuntimeReport runtime { get; init; } = null!;
    public GcReportData gc { get; init; } = null!;
    public SampleBuffers sample_buffers { get; init; } = null!;
    public long resident_bytes { get; init; }
    public string memory_snapshot_phase { get; init; } = "";
    public long allocated_bytes { get; init; }
    public int[] gc_collections { get; init; } = [];
    public long drain_cpu_nanoseconds { get; init; }
    public string drain_cpu_scope { get; init; } = "";
    public long measured_duration_ns { get; init; }
    public long drain_duration_ns { get; init; }
    public double wall_seconds { get; init; }
    public SampleSummary processing_ns { get; init; } = null!;
    public SampleSummary report_application_ns { get; init; } = null!;
    public SampleSummary command_creation_to_response_apply_ns { get; init; } = null!;
    public SampleSummary report_delivery_and_apply_ns { get; init; } = null!;
    public QueueHighWater queue_high_water { get; init; } = null!;
    public ReadinessReport[] readiness { get; init; } = [];
}

internal sealed record MeasurementWindow(long start_monotonic_ns, long end_monotonic_ns, long start_utc_ticks, long end_utc_ticks);
internal sealed record RuntimeBoundaries(RuntimeSnapshot start, RuntimeSnapshot end);
internal sealed record SchedulingReport(SchedulingSnapshot start, SchedulingSnapshot end, long? voluntary,
    long? involuntary, long? main_thread_voluntary, long? main_thread_involuntary, string scope);
internal sealed record RuntimeReport(bool server_gc, string latency_mode_start, string latency_mode_end,
    int processor_count, string framework, string? threadpool_spin_limit, string tcp_nodelay);
internal sealed record SampleBuffers(int frame_capacity, int event_capacity, bool growth_detected);
internal sealed record QueueHighWater(int market, int reports, int outbound);
internal sealed record ReadinessReport(string symbol, long ready, long book_unready, long warming, long signal_fault);
internal sealed record SampleSummary(int count, long p50, long p90, long p99, long p999, long maximum);
internal sealed record GenerationPauses(int? generation, SampleSummary pauses, long total_pause_ns);
internal sealed record PauseInterval(long StartUtcTicks, long EndUtcTicks, int Reason, int? Generation,
    int? Collection, long overlap_ns);
internal sealed record GcReportData(long total_pause_ns, bool event_listener_enabled, int? dropped_pauses,
    long measurement_start_utc_ticks, long measurement_end_utc_ticks, long measurement_start_monotonic_ns,
    long measurement_end_monotonic_ns, int event_delivery_grace_ms, int recorded_pause_count,
    GenerationPauses[] by_generation, PauseInterval[] pauses, string scope);

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower)]
[JsonSerializable(typeof(ClosedLoopReport))]
[JsonSerializable(typeof(bool))]
[JsonSerializable(typeof(int))]
[JsonSerializable(typeof(uint))]
[JsonSerializable(typeof(long))]
[JsonSerializable(typeof(ulong))]
[JsonSerializable(typeof(double))]
[JsonSerializable(typeof(string))]
internal partial class ClosedLoopJsonContext : JsonSerializerContext;
