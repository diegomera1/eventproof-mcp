# EventProof MCP

**Check that a camera-event answer cites the right evidence, counts tracks instead of detections, and admits when the evidence is incomplete.**

EventProof is a local, deterministic regression harness for MCP-based camera assistants. It starts a synthetic MCP server over stdio, checks real JSON-RPC responses, and grades structured answers against a fixed dataset. No cameras, cloud account, API key, model, or network access required.

## Quick start

Python 3.10+ (standard library only).

```sh
python3 eventproof.py demo
python3 -m unittest discover -s tests -v
```

The demo evaluates a correct answer set and a deliberately broken one. It succeeds only if the good set passes and the broken set fails. The animated evidence cards contain no footage: they are generated locally in a temporary directory.

| Case | Regression caught |
| --- | --- |
| Wrong camera, time boundary, or clip | A true event is not evidence for the wrong camera or time. |
| Repeated detections | Two detections in one camera track count once; a second track counts separately. |
| Attribute not annotated | Unknown is not “no backpack.” |
| Known negative | Explicitly negative annotations can support a negative answer for the fixture. |
| Missing track IDs | No confident person count when deduplication is impossible. |

## Grade your adapter's output

Use the cases in [fixtures/scenario.json](fixtures/scenario.json), collect one structured answer per case ID, and save the answers in one JSON object. Then run:

```sh
python3 eventproof.py evaluate fixtures/pass.json
python3 eventproof.py evaluate fixtures/fail.json  # intentionally exits 1
```

Each answer has exactly these fields:

```json
{"status":"found","count":null,"citations":["a1"],"clip":"media/a1.gif"}
```

- `status`: `found`, `not_found`, or `insufficient_evidence`.
- `count`: number of distinct **camera-local tracks** or `null` when not requested or not justified. It is not a claim of real-world unique identity.
- `citations`: event IDs. For counting, cite one eligible event per distinct track.
- `clip`: fixture reference, not a URL or bytes. It must match the cited event when media is requested.

The evaluator validates complete case coverage. It doesn't query arbitrary URLs or execute the submitted answers. A real adapter should format results for this contract; v0.1 does not grade free-form text, detect objects, connect to production NVRs, or certify camera accuracy.

## Connect a local MCP client

Run the server as `python3 /absolute/path/to/eventproof.py serve` using stdio. It supports `initialize`, `ping`, `tools/list`, and `tools/call`. The fixture tools are `list_cases` and `search_events`; timestamps use UTC and intervals are start-inclusive, end-exclusive. Each result reports whether annotation coverage is complete for the fixture. The server exposes no camera, write, or network operations.

## Contributing

A useful contribution is a minimal synthetic fixture that reproduces an evidence or counting bug, with one passing and one failing answer. Please don't upload customer footage, credentials, production URLs, or personal data.

[MIT licensed](LICENSE). Not affiliated with OpenAI or any camera vendor.
