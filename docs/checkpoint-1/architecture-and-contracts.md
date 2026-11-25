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

The service path is **/fleetmesh.v1.InferenceService/Infer**. Use the following proto3 definitions. The package identifies the wire major version. Additive optional fields may extend v1 without changing existing field meanings. Keep existing tags stable and reserve retired tags. Reject unknown or unspecified enum values in fields required to interpret an outcome.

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
