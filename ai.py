"""
ai.py: the AI features of Coincidence Court. Both functions ALWAYS return
something usable:

    clerk_extract(statement_text, vendor_names=(), org_names=()) -> (dict, generated_by)
    explain_verdict(case, results)                                -> (text, generated_by)

Rules
  * All statistics come from stats.py / evidence.py. The language model never
    invents numbers; it only reads a statement (clerk) or explains numbers it
    is given (verdict).
  * With OPENAI_API_KEY set we call OpenAI's Responses API with OPENAI_MODEL
    (default below). Without a key, without the openai package, on a timeout
    or on any other error we fall back to keyword rules / a template and set
    generated_by = 'Offline Template'. The app never crashes because of AI.
"""
import json
import os
import re

# OpenAI's docs (Dec 2026) describe gpt-6.1-terra as "a fast, efficient
# model"; override with OPENAI_MODEL (e.g. gpt-6.3-astra, gpt-6-luna).
DEFAULT_MODEL = "gpt-6.1-terra"
TIMEOUT_SECONDS = 15          # Render cuts requests off at 30 s

CAUSES = ["Change/Patch", "Latent Defect", "Capacity/Legacy", "Physical/Data Center",
          "Third-Party Cascade", "Cyberattack", "Unknown"]
CHANGE_TYPES = ["Security Patch", "Software Update", "Config Change", "Hardware/Network",
                "Capacity Change"]

CLERK_SYSTEM = """You are the clerk of "Coincidence Court", a watchdog that tracks major \
technology outages using only public information. You turn an official statement or news \
paragraph about an outage into structured fields for a human to review.

Rules:
- Use only what the text says. If something isn't stated, use "Unknown", null or an empty list.
- cyber_confirmed is true only if the text says a cyberattack/ransomware/breach CAUSED the \
outage. "Not a cyberattack" or "no evidence of a cyberattack" means false.
- severity is 1-5: 5 = nationwide or global, tens of millions of people or safety-critical \
(e.g. a ground stop); 4 = millions or a major national brand; 3 = regional or hours-long; \
1-2 = minor.
- Only list vendors and organizations that are named in the text.
- people_affected is a number only if the text gives one."""

JUDGE_SYSTEM = """You are the judge of "Coincidence Court", writing a ruling for a \
non-technical watchdog board about a cluster of technology outages.

Rules:
- 4 to 6 sentences of plain English. Start with "Ruling: <ruling>."
- Use ONLY the numbers given, and cite the p-values that matter (timing, shared vendor, \
trigger). Never invent or change a number.
- Explain what the ruling means: Coincidence = timing consistent with the normal background \
rate; Common Cause = a shared upstream vendor; Common Pressure = outages followed changes \
(patches/updates) more than usual; Unexplained Cluster = not chance, but no explanation fits yet.
- End with what evidence would change the ruling.
- Mention that dependency and change data marked Illustrative are modeled, if relevant."""


# ---------------------------------------------------------------------
# OpenAI plumbing
# ---------------------------------------------------------------------

def _client():
    """Return an OpenAI client, or None if AI is not configured."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        return None
    from openai import OpenAI   # imported lazily so a missing package can't break the app
    return OpenAI(api_key=key, timeout=TIMEOUT_SECONDS, max_retries=0)


def model_name():
    return os.environ.get("OPENAI_MODEL", "").strip() or DEFAULT_MODEL


def ai_enabled():
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def _ask(system, prompt, json_schema=None, schema_name="result"):
    client = _client()
    if client is None:
        raise RuntimeError("OPENAI_API_KEY not set")
    kwargs = dict(model=model_name(), instructions=system, input=prompt, max_output_tokens=1500)
    if json_schema:
        kwargs["text"] = {"format": {"type": "json_schema", "name": schema_name,
                                     "schema": json_schema, "strict": True}}
    resp = client.responses.create(**kwargs)
    text = (resp.output_text or "").strip()
    if not text:
        raise RuntimeError("empty response")
    return text


# ---------------------------------------------------------------------
# 1. The AI clerk: statement -> structured fields
# ---------------------------------------------------------------------

CLERK_SCHEMA = {
    "type": "object",
    "properties": {
        "org_name": {"type": ["string", "null"]},
        "cause_category": {"type": "string", "enum": CAUSES},
        "cyber_confirmed": {"type": "boolean"},
        "change_type": {"type": ["string", "null"], "enum": CHANGE_TYPES + [None]},
        "vendors": {"type": "array", "items": {"type": "string"}},
        "cves": {"type": "array", "items": {"type": "string"}},
        "severity": {"type": "integer", "minimum": 1, "maximum": 5},
        "people_affected": {"type": ["integer", "null"]},
        "summary": {"type": "string"},
    },
    "required": ["org_name", "cause_category", "cyber_confirmed", "change_type", "vendors",
                 "cves", "severity", "people_affected", "summary"],
    "additionalProperties": False,
}

CVE_RE = re.compile(r"CVE-\d{4}-\d{4,}", re.I)
NEGATED_CYBER = re.compile(
    r"(not|no evidence of|no sign of|wasn't|was not|isn't|is not|ruled out)\s+(an?\s+|any\s+)?"
    r"(cyber[\s-]?attack|cyber[\s-]?related|cyber|hack|attack|malicious)", re.I)
CYBER_WORDS = re.compile(r"ransomware|cyber[\s-]?attack|hack(ed|ers?)?|breach|ddos|malware|threat actor", re.I)
PEOPLE_RE = re.compile(r"(\d[\d,.]*)\s*(million|billion|thousand|m\b|bn\b|k\b)", re.I)
ALIASES = {"azure": "Microsoft Azure", "aws": "Amazon Web Services", "amazon web services": "Amazon Web Services",
           "zelle": "Zelle (Early Warning Services)", "early warning": "Zelle (Early Warning Services)",
           "gcp": "Google Cloud", "php": "PHP runtime (open source)"}


def _keyword_clerk(text, vendor_names=(), org_names=()):
    t = text or ""
    low = t.lower()
    negated = bool(NEGATED_CYBER.search(t))
    cyber = bool(CYBER_WORDS.search(t)) and not negated

    if cyber:
        cause = "Cyberattack"
    elif re.search(r"patch|update|upgrade|roll ?out|deploy|release|configuration|config\b|maintenance|migration|install", low):
        cause = "Change/Patch"
    elif re.search(r"data ?cent(er|re)|power|fire|cooling|fiber cut|cable cut|facilit", low):
        cause = "Physical/Data Center"
    elif re.search(r"\bbug\b|defect|latent|race condition|software (issue|error|glitch)", low):
        cause = "Latent Defect"
    elif re.search(r"legacy|capacity|excess(ive)? (data )?traffic|overload|demand", low):
        cause = "Capacity/Legacy"
    elif re.search(r"third[- ]party|upstream|provider|vendor|not (directly )?affected|downstream", low):
        cause = "Third-Party Cascade"
    else:
        cause = "Unknown"

    change_type = None
    if re.search(r"security patch|vulnerabilit|cve-|hotfix", low):
        change_type = "Security Patch"
    elif re.search(r"configuration|config\b|setting", low):
        change_type = "Config Change"
    elif re.search(r"router|switch|hardware|network equipment|installation", low):
        change_type = "Hardware/Network"
    elif re.search(r"capacity|scal(e|ing)", low):
        change_type = "Capacity Change"
    elif re.search(r"update|upgrade|release|roll ?out|deploy", low):
        change_type = "Software Update"

    vendors = []
    for name in vendor_names:
        first = name.split(" (")[0].lower()
        if first and first in low and name not in vendors:
            vendors.append(name)
    for alias, name in ALIASES.items():
        if re.search(r"\b" + re.escape(alias) + r"\b", low) and name not in vendors:
            if not vendor_names or name in vendor_names:
                vendors.append(name)

    org = None
    for name in sorted(org_names, key=len, reverse=True):
        if name.lower() in low and not name.startswith("Composite"):
            org = name
            break

    people = None
    m = PEOPLE_RE.search(t)
    if m:
        try:
            n = float(m.group(1).replace(",", ""))
            unit = m.group(2).lower()
            people = int(n * {"million": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9,
                              "thousand": 1e3, "k": 1e3}[unit])
        except (ValueError, KeyError):
            people = None

    if re.search(r"nationwide|ground stop|global(ly)?|worldwide", low) or (people or 0) >= 50_000_000:
        severity = 5
    elif re.search(r"millions|national|major", low) or (people or 0) >= 1_000_000:
        severity = 4
    elif re.search(r"some customers|minor|brief|partial", low):
        severity = 2
    else:
        severity = 3

    cves = sorted({c.upper() for c in CVE_RE.findall(t)})
    bits = [f"cause looks like {cause}"]
    if negated:
        bits.append("the statement rules out a cyberattack")
    if change_type:
        bits.append(f"a {change_type.lower()} is mentioned")
    if cves:
        bits.append(f"CVEs named: {', '.join(cves)}")
    return {
        "org_name": org, "cause_category": cause, "cyber_confirmed": cyber,
        "change_type": change_type, "vendors": vendors, "cves": cves,
        "severity": severity, "people_affected": people,
        "summary": "Keyword rules: " + "; ".join(bits) + ". Review before saving.",
    }


def clerk_extract(statement_text, vendor_names=(), org_names=()):
    """Statement or news paragraph -> (fields dict, generated_by). Fields:
    org_name, cause_category, cyber_confirmed, change_type, vendors, cves,
    severity, people_affected, summary. Always returns a dict."""
    text = (statement_text or "").strip()
    if not text:
        return _keyword_clerk(""), "Offline Template"
    prompt = ("Known vendors (use these exact names if mentioned): " + ", ".join(vendor_names) +
              "\nKnown organizations: " + ", ".join(n for n in org_names if not n.startswith("Composite")) +
              "\n\nStatement:\n" + text[:6000])
    try:
        out = json.loads(_ask(CLERK_SYSTEM, prompt, CLERK_SCHEMA, "clerk_fields"))
        if out.get("cause_category") not in CAUSES:
            raise ValueError("bad cause")
        out["severity"] = max(1, min(5, int(out.get("severity") or 3)))
        out["cves"] = sorted({c.upper() for c in out.get("cves", []) if CVE_RE.fullmatch(c)}
                             | {c.upper() for c in CVE_RE.findall(text)})
        return out, "LLM"
    except Exception:
        return _keyword_clerk(text, vendor_names, org_names), "Offline Template"


# ---------------------------------------------------------------------
# 2. The judge: results -> plain-English ruling
# ---------------------------------------------------------------------

def _p(p):
    import stats
    return stats.fmt_p(p)


def _template_ruling(case, r):
    t, v, g = r["timing"], r["vendor"], r["trigger"]
    ruling = r["verdict"]["ruling"]
    n_out, n_ind, n_org = r["n_rows"], r["n_independent"], r["n_orgs"]
    days = r["window_days"]
    top = v.get("top_vendor")
    s = [f"Ruling: {ruling}."]
    if ruling == "Coincidence":
        if n_out <= 1:
            s.append(f"A single outage cannot be a cluster (timing p = {_p(t['p'])}).")
        else:
            s.append(f"{n_out} outages in {days} days is within the normal range: about "
                     f"{t['lambda']:.2f} are expected, and p = {_p(t['p'])}.")
        s.append("The court does not look for a shared cause when the timing itself is ordinary.")
    else:
        s.append(f"{n_out} outages ({n_ind} independent) in {days} days when about {t['lambda']:.2f} are "
                 f"normal is {t['one_in']} by chance (p = {_p(t['p'])}), so this is not a coincidence.")
        if top:
            s.append(f"The most shared vendor, {top['name']}, reaches {top['k']} of {n_org} organizations "
                     f"(p = {_p(v['p'])} after correcting for {v['inputs']['m_vendors_tested']} vendors).")
        else:
            s.append("There is no dependency data to test for a shared vendor.")
        s.append(f"{g['inputs']['m']} of {g['inputs']['n']} independent outages followed a change within 72 hours, "
                 f"against {g['expected']:.1f} expected (p = {_p(g['p'])})"
                 + (f"; {r['top_cve_code']} appears at several of them." if r.get("top_cve_code") else "."))
        if ruling == "Common Cause":
            s.append(f"A shared dependency on {top['name']} is the best explanation; confirming that it had an "
                     "incident in the window would close the case.")
        elif ruling == "Common Pressure":
            s.append("The outages track a wave of changes rather than one failed vendor; change logs from the "
                     "remaining organizations would strengthen or weaken this ruling.")
        else:
            nxt = r.get("collect_next") or []
            s.append("Neither a shared vendor nor a change wave explains it yet. Next: "
                     + (nxt[0] if nxt else "collect dependency and change data for these organizations."))
    s.append("Dependency and change data marked Illustrative are modeled, not reported.")
    return " ".join(s)


def explain_verdict(case, results):
    """Plain-English ruling for the watchdog board -> (text, generated_by)."""
    r = results
    t, v, g = r["timing"], r["vendor"], r["trigger"]
    top = v.get("top_vendor")
    facts = {
        "case": case["title"], "window_days": r["window_days"],
        "ruling": r["verdict"]["ruling"],
        "outages_on_trial": r["n_rows"], "independent_outages": r["n_independent"],
        "organizations": [row["org_name"] for row in r["rows"]],
        "timing": {"expected_lambda": round(t["lambda"], 3), "p": _p(t["p"]), "odds": t["one_in"],
                   "p_independent_only": _p(t["p_independent"])},
        "shared_vendor": ({"top_vendor": top["name"], "orgs_using_it": top["k"], "of": r["n_orgs"],
                           "market_share": top["share"], "p_corrected": _p(v["p"]),
                           "vendors_tested": v["inputs"]["m_vendors_tested"]} if top else None),
        "trigger": {"preceded_by_change": g["inputs"]["m"], "of": g["inputs"]["n"],
                    "background_rate": round(g["inputs"]["r"], 3), "p": _p(g["p"]),
                    "shared_cve": r.get("top_cve_code")},
        "fingerprint_relatedness_0_100": (round(r["relatedness_index"], 1)
                                          if r.get("relatedness_index") is not None else None),
        "fisher_combined_p": _p(r.get("p_fisher")),
        "collect_next": r.get("collect_next", [])[:3],
    }
    prompt = "Write the ruling for this case using only these numbers:\n" + json.dumps(facts, indent=2)
    try:
        text = _ask(JUDGE_SYSTEM, prompt)
        return text, "LLM"
    except Exception:
        return _template_ruling(case, results), "Offline Template"
