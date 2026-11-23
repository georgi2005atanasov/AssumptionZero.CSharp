using System.Diagnostics;
using System.Runtime.InteropServices;

namespace AssumptionZero.Infrastructure;

/// <summary>Host-wide timestamps in nanoseconds, shared with the Rust protocol.</summary>
public static class HostClock
{
    public static long TimestampNanoseconds()
    {
        if (OperatingSystem.IsMacOS())
        {
            // Stopwatch on macOS uses a different clock from CLOCK_MONOTONIC.
            if (MacClockGetTime(6, out Timespec time) != 0)
                throw new InvalidOperationException("CLOCK_MONOTONIC is unavailable.");
            return checked(time.Seconds * 1_000_000_000 + time.Nanoseconds);
        }
        if (!OperatingSystem.IsLinux() && !OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("Benchmark clock supports Linux, macOS and Windows.");
        // Linux Stopwatch uses CLOCK_MONOTONIC; Windows uses the host-wide QPC.
        return NanosecondTime.FromTicks(Stopwatch.GetTimestamp(), Stopwatch.Frequency);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Timespec { public long Seconds; public long Nanoseconds; }

    [DllImport("libSystem.B.dylib", EntryPoint = "clock_gettime")]
    private static extern int MacClockGetTime(int clock, out Timespec time);
}
