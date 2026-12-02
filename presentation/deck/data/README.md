# results.json schema

`values.<key>` = `{ value, unit, label, run_id, text, pending?, extra? }`

- `value`: number, or `null` while the experiment has not run. Null renders as a PENDING marker (the chart shows a hatched empty slot).
- `unit`: shown after the number (`ms`, `x`, `%`, `pp`, `req/s`, `Mb/s`).
- `label`: `MEASURED` (from saved evidence), `SIMULATED` (simulator output), `PLANNED` (a design target or not yet measured), `APPROVED` (an approved acceptance criterion). Shown as a badge next to the number.
- `run_id`: evidence directory name under `runs/` (hover text and notes). May be null when the source doc records none.
- `text`: what the number is. `pending`: why it is pending. `extra`: free-form p95/p99.
- `load_curve.value` may be an array of `[offered_req_s, timely_pct]` pairs; the knee chart then draws it.

Use a value in slide text with `{{key}}` (number + unit + badge) or `{{key|v}}` (number + unit, no badge). To fill a PENDING item, set `value` and `label` to MEASURED with the `run_id`; no code changes needed.

`heldout.json` holds the held-out comparison used by the `fig` charts: per-arm means with min and max over three blocks (`arms.MAIN|HEAVY`), predicted against measured B4 admission, the start-up loss profile, the fault matrix rows, the paired foreground trial values and the simulated foreground figures. It is derived from the retained board traces by `report/refresh_heldout.py`; edit it only by regenerating.
