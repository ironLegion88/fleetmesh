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
    fig, axs = plt.subplots(1, 2, figsize=(9.4, 4.6), sharey=True)
    OFF = {("MAIN","B0"):(1.2,0.45),("MAIN","B1"):(1.4,-0.55),("MAIN","B2"):(2.3,0.55),("MAIN","B5"):(-0.5,-1.15),("MAIN","B4"):(1.3,-0.35),
           ("MAIN","B3-A100"):(-0.3,0.5),("MAIN","B3-A200"):(-1.6,0.6),("MAIN","B3-A400"):(2.4,0.35),("MAIN","B4-onnx"):(-3.2,-0.6),
           ("HEAVY","B0"):(1.2,0.45),("HEAVY","B1"):(1.4,-0.45),("HEAVY","B2"):(2.4,0.65),("HEAVY","B5"):(-1.0,-0.95),("HEAVY","B4"):(1.4,-0.45),
           ("HEAVY","B3-A100"):(-0.5,0.6),("HEAVY","B3-A200"):(-1.6,0.7),("HEAVY","B3-A400"):(2.3,0.35),("HEAVY","B4-onnx"):(2.2,-0.75)}
    for ax, cond, title in zip(axs, ("MAIN", "HEAVY"), ("MAIN foreground (100 ms period, jittered)", "HEAVY foreground (50 ms period, steady)")):
        for a in ORDER:
            m = A[cond][a]
            x, y = m["p99_delta_ms"], m["timely_useful_rate_pp"]
            ax.errorbar(x["mean"], y["mean"], xerr=[[x["mean"] - x["min"]], [x["max"] - x["mean"]]],
                        yerr=[[y["mean"] - y["min"]], [y["max"] - y["mean"]]], fmt="o", ms=9, color=COL[a], ecolor=COL[a],
                        elinewidth=1.1, capsize=2.5, zorder=3)
            ox, oy = OFF[(cond, a)]
            tx, ty = x["mean"] + ox, y["mean"] + oy * 0.5
            ax.annotate(lab(a), xy=(x["mean"], y["mean"]), xytext=(tx, ty), fontsize=9.5, ha="center", va="center",
                        color=COL[a] if a != "B4-onnx" else "#2a8d6e", fontweight="bold",
                        arrowprops=dict(arrowstyle="-", lw=0.6, color=COL[a], shrinkA=0, shrinkB=5))
        ax.set_title(title, fontsize=10.5)
        ax.set_xlabel("Foreground p99 added by borrowing (ms)", fontsize=10)
        ax.axvline(0, color=MUTE, lw=0.6, ls=":")
        ax.grid(alpha=0.25, lw=0.5)
        ax.set_xlim(-2.5, 18); ax.set_ylim(89.6, 95.2)
        ax.tick_params(labelsize=9.5)
    axs[0].set_ylabel("Timely useful rate (% of 240 offers)", fontsize=10)
    axs[0].text(0.02, 0.97, "bars: min to max over three blocks", transform=axs[0].transAxes, fontsize=8.5, color=MUTE, va="top")
    axs[1].text(0.98, 0.97, "up and to the left is better", transform=axs[1].transAxes, fontsize=8.5, color=MUTE, va="top", ha="right")
    fig.tight_layout()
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
    fig, axs = plt.subplots(1, 3, figsize=(9.0, 3.1))
    xs = [100, 200, 400]
    keys = [("admission_pct", "Helper decisions accepted (%)"), ("borrowed_ms_per_s", "Borrowed service time (ms per s)"),
            ("p99_delta_ms", "Foreground p99 added (ms)")]
    for ax, (k, yl) in zip(axs, keys):
        for cond, ls, mk in (("MAIN", "-", "o"), ("HEAVY", "--", "s")):
            ys = []
            for a in ("B3-A100", "B3-A200", "B3-A400"):
                v = A[cond][a][k]
                ys.append(v["mean"] if isinstance(v, dict) else v)
            ax.plot(xs, ys, ls=ls, marker=mk, color="#0072B2", label=cond, ms=6, lw=1.6, mfc="#0072B2" if cond == "MAIN" else "white")
        ax.set_xticks(xs); ax.set_xlabel("B3 allowance (ms per 1000 ms)", fontsize=9.5); ax.set_ylabel(yl, fontsize=9.5)
        ax.grid(alpha=0.25, lw=0.5); ax.set_ylim(bottom=0); ax.tick_params(labelsize=9)
    axs[0].legend(fontsize=9, frameon=False, loc="upper left")
    axs[2].text(0.97, 0.06, "penalty begins to saturate", transform=axs[2].transAxes, ha="right", fontsize=8.5, color=MUTE)
    fig.tight_layout()
    F.save(fig, "fig-h-allowance")


def b4admit():
    fig, axs = plt.subplots(1, 2, figsize=(9.6, 4.0), gridspec_kw={"width_ratios": [1, 1.35]})
    ax = axs[0]
    rows = []
    for p in D["predicted_vs_measured"]:
        rows.append((p["condition"] + chr(10) + p["arm"], p["predicted_replay_fraction"] * 100, np.mean(p["measured_admission_fraction_per_block"]) * 100))
    x = np.arange(len(rows)); w = 0.38
    ax.bar(x - w / 2, [r[1] for r in rows], w, color="#bbbbbb", hatch="//", edgecolor="#888888", label="replay prediction")
    ax.bar(x + w / 2, [r[2] for r in rows], w, color="#009E73", label="measured")
    for xi, r in zip(x, rows):
        ax.text(xi + w / 2, r[2] + 1.5, f"{r[2]:.0f}", ha="center", fontsize=9)
        ax.text(xi - w / 2, r[1] + 1.5, f"{r[1]:.0f}", ha="center", fontsize=9, color=MUTE)
    ax.set_xticks(x); ax.set_xticklabels([r[0] for r in rows], fontsize=9)
    ax.set_ylabel("Helper decisions accepted (%)", fontsize=10); ax.set_ylim(0, 122)
    ax.legend(fontsize=8.5, frameon=False, loc="upper left", ncol=2)
    ax.annotate("363 of 363" + chr(10) + "refused", xy=(2 + w / 2, 2), xytext=(1.55, 58), fontsize=9, color="#D55E00", fontweight="bold",
                arrowprops=dict(arrowstyle="->", color="#D55E00"))
    ax = axs[1]
    ax.set_xlim(-30, 262); ax.set_ylim(0, 4.2); ax.axis("off")
    ax.text(116, 4.05, "HEAVY: one 250 ms cycle, one shared start anchor", ha="center", fontsize=9.5, fontweight="bold")
    for r in range(0, 250, 50):
        ax.add_patch(Rectangle((r, 2.55), 28, 0.6, fc="#7B2D26", ec="none"))
        ax.plot([r, r], [2.4, 3.3], color=INK, lw=1.2)
        ax.text(r, 3.4, str(r), ha="center", fontsize=8, color=MUTE)
    ax.plot([250, 250], [2.4, 3.3], color=INK, lw=1.2); ax.text(250, 3.4, "250", ha="center", fontsize=8, color=MUTE)
    ax.text(-4, 2.85, "foreground" + chr(10) + "releases" + chr(10) + "every 50 ms", ha="right", va="center", fontsize=8.5)
    for t in (3, 13):
        ax.annotate("", xy=(t, 2.45), xytext=(t, 1.2), arrowprops=dict(arrowstyle="-|>", color="#0072B2", lw=2))
    ax.text(-4, 1.7, "borrowed burst" + chr(10) + "every 250 ms", ha="right", va="center", fontsize=8.5, color="#0072B2")
    ax.annotate("", xy=(0, 1.0), xytext=(16, 1.0), arrowprops=dict(arrowstyle="<->", color="#D55E00", lw=1.2))
    ax.text(22, 1.0, "arrives 2-16 ms after a release", ha="left", fontsize=9, color="#D55E00", va="center")
    ax.text(250, 0.05, "foreground busy at every arrival; replay assumed" + chr(10) + "arrivals spread evenly across the cycle", ha="right", va="bottom", fontsize=8.5, color=MUTE)
    F.save(fig, "fig-h-b4admit")


def coldstart():
    cs = D["cold_start"]
    fig, axs = plt.subplots(1, 2, figsize=(9.0, 3.5), gridspec_kw={"width_ratios": [1.2, 1]})
    ax = axs[0]
    idx = list(range(0, 21))
    vals = [cs["lost_by_offer_index"].get(str(i), 0) for i in idx]
    ax.bar(idx, vals, color=["#D55E00" if i < 6 else "#E69F00" for i in idx], width=0.75)
    ax.axvspan(-0.5, 5.5, color="#D55E00", alpha=0.08)
    ax.text(2.5, max(vals) * 0.98, "offers 0-5:" + chr(10) + str(sum(vals[:6])) + " losses", ha="center", va="top", fontsize=8.5, color="#a84300")
    later = sum(v for k, v in cs["lost_by_offer_index"].items() if int(k) > 20)
    ax.text(20.4, max(vals) * 0.8, str(later) + " more beyond" + chr(10) + "offer 20" + chr(10) + "(offers 47, 75)", fontsize=8, ha="right", color=MUTE)
    ax.set_xlabel("Offer index within an arm", fontsize=9.5); ax.set_ylabel("Requests not committed in time", fontsize=9.5)
    ax.set_xticks(range(0, 21, 2)); ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.set_title("Losses by offer index (" + str(cs["lost_total"]) + " in 54 policy-treatment arms)", fontsize=9.5)
    ax = axs[1]
    lat = cs["b1_latency_ms_by_offer_index"]
    ks = sorted(int(k) for k in lat)
    ax.axvspan(-0.5, 5.5, color="#D55E00", alpha=0.08)
    ax.text(2.5, 120, "initialization" + chr(10) + "interval", ha="center", fontsize=8.5, color="#a84300")
    ax.plot(ks, [lat[str(k)] for k in ks], "o-", color="#D55E00", ms=4.5)
    ax.axhline(250, color=INK, ls="--", lw=1.0); ax.text(11.4, 238, "250 ms deadline", fontsize=8.5, ha="right", color=INK, va="top")
    ax.set_xlabel("Offer index (B1, median over its 6 arms)", fontsize=9.5); ax.set_ylabel("Response time (ms)", fontsize=9.5)
    ax.set_title("B1 offers 0-5 wait on the helper's first inference", fontsize=9.5)
    ax.grid(alpha=0.25, lw=0.5)
    fig.tight_layout()
    F.save(fig, "fig-h-cold")


def faults():
    cases = ["NOM", "OVL", "UNA", "DIS", "TMO", "EXP"]
    names = {"NOM": "no fault", "OVL": "overload", "UNA": "unavailable", "DIS": "disconnect", "TMO": "timeout" + chr(10) + "(blackhole)", "EXP": "late reply" + chr(10) + "(expiry)"}
    pols = [("B1", "B1 remote only" + chr(10) + "(no fallback)"), ("B5", "B5 remote first," + chr(10) + "Tiny fallback"), ("seq-nano", "Sequential Nano" + chr(10) + "fallback"),
            ("par-nano-wr", "Parallel local +" + chr(10) + "remote (Nano)")]
    z = np.full((len(pols), len(cases)), np.nan)
    for r in D["e4"]:
        pn = r["policy"]
        if pn in dict(pols):
            z[[p[0] for p in pols].index(pn), cases.index(r["case"])] = r["useful_pct"]
    fig, ax = plt.subplots(figsize=(8.6, 3.9))
    cm = plt.get_cmap("YlGnBu")
    ax.set_xlim(-0.5, len(cases) - 0.5); ax.set_ylim(len(pols) - 0.5, -0.5)
    for i, p in enumerate(pols):
        for j, c in enumerate(cases):
            v = z[i, j]
            if not np.isnan(v):
                if v == 0:
                    ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc="#fff7d6", ec="#b08900", lw=1.6))
                    ax.text(j, i, "0", ha="center", va="center", fontsize=12, fontweight="bold", color=INK)
                else:
                    ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc=cm(0.15 + 0.85 * v / 100), ec="white", lw=1.5))
                    ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=12, fontweight="bold", color="white" if v > 55 else INK)
            elif p[0] == "B5" and c in ("UNA", "TMO"):
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc="#d9d9d9", ec="#777777", lw=1.0, hatch="xx"))
                ax.text(j, i, "excluded", ha="center", va="center", fontsize=9.5, fontweight="bold", color="#444444", bbox=dict(fc="#d9d9d9", ec="none", pad=1.5))
            else:
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fc="white", ec="#888888", lw=1.0, ls=(0, (3, 2))))
                ax.text(j, i, "no baseline", ha="center", va="center", fontsize=9, color="#777777")
    ax.set_xticks(range(len(cases))); ax.set_xticklabels([names[c] for c in cases], fontsize=9.5)
    ax.set_yticks(range(len(pols))); ax.set_yticklabels([p[1] for p in pols], fontsize=9.5)
    ax.xaxis.tick_top(); ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    from matplotlib.patches import Patch
    leg = [Patch(fc=cm(0.7), ec="white", label="measured useful rate (%)"), Patch(fc="#fff7d6", ec="#b08900", label="measured zero"),
           Patch(fc="#d9d9d9", ec="#777777", hatch="xx", label="excluded by the checker"), Patch(fc="white", ec="#888888", ls="--", label="no baseline in the design")]
    ax.legend(handles=leg, loc="upper center", bbox_to_anchor=(0.5, -0.03), ncol=4, fontsize=8.5, frameon=False)
    fig.subplots_adjust(bottom=0.2)
    fig.text(0.5, 0.02, "Timely useful rate, percent of 240 offers; one arm per cell; 22 planned cells, 20 accepted, 2 excluded", ha="center", fontsize=8.5, color=MUTE)
    F.save(fig, "fig-h-faults")


def race():
    fig, axs = plt.subplots(2, 1, figsize=(9.0, 4.0))
    ax = axs[0]
    ax.set_xlim(-8, 125); ax.set_ylim(0, 2); ax.axis("off")
    ax.text(-6, 1.5, "Pi clock: ms since the request's release", fontsize=9.5, fontweight="bold", va="center")
    ax.plot([0, 120], [0.7, 0.7], color=INK, lw=1, zorder=0)
    ax.add_patch(Rectangle((0, 0.45), 102.8, 0.5, fc="#cfe3f3", ec="#0072B2", zorder=2))
    ax.text(51, 0.7, "remote call, client timeout 102.8 ms", ha="center", va="center", fontsize=9, zorder=3)
    ax.plot([102.8, 102.8], [0.25, 1.15], color="#D55E00", lw=1.6, ls="--")
    ax.text(104, 1.05, "client deadline;" + chr(10) + "gives up at 104.5-105.4", fontsize=8.5, color="#D55E00", va="center")
    ax = axs[1]
    ax.set_xlim(-8, 125); ax.set_ylim(0, 2); ax.axis("off")
    ax.text(-6, 1.5, "Jetson clock: ms since the request's admission", fontsize=9.5, fontweight="bold", va="center")
    ax.plot([0, 120], [0.7, 0.7], color=INK, lw=1, zorder=0)
    ax.add_patch(Rectangle((0, 0.45), 50, 0.5, fc="#eeeeee", ec=MUTE, zorder=2))
    ax.text(25, 0.7, "waits 46-55 ms", ha="center", va="center", fontsize=9, zorder=3)
    ax.add_patch(Rectangle((50, 0.45), 50.6, 0.5, fc="#f6dcb8", ec="#E69F00", zorder=2))
    ax.text(75, 0.7, "serves 45-53 ms", ha="center", va="center", fontsize=9, zorder=3)
    ax.plot([101.3, 101.3], [0.25, 1.15], color="#D55E00", lw=1.6, ls="--")
    ax.text(103, 1.05, "helper waiter deadline" + chr(10) + "about 100.6-102.0; reply written" + chr(10) + "0.13 ms before to 0.72 ms after", fontsize=8.5, color="#D55E00", va="center")
    fig.text(0.5, 0.01, "Separate host-relative timelines, not aligned to each other. The pattern is consistent with a deadline-boundary race.", ha="center", fontsize=8.5, color=MUTE)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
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
