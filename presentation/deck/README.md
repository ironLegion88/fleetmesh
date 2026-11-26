# FleetMesh deck

Single-page, offline presentation (plain HTML/CSS/JS, no build, no CDN). Style: `../STYLE.md`.

Run: `python presentation/deck/serve.py` then open http://localhost:8080/deck/ (serving over HTTP is required for the JSON files; `../sim-view/` is served from the same root). Fonts are bundled in `assets/fonts` (licenses there).

Keys: arrows / Space / PageUp / PageDown / Backspace, digits + Enter (jump), Home/End, O or G (overview), F (fullscreen), S (presenter window: notes, timer, next preview, synced by BroadcastChannel), R (replay builds), Shift+P (backup PDF page: `index.html?print=1`, then Save as PDF; or headless `msedge --headless --print-to-pdf=deck.pdf "http://localhost:8080/deck/index.html?print=1"`).

Edit content: `slides.json` (text, notes, tags, layout fields) and `data/results.json` (numbers, see `data/README.md`). Use `{{key}}` in any slide string to insert a result with its MEASURED / SIMULATED / PLANNED badge, `{{key|v}}` for the number only. Layouts live in `js/layouts.js`, drawings in `js/art.js`, engine in `js/engine.js`; none need touching for content edits.

Scene slides embed a live page in an iframe: the dashboard at http://localhost:8000/?embed=1 and `../sim-view/?embed=1`. If the probe fails, a fallback panel appears with Retry. The Live/Replay switch reloads the iframe with `replay_param` (from slides.json) and posts `{type:'fleetmesh-deck', cmd:'live'|'replay'}` to it. An embedded page can forward clicker keys with `parent.postMessage({type:'fleetmesh-key', key:'ArrowRight'}, '*')`.
