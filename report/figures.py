"""Print-friendly figures for the report. All numbers come from data.json."""
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

HERE = Path(__file__).resolve().parent
FIG = HERE / "figures"
FIG.mkdir(exist_ok=True)
INK, MUTE, BLUE, GOLD, RED = "#222222", "#666666", "#1f4e79", "#8a6d1d", "#D55E00"
POL = {"B0": "#7f7f7f", "B1": "#D55E00", "B2": "#E69F00", "B3": "#0072B2", "B4": "#009E73", "B5": "#CC79A7"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": MUTE, "axes.labelcolor": INK,
                     "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False,
                     "savefig.dpi": 220, "figure.dpi": 100})


def load():
    return json.loads((HERE / "data.json").read_text(encoding="utf-8"))


def save(fig, name, svg=False):
    fig.savefig(FIG / f"{name}.png", bbox_inches="tight", facecolor="white")
    if svg:
        fig.savefig(FIG / f"{name}.svg", bbox_inches="tight", facecolor="white")
    plt.close(fig)


def box(ax, x, y, w, h, text, ec=BLUE, fs=8):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.015", fc="#ffffff", ec=ec, lw=1.1))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=INK)


def arrow(ax, p, q, text=None, style="-|>", ls="-"):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=9, lw=1.1, color=MUTE, linestyle=ls))
    if text:
        ax.text((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, text, ha="center", va="center", fontsize=7, color=MUTE,
                bbox=dict(fc="white", ec="none", pad=1.5))


def architecture():
    fig, ax = plt.subplots(figsize=(7.2, 3.9))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.add_patch(FancyBboxPatch((0.01, 0.06), 0.43, 0.90, boxstyle="round,pad=0.005,rounding_size=0.02", fc="#f3f6fa", ec=BLUE, lw=1.3))
    ax.add_patch(FancyBboxPatch((0.56, 0.06), 0.43, 0.90, boxstyle="round,pad=0.005,rounding_size=0.02", fc="#f7f5ee", ec=GOLD, lw=1.3))
    ax.text(0.225, 0.925, "Raspberry Pi 5 (8 GB): requester", ha="center", fontsize=9, fontweight="bold", color=BLUE)
    ax.text(0.775, 0.925, "Jetson Orin Nano (8 GB): helper", ha="center", fontsize=9, fontweight="bold", color=GOLD)
    box(ax, 0.04, 0.74, 0.37, 0.10, "COCO replay, scheduled releases")
    box(ax, 0.04, 0.57, 0.37, 0.10, "Placement and deadline budget")
    box(ax, 0.04, 0.37, 0.17, 0.12, "Bounded FIFO,\nlocal ONNX worker")
    box(ax, 0.24, 0.37, 0.17, 0.12, "gRPC client")
    box(ax, 0.04, 0.15, 0.37, 0.12, "Validate, commit one outcome\n(strictly before C)")
    box(ax, 0.59, 0.74, 0.37, 0.10, "gRPC Infer endpoint", ec=GOLD)
    box(ax, 0.59, 0.54, 0.37, 0.12, "Identity, admission, dedup\n(refusal, attach, replay)", ec=GOLD)
    box(ax, 0.59, 0.37, 0.37, 0.10, "Bounded FIFO, borrowed worker", ec=GOLD)
    box(ax, 0.59, 0.15, 0.37, 0.12, "Independent foreground stream\nand monitor (own deadlines)", ec=GOLD)
    arrow(ax, (0.225, 0.74), (0.225, 0.67)); arrow(ax, (0.12, 0.57), (0.12, 0.49)); arrow(ax, (0.33, 0.57), (0.33, 0.49))
    arrow(ax, (0.12, 0.37), (0.12, 0.27)); arrow(ax, (0.33, 0.37), (0.33, 0.27))
    arrow(ax, (0.41, 0.45), (0.59, 0.79), "Infer, isolated\nEthernet")
    arrow(ax, (0.59, 0.76), (0.41, 0.40), None, ls="--")
    arrow(ax, (0.775, 0.74), (0.775, 0.66)); arrow(ax, (0.775, 0.54), (0.775, 0.47))
    arrow(ax, (0.90, 0.27), (0.90, 0.54), None, style="->", ls=":")
    ax.text(0.5, 0.01, "dashed: result or structured error; dotted: foreground state feeds admission", ha="center", fontsize=7, color=MUTE)
    save(fig, "fig-architecture", svg=True)


def timeline():
    fig, ax = plt.subplots(figsize=(7.2, 2.1))
    ax.set_xlim(-5, 105); ax.set_ylim(0, 1); ax.axis("off")
    ax.plot([0, 100], [0.5, 0.5], color=MUTE, lw=1)
    for x, lab in [(0, "R\nrelease"), (80, "C = min(D, F)\ncommit cutoff")]:
        ax.plot([x, x], [0.4, 0.6], color=INK, lw=1.4); ax.text(x, 0.08, lab, ha="center", fontsize=8)
    ax.add_patch(plt.Rectangle((0, 0.55), 58, 0.16, fc="#cfe0f0", ec=BLUE))
    ax.text(29, 0.63, "remote attempt (caller wait = C minus reserve)", ha="center", va="center", fontsize=7.5)
    ax.add_patch(plt.Rectangle((58, 0.29), 22, 0.16, fc="#f3dcb8", ec=GOLD))
    ax.text(69, 0.37, "local reserve + handoff", ha="center", va="center", fontsize=7.5)
    ax.text(40, 0.9, "on UNAVAILABLE: one budget-gated retry, only if the reserve survives", fontsize=7.5, color=MUTE, ha="center")
    save(fig, "fig-timeline")


def profiles(d):
    rows = d["profiles"]
    lab = [f'{r["board"]} {r["model"]}, {r["provider"].split(" ")[0]}, {r["threads"]} thr' for r in rows]
    col = [("#9a9a9a" if r["provider"].startswith("CPU") else "#0072B2") for r in rows]
    fig, ax = plt.subplots(figsize=(7.2, 3.3)); y = list(range(len(rows)))
    ax.barh(y, [r["p50"] for r in rows], color=col, height=0.55)
    ax.errorbar([r["p50"] for r in rows], y, xerr=[[0] * len(rows), [r["p95"] - r["p50"] for r in rows]], fmt="none", ecolor=INK, capsize=2.5, lw=1)
    for i, r in enumerate(rows):
        ax.text(r["p95"] + 8, i, f'{r["p50"]:.1f}  (p95 {r["p95"]:.1f})', va="center", fontsize=7.5)
    ax.set_yticks(y); ax.set_yticklabels(lab, fontsize=7.5); ax.invert_yaxis(); ax.set_xlim(0, 540)
    ax.set_xlabel("Warm service time per image (ms); bar = p50, whisker = p95")
    ax.grid(axis="x", color="#e5e5e5"); ax.set_axisbelow(True)
    save(fig, "fig-profiles")


def clockfig(d):
    c = d["clock"]
    names = ["Fixed 10 ppm\n(comparison)", "Drift-based\n(adopted)", "Half-span\n(rejected)", "Full-span\n(rejected)"]
    vals = [1, c["CLOCK_UNCERTAINTY_MS"], 4, 7]
    fig, ax = plt.subplots(figsize=(5.6, 2.9))
    bars = ax.bar(names, vals, color=["#b9b9b9", "#0072B2", "#dcdcdc", "#dcdcdc"], edgecolor=INK, lw=0.6, width=0.55)
    ax.axhline(5, color=RED, lw=1.2, ls="--"); ax.text(3.45, 5.25, "5 ms budget", color=RED, fontsize=8, ha="right")
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.15, f"{v} ms", ha="center", fontsize=8)
    ax.set_ylabel("Reported uncertainty (ms)"); ax.set_ylim(0, 8.5); ax.tick_params(axis="x", labelsize=8)
    save(fig, "fig-clock")


def loadfig(d):
    L = d["load"]
    fig, ax = plt.subplots(figsize=(6.4, 3.4))
    xs = [s["offered_per_s"] for s in L["ramp"]]; ys = [s["success_per_s"] for s in L["ramp"]]
    sw = L["sweep"]
    mx = max(xs + [s["offered_per_s"] for s in sw] + [1])
    ax.plot([0, mx], [0, mx], color="#bbbbbb", lw=1, ls="--")
    ax.text(mx * 0.5, mx * 0.5 + 2.5, "success = offered", fontsize=7.5, color=MUTE, rotation=33)
    ax.plot(xs, ys, "o-", color="#0072B2", lw=1.3, ms=4, label="Ramp, 30 s steps")
    if sw:
        ax.plot([s["offered_per_s"] for s in sw], [s["success_per_s"] for s in sw], "s", mfc="white", mec=RED, ms=5,
                label="Sweep trials (21), 60 s")
    ax.set_xlabel("Offered rate (requests/s)"); ax.set_ylabel("Successful responses/s")
    ax.grid(color="#eeeeee"); ax.set_axisbelow(True); ax.legend(frameon=False, fontsize=7.5, loc="upper left")
    save(fig, "fig-load")


def simfigs(d):
    S = d["sim"]; order = ["lab-pair", "city-rush-hour", "helper-failure-t60", "link-degradation"]
    pols = ["B0", "B1", "B2", "B3", "B4", "B5"]
    for key, fname, ylab, scale in [("timely_useful_rate_mean", "fig-sim-timely", "Timely useful rate (%)", 100),
                                    ("fg_miss_change_pp_mean", "fig-sim-fg", "Foreground miss-rate change (pp)", 1)]:
        fig, ax = plt.subplots(figsize=(7.2, 3.1)); w = 0.13
        for j, p in enumerate(pols):
            vals = [S[s]["comparison"][p][key] * scale for s in order]
            ax.bar([i + (j - 2.5) * w for i in range(len(order))], vals, width=w * 0.92, color=POL[p], label=p, edgecolor="white", lw=0.4)
        ax.set_xticks(range(len(order))); ax.set_xticklabels(order, fontsize=8)
        if key.startswith("fg"):
            ax.scatter([0.0], [0.0], marker="D", s=46, color="white", edgecolor=INK, lw=1.4, zorder=5, clip_on=False)
            ax.annotate("measured 0.0 pp (paired runs, light load)", (0.0, 0.0), xytext=(-0.5, 0.30 * ax.get_ylim()[1]),
                        fontsize=7, arrowprops=dict(arrowstyle="-", color=MUTE, lw=0.8))
        ax.set_ylabel(ylab); ax.grid(axis="y", color="#eeeeee"); ax.set_axisbelow(True)
        ax.legend(ncol=6, frameon=False, fontsize=8, loc="lower center", bbox_to_anchor=(0.5, 1.0))
        save(fig, fname)


def constrained(d):
    R = d["repro"]["constrained"]; L = d["load"]
    by = {}
    for t in L["sweep"]:
        by.setdefault(round(t["offered_per_s"], 1), []).append(t["success_per_s"])
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.0))
    xs = [r["offered"] for r in R]
    nx = [k for k in sorted(by) if round(k, 1) in (4.0, 8.0, 12.8, 16.1)]
    a.plot([0, 17], [0, 17], color="#bbbbbb", lw=1, ls="--")
    a.plot(nx, [sum(by[k]) / len(by[k]) for k in nx], "o-", color="#0072B2", lw=1.3, ms=4, label="Direct link")
    a.plot(xs, [r["ok_per_s"] for r in R], "s-", color=RED, lw=1.3, ms=4, label="10 Mbit/s, +20 ms")
    a.set_xlabel("Offered rate (requests/s)"); a.set_ylabel("Completed responses/s"); a.grid(color="#eeeeee")
    a.legend(frameon=False, fontsize=7.5, loc="upper left"); a.set_title("Completed per second", fontsize=8.5)
    w = 1.1
    b.bar([x - w / 2 for x in xs], [r["n_p50"] for r in R], width=w, color="#0072B2", label="Direct link")
    b.bar([x + w / 2 for x in xs], [r["p50"] for r in R], width=w, color=RED, label="10 Mbit/s, +20 ms")
    for x, r in zip(xs, R):
        b.text(x + w / 2, r["p50"] + 8, f'{r["p50"]:.0f}', ha="center", fontsize=7)
    b.set_xticks(xs); b.set_xticklabels([f"{x:g}" for x in xs]); b.set_xlabel("Offered rate (requests/s)")
    b.set_ylabel("Successful-response p50 (ms)"); b.grid(axis="y", color="#eeeeee"); b.set_axisbelow(True)
    b.set_title("Response time", fontsize=8.5)
    fig.tight_layout(); save(fig, "fig-constrained")


def paired(d):
    P = d["repro"]["paired"]
    conds = [("8/s\n100 ms fg", P["paired8"]), ("16/s\n100 ms fg", P["paired16"])]
    rows = []
    for lab, q in conds:
        rows.append((lab + "\nsteady", q["steady"]["fg_p95_base"], q["steady"]["fg_p95_shared"], sum(q["overlap_pct"][:3]) / 3))
        rows.append((lab + "\nvariable", q["variable"]["fg_p95_base"], q["variable"]["fg_p95_shared"], sum(q["overlap_pct"][3:]) / 3))
    H = P["pairedh"]
    rows.append(("8/s\n50 ms fg\nsteady", H["steady"]["p95_base"], H["steady"]["p95_shared"], sum(H["steady"]["overlap_pct"]) / 3))
    rows.append(("8/s\n50 ms fg\nvariable", H["variable"]["p95_base"], H["variable"]["p95_shared"], sum(H["variable"]["overlap_pct"]) / 3))
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.2), gridspec_kw={"width_ratios": [1.5, 1]})
    x = range(len(rows)); w = 0.38
    a.bar([i - w / 2 for i in x], [r[1] for r in rows], width=w, color="#b9b9b9", label="Helper-only")
    a.bar([i + w / 2 for i in x], [r[2] for r in rows], width=w, color="#0072B2", label="Shared (borrowing)")
    a.axhline(100, color=RED, lw=1, ls="--"); a.text(len(rows) - 0.5, 92, "deadline 100 ms", color=RED, fontsize=7, ha="right")
    a.set_xticks(list(x)); a.set_xticklabels([r[0] for r in rows], fontsize=6.3); a.set_ylim(0, 110)
    a.set_ylabel("Foreground p95 response (ms)"); a.legend(frameon=False, fontsize=7, loc="upper left", ncol=2)
    a.set_title("Foreground tail latency; deadline misses: 0 in every arm except\n50 ms variable (23 vs 24 of 900, all cap-2 overflow)", fontsize=7.5)
    b.bar(list(x), [r[3] for r in rows], color="#E69F00"); b.set_ylim(0, 80)
    for i, r in enumerate(rows):
        b.text(i, r[3] + 1.5, f"{r[3]:.0f}", ha="center", fontsize=6.5)
    b.set_xticks(list(x)); b.set_xticklabels([str(i + 1) for i in x], fontsize=7)
    b.set_xlabel("Condition (left to right, as in the left panel)", fontsize=7)
    b.set_ylabel("Borrowed runs overlapping foreground (%)"); b.set_title("Contention was real", fontsize=7.5)
    fig.tight_layout(); save(fig, "fig-paired")


def rtlines(d):
    # Interval values are ranges reported in runtime-acceptance.md (board runs, 43-run schedule).
    fig, ax = plt.subplots(figsize=(7.2, 2.7)); ax.set_xlim(0, 1500); ax.set_ylim(0, 3.6); ax.axis("off")
    def row(y, label, segs, marks, note):
        ax.text(-10, y, label, ha="right", va="center", fontsize=7.5, fontweight="bold")
        ax.plot([0, 1500], [y, y], color="#dddddd", lw=1)
        for a0, a1, c, t in segs:
            ax.add_patch(plt.Rectangle((a0, y - 0.13), max(a1 - a0, 4), 0.26, fc=c, ec=INK, lw=0.5))
            if t: ax.text((a0 + a1) / 2, y + 0.22, t, ha="center", fontsize=6.3)
        for m, t in marks:
            ax.plot([m, m], [y - 0.22, y + 0.22], color=INK, lw=1.3); ax.text(m, y - 0.30, t, ha="center", va="top", fontsize=6.3)
        ax.text(1500, y + 0.25, note, ha="right", fontsize=6.5, color=MUTE)
    row(2.6, "F11 attach", [(0, 38, "#f3dcb8", "attempt 1\nUNAVAILABLE"), (38, 413, "#cfe0f0", ""), (413, 420, "#7fbf7f", "")],
        [(413, "attempt 2 OK, ATTACHED\n(took 369 to 377 ms)")], "reset after admission; SUCCESS 1085 to 1090 ms before C")
    row(1.7, "F14 replay", [(0, 21, "#f3dcb8", ""), (21, 26, "#7fbf7f", "")],
        [(26, "REPLAYED 4.8 to 5.2 ms")], "retained result returned, no second dispatch")
    row(0.8, "F21 late result", [(0, 602, "#f3dcb8", "attempt 1 waits")], [(600, "deadline 600 ms\nDEADLINE_EXCEEDED at 602 to 603 ms")],
        "REMOTE_FAILED, terminal 3 to 4 ms after the cutoff")
    ax.text(750, 3.5, "Elapsed time within one observation, milliseconds (board traces; ranges from three runs of each)", ha="center", fontsize=7.5, color=MUTE)
    save(fig, "fig-rt")


def tradeoff(d):
    S = d["sim"]["city-rush-hour"]["comparison"]
    fig, ax = plt.subplots(figsize=(5.2, 3.3))
    for p, v in S.items():
        x, y = v["fg_miss_change_pp_mean"], v["timely_useful_rate_mean"] * 100
        ax.scatter(x, y, s=55, color=POL[p], edgecolor=INK, lw=0.6, zorder=3)
        ax.annotate(p, (x, y), xytext={"B4": (-14, 5), "B3": (5, -10)}.get(p, (5, 4)), textcoords="offset points", fontsize=8)
    ax.set_xlabel("Foreground miss-rate change (pp); lower is better"); ax.set_ylabel("Timely useful rate (%); higher is better")
    ax.axvline(0, color=INK, lw=0.9, ls=":")
    ax.text(0.8, ax.get_ylim()[0] + 4, "dotted line: measured 0.0 pp at light load", fontsize=6.5, color=MUTE)
    ax.grid(color="#eeeeee"); ax.set_axisbelow(True)
    save(fig, "fig-sim-tradeoff")


def all_figs():
    d = load()
    architecture(); timeline(); profiles(d); clockfig(d); loadfig(d); simfigs(d); tradeoff(d); constrained(d); paired(d); rtlines(d)


if __name__ == "__main__":
    all_figs()
