using System.Diagnostics.Tracing;

namespace AssumptionZero.Infrastructure.Benchmarking;

public sealed class GcPauseListener : EventListener
{
    private readonly List<GcPause> pauses = new(4096);
    private long pendingStart;
    private int pendingReason;
    private int? pendingGeneration, pendingCollection, backgroundCollection;
    public int DroppedPauses { get; private set; }

    public IReadOnlyList<GcPause> Pauses
    {
        get
        {
            lock (pauses) return pauses.ToArray();
        }
    }

    protected override void OnEventSourceCreated(EventSource source)
    {
        if (source.Name == "Microsoft-Windows-DotNETRuntime")
            EnableEvents(source, EventLevel.Informational, (EventKeywords)1);
    }

    protected override void OnEventWritten(EventWrittenEventArgs e)
    {
        if (pauses is null) return;
        if (e.EventId == 1 && e.Payload?.Count >= 4)
        {
            lock (pauses)
            {
                int count = Convert.ToInt32(e.Payload[0]), depth = Convert.ToInt32(e.Payload[1]);
                if (Convert.ToInt32(e.Payload[3]) == 1) backgroundCollection = count;
                if (pendingStart > 0) { pendingGeneration = depth; pendingCollection = count; }
            }
        }
        else if (e.EventId == 2 && e.Payload?.Count >= 1)
        {
            lock (pauses)
                if (backgroundCollection == Convert.ToInt32(e.Payload[0])) backgroundCollection = null;
        }
        else if (e.EventId == 9)
        {
            int reason = e.Payload?.Count > 0 ? Convert.ToInt32(e.Payload[0]) : -1;
            if (reason is not (1 or 6)) return;
            lock (pauses)
            {
                pendingStart = e.TimeStamp.ToUniversalTime().Ticks;
                pendingReason = reason;
                pendingGeneration = reason == 6 && backgroundCollection.HasValue ? 2 : null;
                pendingCollection = reason == 6 ? backgroundCollection : null;
            }
        }
        else if (e.EventId == 3)
        {
            lock (pauses)
            {
                long end = e.TimeStamp.ToUniversalTime().Ticks;
                if (pendingStart > 0 && end >= pendingStart)
                {
                    if (pauses.Count < 4096)
                        pauses.Add(new(pendingStart, end, pendingReason, pendingGeneration, pendingCollection));
                    else DroppedPauses++;
                }
                pendingStart = 0;
            }
        }
    }
}
