"""
All of the project's charts live here, separated from the computation. Each function asks a model
module for numbers and draws them; nothing is calculated here that a module does not already own,
and every annotation is computed from the live results (no hard-coded figures that could drift).

    python -m src.visualisation             # all charts, base-case path count
    python -m src.visualisation --n=10000   # quick, fewer paths
    python -m src.visualisation --final     # production quality (N_PATHS_FINAL)
"""

from __future__ import annotations

import sys
import time

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from scipy import stats  # noqa: E402

from config import parameters as P  # noqa: E402
from src import price_simulator as ps  # noqa: E402
from src import generation_model as gm  # noqa: E402
from src import financial_model as fm  # noqa: E402
from src import lsm_engine as lsm  # noqa: E402
from src import sensitivity as sens  # noqa: E402
from src import lcoe  # noqa: E402

BN, M = 1e9, 1e6
BLUE, GREEN, RED, DARK, ORANGE = "#1f77b4", "#2ca02c", "#d62728", "#08519c", "#ff7f0e"
money = fm.money


def _save(fig, name):
    path = P.CHARTS_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def _box(ax, text, xy=(0.97, 0.03), ha="right", va="bottom"):
    ax.text(*xy, text, transform=ax.transAxes, fontsize=8.5, ha=ha, va=va,
            bbox=dict(boxstyle="round,pad=0.4", fc="#fff7e6", ec="0.7", alpha=0.95))


def _year(date: pd.Timestamp) -> float:
    return date.year + float(ps.fractional_year(pd.Series([date]))[0])


def _value_bars(ax, bars, scale, **text):
    """Bars from zero, each labelled with its value."""
    for i, (_, value, colour) in enumerate(bars):
        ax.bar(i, value / scale, color=colour, width=0.6, alpha=0.9)
        ax.text(i, value / scale, money(value), ha="center", va="bottom" if value >= 0 else "top",
                fontsize=9.5, fontweight="bold", **text)
    ax.axhline(0, color="0.3", lw=1)
    ax.set_xticks(range(len(bars)))
    ax.set_xticklabels([b[0] for b in bars], fontsize=8.5)
    ax.grid(True, axis="y", alpha=0.25)


# --------------------------------------------------------------------------------------------
def chart_price_fan(n_paths):
    paths = ps.simulate_price_paths(n_paths=n_paths)
    pct = paths.percentiles()
    x = paths.calendar_year
    prm = paths.params

    hist = pd.read_csv(P.PRICE_DAILY_CSV, parse_dates=["date"])
    hist["yf"] = hist["date"].dt.year + ps.fractional_year(hist["date"])
    ym = (hist["date"].dt.year * 12 + hist["date"].dt.month).to_numpy()
    _, inv = np.unique(ym, return_inverse=True)
    monthly = pd.DataFrame({"yf": np.bincount(inv, weights=hist["yf"]) / np.bincount(inv),
                            "p": np.bincount(inv, weights=hist["price_real_gbp_per_mwh"]) / np.bincount(inv)})

    start = pd.Timestamp(P.SIM_START_DATE)
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.axvspan(_year(pd.Timestamp(P.PRICE_HISTORY_START)), _year(start), color="0.88",
               label="Months the price model is fitted to")
    ax.plot(monthly["yf"], monthly["p"], color="0.25", lw=1.4, label="Monthly average price")
    ax.fill_between(x, pct[10], pct[90], color=BLUE, alpha=0.22, label="Simulated range, P10 to P90")
    ax.plot(x, pct[50], color=BLUE, lw=2.2, label="Simulated median, P50")
    ax.axvline(_year(start), color="grey", ls=":", lw=1.2, label=f"Simulation starts, {start:%B %Y}")
    ax.axvline(x[P.CONSTRUCTION_YEARS] - 0.5, color="grey", ls="--", lw=1.0,
               label="First power for a farm committed now")

    top = 2.0 * float(pct[90].max())   # scaled to the simulation; the crisis peak is labelled
    ax.set_ylim(0, top)
    peak = monthly.loc[monthly["p"].idxmax()]
    if peak["p"] > top:
        ax.annotate(f"{int(peak['yf'])} gas crisis peak,\n£{peak['p']:.0f}/MWh, off the scale",
                    xy=(peak["yf"], top), xytext=(peak["yf"] + 1.4, top * 0.88), ha="left",
                    va="center", fontsize=8.5, color="0.25",
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85),
                    arrowprops=dict(arrowstyle="->", color="0.4", relpos=(0.0, 0.5)))
    _box(ax, f"The simulated range widens from £{pct[10][0]:.0f}–£{pct[90][0]:.0f}/MWh in year 1\n"
             f"to £{pct[10][-1]:.0f}–£{pct[90][-1]:.0f}/MWh in year {len(x)}. Short swings fade "
             f"halfway\nin {prm['half_life_days']:.0f} days; the long-run level moves about "
             f"{prm['sigma_long']:.0%} a year.", xy=(0.98, 0.97), ha="right", va="top")
    ax.set_title(f"Wholesale electricity price: history and {paths.annual_prices.shape[0]:,} "
                 f"simulated futures")
    ax.set_xlabel("Year"); ax.set_ylabel("Price (£/MWh, 2024 pounds)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=3, fontsize=9, frameon=False)
    ax.grid(True, alpha=0.25)
    return _save(fig, "chart1_price_fan.png")


def chart_generation(n_paths):
    gp = gm.simulate_generation(n_paths=n_paths)
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(13, 5.2))

    cf0 = gp.capacity_factor[:, 0]
    axL.hist(cf0, bins=60, density=True, color=BLUE, alpha=0.35,
             label=f"Simulated, {cf0.size:,} futures")
    grid = np.linspace(cf0.min() - 0.02, cf0.max() + 0.02, 400)
    axL.plot(grid, stats.beta.pdf(grid, gp.alpha, gp.beta), color=BLUE, lw=2,
             label="Fitted Beta distribution")
    axL.axvline(gp.mean, color=RED, lw=2, label=f"Average {gp.mean:.3f}")
    axL.set_xlabel("Capacity factor, the share of maximum output"); axL.set_ylabel("Density")
    axL.set_title(f"One year's capacity factor: average {gp.mean:.3f}, typical swing ±{gp.sd:.3f}")
    axL.legend(fontsize=8.5); axL.grid(True, alpha=0.25)

    twh = gp.generation_mwh / 1e6
    pct = gp.percentiles(twh)
    axR.fill_between(gp.calendar_year, pct[10], pct[90], color=GREEN, alpha=0.22, label="P10 to P90")
    axR.plot(gp.calendar_year, pct[50], color=GREEN, lw=2, label="Median")
    axR.axhline(twh.mean(), color="0.4", ls=":", lw=1.2, label=f"Lifetime average {twh.mean():.2f} TWh")
    axR.set_xlabel("Year"); axR.set_ylabel("Output (TWh a year)"); axR.set_ylim(0, None)
    axR.set_title(f"Output falls {P.DEGRADATION_RATE:.1%} a year as the turbines wear")
    axR.legend(loc="lower left", fontsize=8.5); axR.grid(True, alpha=0.25)
    fig.suptitle(f"How much the {P.CAPACITY_MW:,.0f} MW farm generates", fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    return _save(fig, "chart_generation.png")


def chart_npv(n_paths):
    res, _, _ = fm.run(n_paths=n_paths)
    s = res.summary()
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(13.5, 5.4))

    axL.hist(res.npv / BN, bins=70, color=BLUE, alpha=0.45)
    for q, lab, ls in [(s["p10"], "P10", ":"), (s["p50"], "Median", "--"), (s["p90"], "P90", ":")]:
        axL.axvline(q / BN, color=DARK, lw=1.6, ls=ls, label=f"{lab} {money(q)}")
    axL.axvline(0, color=RED, lw=2, label="Break-even")
    axL.set_xlabel("NPV (£bn, 2024 pounds)"); axL.set_ylabel("Number of futures")
    axL.set_title(f"{s['prob_negative']:.0%} of the {res.npv.size:,} futures lose money")
    axL.legend(fontsize=8.5); axL.grid(True, alpha=0.25)

    pieces = [("Build cost", -res.pv_capex), ("Profit in\nCfD years", res.pv_cfd.mean()),
              ("Profit in\nmerchant years", res.pv_merchant.mean()),
              ("Decom-\nmissioning", -res.pv_decom)]
    running = 0.0
    for i, (_, v) in enumerate(pieces):
        low, high = min(running, running + v), max(running, running + v)
        axR.bar(i, (high - low) / BN, bottom=low / BN, color=GREEN if v >= 0 else RED, width=0.6,
                alpha=0.85)
        axR.text(i, (high if v >= 0 else low) / BN, money(v), ha="center",
                 va="bottom" if v >= 0 else "top", fontsize=9)
        running += v
    axR.bar(len(pieces), running / BN, color=DARK, width=0.6, alpha=0.9)
    axR.text(len(pieces), max(running, 0.0) / BN, money(running), ha="center", va="bottom",
             fontsize=9.5, fontweight="bold")
    axR.axhline(0, color="0.3", lw=1)
    axR.set_ylim(-1.12 * res.pv_capex / BN, 0.3)
    axR.set_xticks(range(len(pieces) + 1))
    axR.set_xticklabels([p[0] for p in pieces] + ["NPV"], fontsize=8.5)
    axR.set_ylabel("£bn, 2024 pounds"); axR.set_title("Average value today, piece by piece")
    axR.grid(True, axis="y", alpha=0.25)
    fig.suptitle(f"The farm's net present value (NPV) if built now, discounted at {P.WACC:.1%}",
                 fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return _save(fig, "chart2_npv.png")


def _per_mw_year(k):
    return f"£{round(k * 10) * 100:,}"


# How the chart words each sensitivity input: name, how to write its values, and the unit.
LEVER_TEXT = {
    "CfD strike (£/MWh)": ("CfD strike price", lambda v: f"£{v:.2f}".replace(".00", ""), "/MWh"),
    "WACC": ("Discount rate (WACC)", lambda v: f"{v:.2%}".replace(".00", ""), ""),
    "Grid charge TNUoS (k£/MW/yr)": ("Grid charge (TNUoS)", _per_mw_year, "/MW/yr"),
    "Capacity factor": ("Capacity factor", lambda v: f"{v:.3f}", ""),
    "CAPEX (£/kW)": ("Build cost (CAPEX)", lambda v: f"£{v:,.0f}", "/kW"),
    "O&M + insurance (k£/MW/yr)": ("O&M + insurance", _per_mw_year, "/MW/yr"),
    "Merchant capture": ("Merchant capture factor", lambda v: f"{v:.2f}", ""),
}


def chart_sensitivity(n_paths):
    base, levers = sens.compute(n_paths=n_paths)
    fig, ax = plt.subplots(figsize=(11, 6.4))
    labels = []
    for i, lv in enumerate(levers):
        name, fmt, unit = LEVER_TEXT[lv.label]
        labels.append(f"{name}\n{fmt(lv.low)} to {fmt(lv.high)}{unit}")
        for npv, colour, end in ((lv.npv_low, ORANGE, "low"), (lv.npv_high, BLUE, "high")):
            ax.barh(i, (npv - base) / BN, left=base / BN, color=colour, alpha=0.8, height=0.6,
                    label=f"Input at the {end} end of its range" if i == 0 else None)
        if lv.breakeven is not None:
            be = f"{lv.breakeven:.3f}" if lv.label == "Merchant capture" else fmt(lv.breakeven)
            ax.text(max(lv.npv_low, lv.npv_high) / BN + 0.03, i, f"break-even {be}{unit}",
                    va="center", fontsize=8, color="0.3")
    ax.axvline(base / BN, color=RED, lw=2, label=f"Central case {money(base)}")
    ax.set_yticks(range(len(levers))); ax.set_yticklabels(labels, fontsize=8.5)
    ax.set_xlim(None, max(max(lv.npv_low, lv.npv_high) for lv in levers) / BN + 0.4)
    ax.set_xlabel("NPV (£bn, 2024 pounds)"); ax.legend(loc="lower right", fontsize=8.5)
    ax.set_title(f"What moves the NPV: each input across its range, one at a time "
                 f"({n_paths:,} futures)")
    ax.grid(True, axis="x", alpha=0.25)
    fig.tight_layout()
    return _save(fig, "chart3_sensitivity.png")


def chart_defer(n_paths):
    price, gen = lsm.simulate(n_paths, extra_price_years=P.DEFERRAL_MAX_YEARS)
    ex = lsm.commit_npvs(price, gen, P.DEFERRAL_MAX_YEARS)
    full = lsm.defer_option(price, gen, ex=ex)
    timing = lsm.defer_option(price, gen, can_walk_away=False, ex=ex)
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(13.5, 5.4))

    _value_bars(axL, [("Build now", full.static_npv, BLUE),
                      (f"Wait up to {full.d_max} years,\nthen must build", timing.option_value, DARK),
                      (f"Wait up to {full.d_max} years,\nmay never build", full.option_value, GREEN)],
                M)
    axL.set_ylabel("Value today (£m)"); axL.set_title("Building now against keeping the right to wait")
    never = (full.commit_year == -1).mean()
    _box(axL, f"Waiting adds {money(full.premium).lstrip('+')} over building now.\n"
              f"In {never:.0%} of futures the farm is never built.", xy=(0.03, 0.97), ha="left",
         va="top")

    ds = np.arange(P.DEFERRAL_MAX_YEARS + 1)
    v_wa = [lsm.defer_option(price, gen, d, ex=ex).option_value / M for d in ds]
    v_to = [lsm.defer_option(price, gen, d, can_walk_away=False, ex=ex).option_value / M for d in ds]
    axR.plot(ds, v_wa, marker="o", color=GREEN, label="May never build")
    axR.plot(ds, v_to, marker="s", color=DARK, label="Must build by the deadline")
    axR.axhline(full.static_npv / M, color="0.4", ls="--", label="Build now")
    axR.axhline(0, color="0.3", lw=1)
    axR.set_xticks(ds); axR.set_xlabel("Longest wait allowed (years)"); axR.set_ylabel("Value today (£m)")
    axR.set_title("Each extra year of waiting adds value"); axR.legend(fontsize=8.5)
    axR.grid(True, alpha=0.25)
    fig.suptitle(f"The right to wait before building (defer), {price.shape[0]:,} futures",
                 fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return _save(fig, "chart4_defer.png")


def chart_expand(n_paths):
    price, gen2 = lsm.simulate(n_paths, extra_price_years=int(lsm.expand_decision_years()[-1]),
                               capacity_mw=P.PHASE2_CAPACITY_MW)
    dys = lsm.expand_decision_years()
    merch = lsm.expand_option(price, gen2, decision_years=dys)
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(13.5, 5.4))

    _value_bars(axL, [(f"Commit at the first\nchance, year {dys[0]}", merch.expand_now, BLUE),
                      ("Keep the option, build\nonly if prices rise", merch.option_value, GREEN)], M)
    axL.set_ylabel("Value today (£m)"); axL.set_title("Second phase: commit early or keep the option")
    be = lcoe.pretax_lcoe(capacity_mw=P.PHASE2_CAPACITY_MW,
                          per_kw=P.CAPEX_PER_KW["central"] * (1 - P.EXPAND_CAPEX_LEARNING))
    captured = P.MERCHANT_CAPTURE_FACTOR * fm.operating_prices(
        price, P.OPERATING_LIFE_YEARS, int(dys[0])).mean()   # over Phase 2's own operating years
    _box(axL, f"A merchant second phase would\ncapture about £{captured:.0f}/MWh, below its\n"
              f"£{be:.0f}/MWh break-even, so its value is\nthe right to build only where "
              f"prices\nrise far enough.", xy=(0.97, 0.5), va="center")

    # a check of the engine: with a fixed price for Phase 2's whole life, the option is worth
    # nothing below break-even and climbs in step with the price above it
    levels = np.arange(70, 156, 5, dtype=float)
    vals = [lsm.expand_option(price, gen2, decision_years=dys, cfd_strike=L,
                              cfd_term_years=P.OPERATING_LIFE_YEARS).option_value / BN for L in levels]
    axR.plot(levels, vals, color=GREEN, marker="o", ms=3, label="Value of the option")
    axR.axvline(captured, color="0.4", ls="--", label=f"Price a merchant phase captures, £{captured:.0f}")
    axR.axvline(be, color=DARK, ls=":", label=f"Break-even, £{be:.0f}")
    axR.axhline(0, color="0.3", lw=1)
    axR.set_xlabel("Fixed price for the second phase over its life (£/MWh)")
    axR.set_ylabel("Value today (£bn)")
    axR.set_title("Check: the option only has value above break-even")
    axR.legend(fontsize=8.5); axR.grid(True, alpha=0.25)
    fig.suptitle(f"The right to add a {P.PHASE2_CAPACITY_MW:.0f} MW second phase (expand), "
                 f"{price.shape[0]:,} futures", fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return _save(fig, "chart5_expand.png")


def chart_abandon(n_paths):
    price, gen = lsm.simulate(n_paths)
    base = lsm.abandon_option(price, gen)
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(13.5, 5.4))

    st, add, tot = base.static_npv, base.add_on, base.option_value
    axL.bar(0, st / M, color=BLUE, width=0.6, alpha=0.9)
    axL.bar(1, add / M, bottom=st / M, color=GREEN, width=0.6, alpha=0.9)
    axL.bar(2, tot / M, color=DARK, width=0.6, alpha=0.9)
    for i, (y, v) in enumerate([(max(st, 0.0), st), (tot, add), (tot, tot)]):
        axL.text(i, y / M, money(v), ha="center", va="bottom", fontsize=9.5, fontweight="bold")
    axL.axhline(0, color="0.3", lw=1)
    axL.set_xticks(range(3))
    axL.set_xticklabels(["Build and hold", "Value the\nsale adds", "Build, with the\nright to sell"],
                        fontsize=8.5)
    axL.set_ylabel("Value today (£m)"); axL.set_title("The right to sell (illustrative)")
    axL.set_xlabel(f"The buyer discounts at {base.buyer_wacc:.1%} against our {P.WACC:.1%}, with a "
                   f"{base.transaction_cost:.0%} sale cost. Both are illustrative, not sourced.",
                   fontsize=8.5)
    axL.grid(True, axis="y", alpha=0.25)

    buyer_waccs = np.linspace(0.045, P.WACC, 7)
    for txn, c, ls in [(0.0, GREEN, "-"), (0.02, DARK, "--"), (0.05, RED, ":")]:
        adds = [lsm.abandon_option(price, gen, buyer_wacc=bw, transaction_cost=txn).add_on / M
                for bw in buyer_waccs]
        axR.plot(buyer_waccs * 100, adds, marker="o", ms=3, color=c, ls=ls, label=f"Sale cost {txn:.0%}")
    axR.axhline(0, color="0.3", lw=1)
    axR.axvline(P.WACC * 100, color="0.4", ls="--", label=f"Our discount rate, {P.WACC:.1%}")
    axR.set_xlabel("Buyer's discount rate (%)"); axR.set_ylabel("Value the sale adds (£m)")
    axR.set_title("The gain vanishes as the buyer's rate rises to ours"); axR.legend(fontsize=8.5)
    axR.grid(True, alpha=0.25)
    fig.suptitle(f"The right to sell to a buyer with cheaper finance (abandon), "
                 f"{price.shape[0]:,} futures", fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return _save(fig, "chart6_abandon.png")


CHARTS = [
    ("Price fan", chart_price_fan), ("Generation", chart_generation), ("NPV", chart_npv),
    ("Sensitivity", chart_sensitivity), ("Defer", chart_defer), ("Expand", chart_expand),
    ("Abandon", chart_abandon),
]


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    n_paths = P.N_PATHS
    for a in argv:
        if a == "--final":
            n_paths = P.N_PATHS_FINAL
        elif a.startswith("--n="):
            n_paths = int(a.split("=")[1])

    print(f"Regenerating {len(CHARTS)} charts at {n_paths:,} paths -> {P.CHARTS_DIR}\n")
    t0 = time.time()
    for i, (label, fn) in enumerate(CHARTS, 1):
        path = fn(n_paths)
        print(f"  [{i}/{len(CHARTS)}] {label:<12} -> {path.name}")
    print(f"\nDone in {time.time() - t0:.0f}s.")


if __name__ == "__main__":
    main()
