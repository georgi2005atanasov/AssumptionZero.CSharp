using AssumptionZero.App;

// Reuse the production closed-loop client. Live trading and database capture are
// deliberately outside this executable's benchmark-only deployment contract.
using var stop = new CancellationTokenSource();
Console.CancelKeyPress += (_, e) => { e.Cancel = true; stop.Cancel(); };
await new ClosedLoopClient().Run(
    Environment.GetEnvironmentVariable("SIM_EXCHANGE_URL") ?? throw new ArgumentException("SIM_EXCHANGE_URL required"),
    Environment.GetEnvironmentVariable("SIM_OUTPUT") ?? throw new ArgumentException("SIM_OUTPUT required"),
    stop.Token);
