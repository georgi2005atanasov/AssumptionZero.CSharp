namespace AssumptionZero.Infrastructure.Simulation;

public sealed record BalanceSnapshot(string asset, string free, string locked, string reserved);
public sealed record InstrumentSnapshot(string symbol, long inventory, long[] bid, long[] ask,
    bool ready, bool book, bool warm, bool faulted);
public sealed record TradingSnapshot(BalanceSnapshot[] balances, int pending, InstrumentSnapshot[] instruments);
