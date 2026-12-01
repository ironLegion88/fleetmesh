# Week 3 board-stage runbook (policy comparison, calibration only)

The exact steps for the one scripted, resumable board run of the Week 3 policy comparison. Calibration only: nothing here is a held-out result and nothing is frozen (OD4 is open; it was approved later on 29 Nov, and this calibration evidence is unchanged). The driver is `src/policy_boards.py` (see `docs/policy-evaluation.md`); the filled plan, policy config, runtime profile and digests are in the private run directory `runs/week3-board-plan-20261129T023637Z/`, which holds a copy of this runbook. Board addresses, users, keys and the board password never go in this file, the plan or the run directory records.

## What is being run

| Stage | Arms | Foreground regime | Estimate |
| --- | --- | --- | --- |
| B-0 | Preflight, then Week 2 board scenario `B01` (F0a to F0c) as a regression check | n/a | 15 min |
| B-2 | Guard check: `b2-b4` (B4, derived values) with its control, `b2-b0` with its control, `b2-stale` (B4 with publishing paused 10 s to 20 s into the arm) | 100 ms period, 40 ms jitter, seed 7101, 100 ms deadline, cap 2 | 5 arms, 14 min |
| B-2S | **B4 sensitivity (ONNX-only foreground estimate 30 ms; the primary B4 arm uses 54 ms)**: `b2s-b4-onnx` with its control | same as B-2 | 2 arms, 5.6 min |
| B-3 | B3 sweep: allowance 0, 100, 200, 400 ms per 1000 ms window plus the no-allowance reference `b3-REF`, each with its control, one repeat | 50 ms steady | 10 arms, 28 min |
| B-1 | Smoke: B1, B2, B3 (base allowance 200 ms), B5, `seq-nano`, `par-nano`, foreground running, no controls | same as B-2 | 6 arms, 16.8 min |
| B-4 | Optional, only if budget remains: reversed repeat of B-2 and B-3 (arms named `-rep2`) | as the stage repeated | 15 arms, 42 min |

Arm estimate 2.8 min (60 s start lead, 30 s window, drain, 10 s after-phase clock collection, as in the Week 1 paired arms). Requester: 8 offers per second as bursts of two 10 ms apart every 250 ms. Deadline and freshness 250 ms (runtime profile). Every arm's foreground releases cover the whole 30 s window (about 300 jobs at 100 ms, 600 at 50 ms).

**Estimated board time.** Stages B-0, B-2, B-2S, B-3 and B-1 are 79.4 min of arms. The driver gates each arm on estimate plus 5 min, so the smallest budget that can start the last arm is about 85 min; one repeat of a failed or rejected arm adds 2.8 min each. Pass `--budget-min 100` for those stages (allows two repeats), and `--budget-min 135` to include B-4 (121.4 min of arms plus margin). The run stops cleanly between arms as `paused-budget` (exit 4) and resumes later.

## Pre-steps (done by the owner, not by the Implementer or the driver)

1. **Boards on and linked.** The boards are powered on. The saved NetworkManager profile `fleetmesh-direct` does not autoconnect: activate it on both boards (`sudo nmcli connection up fleetmesh-direct`), then check the peer route, 1000 Mb/s link and no default route or DNS on the test interface (`docs/testbed-setup.md`). The ssh aliases in the owner's `~/.ssh/config` and the Windows OpenSSH first on PATH are as for the Week 2 session.
2. **Revision on both boards.** Deploy the exact revision of the branch head being run (`git rev-parse feat/1-board-policy-comparison` at deploy time, after the final push) to both boards with the Week 2 archive procedure (`runs/week2-board-ef30efa-20261127T023824Z/deploy/` shows the logs), including the `REVISION` stamp, the approved pins and the CUDA venv for the helper and foreground. The deployment `revision` and `archive_sha256` carry that revision.
3. **Config files, byte-exact on both boards.** Copy `week3-runtime-profile.json` (the approved Week 2 test profile with deadline and freshness 250 ms) to the runtime-config path and `week3-policy.json` to the policy-config path on the Pi and the Jetson. Compare with `digests.txt` in the run directory. The deployment `config` is the local path of `week3-runtime-profile.json`; the driver checks the staged copy byte for byte and the Pi and Jetson digests against each other.
4. **Other board files.** The Nano model on the Pi (its sha256 in `nano_sha256`), the repository's `src/clock_qualification.py` on both boards (`clock_script`), the Jetson helper-port firewall rule with its readback (`firewall_readback`), Jetson power mode 25 W, chrony with the Jetson as the Pi's sole local reference `7F7F0101`, NTP unshaped.
5. **Private deployment file** under `runs/` (never committed), the Week 2 deployment keys (`kind: boards`, `revision`, `port`, `bind`, `pi_ip`, `target_ip`, `connect_allowance_ms` 10, `config`, `scale` 1, `pins`, `power_mode`, `power_query`, `firewall_readback`, `manifest_sha256`, `dataset` with observations 1 to 3 including `sha256`, `pi` and `jetson` blocks with `target`, `repo`, `python`, `root`, `workdir`, `key`, `archive_sha256`) plus the Week 3 keys: `foreground_providers` (CUDA first), `nano_sha256`, `throttled_query`, and per board `config_path`, `policy_path`, `clock_script` and, for the Pi, `nano_path`. The dataset is the Week 2 three-image set, which is Week 1 profiling images (calibration only by the OD2 rule); the held-out images are never on the boards.
6. **Check before starting.** `python -m fleetmesh.policy_runs --runs-dir runs boards --deployment <deployment> --plan <plan> --budget-min 100 --dry-run` lists the 39 arms (B-4 included) and the idle-admission notes and starts nothing.

## Start command

From the repository root with the board-prep venv (`runs/venv-board-prep/venv`):

```sh
python -m fleetmesh.policy_runs --runs-dir runs boards \
  --deployment runs/<private-deployment>.json \
  --plan runs/week3-board-plan-20261129T023637Z/week3-board-plan.json \
  --budget-min 100 --stages B-0,B-2,B-2S,B-3,B-1
```

Resume after a pause or interruption (same plan and deployment files; the driver refuses if either changed):

```sh
python -m fleetmesh.policy_runs --runs-dir runs boards --resume runs/week3-board-<rev>-<UTC> --budget-min 60 --stages B-0,B-2,B-2S,B-3,B-1
```

Add `B-4` to `--stages` (and raise the budget) only if time remains. The run ID is `week3-board-<rev>-<UTC>`; its directory holds `state.json`, `preflight.json` (facts, problems, idle-admission notes), `arms/<arm>/` raw data, `pairs.json`, `sweep.{json,csv,txt}`, `summary.json` and `README.md`.

## What to expect and how to read it

- Exit 3 means a preflight failure (nothing ran), exit 4 means `paused-budget`, exit 1 means an arm failed after its one repeat. A failed or rejected arm (clock rule, checker, drain) keeps its raw data and repeats once as `<arm>-a1`; rejected arms are excluded from pairs (OD3).
- **B4 admission is expected to be low** in `b2-b4`: the derived idle-admission check is 57 + 5 + 54 = 116 ms against the 100 ms deadline, predicted admission about 38 percent in the B-2 regime (replay in `derivation.md`). That is reported as B4's conservative behaviour, not a failure and not tuned. `b2s-b4-onnx` (idle check 92 ms, predicted about 87 percent) is the labelled sensitivity arm and must always be reported next to it, never in place of it.
- The B-3 sweep reports the tradeoff curve with no miss budget and selects nothing. Misses may stay at zero, so tail deltas and minimum slack carry the comparison.
- Board arms report timely valid rates only: the board dataset's observation IDs 1 to 3 have no COCO annotations to score, so timely useful needs the calibration split and C4 (`docs/policy-evaluation.md`), not these runs.

## After the run

Remove the temporary firewall rule and any `Host` aliases the Week 2 way, check no helper, foreground or listener remains, power mode 25 W and boot IDs unchanged (`runs/week2-board-ef30efa-20261127T023824Z/cleanup*-*.txt` show the form). Keep the run directory as evidence; it is ignored by Git.
