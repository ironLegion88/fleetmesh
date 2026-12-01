# Performance profiling

Run the [matched physical smoke](testbed-setup.md) successfully first and retain its evidence. Choose trial values based on the boards in use and record them as draft until approved. Keep workstation loopback runs labeled `workstation`. The commands below assume the same checkout and environment used for the smoke.

## Record the deployment

Create one trial directory under `runs/` for the exact revision, commanded parameters and evidence. Record the board models, OS and packages, Python and accelerator wheel digests, actual providers, link addresses, link profile, power modes, cooling and ambient conditions. Save `git rev-parse HEAD`, `python -m pip freeze`, `ip -br address`, `ip -s link`, `ethtool "$TEST_IF"` and `tc -s qdisc show dev "$TEST_IF"`. Save `nvpmodel -q` on Jetson if available. The Jetson `tegrastats` stream and Pi temperature/frequency from `/sys/class/thermal/thermal_zone*/temp` and `/sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq` can capture resource behavior. Use an explicit sampling interval and save the commands and timestamps with the trial. Keep collection settings consistent across the matched trials. [NVIDIA TegraStats documentation](https://docs.nvidia.com/jetson/archives/r36.4.4/DeveloperGuide/AT/JetsonLinuxDevelopmentTools/TegrastatsUtility.html)

Save the resolved trial values in `draft-deployment.txt`, including the link parameters, provider, resource collection, load and deadline values. Keep the file beside the raw traces.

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

## Establish and verify clock alignment

Use chrony to establish a bound on the Pi and Jetson wall-clock offset for a shared start time and the cross-host helper-coverage check. Each host continues to use its own monotonic clock for elapsed intervals, deadlines and foreground outcomes. The bootstrap found both boards unsynchronized. Archive timestamps prompted the check and are outside the clock evidence used for measurements. On 2026-11-27 the owner approved the Jetson as the Pi's sole local chrony reference over the direct link, with the criteria in the [commissioning record](checkpoint-1/implementation-and-evaluation-plan.md#testbed-commissioning-record). Run `week1-clock-20261126T201632Z` installed it. Qualification under the drift-based model is in `week1-clock-20261126T205355Z` (see [Clock qualification result](#clock-qualification-result)). [chronyc tracking and source diagnostics](https://chrony-project.org/doc/latest/chronyc.html)

Stage chrony and its dependencies from the signed distribution repository while approved management access is available, or use verified offline package staging. On each board, verify the installed binary and version with `chronyd -v` and identify the installed service unit and its controller before choosing which service will discipline the clock.

- **Management path, preferred.** Configure both boards as clients of the same approved trusted NTP reference, reached through a management interface independent of the shaped Ethernet link. Use the selected reference as each board's `server`. Check the selected numerical source and route on both boards. Save evidence that the reference stayed selected for the whole interval.
- **Isolated link, proposed fallback.** Configure the Jetson to serve its chrony local reference on the test address. Use `local stratum` with the approved stratum, `bindaddress` for the Jetson test address, and `allow` for the Pi test address as a `/32`. Scope UDP port 123 at the firewall to the [Pi and test interface](testbed-setup.md#restrict-helper-and-clock-traffic). On the Pi, use the Jetson's test IPv4 address as the only `server`. Verify the Jetson is in local mode and the Pi selects the Jetson. This mode aligns the Pi to the Jetson's served clock. Its time can differ from UTC. Keep server time smoothing disabled for the estimate below. [chrony configuration](https://chrony-project.org/doc/latest/chrony.conf.html)

After the clock plan is approved, review the shipped `server`, `pool` and included source files. Disable sources outside the chosen mode and disable competing clock-disciplining services on each board. Complete any initial clock step and allow the selected source to stabilize before the helper and replay processes start. Check the daemon's startup step policy. Run without clock steps, daemon restarts, source switching or reboot through the measured window. Collect the following block on **both** boards before the helper starts, at the planned sampling cadence during each trial and after helper drain. Capture source routing and diagnostics with each link condition, including under impairment when NTP uses the test link. Record poll age, reach, selected source, leap status, the active service and relevant logs. Set `SELECTED_NTP_IPV4` to the selected source's numerical address on boards with an external source. A before-run snapshot covers only that sample time.

```sh
date -u --iso-8601=ns
timedatectl status
chronyc -n tracking
chronyc -n sources -v
chronyc -n sourcestats -v
# Run for an IPv4 network source on either board
ip -4 route get "$SELECTED_NTP_IPV4"
```

Use only fresh samples that establish the expected clock state. For a board following a network reference, require synchronized `tracking`, the expected selected source in `sources`, and sample ages within the approved limit. An unsynchronized client, missing expected source or stale sample cannot support the bound. In isolated mode, apply that client check to the Pi. On the Jetson, verify chrony's explicit local-reference state in `tracking` (shown by reference ID `7F7F0101` with no external name or address), that chrony is serving on the approved interface, and that the fresh Pi samples select it. Check the Jetson's diagnostic freshness through the planned sampling cadence and service continuity. [chronyc tracking and sources](https://chrony-project.org/doc/latest/chronyc.html)

Calculate and retain a per-trial bound using the time-stamped diagnostics. Use seconds for all time fields.

1. For each usable sample, compute `E = abs(System time) + Root dispersion + Root delay / 2` from `tracking`. In common-reference mode, add each host's maximum usable `E` over the qualified window. This estimate assumes that the trusted reference is correct. In isolated mode, take the Pi's maximum usable `E` relative to the Jetson's served reference. Add the Jetson's maximum usable `abs(System time)` over that window. This is the offset between the Jetson OS wall clock and the NTP clock maintained and served by its `chronyd`. The Jetson's local root statistics do not establish UTC accuracy in this mode. [chronyc clock accuracy estimate](https://chrony-project.org/doc/latest/chronyc.html#tracking)
2. Add a drift allowance for the largest gap or stale-sample age across the full helper and replay interval, including gaps between board snapshots. Multiply that duration by a conservative relative drift rate in seconds per second. A rate stated in ppm converts by multiplying by `10^-6`. Record the basis for the rate and an allowance for sampling or synchronization uncertainties the reported terms do not cover. Use shaped-link diagnostics when NTP can share the impaired link.
3. Round the resulting bound up to whole milliseconds, with a minimum of 1 ms, and record it as `CLOCK_UNCERTAINTY_MS`. Retain inputs, arithmetic, units, sample timestamps, assumptions and source continuity with the trial. If samples cannot support the full window, or a step or source change occurred, retain the run as disrupted and repeat before relying on the coverage check.

## Clock qualification result

Chrony is installed on both boards (Pi 4.6.1-3+deb13u2, Jetson 4.5-1ubuntu4.2) from the signed distribution repositories over the management path in run `week1-clock-20261126T201632Z`. Installing chrony removes the `systemd-timesyncd` package on both distributions. The run backed up the timesyncd configuration and service state and wrote a rollback script that reinstalls timesyncd and restores the backup. Only the Pi rollback was exercised (before the final configuration). The Jetson rollback is untested and is not claimed.

- **Jetson.** Local reference: stratum 10, reference ID `7F7F0101`, no sources, no smoothing, NTP bound to the test address, `allow` for the Pi `/32` only, UDP 123 allowed only from the Pi on the test interface and dropped otherwise. Rules are not persisted across reboot.
- **Pi.** Jetson test address as the sole `server` (`iburst`, poll 4 to 16 s), no pool or sourcedir, server port disabled, step only during the first three updates.

**Collector.** One persistent `chronyc -c` session per board. Wall and monotonic anchors surround each `tracking` request and reply on the board. Sources, sourcestats and chronyd identity come from separate spawns every 30 s, outside the sampled exchange. The step check flags wall-versus-monotonic disagreement above 1 ms. The tracking spans are collector latency, reported separately and not gating. A Jetson-only smoke measured a median span of 0.59 ms and a maximum of 1.7 ms.

**Frozen bound model (owner, 2026-11-27).** `bound = max Pi E + max Jetson |System time| + rate x max(worst sample gap, worst source age) + rate x max sample span`, rounded up to whole milliseconds with a 1 ms minimum. `E = |System time| + root dispersion + root delay / 2`. Source age is the larger of the wall anchor minus chrony's reference time and the sources `LastRx`. For each board, `rate` is the largest per-sample (|Frequency| + Skew) in ppm. Frequency is the correction chrony applies and Skew is the uncertainty of that estimate, so their sum bounds how fast the clock would walk if the correction stopped holding. The relative rate is the sum over both boards. A fixed 10 ppm figure and the half-span and full-span variants are reported beside it for comparison.

### Clock bound: options and decision

- **Question.** How should the sampling uncertainty of the clock diagnostic enter the bound that checks cross-host coverage?
- **Half-span.** Adds half the `tracking` call span per host. Reported 4 ms (`week1-clock-20261126T201632Z`). It measures where inside the call the reply was formed, which is an assumption, not a measurement.
- **Full-span.** Adds the whole collection span per host. Reported 16 ms for the first three-call collector (7 ms when only the tracking exchange is charged, with a fixed 10 ppm drift). It measures how long the collector took to read the clock, not how wrong the clock is.
- **Drift-based.** Charges only what the clock can do while a reading ages: rate x (worst gap or source age, plus sample span). It uses the chrony-measured Frequency and Skew. Recomputed on the first run's raw data it gives 3 ms (rate 37 ppm, worst source age 64 s, chrony terms 0.21 ms), and on the new window 2 ms (run `week1-clock-20261126T205355Z`). The 10 ppm comparison gives 1 ms.
- **Why not the first two.** Both turn collector latency (process spawn time, a property of the tool) into clock error. A faster reader would change the "uncertainty" without changing the clocks. The independent Reviewer found the same weakness: half-span was chosen after the first full-span result and had no independent basis.
- **History.** Half-span was picked after a first result, then rejected by the owner and the Reviewer. The owner first required full-span, then on 2026-11-27 chose drift-based. Run `week1-clock-20261126T201632Z` is the half-span record, with a 50 ms step threshold and no source-age term. Its data was recomputed under the final model. The Reviewer fixes (1 ms step threshold, source age, recorded arguments) apply to later runs.
- **Decision.** Drift-based model, owner, 2026-11-27. Collector latency is reported, not gated.
- **Supports.** Relative alignment of the Pi to the Jetson clock for shared starts and coverage checks. **Does not support.** Any absolute UTC claim, or a bound under link shaping.
- **Margin check.** The load pilot `week1-load-pilot-20261126T214615Z` supplied the margin: the smallest cross-host coverage margin was 2.18 s over 33 trials, so the 10 percent limit is 218 ms and the bound (at most 3 ms in those trials) passes.

**Result under the frozen model: `CLOCK_UNCERTAINTY_MS` = 2, below the 5 ms bound** (run `week1-clock-20261126T205355Z`, 12 minute window, 145 samples per board at 5 s, no step, restart, reboot or source change, Pi selected the Jetson throughout). Terms: max Pi E 0.198 ms, Jetson |System time| 0.03 us, drift rate 37.6 ppm (Pi |Frequency| 26.8 + Skew 1.1, Jetson 10.3 + 0), worst gap 5.0 s, worst source age 47.7 s, max span 4.1 ms, drift allowance 1.79 ms. Comparisons: fixed 10 ppm 1 ms, half-span 4 ms, full-span 7 ms. Collector latency (reported, not gating): Pi median 0.17 ms and maximum 4.1 ms, Jetson median 0.81 ms and maximum 1.6 ms. A Pi management outage of about 5 minutes preceded the window and did not reboot or restart anything. Load stayed below 1.0 on both boards.

The 10% of the smallest cross-host timing margin criterion is evaluated in the load pilot result below. The bound supports relative alignment only, not absolute UTC.

Collect diagnostics with `src/clock_qualification.py`: `collect` writes tracking records with anchors and spans plus slower sources snapshots before, during and after a window, and `bound` applies the formulas above and the continuity checks. Raw evidence stays under `runs/`.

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

Run the model command separately for Tiny and Nano on the Pi and Tiny on the Jetson. Use the same argument construction for the [separate provider probe](testbed-setup.md#prove-which-providers-actually-executed), including the provider order and ORT thread settings. The model command uses one persistent session, warms it before emitting samples, and preloads the original JPEGs. Decode, preprocessing, ORT and postprocessing are still measured on each sample. Each process measures with its local monotonic clock.

```sh
REV=$(git rev-parse HEAD)
python -m fleetmesh.profiling model --site "$BOARD_ROLE" --revision "$REV" --model "$MODEL" \
  --dataset "$DATASET" --provider "$PROVIDER" --intra-op-threads "$THREADS" \
  --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" \
  --warmup "$WARMUP" --repetitions "$REPETITIONS" > "$TRIAL/model-$BOARD_ROLE-$MODEL.jsonl"
python -m fleetmesh.profiling summarize --trace "$TRIAL/model-$BOARD_ROLE-$MODEL.jsonl" \
  > "$TRIAL/model-$BOARD_ROLE-$MODEL-summary.json"
```

### Warm CPU result (draft settings)

Run `week1-cpu-warm-c0c22b3-20261126T205636Z` ran every configuration host-locally on the pinned CPU environments at revision `c0c22b3` (installed archive digest and both manifest digests verified on each board before the run). Draft settings, pending owner confirmation of adequacy: seeded selection (seed `20261127`, 64 non-smoke COCO val2017 images), 10 warmups, 10 repetitions (640 samples per configuration), persistent session, preloaded original JPEGs, `CPUExecutionProvider`, intra-op threads 1 and all cores (Pi 4, Jetson 6), run on the Wi-Fi management path with the test link idle. Ambient temperature was not measured. Service is decode plus preprocess plus ONNX plus postprocess in milliseconds, p50 / p95 / p99.

| Board | Model | Threads | Service p50 / p95 / p99 | ONNX p50 |
| --- | --- | --- | --- | --- |
| Pi | Tiny | 1 | 273.7 / 275.8 / 278.3 | 265.8 |
| Pi | Tiny | 4 | 103.7 / 107.0 / 120.6 | 95.1 |
| Pi | Nano | 1 | 90.4 / 92.2 / 94.2 | 82.5 |
| Pi | Nano | 4 | 50.9 / 53.1 / 54.7 | 42.4 |
| Jetson | Tiny | 1 | 419.6 / 423.3 / 427.1 | 407.6 |
| Jetson | Tiny | 6 | 100.7 / 107.6 / 129.0 | 87.9 |

- **Providers.** A matching probe per configuration kept the raw ORT JSON profile. Configured and session providers were `CPUExecutionProvider` only. Available providers were `CPUExecutionProvider` and `AzureExecutionProvider` and every profiled node ran on the CPU provider (2167 Tiny and 2827 Nano operator events). No fallback occurred. The Jetson accelerator is covered in the next section.
- **Stability.** Per-repetition p50 spread (maximum minus minimum across the ten repetitions) was 0.18 ms (Pi Tiny, 1 thread), 0.31 (Pi Tiny, 4 threads), 0.44 (Pi Nano, 1 thread), 0.27 (Pi Nano, 4 threads) and 0.90 (Jetson, 6 threads), up to 1.46 ms (Jetson Tiny, 1 thread), recomputed from the raw traces of `week1-cpu-warm-c0c22b3-20261126T205636Z`; no block showed throttling. Pi `get_throttled` read `0x0` in all 306 two-second samples. Pi CPU stayed at 2.4 GHz under load (ondemand governor), peak 55.7 C (Tiny, 4 threads). The Jetson ran NV Power Mode 25W with the CPU capped at 1.344 GHz (schedutil governor) and peaked at 52 C. The all-core tails have larger p99 (maximum 177.6 ms Jetson, 141.4 ms Pi, single-sample outliers).
- **Reading.** Four threads on the Pi Tiny give 2.6 times lower service time than one thread. The Jetson CPU at 25W is 1.5 times slower than the Pi on one thread and matches the Pi at all cores (100.7 versus 103.7 ms), so CPU-only borrowing does not beat local Pi Tiny. Nano at all cores is about half the Pi Tiny service time. Accelerator execution is measured below.
- **Caveat.** `chronyd` was running on both boards, as configured by the clock phase. Host-local timing used the local monotonic clock and was unaffected by wall-clock steps.

### Warm Jetson CUDA result (draft settings)

Run `week1-jetson-accel-3fea0df-20261126T212015Z`, profile `profile-20261126T213339Z`, ran Tiny host-locally on the Jetson with `CUDAExecutionProvider` then `CPUExecutionProvider`, onnxruntime-gpu 1.32.0 (CUDA 13.2, cuDNN 9.20) in a separate venv, the same revision `c0c22b3` runtime, the same seeded 64 images (same manifest digest), 10 warmups, 10 repetitions, NV Power Mode 25W and the CPU capped at 1.344 GHz as in the CPU baseline. The GPU governor moved between 306 MHz idle and the 918 MHz maximum during load (1 Hz sampling). Service p50 / p95 / p99 in milliseconds, compared with the CPU rows above:

| Provider | Threads | Service p50 / p95 / p99 | ONNX p50 |
| --- | --- | --- | --- |
| CPU (ORT 1.22.0) | 1 | 419.6 / 423.3 / 427.1 | 407.6 |
| CPU (ORT 1.22.0) | 6 | 100.7 / 107.6 / 129.0 | 87.9 |
| CUDA (ORT 1.32.0) | 1 | 24.8 / 27.5 / 30.4 | 12.6 |
| CUDA (ORT 1.32.0) | 6 | 25.0 / 27.7 / 30.9 | 13.0 |

- **Providers.** Configured and session providers were CUDA then CPU. Every profiled node event ran on `CUDAExecutionProvider` (2178 events per probe, none on CPU), so no fallback occurred.
- **Reading.** CUDA service time is 4.1 times lower than the six-thread CPU (100.65 / 24.78 ms = 4.06, recomputed from `week1-jetson-accel-3fea0df-20261126T212015Z`) and 16.9 times lower than one thread, and the ONNX stage alone is about 7 times lower than six-thread CPU. Decode (5.5 ms), preprocess (1.9 to 2.5 ms) and postprocess (4.1 ms) now make up about half the service time, so the Jetson host path rather than the model dominates. Thread count no longer matters. Per-repetition p50 drifted at most 1.1 ms. The Jetson is faster than the Pi's best Tiny result (103.7 ms) by about 4 times, which makes remote borrowing viable in principle.
- **Caveats.** The first inference in a process takes about 0.7 s (CUDA and cuDNN initialization), so the helper must warm up before it reports ready. CUDA detections match CPU ones to within 3.4e-4 in confidence and 1.2e-4 in coordinates, not bit for bit (see the [provider proof](testbed-setup.md#prove-which-providers-actually-executed)). The CPU baseline used a different ONNX Runtime version. The profile ran on the Wi-Fi management path with the test link idle. Power mode MAXN_SUPER was not tried and stays an owner decision. TensorRT was not installed (download over budget).

## Replay a remote load profile

> **Revision note.** The helper start-up and `profiling remote` replay below describe the Week 1 helper at revision `c0c22b3`. They do not apply to the Week 2 helper, which needs `--run-id`, `--closed-runs-file` and an approved profile, and emits the Week 2 event set. `docs/runtime-acceptance.md` supersedes this section for the Week 2 helper. Rerun the Week 1 tools only against a helper built from `c0c22b3`.

Use a verified COCO dataset manifest. Generate and retain the exact schedule for each offered rate, then reuse it for matching link conditions. The published smoke manifest can verify the mechanics with its two images. Use designed input selections for measurements intended to support calibration. Set `JITTER_MS=0` for steady release periods. Variable schedules use seeded integer period deviations with positive `JITTER_MS` less than `PERIOD_MS`.

```sh
python -m fleetmesh.profiling schedule --dataset "$DATASET" --regime "$REGIME" \
  --seed "$SEED" --period-ms "$PERIOD_MS" --jitter-ms "$JITTER_MS" --count "$COUNT" \
  --output "$TRIAL/remote-schedule.json" > "$TRIAL/remote-schedule-info.json"
sha256sum "$TRIAL/draft-deployment.txt" "$DATASET" "$TRIAL/remote-schedule.json" > "$TRIAL/config-sha256.txt"
```

On the Jetson, use the isolated helper setup and warm the actual helper session before it reports ready. Use the same settings and known input for warmup across trials. Keep this helper active until the requester and foreground processes have finished. Then stop from its foreground console with Ctrl-C or send `SIGTERM` to the background process. For scripted local shutdown, pass `--stop-file` with an initially absent path and create that marker after the replay ends. The service stops accepting new calls and drains physical workers, then records `helper_stopped`. Keep that final event and the attempts that preceded it. Endpoint request and response sizes in traces refer to Protobuf message sizes.

```sh
python -m fleetmesh helper --site jetson --revision "$REV" --bind "$JETSON_IP" --port "$PORT" \
  --pi-ip "$PI_IP" --provider "$JETSON_PROVIDER" --intra-op-threads "$JETSON_THREADS" \
  --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" --workers "$HELPER_WORKERS" \
  --warmup "$HELPER_WARMUP" --warmup-dataset "$DATASET" > "$TRIAL/helper.jsonl"
```

On the Pi, invoke open-loop replay after the helper is ready. Use the same schedule and the same requester settings each time you change only the link condition. The cap includes accepted queued and active client jobs. Every scheduled offer carries its own request ID and retains a terminal state. An offer is retained with status `OVERFLOW` when the cap is full. Each RPC has a finite explicit timeout measured from submission. The traces distinguish the release, handling, executor wait, request preparation, RPC interval, validation and terminal outcome. The gRPC runtime can refuse extra work before entry to the helper handler. The helper trace shows physical execution intervals for observed dispatches through return from the detector, including computation that outlasts the requester.

```sh
python -m fleetmesh.profiling remote --site pi --revision "$REV" --dataset "$DATASET" \
  --schedule "$TRIAL/remote-schedule.json" --condition "$LINK_CONDITION" --jetson-ip "$JETSON_IP" \
  --port "$PORT" --max-jpeg-bytes "$MAX_JPEG_BYTES" --workers "$CLIENT_WORKERS" \
  --in-flight-cap "$CLIENT_CAP" --timeout-ms "$RPC_TIMEOUT_MS" --connect-timeout-ms "$CONNECT_TIMEOUT_MS" \
  --start-delay-ms "$START_DELAY_MS" > "$TRIAL/remote.jsonl"
# Stop the helper gracefully on the Jetson and collect its complete trace before summarizing.
python -m fleetmesh.profiling summarize --trace "$TRIAL/remote.jsonl" --helper-trace "$TRIAL/helper.jsonl" \
  --clock-uncertainty-ms "$CLOCK_UNCERTAINTY_MS" \
  > "$TRIAL/remote-summary.json"
```

For a physical two-host profile, supply the full-run [clock bound](#establish-and-verify-clock-alignment) as `CLOCK_UNCERTAINTY_MS`. The summary uses it to verify that the helper covered the requester measurement interval. It uses host-local monotonic intervals for all latency calculations. On a single-host loopback run, omit the uncertainty argument and use the shared boot and monotonic clock.

Repeat at multiple draft rates covering light load through saturation, on both the normal and constrained Ethernet conditions. Compare offered and successful counts, achieved throughput, tails, refusals and overflows across the saved summaries. Summary percentiles use nearest rank. The requester RPC interval minus the whole matched helper handler interval is an **unattributed residual**. It can contain transport, gRPC parsing and framing, scheduling outside the handler and other instrumentation gaps. The helper's entry-to-dispatch interval covers handler validation. gRPC-internal queue depth, framework time before handler entry and one-way transport are unavailable in these traces.

### Remote load pilot result (draft settings)

Run `week1-load-pilot-20261126T214615Z` (Pi requester to the Jetson helper over the direct link, normal condition, no shaping). Method: the helper ran in the CUDA venv (onnxruntime-gpu 1.32.0, CUDA then CPU provider, 6 threads, 1 worker, 10 warmups before it reported ready), the Pi used its CPU venv with steady schedules, 5 s RPC timeout, 4 client workers and an in-flight cap of 4, 30 s ramp steps and 60 s sweep trials. Every trial started a fresh warm helper, drained it with a `helper_stopped` check, and collected Pi and Jetson clock diagnostics before, during and after. Jetson power mode read 25 W before and after every trial (67 reads). Pi `get_throttled` read `0x0` in all 67 snapshots. All 33 accepted trials qualified under the drift-based bound (1 to 3 ms, maximum 3 ms, below the 5 ms bound).

**Ramp (4 client workers).** The successful-request rate follows the offered rate up to 16.1 per second with every request answered `OK`. At 23.8 per second, 24.5 percent are refused with `RESOURCE_EXHAUSTED`. At 32.3 per second only 16.2 per second succeed (50.2 percent), at 47.6 per second 23.5 and at 62.5 per second 29.0 (46.3 percent). The completed rate rises again under heavy overload because the single-worker helper has no waiting room and refuses whatever arrives while it is busy, so it is not capacity in the usual sense. The driver's stop rule (success flattening) did not trigger on this non-monotonic curve, so the ramp ran all 12 rates; its automatic capacity (28.97 per second, the maximum delivered) is the overload ceiling, not the knee.

**Sweep.** Offered rates of 0.25, 0.5, 0.8, 1, 1.25, 1.5 and 2 times a reference of 16 per second (the highest clean ramp rate, chosen from the ramp; it stayed a draft choice, and 16 per second was later approved as the stress rate of the paired trials), three balanced blocks (randomized, rotated and alternating order), 21 trials, `normal` arm only. Latency is for successful responses (Pi submission to validated reply), median of the three per-trial percentiles in milliseconds.

| Offered per s | Completed per s | Success | p50 | p95 | p99 |
| --- | --- | --- | --- | --- | --- |
| 4.00 | 4.01 | 100 % | 52.2 | 58.8 | 62.4 |
| 8.00 | 8.01 | 100 % | 52.0 | 58.1 | 63.4 |
| 12.82 | 12.83 | 100 % | 47.6 | 56.7 | 61.3 |
| 16.13 | 16.11 | 99.9 % | 43.8 | 54.5 | 58.7 |
| 20.00 | 19.46 | 97.3 % | 38.9 | 50.1 | 55.5 |
| 23.81 | 20.44 | 85.8 % | 35.3 | 52.0 | 54.7 |
| 32.26 | 16.23 | 50.3 % | 43.7 | 54.0 | 57.7 |

All failures were helper `RESOURCE_EXHAUSTED` refusals (gRPC admission with one worker). There were no timeouts, expiries or client overflows, and per-rate completed rates varied by under 0.4 per second between blocks except at 23.8 per second (19.4 to 22.1). The knee is between 16 and 20 offered requests per second: 99.9 percent success at 16.1 and 97.3 percent at 20. Completed throughput peaks near 20 per second in the sweep.

- **Latency falls as load rises.** The helper's worker time per request p50 drops from 47 ms at 4 per second to 31 ms at 24 per second and 26.6 ms at 62.5 per second, close to the 25 ms of the local CUDA profile. The Jetson GPU governor idles at low clocks between sparse requests, so a lightly loaded helper is slower than the busy-state profile. Pace estimates and any reservation policy should not use the busy-state 25 ms for sparse requests.
- **4 versus 8 workers.** Not run. The peak in-flight count at offer time never exceeded 2 against a cap of 4 at any rate (including 62.5 per second), and the refusals come from the helper, not from the client cap, so more client workers have no headroom to use. A single 8-worker repeat would only add queueing at the helper.
- **Clock and margin.** Smallest cross-host timing margins over all 33 trials: helper ready to scheduled start 65.6 s, last requester outcome to helper stop request 2.18 s (trial `b1-normal-p50-w4`). The smallest overall is 2.18 s, so 10 percent is 218 ms against a bound of at most 3 ms, and the 10 percent check passes. The margin here is the coverage margin the summary tests, not an RPC timing margin. The bound is for relative alignment of the Pi to the Jetson only.
- **Driver faults found and fixed.** The summaries were written as UTF-16 by PowerShell redirection, so the capacity step read nothing (capacity blank in the log); the readers now accept UTF-8 and UTF-16 and the driver writes UTF-8. A `job-status` ssh call hung for over four minutes in trial `b1-normal-p125-w4` and exceeded the 210 s limit. That attempt is kept as failed, with its raw data, and it was repeated as `-a2`. All driver ssh and scp calls now run with redirected stdio and a hard timeout. Both fixes are in the ignored driver directory.
- **Caveats.** Single ambient condition, one helper process per trial, the Pi at its CPU governor defaults, draft sweep reference of 16 per second.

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
  --shared-helper "$PAIR/shared-helper.jsonl" --shared-remote "$PAIR/shared-remote.jsonl" \
  --clock-uncertainty-ms "$CLOCK_UNCERTAINTY_MS" > "$PAIR/foreground-pair.json"
```

For shared runs, pass the same future `--start-at-unix-ns` to the Pi remote command instead of `--start-delay-ms`, and verify the boards' wall-clock alignment before using that shared coordinate. Each board converts the requested start into its own monotonic release schedule. Stop the helper and collect its drained trace in each arm after the foreground and optional borrowed replay have ended. The pair summary checks the helper's revision, model and host boot clock, confirms readiness through each replay and verifies that the baseline recorded zero borrowed activity in its measurement window. The shared arm needs a completed borrowed ONNX execution from the specified Pi remote run overlapping the foreground window on the Jetson clock. Borrowed activity from another run invalidates that pair. The summary also reports how many borrowed ONNX intervals overlapped actual foreground ONNX intervals. Each foreground completion at or after its release-relative deadline counts as a miss. Overflow and execution failure also count as misses. The pair summary recomputes both miss rates with all offered foreground jobs in the denominator and reports the shared-minus-helper-only change in percentage points.

Use the resulting measurements to propose numeric settings with run IDs, sample counts, loads and provider/device observations. Attach raw data and keep any approval separate from draft proposals. The setup and profile commands record measurements and leave policy settings to the later milestones.

### Paired foreground result (draft settings, CUDA, 25 W)

Runs `week1-paired-c0c22b3-20261126T235708Z` (primary, borrowed load 8 per second, 125 ms period) and `week1-paired-c0c22b3-20261127T003015Z` (stress, 16 per second, 62 ms period, the knee). Owner approved the design on 2026-11-27. Method: direct link, no shaping; Jetson foreground in a separate process and ONNX session (onnxruntime-gpu 1.32.0, CUDA then CPU, all nodes on CUDA, 6 threads, 10 warmups), 100 ms period, 40 ms jitter in the variable regime, 100 ms deadline, in-flight cap 2, 300 offers; a fresh warm ready helper (1 worker) in both arms; one future start anchor from the Pi clock passed to the Jetson foreground and the Pi replay; the same foreground schedule per regime and the same borrowed schedule in every shared arm (Pi CPU venv, 4 client workers, cap 4, 5 s timeout, 242 or 485 offers). Three balanced repeats (arm order alternates, cells shuffled) of steady and seeded variable regimes: 12 pairs, 24 arms. Misses count completion at or after the deadline, overflow and execution failure over all 300 scheduled offers.

Result: **foreground deadline misses were 0 of 300 in every arm of every pair, so the shared-minus-helper-only change is 0.0 percentage points per repeat and pooled, in both regimes and at both borrowed rates.** All 7200 foreground offers returned `OK`. Borrowing shows up in latency, not misses: the foreground p95 response rose from 51 to 57-60 ms at 8 per second and from 51 to 52-53 ms at 16 per second (p50 unchanged to slightly lower, 42-44 ms), still about 40 ms inside the deadline.

| Borrowed rate | Regime | Foreground ONNX overlapped by borrowed ONNX (per repeat) | Borrowed latency p50 / p95 / p99 (ms, per repeat range) | Borrowed outcomes |
| --- | --- | --- | --- | --- |
| 8 per s | steady | 97, 87, 90 of 240 | 47-48 / 64-66 / 68-70 | 726 of 726 OK |
| 8 per s | variable | 105, 97, 97 of 237 | 48 / 64-65 / 67-72 | 726 of 726 OK |
| 16 per s | steady | 175, 181, 181 of 482-483 | 42 / 54-55 / 58-61 | 1457 of 1458 OK (1 refusal) |
| 16 per s | variable | 193, 194, 192 of 474-476 | 42-43 / 54-55 / 60-62 | 1452 of 1458 OK (6 `RESOURCE_EXHAUSTED`) |

Overlap is the number of borrowed helper ONNX executions that overlapped a foreground ONNX interval on the Jetson (pair summary `borrowed_onnx_executions_simultaneous_with_foreground_onnx`) out of the borrowed executions inside the foreground window: 36-44 percent at 8 per second and 36.3-40.9 percent at 16 per second. So the contention was real on both arms, and the GPU absorbed it within the deadline at this foreground rate. Clock: all 24 arms qualified under the drift-based bound, 1 to 2 ms (at most 5 ms), with before, during and after diagnostics and Jetson power mode checked at 25 W before each arm (the after reading is recorded). A 100 ms foreground at 10 per second leaves headroom: with a service time near 25 ms, a deadline-miss effect would need a heavier foreground or a longer borrowed service (the 8 per second borrowed requests ran about 47 ms on the helper because the GPU idles between sparse requests).

Notes and driver changes (ignored directory): the foreground process now uses the CUDA venv (`board.sh fg-start` takes a venv argument; the pilot only moved the helper), the provider default is CUDA then CPU, the run name was changed to `week1-paired-<revision>-<timestamp>`, and `board.sh` accepts that prefix. `-StartLeadSec 60` was used (draft default 120) to shorten arms. No ssh timeouts, retries or failed attempts. The pair summary files are UTF-16 (PowerShell redirection, same as the pilot); `extract-summary.py` reads them. The firewall needed no helper rules (INPUT policy ACCEPT; only the existing UDP 123 allow and drop rules), the helper listener closed after every arm, and no stray processes remained on either board. Caveats: one foreground rate, one ambient condition, borrowed schedule replayed from the Pi CPU venv, the 16 per second stress shows 7 helper refusals (0.5 percent) at the knee, and the effect on a heavier foreground (shorter deadline or higher rate) is untested.

### Heavier-foreground paired result (draft settings, CUDA, 25 W)

Run `week1-paired-c0c22b3-20261127T014355Z` (27 Nov, 01:44 to 02:14 UTC; the driver names every paired run `week1-paired-<revision>-<timestamp>`, so the "heavy" label is carried here, not in the directory name). Owner approved on 2026-11-27: foreground period 50 ms (the foreground alone uses about half the GPU), borrowed load 8 per second (125 ms period, 122 offers, Pi CPU venv, 4 client workers, cap 4), everything else as in the earlier paired runs: 100 ms deadline, cap 2, 300 foreground offers (15 s window), 40 ms jitter in the variable regime, three balanced repeats, helper-only versus shared arms, warm ready helper, shared future anchor (`-StartLeadSec 60`), direct link, CUDA at 25 W, no power, chrony or network profile change. Command: `paired.ps1 -KneePeriodMs 125 -FgPeriodMs 50 -Links normal -Repeats 3 -StartLeadSec 60`. 12 pairs, 24 arms, no failed attempts or retries. Clock bound (drift-based, per pair) 1 to 2 ms, so every pair qualifies at 5 ms or less. Borrowed requests: 122 of 122 OK in every shared arm.

| Regime | Misses per repeat, helper-only (of 300) | Misses per repeat, shared (of 300) | Pooled miss, helper-only / shared | Change (pp) |
| --- | --- | --- | --- | --- |
| Steady | 0, 0, 0 | 0, 0, 0 | 0.00 / 0.00 percent | 0.00 |
| Variable | 7, 8, 8 | 8, 9, 7 | 2.56 / 2.67 percent (23 / 24 of 900) | +0.11 (per repeat +0.33, +0.33, -0.33) |

All variable-regime misses are `OVERFLOW` (in-flight cap 2): a jittered arrival burst finds both slots busy at a 50 ms mean period. They occur at the same rate with and without borrowing, so they come from the foreground's own schedule, not from the helper.

Foreground successful-response latency (ms, three repeats): steady p50 34.2-34.6 helper-only versus 33.0-33.5 shared, p95 44.0-44.4 versus 47.1-48.1, p99 46.1-46.9 versus 51.9-52.0; variable p50 36.1-37.1 versus 34.8-35.1, p95 54.9-59.3 versus 57.3-60.5, p99 70.4-74.9 versus 66.9-72.9. Borrowed ONNX executions overlapping foreground ONNX: 73-78 of 120 (60.8-65 percent) steady and 77-80 of 117 (66-68 percent) variable, up from 36-44 percent at the 100 ms foreground. Borrowed latency p50 / p95: 44-48 / 55-59 ms.

Reading: even with about half the GPU taken by the foreground and about two thirds of borrowed executions overlapping it, borrowing at 8 per second added no deadline misses (0.0 pp steady, +0.11 pp variable, inside the repeat-to-repeat spread of one request in 300). It cost foreground tail latency in the steady regime (p95 +3 to +4 ms, p99 +5 ms). This load therefore does not show where borrowing starts to hurt; the foreground deadline of 100 ms is still twice the 50 ms period and about four times the 25 ms service time, so the next test is a tighter deadline or a higher foreground rate, or borrowing at the 16 per second knee. Cleanup: no firewall rule was added (INPUT policy ACCEPT with only the existing UDP 123 allow and drop pair), the helper listener closed after every arm (`helper_stopped` seen), and a final readback found no listener on the helper port and no stray processes on either board. `extract-summary.py` from the earlier paired run reads the UTF-16 pair files; its output is `extract-output.txt` in the run directory.

### Constrained-link result (draft settings, CUDA, 25 W)

Run `week1-constrained-c0c22b3-20261127T010554Z` (27 Nov, 01:06 to 01:42 UTC). The shaper was installed on the Pi's test-interface egress only, with an owned qdisc handle: root `prio 10:` with a `netem 20:` child (10 Mbit/s rate limit, +20 ms delay, 0 percent extra loss) and a u32 filter that sends UDP port 123 to an unshaped band, so NTP bypasses the shaper. Before each block the existing root was inspected (the kernel default `fq_codel`), and the script refuses to replace anything unmanaged. After each block the handle was removed and the qdisc listing was verified equal to the pre-install listing (three of three, captures in `netem/` and `qdisc-before/under/after.txt`). No firewall rules were added and the Jetson was not shaped, so responses return unshaped. Everything else matches the normal-link sweep `week1-load-pilot-20261126T214615Z`: the same schedule files (copied, same digests), 4 client workers with cap 4, helper 1 worker, CUDA at 25 W, 60 s per trial, 3 blocks (12 trials, all four rates in every block, reversed and rotated order). Only the rates 4, 8, 12.8 and 16 per second were planned, so nothing was cut. Latency is for successful responses, median of per-trial values.

| Offered per s | Normal completed per s | Normal success | Normal p50 / p95 / p99 (ms) | Constrained completed per s | Constrained success | Constrained p50 / p95 / p99 (ms) | Constrained failures (3 trials) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4.00 | 4.01 | 100 % | 52 / 59 / 62 | 3.54 | 88.3 % | 197 / 318 / 322 | 84 `RESOURCE_EXHAUSTED` |
| 8.00 | 8.01 | 100 % | 52 / 58 / 63 | 3.80 | 47.7 % | 408 / 616 / 742 | 693 `RESOURCE_EXHAUSTED`, 60 `OVERFLOW` |
| 12.82 | 12.83 | 100 % | 48 / 57 / 61 | 3.90 | 30.6 % | 503 / 711 / 790 | 731 `RESOURCE_EXHAUSTED`, 873 `OVERFLOW` |
| 16.13 | 16.11 | 99.9 % | 44 / 55 / 59 | 3.90 | 24.3 % | 510 / 713 / 809 | 714 `RESOURCE_EXHAUSTED`, 1483 `OVERFLOW` |

There were no timeouts in any trial. `OVERFLOW` is the client in-flight cap (4) being full at the offer time.

- **Where the link, not the helper, is the bottleneck.** The mean request is 154 KB (p50 about 142 KB), so 10 Mbit/s (1.25 MB/s) carries at most about 8 requests per second of payload. Completed throughput instead saturates at 3.9 per second (about 4.8 Mbit/s of payload, roughly 48 percent of the nominal rate), already at an offered 8 per second, which the normal link completes in full. The helper trace shows only `OK` attempts (for example 212 of 212 in trial `b1-constrained-p250-w4`) and the helper's worker time is unchanged at about 47 ms p50, so requests are not reaching the helper faster than it can serve them. Request latency instead grows with the link queue: p50 rises from 52 ms to 197 ms at 4 per second and 510 ms at 16 per second. Even the lowest rate, which is half the payload arithmetic, loses 11.7 percent.
- **Gap to the arithmetic, unexplained.** Sustained goodput of 3.5 to 3.9 per second is about half the 8 per second payload capacity. Candidates not separated here: netem rate accounting of large segments with delay, TCP behaviour with 20 ms added delay and a 1000-packet netem queue, and partial transfers of requests that later failed. Treat 3.9 per second as the measured ceiling of this shaped configuration, not as a property of 10 Mbit/s links in general.
- **Failure codes.** The `RESOURCE_EXHAUSTED` terminal failures here have no matching helper attempt (the helper trace has none), unlike the normal-link refusals, which were helper admission. Their source (client or transport side, within a median 24 to 225 ms) was not isolated in this run. Say that refusals on the constrained link are not helper admission.
- **Clock.** All 12 trials qualified with a drift-based bound of 1 to 2 ms (at most 5 ms required), and the NTP-unshaped layout left the bound unaffected (normal-link bound 1 to 3 ms). Clock diagnostics ran before, during and after each trial. Smallest cross-host margin 2.58 s.
- **Driver changes** (ignored directory): `netem.sh` now adds /usr/sbin and /sbin to PATH, because `tc` was absent from the non-root ssh PATH and the inspection would have silently reported a default qdisc; `board.sh` accepts run names starting `week1-constrained-`. Comparison script `compare.py` and `compare.txt` are in the run directory.
- **Caveats.** One shaped configuration (10 Mbit/s, +20 ms), one direction shaped (Pi egress), draft settings, rates above 16 per second not run on the constrained link.
