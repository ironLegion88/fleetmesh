# FleetMesh deck

Single-page, offline presentation (plain HTML/CSS/JS, no build, no CDN). Style: `../STYLE.md`.

Run: `python presentation/deck/serve.py` then open http://localhost:8080/deck/ (serving over HTTP is required for the JSON files; `../sim-view/` is served from the same root). Fonts are bundled in `assets/fonts` (licenses there).

Keys: arrows / Space / PageUp / PageDown / Backspace, digits + Enter (jump), Home/End, O or G (overview), F (fullscreen), S (presenter window: notes, timer, next preview, synced by BroadcastChannel), R (replay builds), Shift+P (backup PDF page: `index.html?print=1`, then Save as PDF; or headless `msedge --headless --print-to-pdf=deck.pdf "http://localhost:8080/deck/index.html?print=1"`).

Edit content: `slides.json` (text, notes, tags, layout fields) and `data/results.json` (numbers, see `data/README.md`). Use `{{key}}` in any slide string to insert a result with its MEASURED / SIMULATED / PLANNED badge, `{{key|v}}` for the number only. Layouts live in `js/layouts.js`, drawings in `js/art.js`, engine in `js/engine.js`; none need touching for content edits.

Scene slides embed a live page in an iframe: the dashboard at http://localhost:8000/?embed=1 and `../sim-view/?embed=1`. If the probe fails, a fallback panel appears with Retry. The Live/Replay switch reloads the iframe with `replay_param` (from slides.json) and posts `{type:'fleetmesh-deck', cmd:'live'|'replay'}` to it. An embedded page can forward clicker keys with `parent.postMessage({type:'fleetmesh-key', key:'ArrowRight'}, '*')`.

Style and assets: the deck links `../tokens.css` (crumpled paper tile, stamps, stickers) and uses `../assets/` (cats, doodles, tape), so serve the `presentation/` folder root as `serve.py` does. Badges are stamp components (MEASURED, SIMULATED, PLANNED, FALLBACK, DEADLINE MISSED); text on paper is maroon or ink only (`python tools/contrast_check.py` audits tokens, `deck/css/deck.css` and the dashboard CSS).

Timing: each slide has `budget` (seconds) in `slides.json`; notes start with the same `[m:ss]`. Budgets add to 16:15 of talk plus 3:45 Q&A on the last slide (20:00). The presenter bar shows total clock, talk left, per-slide countdown and a pace stamp (olive bar when ahead, amber when more than 15 s behind, brick when more than 60 s behind). The timer auto-starts on the first slide change.

Embeds: `?dash=<url>` and `?sim=<url>` override the iframe addresses (for testing on other ports). Replay mode loads the dashboard with `mode=replay` and also posts `{type:'fleetmesh-deck', cmd}`; the dashboard then plays `deck-demo.jsonl` (or the newest recording) in a loop, and Live stops that replay. Embedded pages forward arrow/PageUp/PageDown/Home/End/Esc/O/F with `fleetmesh-key`; the deck also reclaims keyboard focus from the iframe after clicks (blur event plus 400 ms poll).

