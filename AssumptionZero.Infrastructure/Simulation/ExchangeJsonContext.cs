using System.Text.Json.Serialization;

namespace AssumptionZero.Infrastructure.Simulation;

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower)]
[JsonSerializable(typeof(ExchangePacket))]
public partial class ExchangeJsonContext : JsonSerializerContext;
