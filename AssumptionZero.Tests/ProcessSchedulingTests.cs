using AssumptionZero.Infrastructure.Benchmarking;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace AssumptionZero.Tests;

[TestClass]
public class ProcessSchedulingTests
{
    [TestMethod]
    public void TaskStatHandlesParenthesesAndSpacesInThreadName()
    {
        var fields = Enumerable.Range(3, 50).Select(n => n.ToString()).ToArray();
        fields[0] = "S";
        var parsed = ProcessScheduling.ParseStat("321 (worker (pool) 7) " + string.Join(' ', fields));
        Assert.AreEqual("worker (pool) 7", parsed.Name);
        Assert.AreEqual(14L, parsed.User);
        Assert.AreEqual(15L, parsed.System);
        Assert.AreEqual(22L, parsed.Started);
    }
    [TestMethod]
    public void ParsesMainThreadStatusWithoutConfusingVoluntaryAndInvoluntary()
    {
        var parsed = ProcessScheduling.ParseStatus("Name:\ttest\nThreads:\t7\nvoluntary_ctxt_switches:\t123\nnonvoluntary_ctxt_switches:\t45\n");
        Assert.AreEqual(7L, parsed["Threads"]);
        Assert.AreEqual(123L, parsed["voluntary_ctxt_switches"]);
        Assert.AreEqual(45L, parsed["nonvoluntary_ctxt_switches"]);
    }

    [TestMethod]
    public void ProcessCountersIncludeWorkerThreadsAndAdvance()
    {
        if (!OperatingSystem.IsLinux() || IntPtr.Size != 8) return;
        var before = ProcessScheduling.Capture();
        var thread = new Thread(() => { for (int i = 0; i < 20; i++) Thread.Sleep(1); });
        thread.Start(); thread.Join();
        var after = ProcessScheduling.Capture();
        Assert.IsNull(before.Error); Assert.IsNull(after.Error);
        Assert.IsTrue(after.Voluntary > before.Voluntary);
        Assert.IsTrue(after.Involuntary >= before.Involuntary);
        Assert.IsTrue(after.OsThreads > 0);
        Assert.IsTrue(after.CaptureEndNs >= after.CaptureStartNs);
        Assert.IsTrue(after.ClockTicksPerSecond > 0);
        Assert.IsTrue(after.Threads.All(t => t.UserTicks >= 0 && t.SystemTicks >= 0 && t.StartTimeTicks > 0));
    }
}
