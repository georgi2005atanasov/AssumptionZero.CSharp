using System.Text.Json;
using Microsoft.Diagnostics.Tracing;

if (args.Length != 3) throw new ArgumentException("trace.nettrace client.json audit.json required");
var client = JsonDocument.Parse(File.ReadAllText(args[1])).RootElement;
var window = client.GetProperty("measurement_window");
long start = window.GetProperty("start_utc_ticks").GetInt64(), end = window.GetProperty("end_utc_ticks").GetInt64();
var all = new Dictionary<string, long>();
var measured = new Dictionary<string, long>();
var markers = new List<object>();
var runtimeSettings = new List<object>();
var optimizationTiers = new Dictionary<string, long>();
int starts = 0, ends = 0;
using var source = new EventPipeEventSource(args[0]);
// Dynamic.All subscribes to EventPipe metadata, including our measurement markers.
source.Dynamic.All += data =>
{
    string key = data.ProviderName + "/" + data.EventName;
    all[key] = all.GetValueOrDefault(key) + 1;
    if (data.TimeStamp.ToUniversalTime().Ticks >= start && data.TimeStamp.ToUniversalTime().Ticks <= end)
        measured[key] = measured.GetValueOrDefault(key) + 1;
    if (data.ProviderName == "Microsoft-Windows-DotNETRuntime")
    {
        if (runtimeSettings.Count < 100 && (data.EventName == "Runtime/Start" || data.EventName.Contains("Settings")))
            runtimeSettings.Add(new { data.EventName, payload = data.PayloadNames.ToDictionary(n => n, n => data.PayloadByName(n)?.ToString()) });
        if (data.PayloadNames.Contains("OptimizationTier"))
        {
            string tier = data.PayloadByName("OptimizationTier")?.ToString() ?? "unknown";
            optimizationTiers[tier] = optimizationTiers.GetValueOrDefault(tier) + 1;
        }
    }
    if (data.ProviderName != "AssumptionZero-Diagnostics") return;
    var payload = data.PayloadNames.ToDictionary(name => name, name => data.PayloadByName(name)?.ToString());
    markers.Add(new { data.EventName, id = (int)data.ID, data.ProcessID, data.ThreadID,
        utc = data.TimeStamp.ToUniversalTime(), relative_milliseconds = data.TimeStampRelativeMSec, payload });
    if ((int)data.ID == 1)
    {
        starts++;
        if (long.Parse(payload["monotonicNanoseconds"]!) != window.GetProperty("start_monotonic_ns").GetInt64())
            throw new InvalidDataException("Start marker disagrees with client report");
    }
    if ((int)data.ID == 2)
    {
        ends++;
        if (long.Parse(payload["monotonicNanoseconds"]!) != window.GetProperty("end_monotonic_ns").GetInt64())
            throw new InvalidDataException("End marker disagrees with client report");
    }
};
source.Process();
File.WriteAllText(args[2], JsonSerializer.Serialize(new {
    status = starts == 1 && ends == 1 ? "markers_verified" : "markers_missing", lost_events = source.EventsLost, markers,
    runtime_configuration_events = runtimeSettings, method_event_optimization_tiers = optimizationTiers,
    whole_process_event_counts = all, measured_window_event_counts = measured,
    scope = "EventPipe event counts and sampled thread time; not CPU attribution percentages. Window filtering uses the client's UTC boundaries; monotonic marker payloads are verified."
}, new JsonSerializerOptions { WriteIndented = true }));
if (starts != 1 || ends != 1) throw new InvalidDataException($"Expected one marker per boundary, found {starts}/{ends}");
if (source.EventsLost != 0) throw new InvalidDataException("EventPipe reported lost events; preserve this trace as incomplete");
