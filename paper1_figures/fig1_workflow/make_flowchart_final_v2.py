"""Final scientific flowcharts for Paper 1 (methodology) and Paper 2 (application).

Layout of make_flowchart_table.py (question-driven, stage rail), plus:
  Paper 1: provisional / accepted labels on the merge into the demonstration,
           optional independent higher-statistics test (supplementary, gate unchanged);
  Paper 2: a reliability gate before margins/exceedance probability,
           with a descriptive-only branch for QoIs that do not pass.

Run:  python3 make_flowchart_final_v2.py
Out:  flowchart_final_paper1_v2.{pdf,svg,png}  (Paper 1, revision v2)
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon

plt.rcParams.update({"font.family": "serif",
                     "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
                     "mathtext.fontset": "stix", "pdf.fonttype": 42, "svg.fonttype": "none"})
FS = 9.5
LW = 0.8
GREY = "#e3e3e3"
DARK = "#c4c4c4"
PANEL = "#f2f2f2"
X = 4.3           # centre line of the main column
RAIL = 0.15       # x of the stage labels on the left

# Cross-references to the supplementary implementation figure
# (flowchart_implementation). Off by default; set SHOW_REFS = True and adjust
# SUPP to the figure label once the supplementary material is fixed.
SHOW_REFS = False
SUPP = "S1"
# Include the independent higher-statistics test branch in Paper 1
# (only if those results are reported in the manuscript).
SHOW_INDEPENDENT_TEST = True


class Chart:
    def __init__(self, w, h, ylo=0.0):
        self.fig, self.ax = plt.subplots(figsize=(w, h - ylo))
        self.ax.set_xlim(0, w); self.ax.set_ylim(ylo, h); self.ax.axis("off")

    def box(self, cx, cy, w, h, text, kind="main"):
        """kind: main | question | outcome | support (dashed) | limit (grey) | side (dashed)"""
        fc = {"limit": GREY, "reject": DARK}.get(kind, "white")
        ls = "--" if kind in ("support", "side") else "-"
        rs = 0.18 if kind in ("question", "outcome") else 0.0
        lw = 1.3 if kind in ("question", "outcome") else LW
        self.ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                                         boxstyle=f"round,pad=0,rounding_size={rs}",
                                         fc=fc, ec="black", lw=lw, ls=ls, zorder=2))
        self.ax.text(cx, cy, text, ha="center", va="center", fontsize=FS, zorder=3, linespacing=1.2)
        return dict(l=(cx - w / 2, cy), r=(cx + w / 2, cy), t=(cx, cy + h / 2), b=(cx, cy - h / 2))

    def panel(self, x0, y0, x1, y1, title):
        self.ax.add_patch(FancyBboxPatch((x0, y0), x1 - x0, y1 - y0,
                                         boxstyle="round,pad=0,rounding_size=0.1",
                                         fc=PANEL, ec="#808080", lw=LW, zorder=0))
        self.ax.text((x0 + x1) / 2, y1 - 0.17, title, ha="center", va="center",
                     fontsize=FS, style="italic", zorder=1)

    def diamond(self, cx, cy, w, h, text):
        self.ax.add_patch(Polygon([(cx - w / 2, cy), (cx, cy + h / 2), (cx + w / 2, cy), (cx, cy - h / 2)],
                                  closed=True, fc="white", ec="black", lw=LW, zorder=2))
        self.ax.text(cx, cy, text, ha="center", va="center", fontsize=FS, zorder=3, linespacing=1.2)
        return dict(l=(cx - w / 2, cy), r=(cx + w / 2, cy), t=(cx, cy + h / 2), b=(cx, cy - h / 2))

    def line(self, pts, dashed=False):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, color="black", lw=LW, ls="--" if dashed else "-", zorder=1)

    def arrow(self, pts, dashed=False):
        if len(pts) > 2:
            self.line(pts[:-1], dashed)
        self.ax.annotate("", xy=pts[-1], xytext=pts[-2], zorder=1,
                         arrowprops=dict(arrowstyle="-|>", color="black", lw=LW,
                                         ls="--" if dashed else "-",
                                         shrinkA=0, shrinkB=0, mutation_scale=8))

    def fan_out(self, src, dsts, y):
        self.line([src["b"], (src["b"][0], y)])
        self.line([(min(d["t"][0] for d in dsts), y), (max(d["t"][0] for d in dsts), y)])
        for d in dsts:
            self.arrow([(d["t"][0], y), d["t"]])

    def fan_in(self, srcs, dst, y):
        for s in srcs:
            self.line([s["b"], (s["b"][0], y)])
        self.line([(min(s["b"][0] for s in srcs), y), (max(s["b"][0] for s in srcs), y)])
        self.arrow([(dst["t"][0], y), dst["t"]])

    def branch(self, gate, yes, no):
        self.arrow([gate["l"], (yes["t"][0], gate["l"][1]), yes["t"]])
        self.arrow([gate["r"], (no["t"][0], gate["r"][1]), no["t"]])
        self.note(gate["l"][0] - 0.1, gate["l"][1] + 0.14, "yes", ha="right")
        self.note(gate["r"][0] + 0.1, gate["r"][1] + 0.14, "no", ha="left")

    def stage(self, y, text):
        self.ax.text(RAIL, y, text, ha="left", va="center", fontsize=FS - 1.5,
                     fontweight="bold", color="#555555")

    def note(self, x, y, s, ha="center", size=FS - 1):
        self.ax.text(x, y, s, ha=ha, va="center", fontsize=size, style="italic", zorder=4)

    def ref(self, b, panels):
        if SHOW_REFS:
            self.ax.text(b["r"][0], b["t"][1] + 0.03, f"[{SUPP}{panels}]", fontsize=FS - 2.5,
                         color="#404040", ha="right", va="bottom", zorder=4)

    def save(self, stem):
        for ext in ("pdf", "svg"):
            self.fig.savefig(f"{stem}.{ext}", bbox_inches="tight", pad_inches=0.03)
        self.fig.savefig(f"{stem}.png", dpi=300, bbox_inches="tight", pad_inches=0.03)
        plt.close(self.fig)


def paper1():
    """Revision v2 (reviewer comments on Fig. workflow, 23 Nov 2026):
    gate outcomes follow Section 2.6; PCE is an accuracy comparator only
    (Section 2.4.2); the independent multi-seed evaluation constrains the
    historical validation (Section 2.1) and covers accepted and conditional QoIs."""
    c = Chart(9.15, 10.3, ylo=0.5)
    W = 5.3

    c.stage(9.75, "QUESTION")
    q = c.box(X, 9.75, W, 0.72, "When is a surrogate trustworthy enough\n"
                                "for UQ, SA and design comparison?", kind="question")

    c.stage(8.75, "REFERENCE")
    ref = c.box(X, 8.75, W, 0.62, "Reference campaign: no-poison core\n"
                                  "(high-fidelity OpenMC samples)")
    c.arrow([q["b"], ref["t"]])

    c.stage(7.7, "SURROGATES")
    pce = c.box(X - 1.4, 7.7, 2.4, 0.55, "Polynomial chaos (PCE)")
    gp = c.box(X + 1.4, 7.7, 2.4, 0.55, "Gaussian process (GP)")
    c.fan_out(ref, [pce, gp], 8.2)

    c.stage(6.3, "EVIDENCE")
    c.panel(X - W / 2, 5.6, X + W / 2, 7.1, "")
    c.ax.text(X, 5.78, "Credibility evidence per QoI (GP; PCE as accuracy comparator)",
              ha="center", va="center", fontsize=FS, style="italic", zorder=1)
    XE = (X - 1.8, X, X + 1.8)
    ev = [c.box(x, 6.45, 1.6, 0.75, t) for x, t in zip(XE, (
        "Cross-validation\naccuracy", "Predictive\ncalibration",
        "Monte Carlo noise\nin training targets"))]
    # GP -> all three evidence boxes
    c.line([gp["b"], (gp["b"][0], 7.25)])
    c.line([(XE[0] + 0.3, 7.25), (XE[2], 7.25)])
    for x in (XE[0] + 0.3, XE[1], XE[2]):
        c.arrow([(x, 7.25), (x, ev[0]["t"][1])])
    # PCE -> accuracy only
    c.arrow([(XE[0] - 0.35, pce["b"][1]), (XE[0] - 0.35, ev[0]["t"][1])])

    c.stage(4.75, "DECISION")
    gate = c.diamond(X, 4.75, 3.2, 1.15, "Three-level\nquality gate per QoI\n(accuracy, calibration)")
    c.arrow([(X, 5.6), gate["t"]])

    c.stage(3.35, "USE")
    XA, XC, XR = 2.2, X, 6.4
    BW, BH = 1.95, 1.0
    acc = c.box(XA, 3.35, BW, BH, "UQ, SA, design\ncomparison and\nreliability analysis\n"
                                  "(inference-eligible)")
    con = c.box(XC, 3.35, BW, BH, "Exploratory UQ/SA,\nlabeled conditional; no\n"
                                  "confirmatory inference\nor reliability analysis", kind="limit")
    rej = c.box(XR, 3.35, BW, BH, "No surrogate-based\nanalysis; OpenMC\n"
                                  "descriptive statistics only", kind="reject")
    c.arrow([gate["l"], (XA, 4.75), acc["t"]])
    c.arrow([gate["b"], con["t"]])
    c.arrow([gate["r"], (XR, 4.75), rej["t"]])
    c.note(gate["l"][0] - 0.1, 4.89, "accepted", ha="right")
    c.note(XC + 0.08, 4.01, "conditional", ha="left")
    c.note(gate["r"][0] + 0.1, 4.89, "rejected", ha="left")

    c.stage(2.15, "DEMONSTRATION")
    XD = 3.2
    demo = c.box(XD, 2.15, 2.9, 0.72, "Design variant: gadolinia\nvs. no poison (same gate;\n"
                                      "conditional QoIs flagged)")
    c.line([acc["b"], (XA, 2.68)]); c.line([con["b"], (XC, 2.68)])
    c.line([(XA, 2.68), (XC, 2.68)])
    c.arrow([(XD, 2.68), demo["t"]])

    c.stage(0.95, "OUTCOME")
    out = c.box(X, 0.95, W, 0.72, "Feasibility and limitations of\nsurrogate-based analysis",
                kind="outcome")
    c.arrow([demo["b"], (XD, out["t"][1])])
    # rejected QoIs feed the limitations, not the demonstration
    c.arrow([rej["r"], (7.65, 3.35), (7.65, 1.1), (out["r"][0], 1.1)])

    if SHOW_INDEPENDENT_TEST:
        SX = 8.15
        side = c.box(SX, 6.45, 1.8, 0.9, "Independent\nmulti-seed evaluation\n(reference case)",
                     kind="side")
        c.arrow([(X + W / 2, 6.45), side["l"]], dashed=True)
        c.note(SX, 7.2, "constrains historical\nvalidation; gate\nstatus unchanged", size=FS - 1.5)
        c.arrow([side["b"], (SX, 0.78), (out["r"][0], 0.78)], dashed=True)

    for b, p in [(ref, "a"), (gp, "b"), (con, "b"), (rej, "b"), (acc, "c"), (demo, "e")]:
        c.ref(b, p)
    c.save("flowchart_final_paper1_v2")


def paper2():
    c = Chart(7.3, 10.5, ylo=0.6)
    W = 5.5

    c.stage(10.0, "QUESTION")
    q = c.box(X, 10.0, W, 0.85, "How do gadolinia and erbia change the neutronic\n"
                                "characteristics and their robustness to input\n"
                                "variation, relative to a no-poison core?", kind="question")

    c.stage(8.95, "CORES")
    cores = [c.box(X + dx, 8.95, 1.65, 0.6, t) for dx, t in
             ((-1.9, "No poison\n(baseline)"), (0.0, "Gd$_2$O$_3$\n(absorber 1)"),
              (1.9, "Er$_2$O$_3$\n(absorber 2)"))]
    c.fan_out(q, cores, 9.38)

    c.stage(8.1, "SURROGATES")
    sur = c.box(X, 8.1, W, 0.5, "Surrogate per core (method and quality gate of Paper 1)",
                kind="support")
    c.fan_in(cores, sur, 8.48)

    c.stage(6.85, "ANALYSES")
    c.panel(X - W / 2, 6.25, X + W / 2, 7.65, "Per core, under input variation")
    an = [c.box(X + dx, 6.82, 1.65, 0.8, t) for dx, t in
          ((-1.9, "Reactivity change\n($k_{\\mathrm{eff}}$)"), (0.0, "Power distribution\n(peaking)"),
           (1.9, "Sensitivity\n(input drivers)"))]
    c.arrow([sur["b"], (X, 7.65)])

    c.stage(5.5, "DECISION")
    gate = c.diamond(X, 5.5, 2.9, 0.95, "Surrogate adequate\nfor reliability?")
    c.arrow([(X, 6.25), gate["t"]])

    c.stage(4.35, "RELIABILITY")
    yes = c.box(X - 1.4, 4.35, 2.4, 0.7, "Margins and\nexceedance probability")
    no = c.box(X + 1.4, 4.35, 2.4, 0.7, "Descriptive results only;\nQoI flagged provisional",
               kind="limit")
    c.branch(gate, yes, no)

    c.stage(3.25, "COMPARISON")
    cmp_ = c.box(X, 3.25, W, 0.85, "Change relative to baseline\n"
                                   "(Gd$_2$O$_3$ vs. none, Er$_2$O$_3$ vs. none, Gd$_2$O$_3$ vs. Er$_2$O$_3$;\n"
                                   "provisional QoIs flagged)")
    c.fan_in([yes, no], cmp_, 3.82)

    c.stage(2.15, "TRADE-OFFS")
    tr = c.box(X, 2.15, W, 0.7, "Trade-offs between outputs: absorber effectiveness\n"
                                "vs. power peaking, sensitivity and margins")
    c.arrow([cmp_["b"], tr["t"]])

    c.stage(1.05, "OUTCOME")
    out = c.box(X, 1.05, W, 0.7, "Comparative conclusions on absorber\nalternatives within the BOL scope",
                kind="outcome")
    c.arrow([tr["b"], out["t"]])

    for b, p in [(sur, "a–b"), (an[0], "c"), (an[1], "c"), (an[2], "c"),
                 (yes, "d"), (no, "b"), (cmp_, "e")]:
        c.ref(b, p)
    c.save("flowchart_final_paper2")


if __name__ == "__main__":
    paper1()   # Paper 2 unchanged: see make_flowchart_final.py
