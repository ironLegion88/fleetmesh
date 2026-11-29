# FleetMesh Week 2 planning draft (archived record)

Copied from the working plan `runs/week2-plan-draft/plan.md` at `ec2a6eb`; superseded on 2026-11-30 by [the master plan](../master-plan.md). Its decisions are recorded in the architecture runtime details, [policy evaluation](../policy-evaluation.md), the [held-out freeze](../week3-heldout-freeze.md) and the [decision log](../decisions-and-talking-points.md). The body below is unedited and in the drafting voice of the time.

---

# FleetMesh Week 2 plan: runtime correctness (draft, revision 2)

Status: Planner draft revised after the independent Reviewer's verdict ("revise first; core semantics sound"). Not approved. Base revision `3fea0df` (`main`). Workstation-only planning: no board contact and no source edits.

Update after S0 (2026-11-27): §2.4 channels, §2.5 `rpc_start`, §3 reconnect rows, F10, F11, T5, T8 preflight, §9 and §10 A1/A2 now reflect `week2-s0-20261126T233726Z`, and A8 was added. The contract addendum is in `docs/checkpoint-1/architecture-and-contracts.md` ("Version 1 runtime details") on `feat/week-two-runtime`.

Sources read: `AGENT.md`, `docs/repository-map.md`, `docs/checkpoint-1/{architecture-and-contracts,specification,implementation-and-evaluation-plan}.md`, `docs/performance-profiling.md` (warm CPU result and the remote/foreground sections), `src/{rpc,detector,__main__,profiling}.py`, `src/inference.proto`. No run directories were opened. Run IDs below come from the docs.

The Reviewer confirmed these as sound, and this revision leaves them unchanged:

- C = min(D, F) from release R, with a strict commit under the lock.
- The helper owns w and E on its own clock.
- Bounded FIFOs with one dispatch per key.
- E gates attach and replay.
- Service is charged through physical completion.
- No proto change.
- The status map.
- Nothing is frozen in Week 2.

## 0. One-read summary

- **Goal (Milestone 2).** Implement and verify:
  - the reviewed deadline;
  - bounded FIFO admission;
  - expiry on the helper's own clock;
  - one budget-gated retry on `UNAVAILABLE` with a reserved local fallback;
  - duplicate attach and replay without redispatch;
  - structured gRPC errors;
  - schema-v1 telemetry.

  Week 3 keeps B0–B5, estimator calibration, the B3/B4 guards, foreground integration, and the Nano and parallel variants.
- **Wire.** There is no `.proto` change. Only the validation rules change (§2.1).
- **Work.**
  - A workstation spike, S0, runs first. It settles which gRPC status a connection reset produces and how a retry reaches the helper.
  - T0 is a Planner task.
  - Eight Implementer tasks, T1–T8, land one at a time on `feat/week-two-runtime`.
  - The Reviewer checks them in four batched passes.
- **Evidence.**
  - `python -m fleetmesh.acceptance workstation` writes `runs/week2-workstation-<rev>-<UTC>/`.
  - `python -m fleetmesh.acceptance boards` runs from the workstation and writes `runs/week2-direct-<rev>-<UTC>/`.
  - A trace checker turns each scenario into pass/fail invariants.
- **Owner questions (§8).**
  - **Q1 · Sequencing and Week 1 tools.** Recommendation: first collect the remaining Week 1 CUDA load measurements, then run the Week 2 board acceptance on CUDA at 25 W. Keep the Week 1 tools at their revision. The CUDA pins, the 1e-3 cross-provider tolerance, 25 W and the TensorRT deferral were already approved by the owner on 2026-11-27.
  - **Q2 · Fault injection on boards.** Recommendation: add gated in-tree hooks plus a userspace proxy. Evaluation tooling rejects fault plans for E1–E3 runs only.
  - **Q3 · Test profile and run parameters.** Asked at T0b. This covers the settings, the E4 scale, margin and repeats, the connect allowance, and the F21 delay. None of these is self-authorized.

## 1. Scope and non-goals

**In scope:**

- the Pi requester with fixed test route modes (`local`, `remote`, `remote-fallback`);
- the Pi bounded local lane;
- the Jetson helper coordinator: admission, dedup ledger, result cache, bounded FIFO, workers and expiry;
- rich gRPC status;
- schema-v1 traces on both nodes;
- the trace checker, fault tools, acceptance drivers and docs.

**Out of scope (Week 3 and later):**

- the placement estimator and the B0–B5 rules;
- the B3 allowance and B4 guard (Week 2 provides only the guard interface and the service-charge callbacks);
- the foreground stream;
- the Nano and parallel variants, and losing-work withdrawal;
- the monitoring view;
- run-level summaries in the checker;
- TensorRT, deferred to the extensions (owner, 2026-11-27).

`remote-fallback` is a harness for the shared fallback mechanics. It is not B5.

## 2. Design specification (Planner-specified routine details)

AGENT.md lets the Planner specify routine Protobuf fields, units, structured error mappings and trace fields within the approved design. Items marked **[R]** need Reviewer confirmation.

### 2.1 Wire contract

- **No proto change.**
  - (a) Helper queue or timing fields in `InferResponse` were rejected: they would amount to queue polling.
  - (b) A `SERVICE_UNAVAILABLE` reason is unnecessary: the helper application never emits `UNAVAILABLE`.
  - (c) Run control uses process arguments (§2.3).
- **Compatibility evidence [R].** Each node records the following in `run_start`:
  - `proto_sha256` (source bytes), which must be equal on every node;
  - `grpcio_version`, `grpcio_tools_version` and `protobuf_version`, which must match the pinned requirements;
  - `wire_descriptor_sha256`, which is a diagnostic only, because the serialized descriptor can differ between grpcio-tools versions.

  Successful cross-node calls complete the evidence.
- **Validation changes.**
  - The helper accepts `attempt_number` ∈ {1, 2} (Week 1 accepted 1 only). Any other value is `MALFORMED_REQUEST`.
  - Pi response validation follows the contract exactly:
    - the full identity echo;
    - a present disposition ∈ {`EXECUTED`, `ATTACHED`, `REPLAYED`};
    - a present `origin_attempt_number` ∈ {1, 2};
    - all six detection fields within their bounds;
    - a count ≤ `MAX_DETECTIONS`.

    No ordering rule between origin and attempt is imposed **[R]**.
- **Units.** Wire and trace use integer ns. Config files use integer ms for durations, and integers for counts and bytes. The loader converts each value once **[R]**.

### 2.2 Structured errors (new `wire_status.py`)

**Reason to status code.** `status_for(reason)` maps the contract table exhaustively:

| Reasons | Status code |
| --- | --- |
| `MALFORMED_REQUEST`, `INVALID_IMAGE`, `DIGEST_MISMATCH` | `INVALID_ARGUMENT` |
| `MODEL_NOT_ALLOWED`, `RUN_NOT_ACTIVE`, `PRIOR_WORK_CLOSED` | `FAILED_PRECONDITION` |
| `IDENTITY_CONFLICT` | `ALREADY_EXISTS` |
| `INGRESS_LIMIT`, `QUEUE_LIMIT`, `WORKER_CAPACITY`, `DEDUP_LIMIT`, `FIXED_ALLOWANCE`, `FOREGROUND_RISK`, `STALE_FOREGROUND_STATE` | `RESOURCE_EXHAUSTED` |
| `REQUEST_EXPIRED` | `DEADLINE_EXCEEDED` |
| `WORK_EXECUTION_FAILED` | `INTERNAL` |
| `CALL_CANCELLED` | `CANCELLED` |

`abort_with` packs one `InferenceFailure` detail. It includes the identity only when the identity is structurally valid.

**Statuses with no detail.**

- **Peer refusal [R].** A request from a non-Pi peer gets `PERMISSION_DENIED` with no detail, because the enum has no reason for it. Adding one would be a proto change. The helper traces it as `admission action=refuse reason=PEER_NOT_ALLOWED`, using a trace string. The client classifies it as `library`. Under "Other canonical error" it is not retried.
- **`UNAVAILABLE`.** The helper application never emits it. It comes only from the library or the transport. On drain, the gate closes first (`RUN_NOT_ACTIVE`) and then the server stops.

**Client classification.** The client returns an `AttemptOutcome`:

- `status`;
- `status_source` ∈ {`ok`, `application`, `application_invalid`, `library`};
- `failure_reason`;
- `detail_flags`: `code_mismatch`, `identity_mismatch`, `unknown_reason`, `extra_details`.

`application` requires exactly one detail of the right type, a known reason, code = `status_for(reason)`, and an identity equal to the attempt's identity when present. Only the canonical code drives a retry.

**New reason assignments [R]:**

| Case | Reason |
| --- | --- |
| Waiter limit exceeded | `DEDUP_LIMIT` |
| `max_pending = 0` and no idle worker | `WORKER_CAPACITY` |
| Full FIFO | `QUEUE_LIMIT` |
| Success barred by expiry, including a retry after E | `REQUEST_EXPIRED` |
| Cached success evicted before E | `PRIOR_WORK_CLOSED` |
| Count above `MAX_DETECTIONS` | `WORK_EXECUTION_FAILED` |
| Body decode failure after a valid header (rare, post-dispatch) | `INVALID_IMAGE` |

### 2.3 Helper coordinator (new `helper_admission.py` state machine; runtime in `rpc.py`)

**Entry pipeline.** One clock read `t_in` happens at entry. The steps run in this order:

1. Peer check. A failure returns `PERMISSION_DENIED`.
2. Increment the ingress counter. A count above `INGRESS_LIMIT` returns `INGRESS_LIMIT`.
3. Structure check: identity, attempt ∈ {1, 2}, `remaining_validity_ns` > 0, and a finite RPC deadline.
4. Compute `w = t_in + min(remaining_validity_ns, floor(time_remaining·1e9))`. If `w ≤ t_in`, return `REQUEST_EXPIRED`.
5. Check the byte size (`MAX_JPEG_BYTES`).
6. Check the JPEG digest on every submission.
7. **Run a header-only image check, with no decode: JPEG format and width·height ≤ `MAX_PIXELS`. A failure returns `INVALID_IMAGE` before admission, so it causes zero dispatch.** This is a new `detector.check_header(jpeg, max_pixels)`, split out of `decode_jpeg`.
8. Check the model allowlist.
9. Check the run gate (`RUN_NOT_ACTIVE`).
10. `coordinator.submit(...)`.

**Admission table.** It runs under one coordinator lock, where `t` is helper now and `E` is the original work expiry.

| Ledger state | Condition | Result |
| --- | --- | --- |
| any existing | Immutable identity (observation, JPEG digest, manifest digest) differs | `ALREADY_EXISTS`/`IDENTITY_CONFLICT`, entry unchanged |
| none | Ledger keys = `DEDUP_MAX_KEYS` | `DEDUP_LIMIT` |
| none | `max_pending = 0` and no idle worker | `WORKER_CAPACITY` |
| none | pending = `max_pending` | `QUEUE_LIMIT` |
| none | `guard.reserve()` refuses (Week 2 `CommonGuard` never refuses) | guard reason |
| none | otherwise | Create the entry with `E = w`, `origin = attempt`, `QUEUED`. Reserve, attach the waiter and enqueue. The result is eventually `EXECUTED`. |
| `QUEUED`/`RUNNING` | `t ≥ E` | `REQUEST_EXPIRED` |
| `QUEUED`/`RUNNING` | Live waiters ≥ `WAITER_LIMIT` | `DEDUP_LIMIT` |
| `QUEUED`/`RUNNING` | otherwise | Attach. The result is eventually `ATTACHED`. |
| `SUCCEEDED` (cached) | Send check `t < E` and `t < w` | OK `REPLAYED` with its own identity and the stored origin |
| `SUCCEEDED`/`SUCCEEDED_EVICTED` | `t ≥ E` | `REQUEST_EXPIRED` |
| `SUCCEEDED_EVICTED` | `t < E` | `PRIOR_WORK_CLOSED` |
| `CLOSED(reason)` | — | The stored reason |

A matching submission that reuses an attempt number counts as a matching waiter and is traced `attempt_reuse=true` **[R]**. Only the `none → QUEUED` row enqueues.

**Worker step.** Each step below runs under the lock unless it says otherwise.

1. Pop the head of the queue.
2. If `t ≥ E`, close the entry as `REQUEST_EXPIRED` with no dispatch. Release the reservation and notify the waiters.
3. If `guard.recheck()` refuses, close the entry with that reason. **Release the reservation** and notify the waiters.
4. Set `RUNNING` and record `dispatch_ns`.
5. Outside the lock, run `detector.infer` and helper output validation, plus any fault service stretch. Then read `physical_done_ns` **[R: physical completion = detector return including postprocessing, plus output validation]**.
6. Run `guard.charge(dispatch_ns, physical_done_ns)`. This step always runs.
7. Handle a detector failure:
   - `InvalidImage` closes the entry as `INVALID_IMAGE`;
   - any other error closes it as `WORK_EXECUTION_FAILED`.
8. If `physical_done_ns < E`, take the publication check `t_pub`, after any fault delay. If `t_pub < E`, publish:
   - the entry becomes `SUCCEEDED`;
   - the cache inserts the result, evicting the oldest entries, which become `SUCCEEDED_EVICTED`;
   - live waiters are notified.

   A result larger than the whole cache byte cap is delivered to the live waiters and then becomes `SUCCEEDED_EVICTED`.
9. Otherwise close the entry as `REQUEST_EXPIRED`, with no OK and no publication.

**Waiter.** The waiter waits for a notification, for its deadline `w`, or for cancellation (via `context.add_callback`).

- On a success notification, run the send check under the lock: `t < E`, `t < w`, and the context is active. If it passes, return OK. The disposition is `EXECUTED` if this waiter created the entry and `ATTACHED` otherwise. If the timing check fails, return `REQUEST_EXPIRED`.
- On a close notification, return the stored reason.
- If `w` passes first, return `REQUEST_EXPIRED` and remove this waiter only.
- On cancellation, remove this waiter only and trace `CALL_CANCELLED`.
- On every path, decrement the ingress counter and emit `waiter_end`.

A helper OK may still miss the Pi when the Pi's own deadline passed first. The Pi timeout header is relative, so the helper's view of the deadline can lag by the one-way delay. The checker accepts this case (§4 T7).

**Retention and tombstones.** Cache retention ends at E, with count and byte caps **[R]**. Tombstones persist for the run and count against `DEDUP_MAX_KEYS`.

**Run gate [R, Reviewer-level choice].**

- `--run-id` names the one active run.
- `--closed-runs-file` is an append-only registry. The helper refuses to start if the run ID is already listed. It appends the ID and fsyncs before reporting ready.
- On the stop file or SIGTERM:
  1. close the gate;
  2. let queued work dispatch or expire normally and let running work finish;
  3. emit `run_end`;
  4. stop the server.

  A control RPC was considered and rejected because it would add a contract surface.

**Concurrency [R].**

- gRPC `maximum_concurrent_rpcs` and the handler pool are both `INGRESS_LIMIT + INGRESS_HEADROOM`.
- The application counter refuses with a detail above `INGRESS_LIMIT`. Beyond that, the library refuses without a detail.
- `HELPER_WORKERS` dedicated worker threads run the queue.
- `grpc.enable_retries=0`.

**Week 3 hooks.** `AdmissionGuard` exposes `reserve`, `recheck`, `charge` and `release`. `CommonGuard` is a no-op. Clock and detector are injected, and `step_worker()` drives deterministic tests.

### 2.4 Pi requester (new `requester_core.py` state machine; runtime in `requester.py`)

**Times.**

- `R` is the scheduled release (via `profiling.load_jobs` and `start_anchor`).
- `D = R + DEADLINE` and `F = R + FRESHNESS`, so `C = min(D, F)`.
- All values come from the Pi monotonic clock only.

**Offer.** Emit an `offer`. If the in-flight cap is full, the observation ends with `REQUESTER_OVERFLOW`. Every offered observation emits exactly one `app_terminal`.

**Local lane.** A bounded FIFO (`PI_LOCAL_MAX_PENDING`, `PI_LOCAL_WORKERS`).

- Enqueue requires `t < C` and a free slot. Otherwise the result is `LOCAL_QUEUE_LIMIT` or `CUTOFF_PASSED`.
- Dequeue rechecks `t < C`. If that fails, the item is `LOCAL_EXPIRED` and is never executed.
- Running work holds its slot through physical completion.

**Reserve [R].** In fallback modes:

`reserve(t) = ceil((pending + active + 1) / PI_LOCAL_WORKERS) · LOCAL_SERVICE_ESTIMATE + VALIDATION_ESTIMATE`

Fallback is feasible iff the lane has a free slot and `t + reserve(t) < C`. If fallback is infeasible, or the mode is `remote`, the reserve is 0.

**Remote attempt k ∈ {1, 2}.**

1. Take one clock read, `t_s`, just before submission.
2. Compute `W_k = C − reserve(t_s)` and `timeout_k = W_k − t_s`.
3. Send `remaining_validity_ns = C − t_s`.
4. If `timeout_k ≤ 0`, skip the call (`placement decision=skip reason=CALLER_WAIT_EXHAUSTED`) and go to the fallback check.

**Channels (Reviewer item 1) [R]; settled by S0 (`week2-s0-20261126T233726Z`).**

- Attempt 1 uses the run's channel with `wait_for_ready=False`. Small reconnect backoff options apply (`grpc.initial_/min_/max_reconnect_backoff_ms = RECONNECT_BACKOFF_MS`). While the channel is in `TRANSIENT_FAILURE` it fails fast (S0: under 2 ms).
- **Attempt 2 is sent on the run channel with `wait_for_ready=True`, bounded by `timeout_2`.** S0 applied the pre-set rule: a fresh channel reached the server in only 16/20 trials after a refused connect (4 refused connects just after server start), while the run channel with `wait_for_ready=True` reached it in 20/20 (p50 1.9 ms, max 17 ms) and 20/20 after a reset. Reconnect and connect time are inside `rpc_ns`, and `REMOTE_ATTEMPT_ESTIMATE` includes a reconnect allowance.
- Consequence: if the helper stays unreachable, attempt 2 does not fail fast. It ends at `timeout_2` with a library `DEADLINE_EXCEEDED`.
- The trace records `wait_for_ready` on `rpc_start` and the run channel's connectivity state (via `Channel.subscribe`) at each placement decision.
- Workstation caveat: S0 ran on Windows 11 loopback (grpcio 1.73.1). The boards re-confirm both the status code and attempt-2 reachability in B06 and B07.

**Retry gate.** A retry happens only if all of these hold:

- k = 1;
- the canonical status is `UNAVAILABLE`;
- nothing has committed;
- `t + REMOTE_ATTEMPT_ESTIMATE < C − reserve(t)`, with the reserve recomputed.

Attempt 2 reuses the identity and the JPEG bytes. Only `attempt_number`, the timeout and the validity change. No other code ever retries.

**Fallback.** After the logical remote route fails, recheck the time, the lane and `reserve(t)`, then enqueue one local attempt. If that is infeasible, the observation ends with `FALLBACK_INFEASIBLE` (`REMOTE_FAILED` in `remote` mode).

**Commit.** `Observation.commit(candidate)` runs under the lock:

1. Validate the candidate.
2. Take a final clock read `t_c`.
3. Commit iff nothing has committed yet and `t_c < C`.

Otherwise the outcome is `late`, with reason `LATE_DEADLINE` if `t_c ≥ D` and `LATE_FRESHNESS` otherwise. Later outcomes are trace-only.

**Terminal reasons [R].** `SUCCESS`, `REQUESTER_OVERFLOW`, `LOCAL_QUEUE_LIMIT`, `CUTOFF_PASSED`, `LOCAL_EXPIRED`, `LOCAL_EXECUTION_FAILED`, `CALLER_WAIT_EXHAUSTED`, `REMOTE_FAILED`, `FALLBACK_INFEASIBLE`, `INVALID_RESULT`, `LATE_DEADLINE`, `LATE_FRESHNESS`. Each also carries `last_remote_status` and `last_remote_reason`.

**Hooks.** `RoutePolicy.initial` returns the fixed mode in Week 2; Week 3 replaces it with the estimator. Clock, transport and local executor are injectable.

### 2.5 Telemetry (new `telemetry.py`)

`TraceWriter(node, run_id, stream, clock)` writes UTF-8 JSONL.

- It is thread-safe, and `event_seq` is strictly increasing per node and run.
- It rejects negative integers for ns, counts and bytes, and IDs that are not lowercase hex.
- Common fields are `schema_version=1`, `event_type`, `run_id`, `node` (`pi`|`jetson`), `event_seq` and `monotonic_ns`.
- Absent values are omitted, never null.

Event fields **[R]**:

| event_type | Fields |
| --- | --- |
| `run_start` | `revision`, `site`, `hostname`, `boot_id`, `process_id`, `role`, `mode`, `config_sha256`, `settings_status`, `limits`, `seed`, `dataset_manifest_sha256`, `schedule_sha256`, `model_manifest_sha256`, `weights_sha256`, `proto_sha256`, `wire_descriptor_sha256`, `grpcio_version`, `grpcio_tools_version`, `protobuf_version`, `ort_version`, `session_providers`, `detector_kind`, `transport_path` (`direct`\|`fault-proxy`\|`loopback`), `link_condition`, `fault_plan_sha256` (only when injected), `wall_unix_ns` (metadata only) |
| `run_end` | `outcome` (`completed`\|`disrupted`), `reason`, counters |
| `offer` | `request_id`, `observation_id`, `jpeg_sha256`, `schedule_index`, `release_ns`, `deadline_ns`, `freshness_ns`, `cutoff_ns`, `handled_ns`, `in_flight` |
| `placement` | `request_id`, `phase` (`initial`\|`retry`\|`fallback`), `decision`, `reason`, `reserve_ns`, `caller_wait_ns`, `remote_estimate_ns`, `local_pending`, `local_active`, `estimate_source`, `channel_state` |
| `rpc_start` / `rpc_end` | `request_id`, `attempt_number`, `wait_for_ready`, `timeout_ns`, `remaining_validity_ns`, `request_proto_bytes` / `status`, `status_source`, `failure_reason`, `detail_flags`, `disposition`, `origin_attempt_number`, `response_proto_bytes`, `rpc_ns` |
| `result_validation` | `request_id`, `route`, `attempt_number`, `outcome` (`valid`\|`invalid`\|`late`), `error`, `validation_ns`, `commit_check_ns`, `cutoff_ns`, `committed` |
| `queue` | `request_id`, `action` (`enqueue`\|`refuse`\|`expire`\|`guard_refuse`), `reason`, `pending`, `active`, `work_expiry_ns` |
| `admission` | `request_id`, `attempt_number`, `observation_id`, `action` (`accept`\|`attach`\|`replay`\|`refuse`\|`conflict`), `status`, `failure_reason`, `entry_ns`, `rpc_remaining_ns`, `remaining_validity_ns`, `waiter_deadline_ns`, `work_expiry_ns`, `pending`, `active`, `ingress_active`, `ledger_keys`, `live_waiters`, `attempt_reuse`, `jpeg_bytes` |
| `dispatch` / `work_end` | `request_id`, `origin_attempt_number`, `queue_wait_ns`, `pending`, `active`, `guard` / `dispatch_ns`, `physical_done_ns`, `decode_ns`, `preprocess_ns`, `onnx_ns`, `postprocess_ns`, `service_ns`, `outcome`, `publish_check_ns`, `cache_published`, `work_expiry_ns`, `live_waiters`, `fault_delay_ns` |
| `waiter_end` | `request_id`, `attempt_number`, `outcome` (`sent_ok`\|`expired`\|`refused`\|`cancelled`\|`deadline`), `disposition`, `origin_attempt_number`, `status`, `failure_reason`, `send_check_ns`, `waiter_deadline_ns`, `work_expiry_ns`, `response_proto_bytes` |
| `cache` | `request_id`, `action` (`evict`\|`expire`), `entries`, `bytes` |
| `app_terminal` | `request_id`, `observation_id`, `outcome`, `reason`, `terminal_ns`, `cutoff_ns`, `latency_ns`, `winner_route`, `winner_attempt`, `winner_model`, `retry_used`, `fallback_used`, `last_remote_status`, `last_remote_reason` |
| `fault` | `request_id`, `hook`, `delay_ns` or `action` |

### 2.6 Config (new `runtime_config.py`)

A frozen dataclass is loaded from JSON. `status` ∈ {`test-provisional`, `approved`}, and `config_sha256` is computed over the exact file bytes.

**Fields:**

- **requester:** `deadline_ms`, `freshness_ms`, `inflight_cap`, `local_workers`, `local_intra_op_threads`, `local_max_pending`, `local_service_estimate_ms`, `validation_estimate_ms`, `remote_attempt_estimate_ms`, `connect_timeout_ms`, `reconnect_backoff_ms`.
- **helper:** `workers`, `provider`, `intra_op_threads`, `max_pending`, `ingress_limit`, `ingress_headroom`, `waiter_limit`, `dedup_max_keys`, `cache_max_entries`, `cache_max_bytes`, `max_detections`.
- **shared:** `max_jpeg_bytes`, `max_pixels`.

The loader rejects nulls, non-integers and impossible relations. The committed `configs/week2-test-profile.template.json` holds nulls only.

## 3. Settings and run parameters needing Week 1 evidence (proposals, placeholders)

**Owner approvals of 2026-11-27, which nothing in Week 2 waits on:**

- The CUDA pins are approved, and CUDA is the primary Jetson provider.
- Cross-provider tolerance is 1e-3 on confidence and normalized coordinates, for Pi CPU versus Jetson CUDA only, with TF32 left on.
- The Jetson stays at 25 W. Any MAXN repeat needs a separate approval.
- TensorRT is deferred to the extensions.

Only the CUDA *measurements* remain to be collected, in the Q1 session. The CPU figures (`week1-cpu-warm-c0c22b3-20261126T205636Z`) are context only. T0b fills every placeholder below from cited run IDs, and the owner approves the result as one Q3 package.

| Placeholder | Derivation rule | Evidence now | Still missing | Illustrative |
| --- | --- | --- | --- | --- |
| `LOCAL_SERVICE_ESTIMATE_MS` | Pi Tiny service p99 at the chosen setting | Pi 4-thread p99 120.6 ms | — | 121 |
| `VALIDATION_ESTIMATE_MS` | Pi validation p99 | `validation_ns` in `week1-tenda-c0c22b3-20261126T181830Z` | Under load | (fill) |
| `REMOTE_ATTEMPT_ESTIMATE_MS` | Jetson CUDA service p99 + RPC residual p99 at target load + run-channel reconnect p99 (backoff plus connect) | CPU only (p99 129.0); S0 loopback reconnect max 17 ms | CUDA warm and load (Q1), board reconnect probe | (fill) |
| `DEADLINE_MS` (D − R) | ≥ 2 × remote estimate + reserve, so every branch can be exercised | — | The above | (fill) |
| `FRESHNESS_MS` (F − R) | Default profile ≥ deadline (C = D). A freshness test profile uses a value < deadline. | — | Week 3 freezes the real value | (fill) |
| `PI_INFLIGHT_CAP` | Load replay client workers | Approved load design: 4 then 8 | Load | 4 |
| `PI_LOCAL_WORKERS` × threads | Best measured local service | 1 × 4 measured | — | 1 × 4 |
| `PI_LOCAL_MAX_PENDING` | floor((DEADLINE − local p99) / local p99) | — | Deadline | (fill) |
| `HELPER_WORKERS` × provider | One helper worker, as approved for Week 1 load | CUDA primary with approved pins, at 25 W (owner, 2026-11-27) | CUDA profile | 1 × CUDA |
| Cross-provider tolerance (**approved**) | 1e-3 on confidence and normalized coordinates, Pi CPU vs Jetson CUDA only, TF32 on | Owner, 2026-11-27 | — | 1e-3 |
| `HELPER_MAX_PENDING` | floor((max caller wait − helper p99) / helper p99) | — | CUDA | (fill) |
| `INGRESS_LIMIT` / headroom | ≥ `WAITER_LIMIT` · (pending + workers) | — | — | (derived) / 2 |
| `WAITER_LIMIT` | Structural: two attempts | Contract | — | 2 |
| `DEDUP_MAX_KEYS` | ≥ offers per run with margin | Schedule sizes | — | 1024 |
| `CACHE_MAX_ENTRIES` / `_BYTES` | ≥ pending + workers + 1; entries × max response bytes | — | Response sizes | (derived) |
| `MAX_DETECTIONS` | Above the calibration maximum | Smoke max 16 | Calibration distribution | (fill) |
| `RECONNECT_BACKOFF_MS` | Small relative to the retry headroom; link RTT ~0.29 ms | `week1-clock-20261126T201632Z` | S0 | 20 |
| `CONNECT_TIMEOUT_MS`, `MAX_JPEG_BYTES`, `MAX_PIXELS` | Keep the Week 1 values | Week 1 configs | — | Week 1 |
| **Run parameter:** E4 scale | 10 ms per contract unit: E at 1000 ms, retry waiter live to 1200 ms | Contract E4 | — | 10 ms |
| **Run parameter:** boundary margin | ≥ (max − p50) of Jetson CUDA service under the test profile | CPU suggests 100 ms (max 177.6 vs p50 100.7) | CUDA | (fill) |
| **Run parameter:** repeats | ×3 for B07, B10 and B11; ×1 for all others | — | — | as stated |
| **Run parameter:** `CONNECT_ALLOWANCE_MS` | Board preflight limit for the run-channel reconnect p99. It must stay inside the reconnect share of `REMOTE_ATTEMPT_ESTIMATE_MS`. | S0 (loopback only) | Board reconnect probe | (fill) |
| **Run parameter:** `F21_PROXY_DELAY_MS` (d) | Large enough that the helper's send window between the Pi deadline and w exceeds the approved margin, and small enough to stay inside the scenario budget | — | CUDA margin | (fill) |

The clock bound (2 ms, `week1-clock-20261126T205355Z`) does not enter Week 2 decisions, because no cross-host timestamp is used.

## 4. Tasks

**Branch and landing.**

- All work goes on one branch, `feat/week-two-runtime`.
- One implementer works at a time, and tasks land sequentially, because T3, T5 and T8 all touch `__main__.py` and the repository map.
- Each task lands as scoped Conventional Commits. Subjects are ≤ 50 characters, with no co-author trailers (per AGENT.md).
- `docs/repository-map.md` is updated in the commit that adds a module.
- Already done, not Week 2 work: the repository map's branch-convention line was fixed on `main` in `c4b210b`.
- Every task ends with `python -m unittest discover tests` passing and a handoff that names the commit and the test-output path.

**Merge.** After review pass 4 and QA:

1. `git merge --no-ff feat/week-two-runtime` into `main`.
2. Write a Conventional merge commit with a subject ≤ 50 characters (for example `feat: add week 2 runtime contracts`) and a bullet-list body that summarizes the branch.
3. Delete the branch.

**Review passes (four, batched).** Fixes land as separate commits, and the next pass verifies them.

| Pass | Covers |
| --- | --- |
| P1 | T0a, the S0 findings, T1 and T2 |
| P2 | T3, T4 and T5 |
| P3 | T6, T7, T8 and the workstation evidence run |
| P4 | Board evidence and the final branch diff, alongside QA |

**S0 · Spike: reset status and retry reachability (A1/A2). Workstation, before T1, throwaway.**

The spike code lives under `runs/week2-spike-a1a2-<UTC>/` and is not committed. It uses a minimal gRPC server built on the generated stubs with a configurable sleep, plus a minimal asyncio TCP proxy.

Record the client status code and details for:

- (a) a refused connect;
- (b) RST on both sides after the request is forwarded and before the response;
- (c) an upstream FIN mid-call;
- (d) the server killed with SIGKILL mid-call;
- (e) `server.stop(0)` mid-call.

For retry reachability after (a) and (b), run at least 20 trials each and record the success rate and latency for:

- (i) the same channel with `wait_for_ready=False`;
- (ii) the same channel with `wait_for_ready=True`, bounded by the timeout;
- (iii) a fresh channel with `wait_for_ready=False`.

Record the grpcio version as well.

**Decision rule (pre-set).**

- Use (iii) if it reaches the server in every trial; otherwise use (ii).
- If (b) is not `UNAVAILABLE` (for example `UNKNOWN` "Stream removed" or `INTERNAL`), keep the contract:
  - no retry for that code;
  - F11 asserts no retry and the per-mode fallback;
  - S8 attach evidence comes from F13 (probe);
  - S7 retry evidence comes from F10 (refused connect).

Output: `findings.json` and a README, reviewed in P1. The boards re-verify in B06 and B07.

**S0 result (`runs/week2-s0-20261126T233726Z/`).** (a)–(e) were all `UNAVAILABLE`. Reachability after (a) was (i) 2/20, (ii) 20/20 and (iii) 16/20. After (b) it was 19/20, 20/20 and 20/20. Under the rule, attempt 2 uses (ii). The contract on (b) stands. The run was workstation-only on Windows, and (d) used TerminateProcess. See §2.4 and §10 A1/A2.

**T0 · Planner: contract addendum and Q3 proposal.**

- (a) After the plan is approved, write the §2 details into `docs/checkpoint-1/architecture-and-contracts.md` as "Version 1 runtime details". Record the Q1–Q3 answers in `implementation-and-evaluation-plan.md`.
- (b) After the Q1 evidence exists, fill in §3. That means every setting and the E4 scale, margin and repeats. Submit them to the owner as one `test-provisional` package (Q3).

**T1 · Foundations (about 350 lines with tests).**

- Add `src/telemetry.py`, `src/runtime_config.py` and `src/wire_status.py` (map, `abort_with`, `classify_rpc_error`, `AttemptOutcome`).
- Add `src/faults.py`: plan schema, selectors by `schedule_index` or `request_id`, and the hooks.
  - Helper hooks: `after_inference_delay`, `before_publish_delay`, `before_send_delay`, `fail_execution`.
  - Pi hooks: `before_commit_delay`, `extend_local_service`.
  - Loading a plan requires `allow=True`.
- Add `configs/week2-test-profile.template.json` and `tests/test_{telemetry,wire_status,runtime_config}.py`.
- Read: §2.2, §2.5, §2.6; contract §gRPC status and §Trace contract.
- Tests:
  - every reason maps to exactly one code;
  - pack and unpack round-trips;
  - every classification branch, including `PERMISSION_DENIED` → `library`;
  - `event_seq` stays monotonic under threads;
  - negative ns and non-hex IDs are rejected;
  - config nulls and bad relations are rejected.

**T2 · Helper state machine (pure, single-threaded; about 350 lines plus tests).**

- Add `src/helper_admission.py`: RunGate with the registry file, DedupLedger, ResultCache, BoundedFifo, the Coordinator transitions (`submit`, `pop_for_dispatch`, `complete`, `check_send`, `leave`) and `AdmissionGuard`/`CommonGuard`.
- Add `tests/test_helper_admission.py`.
- Read: §2.3; contract §Clocks items 3–4 and §Bounded work; plan §E4.
- Tests use a fake clock and `step_worker()`. They assert responses, dispatch counts and events:
  - every admission row;
  - E4 cases 1, 2a (completion at 110), 2b (publication at exactly 100 and at 100 after completion at 99), 2c (send at 100), 3a, and 3b (retry at 100 and at 101);
  - an attached retry whose work expires while queued: zero dispatch, `REQUEST_EXPIRED`;
  - queued expiry;
  - service charged after expiry and after cancellation;
  - a guard recheck refusal releases the reservation (using a test guard);
  - waiter limit, `DEDUP_LIMIT` with tombstones kept, eviction → `PRIOR_WORK_CLOSED`;
  - a conflict leaves the entry unchanged;
  - `WORKER_CAPACITY`;
  - attempt reuse;
  - the registry refuses a closed run;
  - a helper clock based at 2⁶² (positive, int64-safe, nonnegative) gives identical outcomes.
- Must not: read wall time, call the detector under the lock, or emit `UNAVAILABLE`.

**T3 · Helper runtime and gRPC (about 450 lines).**

- Change `src/rpc.py`:
  - `InferenceService` follows the §2.3 entry pipeline with the ingress counter, worker threads, waiter events and the `add_callback` cancel;
  - `serve()` handles concurrency and drain;
  - add `call_attempt(channel_or_stub, ...) -> AttemptOutcome`, which replaces `unary_inference`;
  - relax `validate_response` to the contract and add the count bound.
- Change `src/detector.py`: split `check_header` out of `decode_jpeg`.
- Add `src/fake_detector.py`: deterministic, reads the digest and labels without weights.
- Change `src/__main__.py`:
  - `helper` gains `--config`, `--run-id`, `--closed-runs-file`, `--fault-plan`, `--allow-fault-injection` and `--detector {tiny,fake}` (fake requires the allow flag);
  - the Week 1 `remote` smoke gains `--run-id` and uses `call_attempt`, and `compare` keeps working.
- Add `tests/test_rpc_loopback.py`, using the fake detector:
  - every reachable reason, with code and detail;
  - `PERMISSION_DENIED` from a wrong peer configuration;
  - library `RESOURCE_EXHAUSTED` beyond the headroom and for an oversized message;
  - a non-JPEG and an over-pixel header give `INVALID_IMAGE` with zero dispatch;
  - `w` = entry + min(validity, timeout), in both orders;
  - a client cancel followed by attempt 2 gives `ATTACHED` with one dispatch;
  - `REPLAYED`;
  - `RUN_NOT_ACTIVE` after the stop file;
  - the smoke `remote` path.

**T4 · Requester state machine (pure; about 300 lines plus tests).**

- Add `src/requester_core.py`: `Observation` (R, D, F, C and the commit), local-lane state, the reserve, retry-gate and fallback decisions, the fixed `RoutePolicy` modes and the terminal reasons.
- Add `tests/test_requester_core.py`.
- Read: §2.4; contract §Clocks items 1–2 and 5 and the retry paragraph.
- Tests use a fake clock and a fake transport:
  - a retry only for `UNAVAILABLE` on attempt 1, parametrized over every other code and over invalid responses;
  - the attempt-2 identity;
  - retry fit at strict equality, with the reserve preserved and recomputed;
  - no third attempt;
  - the skip when `timeout ≤ 0`;
  - fallback feasible, infeasible and lane-full;
  - commit at `C − 1` versus `C`;
  - `LATE_DEADLINE` versus `LATE_FRESHNESS`;
  - dequeue at C;
  - a remote OK after the fallback commit is trace-only;
  - overflow;
  - one `app_terminal` per offer;
  - a reserve of 0 in `remote` mode;
  - a Pi clock based at 2⁶¹ and a patched wall-clock jump change nothing.

**T5 · Requester runtime and CLI (about 400 lines).**

- Add `src/requester.py`:
  - the in-flight thread pool and local worker threads;
  - schedule replay, reusing `profiling.load_jobs`, `start_anchor` and `sleep_until`;
  - transport over `call_attempt` on the run channel, with attempt 2 sent `wait_for_ready=True` per S0;
  - the Pi hooks and telemetry.
- Change `src/__main__.py`: the `requester` subcommand takes `--config`, `--mode`, `--dataset`, `--schedule`, `--run-id`, `--target-ip`, `--port`, `--fault-plan`, `--allow-fault-injection` and `--start-delay-ms`.
- Add `tests/test_requester_loopback.py`, against the fake-detector helper:
  - success in each mode;
  - with the helper absent, attempt 1 fails fast with `UNAVAILABLE`, attempt 2 waits until `timeout_2` and ends with library `DEADLINE_EXCEEDED`, and the fallback recheck follows the A8 resolution;
  - a tight profile causes no retry and gives `FALLBACK_INFEASIBLE`;
  - exactly one terminal per offer.

**T6 · Fault tools (about 300 lines).** Productize the S0 proxy.

- Add `src/fault_proxy.py`, an asyncio TCP proxy that listens on 127.0.0.1 and connects from a bound source address. Modes per connection:
  - `pass`;
  - `refuse`;
  - `reset_after` T ms after the request is forwarded;
  - `blackhole`;
  - `delay`: a fixed upstream delay d, in FIFO order.

  It emits `fault` events.
- Add `src/dedup_probe.py`: a timed script of crafted attempts (attempt, timeout, validity, identity and payload mutations, cancel-after), emitting `rpc_*` events.
- Add `tests/test_fault_proxy.py`: each mode produces the S0-observed code, and `delay` shifts the helper's view of the deadline by d.

**T7 · Trace checker (about 350 lines). Run-level summaries are deferred to Week 3.**

- Add `src/trace_check.py` with the command `python -m fleetmesh.trace_check --pi … --jetson … [--proxy …] --expect scenario.json`. It writes `check.json` and exits nonzero on any violation.
- Add `tests/test_trace_check.py` with synthetic positive and negative traces.
- Invariants:
  - schema and common fields; one run ID; strictly increasing `event_seq`; one `boot_id`/`process_id` per node per run;
  - intervals only within a node;
  - equal `proto_sha256`;
  - offers equal the schedule length, with exactly one `app_terminal` each;
  - `committed_ns < cutoff_ns`;
  - attempt ∈ {1, 2}; attempt 2 only after an attempt-1 `UNAVAILABLE` with a fitting gate; at most one fallback;
  - at most one Jetson `dispatch` per key, and none for refused keys or keys expired in the queue;
  - every dispatch has a `work_end` with `physical_done_ns`;
  - no `sent_ok` and no `cache_published` with a check time ≥ `work_expiry_ns`;
  - `sent_ok` requires `send_check_ns < waiter_deadline_ns`;
  - for accepting admissions, `work_expiry_ns − entry_ns = min(validity, rpc_remaining)`;
  - occupancy stays within `limits`;
  - every Pi OK joins a helper `sent_ok` or a replay with the same disposition;
  - **a helper `sent_ok` whose Pi `rpc_end` is non-OK is accepted and counted as `unobserved_send`, not as a violation (the cross-clock late result).**

**T8 · Scenarios, drivers and runbook (about 450 lines).**

- Add `src/acceptance.py` and `src/acceptance_scenarios.py`. The scenario catalog is data: config overrides, fault plan, proxy and probe scripts, schedule and expectations.
- Add `docs/runtime-acceptance.md`, and add the new modules and commands to the repository map. Its branch line is already fixed (`c4b210b`).
- **`workstation [--detector fake|tiny]`.** Runs the pip build check, the unit tests, each L scenario (helper, proxy and requester or probe as separate loopback processes) and the checker. It writes:
  - `README.md`, `commands.txt`, `revision.txt`, `digests.txt`;
  - `unit/`;
  - `scenarios/<id>/{config.json,pi.jsonl,jetson.jsonl,proxy.jsonl,check.json}`;
  - `summary.json`.

  It exits nonzero on failure and keeps failed attempts.
- **`boards --deployment <private file under runs/> [--only ids]`.** Runs over SSH, using no root.
  - **Preflight:**
    - the exact revision on both boards;
    - versions and `proto_sha256`;
    - the Jetson provider is CUDA under the approved pins, and the session providers are recorded;
    - the power mode is 25 W;
    - the link profile;
    - a firewall readback;
    - a run-channel reconnect probe. If its p99 exceeds `CONNECT_ALLOWANCE_MS`, the run stops and goes back to the owner.
  - **Each scenario:**
    1. Start the helper with a fresh run ID.
    2. Run the proxy and the requester or probe on the Pi.
    3. Write the stop file.
    4. Fetch the traces.
    5. Run the checker.

  Repeats come from the approved Q3 parameters.
- Done when the workstation driver passes and `boards --only B01` passes against loopback stand-ins.

## 5. Test strategy

| Layer | Where | Clock | Purpose |
| --- | --- | --- | --- |
| W · unit | Workstation | Injected fake | Exact boundaries (`=C`, `=E`, `=w`), state tables, every code, one terminal |
| L · loopback | Workstation, real gRPC, separate processes, fake detector | Real monotonic | Wire, rich errors, library limits, proxy faults, cancel and attach, drivers |
| B · board | Pi requester, probe and proxy; Jetson helper (CUDA); direct link | Each host's own | The same transitions under real clocks with the approved margins; the milestone's physical traces |

- Exact-boundary semantics are proven at layer W only.
- Every attempt gets a new run directory. Wire run IDs are per scenario, and evidence run IDs are directory names.
- Workstation and board evidence are labelled separately.
- One owner board session covers the Q1 profiling and the helper-port firewall `sudo`.
- A second session runs the Week 2 board suite: 17 scenarios plus 6 extra repeats, about 23 helper starts. CUDA session start-up dominates, at an estimated 20–30 minutes.

## 6. Failure-injection matrix

Layers are W, L and B. The E4 timings use the approved scale on L and B.

| ID | Case | Injection | Layers | Expected evidence |
| --- | --- | --- | --- | --- |
| F1 | Queued work expires | `after_inference_delay` on the head item | W L B | Tail `queue expire`, `REQUEST_EXPIRED`, zero dispatch for the tail, reservation released |
| F2 | E4-2a: completion after E with a live retry | Probe cancels attempt 1, attaches attempt 2, completion stretched past E + margin | W L B | Zero OK and zero publication, `REQUEST_EXPIRED`, one dispatch, `service_ns` through physical completion |
| F3 | E4-2b: publication at or after E | `before_publish_delay` | W (exact) L B | As F2 |
| F4 | E4-2c: send delayed to E, then a further matching submission | `before_send_delay` | W (exact) L B | `REQUEST_EXPIRED`, no replay at or after E |
| F5 | Expired at entry; validity vs RPC timeout in both orders | Probe | W L B | No admission; `E − entry = min(...)` |
| F6 | Pi cutoff and freshness | `before_commit_delay`; F < D profile | W (exact) L B | `late`, `LATE_DEADLINE`/`LATE_FRESHNESS`, never committed at or after C |
| F7 | Helper overload | Concurrent probe burst; `max_pending=0` | W L B | `QUEUE_LIMIT`, `WORKER_CAPACITY`, `INGRESS_LIMIT`, library refusal beyond headroom, caps held, refused keys never dispatched |
| F8 | Pi overload | Local-mode burst | W L B | `REQUESTER_OVERFLOW`/`LOCAL_QUEUE_LIMIT`, one terminal each |
| F9 | Dedup and cache bounds | Small `dedup_max_keys`, `cache_max_entries=1`, a third waiter | W L B | `DEDUP_LIMIT` with tombstones kept, `PRIOR_WORK_CLOSED`, waiter limit |
| F10 | UNAVAILABLE before delivery | Proxy `refuse` for connection 1; helper down | W L B | Attempt 2 (run channel, `wait_for_ready=True`) `EXECUTED` origin 2. Tight profile: no retry, then fallback or `FALLBACK_INFEASIBLE`. No third attempt. |
| F11 | Reset after admission | Proxy `reset_after` | L B | S0 (workstation) shows `UNAVAILABLE`: attempt 2 `ATTACHED`/`REPLAYED` origin 1, one dispatch. If the boards instead show another code, record it, no retry, fallback per mode, and report to the owner. |
| F12 | Non-retryable outcomes | `blackhole`; `fail_execution`; refusal; invalid response | W (all codes) L B (subset) | Zero attempt-2 RPCs, fallback per mode |
| F13 | E4-1: attach before E | Probe cancels attempt 1, sends attempt 2 | W L B | `ATTACHED` origin 1, one dispatch |
| F14 | E4-3a/3b: replay with zero waiters; retry after E | Probe | W L B | `REPLAYED` origin 1; after E, `REQUEST_EXPIRED` with no redispatch and the tombstone kept |
| F15 | Identity conflict | Probe mutates observation or digest under the same key | W L B | `ALREADY_EXISTS`/`IDENTITY_CONFLICT`, original completes unchanged |
| F16 | Execution failure | `fail_execution`, then a retry | W L B | `INTERNAL`/`WORK_EXECUTION_FAILED`, the stored reason returned, no redispatch |
| F17 | Remote OK after a fallback commit | Fake transport | **W only** (sequential mode cannot produce it on boards) | Trace-only, one terminal |
| F18 | Clock-domain mismatch | Helper base 2⁶² and Pi base 2⁶¹ (positive, nonnegative traces); wall-clock jump; natural boot offsets on boards; helper restart mid-run; checker negatives | W L B | Identical decisions; restart with the same run ID refused; old run gets `RUN_NOT_ACTIVE`; mixed domains rejected |
| F19 | Bad input | Probe: digest, manifest, zero IDs, missing observation, attempt 0/3, missing validity, **non-JPEG and over-pixel header (pre-admission)**, oversized, unknown run, wrong peer | W L B | Typed status and detail (library for oversized; `PERMISSION_DENIED` for peer), **zero dispatch**. Valid-header corrupt body (W L): one dispatch, `INVALID_IMAGE`. |
| F20 | Bad response at the Pi | Fake transport: identity, missing field, box range, unknown disposition, origin ∉ {1, 2}, count > max, malformed detail | W | Invalid-attempt event, no retry, fallback per mode |
| F21 | Cross-clock late result | Proxy `delay` d (`F21_PROXY_DELAY_MS`, Q3) plus `before_send_delay` so the helper sends just before w, after the Pi deadline | W L B | Pi `DEADLINE_EXCEEDED` (library), helper `sent_ok`, checker counts `unobserved_send`, no commit from it |
| F22 | Attached retry expires while queued | Head item stretched; key admitted, attempt 1 cancelled, attempt 2 attached, E passes in queue | W L B | `queue expire`, `REQUEST_EXPIRED` to attempt 2, zero dispatch for the key |

Board scenarios (repeats are proposals pending Q3):

| ID | Covers | Repeats |
| --- | --- | --- |
| B01 | Matched success, local and remote, empty and non-empty, compared at the approved 1e-3 tolerance (Pi CPU vs Jetson CUDA) | ×1 |
| B02 | F19 | ×1 |
| B03 | F15 | ×1 |
| B04 | F7, F1 | ×1 |
| B05 | F8 | ×1 |
| B06 | F10 | ×1 |
| B07 | F11 | **×3** |
| B08 | F12, F16 | ×1 |
| B09 | F13 | ×1 |
| B10 | F2–F4 | **×3** |
| B11 | F14 | **×3** |
| B12 | F6 | ×1 |
| B13 | F5 | ×1 |
| B14 | F18 restart | ×1 |
| B15 | F9 | ×1 |
| B16 | F21 | ×1 |
| B17 | F22 | ×1 |

## 7. Exit criteria (Milestone 2)

1. **Code.**
   - The branch is merged in the stated format after review passes P1–P4.
   - `pip install -e .` builds stubs on the workstation, the Pi and the Jetson.
   - `proto_sha256` is equal everywhere, pinned grpcio, grpcio-tools and protobuf versions are recorded, and cross-node calls succeed.
   - Descriptor digests are recorded as diagnostics.
2. **Workstation evidence.** `runs/week2-workstation-<rev>-<UTC>/`: every W and L row in §6 passes, with zero checker violations. The S0 findings are referenced.
3. **Board evidence.** `runs/week2-direct-<rev>-<UTC>/` at the same revision, with the Jetson on CUDA under the approved pins at 25 W: B01–B17 pass at the approved repeats with zero violations. Across all runs:
   - one `app_terminal` per offer;
   - occupancy within caps;
   - at most one dispatch per key;
   - no OK or publication at or after E;
   - a retry only after a fitting `UNAVAILABLE`;
   - at most one fallback;
   - both a feasible-fallback case and an exhausted-budget case are shown.

   Disrupted runs are retained. A repeat that lands within the margin is reported to the owner, not re-scaled.
4. **Spec mapping.** Each run README maps its scenarios to S3 and S5–S8 and to the contract failure table.
5. **QA.** QA reruns both drivers at the exact revision under new run IDs and spot-checks the raw traces independently. Major findings follow the AGENT.md remediation loop.
6. **Docs.**
   - The contract addendum is reviewed.
   - `docs/runtime-acceptance.md` and the repository map are updated.
   - The commissioning record lists Q1–Q3 with dates, the profile digest (`test-provisional`) and the run IDs.
   - Nothing is described as frozen.

## 8. Owner questions (asked one at a time; Q1 and Q2 now, Q3 at T0b)

**Q1 · Sequencing and Week 1 tools.** The provider question is already settled by the owner's 2026-11-27 approvals: CUDA is primary with approved pins, cross-provider tolerance is 1e-3 with TF32 on, the Jetson runs at 25 W, and TensorRT is deferred. What remains open is the order of work. The Week 2 board settings need the CUDA service time and the RPC overhead under load, and neither has been measured yet.

- **Recommendation.**
  1. Implement and run the workstation suites now.
  2. First run the remaining Week 1 CUDA warm and remote-load measurements at the Week 1 revision, in one board session together with the firewall `sudo`.
  3. Then run the Week 2 board acceptance on CUDA at 25 W.
  4. Keep `profiling remote`, `summarize` and `pair` at the Week 1 revision, and port them to schema-v1 traces in Week 3 for calibration.
- **Tradeoff.** One board session gates the Week 2 exit, and the evidence chain spans two revisions. In return, the margins and the retry-fit values rest on measured CUDA and RPC data.
- **Alternative.** Board acceptance now, on CPU with warm-only values. This is faster, but the values are guesses on a provider that is not the primary one. B06–B12 would likely need a rerun on CUDA.

**Q2 · Fault injection for board evidence.**

- **Recommendation.** Use in-tree hooks that stay inert unless `--allow-fault-injection` and a plan are given.
  - The plan digest is recorded in `run_start`, with one `fault` event per injection.
  - Week 3/4 evaluation tooling rejects fault plans **only for E1–E3 runs**, so the Week 4 E4 fault runs stay possible.
  - A userspace TCP fault proxy on the Pi handles transport faults and records `transport_path=fault-proxy`.
- **Tradeoff.** The shipped runtime carries inert test paths, and the transport-fault scenarios add a proxy hop on the Pi.
- **Alternative.** Root-level `iptables`/`netem`. That needs `sudo` per session, cannot place a reset after admission, and does not cover publication or send delays. Workstation-only timing faults are another option, but they weaken the "two-board failure traces" exit.

**Q3 · Test-provisional profile and run parameters (asked at T0b, with evidence).**

- **Recommendation.** Approve the T0b package as test-only and not frozen. It contains:
  - every §3 setting, filled from cited run IDs;
  - the E4 scale (10 ms per unit);
  - the boundary margin, from the CUDA service spread;
  - repeats of ×3 for B07, B10 and B11 and ×1 for the rest;
  - `CONNECT_ALLOWANCE_MS`, the board preflight's connect-time limit;
  - `F21_PROXY_DELAY_MS`, the proxy delay d for F21.

  Any later change, such as widening the scale after a margin miss, comes back to the owner.
- **Tradeoff.** One more approval step, in exchange for no self-authorized run parameters.
- **Alternative.** Approve the settings and leave the run parameters to the Planner. This is faster, but it conflicts with AGENT.md's rule that run parameters need approval before freeze.

## 9. Items for the Reviewer (Planner-specified, not owner decisions)

These are all **[R]** items in §2, specifically:

- the run gate and closed-run registry (former D3);
- the attempt-2 channel as settled by S0 (run channel, `wait_for_ready=True`);
- the fallback handoff gap after a full-length remote wait (A8);
- `PERMISSION_DENIED` without a detail;
- the pre-admission header check, and `INVALID_IMAGE` after dispatch for corrupt bodies;
- the relaxed Pi origin rule;
- descriptor digest as a diagnostic only;
- the new reason assignments;
- the helper never emitting `UNAVAILABLE`;
- attempt reuse;
- cache retention bounded by E;
- the definition of physical completion;
- the strict reserve, retry-fit and fallback inequalities;
- the ingress split;
- the added events and Pi terminal reasons;
- the checker's `unobserved_send` rule;
- the units.

## 10. Risks and assumptions

- **A1/A2 (S0, settled on the workstation).** S0 (`week2-s0-20261126T233726Z`, Windows 11 loopback, grpcio 1.73.1, n=20) returned `UNAVAILABLE` for every case: refused connect, reset after admission with the server having seen the request, upstream FIN, process kill (`Popen.kill`, i.e. TerminateProcess, not POSIX SIGKILL) and `stop(0)`. The contract stands: retry on `UNAVAILABLE`, and F11 expects `ATTACHED`/`REPLAYED` with one dispatch. Attempt 2 uses the run channel with `wait_for_ready=True` (§2.4). Both results are workstation-only and must be re-confirmed on the Linux boards in the board session (B06, B07).
- **A8 (fallback after a full-length remote wait).** An attempt that runs to its timeout ends at or after `W_k = C − reserve(t_s)`, so the strict recheck `t + reserve(t) < C` fails while the lane is unchanged. Blackhole, a slow helper and attempt 2 waiting on an unreachable helper would all end `FALLBACK_INFEASIBLE`. Proposal for P1: a placeholder `HANDOFF_ESTIMATE` subtracted from the caller wait, with the value approved in Q3. Settle it before T4.
- **A3.** `add_callback` fires promptly on a client cancel. B09 measures the time from cancel to `waiter_end`.
- **A4.** GIL contention inflates Pi validation time. It is measured, and the result feeds `VALIDATION_ESTIMATE`.
- **A5.** Board jitter versus the approved margin. A repeat that lands within the margin is recorded as disrupted and reported to the owner with a proposed scale. The scale is never widened unilaterally.
- **A6.** Preflight checks the Jetson power mode (25 W, approved 2026-11-27; MAXN needs a separate approval) and the CUDA provider set, and the run fails on a mismatch. Node placement on CPU inside a CUDA session is taken from the Week 1 provider probe at the same pins.
- **A7.** CUDA session start-up time per helper start lengthens the board session. If it is excessive, the Reviewer may revisit the run-gate mechanism (one run per process).

## 11. Execution sequence

1. The owner answers Q1 and Q2. S0 runs in parallel, because it is independent of the answers.
2. T0a, then T1 and T2, then P1. Then T3, T4 and T5, then P2. Then T6, T7 and T8, plus the workstation run, then P3.
3. Owner board session (Q1): firewall `sudo` and the Week 1 CUDA warm and load profiling at the Week 1 revision.
4. T0b, then Q3 approval.
5. Deploy the exact revision on both boards and run the board driver.
6. P4 and QA rerun. Merge (`--no-ff`) and delete the branch. Record the decisions and run IDs.
7. Milestone handoff to the owner: revision, what ran on each board, evidence paths, review and QA results, and open approvals.
