using System.Runtime.InteropServices;

namespace AssumptionZero.Infrastructure.Benchmarking;

public sealed record ThreadSwitches(int Tid, long Voluntary, long Involuntary,
    string Name, long UserTicks, long SystemTicks, long StartTimeTicks);
public sealed record SchedulingSnapshot(long CaptureStartNs, long CaptureEndNs, int? OsThreads,
    long? Voluntary, long? Involuntary, long? MainThreadVoluntary, long? MainThreadInvoluntary,
    ThreadSwitches[] Threads, string Source, string? Error,
    long? ClockTicksPerSecond = null, int[]? UnreadableThreadIds = null);

public static class ProcessScheduling
{
    // comm can itself contain spaces and parentheses. Field 3 starts after the last ')'.
    public static (string Name, long User, long System, long Started) ParseStat(string text)
    {
        int first = text.IndexOf('('), last = text.LastIndexOf(')');
        if (first < 0 || last <= first) throw new FormatException("Invalid /proc task stat.");
        var fields = text[(last + 1)..].Split(' ', StringSplitOptions.RemoveEmptyEntries);
        return (text[(first + 1)..last], long.Parse(fields[11]), long.Parse(fields[12]), long.Parse(fields[19]));
    }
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
            var unreadable = new List<int>();
            foreach (string path in Directory.EnumerateDirectories("/proc/self/task"))
            {
                try
                {
                    var status = ParseStatus(File.ReadAllText(Path.Combine(path, "status")));
                    var stat = ParseStat(File.ReadAllText(Path.Combine(path, "stat")));
                    threads.Add(new(int.Parse(Path.GetFileName(path)), status["voluntary_ctxt_switches"], status["nonvoluntary_ctxt_switches"],
                        stat.Name, stat.User, stat.System, stat.Started));
                }
                catch (IOException) { unreadable.Add(int.Parse(Path.GetFileName(path))); }
            }
            if (GetUsage(0, out var usage) != 0) throw new IOException("getrusage(RUSAGE_SELF) failed.");
            return new(start, HostClock.TimestampNanoseconds(), checked((int)main["Threads"]),
                usage.Voluntary, usage.Involuntary, main["voluntary_ctxt_switches"], main["nonvoluntary_ctxt_switches"],
                threads.OrderBy(t => t.Tid).ToArray(), "getrusage(RUSAGE_SELF); /proc/self/status; /proc/self/task/*/{status,stat}", null,
                Sysconf(2), unreadable.ToArray());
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
    [DllImport("libc", EntryPoint = "sysconf")]
    private static extern long Sysconf(int name);
}
