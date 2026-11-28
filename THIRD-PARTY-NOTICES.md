# Third-party materials

This notice records identified third-party materials. Original project code is
MIT-licensed; see `LICENSE` and `LICENSING.md`. That grant does not license
third-party materials or market recordings.

## Simple Binary Encoding generator

`AssumptionZero.Infrastructure/Sbe/sbe-all-1.40.1.jar` is Simple Binary Encoding
(SBE), version 1.40.1. Its embedded manifest identifies Adaptive Financial
Consulting Limited as the implementation vendor. The upstream project is
[Real Logic Simple Binary Encoding](https://github.com/real-logic/simple-binary-encoding).
The version-specific [upstream licence](https://github.com/real-logic/simple-binary-encoding/blob/1.40.1/LICENSE)
is Apache License 2.0; a verbatim copy is retained in `licenses/Apache-2.0.txt`.

Bundled JAR SHA-256: `63243c9bcd0328e3c77546e5e4122df18c530ba9177b0ed563850c396e398aee`.
The generator is a bundled build tool, distinct from the `sbe-tool` 1.23.1.1
NuGet runtime dependency. NuGet dependencies retain their respective package
licences and notices. This notice is not a complete transitive dependency audit.

## Binance schema and generated codecs

`AssumptionZero.Infrastructure/Sbe/stream_1_0.xml` is the Binance Spot streams
SBE schema, schema ID 1, version 0, semantic version 5.2. Source:
[Binance official schema](https://github.com/binance/binance-spot-api-docs/blob/master/sbe/schemas/stream_1_0.xml).
Local SHA-256: `c282c5ae54c3b33493795d74a28890b3ced3f5d33b4c9a2c2889fee2de3286cc`.
On 28 November 2026 the local schema differed from the retrieved upstream file
only in the `xmlns:mbx` documentation URL. The files in `Sbe/generated-stream`
are marked as generated SBE codecs; `Sbe/generated/fix_sbe` is a separate
existing generated codec set whose exact input-schema provenance still needs
confirmation before packaging that set for a public release.

The upstream documentation root did not expose a LICENSE file in the inspected
listing; its [terms pointer](https://github.com/binance/binance-spot-api-docs/blob/master/PROD-TERMS-OF-USE.md)
refers to Binance product terms. Apache-2.0 was verified for the SBE generator,
not for the Binance schema or market data. Attribution alone does not establish
redistribution permission. Authors must resolve those permissions before a
public archive containing these materials is released.

The historical capture client targets Binance Spot Testnet. The official
[TestNet terms](https://www.binance.com/en/about-legal/terms-testnets) describe
free testing access and incorporate Binance's general terms. This review did
not establish an explicit permission to redistribute a recorded Testnet feed;
it also does not assert that academic redistribution is prohibited.

## Other dependencies and project code

Package references identify other dependencies; their upstream terms continue
to apply. Original AssumptionZero code is MIT-licensed by owner approval on 28 November
2026. See `LICENSE` and `LICENSING.md`; upstream terms remain separate.
