# Dashboard WebSocket schema (version 1)

DEMO PROTOTYPE OF THE FALLBACK IDEA. The requester is not the reviewed Week 2 runtime (no dedup, bounded FIFO or retry contract).

Endpoint: `ws://<laptop>:8000/ws`. Server to client only (client text is ignored); control is REST (below). Every message is one JSON object with:

| Field | Meaning |
| --- | --- |
| `type` | `hello`, `state`, `request`, `helper`, `stats`, `log`, `source` |
| `ws_seq` | Server counter, increasing per message (0 for `hello`). |
| `ts` | Server wall-clock seconds (Unix epoch) when relayed. Use it for time axes. In replay it is re-stamped to now and `orig_ts` holds the recorded value. |
| `replay` | `true` only on replayed messages. |

Per-board monotonic fields (`t_*_ns`) are on that board's own clock and are not comparable across boards or with `ts`; use them only as differences within one board.

## `hello` (on connect)
`{schema_version: 1, state: <state>}`

## `state` (on every control change)
`state`: `{mode: "live"|"mock"|"replay", running: bool, rate: req/s, policy: "LOCAL"|"REMOTE"|"FALLBACK", deadline_ms, helper_alive: bool, recording: filename|null, replay: {file, speed, loop, done}|null, prototype}`.

## `request` (one per request, from the Pi requester; source `pi` or `mock-pi`)
| Field | Meaning |
| --- | --- |
| `seq`, `image_id` | Request number, COCO image id. |
| `policy` | Policy in force when the request arrived. |
| `route` | `local`, `remote`, `local_fallback` (remote failed or skipped, local ran), `failed` (REMOTE policy, no result), `shed` (demo overload guard, 64 pending). |
| `remote_attempt` | `{status, rpc_ms?, timeout_ms?, failure_reason?, remaining_ms?}`. `status`: `OK`, `NOT_ATTEMPTED` (LOCAL), `SKIPPED_BUDGET`, or a gRPC code name such as `UNAVAILABLE`, `DEADLINE_EXCEEDED`, `INVALID_RESPONSE`. |
| `fallback_reason` | `null`, `budget`, `unavailable`, `deadline_exceeded`, other lower-cased status, `overload`. |
| `latency_ms` | Arrival to completion, requester monotonic clock (includes queueing). |
| `deadline_ms`, `deadline_met` | Per-request deadline measured from arrival; `deadline_met` false for `failed` and `shed`. |
| `detections` | Detection count. |
| `t_arrival_ns`, `t_done_ns`, `clock` | Requester `monotonic_ns` stamps. |
| `prototype` | `DEMO_FALLBACK_PROTOTYPE`. |

## `helper` (Jetson helper log, source `jetson` or `mock-jetson`)
`event`: `ready` (`providers`, `workers`, `port`), `stopped` (`attempt_count`), or `attempt` (`status`, `failure_reason`, `service_ms`, `onnx_ms`, `handler_ms`, `detections`, `jpeg_bytes`, `t_enter_ns` on the Jetson clock). `ready`/`stopped` also flip `state.helper_alive`.

## `stats` (about 1 Hz per board; source `pi`, `jetson`, `mock-pi`, `mock-jetson`)
`cpu_pct`, `mem_pct`, `temp_c` (max thermal zone), `gpu_pct` (Jetson via tegrastats GR3D_FREQ, else null), optional `temps_c` map, `t_mono_ns`. Any value may be `null` if the board does not expose it.

## `log` / `source`
`log`: `{source, level, message}` (server messages and requester errors). `source`: `{source, role}` when an agent connects.

## REST control (all `POST`, JSON body; 409 during replay)
`/api/stream/start`, `/api/stream/stop`, `/api/rate {rate: 0.1..50}`, `/api/policy {policy}`, `/api/deadline {deadline_ms}`, `/api/helper/kill`, `/api/helper/restart` (script-driven; simulated in mock mode), `/api/mode {mode: "live"|"mock"}`, `/api/record/start {name?}`, `/api/record/stop`, `/api/replay/start {file, speed: 0.1..100, loop?}`, `/api/replay/stop`. `GET /api/state`, `GET /api/recordings`. `POST /ingest` accepts events over HTTP as an alternative to TCP port 9100.

## Recording format
JSONL in `recordings/`. Each line is a WebSocket message (`request`, `helper`, `stats`, `log`, `state`) plus `rts` (seconds since recording start). Replay paces by `rts / speed`, skips `hello`/`state`, adds `replay: true`.

## Ingest protocol (boards to laptop)
Newline JSON on TCP 9100. Each line has `kind` (`request|helper|stats|log|hello`) and `source`; the server maps `kind` to `type`. The server writes control lines back on the same socket: `{"cmd":"config","running","rate","policy","deadline_ms"}`.
