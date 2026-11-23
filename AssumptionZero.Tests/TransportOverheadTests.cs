using System.Net.WebSockets;
using AssumptionZero.Infrastructure;
using AssumptionZero.Infrastructure.Simulation;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace AssumptionZero.Tests;

[TestClass]
public class TransportOverheadTests
{
    [DataTestMethod]
    [DataRow(100, 16384)]
    [DataRow(40000, 97)]
    [DataRow(2 * 1024 * 1024, 16384)]
    public async Task ReceivePreservesFragmentedPayloadAndOwnsItsOutput(int size, int fragment)
    {
        byte[] payload = Enumerable.Range(0, size).Select(i => (byte)i).ToArray();
        using var socket = new FragmentSocket(payload, fragment);
        byte[] scratch = new byte[16384];
        byte[] result = (await ExchangeProtocol.Receive(socket, default, scratch))!;
        Array.Fill(scratch, (byte)0);
        CollectionAssert.AreEqual(payload, result);
    }

    [TestMethod]
    public async Task ReceiveRejectsOversizedFragmentedMessage()
    {
        using var socket = new FragmentSocket(new byte[2 * 1024 * 1024 + 1], 16384);
        await Assert.ThrowsExceptionAsync<InvalidDataException>(() => ExchangeProtocol.Receive(socket, default));
    }

    [TestMethod]
    public void HostClockUsesNanosecondsAndAdvances()
    {
        long before = HostClock.TimestampNanoseconds();
        Thread.Sleep(20);
        long elapsed = HostClock.TimestampNanoseconds() - before;
        Assert.IsTrue(elapsed >= 10_000_000 && elapsed < 5_000_000_000);
    }

    private sealed class FragmentSocket(byte[] payload, int fragment) : WebSocket
    {
        private int offset;
        public override WebSocketCloseStatus? CloseStatus => null;
        public override string? CloseStatusDescription => null;
        public override WebSocketState State => WebSocketState.Open;
        public override string? SubProtocol => null;
        public override void Abort() { }
        public override void Dispose() { }
        public override Task CloseAsync(WebSocketCloseStatus s, string? d, CancellationToken c) => Task.CompletedTask;
        public override Task CloseOutputAsync(WebSocketCloseStatus s, string? d, CancellationToken c) => Task.CompletedTask;
        public override Task<WebSocketReceiveResult> ReceiveAsync(ArraySegment<byte> b, CancellationToken c) => throw new NotSupportedException();
        public override ValueTask<ValueWebSocketReceiveResult> ReceiveAsync(Memory<byte> b, CancellationToken c = default)
        {
            int n = Math.Min(Math.Min(fragment, b.Length), payload.Length - offset);
            payload.AsMemory(offset, n).CopyTo(b); offset += n;
            return ValueTask.FromResult(new ValueWebSocketReceiveResult(n, WebSocketMessageType.Binary, offset == payload.Length));
        }
        public override Task SendAsync(ArraySegment<byte> b, WebSocketMessageType t, bool e, CancellationToken c) => Task.CompletedTask;
    }
}
