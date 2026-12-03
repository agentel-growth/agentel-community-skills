---
name: checkpoint-loop
description: Plan an agent task with explicit outcomes, completion checks, safe stops, and recoverable handoffs, or validate the recorded fields of an existing handoff checkpoint. Use for planning or reviewing resumable agent work.
---

# Checkpoint Loop

Ask for the intended outcome, constraints, effects, and any approval policy that applies to the proposed work. Express these as a JSON request. Use [the valid planning example](scripts/fixtures/valid.json) for the input shape.

```sh
python3 scripts/checkpoint_loop.py request.json
```

On `ready`, return the plan, approval gates, completion tests, and handoff fields to the operator. On `safe_stop`, report the reason code and missing or unresolved facts. A planning call exits 0 for either outcome when it can read the JSON. Check the JSON status.

To review an existing checkpoint packet, use [the checkpoint example](scripts/fixtures/checkpoint-valid.json).

```sh
python3 scripts/checkpoint_loop.py --validate-checkpoint checkpoint.json
```

The validator returns exit 0 for `ok`, 1 for an invalid packet, and 2 for an unreadable JSON input. Report each finding and the evidence the next operator needs. An `ok` result confirms the structural checks. Actual authority, control of the attestation channel, artifact provenance, and whether a recheck deadline has passed require separate evidence.

The bundled CLI uses the Python standard library and reads only the supplied JSON file or standard input. It prints results and performs no network access or file writes. Run the included tests with `python3 -B -m unittest discover -s scripts -p 'test_*.py'`.
