# FleetMesh Checkpoint 1 architecture and contracts

## Topology and ownership

~~~mermaid
flowchart LR
  subgraph A["Raspberry Pi 5 8 GB · Requester"]
    O["COCO replay and scheduled releases"] --> P["Placement and deadline budget"]
    P --> L["Bounded FIFO and local ONNX worker"]
    P --> C["gRPC client"]
    L --> V["Validate and commit one outcome"]
    C --> V
    V -->|"Eligible fallback"| L
  end
  subgraph B["Jetson Orin Nano 8 GB · Helper"]
    G["gRPC Infer endpoint"] --> D["Identity, admission and deduplication"]
    D -->|"New admitted work"| W["Bounded FIFO and borrowed ONNX worker"]
    D -->|"Refusal, attachment or replay"| G
    W -->|"Worker outcome"| D
    F["Independent periodic YOLOX-Tiny foreground"] --> M["Foreground and resource monitor"]
    M --> D
  end
  C -->|"Infer over isolated Ethernet"| G
  G -->|"Result or structured error"| C
  P --> T["Telemetry and evaluation"]
  V --> T
  D --> T
  W --> T
  M --> T
~~~

The Pi owns releases, placement, result validation and application commit. The Jetson owns helper admission, deduplication, queue dispatch, and foreground timing. Both endpoints run Python and ONNX Runtime. The Jetson binds its gRPC endpoint to the isolated test interface and uses the firewall to restrict ingress to the statically configured Pi. The service accepts original JPEG observations for preinstalled, allowlisted YOLOX-Tiny artifacts. The Pi also installs YOLOX-Nano for the separate fallback experiments. Routing and work are local to the testbed. Model providers, artifact digests, link addresses and effective settings belong to the deployment manifest.

~~~mermaid
sequenceDiagram
  participant P as Pi requester
  participant L as Pi local worker
  participant G as Jetson gRPC endpoint
  participant H as Jetson admission and deduplication
  participant W as Jetson borrowed worker
  P->>P: Release observation and estimate eligible routes
  alt Local route
    P->>L: Enqueue within bounds and cutoff
    L-->>P: Local outcome
  else Remote route
    P->>G: Infer with immutable identity, attempt, and remaining validity
    alt Request delivered
      G->>H: Check input, identity, caller budget and admission
      alt New admissible work
        H->>W: Queue, recheck, and dispatch once
        W-->>H: Worker outcome
        H-->>G: Outcome for this waiter
      else Matching retry
        H-->>G: Attach to admitted work or replay a valid success
      else Rejected
        H-->>G: Structured failure
      end
      G-->>P: Result or status when received within caller wait
    else Unavailable or timed out
      P->>P: Record RPC outcome
    end
    P->>P: Validate remote outcome and recalculate remaining budget
    opt UNAVAILABLE and one retry can fit
      P->>G: Infer with same logical identity and incremented attempt
      G-->>P: Retry outcome if delivered within its wait
    end
    P->>P: Check the logical remote outcome after any retry
    opt No valid remote result and fallback can fit
      P->>L: Enqueue one eligible local attempt
      L-->>P: Fallback outcome
    end
  end
  P->>P: Validate candidate and commit only while strictly before cutoff
  P->>P: Emit one application terminal event
~~~

The Jetson foreground stream releases jobs on its own schedule through all branches. A timeout can occur before a response from an admitted request or a refusal reaches the Pi. The caller's terminal state only ends its own wait. A physically active task retains its worker slot and resource charges through completion.

## Version 1 wire contract

The service path is **/fleetmesh.v1.InferenceService/Infer**. Use the following proto3 definitions. The package identifies the wire major version. Additive optional fields may extend v1 without changing existing field meanings. Keep existing tags stable and reserve retired tags. Reject unknown or unspecified enum values in fields required to interpret an outcome. [Version 1 runtime details](#version-1-runtime-details) specify the status mapping, state rules, trace fields and configuration that implement this contract without changing the wire.

~~~proto
syntax = "proto3";

package fleetmesh.v1;

service InferenceService {
  rpc Infer(InferRequest) returns (InferResponse);
}

message AttemptIdentity {
  bytes run_id = 1;
  bytes request_id = 2;
  optional uint32 attempt_number = 3;
  optional uint64 observation_id = 4;
  bytes jpeg_sha256 = 5;
  bytes model_manifest_sha256 = 6;
}

message InferRequest {
  AttemptIdentity identity = 1;
  bytes jpeg = 2;
  optional uint64 remaining_validity_ns = 3;
}

message Detection {
  optional uint32 class_id = 1;
  optional float confidence = 2;
  optional float xmin = 3;
  optional float ymin = 4;
  optional float xmax = 5;
  optional float ymax = 6;
}

enum WorkDisposition {
  WORK_DISPOSITION_UNSPECIFIED = 0;
  EXECUTED = 1;
  ATTACHED = 2;
  REPLAYED = 3;
}

message InferResponse {
  AttemptIdentity identity = 1;
  repeated Detection detections = 2;
  optional WorkDisposition disposition = 3;
  optional uint32 origin_attempt_number = 4;
}

enum FailureReason {
  FAILURE_REASON_UNSPECIFIED = 0;
  MALFORMED_REQUEST = 1;
  INVALID_IMAGE = 2;
  DIGEST_MISMATCH = 3;
  MODEL_NOT_ALLOWED = 4;
  RUN_NOT_ACTIVE = 5;
  IDENTITY_CONFLICT = 6;
  INGRESS_LIMIT = 7;
  QUEUE_LIMIT = 8;
  WORKER_CAPACITY = 9;
  DEDUP_LIMIT = 10;
  FIXED_ALLOWANCE = 11;
  FOREGROUND_RISK = 12;
  STALE_FOREGROUND_STATE = 13;
  REQUEST_EXPIRED = 14;
  PRIOR_WORK_CLOSED = 15;
  WORK_EXECUTION_FAILED = 16;
  CALL_CANCELLED = 17;
}

message InferenceFailure {
  optional FailureReason reason = 1;
  AttemptIdentity identity = 2;
}
~~~

| Field | Required v1 meaning |
| --- | --- |
| Identity | Require an identity message. Run and logical request IDs are nonzero 16-byte opaque values. Run IDs identify trial instances and request IDs are unique within a run. Use raw bytes on wire and lowercase hex in traces. The observation ID is the COCO image ID as an unsigned integer. Presence is required, including when its value is zero. The first remote attempt has number 1 and its only possible retry has number 2. |
| Digests and payload | Both digests are raw 32-byte SHA-256. Hash the exact original JPEG bytes and verify after applying receive and image-size limits. Hash the exact pinned manifest file bytes to identify the ONNX artifact, input contract, shared label map and postprocessing. Both boards verify the content addresses declared inside the manifest. Provider metadata belongs to the deployment record. |
| Time budget | Require present positive remaining_validity_ns, measured in nanoseconds on the Pi immediately before submission. A finite gRPC deadline is required for every attempt. |
| Detection | All six fields must be present. Class IDs are the zero-based indices of the shared versioned label map, including class 0. Confidence is finite in [0,1]. Box coordinates are finite fractions of the original decoded image width or height with 0 ≤ xmin < xmax ≤ 1 and 0 ≤ ymin < ymax ≤ 1. Undo preprocessing coordinates before normalization. The shared manifest fixes the detector's output filtering and COCO category mapping. |
| Success | OK carries one InferResponse, including the submitting attempt's exact identity, present disposition, and present original execution attempt number. An empty detection list is valid. EXECUTED and ATTACHED identify a response from the admitted execution, and REPLAYED identifies stored completion. The original execution attempt is the one that created the logical entry. |

Successful helper execution supplies structurally valid output. The Pi verifies the full echoed identity against the waiter, including both digests and observation ID, and validates result shape, class mapping, freshness and deadline. Offline scoring separately measures detection correctness. Presence of every listed mandatory field is checked explicitly. For bytes the required length rules establish presence. Non-OK responses carry no InferResponse. Malformed or inconsistent outcomes become invalid-attempt events and follow the selected policy's local fallback rule.

### gRPC status and details

Application-generated non-OK statuses carry a google.rpc.Status with matching canonical code and one packed fleetmesh.v1.InferenceFailure detail. Use the standard rich-error metadata and type URL for that message. Include the full attempt identity only when its identity fields are structurally valid. Reason is required in a generated detail. Library and transport errors may carry only a canonical status. The client records that distinction. [gRPC richer error model](https://grpc.io/docs/guides/error/).

| gRPC status | Detail reason or origin | Pi behavior |
| --- | --- | --- |
| OK | Valid response envelope. | Validate and try to commit. |
| INVALID_ARGUMENT | MALFORMED_REQUEST, INVALID_IMAGE or DIGEST_MISMATCH. | Record the failure and consider policy-eligible fallback. |
| FAILED_PRECONDITION | MODEL_NOT_ALLOWED, RUN_NOT_ACTIVE or PRIOR_WORK_CLOSED. | Record the failure and consider policy-eligible fallback. |
| ALREADY_EXISTS | IDENTITY_CONFLICT for one run/request key with different immutable identity. | Record the conflict and consider policy-eligible fallback. |
| RESOURCE_EXHAUSTED | INGRESS_LIMIT, QUEUE_LIMIT, WORKER_CAPACITY, DEDUP_LIMIT, FIXED_ALLOWANCE, FOREGROUND_RISK or STALE_FOREGROUND_STATE. Framework-level size limits may omit detail. | Record the refusal and consider policy-eligible fallback. |
| DEADLINE_EXCEEDED | REQUEST_EXPIRED on the helper or deadline reported by the RPC stack. | Record where observed and consider policy-eligible fallback with a fresh budget check. |
| INTERNAL | WORK_EXECUTION_FAILED. | Record execution failure and consider policy-eligible fallback. |
| CANCELLED | CALL_CANCELLED or RPC stack cancellation. | Record cancellation. A terminal application outcome stays terminal. |
| UNAVAILABLE | RPC connectivity or service unavailability. | The single retry is allowed only if it fits, followed by the policy's fallback rule if the logical remote route fails. |
| Other canonical error | Framework, network or unexpected status. | Record the canonical code and treat the attempt as failed. |

Disable automatic retries and hedging. The Pi applies the one explicit retry. Use UNAVAILABLE for connection or service unavailability. Ordinary refusal, overload, expiration, model failure and identity mismatch use their mapped codes. The rich detail is diagnostic evidence, and the canonical status controls the retry decision.

## Clocks, deadlines and execution

Let R be the scheduled observation release on the Pi's monotonic clock, D its application deadline and F its freshness cutoff. Derive D and F from R and the frozen duration settings. Use C = min(D,F) for all attempts and the final application decision. Release eligible execution work at or after R. Replay can preload the input manifest and source bytes before R. Record offered observations at their scheduled release even when overload prevents execution. At or beyond C, refuse or expire pending work and reject application output.

1. The scheduler estimates comparable finish times from calibrated profiles, current Pi queue state and recent remote replies, with no Jetson queue polling in the primary policies. Use the conservative calibrated estimate when current remote feedback is stale or missing. Include preparation, queueing, transfer, inference, and result validation. Base eligibility requires positive observed time, model and route availability, and applicable capacity. B0 and B1 constrain routes to their named device. B2 chooses the faster otherwise eligible estimate without screening it against the cutoff. B3 and B4 additionally screen projected completion strictly against the effective cutoff for local work and against the caller-wait limit for remote work. They share the same eligible-fastest rule and fallback settings. B5 prefers an eligible remote choice. Break estimated ties in favor of local.
2. For a policy with sequential fallback, reserve the profiled interval for one local attempt when local completion is estimated feasible. The reserve accounts for the local queue and validation. Cap the remote caller wait at C minus that reserve. When no feasible local fallback exists, remote can use the remaining validity. B1 reserves no local time. After choosing remote, recompute the available wait immediately before dispatch. When it is already exhausted, skip the call and trace the budget decision. Check immediately for a feasible local attempt in a policy that permits fallback. Recheck actual time, queue eligibility and the profiled local budget on each remote failure before enqueuing fallback. Invoke at most one local fallback after the logical remote route fails. A local-first attempt is terminal for these policies.
3. For each remote attempt, set a gRPC timeout from the remaining caller-wait budget and send the remaining time to C. The Jetson samples its own monotonic clock at request entry. Its waiter deadline is the entry time plus the smaller of the declared remaining validity and the positive RPC time remaining at entry, rounded down to whole nanoseconds. An expired context cannot admit work. The first admission fixes the original helper work expiry at that first waiter's deadline. Attachment or replay leaves that expiry and physical capacity accounting intact. No cross-host timestamp subtraction is required.
4. Before execution, recheck work expiry, current capacity and the applicable admission guard. Expire or refuse the queue head when it cannot be dispatched safely. The coordinator permits OK or cache publication only for valid output whose physical completion, including postprocessing, occurred strictly before original work expiry. Check the helper monotonic clock at cache publication and again at each successful send, including replay. Both operations require time strictly before original work expiry, and each send also requires a live receiving waiter strictly before its own deadline. If work expires before successful completion or publication, the coordinator closes it as expired. Deliver DEADLINE_EXCEEDED with REQUEST_EXPIRED to a still-live waiter whose success is barred by work expiry, including after original work expiry. Keep the running work slot and charge actual service through physical completion even when work expires or callers time out or cancel. Foreground jobs run independently. Already running ONNX work may be nonpreemptible.
5. Validate a returned result and use a single atomic commit point on the Pi, with a final monotonic clock read and strict comparison to C inside that critical section. A result completing final validation at or after C is late. The Pi records exactly one terminal outcome per observation. Later or losing outcomes are trace events only.

For the one retry, only an observed UNAVAILABLE may lead to a second attempt while the logical route remains active. Recompute the remaining caller budget and require the estimated remote attempt to fit while preserving any fallback reserve. Reuse all immutable identity fields and JPEG bytes, increment the attempt number, and update only the relative budget and RPC deadline. The logical cutoff stays fixed. A transport failure or cancellation never proves that inference stopped on either board.

The separate immediate parallel variant submits local Nano and remote Tiny attempts without waiting on either. Apply the same validity and work bounds. A remote refusal leaves the local branch running. The first result to pass validation and commit within C wins. Withdraw queued losing local work and end redundant RPC waits where possible. Retain occupancy and trace work that already started until it finishes, including losing results and their measured service. The sequential Nano variant reserves the profiled local Nano interval and records the Nano manifest identity for its fallback output.

## Bounded work, duplicates and admission

The Pi and Jetson each use bounded FIFO inference queues with explicit maximum pending jobs and active workers. Check size and count limits before accepting work with bounded gRPC messages, bounded handler concurrency, decoded-image dimensions, detection count and memory. Coordinator-owned admission atomically reserves the relevant slot, policy allowance and dedup entry before enqueue or refuses with a reason. Release unspent reservations on refused or expired queued work. A dequeue rechecks request validity and admission conditions. Each queued work item dispatches once, and independently scheduled foreground work keeps its own queue, timing and trace accounting.

Deduplicate on (run_id, request_id) in one helper state domain. A logical entry stores observation ID, JPEG digest and model-manifest digest. Reject a conflicting immutable identity without changing the entry. Validate the JPEG digest for each submission, including retry. Each waiter retains its own attempt identity and deadline.

- A new admissible logical request creates one queue item. If the first observed attempt is 2, it may create that item because the initial RPC may never have reached the Jetson.
- A matching request attaches to active work only before original work expiry, within its own RPC budget and the waiter limit. A closed or expired entry cannot reopen through attachment. The original entry owns work, queue position and expiry. Waiter cancellation or timeout removes only that waiter, and admitted queued work checks original expiry even with no waiters.
- Publish a valid result to the cache only if physical completion including postprocessing and publication both occur strictly before original work expiry. This is allowed with zero live waiters within the cache count, byte and retention limits. A matching live waiter may replay a retained result only strictly before original work expiry and its waiter deadline. Use its own attempt identity and the original execution attempt. Expired work yields no OK or cache publication.
- Retain a compact fingerprint and terminal marker for admitted keys through the configured run horizon, including work marked REQUEST_EXPIRED and entries whose cached result is evicted. A matching terminal key without a replayable result reports its stored failure reason or PRIOR_WORK_CLOSED. These keys never dispatch again within that run. Bound the ledger by a profiled maximum unique keys per run. At capacity refuse new keys, preserving old tombstones. Close the active run before reset and refuse closed or unexpected run IDs. Keep a restarted helper closed to the failed run and resume with a fresh run ID.

For **B3**, account for the fixed allowance as reserved borrowed service estimates for queued and active work plus actual completed borrowed service charged in the frozen rolling window. Reserve before enqueue. Count a completed charge when its Jetson-monotonic completion time is within the rolling window, excluding the window start boundary. Measure service from worker dispatch through physical completion, including worker-side preparation and output processing. Keep a running reservation at least as large as elapsed borrowed service when work overruns its estimate. At completion replace its reservation with the actual service interval charged at completion. Recheck at dispatch and refuse work that would leave the configured budget exceeded. Expired work that never ran releases its reservation. Trace reservations, charges and overruns.

For **B4**, use only foreground state observable at the decision. The monitor supplies sample time, queued and running foreground work, releases, deadlines, estimated remaining service, and the next scheduled release. Evaluate the fit on one conservative service timeline. Start its cursor at the decision time plus the estimated remaining service of committed borrowed work, the candidate's service estimate, and the calibrated safety margin. Count the candidate once. Include estimated remaining nonpreemptible blocking in the committed service. Walk observed unfinished foreground jobs and the next scheduled job in release order. For each job, advance the cursor to the later of the cursor and scheduled release, then add its remaining service estimate. Require every projected completion to be strictly before its deadline. Refuse when inputs are stale, missing or a job fails the fit test. Recheck immediately before dispatch, trace which foreground release and slack drove the decision, and refuse if conditions changed. The test guards against empirically estimated interference. Periodic overruns and measured misses remain valid evaluation outcomes.

## Trace contract and failure coverage

Write UTF-8 JSON Lines with one object per event. The required common fields are schema_version (integer 1), event_type (string), run_id (hex string), node (string, pi or jetson), event_seq (increasing integer on that node within the run) and monotonic_ns (integer). Nanoseconds and counts are nonnegative integers. Booleans are true/false and rates retain units in aggregate outputs. Use a field only on events for which it applies. A missing measurement is absent with an associated reason when needed. IDs and digests use the wire-equivalent lowercase hex format. Correlate cross-node records by run and request IDs and attempt number, then use host-local differences for time intervals.

| Event family | Required event data beyond the common record |
| --- | --- |
| run_start, run_end | Policy or variant, seed, revision, config/model/data digests, boards, software and providers, impairment settings, trace/replay IDs, freeze settings, completion or disrupted run outcome. |
| offer, placement | Request and observation IDs, JPEG digest and model, scheduled release, D, F, C, actual handling time, eligible routes and exclusion reasons, estimated local and remote costs, queue state, estimate age/source, planned fallback reserve and decision. |
| rpc_start, rpc_end, result_validation | Attempt identity, open/close time, requested wait and remaining budget, encoded bytes and outcome, canonical status, status source and reason if available, disposition/origin attempt for successes, validation time and outcome. |
| admission, queue, dispatch, work_end | Logical and attempt IDs, accept/refuse/attach/replay and reason, helper expiry, queue and worker occupancy, arrival, enqueue, dispatch, decode/preprocess, inference and postprocessing intervals where executed, service and guard details, dedup and cache disposition, physical completion and cache-publication time where applicable, and losing/cancelled work. Include equivalent local worker events. |
| app_terminal | Request and observation IDs, success or failure reason, terminal time and cutoff, winner route/model/attempt if present, fallback/retry decision, final validation and commit outcome. |
| foreground_release, foreground_terminal, resource_sample | Foreground job ID, scheduled release and deadline, actual start/end or missed reason, provider activity, backlog/slack/sample age, resource measurements and measurement provenance. |

Record one application terminal event for every offered observation. A foreground job misses when it completes at or after its deadline or lacks completion by the deadline. Track later physical completion separately. Preserve warm-up, drain and run boundaries. Derive requester success latency and terminal-failure latency separately from scheduled release. Measure network transfer directly when instrumentation is available. Otherwise label the requester round-trip residual after subtracting only measured, nonoverlapping helper intervals as unattributed, with its possible serialization, network and scheduling components.

| Failure or race | Evidence from an acceptance run |
| --- | --- |
| Bad input, identity or model | Typed error for safe admission failure, zero borrowed dispatch, and requester rejects mismatched or malformed output. |
| Overload, fixed allowance or foreground change | Correct refusal cause, FIFO occupancy within caps, guard recheck before use, and foreground job evidence. |
| Unavailability, disconnect or timeout | Correct code and budget gate, at most one eligible UNAVAILABLE retry, feasible local fallback and an exhausted-budget failure. |
| Duplicate, expiration or caller cancellation | Attach or replay by identity and attempt, cap retained state, reject conflicts and expire stale queued work. Run the E4 original-expiry cases for timely attachment, late completion or publication, and replay after all waiters leave. Verify one dispatch and retain actual physical service charges and the terminal marker. |
| Invalid, stale or late result | Detect malformed boxes, wrong identity, late application deadline, separate freshness cutoff and exact-boundary failures. |
| Parallel winner and losing work | Commit once, local continues after remote refusal, queued losers can be withdrawn and running losers remain in the trace until physical completion. |

See the [specification](specification.md) for acceptance requirements and the [implementation and evaluation plan](implementation-and-evaluation-plan.md) for policy comparisons and frozen run settings.

## Version 1 runtime details

Status: Week 2 (Milestone 2) runtime specification, under independent review. These are routine details within the approved design above: status mapping, helper and requester state rules, trace fields and configuration. No `.proto` field changes. Named settings in `UPPER_CASE` are placeholders. Their values come from a `test-provisional` profile that the owner approves separately, and nothing in this section is frozen.

Notation. All times are integer nanoseconds on the acting node's monotonic clock. `t` is a fresh clock read at the point described. Inequalities are exact as written: `<` never becomes `≤`.

### Units and compatibility

- Wire and trace values use integer ns. Configuration files use integer ms for durations and plain integers for counts and bytes. The configuration loader converts each duration once (`ns = ms × 1 000 000`). No other code converts units.
- Each node's `run_start` records `proto_sha256` (SHA-256 of the `src/inference.proto` source bytes, equal on every node), `grpcio_version`, `grpcio_tools_version` and `protobuf_version` (equal to the pinned requirements), and `wire_descriptor_sha256` (diagnostic only, because the serialized descriptor can differ between grpcio-tools versions). Successful cross-node calls complete the compatibility evidence.

### Validation

- An identity is structurally valid when it is present, `run_id` and `request_id` are 16 nonzero bytes, `attempt_number` is present and in {1, 2}, `observation_id` is present, and both digests are 32 bytes. The helper rejects any other attempt number as `MALFORMED_REQUEST`.
- The Pi accepts an OK response only when the echoed identity equals the attempt identity field by field, `disposition` is present and in {`EXECUTED`, `ATTACHED`, `REPLAYED`}, `origin_attempt_number` is present and in {1, 2}, every detection has all six fields within the bounds of the field table above, and the detection count is at most `MAX_DETECTIONS`. No order between origin and submitting attempt is required: an attempt-1 waiter can attach to work that attempt 2 created.

### Status mapping

`status_for(reason)` is total over the reasons:

| Reasons | Canonical code |
| --- | --- |
| `MALFORMED_REQUEST`, `INVALID_IMAGE`, `DIGEST_MISMATCH` | `INVALID_ARGUMENT` |
| `MODEL_NOT_ALLOWED`, `RUN_NOT_ACTIVE`, `PRIOR_WORK_CLOSED` | `FAILED_PRECONDITION` |
| `IDENTITY_CONFLICT` | `ALREADY_EXISTS` |
| `INGRESS_LIMIT`, `QUEUE_LIMIT`, `WORKER_CAPACITY`, `DEDUP_LIMIT`, `FIXED_ALLOWANCE`, `FOREGROUND_RISK`, `STALE_FOREGROUND_STATE` | `RESOURCE_EXHAUSTED` |
| `REQUEST_EXPIRED` | `DEADLINE_EXCEEDED` |
| `WORK_EXECUTION_FAILED` | `INTERNAL` |
| `CALL_CANCELLED` | `CANCELLED` |

An application error carries a `google.rpc.Status` with code `status_for(reason)`, message equal to the reason name, and exactly one packed `InferenceFailure` with the reason. The detail includes the identity only when it is structurally valid.

Statuses without a detail:

- `PERMISSION_DENIED` answers a call from any peer other than the configured Pi address. The enum has no reason for it, and adding one would change the wire. The helper traces `admission` with `action=refuse` and `failure_reason=PEER_NOT_ALLOWED`, a trace-only string.
- `UNAVAILABLE` never comes from the helper application, only from the gRPC library or transport. On drain the helper closes its run gate first (`RUN_NOT_ACTIVE`) and stops the server afterwards.
- Library limits, such as message size or calls beyond the handler limit, may return `RESOURCE_EXHAUSTED` without a detail.

Reason assignments for cases the base table leaves open:

| Case | Reason |
| --- | --- |
| Live waiters on a key already at `WAITER_LIMIT` | `DEDUP_LIMIT` |
| No capacity with `max_pending = 0` | `WORKER_CAPACITY` |
| No capacity with `max_pending > 0` | `QUEUE_LIMIT` |
| Success barred by work expiry, including a retry at or after E | `REQUEST_EXPIRED` |
| Cached success evicted before E | `PRIOR_WORK_CLOSED` |
| Empty payload or more than `MAX_JPEG_BYTES` | `INVALID_IMAGE` |
| Detector output above `MAX_DETECTIONS` | `WORK_EXECUTION_FAILED` |
| Body decode failure after a valid header (after dispatch) | `INVALID_IMAGE` |

Client classification. Each attempt yields an `AttemptOutcome` with `status` (canonical code), `status_source`, `failure_reason` and `detail_flags`:

| `status_source` | Condition |
| --- | --- |
| `ok` | Status OK. The response then goes to Pi validation. |
| `library` | Non-OK with no `grpc-status-details-bin` trailing metadata. This includes `PERMISSION_DENIED`. |
| `application` | The details decode to exactly one `InferenceFailure` and nothing else, the reason is a known nonzero value, the code equals `status_for(reason)`, and any included identity equals the attempt identity. |
| `application_invalid` | Details are present but fail a check above. Set each matching flag: `code_mismatch`, `identity_mismatch`, `unknown_reason`, `extra_details` (undecodable details, another detail type, or more than one detail). Record `failure_reason` whenever one decodes. |

Decode `grpc-status-details-bin` directly as `google.rpc.Status`. `grpc_status.rpc_status.from_call` raises on a code mismatch, so it cannot set `code_mismatch`. Only the canonical code drives the retry decision.

### Helper coordinator

Entry pipeline. Read `t_in` once at entry, then apply these steps in order. The first failure answers the call.

1. Peer check: `PERMISSION_DENIED` without a detail.
2. Increment the ingress counter. A count above `INGRESS_LIMIT` returns `INGRESS_LIMIT`. Every exit after this step decrements the counter exactly once.
3. Structure: valid identity, present `remaining_validity_ns > 0`, and a usable RPC deadline. Otherwise `MALFORMED_REQUEST`. gRPC reports a huge finite time remaining (about 9.2e18 s) for a call with no deadline, so a finiteness test cannot detect one. A time remaining above `max_rpc_remaining_ms` (helper config, a test-only placeholder until the owner approves it) counts as no deadline.
4. Waiter deadline `w = t_in + min(remaining_validity_ns, floor(time_remaining × 10^9))`. If `w ≤ t_in`, return `REQUEST_EXPIRED`.
5. Payload size: empty or above `MAX_JPEG_BYTES` returns `INVALID_IMAGE`.
6. SHA-256 of the payload against `jpeg_sha256`, on every submission: `DIGEST_MISMATCH`.
7. Header-only image check, with no decode: JPEG format and width × height ≤ `MAX_PIXELS`. Failure returns `INVALID_IMAGE` before admission, so nothing is dispatched.
8. Model allowlist: `MODEL_NOT_ALLOWED`.
9. Run gate: a closed gate or a run ID other than the active one returns `RUN_NOT_ACTIVE`.
10. Submit to the coordinator.

Ledger. Entries are keyed by (run ID, request ID). Each stores the observation ID, both digests, the original work expiry `E`, the creating attempt number (origin), its live waiters and, once published, its result. States are `QUEUED`, `RUNNING`, `SUCCEEDED` (result cached), `SUCCEEDED_EVICTED` (result dropped) and `CLOSED(reason)`. Entries persist for the run as tombstones and count against `DEDUP_MAX_KEYS`.

Capacity. `pending` counts queued entries and `active` counts dispatched entries before physical completion. A new key has capacity iff `pending + active < workers + max_pending`. Occupancy therefore stays within `active ≤ workers` and `pending + active ≤ workers + max_pending`.

Admission runs under one coordinator lock with `t` read under that lock. The first matching row applies.

| Ledger state | Condition | Result |
| --- | --- | --- |
| Any existing | Observation ID or either digest differs | `IDENTITY_CONFLICT`; entry unchanged |
| None | Ledger keys = `DEDUP_MAX_KEYS` | `DEDUP_LIMIT` |
| None | No capacity | `WORKER_CAPACITY` or `QUEUE_LIMIT` |
| None | `guard.reserve()` refuses | Guard reason (the Week 2 common guard never refuses) |
| None | Otherwise | Create the entry with `E = w`, origin = this attempt, `QUEUED`. Reserve, attach this waiter and enqueue. Only this row enqueues. |
| `QUEUED`, `RUNNING` | `t ≥ E` | `REQUEST_EXPIRED` |
| `QUEUED`, `RUNNING` | Live waiters ≥ `WAITER_LIMIT` | `DEDUP_LIMIT` |
| `QUEUED`, `RUNNING` | Otherwise | Attach this waiter |
| `SUCCEEDED`, `SUCCEEDED_EVICTED` | `t ≥ E` | `REQUEST_EXPIRED` |
| `SUCCEEDED` | `t ≥ w` | `REQUEST_EXPIRED` |
| `SUCCEEDED` | Otherwise | OK `REPLAYED` with this attempt's identity and the stored origin |
| `SUCCEEDED_EVICTED` | `t < E` | `PRIOR_WORK_CLOSED` |
| `CLOSED(reason)` | — | The stored reason |

A matching submission that repeats an attempt number already seen on the key is an ordinary matching waiter, traced with `attempt_reuse=true`.

Worker step. Each step holds the coordinator lock unless stated.

1. Pop the queue head.
2. If `t ≥ E`, close as `REQUEST_EXPIRED` without dispatch, release the reservation and notify waiters.
3. If `guard.recheck()` refuses, close with its reason, release the reservation and notify waiters.
4. Set `RUNNING` and record `dispatch_ns`.
5. Outside the lock, run the detector and helper output validation, plus any injected service stretch, then read `physical_done_ns`. Physical completion is the detector return, including postprocessing, plus output validation.
6. Call `guard.charge(dispatch_ns, physical_done_ns)`. This always runs.
7. On a detector failure, close as `INVALID_IMAGE` for an invalid image and `WORK_EXECUTION_FAILED` otherwise.
8. If `physical_done_ns < E`, read `t_pub` after any injected publication delay. If `t_pub < E`, publish: set `SUCCEEDED`, insert the result into the cache, evicting the oldest results to `SUCCEEDED_EVICTED`, and notify live waiters with the result. A result larger than `CACHE_MAX_BYTES` is delivered to live waiters and the entry becomes `SUCCEEDED_EVICTED`.
9. Otherwise close as `REQUEST_EXPIRED`, with no OK and no publication.

Waiter. Each handler thread waits for a notification, for its own `w`, or for cancellation, which it learns through `context.add_callback`.

- On success, check under the lock that `t < E`, `t < w` and the context is active. If so, return OK with disposition `EXECUTED` when this waiter created the entry and `ATTACHED` otherwise, and origin from the entry. Otherwise return `REQUEST_EXPIRED`. Live waiters hold the delivered result, so cache eviction does not affect them.
- On a close, return the stored reason.
- When `w` passes first, return `REQUEST_EXPIRED` and remove only this waiter.
- On cancellation, remove only this waiter and trace `CALL_CANCELLED`.

Every handler invocation, including refusals, emits exactly one `waiter_end` as its last event. A helper OK can still miss the Pi when the Pi deadline passed first, because the relative timeout header reaches the helper one one-way delay late.

Cache. It holds `SUCCEEDED` results within `CACHE_MAX_ENTRIES` and `CACHE_MAX_BYTES`, measured as the serialized `InferResponse` size. Eviction is oldest-published first. Retention ends at E: a result is dropped at the first coordinator operation with `t ≥ E` (`cache` with `action=expire`), and the entry becomes `SUCCEEDED_EVICTED`.

Run gate. `--run-id` names the single active run. `--closed-runs-file` is an append-only registry: the helper refuses to start when the run ID is already listed, then appends it and fsyncs before reporting ready. On the stop file or SIGTERM the helper closes the gate, lets queued work dispatch or expire normally and running work finish, emits `run_end`, and stops the server.

Concurrency. gRPC `maximum_concurrent_rpcs` and the handler pool are both `INGRESS_LIMIT + INGRESS_HEADROOM`. The application counter refuses with a detail above `INGRESS_LIMIT`, and the library refuses without a detail beyond the headroom. `HELPER_WORKERS` dedicated threads run the queue. Channels and servers set `grpc.enable_retries=0`.

Week 3 hooks. The admission guard exposes `reserve`, `recheck`, `charge` and `release`. Week 2 uses a no-op common guard. Clock and detector are injected, and `step_worker()` drives one worker step for deterministic tests.

### Pi requester

Times. `R` is the scheduled release. `D = R + DEADLINE`, `F = R + FRESHNESS` and `C = min(D, F)`, all on the Pi monotonic clock.

Offer. Every scheduled observation emits one `offer` and exactly one `app_terminal`. When the in-flight cap `PI_INFLIGHT_CAP` is full, the observation ends at once with `REQUESTER_OVERFLOW`.

Route modes. The Week 2 route policy is fixed per run: `local`, `remote` (no reserve and no fallback) or `remote-fallback` (sequential fallback). Week 3 replaces it with the estimator.

Local lane. It is a bounded FIFO with `PI_LOCAL_WORKERS` workers and `PI_LOCAL_MAX_PENDING` queued items, using the capacity rule of the helper. Enqueue requires `t < C` and capacity, otherwise `CUTOFF_PASSED` or `LOCAL_QUEUE_LIMIT`. Dequeue rechecks `t < C`, otherwise the item ends as `LOCAL_EXPIRED` without running. Running work holds its slot through physical completion.

Reserve, in `remote-fallback` mode only:

~~~text
local_reserve(t)    = ceil((pending + active + 1) / PI_LOCAL_WORKERS) × LOCAL_SERVICE_ESTIMATE + VALIDATION_ESTIMATE
fallback feasible at t  ⇔  lane has capacity  and  t + local_reserve(t) < C
reserve_dispatch(t) = local_reserve(t) + HANDOFF_ESTIMATE   when fallback is feasible, otherwise 0
~~~

`HANDOFF_ESTIMATE` (`handoff_estimate_ms`) covers the wake-up and handoff after a remote wait ends at its timeout. It is a placeholder until the owner approves the value with the test profile, to be measured as the Pi p99 of deadline overshoot plus wake-up. The fallback recheck keeps the unchanged form `t + local_reserve(t) < C`. When fallback is infeasible, or the mode is `remote`, the reserve is 0.

Remote attempt k ∈ {1, 2}. Read `t_s` immediately before submission.

~~~text
W_k     = C − reserve_dispatch(t_s)
timeout = W_k − t_s           (gRPC timeout)
remaining_validity_ns = C − t_s
~~~

If `timeout ≤ 0`, skip the call, trace `placement` with `decision=skip` and `reason=CALLER_WAIT_EXHAUSTED`, and go to the fallback check.

Channel. The requester holds one run channel with `grpc.enable_retries=0`, the Week 1 message-size limits, and `grpc.initial_reconnect_backoff_ms`, `grpc.min_reconnect_backoff_ms` and `grpc.max_reconnect_backoff_ms` all set to `RECONNECT_BACKOFF_MS`. Before the start anchor it waits up to `CONNECT_TIMEOUT_MS` for the channel to become ready, proceeds either way, and records `channel_ready` in `run_start`. Attempt 1 uses `wait_for_ready=False`, so it fails fast while the channel is in `TRANSIENT_FAILURE`. Attempt 2 uses the same channel with `wait_for_ready=True`, bounded by its timeout, as decided from the S0 findings below. Reconnect and connect time fall inside `rpc_ns`, and `REMOTE_ATTEMPT_ESTIMATE` includes a reconnect allowance. If the helper stays unreachable, attempt 2 ends at its timeout with a library `DEADLINE_EXCEEDED`, not `UNAVAILABLE`. The requester tracks the channel connectivity state through `Channel.subscribe` and records it at each placement decision.

Retry gate. Attempt 2 is sent only when all of these hold, with `t` fresh and the reserve recomputed:

- the failed attempt is attempt 1;
- its canonical status is `UNAVAILABLE`, whatever the status source;
- nothing has committed;
- `t + REMOTE_ATTEMPT_ESTIMATE < C − reserve_dispatch(t)`, the same `W` as the attempt timeout.

Request IDs. The requester derives each request ID deterministically from the run ID and the schedule index (`faults.deterministic_request_id`, the first 32 hex characters of SHA-256 over `run_id:index`), so a fault plan can target a helper fault before the run starts and a repeated observation still gets one ID per offer. `call_attempt` returns an `Attempt` wrapper: the classified outcome, the response when OK, start and end times, request and response protobuf sizes, and the disposition and origin when present. The requester reads every wire measurement from it.

Attempt 2 reuses every immutable identity field and the JPEG bytes. Only `attempt_number`, the timeout and `remaining_validity_ns` change. A failed gate is traced as `placement` with `phase=retry`, `decision=skip` and `reason=RETRY_NOT_FIT`. Nothing else retries, and there is never a third attempt.

Fallback. When the logical remote route ends without a valid result, recheck time, lane capacity and `local_reserve(t)`, then enqueue one local attempt. If that is infeasible the observation ends with `FALLBACK_INFEASIBLE`.

Commit. `Observation.commit(candidate)` runs under the observation lock. It validates the candidate, reads `t_c`, and commits iff nothing has committed and `t_c < C`. A valid candidate with `t_c ≥ C` is `late`, with `LATE_DEADLINE` when `t_c ≥ D` and `LATE_FRESHNESS` otherwise. A candidate that arrives after a commit is traced in `result_validation` with `committed=false` and creates no second terminal event.

Terminal reasons. Each `app_terminal` also carries `last_remote_status` and `last_remote_reason` when a remote attempt ran.

| Reason | Meaning |
| --- | --- |
| `SUCCESS` | A candidate committed. |
| `REQUESTER_OVERFLOW` | The in-flight cap was full at offer. |
| `LOCAL_QUEUE_LIMIT` | `local` mode: the lane had no capacity at enqueue. |
| `CUTOFF_PASSED` | `local` mode: `t ≥ C` at enqueue. |
| `LOCAL_EXPIRED` | A local or fallback item was dequeued at `t ≥ C`. |
| `LOCAL_EXECUTION_FAILED` | The local detector failed. |
| `CALLER_WAIT_EXHAUSTED` | `remote` mode: attempt 1 was skipped because its timeout was not positive. |
| `REMOTE_FAILED` | `remote` mode: the remote route ended without an OK response. |
| `FALLBACK_INFEASIBLE` | `remote-fallback` mode: the fallback check failed. |
| `INVALID_RESULT` | `remote` mode only: the remote response failed validation and no fallback exists. In `remote-fallback` mode an invalid response falls back locally, and a local result is never invalid, so the reason is unreachable in the other modes. |
| `LATE_DEADLINE`, `LATE_FRESHNESS` | A valid candidate reached the commit check at or after C. |

### Trace schema version 1

Each process writes one UTF-8 JSONL file through a thread-safe writer. `event_seq` strictly increases within the file, and each file begins with `run_start` and ends with `run_end`. One node can contribute several files to a run, for example the requester, a probe and a fault proxy on the Pi. Sequence and process checks apply per file. Writers reject negative integers in ns, count and byte fields, and IDs or digests that are not lowercase hex. Absent values are omitted, never null. Every event carries `schema_version=1`, `event_type`, `run_id`, `node` (`pi` or `jetson`), `event_seq` and `monotonic_ns`.

Fields ending in `_ns` are host-local timestamps when they name an instant (`release_ns`, `deadline_ns`, `freshness_ns`, `cutoff_ns`, `handled_ns`, `entry_ns`, `waiter_deadline_ns`, `work_expiry_ns`, `dispatch_ns`, `physical_done_ns`, `publish_check_ns`, `send_check_ns`, `commit_check_ns`, `terminal_ns`). All other `_ns` fields are durations.

| `event_type` | Emitted by | Fields |
| --- | --- | --- |
| `run_start` | Every file | `revision`, `site`, `hostname`, `boot_id`, `process_id`, `role` (`requester`, `helper`, `probe`, `proxy`), `mode`, `config_sha256`, `settings_status`, `limits`, `seed`, `dataset_manifest_sha256`, `schedule_sha256`, `model_manifest_sha256`, `weights_sha256`, `proto_sha256`, `wire_descriptor_sha256`, `grpcio_version`, `grpcio_tools_version`, `protobuf_version`, `ort_version`, `session_providers`, `detector_kind`, `transport_path` (`direct`, `fault-proxy`, `loopback`), `link_condition`, `channel_ready` (requester), `fault_plan_sha256` (only when a plan is loaded), `wall_unix_ns` (metadata only) |
| `run_end` | Every file | `outcome` (`completed`, `disrupted`), `reason`, `counters` |
| `offer` | Requester | `request_id`, `observation_id`, `jpeg_sha256`, `schedule_index`, `release_ns`, `deadline_ns`, `freshness_ns`, `cutoff_ns`, `handled_ns`, `in_flight` |
| `placement` | Requester | `request_id`, `phase` (`initial`, `retry`, `fallback`), `decision` (`local`, `remote`, `skip`), `reason`, `reserve_ns`, `caller_wait_ns`, `remote_estimate_ns`, `local_pending`, `local_active`, `estimate_source`, `channel_state` |
| `rpc_start` | Requester, probe | `request_id`, `attempt_number`, `wait_for_ready`, `timeout_ns`, `remaining_validity_ns`, `request_proto_bytes` |
| `rpc_end` | Requester, probe | `request_id`, `attempt_number`, `status`, `status_source`, `failure_reason`, `detail_flags`, `disposition`, `origin_attempt_number`, `response_proto_bytes`, `rpc_ns` |
| `result_validation` | Requester | `request_id`, `route`, `attempt_number`, `outcome` (`valid`, `invalid`, `late`), `error`, `validation_ns`, `commit_check_ns`, `cutoff_ns`, `committed` |
| `queue` | Requester lane, helper | `request_id`, `action` (`enqueue`, `refuse`, `expire`, `guard_refuse`), `reason`, `pending`, `active`, `work_expiry_ns` |
| `admission` | Helper | `request_id`, `attempt_number`, `observation_id`, `action` (`accept`, `attach`, `replay`, `refuse`, `conflict`), `status`, `failure_reason`, `entry_ns`, `rpc_remaining_ns`, `remaining_validity_ns`, `waiter_deadline_ns`, `work_expiry_ns`, `pending`, `active`, `ingress_active`, `ledger_keys`, `live_waiters`, `attempt_reuse`, `jpeg_bytes` |
| `dispatch` | Requester lane, helper | `request_id`, `origin_attempt_number`, `queue_wait_ns`, `pending`, `active`, `guard` |
| `work_end` | Requester lane, helper | `request_id`, `dispatch_ns`, `physical_done_ns`, `decode_ns`, `preprocess_ns`, `onnx_ns`, `postprocess_ns`, `service_ns` (= `physical_done_ns − dispatch_ns`), `outcome` (`succeeded`, `expired`, `failed`), `reason`, `publish_check_ns`, `cache_published`, `work_expiry_ns`, `live_waiters`, `fault_delay_ns` |
| `waiter_end` | Helper | `request_id`, `attempt_number`, `outcome` (`sent_ok`, `expired`, `refused`, `cancelled`, `deadline`), `disposition`, `origin_attempt_number`, `status`, `failure_reason`, `send_check_ns`, `waiter_deadline_ns`, `work_expiry_ns`, `response_proto_bytes` |
| `cache` | Helper | `request_id`, `action` (`evict`, `expire`), `entries`, `bytes` |
| `app_terminal` | Requester | `request_id`, `observation_id`, `outcome`, `reason`, `terminal_ns`, `cutoff_ns`, `latency_ns` (= `terminal_ns − release_ns`), `winner_route`, `winner_attempt`, `winner_model`, `retry_used`, `fallback_used`, `last_remote_status`, `last_remote_reason`, `winner_detections` (the committed detections, for the B01 comparison) |
| `fault` | Process with a fault plan, proxy | `request_id`, `hook`, `delay_ns` or `action` |

`waiter_end` outcomes: `expired` means success was barred by E, `deadline` means this waiter's own `w` passed first, and `refused` covers every other non-OK answer except cancellation. `admission` capacity refusals are not repeated as helper `queue` events.

### Runtime configuration

Each run loads one JSON file into a frozen object. `config_sha256` is the SHA-256 of the exact file bytes. `status` is `test-provisional` or `approved`. The loader rejects unknown keys, nulls, non-integers in integer fields, nonpositive durations, and counts below their minimum. The committed template `configs/week2-test-profile.template.json` sets every value to null, so it cannot be loaded until a profile is approved.

| Section | Field | Unit | Minimum |
| --- | --- | --- | --- |
| `requester` | `deadline_ms`, `freshness_ms` | ms | 1 |
| `requester` | `inflight_cap`, `local_workers`, `local_intra_op_threads` | count | 1 |
| `requester` | `local_max_pending` | count | 0 |
| `requester` | `local_service_estimate_ms`, `validation_estimate_ms`, `remote_attempt_estimate_ms`, `handoff_estimate_ms`, `connect_timeout_ms`, `reconnect_backoff_ms` | ms | 1 |
| `helper` | `workers`, `intra_op_threads`, `ingress_limit`, `waiter_limit`, `dedup_max_keys`, `cache_max_entries` | count | 1 |
| `helper` | `max_pending`, `ingress_headroom`, `max_detections` | count | 0 |
| `helper` | `cache_max_bytes` | bytes | 1 |
| `helper` | `max_rpc_remaining_ms` | ms | 1 |
| `helper` | `provider` | ONNX Runtime provider names in priority order | one name |
| `shared` | `max_jpeg_bytes` | bytes | 1 |
| `shared` | `max_pixels` | pixels | 1 |

Relations the loader enforces: `waiter_limit <= ingress_limit` (each live waiter holds an ingress slot) and `cache_max_entries <= dedup_max_keys` (cached results are ledger keys).

The derivation rule and evidence for each value belong to the profile approval, recorded with the run IDs in the commissioning record of the [implementation and evaluation plan](implementation-and-evaluation-plan.md). Acceptance run parameters, such as the E4 time scale, boundary margin, repeats, connect allowance and proxy delay, are approved with the same package.

### Week 3 policy details

Status: implemented and used on the boards. Every setting below is loaded from configuration; the values used for the held-out comparison are frozen in the held-out freeze (`docs/week3-heldout-freeze.md`, section 3). Durations are integer ns on the acting node's monotonic clock; `t` is a fresh clock read and `<` never becomes `≤`. No cross-host timestamp subtraction is used.

#### Policy interface

`Requester.handle(obs)` builds a `RouteView` at a fresh `t`, calls `policy.initial(view)` and executes the returned `Placement`. The Week 2 retry gate, reserve, fallback recheck, commit and terminal logic are unchanged and shared. The Week 2 modes `local`, `remote` and `remote-fallback` keep the fixed `RoutePolicy` path with their exact behavior and `estimate_source` `fixed`.

```text
RouteView: t, cutoff_ns (C), lane_pending, lane_active, lane_has_capacity,
           local_estimate_ns, reply_estimate_ns, remote_estimate_ns,
           estimate_source, estimate_age_ns, feedback_samples,
           reserve_ns = reserve_dispatch(t)        (0 when the policy has no sequential fallback)
           caller_wait_ns = C - reserve_ns - t     (time available to a remote attempt)
           remote_available
Placement: decision in {local, remote, parallel, skip}, reason, eligible (routes), excluded (route -> reason)
Policy:    name, rule, guard, fallback_allowed, uses_reserve (= fallback_allowed), parallel, local_model
```

Exactly one `placement` event with `phase=initial` carries the policy fields for each routed observation. A `parallel` decision emits that event first; the two branches then emit `placement` events with `phase=parallel`. For a Week 3 policy, `placement` events of other phases omit `estimate_source`.

#### Route-cost estimator and reply-timing tracker

```text
est_local(t)  = ceil((pending + active + 1) / LOCAL_WORKERS) x S_local + VALIDATION_ESTIMATE
                (the Week 2 local reserve form; S_local is the Tiny or the Nano service estimate)
samples       = (end_ns, rpc_ns) for every remote attempt whose canonical status is OK, measured on the Pi
fresh(t)      = the newest FEEDBACK_WINDOW samples with t - end_ns < FEEDBACK_STALE   (age equal to the limit is stale)
reply(t)      = nearest_rank(rpc_ns over fresh(t), FEEDBACK_QUANTILE)  if |fresh(t)| >= FEEDBACK_MIN_SAMPLES
              = REMOTE_ATTEMPT_ESTIMATE                                  otherwise (conservative calibrated value)
est_remote(t) = reply(t) + VALIDATION_ESTIMATE
estimate_source = recent | stale (OK samples exist but too few fresh) | missing (no OK sample yet)
estimate_age_ns = t - newest OK end_ns (absent when missing)
nearest_rank(x, q) = sorted(x)[ceil(q x n / 1000) - 1], q in 1..1000 (1000 is the maximum)
```

Refusals and transport failures return quickly and would bias the estimate downward, so they are traced but never recorded. The tracker is thread-safe because `rpc_end` events can arrive out of order. The retry gate keeps its Week 2 form `t + REMOTE_ATTEMPT_ESTIMATE < C - reserve_dispatch(t)`; Week 3 replaces only the initial route decision.

#### Placement rules

```text
local base-eligible   <=> lane_has_capacity and t < C                 else LOCAL_QUEUE_LIMIT | CUTOFF_PASSED
remote base-eligible  <=> remote_available and caller_wait_ns > 0     else REMOTE_UNAVAILABLE | CALLER_WAIT_EXHAUSTED
local screen          <=> t + est_local(t) < C                        else LOCAL_ESTIMATE_LATE
remote screen         <=> t + reply(t) < C - reserve_ns               else REMOTE_ESTIMATE_LATE
fastest(set)          =   the route with the smaller completion estimate; a tie goes to local
remote_available      <=> the run has a channel and its connectivity state is not SHUTDOWN
```

A channel in `TRANSIENT_FAILURE` stays remote-eligible, as in Week 2. Whether that should change during an outage is an open owner decision and is not implemented.

| Policy | Initial decision | Fallback | Helper guard |
| --- | --- | --- | --- |
| B0 | Always local. Enqueue refusals end as `CUTOFF_PASSED` or `LOCAL_QUEUE_LIMIT`. | None | none |
| B1 | Always remote, no reserve, one budget-gated retry on `UNAVAILABLE`. | None | `common` |
| B2 | `fastest` over base-eligible routes, no cutoff screen. None eligible gives `NO_FEASIBLE_ROUTE`. | Sequential Tiny | `common` |
| B3 | `fastest` over routes that are base-eligible and pass their screen. | Sequential Tiny | `fixed-allowance` |
| B4 | The same rule object as B3 (`shared-placement`), only the name and guard differ. | Sequential Tiny | `foreground` |
| B5 | Remote if base-eligible, else local if base-eligible and screened, else `NO_FEASIBLE_ROUTE`. | Sequential Tiny | `common` |

A local initial attempt is terminal under B2 to B5: no remote attempt follows it. Remote decisions under B2 to B5 compute the reserve and caller-wait limit exactly as Week 2 `remote-fallback`. New terminal reasons: `NO_FEASIBLE_ROUTE` (no route eligible at the initial decision; B2 to B5 and `par-nano`) and `ALL_ROUTES_FAILED` (`par-nano` only: both branches ended without a commit). `CUTOFF_PASSED` and `LOCAL_QUEUE_LIMIT` also cover a local initial decision that loses a capacity race before the enqueue.

#### Fallback variants (separate from the six-policy comparison)

- `seq-nano`: remote Tiny first, then one local Nano fallback with the Week 2 `remote-fallback` mechanics. The lane runs Nano and the reserve uses the Nano service estimate. `app_terminal` records `winner_model=nano` and `winner_model_manifest_sha256`.
- `par-nano`: at the initial decision one local Nano attempt is enqueued if local is base-eligible (no estimate screen) and the remote Tiny route starts if it is base-eligible (no reserve, timeout `C - t_s`, one budget-gated retry on `UNAVAILABLE`). The first candidate to pass validation and commit strictly before `C` wins.
  - A local win cancels the in-flight RPC through a cancellable call handle. `rpc_end` carries `status=CANCELLED`, `status_source=library` and `requester_cancelled=true`. A cancel never triggers a retry. The helper sees `CALL_CANCELLED`, and its running work stays charged through physical completion.
  - A remote win withdraws the local item if it is still queued (`queue` with `action=withdraw`). A running item finishes and is traced with `committed=false`.
  - A remote refusal leaves the local branch running. The observation ends with `ALL_ROUTES_FAILED` only after both branches ended without a commit. When only one branch was eligible (the other route was excluded at the initial decision), that single branch failing also ends the observation with `ALL_ROUTES_FAILED` rather than the route's own reason; the failed branch's own events carry the specific cause.
  - The run drain waits for the local lane to go idle, so losing work is traced before `run_end`.

#### Helper guard hooks

The coordinator's guard hooks gain the in-lock time without a wire change. A guard with `timed = True` receives `reserve(key, t)` and `recheck(key, t)`, where `t` is the same clock read the admission or dispatch decision uses, so boundary tests are exact. It also receives `on_dispatch(key, dispatch_ns)` when the entry becomes `RUNNING`, `charge(key, dispatch_ns, physical_done_ns)` at completion and `release(key)` on every exit of a reserved entry that never dispatched (head expiry or guard refusal). `detail()` returns the last decision's trace fields, and the coordinator emits one `guard` event per action: `reserve`, `refuse`, `recheck`, `recheck_refuse`, `dispatch`, `charge`, `release`. A guard without `timed` (`CommonGuard`, the default) keeps the Week 2 calls and emits no `guard` events, so a helper started with `--guard common` traces exactly as in Week 2. Guards run under the coordinator lock and never block. `TrackingGuard` keeps the borrowed-work view both guards need: queued keys with their reservation, active keys with `dispatch_ns`, and completed charges `(physical_done_ns, service_ns)`.

#### B3 fixed rolling service-time allowance

```text
E3 = b3.service_estimate, A3 = b3.allowance, W3 = b3.window
usage(t) = sum(queued E3)
         + sum(active max(E3, t - dispatch_ns))                      (a running reservation never drops below elapsed service)
         + sum(service_ns of charges with t - W3 < physical_done_ns <= t)   (the window start boundary is excluded)
reserve(key, t):  refuse FIXED_ALLOWANCE if usage(t) + E3 > A3, else record the key as queued at E3
recheck(key, t):  refuse FIXED_ALLOWANCE if usage(t) > A3                 (the key's own E3 is already counted)
on_dispatch:      queued -> active with dispatch_ns
charge(key,d,p):  active -> charge (p, p - d); the reservation is replaced by the actual service
release(key):     drop the queued reservation
```

Equality is allowed: `usage = A3` is admitted, and with `A3 = 0` every new key is refused. `guard` events carry `usage_ns`, `allowance_ns`, `window_ns`, `estimate_ns` and, at charge, `service_ns` and `overrun_ns = max(0, service_ns - E3)`.

#### B4 foreground-informed guard

The foreground process publishes snapshots with `sample_ns`, `seq`, `boot_id`, the unfinished admitted jobs (`release_ns`, `deadline_ns`, `state` queued or running, `remaining_ns`) and the next scheduled release strictly after `sample_ns`. A queued job's `remaining_ns` is `foreground_service_estimate`; a running job's is `max(estimate - (sample_ns - start_ns), 0)`. The guard does not age `remaining_ns` by the sample age, the conservative choice.

```text
E4 = b4.service_estimate, M4 = b4.margin, STALE4 = b4.stale
stale(t)  <=> no snapshot or t - sample_ns >= STALE4                 -> refuse STALE_FOREGROUND_STATE (age is 0 if the sample is newer than t)
committed(t) at admission = sum(queued E4) + sum(active max(E4 - (t - dispatch_ns), 0))
committed(t) at dispatch  = sum(active max(E4 - (t - dispatch_ns), 0))     (the candidate is the FIFO head)
cursor = t + committed(t) + E4 + M4                                  (the candidate counted once)
for job in (unfinished jobs + next release) sorted by release_ns:    (the next release has remaining = foreground_service_estimate)
    cursor = max(cursor, job.release_ns) + job.remaining_ns
    require cursor < job.deadline_ns                                 -> otherwise refuse FOREGROUND_RISK
```

The guard traces the binding job (`binding_release_ns`, `binding_deadline_ns`), `min_slack_ns` when every job fits or `deficit_ns = cursor - deadline` when one fails, `committed_ns`, `sample_ns`, `sample_age_ns`, `fg_backlog` and `snapshot_seq`. It rechecks immediately before dispatch against the then-latest snapshot; a refusal closes the entry without dispatch and releases it (`queue` with `action=guard_refuse`). The timeline is serial, as approved, while the measured GPU runs borrowed and foreground work concurrently, so B4 is conservative on hardware. `STALE4` must not exceed the foreground schedule's minimum release gap, so at most one release can occur unobserved after a sample; the foreground process refuses to start otherwise, and the policy loader enforces `STALE4 > publish interval`.

#### Foreground stream and state channel

`python -m fleetmesh.foreground` is a separate process with its own detector session and a node role of `jetson`. It replays a seeded `profiling schedule` file from the shared start anchor with the Week 1 semantics: one worker, an in-flight cap counting queued and running jobs, every admitted job run to completion. A job is `on_time` only if it completes strictly before its deadline; otherwise it is `missed` with reason `LATE`, `OVERFLOW` (the cap was full at release; the job never runs) or `EXECUTION_FAILED`. It publishes a snapshot after every release, start and completion and every `publish_interval`, as compact JSON of at most 2 KB over UDP to `127.0.0.1:state_port` (UDP loopback works on Windows and Linux). The helper's `ForegroundStateReceiver` accepts only loopback sources and its own `boot_id` (so both processes share one monotonic clock), ignores `seq` at or below the last accepted value and malformed or oversize datagrams, and keeps only the latest snapshot. `--script` (canned snapshots at set times, no jobs) and `--pause-publish-ms FROM:TO` are test-only and inert without `--allow-fault-injection`. Deliberate deviation: `--pause-publish-ms` is a foreground flag, not a `faults.py` hook, because the foreground process has no fault plan or request IDs; the gate is the same `--allow-fault-injection` flag, and `run_start.limits` records the pause window, the script size and the fake-model settings so a paused or scripted arm is identifiable from its trace. In script mode the live heartbeat is off and the canned snapshots go through the publisher's lock and sequence. The next release in a snapshot is the first unreleased schedule index. The worst-case snapshot (in-flight cap plus a next release) must fit 2 KB, checked at startup; an encode failure ends the run as `disrupted` with `SNAPSHOT_ENCODE_FAILED`. `--resource-sample-ms` with `--resource-files` (a private deployment file naming sysfs paths) emits best-effort `resource_sample` events.

#### Workstation fake-service model

`python -m fleetmesh.fake_device --port P --concurrency K` is a loopback TCP server: each request carries a service time and blocks until a FIFO slot among `K` is free and the time has elapsed. `FakeDetector` gains `device=(host, port)` and a deterministic per-JPEG jitter, `service = base + digest[0] % (jitter + 1)` ms. The helper and the fake foreground share one device with `K = 1`, so borrowed work delays foreground work, which reproduces a serial device on purpose. The Pi lane's fake detector sleeps locally. The model exists to exercise the guards, the sweep and the pairing pipeline; it is not FleetMesh behavior and is never cited as a result.

#### Policy configuration

Policy settings live in a separate strict JSON file loaded by every node (the helper and foreground read it through `--policy-config`) (`src/policy_config.py`, template `configs/week3-policy.template.json`, all nulls so it cannot load). The Week 2 runtime profile and its digest are untouched. The loader rejects unknown, missing, null, boolean, non-integer and below-minimum values. `status` is `test-provisional` or `approved`.

| Section | Field | Unit | Minimum |
| --- | --- | --- | --- |
| `estimator` | `feedback_window`, `feedback_min_samples` | count | 1 |
| `estimator` | `feedback_quantile_permille` | count | 1 (maximum 1000) |
| `estimator` | `feedback_stale_ms` | ms | 1 |
| `variants` | `nano_service_estimate_ms` | ms | 1 |
| `b3` | `window_ms`, `service_estimate_ms` | ms | 1 |
| `b3` | `allowance_ms` | ms | 0 |
| `b4` | `service_estimate_ms`, `stale_ms`, `foreground_service_estimate_ms` | ms | 1 |
| `b4` | `margin_ms` | ms | 0 |
| `foreground` | `deadline_ms`, `publish_interval_ms` | ms | 1 |
| `foreground` | `in_flight_cap` | count | 1 |
| `foreground` | `state_port` | count | 1 (maximum 65535) |

Relations: `feedback_min_samples <= feedback_window` and `b4.stale_ms > foreground.publish_interval_ms`. `run_start` records `policy_config_sha256` and `policy_settings_status`. The requester accepts `--policy` (mutually exclusive with `--mode`), `--policy-config` and `--start-at-unix-ns`.

#### Trace additions (schema version 1, additive)

| Event | Additions |
| --- | --- |
| `run_start` | `policy`, `rule`, `guard`, `local_model`, `policy_config_sha256`, `policy_settings_status`, `foreground_schedule_sha256`; `role` value `foreground`; `mode` is `policy` for a policy run |
| `placement` | `policy`, `local_estimate_ns`, `estimate_age_ns`, `feedback_samples`, `eligible` (list), `excluded` (route to reason); `decision` adds `parallel`; `reason` adds `NO_FEASIBLE_ROUTE`; `estimate_source` values `recent`, `stale`, `missing` |
| `rpc_end` | `requester_cancelled` |
| `queue` (requester lane) | `action` adds `withdraw` |
| `dispatch`, `work_end` (requester lane) | `model` (`tiny` or `nano`) |
| `app_terminal` | `winner_model_manifest_sha256`; reasons add `NO_FEASIBLE_ROUTE`, `ALL_ROUTES_FAILED` |
| `guard` (helper) | `request_id`, `guard`, `action`, `reason`, `decision_ns`, `usage_ns`, `allowance_ns`, `window_ns`, `estimate_ns`, `service_ns`, `overrun_ns`, `committed_ns`, `min_slack_ns`, `deficit_ns`, `binding_release_ns`, `binding_deadline_ns`, `sample_ns`, `sample_age_ns`, `fg_backlog`, `snapshot_seq` |
| `foreground_release` | `schedule_index`, `observation_id`, `jpeg_sha256`, `release_ns`, `deadline_ns`, `handled_ns`, `backlog`, `admitted` |
| `foreground_terminal` | `schedule_index`, `outcome`, `reason`, `release_ns`, `deadline_ns`, `dispatch_ns`, `physical_done_ns`, `service_ns`, `response_ns`, `decode_ns`, `preprocess_ns`, `onnx_ns`, `postprocess_ns` |
| `resource_sample` | `source`, `values` (object of nonnegative integers) |

Every `_ns` value stays nonnegative, so signed quantities are split into two fields (`min_slack_ns` and `deficit_ns`). New count fields: `backlog`, `fg_backlog`, `feedback_samples`, `snapshot_seq`.

### Transport findings from spike S0

Evidence: workstation run `week2-s0-20261126T233726Z` on Windows 11 loopback, Python 3.13.2 and grpcio 1.73.1, with 20 trials per variant. These are workstation results. The Linux boards must reconfirm them in the board session, in the unavailable-before-delivery and reset-after-admission scenarios.

Client status for an attempt sent with `wait_for_ready=False`:

| Case | Status | Library detail |
| --- | --- | --- |
| Refused connect | `UNAVAILABLE` | failed to connect to all addresses |
| Reset on both sides after the server received the request | `UNAVAILABLE` | End of TCP stream |
| Upstream FIN during the call | `UNAVAILABLE` | End of TCP stream |
| Server process killed during the call (Windows `TerminateProcess`, not POSIX SIGKILL) | `UNAVAILABLE` | connection reset |
| `server.stop(0)` during the call | `UNAVAILABLE` | Cancelling all calls |

A reset after admission therefore surfaces as `UNAVAILABLE`, and the contract stands: the one retry is on `UNAVAILABLE`, and a retry after a reset that followed admission attaches or replays with origin 1 and one dispatch.

Retry reachability, counted as trials in which the server dispatched attempt 2:

| Before attempt 2 | Run channel, `wait_for_ready=False` | Run channel, `wait_for_ready=True` | Fresh channel, `wait_for_ready=False` |
| --- | --- | --- | --- |
| Refused connect, then the server starts | 2/20 (channel in `TRANSIENT_FAILURE` in 19/20, failing in under 2 ms) | 20/20 (p50 1.9 ms, max 17 ms) | 16/20 (4 refused connects just after server start) |
| Reset after admission | 19/20 | 20/20 | 20/20 |

Under the pre-set rule a fresh channel had to reach the server in every trial. It did not, so attempt 2 uses the run channel with `wait_for_ready=True`, bounded by its timeout.

### Resolved item: fallback after a full-length remote wait

A remote attempt that runs to its timeout ends at or after `W_k`. Without a handoff allowance the fallback recheck would fail for every full-length wait (blackhole, slow helper, attempt 2 on an unreachable helper). Review resolved this by adopting `HANDOFF_ESTIMATE` as part of the dispatch reserve (above), with the fallback recheck and the retry gate using the same `W`.
