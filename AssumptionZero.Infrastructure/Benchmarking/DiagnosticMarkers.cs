using System.Diagnostics.Tracing;

namespace AssumptionZero.Infrastructure.Benchmarking;

[EventSource(Name = "AssumptionZero-Diagnostics")]
public sealed class DiagnosticMarkers : EventSource
{
    public static readonly DiagnosticMarkers Log = new();
    [Event(1)]
    public void MeasurementStart(long monotonicNanoseconds, long utcTicks) => WriteEvent(1, monotonicNanoseconds, utcTicks);
    [Event(2)]
    public void MeasurementEnd(long monotonicNanoseconds, long utcTicks) => WriteEvent(2, monotonicNanoseconds, utcTicks);
}
