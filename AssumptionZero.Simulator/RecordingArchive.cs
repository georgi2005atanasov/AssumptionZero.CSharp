using System.Net.WebSockets;

namespace AssumptionZero.Simulator;

/// <summary>Portable replay data, preserving sequence, arrival time and payload bytes.</summary>
public static class RecordingArchive
{
    private const int Magic = 0x31525a41; // AZR1, little endian

    public static void Write(string path, Recording recording)
    {
        using var writer = new BinaryWriter(new FileStream(path, FileMode.CreateNew));
        writer.Write(Magic);
        writer.Write(recording.Id.ToByteArray());
        writer.Write(recording.Messages.Count);
        foreach (var row in recording.Messages)
        {
            writer.Write(row.SequenceNumber); writer.Write(row.ElapsedNanoseconds);
            writer.Write((int)row.MessageType); writer.Write(row.Payload.Length); writer.Write(row.Payload);
        }
    }

    public static Recording Read(string path, int? maxMessages = null)
    {
        if (maxMessages is <= 0) throw new ArgumentOutOfRangeException(nameof(maxMessages));
        using var reader = new BinaryReader(File.OpenRead(path));
        if (reader.ReadInt32() != Magic) throw new InvalidDataException("Unsupported recording archive.");
        byte[] id = reader.ReadBytes(16);
        if (id.Length != 16) throw new EndOfStreamException();
        int count = reader.ReadInt32();
        if (count <= 0 || count > (reader.BaseStream.Length - reader.BaseStream.Position) / 24)
            throw new InvalidDataException("Invalid archive frame count.");
        var rows = new List<ReplayMessage>();
        for (int i = 0; i < count; i++)
        {
            long sequence = reader.ReadInt64(), time = reader.ReadInt64();
            var type = (WebSocketMessageType)reader.ReadInt32(); int length = reader.ReadInt32();
            if (length < 0 || length > 1024 * 1024) throw new InvalidDataException("Invalid archived payload length.");
            byte[] payload = reader.ReadBytes(length);
            if (payload.Length != length) throw new EndOfStreamException();
            rows.Add(new(sequence, time, type, payload));
        }
        if (reader.BaseStream.Position != reader.BaseStream.Length) throw new InvalidDataException("Trailing archive data.");
        var full = new Recording(new Guid(id), rows);
        return maxMessages is { } limit ? new(full.Id, full.Messages.Take(limit)) : full;
    }
}
