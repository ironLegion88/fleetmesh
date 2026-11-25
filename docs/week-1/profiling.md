# Week 1 profiling

Run the [matched physical smoke](setup.md) successfully first and retain its evidence. Choose trial values based on the boards in use and record them as draft until approved. Keep workstation loopback runs labeled `workstation`. The commands below assume the same checkout and environment used for the smoke.

## Record the deployment

Create one trial directory under `runs/` for the exact revision, commanded parameters and evidence. Record the board models, OS and packages, Python and accelerator wheel digests, actual providers, link addresses, link profile, power modes, cooling and ambient conditions. Save `git rev-parse HEAD`, `python -m pip freeze`, `ip -br address`, `ip -s link`, `ethtool "$TEST_IF"` and `tc -s qdisc show dev "$TEST_IF"`. Save `nvpmodel -q` on Jetson if available. The Jetson `tegrastats` stream and Pi temperature/frequency from `/sys/class/thermal/thermal_zone*/temp` and `/sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq` can capture resource behavior. Use an explicit sampling interval and save the commands and timestamps with the trial. Keep collection settings consistent across the matched trials. [NVIDIA TegraStats documentation](https://docs.nvidia.com/jetson/archives/r36.4.4/DeveloperGuide/AT/JetsonLinuxDevelopmentTools/TegrastatsUtility.html)

Measure transport on the isolated interface with ICMP and the real unary workload. Use `ping -I "$PI_IF" -c "$PING_COUNT" "$JETSON_IP"` and keep the raw output. Optional `iperf3` throughput tests use a separately opened Pi-only port on the same test interface and run separately from inference unless the chosen experiment explicitly includes competing traffic. Use a fixed packet-loss/delay/rate configuration for each approved constrained-link trial. Record `tc` before and after, and use the same documented link setup for any repeated condition.

For an approved impairment, run the following on the dedicated interface of the board whose egress should be constrained. Apply it on both boards only if the trial calls for impairment in both directions. `add` preserves an existing custom root rule by failing, so inspect the existing rules before applying and confirm that the installed root is `netem` with handle `10:` before cleanup. Record the actual direction and settings in the trial directory.

```sh
tc -s qdisc show dev "$TEST_IF"
sudo tc qdisc add dev "$TEST_IF" root handle 10: netem \
  delay "${DELAY_MS}ms" loss "${LOSS_PCT}%" rate "${RATE_MBIT}mbit"
tc -s qdisc show dev "$TEST_IF"
# After the constrained trial, remove the rule added above.
sudo tc qdisc del dev "$TEST_IF" root handle 10:
tc -s qdisc show dev "$TEST_IF"
```

## Pin the profiling inputs

The two-image smoke manifest is for checking execution mechanics. Build a separate draft selection using the verified COCO validation annotation revision. The command ranks the official validation images by the specified seed and numeric image ID, downloads the chosen original JPEGs from the COCO bucket and pins each filename and checksum in the output order. To make a later selection disjoint, repeat `--exclude-manifest` for the smoke and other relevant selections. Record the intended split, seed and count and obtain approval for evaluation assignments before freeze.

```sh
SMOKE=manifests/coco-val2017-smoke.json
python -m fleetmesh.profiling select --source-manifest "$SMOKE" --exclude-manifest "$SMOKE" \
  --split draft-calibration --seed "$CAL_SEED" --count "$CAL_COUNT" --max-jpeg-bytes "$MAX_JPEG_BYTES" \
  --output "$TRIAL/calibration-inputs.json" > "$TRIAL/calibration-inputs-selection.json"
DATASET="$TRIAL/calibration-inputs.json"
python -m fleetmesh fetch --dataset "$DATASET" > "$TRIAL/calibration-inputs-verified.json"
```

Copy the same manifest to both boards. When using a separate artifact directory, put `--root "$ARTIFACTS"` before the subcommand. `fetch` reconstructs that exact ordered selection on each board from its checked annotation and JPEG files.

## Measure warm model service

Run the model command separately for Tiny and Nano on the Pi and Tiny on the Jetson. Use the same argument construction for the [separate provider probe](setup.md#prove-which-providers-actually-executed), including the provider order and ORT thread settings. The model command uses one persistent session, warms it before emitting samples, and preloads the original JPEGs. Decode, preprocessing, ORT and postprocessing are still measured on each sample. Each process measures with its local monotonic clock.

```sh
REV=$(git rev-parse HEAD)
python -m fleetmesh.profiling model --site "$BOARD_ROLE" --revision "$REV" --model "$MODEL" \
  --dataset "$DATASET" --provider "$PROVIDER" --intra-op-threads "$THREADS" \
  --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" \
  --warmup "$WARMUP" --repetitions "$REPETITIONS" > "$TRIAL/model-$BOARD_ROLE-$MODEL.jsonl"
python -m fleetmesh.profiling summarize --trace "$TRIAL/model-$BOARD_ROLE-$MODEL.jsonl" \
  > "$TRIAL/model-$BOARD_ROLE-$MODEL-summary.json"
```

## Replay a remote load profile

Use a verified COCO dataset manifest. Generate and retain the exact schedule for each offered rate, then reuse it for matching link conditions. The published smoke manifest can verify the mechanics with its two images. Use designed input selections for measurements intended to support calibration. Set `JITTER_MS=0` for steady release periods. Variable schedules use seeded integer period deviations with positive `JITTER_MS` less than `PERIOD_MS`.

```sh
python -m fleetmesh.profiling schedule --dataset "$DATASET" --regime "$REGIME" \
  --seed "$SEED" --period-ms "$PERIOD_MS" --jitter-ms "$JITTER_MS" --count "$COUNT" \
  --output "$TRIAL/remote-schedule.json" > "$TRIAL/remote-schedule-info.json"
```

On the Jetson, use the isolated helper setup and warm the actual helper session before it reports ready. Use the same settings and known input for warmup across trials. Keep this helper active until the requester and any physically executing helper work have finished. Endpoint request and response sizes in traces refer to Protobuf message sizes, with no assumption about wire framing or total Ethernet bytes.

```sh
python -m fleetmesh helper --site jetson --revision "$REV" --bind "$JETSON_IP" --port "$PORT" \
  --pi-ip "$PI_IP" --provider "$JETSON_PROVIDER" --intra-op-threads "$JETSON_THREADS" \
  --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" --workers "$HELPER_WORKERS" \
  --warmup "$HELPER_WARMUP" --warmup-dataset "$DATASET" > "$TRIAL/helper.jsonl"
```

On the Pi, invoke open-loop replay after the helper is ready. Use the same schedule and the same requester settings each time you change only the link condition. The cap includes accepted queued and active client jobs. An offer is retained with status `OVERFLOW` when the cap is full. Each RPC has a finite explicit timeout measured from submission. The traces distinguish the release, handling, executor wait, request preparation, RPC interval, validation and terminal outcome. The gRPC runtime can refuse extra work before entry to the helper handler. The helper trace shows physical execution intervals for observed dispatches through return from the detector, including computation that outlasts the requester.

```sh
python -m fleetmesh.profiling remote --site pi --revision "$REV" --dataset "$DATASET" \
  --schedule "$TRIAL/remote-schedule.json" --condition "$LINK_CONDITION" --jetson-ip "$JETSON_IP" \
  --port "$PORT" --max-jpeg-bytes "$MAX_JPEG_BYTES" --workers "$CLIENT_WORKERS" \
  --in-flight-cap "$CLIENT_CAP" --timeout-ms "$RPC_TIMEOUT_MS" --connect-timeout-ms "$CONNECT_TIMEOUT_MS" \
  --start-delay-ms "$START_DELAY_MS" > "$TRIAL/remote.jsonl"
python -m fleetmesh.profiling summarize --trace "$TRIAL/remote.jsonl" --helper-trace "$TRIAL/helper.jsonl" \
  > "$TRIAL/remote-summary.json"
```

Repeat at multiple draft rates covering light load through saturation, on both the normal and constrained Ethernet conditions. Compare offered and successful counts, achieved throughput, tails, refusals and overflows across the saved summaries. Summary percentiles use nearest rank. The requester RPC interval minus the whole matched helper handler interval is an **unattributed residual**. It can contain transport, gRPC parsing and framing, scheduling outside the handler and other instrumentation gaps. The helper's entry-to-dispatch interval covers handler validation. gRPC-internal queue depth, framework time before handler entry and one-way transport are unavailable in these traces.

## Pair Jetson foreground trials

Generate a separate seeded Jetson schedule for each foreground regime. For each regime, reuse the exact schedule for a helper-only trial and a shared trial. Run foreground in a separate Jetson process and model session. Both trials start with the helper warmed and ready. In the helper-only trial send zero borrowed RPCs during the foreground window. In the shared trial schedule borrowed load to overlap the foreground window and retain both helper and requester traces. Keep deadline, provider, power mode, link settings, input order and instrumentation the same across the pair. Use separate helper trace files for each condition.

```sh
python -m fleetmesh.profiling schedule --dataset "$FG_DATASET" --regime "$FG_REGIME" \
  --seed "$FG_SEED" --period-ms "$FG_PERIOD_MS" --jitter-ms "$FG_JITTER_MS" --count "$FG_COUNT" \
  --output "$PAIR/foreground-schedule.json"

# Run once with CONDITION=helper-only and once with CONDITION=shared.
python -m fleetmesh.profiling foreground --site jetson --revision "$REV" --dataset "$FG_DATASET" \
  --schedule "$PAIR/foreground-schedule.json" --condition "$CONDITION" --provider "$JETSON_PROVIDER" \
  --intra-op-threads "$JETSON_THREADS" --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" \
  --warmup "$FG_WARMUP" --deadline-ms "$FG_DEADLINE_MS" --in-flight-cap "$FG_CAP" \
  --start-at-unix-ns "$START_AT_UNIX_NS" > "$PAIR/$CONDITION-foreground.jsonl"

python -m fleetmesh.profiling pair --baseline "$PAIR/helper-only-foreground.jsonl" \
  --shared "$PAIR/shared-foreground.jsonl" --baseline-helper "$PAIR/helper-only-helper.jsonl" \
  --shared-helper "$PAIR/shared-helper.jsonl" > "$PAIR/foreground-pair.json"
```

For shared runs, pass the same future `--start-at-unix-ns` to the Pi remote command instead of `--start-delay-ms`, and verify the boards' wall-clock alignment before using that shared coordinate. Each board converts the requested start into its own monotonic release schedule. The pair summary checks that the helper was ready before release, that no borrowed handler overlapped the baseline and that at least one borrowed dispatch overlapped the shared foreground window on the Jetson clock. Each foreground completion at or after its release-relative deadline counts as a miss. Overflow and execution failure also count as misses. The pair summary recomputes both miss rates with all offered foreground jobs in the denominator and reports the shared-minus-helper-only change in percentage points.

Use the resulting measurements to propose numeric settings with run IDs, sample counts, loads and provider/device observations. Attach raw data and keep any approval separate from draft proposals. The setup and profile commands record measurements and leave policy settings to the later milestones.
