# Week 3 board policy comparison: measured results (calibration only)

**Label: MEASURED on the boards (Raspberry Pi 5 requester, Jetson Orin Nano helper), calibration only, not held-out, nothing frozen (OD4 is open).** One repeat per arm, except the B-4 reversed repeats of B-2 and B-3. No significance claims. Every value in the plan is provisional. Raw data, plan and deployment records are private (ignored by Git) under `runs/`.

## Run

- Run ID `week3-board-885595b-20261129T041620Z` (revision `885595b`, both boards, same archive digest). Driver fixes made on the branch during the session: `7900104`, `aa5cc02`, `761839a`, `70dcccd` and `135515e` (`git log`); none changes a policy, a rule or an approved value.
- Stages B-0, B-2, B-2S, B-3, B-1 and B-4 ran. The first session (24 arms, `--budget-min 135`) was stopped on a checker violation, then resumed for B-4 (15 arms plus one repeat) after the failed-resume fix `135515e`.
- Earlier attempts kept as evidence and not used: `...T033823Z-crash-proxy-keyerror`, `...T033937Z-aborted-b01-driver-bug`, `...T034637Z-preflight-exit3-ssh-not-run`, `...T034733Z-INVALID-clock-gap` (Pi and Jetson wall clocks 56.9 years apart, so no cross-host arm could run; 20 arms failed, no data used), `...T041223Z-ssh-bind-flake`.
- Clocks: before this run the Jetson wall clock was set once to UTC, the Pi stepped to it, and the Pi follows the Jetson (reference `7F7F0101`). A preflight check for a Pi to Jetson wall offset under 1 s was added (`70dcccd`). Every accepted arm passed the clock rule (bound at most 5 ms).

## Arms, exclusions and repeats (OD3)

| Arm | Outcome |
| --- | --- |
| `b2-b0` | First attempt failed: the Pi ssh session timed out ("server not responding") inside the arm. Excluded, repeated as `b2-b0-a1`, which passed. The first attempt's own checker run also passes; the exclusion is for the infrastructure fault. |
| `b2-b4-rep2-control` | Rejected by the clock rule (bound 66 ms): the collector file of the arm killed during a driver stop was appended to by the resumed arm of the same name (28-minute sample gap). Excluded, repeated as `b2-b4-rep2-control-a1`, which passed. The interrupted data is kept as `arms/b2-b4-rep2-control-INTERRUPTED-driver-killed`. |
| `b1-par-nano` and `b1-par-nano-a1` | Both failed the checker. **par-nano has no accepted arm and stays excluded from every comparison.** Details below. |
| Every other arm | Accepted on the first attempt (checker pass, clock rule pass). |

**Pi dropout (owner report), evidence.** The Pi never rebooted (boot ID `5e1bb991...` unchanged, uptime continuous). Its journal shows two short Wi-Fi reassociations on the laptop hotspot: 04:15:18 UTC (11 s, before this run started at 04:16 UTC, during the earlier ssh-flake attempt) and 05:29:16 UTC (after the driver was stopped). Neither overlaps an accepted arm. The only in-run ssh timeout is in `b2-b0` (04:25 to 04:27 UTC), handled above; the driver log has no other ssh error. `b1-par-nano` (05:05:06 to 05:06:46 UTC) and its repeat (05:07:02 to 05:08:47 UTC) did not overlap a dropout or an ssh failure, so they were not treated as affected and were not rerun. The checker, rules and values were not changed.

## B4 guard check (B-2, B-2S): primary and sensitivity, always together

Idle-admission check for the primary arm: 57 + 5 + 54 = 116 ms against the 100 ms foreground deadline does not hold, so B4 is conservative by design (reported, not tuned). Sensitivity (ONNX-only 30 ms estimate): 92 ms, holds.

| Arm | Helper admissions (accept of accept + refuse) | Timely valid rate | Foreground miss rate | Tail delta p99 vs control | Min slack, treatment |
| --- | --- | --- | --- | --- | --- |
| B4 primary `b2-b4` (repeat 1) | 45 of 163 (27.6 percent) | 0.9875 | 0 pp | +0.21 ms | 42.1 ms |
| B4 primary `b2-b4-rep2` (repeat 2) | 45 of 163 (27.6 percent) | 0.9875 | 0 pp | +0.21 ms | 49.8 ms |
| **Sensitivity** `b2s-b4-onnx` (one repeat) | 114 of 215 (53.0 percent) | 0.983 | 0 pp | +12.5 ms | 34.5 ms |
| B4 stale-signal `b2-stale` / `-rep2` | 32 of 150 / 32 of 149 | 0.9875 / 0.9875 | 0 pp | n/a (own control is the primary) | 49.0 / 47.9 ms |
| B0 noise floor `b2-b0-a1` / `b2-b0-rep2` | no helper admission (all local) | 1.0 / 1.0 | 0 pp | +0.12 / -0.19 ms | 47.7 / 49.9 ms |

The measured helper admission fraction of the primary arm (27.6 percent) is below the 38 percent predicted by the derivation; the sensitivity arm (53.0 percent) is below the predicted 87 percent. Both predictions come from the replay in the plan derivation; the boards admitted less than predicted in both arms. The sensitivity arm borrows more and its tail delta and minimum slack show it (the foreground stays at 0 misses). The foreground miss delta is 0.0 pp in every pair; the visible signal is the tail and the slack.

## B3 allowance sweep (B-3), steady 50 ms foreground

No miss budget, nothing selected. Foreground miss delta is 0.0 pp at every point and repeat. Two repeats per point (repeat 1 and the B-4 reversed repeat); min to max shown.

| Point | Timely valid | p95 delta (ms) | p99 delta (ms) | Min slack, treatment (ms) |
| --- | --- | --- | --- | --- |
| allowance 0 | 0.996 to 0.996 | -0.67 to +0.16 | +0.03 to +0.12 | 51.4 to 53.2 |
| allowance 100 | 0.996 to 0.996 | +1.52 to +1.89 | +7.01 to +7.78 | 37.0 to 38.3 |
| allowance 200 | 0.992 to 0.996 | +5.46 to +5.86 | +9.45 to +9.89 | 39.1 to 39.8 |
| allowance 400 | 0.988 to 0.992 | +5.22 to +5.78 | +9.71 to +10.40 | 40.0 to 41.1 |
| no-allowance reference | 0.988 to 0.988 | +3.95 to +4.47 | +5.10 to +5.93 | 44.0 to 45.5 |

The tail delta and the minimum slack grow from allowance 0 to 100 and then stay about flat to 400, in both repeats; allowance 0 matches the noise floor of B0.

## B-1 smoke (main regime, no controls)

B1 0.975, B2 0.983, B3 (allowance 200) 0.9875, B5 0.9875, `seq-nano` 0.9875 (timely valid over 240 offers each); foreground miss 0 in each. These are smoke outcomes, not a comparison.

## par-nano (B-1), status stated honestly

Failed the checker twice (`unobserved_send` 33 and 30 where the scenario file expects 0). It is excluded; no result is claimed for it. Read-only analysis of the traces (no rule changed): every unobserved send is a helper `sent_ok` whose Pi `rpc_end` status is `CANCELLED` with `requester_cancelled` true and whose request the local Nano route won (33 of 33 and 30 of 30). In other words the unobserved sends equal remote attempts the requester withdrew after the local copy won, where the helper had already sent its reply (33 of 87 and 30 of 92 cancelled attempts). The parallel race produces this by construction; the workstation scenario for par-nano allows up to 4, the board expectation for this arm was 0. Whether the expectation should allow withdrawn-attempt replies is an owner decision; this document does not change it.

## What this does not show

Calibration only, one repeat (two for B-2 and B-3), no confidence intervals, no held-out data, board dataset images 1 to 3 have no COCO annotations so timely useful is not measured, and nothing here freezes or selects a setting.
