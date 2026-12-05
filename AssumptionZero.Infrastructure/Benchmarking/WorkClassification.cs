namespace AssumptionZero.Infrastructure.Benchmarking;

public readonly record struct FrameWork(long Decisions, long Commands)
{
    public string Class => Commands > 0 ? "command" : Decisions > 0 ? "decision_no_command" : "no_decision";
}
public readonly record struct ReportWork(string Kind, int Status, int BalanceEntries, int BalanceCallbacks,
    int DistinctRuntimeRecipients, bool Duplicate);
