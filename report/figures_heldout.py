"""Figures for the held-out policy comparison and the policy-level fault runs. Numbers come from data-heldout.json."""
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle
import figures as F  # shared style and helpers

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "data-heldout.json").read_text(encoding="utf-8"))
A = D["arms"]
INK, MUTE = F.INK, F.MUTE
COL = {"B0": "#7f7f7f", "B1": "#D55E00", "B2": "#E69F00", "B3-A100": "#56B4E9", "B3-A200": "#0072B2", "B3-A400": "#003f6b",
       "B4": "#009E73", "B4-onnx": "#7fd1b5", "B5": "#CC79A7"}
ORDER = ["B0", "B1", "B2", "B3-A100", "B3-A200", "B3-A400", "B4", "B4-onnx", "B5"]
LAB = {"B3-A100": "B3 100", "B3-A200": "B3 200", "B3-A400": "B3 400", "B4-onnx": "B4-onnx"}


def lab(a):
    return LAB.get(a, a)


def tradeoff():
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.5), sharey=True)
    for ax, cond, title in zip(axs, ("MAIN", "HEAVY"), ("MAIN foreground (100 ms period, jittered)", "HEAVY foreground (50 ms period, steady)")):
        for a in ORDER:
            m = A[cond][a]
            x, y = m["p99_delta_ms"], m["timely_useful_rate_pp"]
            ax.errorbar(x["mean"], y["mean"], xerr=[[x["mean"] - x["min"]], [x["max"] - x["mean"]]],
                        yerr=[[y["mean"] - y["min"]], [y["max"] - y["mean"]]], fmt="o", ms=7, color=COL[a], ecolor=COL[a],
                        elinewidth=1, capsize=2, zorder=3)
            OFF = {("MAIN","B0"):(0.35,0.25,"left"),("MAIN","B1"):(0.4,-0.1,"left"),("MAIN","B2"):(0.45,0.15,"left"),
                   ("MAIN","B5"):(-0.45,-0.35,"right"),("MAIN","B4"):(0.4,-0.15,"left"),("MAIN","B3-A100"):(0.35,0.15,"left"),
                   ("MAIN","B3-A200"):(0.3,0.2,"left"),("MAIN","B3-A400"):(0.4,0.05,"left"),("MAIN","B4-onnx"):(-0.4,-0.35,"right"),
                   ("HEAVY","B0"):(0.35,0.25,"left"),("HEAVY","B1"):(0.4,-0.1,"left"),("HEAVY","B2"):(0.5,0.25,"left"),
                   ("HEAVY","B5"):(-0.5,-0.35,"right"),("HEAVY","B4"):(0.4,-0.2,"left"),("HEAVY","B3-A100"):(0.3,0.25,"left"),
                   ("HEAVY","B3-A200"):(-0.4,0.3,"right"),("HEAVY","B3-A400"):(0.4,0.1,"left"),("HEAVY","B4-onnx"):(0.4,-0.4,"left")}
            dx, dy, ha = OFF[(cond, a)]
            ax.text(x["mean"] + dx, y["mean"] + dy, lab(a), fontsize=7, ha=ha, color=COL[a] if a != "B4-onnx" else "#2a8d6e")
        ax.set_title(title, fontsize=8.5)
        ax.set_xlabel("Foreground p99 added by borrowing (ms)")
        ax.axvline(0, color=MUTE, lw=0.6, ls=":")
        ax.grid(alpha=0.25, lw=0.5)
        ax.set_xlim(-1.5, 17)
    axs[0].set_ylabel("Timely useful rate (% of 240 offers)")
    axs[0].annotate("better for the requester", xy=(0.3, 94.3), xytext=(5.5, 94.35), fontsize=7, color=MUTE, va="center",
                    arrowprops=dict(arrowstyle="->", color=MUTE, lw=0.8))
    axs[0].set_ylim(90.0, 94.8)
    F.save(fig, "fig-h-tradeoff")


def slack():
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.2), sharex=True)
    for ax, cond in zip(axs, ("MAIN", "HEAVY")):
        vals = [A[cond][a]["min_slack_treatment_ms"] for a in ORDER]
        y = np.arange(len(ORDER))[::-1]
        ax.barh(y, [v["mean"] for v in vals], color=[COL[a] for a in ORDER], height=0.65,
                xerr=[[v["mean"] - v["min"] for v in vals], [v["max"] - v["mean"] for v in vals]], error_kw=dict(lw=0.8, capsize=2, ecolor=INK))
        ax.set_yticks(y); ax.set_yticklabels([lab(a) for a in ORDER], fontsize=8)
        ax.axvline(A[cond]["B0"]["min_slack_treatment_ms"]["mean"], color=MUTE, lw=0.8, ls="--")
        ax.set_title(cond + " foreground", fontsize=8.5)
        for yi, v in zip(y, vals):
            ax.text(v["mean"] + 1.2, yi, f'{v["mean"]:.0f}', va="center", fontsize=7)
        ax.set_xlim(0, 60)
    fig.supxlabel("Smallest foreground slack before its 100 ms deadline (ms)", fontsize=8.5)
    fig.tight_layout()
    F.save(fig, "fig-h-slack")


def allowance():
    fig, axs = plt.subplots(1, 3, figsize=(7.4, 2.7))
    xs = [100, 200, 400]
    keys = [("admission_pct", "Helper decisions accepted (%)"), ("borrowed_ms_per_s", "Borrowed GPU time (ms per s)"),
            ("p99_delta_ms", "Foreground p99 added (ms)")]
    for ax, (k, yl) in zip(axs, keys):
        for cond, ls, mk in (("MAIN", "-", "o"), ("HEAVY", "--", "s")):
            ys = []
            for a in ("B3-A100", "B3-A200", "B3-A400"):
                v = A[cond][a][k]
                ys.append(v["mean"] if isinstance(v, dict) else v)
            ax.plot(xs, ys, ls=ls, marker=mk, color="#0072B2", label=cond, ms=5)
        ax.set_xticks(xs); ax.set_xlabel("B3 allowance (ms per 1000 ms)"); ax.set_ylabel(yl, fontsize=8)
        ax.grid(alpha=0.25, lw=0.5); ax.set_ylim(bottom=0)
    axs[0].legend(fontsize=7, frameon=False, loc="upper left")
    fig.tight_layout()
    F.save(fig, "fig-h-allowance")


def b4admit():
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.0), gridspec_kw={"width_ratios": [1, 1.25]})
    ax = axs[0]
    rows = []
    for p in D["predicted_vs_measured"]:
        rows.append((f'{p["condition"]}\n{p["arm"]}', p["predicted_replay_fraction"] * 100, np.mean(p["measured_admission_fraction_per_block"]) * 100))
    x = np.arange(len(rows)); w = 0.38
    ax.bar(x - w / 2, [r[1] for r in rows], w, color="#bbbbbb", label="replay prediction (upper bound)")
    ax.bar(x + w / 2, [r[2] for r in rows], w, color="#009E73", label="measured on the boards")
    for xi, r in zip(x, rows):
        ax.text(xi + w / 2, r[2] + 1.5, f"{r[2]:.0f}", ha="center", fontsize=7)
        ax.text(xi - w / 2, r[1] + 1.5, f"{r[1]:.0f}", ha="center", fontsize=7, color=MUTE)
    ax.set_xticks(x); ax.set_xticklabels([r[0] for r in rows], fontsize=7.5)
    ax.set_ylabel("Helper decisions accepted (%)"); ax.set_ylim(0, 105)
    ax.legend(fontsize=6.8, frameon=False, loc="upper left", bbox_to_anchor=(0, 1.02))
    ax = axs[1]
    ax.set_xlim(-5, 255); ax.set_ylim(0, 3.2); ax.axis("off")
    ax.text(125, 3.05, "HEAVY: one 250 ms cycle, one start anchor", ha="center", fontsize=8, fontweight="bold")
    # foreground: releases every 50 ms, each busy for about 25-47 ms
    for r in range(0, 250, 50):
        ax.add_patch(Rectangle((r, 1.75), 28, 0.5, fc="#7B2D26", ec="none", alpha=0.9))
        ax.plot([r, r], [1.65, 2.35], color=INK, lw=0.8)
    ax.text(-4, 2.0, "foreground\n(runs ~28 ms\nper release)", ha="right", va="center", fontsize=6.5)
    ax.text(125, 2.5, "foreground releases every 50 ms", ha="center", fontsize=7, color=MUTE)
    # borrowed requests: burst pair at 0 and 10 ms after the anchor each 250 ms
    for t in (3, 13):
        ax.plot([t, t], [0.55, 1.25], color="#0072B2", lw=2)
        ax.plot(t, 1.25, "v", color="#0072B2", ms=5)
    ax.text(46, 0.75, "borrowed burst pair arrives\n2-16 ms after a release,\nwhile the foreground is busy", ha="left", va="center", fontsize=6.8, color="#0072B2")
    ax.text(-4, 0.85, "requests", ha="right", va="center", fontsize=6.5)
    ax.add_patch(Rectangle((0, 0.35), 40, 1.9, fc="none", ec="#D55E00", lw=1, ls="--"))
    ax.text(250, 0.2, "the guard sees a busy foreground every time", ha="right", fontsize=6.8, color="#D55E00")
    ax.set_xlabel("")
    F.save(fig, "fig-h-b4admit")


def coldstart():
    cs = D["cold_start"]
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 2.9), gridspec_kw={"width_ratios": [1.2, 1]})
    ax = axs[0]
    idx = list(range(0, 21))
    vals = [cs["lost_by_offer_index"].get(str(i), 0) for i in idx]
    ax.bar(idx, vals, color=["#D55E00" if i < 6 else "#E69F00" for i in idx], width=0.75)
    later = sum(v for k, v in cs["lost_by_offer_index"].items() if int(k) > 20)
    ax.text(20.4, max(vals) * 0.9, f"{later} later\nin the\narm", fontsize=7, ha="right", color=MUTE)
    ax.set_xlabel("Offer index within an arm"); ax.set_ylabel("Requests not committed in time\n(54 borrowing arms)")
    ax.set_xticks(range(0, 21, 2)); ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.set_title("Almost all losses fall on the first offers", fontsize=8.5)
    ax = axs[1]
    lat = cs["b1_latency_ms_by_offer_index"]
    ks = sorted(int(k) for k in lat)
    ax.plot(ks, [lat[str(k)] for k in ks], "o-", color="#D55E00", ms=4)
    ax.axhline(250, color=MUTE, ls="--", lw=0.8); ax.text(11, 238, "250 ms deadline", fontsize=7, ha="right", color=MUTE, va="top")
    ax.set_xlabel("Offer index (B1, median of 6 arms)"); ax.set_ylabel("Response time (ms)")
    ax.set_title("Helper's first inference blocks its worker", fontsize=8.5)
    ax.grid(alpha=0.25, lw=0.5)
    fig.tight_layout()
    F.save(fig, "fig-h-cold")


def faults():
    cases = ["NOM", "OVL", "UNA", "DIS", "TMO", "EXP"]
    names = {"NOM": "no fault", "OVL": "overload", "UNA": "unavailable", "DIS": "disconnect", "TMO": "timeout\n(blackhole)", "EXP": "late reply\n(expiry)"}
    pols = [("B1", "B1 remote only\n(no fallback)"), ("B5", "B5 remote first,\nTiny fallback"), ("seq-nano", "Sequential Nano\nfallback"),
            ("par-nano-wr", "Parallel local +\nremote (Nano)")]
    z = np.full((len(pols), len(cases)), np.nan)
    txt = [["" for _ in cases] for _ in pols]
    for r in D["e4"]:
        if r["policy"] in dict(pols) or r["policy"] == "par-nano":
            pn = r["policy"]
            if pn not in dict(pols):
                continue
            i, j = [p[0] for p in pols].index(pn), cases.index(r["case"])
            z[i, j] = r["useful_pct"]; txt[i][j] = f'{r["useful_pct"]:.0f}'
    for (i, p) in enumerate(pols):
        for j, c in enumerate(cases):
            if np.isnan(z[i, j]):
                txt[i][j] = "excl." if p[0] == "B5" and c in ("UNA", "TMO") else "n/a"
    fig, ax = plt.subplots(figsize=(7.2, 2.9))
    cm = plt.get_cmap("YlGnBu")
    ax.imshow(np.nan_to_num(z, nan=0), cmap=cm, vmin=0, vmax=100, aspect="auto")
    for i in range(len(pols)):
        for j in range(len(cases)):
            v = z[i, j]
            if not np.isnan(v):
                ax.text(j, i, txt[i][j], ha="center", va="center", fontsize=9, fontweight="bold", color="white" if v > 55 else INK)
    for i in range(len(pols)):
        for j in range(len(cases)):
            if np.isnan(z[i, j]):
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc="#eeeeee", ec="none", zorder=0.5))
                ax.text(j, i, txt[i][j], ha="center", va="center", fontsize=8, color=MUTE)
    ax.set_xticks(range(len(cases))); ax.set_xticklabels([names[c] for c in cases], fontsize=7.5)
    ax.set_yticks(range(len(pols))); ax.set_yticklabels([p[1] for p in pols], fontsize=7.5)
    ax.xaxis.tick_top()
    for s in ax.spines.values():
        s.set_visible(False)
    F.save(fig, "fig-h-faults")


def race():
    fig, ax = plt.subplots(figsize=(7.2, 2.5))
    ax.set_xlim(-5, 125); ax.set_ylim(0, 4); ax.axis("off")
    ax.plot([0, 120], [3.2, 3.2], color=INK, lw=1, zorder=0)
    ax.text(-2, 3.2, "Pi", ha="right", va="center", fontsize=8, fontweight="bold")
    ax.plot([0, 120], [1.2, 1.2], color=INK, lw=1, zorder=0)
    ax.text(-2, 1.2, "Jetson", ha="right", va="center", fontsize=8, fontweight="bold")
    ax.add_patch(Rectangle((0, 2.95), 102.8, 0.5, fc="#cfe3f3", ec="#0072B2", zorder=2))
    ax.text(51, 3.2, "remote call, client timeout 102.8 ms", ha="center", va="center", fontsize=7.2, zorder=3)
    ax.add_patch(Rectangle((2, 0.95), 50, 0.5, fc="#eeeeee", ec=MUTE, zorder=2))
    ax.text(27, 1.2, "first request (served)", ha="center", va="center", fontsize=7)
    ax.add_patch(Rectangle((52, 0.95), 48.5, 0.5, fc="#f6dcb8", ec="#E69F00", zorder=2))
    ax.text(76, 1.2, "second: waits 46-55, serves 45-53", ha="center", va="center", fontsize=7)
    ax.plot([102.8, 102.8], [0.6, 3.9], color="#D55E00", lw=1.4, ls="--")
    ax.text(103.6, 3.75, "deadline\nboundary", fontsize=7, color="#D55E00", va="top")
    ax.annotate("reply written\n0.1 ms before to 0.7 ms after", xy=(102, 1.0), xytext=(86, 0.1), fontsize=7, ha="center", color=INK,
                arrowprops=dict(arrowstyle="->", lw=0.8, color=MUTE))
    ax.annotate("client gives up at\n~104.5-105.4 ms", xy=(103, 2.95), xytext=(113, 2.2), fontsize=7, ha="center", color=INK,
                arrowprops=dict(arrowstyle="->", lw=0.8, color=MUTE))
    ax.set_title("Time after the request's release on each board (ms): a reply that lands on the deadline", fontsize=8, loc="left")
    F.save(fig, "fig-h-race")


def budget():
    fig, ax = plt.subplots(figsize=(7.2, 1.9))
    ax.set_xlim(-5, 262); ax.set_ylim(0, 3); ax.axis("off")
    segs = [(0, 102.8, "#cfe3f3", "#0072B2", "remote attempt\n(caller waits at most 102.8 ms)"),
            (102.8, 147.2, "#f6dcb8", "#E69F00", "reserve for a local fallback: 147 ms\n(121 local + 1 validation + 25 hand-off)")]
    for x, w, fc, ec, t in segs:
        ax.add_patch(Rectangle((x, 1.2), w, 0.8, fc=fc, ec=ec, lw=1.2))
        ax.text(x + w / 2, 1.6, t, ha="center", va="center", fontsize=7.2)
    ax.plot([0, 0], [0.9, 2.3], color=INK); ax.plot([250, 250], [0.9, 2.3], color="#D55E00", lw=2)
    ax.text(0, 0.65, "R: request released", ha="center", fontsize=7.5)
    ax.text(250, 0.65, "C = min(deadline, freshness) = 250 ms\ncommit strictly before C", ha="right", fontsize=7.5, color="#D55E00")
    ax.text(125, 2.55, "Sequential fallback in the held-out comparison (B2, B5): the local result must still fit", ha="center", fontsize=8, fontweight="bold")
    F.save(fig, "fig-h-budget")


def all_figs():
    tradeoff(); slack(); allowance(); b4admit(); coldstart(); faults(); race(); budget()


if __name__ == "__main__":
    all_figs()
    print("ok")
