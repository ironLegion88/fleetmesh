# FleetMesh deck

Single-page, offline presentation (plain HTML/CSS/JS, no build, no CDN). Style: `../STYLE.md`.

Run: `python presentation/deck/serve.py` then open http://localhost:8080/deck/ (serving over HTTP is required for the JSON files; `../sim-view/` is served from the same root). Fonts are bundled in `assets/fonts` (licenses there).

Keys: arrows / Space / PageUp / PageDown / Backspace, digits + Enter (jump), Home/End, O or G (overview), F (fullscreen), S (presenter window: notes, timer, next preview, synced by BroadcastChannel), R (replay builds), Shift+P (backup PDF page: `index.html?print=1`, then Save as PDF; or headless `msedge --headless --print-to-pdf=deck.pdf "http://localhost:8080/deck/index.html?print=1"`).

Edit content: `slides.json` (text, notes, tags, layout fields), `data/results.json` (characterisation numbers, see `data/README.md`) and `data/heldout.json` (the held-out comparison, read by the charts). Use `{{key}}` in any slide string to insert a result with its MEASURED / SIMULATED / PLANNED badge, `{{key|v}}` for the number only. Layouts live in `js/layouts.js`, drawings in `js/art.js`, native result charts in `js/charts.js` (used by the `fig` layout through the slide's `chart` field: `paired`, `tradeoff`, `allowance`, `b4`, `cold`, `faults`, `race`, `sim`), engine in `js/engine.js`; none need touching for content edits.

Scene slides embed a live page in an iframe: the dashboard at http://localhost:8000/?embed=1 and `../sim-view/?embed=1`. If the probe fails, a fallback panel appears with Retry. The Live/Replay switch reloads the iframe with `replay_param` (from slides.json) and posts `{type:'fleetmesh-deck', cmd:'live'|'replay'}` to it. An embedded page can forward clicker keys with `parent.postMessage({type:'fleetmesh-key', key:'ArrowRight'}, '*')`.

Style and assets: the deck links `../tokens.css` (crumpled paper tile, stamps, stickers) and uses `../assets/` (cats, doodles, tape), so serve the `presentation/` folder root as `serve.py` does. Badges are stamp components (MEASURED, SIMULATED, PLANNED, FALLBACK, DEADLINE MISSED); text on paper is maroon or ink only (`python tools/contrast_check.py` audits tokens, `deck/css/deck.css` and the dashboard CSS).

Timing: each slide has `budget` (seconds) in `slides.json`; notes start with the same `[m:ss]`. Budgets add to exactly 15:00 of talk; `meta.qa_seconds` adds the 5:00 Q&A that is clocked after the last slide (20:00 in total). Slides may carry `droppable`, `limit` (one-line limit shown bottom right) and `ev` (evidence chips; the full run ID is only in the tooltip). The presenter window ends in a full-width pace band: elapsed, talk left (to 15:00), a large pace stamp (olive AHEAD more than 10 s early, maroon ON PACE, amber BEHIND over 15 s, brick BEHIND over 60 s), a per-slide countdown (turns brick and reads OVER BUDGET), Q&A end countdown, and a track showing elapsed time against the cumulative budget with a marker at the current slide's planned start and a black tick at 15:00. The timer auto-starts on the first slide change. Pace = time lost before this slide began + overrun on the current slide.

Pace test: open the deck with `index.html?pacetest=20`, press S (the presenter opens at 20x clock; or open `presenter.html?pacetest=20` directly), then advance slides quickly for AHEAD and linger on one slide to see ON PACE, amber and brick in under a minute.

Embeds: `?dash=<url>` and `?sim=<url>` override the iframe addresses (for testing on other ports). Replay mode loads the dashboard with `mode=replay` and also posts `{type:'fleetmesh-deck', cmd}`; the dashboard then plays `deck-demo.jsonl` (or the newest recording) in a loop, and Live stops that replay. Embedded pages forward arrow/PageUp/PageDown/Home/End/Esc/O/F with `fleetmesh-key`; the deck also reclaims keyboard focus from the iframe after clicks (blur event plus 400 ms poll).


PDF scene slides: in print mode (`?print=1`) the two scene slides show a captured image of the live page (`print_image` and `print_caption` in `slides.json`, files in `assets/print/`) instead of the placeholder; if the file is missing the old placeholder returns. Recapture at 1920x1080 with headless Edge: dashboard `server.py --mock` (run from `presentation/demo`, replay of `board-helper-kill-20261127.jsonl`, shoot about 40 s in, just after the helper kill) and `sim-view/?embed=1&t=42`; then quantize to 64-128 colours to stay under 500 KB.

Screenshots and overflow check of every slide: with the deck served, `node ../tools/deck-shots.mjs <outdir> [first] [last]` (headless Edge, static render at 1920x1080). The talk structure is in `../final-structure.md`.
