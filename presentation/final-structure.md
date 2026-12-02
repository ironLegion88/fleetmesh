# FleetMesh talk: structure

A 15-minute talk followed by 5 minutes of questions. It tells the study as one argument: when is it worth borrowing a neighbour's GPU, and what does the loan cost the neighbour? Timings are the `budget` fields in `deck/slides.json` and add to exactly 15:00.

| # | Slide | Point | Time |
| --- | --- | --- | --- |
| 1 | FleetMesh | The question, and the testbed in one line | 0:25 |
| 2 | The problem | Offloading is a three-way trade: faster, late or lost, neighbour hurt | 0:35 |
| 3 | System architecture | The Pi places, the Jetson admits, one terminal outcome per observation and a valid result committed only before C; at a 250 ms cutoff a 147 ms reserve (121 local + 1 validation + 25 hand-off) leaves about 103 ms for the remote attempt | 0:50 |
| 4 | Testbed and method | Matched inputs, paired controls, designs fixed before the data, a 2 ms clock bound in qualification, 5 ms rule for later arms | 0:40 |
| 5 | CPU vs CUDA | The GPU is where the computational benefit comes from: 4.1x in service time against the Jetson's CPU; about 2x end to end is a separate measure | 0:40 |
| 6 | Load and the knee | First-stage helper: near-lossless to about 16 requests/s (99.9% success); overload is a fast refusal, not a queue | 0:35 |
| 7 | Constrained link | At 10 Mbit/s the bottleneck moves to the network (3.9/s) | 0:25 |
| 8 | Does borrowing hurt the Jetson? | Paired trials: tail latency, no deadline misses at the 100 ms period | 0:40 |
| 9 | Live demo | Prototype replay of a recorded session: the helper dies and every deadline is still met; at 12/s the Pi alone collapses | 2:00 |
| 10 | The runtime | Failure semantics, checked on the boards under fault injection | 0:45 |
| 11 | The held-out comparison | Nine configurations, two foreground regimes, three blocks: 54 treatments and 54 matched controls, fixed before the data | 0:40 |
| 12 | Useful rate vs lender cost | B0 has the highest useful rate (93.75%); in MAIN simpler borrowers add 6 to 14 ms to the foreground p99, B4 adds 0.35 ms; requester-side median response about 72 ms against 137 ms | 0:55 |
| 13 | Metering the loan | B3 limits borrowed service time; the p99 penalty begins to saturate; up to about 15 ms less slack in MAIN, no deadline missed | 0:45 |
| 14 | Protecting the lender | Foreground-aware admission, and the phase lock that made it admit nothing under the heavy foreground | 0:45 |
| 15 | A start-up transient | The helper's first inference accompanies 126 of 129 lost requests (54 policy-treatment arms) | 0:35 |
| 16 | How failures play out | Parallel Nano keeps about 93% useful where sequential Nano keeps about 47% (unavailability, blackhole, expiry); remote-only has no useful results in four of five faults | 0:45 |
| 17 | At the deadline boundary | Helper replies recorded around the client timeout, 3 in 2,160 offers (about 1.4 per 1,000), a pattern consistent with a race | 0:35 |
| 18 | What the simulator assumed | A fleet simulator with an assumed shared FIFO generates hypotheses; it does not establish physical rankings or a bound on interference | 0:45 |
| 19 | What it means | Capacity and latency; the cost is margin; timing matters; fallback shapes failure; measure warm; a contract you can check | 0:40 |
| 20 | Limits and what's next | One short slide | 0:30 |
| 21 | Questions | Three numbers: 0.00 pp, 4.1x, 93 vs 47 % | 0:20 |
| 22 | Thank you | | 0:10 |

If the talk runs late, drop slide 7 (constrained link) first, then trim the demo to the helper-kill beat.

Figures on slides 12 to 18 are drawn natively from `deck/data/heldout.json`, which is derived from the retained board traces; the report uses the same numbers.
