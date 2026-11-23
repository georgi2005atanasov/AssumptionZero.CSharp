using System.Net.WebSockets;
using AssumptionZero.Simulator;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace AssumptionZero.Tests;

[TestClass]
public class RecordingArchiveTests
{
    [TestMethod]
    public void ArchivePreservesIdentityOrderingArrivalTimesAndPayloads()
    {
        string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".azr");
        var recording = new Recording(Guid.NewGuid(), [
            new(1, 17, WebSocketMessageType.Binary, [0, 255, 32]),
            new(2, 123456789, WebSocketMessageType.Text, [65, 66])]);
        try
        {
            RecordingArchive.Write(path, recording);
            var copy = RecordingArchive.Read(path);
            Assert.AreEqual(recording.Id, copy.Id);
            Assert.AreEqual(recording.DurationNanoseconds, copy.DurationNanoseconds);
            Assert.AreEqual(2, copy.Messages.Count);
            for (int i = 0; i < 2; i++)
            {
                Assert.AreEqual(recording.Messages[i].SequenceNumber, copy.Messages[i].SequenceNumber);
                Assert.AreEqual(recording.Messages[i].ElapsedNanoseconds, copy.Messages[i].ElapsedNanoseconds);
                Assert.AreEqual(recording.Messages[i].MessageType, copy.Messages[i].MessageType);
                CollectionAssert.AreEqual(recording.Messages[i].Payload, copy.Messages[i].Payload);
            }
            Assert.AreEqual(1, RecordingArchive.Read(path, 1).Messages.Count);
            Assert.ThrowsException<IOException>(() => RecordingArchive.Write(path, recording));
            byte[] valid = File.ReadAllBytes(path);
            File.WriteAllBytes(path, valid[..^1]);
            Assert.ThrowsException<EndOfStreamException>(() => RecordingArchive.Read(path));
            File.WriteAllBytes(path, [..valid, 0]);
            Assert.ThrowsException<InvalidDataException>(() => RecordingArchive.Read(path));
            valid[0] = 0; File.WriteAllBytes(path, valid);
            Assert.ThrowsException<InvalidDataException>(() => RecordingArchive.Read(path));
        }
        finally { File.Delete(path); }
    }
}
