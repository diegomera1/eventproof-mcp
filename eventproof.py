"""EventProof v0.1: deterministic, synthetic evidence regression checks."""
import argparse
import json
import struct
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
VERSION = "0.1.0"
PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def load(path):
    def reject_duplicates(pairs):
        obj = {}
        for key, val in pairs:
            if key in obj:
                raise ValueError(f"duplicate JSON member: {key}")
            obj[key] = val
        return obj
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=reject_duplicates)


def timestamp(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("timestamp must be ISO 8601 with a timezone")
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return date.astimezone(timezone.utc)


def matches(events, camera, start, end):
    begin, finish = timestamp(start), timestamp(end)
    if begin >= finish:
        raise ValueError("start must precede end")
    return [e for e in events if e["camera"] == camera and begin <= timestamp(e["at"]) < finish]


def expected(case, events):
    eligible = matches(events, case["camera"], case["start"], case["end"])
    if case["kind"] == "count":
        if not case["coverage"] or any(not e["track"] for e in eligible):
            return "insufficient_evidence", None, []
        count = len({e["track"] for e in eligible})
        return ("found" if count else "not_found"), count, eligible
    positive = [e for e in eligible if e["attributes"].get("backpack") is True]
    if positive:
        return "found", None, positive
    if case["coverage"] and all(e["attributes"].get("backpack") is False for e in eligible):
        return "not_found", 0, []
    return "insufficient_evidence", None, []


def grade(case, events, answer):
    if not isinstance(answer, dict) or set(answer) != {"status", "count", "citations", "clip"}:
        return "invalid answer fields"
    status, count, eligible = expected(case, events)
    if answer["status"] != status:
        return f"expected status {status}"
    value = answer["count"]
    if (value is not None and (type(value) is not int or value < 0)) or value != count:
        return f"expected count {count!r}"
    citations = answer["citations"]
    if not isinstance(citations, list) or any(not isinstance(i, str) for i in citations):
        return "citations must be a list of event IDs"
    lookup = {e["id"]: e for e in eligible}
    if len(set(citations)) != len(citations) or any(i not in lookup for i in citations):
        return "duplicate citation or evidence outside the camera, time window, or predicate"
    if status == "found" and case["kind"] == "count":
        tracks = [lookup[i]["track"] for i in citations]
        if len(tracks) != count or len(set(tracks)) != count:
            return "cite one event per distinct eligible track"
    elif status == "found" and len(citations) != 1:
        return "cite exactly one eligible observation"
    if answer["clip"] is not None or (case["kind"] == "clip" and status == "found"):
        if case["kind"] != "clip" or status != "found" or answer["clip"] != lookup[citations[0]]["clip"]:
            return "clip does not match the cited event or was not requested"
    return None


def evaluate(scenario, answers):
    expected_ids = {c["id"] for c in scenario["cases"]}
    if not isinstance(answers, dict) or set(answers) != expected_ids:
        return {"_coverage": "answer exactly the fixture case IDs"}
    return {c["id"]: grade(c, scenario["events"], answers[c["id"]]) for c in scenario["cases"]}


def schema(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


TOOLS = [
    {"name": "list_cases", "description": "List synthetic test questions, excluding answers.",
     "inputSchema": schema({}, [])},
    {"name": "search_events", "description": "Read synthetic events by exact camera and time window.",
     "inputSchema": schema({k: {"type": "string"} for k in ("camera", "start", "end")}, ["camera", "start", "end"])},
]


def call_tool(scenario, name, args):
    if name == "list_cases" and not args:
        return {"cases": [{k: v for k, v in c.items() if k != "coverage"} for c in scenario["cases"]]}
    if name == "search_events" and isinstance(args, dict) and set(args) == {"camera", "start", "end"}:
        observations = matches(scenario["events"], **args)
        key = (args["camera"], timestamp(args["start"]), timestamp(args["end"]))
        complete = any(c["coverage"] and (c["camera"], timestamp(c["start"]), timestamp(c["end"])) == key
                       for c in scenario["cases"])
        return {"events": observations, "window_complete": complete, "synthetic": True}
    raise ValueError("unknown tool or invalid arguments")


def rpc(scenario, request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in request:
        return None
    rid, method, params = request["id"], request["method"], request.get("params", {})
    out = {"jsonrpc": "2.0", "id": rid}
    try:
        if not isinstance(params, dict):
            raise ValueError("params must be an object")
        if method == "initialize":
            asked = params.get("protocolVersion")
            result = {"protocolVersion": asked if isinstance(asked, str) and asked in PROTOCOLS else "2025-11-25",
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "eventproof", "version": VERSION}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            try:
                data = call_tool(scenario, params.get("name"), params.get("arguments", {}))
                result = {"content": [{"type": "text", "text": json.dumps(data)}],
                          "structuredContent": data}
            except (TypeError, ValueError) as err:
                result = {"isError": True, "content": [{"type": "text", "text": str(err)}]}
        else:
            return {**out, "error": {"code": -32601, "message": "Method not found"}}
    except ValueError as err:
        return {**out, "error": {"code": -32602, "message": str(err)}}
    return {**out, "result": result}


def serve(scenario):
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            response = rpc(scenario, request)
        if response is not None:
            print(json.dumps(response, separators=(",", ":")), flush=True)


def make_card(path, ordinal):
    """Render two 16x8 synthetic GIF frames with a moving marker and event color."""
    w, h = 16, 8
    gif = bytearray(b"GIF89a" + struct.pack("<HHBBB", w, h, 0x81, 0, 0))
    gif.extend(bytes((16, 25, 39, (ordinal * 31 + 40) % 256, 165, 220, 240, 239, 208, 50, 67, 88)))
    gif.extend(b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00")
    for offset in (0, 4):
        gif.extend(b"\x21\xf9\x04\x00\x32\x00\x00\x00\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0))
        pixels = [1 if y == 0 else 3 if y == 7 else 2 if 2 <= y <= 5 and 3+offset <= x <= 5+offset else 0
                  for y in range(h) for x in range(w)]
        # Clear between pixels: avoids variable-width codes in these tiny cards.
        codes = [code for pixel in pixels for code in (4, pixel)] + [5]
        packed = bytearray()
        acc = bits = 0
        for code in codes:
            acc |= code << bits
            bits += 3
            if bits >= 8:
                packed.append(acc & 255)
                acc >>= 8
                bits -= 8
        if bits:
            packed.append(acc)
        gif.extend(bytes((2, len(packed))) + packed + b"\0")
    path.write_bytes(gif + b";")


def demo(scenario):
    requests = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    for i, case in enumerate(scenario["cases"], 3):
        requests.append({"id": i, "method": "tools/call", "params": {"name": "search_events",
                         "arguments": {k: case[k] for k in ("camera", "start", "end")}}})
    wire = "".join(json.dumps({"jsonrpc": "2.0", **r}) + "\n" for r in requests)
    result = subprocess.run([sys.executable, str(ROOT / "eventproof.py"), "serve"],
                            input=wire, text=True, capture_output=True, timeout=10, check=True)
    responses = [json.loads(row) for row in result.stdout.splitlines()]
    if [r.get("id") for r in responses] != [r["id"] for r in requests if "id" in r]:
        raise ValueError("unexpected MCP response IDs")
    if responses[0]["result"]["protocolVersion"] != "2025-11-25" or responses[1]["result"]["tools"] != TOOLS:
        raise ValueError("MCP initialization or tool discovery failed")
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory) / "media"
        folder.mkdir()
        for ordinal, event in enumerate(scenario["events"]):
            make_card(folder / Path(event["clip"]).name, ordinal)
        for case, response in zip(scenario["cases"], responses[2:]):
            returned = response["result"]["structuredContent"]
            if returned["events"] != matches(scenario["events"], case["camera"], case["start"], case["end"]):
                raise ValueError(f"{case['id']}: camera/time filter disagrees with fixture")
            if returned["window_complete"] != case["coverage"]:
                raise ValueError("unexpected fixture coverage")
            for event in returned["events"]:
                if not (Path(directory) / event["clip"]).is_file():
                    raise ValueError("missing synthetic media")
    good = evaluate(scenario, load(FIXTURES / "pass.json"))
    bad = evaluate(scenario, load(FIXTURES / "fail.json"))
    print(f"MCP stdio: {len(scenario['cases'])} camera queries and evidence cards verified")
    for name in good:
        print(f"{name:10} correct={good[name] or 'PASS'}  broken={bad[name] or 'PASS'}")
    failures = {case for case, issue in bad.items() if issue}
    return int(any(good.values()) or failures != {"camera", "unique", "unknown", "untracked"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve")
    sub.add_parser("demo")
    sub.add_parser("evaluate").add_argument("answers", type=Path)
    args = parser.parse_args()
    try:
        scenario = load(FIXTURES / "scenario.json")
        if args.command == "serve":
            serve(scenario)
            return 0
        if args.command == "demo":
            return demo(scenario)
        results = evaluate(scenario, load(args.answers))
        print(json.dumps({name: issue or "PASS" for name, issue in results.items()}, indent=2))
        return int(any(results.values()))
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        print(f"EventProof: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
