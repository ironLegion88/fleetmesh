# FleetMesh talk: structure

A 15-minute talk followed by 5 minutes of questions. It tells the study as one argument: when is it worth borrowing a neighbour's GPU, and what does the loan cost the neighbour? Timings are the `budget` fields in `deck/slides.json` and add to exactly 15:00.

| # | Slide | Point | Time |
| --- | --- | --- | --- |
| 1 | FleetMesh | The question, and the testbed in one line | 0:25 |
| 2 | The problem | Offloading is a three-way trade: faster, late or lost, neighbour hurt | 0:35 |
| 3 | System architecture | The Pi places, the Jetson admits, one outcome per request committed before C; 102.8 ms remote wait and a 147 ms reserve at a 250 ms deadline | 0:50 |
| 4 | Testbed and method | Matched inputs, paired controls, designs fixed before the data, a 2 ms clock bound | 0:40 |
| 5 | CPU vs CUDA | Only the accelerator pays: 4.1x in service time, about 2x end to end | 0:40 |
| 6 | Load and the knee | About 16 requests/s served in full; overload is a fast refusal, not a queue | 0:35 |
| 7 | Constrained link | At 10 Mbit/s the bottleneck moves to the network (3.9/s) | 0:25 |
| 8 | Does borrowing hurt the Jetson? | Paired trials: tail latency, not deadline misses | 0:40 |
| 9 | Live demo | A simplified requester: the helper dies and every deadline is still met; at 12/s the Pi alone collapses | 2:00 |
| 10 | The runtime | Failure semantics, checked on the boards under fault injection | 0:45 |
| 11 | The held-out comparison | Nine arms, two foreground regimes, three blocks, fixed before the data | 0:40 |
| 12 | Useful rate vs lender cost | B0 has the highest useful rate; every simple borrower adds 6 to 14 ms to the foreground tail; B4 adds 0.35 ms | 0:55 |
| 13 | Metering the loan | The B3 allowance is a rate limiter; the margin shrinks by 10 to 15 ms, no deadline is missed | 0:45 |
| 14 | Protecting the lender | Foreground-aware admission, and the phase lock that made it admit nothing under the heavy foreground | 0:45 |
| 15 | A start-up transient | The helper's first inference accounts for 125 of 128 lost requests | 0:35 |
| 16 | How failures play out | Parallel fallback keeps 93 % useful where sequential fallback keeps 47 %; no fallback loses everything | 0:45 |
| 17 | A race at the deadline | Replies landing on the remote timeout, 1.4 per 1000 offers | 0:35 |
| 18 | Simulation vs the boards | The simulator's foreground harm was an upper bound the boards did not reach | 0:45 |
| 19 | What it means | Capacity before speed; the cost is margin; protection needs awareness; fallback decides failure; measure warm | 0:40 |
| 20 | Limits and what's next | One short slide | 0:30 |
| 21 | Questions | Three numbers: 0.00 pp, 4.1x, 93 vs 47 % | 0:20 |
| 22 | Thank you | | 0:10 |

If the talk runs late, drop slide 7 (constrained link) first, then trim the demo to the helper-kill beat.

Figures on slides 12 to 18 are drawn natively from `deck/data/heldout.json`, which is derived from the retained board traces; the report uses the same numbers.
