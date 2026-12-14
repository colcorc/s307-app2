"""
stats.py: the math behind Coincidence Court. Standard library only (math,
random, statistics), so every formula is visible here and on /methods.

Two layers:
  * small numeric helpers that return a float (poisson_tail, binom_tail,
    chi2_sf_even, cosine, pearson ...), easy to unit-test;
  * test functions that return a dict with the inputs, the intermediate
    values, the result and a one-line plain-English reading, so the Methods
    page can show the work:

        {"name": ..., "question": ..., "inputs": {...}, "steps": [...],
         "p": float | None, "reading": "...", ...extra fields}

No database access here: evidence.py loads the numbers and calls these.
"""
import math
import random
import statistics

ALPHA = 0.05
PERMUTATION_DRAWS = 10_000
PERMUTATION_SEED = 307          # fixed so the numbers are stable in a video

# Default impact-score weights (adjustable on /methods via the query string)
IMPACT_WEIGHTS = {
    "people": 0.35,       # z(log10 people affected)
    "revenue": 0.20,      # z(log10 org revenue)
    "customers": 0.15,    # z(log10 org customers)
    "criticality": 0.20,  # sector criticality weight (0-1, not a z-score)
    "duration": 0.10,     # z(duration hours)
}


# =====================================================================
# Formatting helpers (also used by templates through app.py filters)
# =====================================================================

def fmt_p(p):
    """0.0291 -> '0.029'; 2.3e-07 -> '2.3e-07'; None -> 'n/a'."""
    if p is None:
        return "n/a"
    if p == 0:
        return "< 1e-300"
    if p < 0.001:
        return f"{p:.1e}"
    return f"{p:.3f}"


def one_in(p):
    """Probability -> '1 in 4,300,000' (rounded to 2 significant figures)."""
    if p is None or p <= 0:
        return "n/a"
    if p >= 0.5:
        return "about even odds" if p < 0.95 else "near certain"
    n = 1 / p
    digits = max(0, int(math.floor(math.log10(n))) - 1)
    n = round(n / 10 ** digits) * 10 ** digits
    for div, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if n >= div:
            return f"1 in {n / div:.3g} {word}"
    return f"1 in {n:,.0f}"


# =====================================================================
# Distributions
# =====================================================================

def poisson_pmf(i, lam):
    """P(X = i) for X ~ Poisson(lam), computed in log space."""
    if lam == 0:
        return 1.0 if i == 0 else 0.0
    return math.exp(-lam + i * math.log(lam) - math.lgamma(i + 1))


def poisson_tail(k, lam):
    """P(X >= k) = 1 - sum_{i<k} e^-lam lam^i / i!.

    When k is above the mean we add the upper terms directly instead of
    subtracting from 1, so very small p-values (1e-8 and below) stay exact."""
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    if k > lam:
        total, i = 0.0, k
        while True:
            term = poisson_pmf(i, lam)
            total += term
            if term < total * 1e-17 or i > k + 1000:
                break
            i += 1
        return min(1.0, total)
    return max(0.0, 1.0 - sum(poisson_pmf(i, lam) for i in range(k)))


def binom_pmf(i, n, p):
    return math.comb(n, i) * p ** i * (1 - p) ** (n - i)


def binom_tail(k, n, p):
    """P(X >= k) for X ~ Binomial(n, p), summed exactly."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return min(1.0, sum(binom_pmf(i, n, p) for i in range(k, n + 1)))


def chi2_sf_even(x, df):
    """P(chi-square with even df >= x), closed form:
    e^{-x/2} * sum_{j=0}^{df/2 - 1} (x/2)^j / j!   (no scipy needed)."""
    if df <= 0 or df % 2:
        raise ValueError("df must be a positive even number")
    if x <= 0:
        return 1.0
    half = x / 2
    return min(1.0, sum(math.exp(-half + j * math.log(half) - math.lgamma(j + 1))
                        for j in range(df // 2)))


def bonferroni(p, m):
    """Bonferroni-corrected p: min(1, p * m)."""
    return min(1.0, p * m)


# =====================================================================
# Vectors and correlation
# =====================================================================

def cosine(a, b):
    """Cosine similarity of two equal-length vectors (0 if either is all zeros)."""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def cohesion(vectors):
    """Mean pairwise cosine similarity; None when there are fewer than 2."""
    n = len(vectors)
    if n < 2:
        return None
    sims = [cosine(vectors[i], vectors[j]) for i in range(n) for j in range(i + 1, n)]
    return sum(sims) / len(sims)


def similarity_matrix(vectors):
    return [[cosine(a, b) for b in vectors] for a in vectors]


def pearson(x, y):
    """Pearson correlation r; None if fewer than 3 pairs or no variation."""
    if len(x) != len(y) or len(x) < 3:
        return None
    mx, my = statistics.fmean(x), statistics.fmean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def linreg(x, y):
    """Least squares y = a + b x. Returns {'a', 'b', 'r2', 'n'}."""
    n = len(x)
    mx, my = statistics.fmean(x), statistics.fmean(y)
    sxx = sum((a - mx) ** 2 for a in x)
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx if sxx else 0.0
    a = my - b * mx
    r = pearson(x, y)
    return {"a": a, "b": b, "r2": (r * r) if r is not None else None, "n": n}


def zscore(x, mean, sd):
    if x is None or sd in (None, 0):
        return 0.0
    return (x - mean) / sd


# =====================================================================
# 1. Impact score
# =====================================================================

def impact_score(z_people, z_revenue, z_customers, criticality, z_duration, weights=None):
    """impact = 0.35 z(log people) + 0.20 z(log revenue) + 0.15 z(log customers)
               + 0.20 criticality + 0.10 z(duration).  Returns a dict."""
    w = dict(IMPACT_WEIGHTS, **(weights or {}))
    parts = {
        "people": w["people"] * float(z_people or 0),
        "revenue": w["revenue"] * float(z_revenue or 0),
        "customers": w["customers"] * float(z_customers or 0),
        "criticality": w["criticality"] * float(criticality or 0),
        "duration": w["duration"] * float(z_duration or 0),
    }
    score = sum(parts.values())
    return {
        "name": "impact",
        "inputs": {"z_people": z_people, "z_revenue": z_revenue, "z_customers": z_customers,
                   "criticality": criticality, "z_duration": z_duration},
        "weights": w,
        "parts": parts,
        "score": score,
        "reading": ("above-average impact for a major outage" if score > 0
                    else "below-average impact for a major outage"),
    }


# =====================================================================
# 2. Timing test (Poisson clustering)
# =====================================================================

def timing_test(k_all, k_indep, hist_all, hist_indep, hist_days, window_days,
                gaps_hours=None, alpha=ALPHA):
    """Is this many outages in this window unusual for the background rate?

    lambda = (historical outages at severity >= s) / historical days * window days
    p = P(X >= k), X ~ Poisson(lambda)

    Run twice: all outages on trial (the verdict uses this one: a cascade is
    still an organization going down) and independent outages only (cascades
    removed; the stricter check)."""
    rate_all = hist_all / hist_days if hist_days else 0.0
    rate_ind = hist_indep / hist_days if hist_days else 0.0
    lam_all = rate_all * window_days
    lam_ind = rate_ind * window_days
    p_all = poisson_tail(k_all, lam_all) if k_all else 1.0
    p_ind = poisson_tail(k_indep, lam_ind) if k_indep else 1.0

    gap = None
    if gaps_hours:
        expected = 24 / rate_ind if rate_ind else None
        observed = statistics.fmean(gaps_hours)
        gap = {
            "gaps_hours": [round(g, 1) for g in gaps_hours],
            "observed_mean_gap_hours": observed,
            "expected_gap_hours": expected,
            "ratio": (expected / observed) if expected and observed else None,
        }

    steps = [
        f"Background rate = {hist_all} outages / {hist_days} days = {rate_all:.4f} per day "
        f"({rate_all * 30:.2f} per 30 days)",
        f"Expected in a {window_days}-day window: lambda = {rate_all:.4f} x {window_days} = {lam_all:.3f}",
        f"Observed k = {k_all} outages on trial (cascades included)",
        f"p = P(X >= {k_all}) = 1 - sum_(i<{k_all}) e^-{lam_all:.3f} {lam_all:.3f}^i / i! = {fmt_p(p_all)}",
        f"Independent only: lambda = {lam_ind:.3f}, k = {k_indep}, p = {fmt_p(p_ind)}",
    ]
    if k_all <= 1:
        reading = "One outage can't be a cluster: the timing is consistent with chance."
    elif p_all < alpha:
        reading = (f"{k_all} outages in {window_days} days when about {lam_all:.2f} are normal: "
                   f"{one_in(p_all)} by chance, so not a coincidence.")
    else:
        reading = (f"{k_all} outages in {window_days} days is within the normal range "
                   f"(about {lam_all:.2f} expected), so timing alone looks like chance.")
    return {
        "name": "timing",
        "question": "Is this many outages in this window more than the background rate predicts?",
        "inputs": {"k_all": k_all, "k_independent": k_indep, "hist_all": hist_all,
                   "hist_independent": hist_indep, "hist_days": hist_days,
                   "window_days": window_days},
        "rate_per_day": rate_all, "rate_per_day_independent": rate_ind,
        "lambda": lam_all, "lambda_independent": lam_ind,
        "p": p_all, "p_independent": p_ind,
        "one_in": one_in(p_all), "one_in_independent": one_in(p_ind),
        "gap_test": gap,
        "steps": steps,
        "significant": p_all < alpha,
        "reading": reading,
    }


# =====================================================================
# 3. Shared-vendor test (binomial null model + Bonferroni)
# =====================================================================

def shared_vendor_test(n, vendors, alpha=ALPHA):
    """Do the outaged orgs share an upstream vendor more than chance predicts?

    n        distinct organizations on trial (cascades included)
    vendors  [{'vendor_id', 'name', 'k', 'share', 'orgs': [...]}], k = how many
             of the n orgs reach the vendor (directly or through other vendors)

    Under chance each org uses V with probability share_V, so
    p_V = P(X >= k_V), X ~ Binomial(n, share_V). Every vendor reached by at
    least one org is a test, so p is Bonferroni-corrected by m = that count."""
    tested = [v for v in vendors if v.get("k", 0) >= 1]
    m = len(tested)
    rows = []
    for v in tested:
        share = float(v["share"])
        p_raw = binom_tail(v["k"], n, share)
        rows.append({**v, "share": share, "expected": n * share,
                     "p_raw": p_raw, "p_adj": bonferroni(p_raw, m)})
    rows.sort(key=lambda r: (r["p_raw"], -r["k"]))
    top = rows[0] if rows else None
    p = top["p_adj"] if top else None

    steps = []
    if top:
        steps = [
            f"n = {n} organizations on trial; {m} upstream vendors reached by at least one of them",
            f"Top vendor: {top['name']} (market share {top['share']:.2f}) reached by k = {top['k']} of {n}",
            f"Expected by chance: n x share = {n} x {top['share']:.2f} = {top['expected']:.2f}",
            f"p_raw = P(X >= {top['k']}), X ~ Binomial({n}, {top['share']:.2f}) = {fmt_p(top['p_raw'])}",
            f"Bonferroni over m = {m} vendors: p = min(1, {fmt_p(top['p_raw'])} x {m}) = {fmt_p(p)}",
        ]
    if not top:
        reading = "No dependency data for these organizations, so a shared vendor can't be tested."
    elif n < 2:
        reading = "With one organization there is nothing to share."
    elif p < alpha:
        reading = (f"{top['k']} of {n} organizations depend on {top['name']}, against about "
                   f"{top['expected']:.1f} expected: a shared upstream dependency is likely.")
    else:
        reading = (f"The most common vendor ({top['name']}, {top['k']} of {n}) is no more shared "
                   "than market share predicts after correcting for testing many vendors.")
    return {
        "name": "shared_vendor",
        "question": "Do the organizations share an upstream vendor more often than chance?",
        "inputs": {"n": n, "m_vendors_tested": m},
        "vendors": rows,
        "top_vendor": top,
        "p": p,
        "p_raw": top["p_raw"] if top else None,
        "steps": steps,
        "significant": p is not None and p < alpha,
        "reading": reading,
    }


# =====================================================================
# 4. Trigger test (change-failure binomial)
# =====================================================================

def trigger_test(n, m, r, top_cve=None, rushed=0, alpha=ALPHA):
    """Did the outages follow changes more often than the historical
    change-failure rate predicts?

    n = independent outages on trial, m = how many were preceded by a change
    for that org within 72h, r = historical share of major outages preceded
    by a change. p = P(X >= m), X ~ Binomial(n, r).
    top_cve: {'cve_code', 'orgs', 'kev_listed', ...} linked to >= 2 orgs, or None
    rushed:  how many of the m preceding changes were flagged rushed."""
    p = binom_tail(m, n, r) if n else None
    rushed_share = (rushed / m) if m else None
    steps = [
        f"n = {n} independent outages on trial; m = {m} preceded by a change within 72h",
        f"Null rate r = {r:.3f} (historical share of major outages preceded by a change)",
        f"Expected by chance: n x r = {n} x {r:.3f} = {n * r:.2f}",
        f"p = P(X >= {m}), X ~ Binomial({n}, {r:.3f}) = {fmt_p(p)}",
    ]
    if top_cve:
        steps.append(f"Shared CVE: {top_cve['cve_code']} was in changes at "
                     f"{len(top_cve['orgs'])} case organizations ({', '.join(top_cve['orgs'])})")
    if m:
        steps.append(f"{rushed} of {m} preceding changes were rushed (< 72h after disclosure)")
    if not n:
        reading = "No independent outages on trial, so the trigger test can't run."
    elif p < alpha:
        reading = (f"{m} of {n} outages followed a change, against about {n * r:.1f} expected: "
                   "the outages track a wave of changes.")
        if top_cve:
            reading += f" {top_cve['cve_code']} links {len(top_cve['orgs'])} of them."
    else:
        reading = (f"{m} of {n} outages followed a change, close to the {r:.0%} background "
                   "rate, so changes don't explain the cluster.")
    return {
        "name": "trigger",
        "question": "Did the outages follow changes more often than the historical change-failure rate?",
        "inputs": {"n": n, "m": m, "r": r, "rushed": rushed},
        "expected": n * r,
        "rushed_share": rushed_share,
        "top_cve": top_cve,
        "p": p,
        "steps": steps,
        "significant": p is not None and p < alpha,
        "reading": reading,
    }


# =====================================================================
# 5. Fingerprint cohesion (permutation test)
# =====================================================================

class PairLookup:
    """Pairwise cosine similarities of the library, computed once."""

    def __init__(self, library):
        self.n = len(library)
        self.sim = similarity_matrix(library)


def permutation_cohesion(case_vectors, library, draws=PERMUTATION_DRAWS,
                         seed=PERMUTATION_SEED, pairs=None, bins=20):
    """Are these outages more alike than random sets of the same size from
    the historical library?

    cohesion = mean pairwise cosine similarity of the case's vectors
    null     = cohesion of `draws` random library sets of the same size
    p        = (draws with cohesion >= observed + 1) / (draws + 1)
    index    = 100 x share of null draws below the observed value (ties count half)"""
    size = len(case_vectors)
    observed = cohesion(case_vectors)
    if observed is None or size > len(library):
        return {
            "name": "fingerprint", "inputs": {"size": size, "library": len(library)},
            "cohesion": observed, "p": None, "relatedness_index": None, "null": None,
            "steps": [], "significant": False,
            "reading": ("A fingerprint needs at least two outages." if observed is None
                        else "The case is larger than the historical library."),
            "question": "Are these outages more alike than random sets of past outages?",
        }
    pairs = pairs or PairLookup(library)
    sim = pairs.sim
    rng = random.Random(seed)
    idx = range(pairs.n)
    n_pairs = size * (size - 1) / 2
    null = []
    for _ in range(draws):
        s = rng.sample(idx, size)
        tot = 0.0
        for i in range(size):
            row = sim[s[i]]
            for j in range(i + 1, size):
                tot += row[s[j]]
        null.append(tot / n_pairs)
    ge = sum(1 for v in null if v >= observed)
    below = sum(1 for v in null if v < observed)
    ties = sum(1 for v in null if v == observed)
    p = (ge + 1) / (draws + 1)
    index = 100 * (below + 0.5 * ties) / draws

    lo, hi = min(null + [observed]), max(null + [observed])
    width = (hi - lo) / bins or 1.0
    counts = [0] * bins
    for v in null:
        counts[min(bins - 1, int((v - lo) / width))] += 1
    hist = {"edges": [lo + i * width for i in range(bins + 1)], "counts": counts}

    return {
        "name": "fingerprint",
        "question": "Are these outages more alike than random sets of past outages?",
        "inputs": {"size": size, "library": pairs.n, "draws": draws, "seed": seed},
        "cohesion": observed,
        "null_mean": statistics.fmean(null),
        "null_sd": statistics.pstdev(null),
        "draws_at_least_observed": ge,
        "p": p,
        "relatedness_index": index,
        "null": hist,
        "steps": [
            f"Observed cohesion = mean cosine similarity over {int(n_pairs)} pairs = {observed:.3f}",
            f"{draws:,} random sets of {size} from the {pairs.n}-outage library "
            f"(seed {seed}): mean {statistics.fmean(null):.3f}",
            f"{ge:,} draws were at least as cohesive: p = ({ge} + 1) / ({draws} + 1) = {fmt_p(p)}",
            f"Relatedness Index = 100 x percentile = {index:.1f}",
        ],
        "significant": p < ALPHA,
        "reading": (f"Relatedness {index:.1f}/100: these outages look more alike than "
                    f"{index:.1f}% of random sets of past outages."),
    }


# =====================================================================
# 6. Combining the evidence and ruling
# =====================================================================

def fisher_combined(pvals):
    """Fisher's method: X = -2 sum ln p_i ~ chi-square with 2k df."""
    ps = [max(p, 1e-300) for p in pvals if p is not None]
    if not ps:
        return {"name": "fisher", "chi2": None, "df": 0, "p": None, "k": 0,
                "steps": [], "reading": "No tests to combine."}
    x = -2 * sum(math.log(p) for p in ps)
    df = 2 * len(ps)
    p = chi2_sf_even(x, df)
    return {
        "name": "fisher",
        "k": len(ps), "chi2": x, "df": df, "p": p,
        "steps": [f"X = -2 x sum ln p = {x:.2f}",
                  f"df = 2 x {len(ps)} = {df}",
                  f"p = e^(-X/2) x sum_(j<{df // 2}) (X/2)^j / j! = {fmt_p(p)}"],
        "reading": f"Combined, the three tests say the outages are connected at p = {fmt_p(p)}.",
    }


RULINGS = ("Coincidence", "Common Cause", "Common Pressure", "Unexplained Cluster")


def rule(timing, vendor, trigger, alpha=ALPHA):
    """The verdict rule:
       p_timing >= alpha            -> Coincidence
       else p_shared_vendor < alpha -> Common Cause
       else p_trigger < alpha       -> Common Pressure
       else                         -> Unexplained Cluster
    Every significant test is also listed, ranked by p-value."""
    tests = [("Timing", timing.get("p")), ("Shared vendor", vendor.get("p")),
             ("Trigger", trigger.get("p"))]
    significant = sorted([(name, p) for name, p in tests if p is not None and p < alpha],
                         key=lambda t: t[1])
    pt = timing.get("p")
    if pt is None or pt >= alpha:
        ruling = "Coincidence"
    elif vendor.get("p") is not None and vendor["p"] < alpha:
        ruling = "Common Cause"
    elif trigger.get("p") is not None and trigger["p"] < alpha:
        ruling = "Common Pressure"
    else:
        ruling = "Unexplained Cluster"
    return {"ruling": ruling, "alpha": alpha,
            "significant": [{"test": n, "p": p} for n, p in significant]}


# =====================================================================
# 7. Patch Weather
# =====================================================================

def lag_correlation(x, y, lag, perms=2000, seed=PERMUTATION_SEED):
    """r between x[t] and y[t + lag], with a two-sided permutation p-value."""
    if lag:
        xs, ys = x[:-lag], y[lag:]
    else:
        xs, ys = list(x), list(y)
    r = pearson(xs, ys)
    if r is None:
        return {"lag": lag, "r": None, "p": None, "n": len(xs)}
    rng = random.Random(seed + lag)
    shuffled = list(ys)
    hits = 0
    for _ in range(perms):
        rng.shuffle(shuffled)
        rp = pearson(xs, shuffled)
        if rp is not None and abs(rp) >= abs(r):
            hits += 1
    return {"lag": lag, "r": r, "p": (hits + 1) / (perms + 1), "n": len(xs)}


def risk_band(p_two_plus):
    if p_two_plus < 0.25:
        return "Low"
    if p_two_plus < 0.50:
        return "Moderate"
    if p_two_plus < 0.75:
        return "High"
    return "Severe"


def patch_weather(cve_counts, kev_counts, outages, max_lag=3, perms=2000):
    """Forecast next week's major outages from this week's CVE volume.

    1. r between weekly CVE (and KEV) counts and major outages at lags 0-3
    2. least squares: outages_next_week = a + b x cve_count_this_week
    3. mu = a + b x (latest week's CVEs); P(>= 2 major outages) = Poisson tail
    4. band: Low < 0.25 <= Moderate < 0.50 <= High < 0.75 <= Severe"""
    lags = {
        "cve": [lag_correlation(cve_counts, outages, k, perms) for k in range(max_lag + 1)],
        "kev": [lag_correlation(kev_counts, outages, k, perms) for k in range(max_lag + 1)],
    }
    fit = linreg(cve_counts[:-1], outages[1:])
    x_now = cve_counts[-1]
    mu = max(0.0, fit["a"] + fit["b"] * x_now)
    p2 = poisson_tail(2, mu)
    band = risk_band(p2)
    return {
        "name": "weather",
        "lags": lags,
        "fit": fit,
        "x_now": x_now,
        "forecast_mu": mu,
        "p_two_plus": p2,
        "band": band,
        "steps": [
            f"Fit on {fit['n']} week pairs: outages_next = {fit['a']:.3f} + {fit['b']:.6f} x CVEs_this_week "
            f"(R^2 = {fit['r2']:.2f})" if fit["r2"] is not None else "Not enough variation to fit a line",
            f"This week: {x_now:,} CVEs -> forecast mu = {mu:.2f} major outages next week",
            f"P(>= 2 major outages) = 1 - e^-mu (1 + mu) = {p2:.2f} -> {band}",
        ],
        "reading": f"Outage risk next week: {band.upper()} ({p2:.0%} chance of two or more major outages).",
    }
