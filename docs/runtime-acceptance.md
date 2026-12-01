# Runtime acceptance (Week 2)

How to run and read the Week 2 runtime acceptance suites. The design is in the Version 1 runtime details of `docs/checkpoint-1/architecture-and-contracts.md`. Every setting used here is a test-only placeholder (`status: test-provisional`) until the owner approves a profile.

## Pieces

| Piece | Command | Role |
| --- | --- | --- |
| Trace checker | `python -m fleetmesh.trace_check --pi pi.jsonl --jetson jetson.jsonl [--proxy proxy.jsonl] --expect scenario.json` | Verifies the traces against the contract and writes `check.json`. Exits nonzero on any violation or unmet expectation. A helper `sent_ok` whose Pi `rpc_end` is not OK is counted as `unobserved_send`, not a violation, but a scenario that does not expect one (`unobserved_send` in its expectation, default 0) fails. Also checks the dispatch time below E and the retry fit `caller_wait_ns > remote_estimate_ns`. |
| Fault proxy | `python -m fleetmesh.fault_proxy` | Userspace TCP proxy (modes `pass`, `refuse`, `refuse_window`, `reset_after`, `blackhole`, `delay`). Test-only. |
| Dedup probe | `python -m fleetmesh.dedup_probe` | Timed crafted attempts (identity and payload mutations, cancel-after). Test-only. |
| Scenario catalog | `src/acceptance_scenarios.py` | Data: config overrides, fault plans, proxy and probe scripts, schedules, expectations. |
| Drivers | `python -m fleetmesh.acceptance workstation` and `boards` | Run the catalog and write a run directory under `runs/runtime/` (`workstation/`, `boards/` or `standin/`). |

Fault injection is inert unless `--allow-fault-injection` is given. Do not use fault plans for E1 to E3 runs.

## Workstation run

```sh
python -m fleetmesh.acceptance workstation [--detector fake|tiny] [--only F1,F2] [--skip-unit]
```

It runs the pip build check, the unit tests, each loopback scenario (helper, optional proxy and requester or probe as separate processes) and the checker. It writes `runs/runtime/workstation/week2-workstation-<rev>-<UTC>/` with `README.md`, `commands.txt`, `revision.txt`, `digests.txt`, `unit/`, `scenarios/<id>/{config.json,pi.jsonl,jetson.jsonl,proxy.jsonl,check.json,...}` and `summary.json`, and exits nonzero on failure. Every attempt gets a new directory; failed attempts are kept. F17 and F20 have no loopback run (layer W only, named in `summary.json`). The summary also carries the B01 comparison (`b01_comparison`) and `not_run`. With `--detector tiny` the driver first starts the helper once, measures its service time and warms both models, as the board preflight does.

The matched smoke at the Week 2 revision now needs an owner-approved profile (`--config`, status `approved`); the Week 1 smoke commands in `docs/testbed-setup.md` apply only to the Week 1 helper (`c0c22b3`).

## Board run

```sh
python -m fleetmesh.acceptance boards --deployment runs/<group>/<item>-deploy-<rev>-<UTC>/deployment.json            # the CORE set (default)
python -m fleetmesh.acceptance boards --deployment runs/<group>/<item>-deploy-<rev>-<UTC>/deployment.json --full     # every scenario
python -m fleetmesh.acceptance boards --deployment runs/<group>/<item>-deploy-<rev>-<UTC>/deployment.json --only B01,F21
```

Runs over ssh with no root. The deployment file stays in its deploy directory under `runs/` (private). Keys: `kind` (`ssh`, or `stand-in` for a loopback orchestration check), `revision` (exact commit on both boards), `port`, `proxy_port`, `bind`, `pi_ip`, `target_ip`, `connect_allowance_ms`, `config` (profile file, a byte-exact copy of the approved profile), `scale` (multiplier for scenario durations), `pins` (grpcio, grpcio-tools, protobuf), `power_mode`, `power_query`, `firewall_readback`, `manifest_sha256`, `dataset` (`manifest`, `sha256`, `observations`), `pi` and `jetson` (`target`, `repo`, `python`, `root`, `workdir`, `key`), optional `archive_sha256` (checked against the stamp), optional `stamp` per board (path of its `REVISION` file), optional `repeats` (per board ID, overrides the defaults) and `warmup_calls` (default 3). No profile value is hardcoded in the driver: deadlines, estimates, limits and `connect_allowance_ms` come from the profile and deployment files.

- `manifest_sha256` is the helper's model manifest digest (the `model_manifest_sha256` its `run_start` reports). The probe and the F19 manifest step send it as the model identity; without it every probe request is refused `MODEL_NOT_ALLOWED`. Preflight fails if it is missing or differs from what the live helper reports.
- The dataset must list observation IDs 1, 2 and 3 (schedules and probes use them). The over-pixel image for F19 is not a dataset image: the driver generates a solid-colour JPEG a few pixels over `shared.max_pixels` (`overpixel.jpg` in the run directory, sha256 in `digests.txt` under `test-input/`), ships it to the Pi, and the probe serves it as observation 4 (`--extra-image 4=<path>`).

### Preflight

Preflight stops with exit 3 on any failure. The checks use values collected from the boards, not assumed ones:

- exact revision, versions and `proto_sha256` on both boards. The revision comes from the board's `REVISION` stamp (lines `commit`, `archive_sha256`, `proto_sha256`, written at deploy from the verified archive next to the extracted source: `<repo>/REVISION`, `<repo>/../source/REVISION` or the deployment's `stamp`), falling back to `git rev-parse HEAD` when there is no stamp. A stamp's proto digest must equal the installed one and its archive digest the deployment's `archive_sha256`; with neither stamp nor git preflight fails with a clear message;
- a live helper start on the Jetson (fresh run ID, warmed up): the session providers, read from its `run_start`, must start with CUDA, and its model manifest must equal `manifest_sha256`;
- the power mode and a firewall readback showing the helper port;
- the run-channel reconnect probe from the Pi (`reconnect-probe`, 100 connects, the approved P1 gate): p99 must not exceed `connect_allowance_ms`;
- the Pi handoff probe (`overshoot-probe`, the P2 gate): 50 real `call_attempt` timeouts of 100 ms over a gRPC run channel to a local fault proxy in `blackhole` mode, each made from a pool thread and followed by a semaphore wake-up of a worker thread as the requester wakes its local worker. The sample is the worker's lateness against the Pi deadline (library overshoot plus wake-up). The p99 must not exceed the profile's `handoff_estimate_ms`; the JSON also reports `rpc_overshoot_p99_ms` and `wakeup_p99_ms`;
- five sequential probe requests (timeout below `max_rpc_remaining_ms`; all five must be served, none refused): the p50 of the helper's `work_end.service_ns` is the measured service time (`service_ms_p50`; a missing value fails preflight).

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

Run `week2-direct-ef30efa-20261127T025722Z` (driver output, ignored under `runs/`), deployment and preflight evidence in `week2-board-ef30efa-20261127T023824Z/`. Deployed runtime: `ef30efa3e3480cfe0a888d5ba79d0280c94ea3ee` (archive sha256 `a4311683...`) on both boards, new venvs under `~/fleetmesh-w2/ef30efa/`. The driver and preflight ran at the worktree commit `8a81d35` (`d66a2c3` plus the fix below); only workstation-side code differs from the deployed runtime. Profile: the approved test-only package (`week2-test-profile.json`, sha256 `67f8d791...`), scale 1, `connect_allowance_ms` 10, B16 x3. Result: **PASS**, 15 scenario runs, 0 checker violations, one expected `unobserved_send` per F21 run. The CORE run took about 4 minutes of scenario time (3.5 minutes summed over the 15 runs, plus preflight), far under the 92 minute estimate. Superseded in part: the preflight service time below was one sample, see the correction section.

| Scenario | Result | Notes |
| --- | --- | --- |
| F0a, F0b, F0c | pass | B01 smoke: Pi local, remote and remote-fallback all succeeded 3 of 3. Cross-provider comparison (Pi CPU against Jetson CUDA) passed at 1e-3, max absolute difference 2.5e-4 over 3 pairs. |
| F10a | pass | Attempt 1 `UNAVAILABLE` (library, 0.4 ms) on the refused connect, attempt 2 `OK`. |
| F10b | pass | Tight profile: attempt 1 `UNAVAILABLE`, no retry, local fallback, SUCCESS 593 ms before C. |
| F11 | pass | Reset after admission: attempt 1 `UNAVAILABLE`, attempt 2 `OK` with disposition `ATTACHED`. |
| F12a | pass | Slow helper: `DEADLINE_EXCEEDED`, local fallback, SUCCESS 40.4 ms before C. The Planner's known risk (about 1 percent `LATE_DEADLINE`, fallback start 147 ms before C against a 141 ms local maximum) did not materialize in this single run. |
| F13 | pass | Duplicate: attempt 2 `ATTACHED`. |
| F14 | pass | Replay: attempt 2 `REPLAYED`, retry after E is `DEADLINE_EXCEEDED` (application). |
| F5 | pass | Two admissions accepted, two `OK` responses. The measured E minus entry was 300.0 ms and 396.2 ms, equal to the requested minimum in both orders; the trace does not show an expiry at entry, so the scenario name overstates what the evidence shows. The checker expectations (two accepts, two OK) passed. |
| F7a | pass | Overflow: `RESOURCE_EXHAUSTED` on two requests, two executed. |
| F21 | pass x3 | Late result: every run `REMOTE_FAILED`, one `unobserved_send`. The 150 ms either side in `late-send.json` are the planned values; the measured waiter deadline minus send was 132.6 to 144.3 ms over the six runs. |
| F18 | pass | The new run's client succeeded; the old run's attempt got `FAILED_PRECONDITION` (the old-run client, not the restart). The restart of the same run exited 1 (closed run, 'already closed'), which the scenario expects. Checker passed. |

Not run (no evidence from this run, not passed): F1, F2, F3, F4, F6a, F6b, F7b, F7c, F8a, F8b, F9a, F9b, F10c, F12b, F15, F16, F19, F22. A single run of F12a does not validate the 25 ms handoff estimate statistically.

Preflight measurements against the profile: reconnect p99 5.40 ms (allowance 10 ms, p50 1.25 ms, n 20); handoff overshoot p99 3.11 ms (profile `handoff_estimate_ms` 25 ms, n 50, wake-up p99 0.09 ms); helper service p50 49.1 ms; session providers CUDA then CPU; power mode 25 W before and after; helper manifest digest equal to the deployment value.

S0 on Linux, with its real sample size: a refused connect surfaced as `UNAVAILABLE` twice (F10a, F10b, n 2) and a reset after admission once in the CORE run (F11, n 1; seven more F11 runs since all agree), and attempt 2 reached the helper (`OK`, `ATTACHED`). That is a small sample, not a re-confirmation of every failure type.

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
- F12a (not in the repeat schedule): two runs (025722 CORE and the 032107 rerun), SUCCESS 39.4 and 40.4 ms before C. Its tail is unmeasured.

No repeat failed and no variance beyond a few milliseconds. Preflight again within the profile: reconnect p99 5.03 ms, handoff overshoot p99 3.19 ms, service p50 51.5 ms. Cleanup repeated: firewall rules removed, ssh config restored byte-exact, no listeners or processes, 25 W.

### Corrections after the independent review of the CORE evidence (2026-11-27)

**What may be claimed.** All 31 catalog scenarios passed once on `ef30efa` on the physical boards, with the 43-run repeat schedule complete (the union of three driver runs, not one suite run), with the test-only provisional profile and the checker clean on every trace.

**What may not be claimed, or is covered only in part:**

- F17 and F20 have no board run; they are workstation (layer W) only.
- The handoff estimate (25 ms) was measured on an idle Pi over loopback to a local fault proxy only, and by F12a end to end on one board configuration; a loaded Pi is not covered.
- The B01 comparison has no frame with an empty detection list, and only 3 pairs.
- F12a ran twice (CORE once, rerun once); its tail is unmeasured.
- Every setting is test-provisional and not frozen; nothing here approves a Week 3 or 4 value.

**Preflight service sample (finding and fix).** The preflight service time in the CORE run (49.1 ms) and in the later runs (51.7, 51.5 ms) was one sample: four of the five probe requests were refused `MALFORMED_REQUEST` because the probe timeout (10000 ms) equalled the helper cap `max_rpc_remaining_ms`. The driver now uses a probe timeout below the cap, fails preflight on any probe refusal or on fewer than five samples, and runs the reconnect probe at the approved n of 100. Fix commit `70172d8` (tests first: three new failing tests; full suite and workstation run `week2-workstation-f7f8b33-20261127T031815Z` passed). Run `week2-direct-ef30efa-20261127T032107Z` repeated the preflight and the service-dependent scenarios at that driver, with the approved helper warmup of 10 (the earlier runs warmed with 3): service p50 **47.6 ms** (5 samples, max 51.8 ms, no refusals) against the old 49.1 ms; reconnect n 100: p50 1.44 ms, p99 2.23 ms (limit 10); handoff overshoot p99 3.19 ms (limit 25). The scenarios F21 x3, F7a, F7b, F7c, F9b, F11 x3, F13 and F12a all passed again with 0 violations. No derived value changed: F21's `before_send_delay` is 350 ms because its derivation uses the catalog service (100 ms), which is larger than the measured one, and its planned margins stay 150 ms either side (measured waiter deadline minus send 132.6 to 144.3 ms across both runs). F11 attempt 2 took 375.1 to 376.8 ms again; F12a again succeeded 39.4 ms before C.

**Deviations from the approved parameters in the earlier runs:** the reconnect probe ran n 20 (approved 100) and the warmup was 3 (approved 10), both in the CORE, remaining-18 and F11/F14 repeat runs; F11 and F14 first ran once (the schedule says three), completed in `week2-direct-ef30efa-20261127T031212Z`; the preflight service time was one sample. The `week2-direct-ef30efa-20261127T032107Z` run used the approved values for the probes and warmup.

**Failed attempts kept:** `week2-direct-ef30efa-20261127T024300Z` (preflight failed: no REVISION stamp, no git on the Pi), `...T024857Z` (driver crashed on a hung ssh fetch after the missing local scenario directory), `...T025115Z` (preflight failed on the missing local scenario directory).

**Per-value checks of the test-profile package (`runs/runtime/method/week2-t0b-package/package.md`) against the board evidence.** Distances in ms; sources are the four board runs.

| Check | Evidence | Result |
| --- | --- | --- |
| Preflight P1: reconnect p99 at most 10 | n 100, p99 2.23 | met |
| Preflight P2: handoff overshoot p99 at most 25 | n 50, p99 3.19 | met |
| Revision, proto, pins, CUDA first, 25 W, firewall | all read back | met |
| Non-late terminals commit at least 100 before C (B01, B05, B06, B08) | F0 1309 to 1458, F8a/F8b 702 to 1095, F10a 1204, F10b 593, F12b 1382, **F12a 39.4 to 40.4** | met except F12a: **nominal breach, scenario design, for owner review** (F12a waits out the 1500 ms deadline and falls back, so it commits close to C by construction) |
| Pi local `work_end` p99 at most 121, max at most 146 (B01, B05, B08) | F0a 103.5 max, F10b 104.9, F12a/F12b 103.6, **F8a/F8b 401 to 405** | met except the F8 scenarios, which pad the local service to about 400 ms to build a queue: **nominal breach, scenario design, for owner review** |
| Validation p99 at most 1 with the local lane busy (B05, B08) | maximum 0.233 | met |
| B01 rpc p99 at most 66, no reconnect | F0b, F0c maximum 59.8 (n 6) | met |
| B06 attempt-2 rpc at most 100 | **F10a attempt 2 293.7** | **nominal breach, scenario design, for owner review** (attempt 2 is the retry after the refused window and includes the padded helper service of the scenario) |
| F12a: fallback placement minus library deadline at most 25 (H) | 3.4 (4 placements, 2 runs) | met |
| F2 E minus physical done, F3 E minus publish, F4 E minus send, at least 100 as a distance | F2 356 to 360, F3 158 to 162, F4 208 to 212 (all after E by design: the work finishes after expiry) | met as distances |
| F1, F22 queue expire minus E at least 100 | F1 355, F22 158 | met |
| F5 | E minus entry 300.0 and 396.2 (equal to the minimum in both orders) | see the F5 row above |
| F6 commit minus F or D at least 100 | late commits 161 to 163 after the cutoff, on-time 545 before | met |
| F21 send minus Pi D and w minus send at least 100 | planned 150 and 150; measured w minus send 132.6 to 144.3; send minus Pi deadline is not measurable across the two clocks | met on the measurable side |
| F11 response minus reset at least 100 | reset at 30, helper done 397.5 to 405.5 after entry | met |
| B04, B12, B15 limits, cache bytes, occupancy, overflow counts, run_start limits | checked by `trace_check` against the run_start limits on every trace | met (0 violations) |

Cleanup record (all board sessions): boot IDs unchanged throughout (Pi `0d82af7e-dc39-4cb8-9de7-16d6a345a712`, Jetson `de1268e8-8e9e-4efe-9577-e96bfe3a5423`, read before and after the last session), no listener on ports 50051 and 50052 on either board after each session, no fleetmesh or proxy process, power mode 25 W, firewall readbacks showing only the original UDP 123 rules after removal (`cleanup*-jetson.txt`, `cleanup*-pi.txt` beside the deployment). Notes: the B01 comparison covers 3 pairs, none with an empty detection list; the deployed archive export carries CRLF line endings (this Windows checkout has `core.autocrlf=true`); its sha256 `a4311683...` equals the output of `git archive --prefix=fleetmesh/ ef30efa` on this workstation; the stale `driver-revision.txt` was corrected (the runs were driven at `8a81d35`, the rerun at `70172d8`).

### Driver fixes made during the board session

The board driver had never run for real. Fixes touched only workstation-side code, not the deployed runtime, a contract, the profile or any pass criterion, and each is a separate commit on `feat/week-two-runtime` (merged and deleted) for the Reviewer to check:

1. `d66a2c3` (Orchestrator): preflight reads a `REVISION` stamp (commit, archive digest, proto digest) first and falls back to git, because the Pi has no git (installing it was not approved). The stamp was written on both boards from the verified archive.
3. `70172d8` (Implementer): probe timeout below the helper cap, fail on any probe refusal or fewer than five service samples, reconnect probe n 100 at the profile backoff (see the correction section).
2. `8a81d35` (Implementer): `Scenario.stage()` creates the local scenario directory (the preflight probe failed with `FileNotFoundError` on the ssh path); ssh calls without input read stdin from the null device; `fetch_traces` tolerates a timed-out or failed fetch. Tests: `RemoteHostDriverTests` (failed before, pass after); the full suite and a workstation run (`week2-workstation-d66a2c3-20261127T025435Z`, PASS) preceded board use.

Deployment findings, not code changes: the deployment `dataset.observations` entries need `sha256` as well as `id` (the schedule builder reads both); the driver calls plain `ssh`, so the private deployment targets are temporary `Host` aliases in `~/.ssh/config` and the Windows OpenSSH must come first on PATH (Git's ssh cannot load the key); the proto check in the old `deploy.sh` wrote its stubs one directory too deep (the separate check script is correct).

Cleanup: the Jetson helper-port rules were removed (readback shows only the UDP 123 rules), no helper, proxy or listener remained on either board, power mode 25 W unchanged, boot IDs unchanged, `~/.ssh/config` restored byte-exact from its backup, and `~/fleetmesh-w2/eddd62e` removed from both boards after the successful run.

## What the board session still needed (met for the CORE run)

- The owner-approved Q3 test profile package from the Planner (`config`, `scale`, boundary margin, `connect_allowance_ms`, the F21 proxy delay). Nothing is frozen: the values stay test-provisional until approved.
- The exact revision deployed on both boards, a CUDA helper (approved pins, 25 W) and the isolated link up.
- The helper-port firewall rule and a readable readback.
- A private deployment file in a deploy directory under `runs/` with `manifest_sha256` and a dataset listing IDs 1 to 3.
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
