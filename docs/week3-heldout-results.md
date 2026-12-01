# Held-out policy comparison (E3) and policy-level fault runs (E4): measured results

**Label: MEASURED on the boards (Raspberry Pi 5 requester, Jetson Orin Nano helper), held-out images, frozen design rev 3 ([design](week3-heldout-freeze.md)).** Nothing here was tuned: every setting, order, expectation and analysis rule was fixed before the first held-out image existed, and no code, rule or value changed during the session (no post hoc change). All comparisons are block-paired within-block differences over three blocks (mean and min to max), never absolute-range overlaps; a metric is called separated only when all three within-block differences share one non-zero sign, otherwise the text is "not separated at n=3". No significance claim, ranking, interval, operating-point selection or miss budget is produced. The same-sign rule needs three within-block differences with one sign; with no real effect and ties excluded, each block difference is positive or negative with equal chance, so a comparison separates by chance with probability 1/4 (two outcomes of eight: all three positive or all three negative), which is about 10 of 40 comparisons; a separation is a lead, not a finding. (An earlier "about 4 of 40" came from a 3-against-3 range separation, p=0.1, which is not the rule used here.) The p99 and slack effects are much larger than the B0 noise, but the 1-to-2-image useful-rate separations are at chance level. Raw traces, plan, deployment and analysis are private (ignored by Git) under `runs/`.

## 1. Run

- Revision `458fa0f` on both boards (same archive digest `b8137646...`, `REVISION` stamp verified), runtime profile `cd10adb8...` and base policy `528defde...` byte-exact on both boards, Nano `c789161e...`. Boards linked by the direct wired link, Jetson 25 W, Pi following the Jetson clock (reference `7F7F0101`). The permanent ssh aliases were used throughout (USB-C route, no `-wifi` fallback); `~/.ssh/config` sha256 unchanged (`72fa21b8...`). Boot IDs unchanged before and after the whole session (Pi `22022d69`, Jetson `6a63fa14`); the driver also checked boot IDs and power mode around every arm. Clock bound at most 2 ms on every accepted E3 arm (rule 5 ms).
- Held-out dataset: 300 COCO val2017 images fetched and verified on the workstation (JPEG marker, size and pixel limits, annotated width and height), manifest sha256 `9f8c661d659964c871a5a2c6e8a3dac76967825b5b8017c4f6929f99bee51e65`, annotation sha256 `e8c7f790...`; the Pi's copy verified image by image. Plan sha256 `8d8f3cba...` (`heldout_plan check` passes against the frozen rev 3 design). Per-block requester schedule digests (recorded before B-0): block 1 `4f523f31...`, block 2 `6246fc71...`, block 3 `4a896948...`. Every accepted E3 arm's Pi `run_start` dataset and schedule digests and its `offer` observation sequence equal the block manifest (54 of 54 treatment arms verified clean by the report tool).
- Stage order as designed: B-0, H-M1, H-H1, H-M2, H-H2, E4, E4-W, H-M3, H-H3, one driver session, about 4.6 h of wall time (12:50 to 17:28 UTC). Run ID `week3-board-458fa0f-20261129T125002Z`. The driver exited 1 only because two E4 arms failed twice (section 6); every E3 pair is complete.
- Analysis: `heldout_report` (read-only, frozen scoring `18ee5ecc...`, IoU 0.5, score 0.35, every offered observation in the denominator).

## 2. Arms, repeats and exclusions (OD3)

| Stage | Result |
| --- | --- |
| B-0 | Week 2 scenario B01 passed at the held-out revision. |
| E3, 6 blocks | 108 arms planned, 108 accepted (54 pairs: 3 blocks for each of 9 arms in each condition, none excluded). Three arms were repeated once as `-a1` after a first-attempt checker failure (section 5): `main-b1-B2`, `main-b2-B5`, `main-b3-B2`; each repeat passed. |
| E4 | 22 arms planned, 20 accepted first time. `e4-una-B5` and `e4-tmo-B5` failed the checker twice (`-a1` also failed): **excluded** in this session (no third attempt was run, and the decision of 30 Nov keeps both cells excluded, section 6), correctness finding in section 6. |
| E4-W | F2, F3, F4, F13, F14, F22 each ran once and passed (regression evidence). |
| Infrastructure | None: no reboot, no clock disagreement, no link drop, no ssh failure, no power-mode change. |

No exclusion depended on a performance metric. The four calibration par-nano attempts stay excluded as recorded; the new `-wr` arms are separately labelled "par-nano under the prospective withdrawal rule (new arm)".

## 3. E3 results (held-out, MEASURED)

Foreground miss delta is 0.00 pp in every arm of every block and both conditions, so the tail (p99 delta) and the minimum slack carry the foreground cost. B0's p99 delta against its own control is the noise floor (MAIN -0.11 to +0.05 ms, HEAVY +0.13 to +0.55 ms) and also carries the control-order effect (control first in blocks 1 and 3, second in block 2): no visible order effect beyond that noise. "Helper-admitted" is the share of helper admission decisions that were accepted (accepted over accepted plus refused, 150 to 240 decisions per arm; the same definition as the calibration, 45 of 163), not the share of the 240 offers; the share of the 240 offers is given beside it in section 3.3 and below the tables in 3.5. The rest ran locally (fallback) where the policy allows it.

Reading the within-block differences: a "separated" timely-useful flag here usually means 2 images out of 240 in each block (0.83 pp). The three blocks overlap (each block offers 240 of the 300 images, 180 shared with the next block) and per-image outcomes are deterministic, so the three blocks are not independent replicates of an image-level effect; treat those flags as leads.

### 3.1 Offloading against B0

By the pre-declared rule (a gain would show as a useful-rate difference above zero; a cost as a miss or p99 difference above zero) offloading did not pay for any borrowing arm in either condition: useful rate was at or below B0 in all three blocks (B1 about -2.5 pp useful, B2 and B5 about -1.2 to -1.4 pp, B3 about -0.4 to -0.8 pp) and the p99 delta was above B0 in all three blocks for every arm that borrowed. HEAVY B4 admitted no borrowed work (0 accepted; the guard refused 121 times in each block), so it ran as B0 plus a small cost: in each block it lost one offer to FALLBACK_INFEASIBLE (useful -0.42 pp, one image, separated), p99 -0.25 ms (not separated) and minimum slack +3.7 ms (+2.6 to +5.1, separated above B0). MAIN B4 also did not pay (useful about -1.4 pp, p99 above B0 in all three blocks, +0.14 to +0.47 ms). B0 completed 240 of 240 offers and both sides run the same Tiny model, so every useful-rate difference from B0 equals the number of requests a policy lost; the 0.35 threshold sets only the level, and no useful-rate gain was possible at this operating point. The reason is this load: a 250 ms deadline gives the Pi's local detector (about 100 to 140 ms service) time to finish, so remote execution adds queueing and transfer without a rate gain, and the foreground missed no job anywhere, so there was no foreground cost to buy back. This is a limit of the tested operating point (8 offers per second, wired link, one helper), not a general statement about offloading.

Diagnosis (`docs/week3-findings-diagnosis.md`, section 4.1): 127 of the 129 requests not completed in the 54 accepted treatment arms were at the start of the arm, while each newly started helper ran its first inference (748 to 808 ms; policy-arm helpers start without a warm-up); B1's -2.50 pp is exactly offers 0 to 5 of every arm. The useful-rate deficits against B0 are therefore a start-up transient; the tail and slack results are not driven by it.

### 3.2 B3 allowance sweep: 100, 200 and 400 ms per 1000 ms window (no point selected)

Per block (timely useful pp, p99 delta ms, min slack ms, percent of helper admission decisions accepted):

| Condition | Arm | Block 1 | Block 2 | Block 3 |
| --- | --- | --- | --- | --- |
| MAIN | B3-A100 | 93.75, 6.34, 37.6, 20.5 | 93.33, 3.92, 39.4, 19.3 | 92.50, 8.75, 36.0, 18.9 |
| MAIN | B3-A200 | 93.75, 9.38, 35.9, 41.1 | 93.75, 13.25, 33.5, 42.9 | 92.50, 10.64, 35.1, 44.1 |
| MAIN | B3-A400 | 93.33, 13.48, 35.0, 76.3 | 93.33, 8.70, 37.8, 76.8 | 92.50, 13.45, 34.9, 77.4 |
| HEAVY | B3-A100 | 93.75, 2.65, 41.6, 20.5 | 93.75, 8.05, 41.4, 20.0 | 92.50, 7.88, 38.0, 20.5 |
| HEAVY | B3-A200 | 93.75, 9.95, 36.0, 40.7 | 93.75, 9.32, 40.5, 39.7 | 92.08, 10.54, 40.6, 39.8 |
| HEAVY | B3-A400 | 93.33, 12.14, 39.6, 77.8 | 93.33, 11.24, 30.3, 82.7 | 92.08, 11.85, 37.9, 77.4 |

- The allowance behaves as a rate limiter, not a quality knob: the admitted share of helper admission decisions rises with the allowance (about 20, 40 to 44 and 76 to 83 percent; as a share of the 240 offers 12.2, 32.9 and 74.2 in MAIN and 12.8, 31.7 and 75.7 in HEAVY) and borrowed service rises in proportion (about 72, 145 and 290 ms/s in MAIN; 71, 144 and 295 in HEAVY). The ceiling stays below 100 percent even at 400 ms.
- Timely useful rate is flat across the sweep (MAIN mean 93.19, 93.33, 93.06, not ordered by allowance; HEAVY 93.33, 93.19, 92.92, ordered by allowance), all within about 0.4 pp (one image), below B0's 93.75. The foreground miss delta is 0.00 pp at every point.
- The cost grows with the allowance and then saturates: mean p99 delta MAIN 6.3, 11.1 and 11.9 ms, HEAVY 6.2, 9.9 and 11.7 ms (B0 about 0); minimum slack falls from about 47 and 46 ms (B0) to about 38, 35 and 36 ms in MAIN and 40, 39 and 36 ms in HEAVY. Most of the tail cost is already paid at the 200 ms allowance; the A200 against A400 tail ordering flips in MAIN block 2, so that difference is not separated at n=3.
- Where borrowing helps or hurts: in these runs it never helped the requester (section 3.1) and it hurt the foreground tail and slack in proportion to the borrowed share, with the 100 ms allowance carrying about half the tail penalty of the others. Because the foreground never missed, "hurt" means a shrinking safety margin (slack about 47 ms down to 35 ms against a 100 ms deadline), not missed jobs.

### 3.3 B4 against B4-onnx, and the predicted admission

B4-onnx is the labelled sensitivity arm (ONNX-only foreground estimate, MAIN 30 ms, HEAVY 29 ms) and is always read beside B4. Predicted admission was recorded before any held-out data.

| Condition | Arm | Predicted (replay, an upper bound; percent of helper admission decisions) | Measured, blocks 1 to 3 (percent of helper admission decisions accepted) | Measured, mean share of the 240 offers (percent) |
| --- | --- | --- | --- | --- |
| MAIN | B4 | 38.4 | 36.3, 35.2, 35.4 | 26.3 |
| MAIN | B4-onnx | 86.8 | 53.5, 54.6, 55.3 | 47.8 |
| HEAVY | B4 | 11.2 | 0.0, 0.0, 0.0 | 0.0 |
| HEAVY | B4-onnx | 92.1 | 49.2, 49.6, 49.6 | 49.0 |

Predicted and measured use the same definition (accepted over accepted plus refused helper decisions), so that comparison is like for like; the last column converts to a share of the 240 offers (B3 A100, A200, A400: 12.2, 32.9 and 74.2 percent of offers in MAIN, 12.8, 31.7 and 75.7 in HEAVY).

B4-onnx minus B4, within block (mean and min to max): MAIN useful +0.42 pp (0.00 to +0.83, not separated), p99 +11.17 ms (+9.35 to +12.43, separated), min slack -14.4 ms (-17.7 to -10.1, separated), admission +17.1 to +19.9 pp; HEAVY useful -0.83 pp in all three blocks (separated; HEAVY B4 borrowed nothing and lost one image per block against B0), p99 +11.41 ms (+10.69 to +12.60, separated), min slack -11.6 ms (-13.0 to -9.3, separated), admission +49.2 to +49.6 pp. The primary B4 admitted slightly less than predicted in MAIN (35.7 percent of helper decisions against 38.4, which is 26.3 percent of the 240 offers; calibration measured 27.6 percent of decisions, 45 of 163) and, for HEAVY, fewer than the predicted 11.2 percent (none). The ONNX-only arm admitted far less than the replay (MAIN 54 against 87, HEAVY 49 against 92), consistent with the Week 3 calibration (53.0 percent) and with bursts: the second request of a burst pair finds the first already committed. The primary B4's guard kept the foreground tail close to the control in MAIN (p99 above B0 in all three blocks, +0.14 to +0.47 ms, mean +0.36; minimum slack +0.5 ms against B0, not separated) at the price of borrowing little; in HEAVY it borrowed nothing and lost one image per block (p99 delta +0.09 ms against its own control, -0.25 ms against B0 within block, not separated; slack +3.7 ms). The evidence for protection while borrowing therefore comes from MAIN only. The sensitivity arm borrows about half and pays the same tail cost as the simple arms.

Diagnosis (`docs/week3-findings-diagnosis.md`, sections 4.2 and 4.3): HEAVY B4 admitted nothing because every borrowed request reached the helper 2 to 16 ms after a foreground release (the 250 ms burst period is a multiple of the 50 ms steady period, from one start anchor), which the replay's uniform grid of admission instants does not represent. The B4 against B0 minimum-slack differences rest on B0's first foreground job (and HEAVY B4's in two blocks); excluding that job (post hoc), B4 is 0.1 to 4.0 ms below B0 in every block of both conditions.

### 3.4 When simple admission is not separated from foreground-informed protection (arm minus B4, within block)

Timely useful rate: MAIN B2 and B5 not separated from B4; MAIN B3-A100, A200 and A400 above B4 in all three blocks (+0.83, +0.97 and +0.69 pp mean); HEAVY B3-A100 and A200 not separated; HEAVY B3-A400, B2 and B5 below B4 in all three blocks (-0.42 to -0.83 pp; B4 was B0 plus a small cost there). Foreground miss delta: 0.00 pp everywhere, not separated. Foreground tail and slack: every simple arm (B2, B5, B3 at all three allowances) has a higher p99 delta than B4 in all three blocks (means +6.0 to +13.6 ms; per block +2.0 to +15.0 ms) and a lower minimum slack in all three blocks (means -9.6 to -15.8 ms; per block -7.5 to -18.7 ms), in both conditions. So simple admission is not separated from B4 on the miss delta (0.00 pp everywhere) and, for B2 and B5 in MAIN and B3-A100 and A200 in HEAVY, on useful rate (by 0 to 0.4 pp, at most one image of 240); on the foreground protection metrics foreground-informed admission is separated from every simple policy in this design. The tables below carry every number.

### 3.5 Full tables (MEASURED, held-out, 3 blocks)

#### MAIN: per-arm values over blocks (mean and min to max, n=3)

| Arm | Timely useful (pp) | p99 delta (ms) | Min slack, treatment (ms) | Foreground miss delta (pp) | Fallback rate (%) | Helper-admitted (% of helper admission decisions) | Borrowed service (ms/s) | Losing work (count, 3 blocks) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | 93.75 (92.92 to 94.17) | -0.01 (-0.11 to 0.05) | 47.4 (45.9 to 49.0) | 0.00 (0.00 to 0.00) | 0.0 (0.0 to 0.0) | n/a (local) | 0 (0 to 0) | 0 |
| B1 | 91.25 (90.42 to 91.67) | 13.83 (13.14 to 14.53) | 33.9 (33.2 to 34.4) | 0.00 (0.00 to 0.00) | 0.0 (0.0 to 0.0) | 100.0 (100.0 to 100.0) | 371 (367 to 373) | 3 |
| B2 | 92.36 (91.25 to 92.92) | 13.94 (13.35 to 14.72) | 32.2 (31.0 to 33.3) | 0.00 (0.00 to 0.00) | 2.4 (1.7 to 2.9) | 100.0 (100.0 to 100.0) | 371 (369 to 372) | 11 |
| B3-A100 | 93.19 (92.50 to 93.75) | 6.34 (3.92 to 8.75) | 37.7 (36.0 to 39.4) | 0.00 (0.00 to 0.00) | 50.0 (50.0 to 50.0) | 19.6 (18.9 to 20.5) | 72 (71 to 74) | 3 |
| B3-A200 | 93.33 (92.50 to 93.75) | 11.09 (9.38 to 13.25) | 34.8 (33.5 to 35.9) | 0.00 (0.00 to 0.00) | 44.6 (42.5 to 47.1) | 42.7 (41.1 to 44.1) | 145 (143 to 147) | 3 |
| B3-A400 | 93.06 (92.50 to 93.33) | 11.88 (8.70 to 13.48) | 35.9 (34.9 to 37.8) | 0.00 (0.00 to 0.00) | 23.8 (23.3 to 24.2) | 76.8 (76.3 to 77.4) | 289 (287 to 290) | 11 |
| B4 | 92.36 (91.67 to 92.92) | 0.35 (0.17 to 0.51) | 48.0 (46.1 to 49.9) | 0.00 (0.00 to 0.00) | 47.8 (47.5 to 47.9) | 35.7 (35.2 to 36.3) | 116 (111 to 122) | 3 |
| B4-onnx | 92.78 (92.08 to 93.33) | 11.52 (9.71 to 12.61) | 33.5 (32.1 to 36.0) | 0.00 (0.00 to 0.00) | 41.5 (40.0 to 43.8) | 54.4 (53.5 to 55.3) | 200 (193 to 206) | 9 |
| B5 | 92.36 (91.67 to 92.92) | 13.45 (12.34 to 15.13) | 33.6 (33.1 to 33.9) | 0.00 (0.00 to 0.00) | 2.4 (1.7 to 3.3) | 100.0 (100.0 to 100.0) | 369 (369 to 370) | 14 |

#### HEAVY: per-arm values over blocks (mean and min to max, n=3)

| Arm | Timely useful (pp) | p99 delta (ms) | Min slack, treatment (ms) | Foreground miss delta (pp) | Fallback rate (%) | Helper-admitted (% of helper admission decisions) | Borrowed service (ms/s) | Losing work (count, 3 blocks) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | 93.75 (92.92 to 94.17) | 0.35 (0.13 to 0.55) | 46.2 (45.5 to 47.0) | 0.00 (0.00 to 0.00) | 0.0 (0.0 to 0.0) | n/a (local) | 0 (0 to 0) | 0 |
| B1 | 91.25 (90.42 to 91.67) | 7.29 (5.98 to 8.10) | 43.2 (43.1 to 43.3) | 0.00 (0.00 to 0.00) | 0.0 (0.0 to 0.0) | 100.0 (100.0 to 100.0) | 369 (368 to 369) | 3 |
| B2 | 92.50 (91.67 to 92.92) | 8.33 (6.80 to 9.97) | 40.4 (38.7 to 42.0) | 0.00 (0.00 to 0.00) | 1.4 (1.2 to 1.7) | 100.0 (100.0 to 100.0) | 370 (369 to 371) | 4 |
| B3-A100 | 93.33 (92.50 to 93.75) | 6.19 (2.65 to 8.05) | 40.3 (38.0 to 41.6) | 0.00 (0.00 to 0.00) | 50.0 (50.0 to 50.0) | 20.4 (20.0 to 20.5) | 71 (70 to 73) | 3 |
| B3-A200 | 93.19 (92.08 to 93.75) | 9.94 (9.32 to 10.54) | 39.0 (36.0 to 40.6) | 0.00 (0.00 to 0.00) | 47.8 (47.1 to 48.3) | 40.1 (39.7 to 40.7) | 144 (143 to 146) | 4 |
| B3-A400 | 92.92 (92.08 to 93.33) | 11.74 (11.24 to 12.14) | 35.9 (30.3 to 39.6) | 0.00 (0.00 to 0.00) | 20.4 (16.7 to 22.5) | 79.3 (77.4 to 82.7) | 295 (293 to 297) | 4 |
| B4 | 93.33 (92.50 to 93.75) | 0.09 (-0.23 to 0.65) | 49.9 (49.0 to 51.2) | 0.00 (0.00 to 0.00) | 50.0 (50.0 to 50.0) | 0.0 (0.0 to 0.0) | 0 (0 to 0) | 0 |
| B4-onnx | 92.50 (91.67 to 92.92) | 11.50 (10.81 to 12.37) | 38.3 (36.5 to 39.7) | 0.00 (0.00 to 0.00) | 50.0 (50.0 to 50.0) | 49.4 (49.2 to 49.6) | 219 (218 to 220) | 3 |
| B5 | 92.50 (91.67 to 92.92) | 8.13 (7.21 to 9.42) | 39.9 (35.6 to 43.0) | 0.00 (0.00 to 0.00) | 1.4 (1.2 to 1.7) | 100.0 (100.0 to 100.0) | 369 (369 to 370) | 4 |

Shares of the 240 offers (mean over blocks) for the arms that admit selectively: MAIN B4 26.3, B4-onnx 47.8, B3-A100 12.2, B3-A200 32.9, B3-A400 74.2; HEAVY B4 0.0, B4-onnx 49.0, B3-A100 12.8, B3-A200 31.7, B3-A400 75.7. B1, B2 and B5 offer every request to the helper (100 percent of decisions accepted).

#### Within-block differences, arm minus B4 (mean and min to max over the 3 blocks; verdict)

| Condition | Arm | Timely useful (pp) | Miss delta (pp) | p99 delta (ms) | Min slack (ms) |
| --- | --- | --- | --- | --- | --- |
| HEAVY | B2 | -0.83 (-0.83 to -0.83); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +8.23 (+6.94 to +9.33); separated: above in all 3 | -9.6 (-12.6 to -7.5); separated: below in all 3 |
| HEAVY | B3-A100 | +0.00 (+0.00 to +0.00); not separated at n=3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +6.10 (+2.00 to +8.19); separated: above in all 3 | -9.6 (-13.2 to -7.6); separated: below in all 3 |
| HEAVY | B3-A200 | -0.14 (-0.42 to +0.00); not separated at n=3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +9.85 (+9.30 to +10.78); separated: above in all 3 | -10.9 (-13.6 to -8.6); separated: below in all 3 |
| HEAVY | B3-A400 | -0.42 (-0.42 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.65 (+11.38 to +12.08); separated: above in all 3 | -14.0 (-18.7 to -10.0); separated: below in all 3 |
| HEAVY | B5 | -0.83 (-0.83 to -0.83); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +8.04 (+6.56 to +9.65); separated: above in all 3 | -10.0 (-13.4 to -8.3); separated: below in all 3 |
| MAIN | B2 | +0.00 (-0.42 to +0.42); not separated at n=3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +13.59 (+12.98 to +14.21); separated: above in all 3 | -15.8 (-16.5 to -15.1); separated: below in all 3 |
| MAIN | B3-A100 | +0.83 (+0.83 to +0.83); separated: above in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +5.99 (+3.75 to +8.38); separated: above in all 3 | -10.3 (-11.9 to -8.5); separated: below in all 3 |
| MAIN | B3-A200 | +0.97 (+0.83 to +1.25); separated: above in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +10.74 (+8.87 to +13.08); separated: above in all 3 | -13.1 (-16.3 to -10.2); separated: below in all 3 |
| MAIN | B3-A400 | +0.69 (+0.42 to +0.83); separated: above in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.53 (+8.53 to +13.08); separated: above in all 3 | -12.1 (-13.0 to -11.1); separated: below in all 3 |
| MAIN | B5 | +0.00 (+0.00 to +0.00); not separated at n=3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +13.10 (+11.84 to +14.96); separated: above in all 3 | -14.3 (-16.8 to -12.2); separated: below in all 3 |

#### Within-block differences, arm minus B0 (mean and min to max over the 3 blocks; verdict)

| Condition | Arm | Timely useful (pp) | Miss delta (pp) | p99 delta (ms) | Min slack (ms) |
| --- | --- | --- | --- | --- | --- |
| HEAVY | B1 | -2.50 (-2.50 to -2.50); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +6.94 (+5.62 to +7.97); separated: above in all 3 | -3.0 (-3.7 to -2.3); separated: below in all 3 |
| HEAVY | B2 | -1.25 (-1.25 to -1.25); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +7.98 (+6.44 to +9.84); separated: above in all 3 | -5.8 (-7.5 to -4.9); separated: below in all 3 |
| HEAVY | B3-A100 | -0.42 (-0.42 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +5.84 (+2.51 to +7.69); separated: above in all 3 | -5.9 (-8.1 to -4.1); separated: below in all 3 |
| HEAVY | B3-A200 | -0.56 (-0.83 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +9.59 (+8.96 to +10.00); separated: above in all 3 | -7.2 (-11.0 to -5.0); separated: below in all 3 |
| HEAVY | B3-A400 | -0.83 (-0.83 to -0.83); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.40 (+10.88 to +12.01); separated: above in all 3 | -10.3 (-15.2 to -7.4); separated: below in all 3 |
| HEAVY | B4 | -0.42 (-0.42 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | -0.25 (-0.78 to +0.52); not separated at n=3 | +3.7 (+2.6 to +5.1); separated: above in all 3 |
| HEAVY | B4-onnx | -1.25 (-1.25 to -1.25); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.16 (+10.45 to +11.82); separated: above in all 3 | -7.9 (-10.4 to -5.8); separated: below in all 3 |
| HEAVY | B5 | -1.25 (-1.25 to -1.25); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +7.79 (+7.08 to +8.87); separated: above in all 3 | -6.3 (-9.9 to -3.2); separated: below in all 3 |
| MAIN | B1 | -2.50 (-2.50 to -2.50); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +13.84 (+13.09 to +14.64); separated: above in all 3 | -13.6 (-14.6 to -11.9); separated: below in all 3 |
| MAIN | B2 | -1.39 (-1.67 to -1.25); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +13.95 (+13.45 to +14.67); separated: above in all 3 | -15.3 (-16.4 to -13.7); separated: below in all 3 |
| MAIN | B3-A100 | -0.56 (-0.83 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +6.35 (+3.89 to +8.85); separated: above in all 3 | -9.7 (-9.8 to -9.6); separated: below in all 3 |
| MAIN | B3-A200 | -0.42 (-0.42 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.10 (+9.34 to +13.22); separated: above in all 3 | -12.6 (-15.5 to -10.8); separated: below in all 3 |
| MAIN | B3-A400 | -0.69 (-0.83 to -0.42); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.89 (+8.67 to +13.55); separated: above in all 3 | -11.5 (-12.4 to -10.9); separated: below in all 3 |
| MAIN | B4 | -1.39 (-1.67 to -1.25); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +0.36 (+0.14 to +0.47); separated: above in all 3 | +0.5 (-1.3 to +2.1); not separated at n=3 |
| MAIN | B4-onnx | -0.97 (-1.25 to -0.83); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +11.53 (+9.82 to +12.58); separated: above in all 3 | -13.9 (-16.9 to -11.4); separated: below in all 3 |
| MAIN | B5 | -1.39 (-1.67 to -1.25); separated: below in all 3 | +0.00 (+0.00 to +0.00); not separated at n=3 | +13.46 (+12.30 to +15.10); separated: above in all 3 | -13.8 (-16.0 to -12.0); separated: below in all 3 |


## 4. E4: policy-level fault runs (held-out block 1 images, MAIN foreground, one arm per cell, no controls)

Separate from E3, one attempt per arm (two for the excluded pair), no significance claims. Faults came only from the existing tools: helper `max_pending` 0 (OVL), Pi fault proxy `refuse` (UNA), `reset_after` 0 ms (DIS) and `blackhole` (TMO), helper `after_inference_delay` 250 ms (EXP). Every accepted arm produced its pre-declared "fault produced" requirement (helper `WORKER_CAPACITY` refusals in OVL, Pi `UNAVAILABLE` in UNA and DIS, helper work admitted in DIS, no helper admission in TMO and UNA, the helper fault event in EXP). The foreground missed no job in any E4 arm (0 of 303, minimum slack 31.9 to 47.2 ms).

### 4.1 Per-arm rows

| Arm | Terminal reasons (of 240) | Per-attempt statuses | Useful / valid (%) | Fallback (%) | Winner routes | Helper refusals | Cancel / retry | Pi inferences incl. winners (tool field `pi_losing_work_count`) / Jetson losing work (count) | Unobserved sends (rule) | Fg miss / min slack (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| e4-nom-seq-nano | FALLBACK_INFEASIBLE 2, LATE_DEADLINE 1, SUCCESS 237 | DEADLINE_EXCEEDED/application/None 2, DEADLINE_EXCEEDED/library/None 4, OK/ok/EXECUTED 234 | 92.9 / 98.8 | 1.7 | local/nano 3, remote/tiny 234 | 0 | 0 / 0 | 4 / 1 | 0 | 0 of 303 / 35.6 |
| e4-nom-par-nano-wr | SUCCESS 240 | CANCELLED/library/None 109, OK/ok/EXECUTED 131 | 94.2 / 100.0 | 0.0 | local/nano 138, remote/tiny 102 | 0 | 109 / 0 | 240 / 133 | 38 (par: explained 38, unexplained 0, withdrawn 109) | 0 of 303 / 32.4 |
| e4-ovl-par-nano-wr | SUCCESS 240 | CANCELLED/library/None 56, OK/ok/EXECUTED 61, RESOURCE_EXHAUSTED/application/None 123 | 92.9 / 100.0 | 0.0 | local/nano 199, remote/tiny 41 | WORKER_CAPACITY 123 | 56 / 0 | 240 / 76 | 17 (par: explained 17, unexplained 0, withdrawn 56) | 0 of 303 / 37.8 |
| e4-ovl-seq-nano | SUCCESS 240 | DEADLINE_EXCEEDED/library/None 1, OK/ok/EXECUTED 116, RESOURCE_EXHAUSTED/application/None 123 | 92.5 / 100.0 | 51.7 | local/nano 124, remote/tiny 116 | WORKER_CAPACITY 123 | 0 / 0 | 124 / 1 | 0 | 0 of 303 / 36.3 |
| e4-una-seq-nano | FALLBACK_INFEASIBLE 120, LATE_DEADLINE 1, SUCCESS 119 | DEADLINE_EXCEEDED/library/None 240, UNAVAILABLE/library/None 240 | 47.1 / 49.6 | 50.0 | local/nano 119 | 0 | 0 / 240 | 120 / 0 | 0 | 0 of 303 / 45.0 |
| e4-una-par-nano-wr | SUCCESS 240 | CANCELLED/library/None 240, UNAVAILABLE/library/None 240 | 93.3 / 100.0 | 0.0 | local/nano 240 | 0 | 240 / 240 | 240 / 0 | 0 (par: explained 0, unexplained 0, withdrawn 240) | 0 of 303 / 47.2 |
| e4-dis-par-nano-wr | SUCCESS 240 | UNAVAILABLE/library/None 480 | 93.3 / 100.0 | 0.0 | local/nano 240 | 0 | 0 / 240 | 240 / 234 | 0 (par: explained 0, unexplained 0, withdrawn 0) | 0 of 303 / 36.4 |
| e4-dis-seq-nano | SUCCESS 240 | UNAVAILABLE/library/None 480 | 93.3 / 100.0 | 100.0 | local/nano 240 | 0 | 0 / 240 | 240 / 235 | 0 (reset: tied 0 of 352 resets, unexplained 0) | 0 of 303 / 32.8 |
| e4-tmo-seq-nano | FALLBACK_INFEASIBLE 120, LATE_DEADLINE 1, SUCCESS 119 | DEADLINE_EXCEEDED/library/None 240, UNAVAILABLE/library/None 240 | 47.1 / 49.6 | 50.0 | local/nano 119 | 0 | 0 / 240 | 120 / 0 | 0 | 0 of 303 / 44.9 |
| e4-tmo-par-nano-wr | SUCCESS 240 | CANCELLED/library/None 240, UNAVAILABLE/library/None 240 | 93.3 / 100.0 | 0.0 | local/nano 240 | 0 | 240 / 240 | 240 / 0 | 0 (par: explained 0, unexplained 0, withdrawn 240) | 0 of 303 / 45.2 |
| e4-exp-par-nano-wr | SUCCESS 240 | CANCELLED/library/None 240 | 93.3 / 100.0 | 0.0 | local/nano 240 | 0 | 240 / 0 | 240 / 99 | 0 (par: explained 0, unexplained 0, withdrawn 240) | 0 of 303 / 42.0 |
| e4-exp-seq-nano | FALLBACK_INFEASIBLE 119, LATE_DEADLINE 1, SUCCESS 120 | DEADLINE_EXCEEDED/application/None 112, DEADLINE_EXCEEDED/library/None 128 | 47.5 / 50.0 | 50.4 | local/nano 120 | 0 | 0 / 0 | 121 / 95 | 0 | 0 of 303 / 36.9 |
| e4-ovl-B1 | REMOTE_FAILED 124, SUCCESS 116 | DEADLINE_EXCEEDED/library/None 1, OK/ok/EXECUTED 116, RESOURCE_EXHAUSTED/application/None 123 | 45.0 / 48.3 | 0.0 | remote/tiny 116 | WORKER_CAPACITY 123 | 0 / 0 | 0 / 1 | 0 | 0 of 303 / 35.1 |
| e4-una-B1 | REMOTE_FAILED 240 | DEADLINE_EXCEEDED/library/None 240, UNAVAILABLE/library/None 240 | 0.0 / 0.0 | 0.0 | none | 0 | 0 / 240 | 0 / 0 | 0 | 0 of 303 / 45.3 |
| e4-dis-B1 | REMOTE_FAILED 240 | UNAVAILABLE/library/None 480 | 0.0 / 0.0 | 0.0 | none | 0 | 0 / 240 | 0 / 235 | 0 (reset: tied 0 of 348 resets, unexplained 0) | 0 of 303 / 31.9 |
| e4-tmo-B1 | REMOTE_FAILED 240 | DEADLINE_EXCEEDED/library/None 240, UNAVAILABLE/library/None 240 | 0.0 / 0.0 | 0.0 | none | 0 | 0 / 240 | 0 / 0 | 0 | 0 of 303 / 43.8 |
| e4-exp-B1 | REMOTE_FAILED 240 | DEADLINE_EXCEEDED/application/None 36, DEADLINE_EXCEEDED/library/None 204 | 0.0 / 0.0 | 0.0 | none | 0 | 0 / 0 | 0 / 99 | 0 | 0 of 303 / 34.4 |
| e4-ovl-B5 | FALLBACK_INFEASIBLE 1, SUCCESS 239 | DEADLINE_EXCEEDED/application/None 1, OK/ok/EXECUTED 116, RESOURCE_EXHAUSTED/application/None 120 | 93.8 / 99.6 | 50.0 | local/tiny 123, remote/tiny 116 | WORKER_CAPACITY 120 | 0 / 0 | 123 / 1 | 0 | 0 of 303 / 35.9 |
| e4-dis-B5 | FALLBACK_INFEASIBLE 12, SUCCESS 228 | UNAVAILABLE/library/None 144 | 89.6 / 95.0 | 50.0 | local/tiny 228 | 0 | 0 / 12 | 228 / 129 | 0 (reset: tied 0 of 139 resets, unexplained 0) | 0 of 303 / 34.4 |
| e4-exp-B5 | FALLBACK_INFEASIBLE 120, LATE_DEADLINE 1, SUCCESS 119 | DEADLINE_EXCEEDED/application/None 136, DEADLINE_EXCEEDED/library/None 104 | 46.2 / 49.6 | 50.0 | local/tiny 119 | 0 | 0 / 0 | 120 / 87 | 0 | 0 of 303 / 36.2 |

Pi column: the tool field counts every Pi inference including the winners, so it is not the Pi's losing work. Real Pi losing work (Pi inferences that lost to the other side) is 102 for e4-nom-par-nano-wr (240 inferences, 138 local winners) and 0 for the UNA, TMO, EXP and DIS par-nano arms (every winner local); by the same arithmetic OVL par-nano is 41 (240 minus 199 local winners). Winner `local/nano` is the Nano fallback on the Pi; E4 Nano winners are scored with the 0.35 threshold calibrated for Tiny (stated limitation). B1 and B5 have no no-fault E4 arm of their own. Useful and valid rates are over all 240 offers.

### 4.2 The par-nano withdrawal rule and the new `-wr` arms

- Every par-nano arm (`e4-<case>-par-nano-wr`) passed on its first attempt under the prospective rule `withdrawn_after_local_win`. The calibration finding reproduced: in the no-fault arm 38 helper replies went to attempts the requester had already withdrawn after the local Nano won (109 attempts were withdrawn in all), and every one is explained by a withdrawal (unexplained 0); OVL 17 sends, all explained (56 withdrawn). In UNA, TMO and EXP there were no unobserved sends. The sequential arms stayed at 0 unobserved sends everywhere (the default expectation).
- TMO and EXP par-nano arms satisfy the withdrawal outcome rule `local_win_withdrawn`: all 240 remote attempts ended `CANCELLED` after a committed local win, none was won remotely. The calibration par-nano attempts (four, excluded) are untouched.
- The cost of parallel execution is visible as discarded work: in the no-fault arm 109 of 240 remote attempts were cancelled after the local result won, and the Pi ran the Nano for all 240 offers and 102 of those Pi inferences lost to the remote result; the helper's work for the withdrawn requests is wasted (losing work on the Jetson 133 requests in NOM against 1 in the sequential arm).
- **Disconnect rule not exercised.** The four DIS arms carry the `tied_to_proxy_reset` rule, but no unobserved send occurred (0 in every DIS arm; all four DIS arms report proxy reset events: 299 par-nano, 352 sequential, 348 B1, 139 B5): the reset always preceded the reply, as the measured minimum helper time predicted. The rule was therefore not needed on the boards; the stand-in race did not appear, and the known limitation (a helper bug logging `sent_ok` after a reset would look like the race) is unchanged.
- Observed status mix, reported as seen: the blackhole (TMO) and refusal (UNA) arms give `UNAVAILABLE` on the first attempt and `DEADLINE_EXCEEDED` on the retry (the retry waits for ready), for the sequential and B1 arms; par-nano arms end `CANCELLED` and `UNAVAILABLE`; EXP gives `DEADLINE_EXCEEDED` from both the library and the application.

### 4.3 Sequential against parallel Nano fallback, and B1 against B5

| Case | seq-nano useful / fallback (percent) | par-nano useful / winner share local (percent) | Reading |
| --- | --- | --- | --- |
| NOM | 92.9 / 1.7 | 94.2 / 57.5 | both near the no-fault rate; par-nano spends helper work on withdrawn requests |
| OVL | 92.5 / 51.7 | 92.9 / 82.9 | the refused second request of each pair falls back; both recover |
| UNA | 47.1 / 50.0 | 93.3 / 100 | sequential loses half the offers (the retry waits out the deadline, leaving no time for the Nano) |
| DIS | 93.3 / 100 | 93.3 / 100 | the reset fails fast, both fall back at once |
| TMO | 47.1 / 50.0 | 93.3 / 100 | as UNA |
| EXP | 47.5 / 50.4 | 93.3 / 100 | as UNA |

Parallel execution is what keeps the requester useful under unavailability, blackholes and expiry (about 93 percent against about 47 percent), at the price of withdrawn remote work. One cancel per local win holds only for UNA, TMO and EXP (240 cancels, 240 local wins); under UNA and TMO the helper did no work at all, so nothing was wasted there. In NOM 109 attempts were cancelled for 138 local wins, in OVL 56 for 199 and in DIS none. B1 (remote only) and B5 (remote first, local Tiny fallback): OVL B1 45.0 against B5 93.8 percent useful, DIS B1 0.0 against 89.6, EXP B1 0.0 against 46.2; B1 has no fallback so every fault is a lost request, and B5 recovers about half to nearly all. The UNA and TMO B5 arms are excluded (section 6), so those two cells have B1 only (0.0 percent useful: every request lost).

## 5. Finding: first-attempt unobserved sends in B2 and B5 (MAIN, one per block)

`main-b1-B2`, `main-b2-B5` and `main-b3-B2` each failed their first attempt on `unobserved_send` 1 (expected 0); each repeat passed and there were none in HEAVY or in any other arm (3 of the 12 B2 and B5 treatment arms, 3 of the 6 in MAIN). Read-only analysis of the three failing traces (request IDs `082d640f...`, `6b277baf...`, `a850308b...`, all attempt 1) found the same pattern each time:

- The policy (B2 or B5) placed the request remote first; the remote timeout was 102.8 ms (cutoff minus the 147 ms local reserve), the tightest remote timeout of any E3 arm (B1, which reserves nothing, has about 250 ms and never showed it).
- The helper queued the request behind the other half of its burst pair (queue wait 46 to 55 ms), served it in 45.0 to 53.0 ms. Two different timestamps are involved: the helper's send check passed 0.08 to 1.18 ms before its waiter deadline, and `waiter_end` (`sent_ok`) was logged 98.9 to 101.1 ms after admission, which is 0.13 ms before to 0.72 ms after that deadline.
- The Pi's client deadline expired at about the same time (inferred: there is no cross-node clock, so the two deadlines cannot be compared directly): `rpc_end` `DEADLINE_EXCEEDED` at 104.5 to 105.4 ms (library status, 1.7 to 2.6 ms after the timeout), so the Pi never saw the reply. It then fell back to the local Tiny, which committed 38.6 to 40.3 ms before the cutoff (`SUCCESS`, local winner).
- It is not a withdrawal and not a cancel (no `CANCELLED`, no requester cancel), not a lost reply on the network and not a join defect: the pattern is consistent with a deadline-boundary race between the helper's last-moment send and the client's timeout; the explanation is supported by the traces, not proven. The checker's default expectation of 0 does not tolerate that boundary event, and no rule was changed. The rate (3 of the 12 B2 and B5 treatment arms, one per MAIN block) means a repeat usually clears it, but any single remote-first arm at a roughly 100 ms remote timeout can fail this way; the accepted repeats and all HEAVY arms show 0.

Sharpened (`docs/week3-findings-diagnosis.md`, section 2): the 102.7 to 102.8 ms remote timeout is shared by B2 to B5; B2 and B5 differ by queueing both requests of each burst pair at the helper. In the MAIN B2 and B5 attempts 17 helper replies were sent within 2 ms of their waiter deadline and 3 were not observed (about 1.4 per 1000 offers, exact 95 percent interval 0.3 to 4.1); HEAVY had none (closest completion 6.7 ms before the deadline). Recorded hardware state and service times did not change over the session: class D, not a hardware limit.

## 6. Finding: `retry_gate` failures of B5 under UNA and TMO (excluded)

`e4-una-B5` (attempts 1 and 2) and `e4-tmo-B5` (attempts 1 and 2) failed the checker with `retry_gate: attempt 2 without a fitting retry placement` (1, 2, 1 and 1 requests of 240; keys in each arm's `check.json`; request IDs `dd3b4b52...`, `f4209757...` and `69747b8a...`, `49acee90...`, `309b60b3...`). Every other rule passed. Read-only diagnosis from the traces:

- The checker's retry rule is exact on the placement's own logged numbers: the retry placement's caller wait must exceed its logged remote estimate. In all four arms the logged estimate is 101.0 ms (the policy's remote estimate: the 100 ms attempt estimate plus the 1 ms validation allowance), and the flagged placements have a caller wait of 100.04 to 100.41 ms, below 101 ms by 0.6 to 1.0 ms. Four of the five flagged retries are offer 0 of their attempt (a startup effect), so an unchanged third attempt would almost certainly fail the same way.
- The requester's own retry gate (`requester_core.retry_fits`) uses the fixed 100 ms attempt estimate, not the 101 ms the policy view logs: those retries had 100.04 to 100.41 ms of caller wait at the logged placement, above 100 ms, so the gate would admit them. That holds for four of the five requests only. For request `69747b8a` the gate ran 2.1 ms before the logged placement, so it saw about 102.2 ms, above even 101: the 1 ms difference does not explain that one, and the second cause is the gate evaluating at a different moment than the logged placement. The fix would be to log the gate's own value and timestamp. In Week 2 modes the placement logs that same fixed 100 ms, so the checker's rule was exact there; in policy arms the logged number and the gated number differ by the 1 ms validation allowance.
- Corrected (`docs/week3-findings-diagnosis.md`, section 1): all five flagged placements log a wait above 100 ms (100.04 to 100.41), so the 100 against 101 ms difference is the cause in all five, `69747b8a` included. Its gate ran somewhere inside an unlogged 2.1 ms pause and saw between 100.04 and 102.14 ms; "about 102.2 ms" is an upper bound, not the gate's value. The pause is a second exactness gap that only logging the gate's own time and value removes.
- B5 is exposed because it reserves 147 ms for its local fallback, which leaves a caller wait of only 100 to 103 ms for the retry; B1 reserves nothing (caller wait about 247 ms), so none of its 480 retries come near the band, and E3 B5 never retried (no `UNAVAILABLE` in E3). Only retries whose wait fell in the 1 ms band between the two numbers (1 or 2 of 240 per arm) trip the rule, which is why each arm fails on one or two requests only.
- Verdict: a recording and exactness gap, not a safety defect. The flagged retries behaved like every other retry (the retry followed its configured gate, the terminal outcomes and the foreground were unaffected, and under UNA and TMO the remote retry cannot succeed anyway), and on the first offer the commits still landed 0.26 to 14.6 ms before the cutoff. It is not a pure checker error either: the number the requester gates on (100 ms, evaluated slightly before the placement is logged) differs from the number it records and the checker verifies (101 ms) in policy arms.
- Decision of 30 Nov (supersedes the 29 Nov proposal to fix the recording post hoc and allow third attempts of the two B5 cells): both cells stay excluded with both attempts' raw evidence retained, no third attempt runs, and the recording fix applies only prospectively to new experiments; see `docs/decisions-and-talking-points.md`. No number in this document changes.

## 7. Risks and limits

- Single hardware pair, wired link, one helper, 8 offers per second in bursts, 30 s arms, three blocks, one repeat per arm: conclusions are about this operating point.
- The foreground never missed a job in any arm, so the foreground cost shows only in the tail (p99 delta) and in the minimum slack; no miss budget or operating point is derived. The requester useful rate differs between arms by 0 to 2.5 pp, the size of one to six images out of 240, and the blocks share images (section 3), so the three blocks are not independent replicates.
- With the same-sign rule over three blocks a comparison separates by chance with probability 1/4, about 10 of 40; read each "separated" as a lead. The p99 and slack effects are much larger than the B0 noise, but the 1-to-2-image useful-rate separations are at chance level.
- MAIN B4 FG_E (54 ms) is below the Week 1 MAIN whole-job p99 (55.4 ms) and HEAVY rests on a thin margin (47 against 45.4 ms); neither was tuned.
- Predicted admission was an upper bound from the replay; the boards admitted less than predicted in every arm (HEAVY B4 none, against 11.2 percent predicted).
- E4: one attempt per cell; B1 and B5 have no no-fault baseline; Nano winners are scored with Tiny's threshold; the DIS rule and the stand-in race were not exercised; UNA and TMO B5 cells are missing; the status mix of a blackhole on the boards was `UNAVAILABLE` then `DEADLINE_EXCEEDED`, not a pure timeout.
- Driver and tooling ran as reviewed, with no change after the first held-out arm.

## 8. Talking points

- The held-out comparison was fully pre-declared (settings, order, images per block, admission predictions) and ran to completion: 108 E3 arms (54 paired pairs), 20 of 22 E4 arms, the six Week 2 contract cases, with no infrastructure fault and no post hoc change.
- Borrowing the Jetson did not improve the Pi requester at this load: B0 (local only) had the highest timely-useful rate in both conditions, and every borrowing arm cost foreground tail and slack. The foreground never missed a job, so the price was margin (about 47 ms of minimum slack down to 32 to 38 ms in MAIN and 36 to 43 ms in HEAVY), not deadlines.
- Foreground-informed admission (B4) kept the MAIN foreground tail within +0.14 to +0.47 ms of B0 while the simple arms added +6 to +14 ms; it did so by borrowing little (36 percent of helper admission decisions, 26 percent of the 240 offers, in MAIN) and borrowed nothing in HEAVY, so the evidence for protection while borrowing is MAIN only. The ONNX-only variant admits about half the offers and pays the same tail cost as the simple arms.
- The B3 allowance is a rate limiter: 100, 200 and 400 ms admit about 20, 42 and 77 to 83 percent of helper admission decisions (12 to 13, 32 to 33 and 74 to 76 percent of the 240 offers); the useful rate does not move and the tail cost saturates by 200 ms.
- Parallel local plus remote execution keeps the requester useful under unavailability, blackhole and expiry (about 93 against 47 percent for sequential fallback) at the cost of cancelled remote work, and the prospective rule explained every unobserved send of the parallel arms as a withdrawal.
- Two checker findings are reported, not hidden: a pattern consistent with a deadline-boundary race in remote-first B2 and B5 (3 first attempts, all repeated cleanly) and a recording gap between the retry gate and its logged estimate that excludes two B5 fault cells. Neither was patched during the run.
