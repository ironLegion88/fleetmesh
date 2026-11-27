# Runtime acceptance (Week 2)

How to run and read the Week 2 runtime acceptance suites. The design is in the Version 1 runtime details of `docs/checkpoint-1/architecture-and-contracts.md`. Every setting used here is a test-only placeholder (`status: test-provisional`) until the owner approves a profile.

## Pieces

| Piece | Command | Role |
| --- | --- | --- |
| Trace checker | `python -m fleetmesh.trace_check --pi pi.jsonl --jetson jetson.jsonl [--proxy proxy.jsonl] --expect scenario.json` | Verifies the traces against the contract and writes `check.json`. Exits nonzero on any violation or unmet expectation. A helper `sent_ok` whose Pi `rpc_end` is not OK is counted as `unobserved_send`, not a violation, but a scenario that does not expect one (`unobserved_send` in its expectation, default 0) fails. Also checks the dispatch time below E and the retry fit `caller_wait_ns > remote_estimate_ns`. |
| Fault proxy | `python -m fleetmesh.fault_proxy` | Userspace TCP proxy (modes `pass`, `refuse`, `refuse_window`, `reset_after`, `blackhole`, `delay`). Test-only. |
| Dedup probe | `python -m fleetmesh.dedup_probe` | Timed crafted attempts (identity and payload mutations, cancel-after). Test-only. |
| Scenario catalog | `src/acceptance_scenarios.py` | Data: config overrides, fault plans, proxy and probe scripts, schedules, expectations. |
| Drivers | `python -m fleetmesh.acceptance workstation` and `boards` | Run the catalog and write a run directory under `runs/`. |

Fault injection is inert unless `--allow-fault-injection` is given. Do not use fault plans for E1 to E3 runs.

## Workstation run

```sh
python -m fleetmesh.acceptance workstation [--detector fake|tiny] [--only F1,F2] [--skip-unit]
```

It runs the pip build check, the unit tests, each loopback scenario (helper, optional proxy and requester or probe as separate processes) and the checker. It writes `runs/week2-workstation-<rev>-<UTC>/` with `README.md`, `commands.txt`, `revision.txt`, `digests.txt`, `unit/`, `scenarios/<id>/{config.json,pi.jsonl,jetson.jsonl,proxy.jsonl,check.json,...}` and `summary.json`, and exits nonzero on failure. Every attempt gets a new directory; failed attempts are kept. F17 and F20 have no loopback run (layer W only, named in `summary.json`). The summary also carries the B01 comparison (`b01_comparison`) and `not_run`. With `--detector tiny` the driver first starts the helper once, measures its service time and warms both models, as the board preflight does.

The matched smoke at the Week 2 revision now needs an owner-approved profile (`--config`, status `approved`); the Week 1 smoke commands in `docs/testbed-setup.md` apply only to the Week 1 helper (`c0c22b3`).

## Board run

```sh
python -m fleetmesh.acceptance boards --deployment runs/<private deployment>.json            # the CORE set (default)
python -m fleetmesh.acceptance boards --deployment runs/<private deployment>.json --full     # every scenario
python -m fleetmesh.acceptance boards --deployment runs/<private deployment>.json --only B01,F21
```

Runs over ssh with no root. The deployment file stays under `runs/` (private). Keys: `kind` (`ssh`, or `stand-in` for a loopback orchestration check), `revision` (exact commit on both boards), `port`, `proxy_port`, `bind`, `pi_ip`, `target_ip`, `connect_allowance_ms`, `config` (profile file, a byte-exact copy of the approved profile), `scale` (multiplier for scenario durations), `pins` (grpcio, grpcio-tools, protobuf), `power_mode`, `power_query`, `firewall_readback`, `manifest_sha256`, `dataset` (`manifest`, `sha256`, `observations`), `pi` and `jetson` (`target`, `repo`, `python`, `root`, `workdir`, `key`), optional `archive_sha256` (checked against the stamp), optional `stamp` per board (path of its `REVISION` file), optional `repeats` (per board ID, overrides the defaults) and `warmup_calls` (default 3). No profile value is hardcoded in the driver: deadlines, estimates, limits and `connect_allowance_ms` come from the profile and deployment files.

- `manifest_sha256` is the helper's model manifest digest (the `model_manifest_sha256` its `run_start` reports). The probe and the F19 manifest step send it as the model identity; without it every probe request is refused `MODEL_NOT_ALLOWED`. Preflight fails if it is missing or differs from what the live helper reports.
- The dataset must list observation IDs 1, 2 and 3 (schedules and probes use them). The over-pixel image for F19 is not a dataset image: the driver generates a solid-colour JPEG a few pixels over `shared.max_pixels` (`overpixel.jpg` in the run directory, sha256 in `digests.txt` under `test-input/`), ships it to the Pi, and the probe serves it as observation 4 (`--extra-image 4=<path>`).

### Preflight

Preflight stops with exit 3 on any failure. The checks use values collected from the boards, not assumed ones:

- exact revision, versions and `proto_sha256` on both boards. The revision comes from the board's `REVISION` stamp (lines `commit`, `archive_sha256`, `proto_sha256`, written at deploy from the verified archive next to the extracted source: `<repo>/REVISION`, `<repo>/../source/REVISION` or the deployment's `stamp`), falling back to `git rev-parse HEAD` when there is no stamp. A stamp's proto digest must equal the installed one and its archive digest the deployment's `archive_sha256`; with neither stamp nor git preflight fails with a clear message;
- a live helper start on the Jetson (fresh run ID, warmed up): the session providers, read from its `run_start`, must start with CUDA, and its model manifest must equal `manifest_sha256`;
- the power mode and a firewall readback showing the helper port;
- the run-channel reconnect probe from the Pi (`reconnect-probe`, 20 connects): p99 must not exceed `connect_allowance_ms`;
- the Pi handoff probe (`overshoot-probe`, the P2 gate): 50 real `call_attempt` timeouts of 100 ms over a gRPC run channel to a local fault proxy in `blackhole` mode, each made from a pool thread and followed by a semaphore wake-up of a worker thread as the requester wakes its local worker. The sample is the worker's lateness against the Pi deadline (library overshoot plus wake-up). The p99 must not exceed the profile's `handoff_estimate_ms`; the JSON also reports `rpc_overshoot_p99_ms` and `wakeup_p99_ms`;
- five sequential probe requests: the p50 of the helper's `work_end.service_ns` is the measured service time (`service_ms_p50`; a missing value fails preflight).

A failed bound goes back to the owner; the driver does not rescale.

### Timing on a real detector

The catalog's `service_ms` is the fake detector's sleep. On boards the driver tops each request up to `service_ms` (scaled by `scale`) with an `after_inference_delay` of `service_ms` minus the measured service, merged with the scenario's own stretches, so F7, F9b, F11, F13 and F21 keep their timing premises. F21's `before_send_delay` is derived, not a catalog literal (`derive_late_send`): with proxy delay d, deadline D and service s (the larger of the catalog `service_ms` and the measured service), it is D - d/2 - s, so the send lands d/2 after the Pi deadline and d/2 before the helper waiter deadline (w = d + D). Setup raises (and the scenario fails before anything starts) when either distance is below the scenario's `late_send.margin_ms` (100, scaled), and the derived values are written to `late-send.json` in the scenario directory. At the approved d = 300 and D = 600 the margins are 150 ms each side. Scenarios with no `service_ms` run at the real service. The helper starts with `--warmup` on the first dataset image and the Pi requester warms its local model (`--warmup`) before the schedule. Fault injection is enabled only on scenarios that need a fault, a proxy or padding.

### Connect timeout

The profile's `connect_timeout_ms` (5000) is the requester's startup wait for the channel to become ready. A refusal scenario whose window is shorter than that wait would see the channel become ready when the window ends, attempt 1 would succeed and no retry would happen. F10a, F10b and F10c therefore override `connect_timeout_ms` to 100 (F10a's override adds a twelfth derived config hash to the eleven in the profile package; recompute it from the approved file plus the catalog). No other scenario's timing depends on the base connect timeout.

### Fault proxy placement

The proxy runs on the Pi next to the client and listens only on 127.0.0.1. The client dials `127.0.0.1:<proxy_port>`, and the proxy forwards to the helper at `target_ip:port` from `pi_ip`. A proxy scenario whose proxy trace has no `fault` event (the client bypassed the proxy) fails.

### Run hygiene

Each helper, proxy and client records its remote PID in `<out>.pid`. When a scenario fails or times out, the driver signals the remote process (and its group) by that file instead of only killing the local ssh client, and the helper server sets `grpc.so_reuseport=0` so a leftover helper makes the next bind fail rather than share the port. Traces are fetched for failed scenarios as well. The closed-run file is checked before the detector is built.

### CORE set (the default, about 92 minutes)

`F0a, F0b, F0c` (B01 matched smoke, with the 1e-3 comparison), `F10a` (retry after refused connect), `F10b` (tight profile: no retry, feasible fallback), `F11` (reset after admission, the retry attaches), `F12a` (timeout on a slow helper, then the local fallback), `F13` (duplicate attach), `F14` (replay, and retry after E), `F5` (expiry at entry), `F7a` (queue-overflow refusal), `F21` (cross-clock late result) and `F18` (run gate: same-run restart refused, old run `RUN_NOT_ACTIVE`, closed-run file). The reconnect and handoff probes run in preflight. Core runs each scenario once unless the deployment's `repeats` says otherwise: 13 scenario runs and about 16 helper starts (F18 starts three, the preflight one more). F12a was added because `handoff_estimate_ms` (25 ms) is provisional and only F12a validates it end to end (its fallback placement minus the library deadline must be at most 25 ms); it adds about 2 minutes (one helper start plus a 5 s workstation scenario; the requester waits out the 1500 ms deadline).

The full B01 to B17 suite is optional: 31 scenarios, 41 runs at the default repeats (x3 for B07, B10 and B11), 43 with `repeats: {"B16": 3}`, about 44 helper starts. It is the Milestone 2 exit evidence but does not fit the core session. Whatever a run does not execute is listed under `not_run` in `summary.json` and in the run README as not run, never as passed, so a core run supports no claim about the other scenarios.

### B01 comparison

The Week 2 requester records the committed detections in `app_terminal.winner_detections`. After the scenarios, the driver compares F0a (Pi local) with F0b (helper remote) by schedule index: the detections of a frame match one-to-one by class and nearest box, in any order (the CPU and CUDA runs may order equal scores differently), with score and box coordinates within 1e-3 (`COMPARE_ATOL`). It writes `b01-compare.json` and `b01_comparison` in `summary.json`. A failed comparison fails the run; if either scenario was not run it is reported as `not run`.

The ssh path ran on the boards at `ef30efa` (see Board results below). The `stand-in` kind runs the same driver on loopback for orchestration only; it is not board evidence.

## Board results (ef30efa, 2026-11-27)

Run `week2-direct-ef30efa-20261127T025722Z` (driver output, ignored under `runs/`), deployment and preflight evidence in `week2-board-ef30efa-20261127T023824Z/`. Deployed runtime: `ef30efa3e3480cfe0a888d5ba79d0280c94ea3ee` (archive sha256 `a4311683...`) on both boards, new venvs under `~/fleetmesh-w2/ef30efa/`. The driver and preflight ran at the worktree commit `8a81d35` (`d66a2c3` plus the fix below); only workstation-side code differs from the deployed runtime. Profile: the approved test-only package (`week2-test-profile.json`, sha256 `67f8d791...`), scale 1, `connect_allowance_ms` 10, B16 x3. Result: **PASS**, 15 scenario runs, 0 checker violations, one expected `unobserved_send` per F21 run. The whole CORE run took about 20 minutes, far under the 92 minute estimate.

| Scenario | Result | Notes |
| --- | --- | --- |
| F0a, F0b, F0c | pass | B01 smoke: Pi local, remote and remote-fallback all succeeded 3 of 3. Cross-provider comparison (Pi CPU against Jetson CUDA) passed at 1e-3, max absolute difference 2.5e-4 over 3 pairs. |
| F10a | pass | Attempt 1 `UNAVAILABLE` (library, 0.4 ms) on the refused connect, attempt 2 `OK`. |
| F10b | pass | Tight profile: attempt 1 `UNAVAILABLE`, no retry, local fallback, SUCCESS 593 ms before C. |
| F11 | pass | Reset after admission: attempt 1 `UNAVAILABLE`, attempt 2 `OK` with disposition `ATTACHED`. |
| F12a | pass | Slow helper: `DEADLINE_EXCEEDED`, local fallback, SUCCESS 40.4 ms before C. The Planner's known risk (about 1 percent `LATE_DEADLINE`, fallback start 147 ms before C against a 141 ms local maximum) did not materialize in this single run. |
| F13 | pass | Duplicate: attempt 2 `ATTACHED`. |
| F14 | pass | Replay: attempt 2 `REPLAYED`, retry after E is `DEADLINE_EXCEEDED` (application). |
| F5 | pass | Expiry at entry. |
| F7a | pass | Overflow: `RESOURCE_EXHAUSTED` on two requests, two executed. |
| F21 | pass x3 | Late result: every run `REMOTE_FAILED`, margins 150 ms either side (`late-send.json`), one `unobserved_send`. |
| F18 | pass | Same-run restart refused (`FAILED_PRECONDITION`), old run `RUN_NOT_ACTIVE`, closed-run file checked. |

Not run (no evidence from this run, not passed): F1, F2, F3, F4, F6a, F6b, F7b, F7c, F8a, F8b, F9a, F9b, F10c, F12b, F15, F16, F19, F22. A single run of F12a does not validate the 25 ms handoff estimate statistically.

Preflight measurements against the profile: reconnect p99 5.40 ms (allowance 10 ms, p50 1.25 ms, n 20); handoff overshoot p99 3.11 ms (profile `handoff_estimate_ms` 25 ms, n 50, wake-up p99 0.09 ms); helper service p50 49.1 ms; session providers CUDA then CPU; power mode 25 W before and after; helper manifest digest equal to the deployment value.

S0 re-confirmed on Linux: every failure surfaces as `UNAVAILABLE` (F10a refused connect, F10b, F11 reset) and attempt 2 reaches the helper (`OK` and `ATTACHED`).

### Remaining 18 scenarios (same revision, same session day)

Run `week2-direct-ef30efa-20261127T030448Z` (evidence beside the deployment in `week2-board-ef30efa-20261127T023824Z/`): the 18 scenarios the CORE run did not cover, on the deployed `ef30efa` with the same approved test-only profile and the catalog repeat rules (B10 scenarios F2, F3 and F4 three times each, F1 and the rest once). Driver at `8a81d35` with no further code changes. Result: **PASS**, 24 runs, 0 checker violations, 0 `unobserved_send`. Preflight repeated: reconnect p99 5.10 ms (allowance 10), handoff overshoot p99 3.17 ms (25), service p50 51.7 ms, CUDA first, 25 W.

Pass: F1, F2, F3, F4, F6a, F6b, F7b, F7c, F8a, F8b, F9a, F9b, F10c, F12b, F15, F16, F19, F22. Fail: none. Not run in this run: the 13 CORE scenarios, which ran in `week2-direct-ef30efa-20261127T025722Z`. Together the two runs cover all 31 catalog scenarios on the boards (31 of 31). The CORE run ran F11 (B07) and F14 (B11) once, whereas the full-suite repeat rule is three each, so the 43-run Milestone 2 schedule has not been completed. Every value is still test-provisional. A single pass per scenario shows that the contract paths work on hardware; it does not measure the tails of the margins.

Cleanup after this run: `fm-w2-acc` rules removed, no helper, proxy or listener left, power mode 25 W, `~/.ssh/config` restored and its checksum verified.

### Repeat schedule completed (cumulative runs by scenario)

The approved schedule is B07, B10, B11 and B16 three times each and everything else once (43 runs for the 31 scenarios). The CORE and remaining-18 runs left two gaps, F11 (B07) and F14 (B11), which ran once. Run `week2-direct-ef30efa-20261127T031212Z` ran exactly F11 twice and F14 twice (a private deployment copy with `repeats` B07 2 and B11 2, nothing else changed; driver `8a81d35`). Result: **PASS**, 4 runs, 0 checker violations.

| Scenarios | Runs each | Runs |
| --- | --- | --- |
| F2, F3, F4 (B10) | 3 | `week2-direct-ef30efa-20261127T030448Z` |
| F11 (B07) | 1 + 2 | CORE `...T025722Z`, repeats `...T031212Z` |
| F14 (B11) | 1 + 2 | CORE `...T025722Z`, repeats `...T031212Z` |
| F21 (B16) | 3 | CORE `...T025722Z` |
| the other 25 scenarios | 1 | CORE `...T025722Z` or the remaining-18 run |

That is 43 runs in total, so the whole approved schedule has now run on the boards at `ef30efa` with the test-only profile (a union of three driver runs, not one suite run). Per-repeat outcomes:

- F11 (reset after admission): attempt 1 `UNAVAILABLE` in 37.7, 38.6 and 38.6 ms, attempt 2 `OK` `ATTACHED` in 375.3, 371.8 and 368.7 ms, SUCCESS 1084.6, 1087.3 and 1090.4 ms before C.
- F14 (replay): in all three runs attempt 2 `REPLAYED` in 4.8 to 5.2 ms, the retry after E `DEADLINE_EXCEEDED` (application) in 4.1 to 4.3 ms, two `CANCELLED` first attempts at 20.7 to 21.2 ms.
- F21 (late result): all three runs `REMOTE_FAILED`, attempt 1 `DEADLINE_EXCEEDED` after 602.9, 602.2 and 602.3 ms (library overshoot 2 to 3 ms against the 600 ms deadline), terminal 4.1, 3.4 and 3.4 ms after the cutoff, one `unobserved_send` each, derived margins 150 ms either side.
- F12a (not in the repeat schedule): one run only, SUCCESS 40.4 ms before C. Its tail is unmeasured.

No repeat failed and no variance beyond a few milliseconds. Preflight again within the profile: reconnect p99 5.03 ms, handoff overshoot p99 3.19 ms, service p50 51.5 ms. Cleanup repeated: firewall rules removed, ssh config restored byte-exact, no listeners or processes, 25 W.

### Driver fixes made during the board session

The board driver had never run for real. Fixes touched only workstation-side code, not the deployed runtime, a contract, the profile or any pass criterion, and each is a separate commit on `feat/week-two-runtime` for the Reviewer to check:

1. `d66a2c3` (Orchestrator): preflight reads a `REVISION` stamp (commit, archive digest, proto digest) first and falls back to git, because the Pi has no git (installing it was not approved). The stamp was written on both boards from the verified archive.
2. `8a81d35` (Implementer): `Scenario.stage()` creates the local scenario directory (the preflight probe failed with `FileNotFoundError` on the ssh path); ssh calls without input read stdin from the null device; `fetch_traces` tolerates a timed-out or failed fetch. Tests: `RemoteHostDriverTests` (failed before, pass after); the full suite and a workstation run (`week2-workstation-d66a2c3-20261127T025435Z`, PASS) preceded board use.

Deployment findings, not code changes: the deployment `dataset.observations` entries need `sha256` as well as `id` (the schedule builder reads both); the driver calls plain `ssh`, so the private deployment targets are temporary `Host` aliases in `~/.ssh/config` and the Windows OpenSSH must come first on PATH (Git's ssh cannot load the key); the proto check in the old `deploy.sh` wrote its stubs one directory too deep (the separate check script is correct).

Cleanup: the Jetson helper-port rules were removed (readback shows only the UDP 123 rules), no helper, proxy or listener remained on either board, power mode 25 W unchanged, boot IDs unchanged, `~/.ssh/config` restored byte-exact from its backup, and `~/fleetmesh-w2/eddd62e` removed from both boards after the successful run.

## What the board session still needed (met for the CORE run)

- The owner-approved Q3 test profile package from the Planner (`config`, `scale`, boundary margin, `connect_allowance_ms`, the F21 proxy delay). Nothing is frozen: the values stay test-provisional until approved.
- The exact revision deployed on both boards, a CUDA helper (approved pins, 25 W) and the isolated link up.
- The helper-port firewall rule and a readable readback.
- A private deployment file under `runs/` with `manifest_sha256` and a dataset listing IDs 1 to 3.
- F10a and F11 in the core set re-confirm the S0 status codes on Linux.

## Spec mapping

| Scenario | Matrix rows | Specification rows |
| --- | --- | --- |
| F0a to F0c | success per mode | S6 |
| F1, F5, F7a to F7c, F8a, F8b, F9a, F9b | queue, ingress, overflow and bounds | S3, S5 |
| F10a to F10c, F11, F12a, F12b, F16 | UNAVAILABLE, reset, non-retryable, execution failure | S7 |
| F2 to F4, F11, F13 to F16, F18, F21, F22 | attach, expiry, replay, conflict, restart, cross-clock late result | S8 |
| F6a, F6b | cutoff and freshness | S6 |
| F19 | bad input, zero dispatch | S3 |
