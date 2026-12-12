# Third-party provenance for the publication archive

Original AssumptionZero software and analysis scripts use the MIT licence in
[LICENSE](LICENSE). The detailed inventory is in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

The Binance Spot SBE stream schema is
`AssumptionZero.Infrastructure/Sbe/stream_1_0.xml` (schema 1, version 0,
semantic version 5.2). Its SHA-256 is
`c282c5ae54c3b33493795d74a28890b3ced3f5d33b4c9a2c2889fee2de3286cc`.
Source: <https://github.com/binance/binance-spot-api-docs/blob/master/sbe/schemas/stream_1_0.xml>.
Binance's terms remain separate; this notice does not relicense its schema or
market recordings under MIT or Apache-2.0.

The bundled `sbe-all-1.40.1.jar` generator is from Real Logic Simple Binary
Encoding and is Apache-2.0 licensed. Its SHA-256 is
`63243c9bcd0328e3c77546e5e4122df18c530ba9177b0ed563850c396e398aee`.
The licence text is retained in [licenses/Apache-2.0.txt](licenses/Apache-2.0.txt).
The generator licence is distinct from the Binance input-schema terms.

The publication supplement excludes original Binance Spot Testnet payloads and
instead supplies frame hashes. It preserves measured source revisions and their
original manifests; adding these notices does not change the measured revisions.
