using System.Runtime.InteropServices;

namespace AssumptionZero.Infrastructure.Benchmarking;

public sealed record ThreadSwitches(int Tid, long Voluntary, long Involuntary);
public sealed record SchedulingSnapshot(long CaptureStartNs, long CaptureEndNs, int? OsThreads,
    long? Voluntary, long? Involuntary, long? MainThreadVoluntary, long? MainThreadInvoluntary,
    ThreadSwitches[] Threads, string Source, string? Error);

public static class ProcessScheduling
{
    public static Dictionary<string, long> ParseStatus(string text) => text.Split('\n')
        .Select(line => line.Split(':', 2)).Where(parts => parts.Length == 2 &&
            parts[0] is "Threads" or "voluntary_ctxt_switches" or "nonvoluntary_ctxt_switches")
        .ToDictionary(parts => parts[0], parts => long.Parse(parts[1].Trim(), System.Globalization.CultureInfo.InvariantCulture));

    public static SchedulingSnapshot Capture()
    {
        long start = HostClock.TimestampNanoseconds();
        if (!OperatingSystem.IsLinux() || IntPtr.Size != 8)
            return new(start, HostClock.TimestampNanoseconds(), null, null, null, null, null, [],
                "unavailable", "Process context-switch telemetry requires 64-bit Linux.");
        try
        {
            var main = ParseStatus(File.ReadAllText("/proc/self/status"));
            var threads = new List<ThreadSwitches>();
            foreach (string path in Directory.EnumerateDirectories("/proc/self/task"))
            {
                try
                {
                    var status = ParseStatus(File.ReadAllText(Path.Combine(path, "status")));
                    threads.Add(new(int.Parse(Path.GetFileName(path)), status["voluntary_ctxt_switches"], status["nonvoluntary_ctxt_switches"]));
                }
                catch (IOException) { /* A thread can exit while /proc is read. */ }
            }
            if (GetUsage(0, out var usage) != 0) throw new IOException("getrusage(RUSAGE_SELF) failed.");
            return new(start, HostClock.TimestampNanoseconds(), checked((int)main["Threads"]),
                usage.Voluntary, usage.Involuntary, main["voluntary_ctxt_switches"], main["nonvoluntary_ctxt_switches"],
                threads.OrderBy(t => t.Tid).ToArray(), "getrusage(RUSAGE_SELF); /proc/self/status; /proc/self/task/*/status", null);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or FormatException or KeyNotFoundException)
        {
            return new(start, HostClock.TimestampNanoseconds(), null, null, null, null, null, [], "unavailable", e.Message);
        }
    }

    // Linux LP64 struct rusage: two timevals followed by fourteen signed longs.
    [StructLayout(LayoutKind.Sequential)]
    private struct Usage
    {
        public long UserSeconds, UserMicros, SystemSeconds, SystemMicros;
        public long MaxRss, Shared, Data, Stack, MinorFaults, MajorFaults, Swaps;
        public long InBlocks, OutBlocks, Sent, Received, Signals, Voluntary, Involuntary;
    }
    [DllImport("libc", EntryPoint = "getrusage", SetLastError = true)]
    private static extern int GetUsage(int who, out Usage usage);
}
