using AssumptionZero.Infrastructure.Benchmarking;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace AssumptionZero.Tests;

[TestClass]
public class ProcessSchedulingTests
{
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
    }
}
