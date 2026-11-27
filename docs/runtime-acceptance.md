# Runtime acceptance (Week 2)

How to run and read the Week 2 runtime acceptance suites. The design is in the Version 1 runtime details of `docs/checkpoint-1/architecture-and-contracts.md`. Every setting used here is a test-only placeholder (`status: test-provisional`) until the owner approves a profile.

## Pieces

| Piece | Command | Role |
| --- | --- | --- |
| Trace checker | `python -m fleetmesh.trace_check --pi pi.jsonl --jetson jetson.jsonl [--proxy proxy.jsonl] --expect scenario.json` | Verifies the traces against the contract and writes `check.json`. Exits nonzero on any violation or unmet expectation. A helper `sent_ok` whose Pi `rpc_end` is not OK is counted as `unobserved_send`, not a violation. |
| Fault proxy | `python -m fleetmesh.fault_proxy` | Userspace TCP proxy (modes `pass`, `refuse`, `refuse_window`, `reset_after`, `blackhole`, `delay`). Test-only. |
| Dedup probe | `python -m fleetmesh.dedup_probe` | Timed crafted attempts (identity and payload mutations, cancel-after). Test-only. |
| Scenario catalog | `src/acceptance_scenarios.py` | Data: config overrides, fault plans, proxy and probe scripts, schedules, expectations. |
| Drivers | `python -m fleetmesh.acceptance workstation` and `boards` | Run the catalog and write a run directory under `runs/`. |

Fault injection is inert unless `--allow-fault-injection` is given. Do not use fault plans for E1 to E3 runs.

## Workstation run

```sh
python -m fleetmesh.acceptance workstation [--detector fake|tiny] [--only F1,F2] [--skip-unit]
```

It runs the pip build check, the unit tests, each loopback scenario (helper, optional proxy and requester or probe as separate processes) and the checker. It writes `runs/week2-workstation-<rev>-<UTC>/` with `README.md`, `commands.txt`, `revision.txt`, `digests.txt`, `unit/`, `scenarios/<id>/{config.json,pi.jsonl,jetson.jsonl,proxy.jsonl,check.json,...}` and `summary.json`, and exits nonzero on failure. Every attempt gets a new directory; failed attempts are kept. F17 and F20 have no loopback run (layer W only, named in `summary.json`).

The matched smoke at the Week 2 revision now needs an owner-approved profile (`--config`, status `approved`); the Week 1 smoke commands in `docs/testbed-setup.md` apply only to the Week 1 helper (`c0c22b3`).

## Board run

```sh
python -m fleetmesh.acceptance boards --deployment runs/<private deployment>.json [--only B01,B07]
```

Runs over ssh with no root. The deployment file stays under `runs/` (private). Keys: `kind` (`ssh`, or `stand-in` for a loopback orchestration check), `revision` (exact commit on both boards), `port`, `proxy_port`, `bind`, `pi_ip`, `target_ip`, `connect_allowance_ms`, `config` (profile file), `scale` (multiplier for scenario durations), `pins` (grpcio, grpcio-tools, protobuf), `power_mode`, `power_query`, `firewall_readback`, `dataset` (`manifest`, `sha256`, `observations`), `pi` and `jetson` (`target`, `repo`, `python`, `root`, `workdir`, `key`), optional `repeats`.

Preflight (stops with exit 3 on any failure): exact revision, versions and `proto_sha256` on both boards, CUDA first in the Jetson session providers, the power mode, a firewall readback showing the helper port, and the run-channel reconnect p99 against `connect_allowance_ms`. Each scenario then starts the helper with a fresh run ID, the proxy and the requester or probe on the Pi, writes the stop file, fetches the traces and runs the checker. Repeats are x3 for B07, B10 and B11 and x1 otherwise (proposals pending Q3).

The ssh path is written but has not run against hardware. The `stand-in` kind runs the same driver on loopback for orchestration only; it is not board evidence.

## What the board session still needs

- The approved Q3 profile and run parameters (`config`, `scale`, boundary margin, `connect_allowance_ms`, `F21_PROXY_DELAY_MS`).
- The exact revision deployed on both boards, a CUDA helper (approved pins, 25 W) and the isolated link up.
- The helper-port firewall rule and a readable readback.
- A private deployment file under `runs/`.
- The reconnect probe on the Pi (`python -m fleetmesh.acceptance reconnect-probe --target-ip --port`) and a rerun of B06 and B07 to re-confirm the S0 status codes on Linux.

## Spec mapping

| Scenario | Matrix rows | Specification rows |
| --- | --- | --- |
| F0a to F0c | success per mode | S6 |
| F1, F5, F7a to F7c, F8a, F8b, F9a, F9b | queue, ingress, overflow and bounds | S3, S5 |
| F10a to F10c, F11, F12a, F12b, F16 | UNAVAILABLE, reset, non-retryable, execution failure | S7 |
| F2 to F4, F11, F13 to F16, F18, F21, F22 | attach, expiry, replay, conflict, restart, cross-clock late result | S8 |
| F6a, F6b | cutoff and freshness | S6 |
| F19 | bad input, zero dispatch | S3 |
