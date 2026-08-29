"""Audit every rate in the UCO BOQ back against the printed schedule, and re-do the
arithmetic in every Analysis-of-Rates build-up.

A rate that does not reconcile with the book, or a build-up whose components do not sum
to its stated cost, is reported. Nothing is corrected silently.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import tools  # noqa: E402

BASE = r"c:\Users\Hp\Desktop\rate analysis\harvest"
TOL = 0.01  # rupees


def load(name):
    p = os.path.join(BASE, name)
    if not os.path.exists(p):
        print(f"   (absent: {name})")
        return None
    return json.load(open(p, encoding="utf-8"))


def check_schedule_rates():
    print("=" * 72)
    print("A. RATE TRACEABILITY — every quoted rate against the printed schedule")
    print("=" * 72)
    fails = 0
    checked = 0

    civil = load("selected_civil_v2.json") or load("selected_civil.json") or []
    for r in civil:
        code, rate = r.get("selected_code"), r.get("selected_rate")
        if not code or rate is None:
            continue
        checked += 1
        try:
            res = tools.check_rate(code, float(rate), quoted_unit=r.get("selected_unit"), trade="civil")
            txt = json.dumps(res)
            ok = '"matches": true' in txt or abs(float(res.get("schedule_rate", rate)) - float(rate)) < TOL
        except Exception as e:
            ok, txt = False, str(e)
        if not ok:
            fails += 1
            print(f"  MISMATCH civil sn={r['sn']} {code} quoted {rate}: {txt[:220]}")

    enm = load("selected_enm_v2.json") or []
    for r in enm:
        for part in ("supply", "installation"):
            blk = r.get(part)
            if not blk or not blk.get("code"):
                continue
            checked += 1
            try:
                res = tools.check_rate(blk["code"], float(blk["rate"]),
                                       quoted_unit=blk.get("unit"), trade="enm")
                txt = json.dumps(res)
                ok = '"matches": true' in txt or abs(float(res.get("schedule_rate", blk["rate"])) - float(blk["rate"])) < TOL
            except Exception as e:
                ok, txt = False, str(e)
            if not ok:
                fails += 1
                print(f"  MISMATCH enm sn={r['sn']} {part} {blk['code']} quoted {blk['rate']}: {txt[:220]}")

    print(f"\n  checked {checked} rates, {fails} did not reconcile")
    return fails


def check_ar_arithmetic():
    print("\n" + "=" * 72)
    print("B. ANALYSIS OF RATES — component arithmetic")
    print("=" * 72)
    fails = 0
    for fname in ("analysis_of_rates_civil.json", "analysis_of_rates_proprietary.json",
                  "analysis_of_rates.json"):
        data = load(fname)
        if not data:
            continue
        for ar in data:
            comps = ar.get("components", [])
            bad_lines = []
            for c in comps:
                try:
                    expect = float(c["qty"]) * float(c["rate"])
                    if abs(expect - float(c["amount"])) > 0.5:
                        bad_lines.append(f"{c['desc'][:34]}: {c['qty']} x {c['rate']} = {expect:.2f}, stated {c['amount']}")
                except (KeyError, TypeError, ValueError):
                    bad_lines.append(f"{str(c)[:60]} — unparseable")
            total = sum(float(c.get("amount", 0)) for c in comps)
            stated = float(ar.get("cost_per_unit", 0))
            if abs(total - stated) > 0.5:
                bad_lines.append(f"SUM of components {total:.2f} != cost_per_unit {stated}")
            if bad_lines:
                fails += 1
                print(f"\n  {ar.get('ref')} — {str(ar.get('description'))[:56]}")
                for b in bad_lines:
                    print(f"      {b}")
    print(f"\n  {fails} build-ups with arithmetic problems")
    return fails


def check_coverage():
    print("\n" + "=" * 72)
    print("C. COVERAGE — every BOQ line must end with a price or an explicit gap")
    print("=" * 72)
    spec = json.load(open(r"c:\Users\Hp\Desktop\rate analysis\boq_items.json", encoding="utf-8"))
    priced = set()
    for fname, key in (("selected_civil_v2.json", "selected_code"), ("selected_civil.json", "selected_code")):
        for r in (load(fname) or []):
            if r.get(key) or r.get("make_ar"):
                priced.add(r["sn"])
    for r in (load("selected_enm_v2.json") or []):
        if (r.get("supply") or {}).get("code") or r.get("make_ar"):
            priced.add(r["sn"])
    for r in (load("analysis_of_rates_civil.json") or []):
        if r.get("for_sn"):
            priced.add(r["for_sn"])

    missing = [i["sn"] for i in spec["items"] if i["sn"] not in priced and i["trade"] != "ar"]
    print(f"  BOQ lines: {len(spec['items'])}, resolved: {len(priced)}")
    print(f"  UNRESOLVED (no code, no A/R): {missing}" if missing else "  every line resolved")
    return len(missing)


if __name__ == "__main__":
    a = check_schedule_rates()
    b = check_ar_arithmetic()
    c = check_coverage()
    print("\n" + "=" * 72)
    print(f"AUDIT RESULT — rate mismatches {a}, arithmetic faults {b}, unresolved lines {c}")
    print("=" * 72)
