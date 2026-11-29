# Week 3 board policy comparison: measured results (calibration only)

**Label: MEASURED on the boards (Raspberry Pi 5 requester, Jetson Orin Nano helper), calibration only, not held-out, nothing frozen (OD4 is open; it was approved later on 29 Nov, and this calibration evidence is unchanged).** One repeat per arm, except the B-4 reversed repeats of B-2 and B-3. No significance claims. Every value in the plan is provisional. Raw data, plan and deployment records are private (ignored by Git) under `runs/`.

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
| `b1-par-nano`, `-a1`, `-a2` and `-a3` | All four failed the checker on `unobserved_send` (33, 30, 20 and 41, expected 0). `-a2` and `-a3` are extra attempts run at the owner's direction (the plan allows one repeat); `-a3` is the 4th attempt. **par-nano has no accepted arm and stays excluded from every comparison.** Details below. |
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

Diagnosis (`docs/week3-findings-diagnosis.md`, section 4.1): every request these smoke arms lost was released while the newly started helper ran its first inference (745 to 781 ms), at the start of the arm. The calibration repeats and exclusions are classified in section 3 of that document.

## par-nano (B-1), status stated honestly

**MEASURED, calibration only, four attempts of one arm, no significance claims. No accepted arm; no par-nano result is claimed.** Attempts: `b1-par-nano` (33 unobserved sends), `b1-par-nano-a1` (30), `b1-par-nano-a2` (20) and `b1-par-nano-a3` (41), all with expectation 0 from the board scenario file. The owner's instruction (29 Nov): try par-nano once more and diagnose exactly why it failed, with no post hoc fix. `-a2` ran with identical settings, plan, deployment and revision (`885595b`) through the same driver and the unchanged policy checker. The only driver change is the opt-in `--extra-attempt ARM` flag (`e37071f`, tested), which lets a named arm run one more attempt as `-a2`; it touches no checker, policy, expectation or evaluation rule. Boot IDs (Pi `5e1bb991`, Jetson `b480a882`) were unchanged, the direct link `fleetmesh-direct` was active, the wall offset was under 1 s (preflight measured 0.36 s), the Jetson stayed at 25 W. The Jetson UDP 123 allow-from-the-Pi/drop rules were not re-added (the Pi followed the Jetson over the direct link without them; the preflight passed).

**4th attempt, `b1-par-nano-a3` (owner instruction, 29 Nov: "try running the failed par-nano arm once more to see if the same behavior is observed again").** Same run `week3-board-885595b-20261129T041620Z`, same plan, deployment, revision (`885595b`), settings and unchanged checker and expectation (0), 07:32:12 to 07:34:54 UTC (arm 117 s). Result: **FAIL again, the same behaviour**: the only failed rule is `unobserved_send` 41 against 0, `policy_violations` empty. Setup differences from `-a2`: the Pi was power-cycled by the owner beforehand (new boot ID `22022d69`; Jetson `b480a882` unchanged; both unchanged through the arm), Pi Wi-Fi power-save disabled in its saved profile, a persistent Pi journal; the direct link `fleetmesh-direct` was active (0.26 ms ping), the wall offset at preflight was 0.33 s, the Jetson stayed at 25 W. The temporary ssh aliases and the helper-port rule `fm-w3-pol` were re-created (byte-exact ssh config backup first, rule readback identical to the earlier one) and removed afterwards (ssh config sha256 `e65356d5...` restored, rule gone, no helper, foreground or listener left). The only code change is the driver flag `--extra-attempt ARM` now naming the next attempt `-aN` (`588f1d9`, tested; one extra attempt per session, opt-in); it touches no checker, policy, expectation or evaluation rule.

The accounting table below has the `-a3` column. Pattern reproduction: every property of the earlier diagnosis holds again. All 41 unobserved sends are replies the helper had already sent for an attempt the requester then withdrew after the local Nano won (41 of 41; 0 unobserved sends that are not a withdrawal), only the statuses OK and CANCELLED occur, and `pi.err`, `jetson.err` and `foreground.err` are empty. Only the count differs (33, 30, 20, 41; 115 local wins here), varying with the local-win and cancel timing. The Pi journal for 07:30 to 07:37 UTC (pulled read-only over the Jetson, 631 lines, kept in the run evidence) holds no Wi-Fi, NetworkManager, wpa_supplicant or kernel network events and no errors; the driver log has no ssh error, so there was no dropout in the window (and the data path is the wired link in any case).

**Diagnosis (read-only, from the raw traces and the source).**

1. **What fails.** In `src/trace_check.py`, `check_join` counts a helper `waiter_end` with `outcome=sent_ok` whose Pi attempt has no `rpc_end` with status `OK` as `unobserved_send` (not a violation by itself). `check_expectations` then compares that count with `expect["unobserved_send"]`, default 0, and appends the failing expectation. That is the only failed rule in every attempt (`policy_violations` is empty, the join rules all hold).
2. **Pre-declared, not for par.** The plan (3.5) says that on a local win the requester cancels the in-flight RPC (`status=CANCELLED`, `requester_cancelled=true`) and that "the helper sees `CALL_CANCELLED`, and its running work stays charged through physical completion". It also says the run "drain waits until the lane is idle, so losing work is traced". X9 asks for "the outcomes that occur" on the boards. The plan never declares an `unobserved_send` expectation for par arms. The board driver (`build_arm`) writes only `foreground_jobs` and `offers` for every arm, so the checker default of 0 (the Week 2 rule, written for a sequential requester that never withdraws an attempt) applied unchanged. The workstation catalog set `unobserved_send_max` 4 only for VP3 (refusing helper); VP1 (slow helper, so the cancel always precedes the reply) has none. Plan 7.3 and the runbook say a failed or rejected arm is excluded and repeated at most once.
3. **Per-attempt accounting** (240 offers each, one remote attempt per offer):

| | `b1-par-nano` | `-a1` | `-a2` | `-a3` |
| --- | --- | --- | --- | --- |
| Local Nano wins / remote wins | 113 / 127 | 121 / 119 | 95 / 145 | 115 / 125 |
| Remote attempts sent (Pi `rpc_start`) | 240 | 240 | 240 | 240 |
| Withdrawn (Pi `rpc_end` CANCELLED, `requester_cancelled`) | 87 | 92 | 75 | 92 |
| of which helper had not yet sent (helper `waiter_end` cancelled) | 54 | 62 | 55 | 51 |
| of which helper had already sent its reply (helper `sent_ok`) | 33 | 30 | 20 | 41 |
| Helper dispatches / helper `work_end` succeeded | 235 / 234 | 235 / 234 | 235 / 234 | 235 / 234 |
| Pi `rpc_end` OK (replies the requester observed) | 153 | 148 | 165 | 148 |
| `unobserved_send` | 33 | 30 | 20 | 41 |
| Unobserved sends that are not a withdrawal | 0 | 0 | 0 | 0 |

   The unobserved sends map one to one onto withdrawn attempts: the set of helper `sent_ok` attempts without a Pi OK equals the set of CANCELLED attempts the helper had already answered, in all three attempts (33 of 33, 30 of 30, 20 of 20, 41 of 41), and in each the request was won by the local Nano route. The Pi and Jetson traces join on every key (240 Pi starts, 240 helper `waiter_end`), every Pi OK has a matching `sent_ok`, and no unobserved send lacks a withdrawal, so there is no defect of the lost-reply kind. A further 23, 27, 15 and 20 attempts carry `requester_cancelled` but a reply that still arrived with status OK; those are observed and do not count.
4. **What the helper did with cancelled work.** It completed it anyway, as the plan says. Of the withdrawn attempts, 81, 86, 69 and 86 (`-a3`) reached a helper dispatch and finished physical work (`work_end` succeeded) whose result was then discarded: 33 + 48 (`b1-par-nano`), 30 + 56 (`-a1`) 20 + 49 (`-a2`) and 41 + 45 (`-a3`) that the helper had or had not yet answered; one more per attempt expired, and 5 per attempt had no helper dispatch at all (`-a3`: 86 succeeded, 1 expired, 5 without dispatch). That is the "losing work" the variant is designed to expose, not a fault. The helper and requester traces are consistent in every attempt.
5. **Why `seq-nano` had none.** It starts Nano only after a remote failure and never cancels a remote attempt that could still be answered, so a helper reply is always observed or the attempt ends as a failure that the Week 2 rules already cover. It had 0 unobserved sends and 4 local fallbacks.

**Not the cause: Wi-Fi.** All 240 remote attempts in each failed arm have only the statuses OK or CANCELLED (library cancel by the requester). There is no UNAVAILABLE, DEADLINE_EXCEEDED or transport status in any of the four, `pi.err` is empty, and the data path is the wired direct link (Jetson bind `192.168.50.20`, Pi `192.168.50.10`, 0.2 to 0.3 ms ping). The Pi's hotspot reassociations did not overlap these arms (see above), and `-a2` and `-a3` ran with the hotspot stable.

**Conclusion.** This is neither a policy defect nor an infrastructure fault. It is a checker expectation (default 0 inherited from the sequential Week 2 rule) that never covered a withdrawn attempt, which the parallel race produces by construction: the helper's reply can already be on the wire when the requester cancels after the local win. The count varied 33, 30, 20, 41 with the local-win share, so a rerun is expected to fail again, and it did, twice (the 4th attempt, with 41, has the highest count). Under the pre-declared exclusion rule the arm stays excluded. Whether the par-nano expectation should allow replies to withdrawn attempts is an owner decision that this document does not make; nothing was reclassified.

## What this does not show

Calibration only, one repeat (two for B-2 and B-3; par-nano has none accepted after four attempts), no confidence intervals, no held-out data, board dataset images 1 to 3 have no COCO annotations so timely useful is not measured, and nothing here freezes or selects a setting.
