"""Rebuild the README's Screenshots section from the images that actually exist. Safe to re-run."""
import pathlib
import re

SHOTS = [  # (file, caption, alt text, required)
    ("02-dashboard-approved.png", "After approving a ring: one ring approved, one pending, with the audit-log line", "approved", True),
    ("03-radar-list.png", "The shared IP added to the Radar list by the API", "radar list", True),
    ("04-engine-verdicts.png", "Engine verdicts as a ring grows from 3 to 6 accounts", "engine verdicts", False),
    ("06-benchmark.png", "Label-free benchmark on Kaggle Fraud_Data.csv", "benchmark", True),
    ("08-evidence-summary.png", "Why flagged panel, top: cited AI summary, how it was caught, score breakdown", "evidence summary", True),
    ("09-evidence-facts.png", "Why flagged panel, bottom: numbered facts, members, what approving changes", "evidence facts", True),
]
d = pathlib.Path("docs/screenshots")
p = pathlib.Path("README.md"); s = p.read_text()

present = [x for x in SHOTS if (d / x[0]).exists()]
blocks = [f"**{cap}**\n\n![{alt}](docs/screenshots/{f})\n" for f, cap, alt, _ in present]
section = "## Screenshots\n\n" + "\n".join(blocks) + "\n"

pat = re.compile(r"## Screenshots\n.*?(?=\n## )", re.S)
if pat.search(s):
    s = pat.sub(lambda m: section.rstrip() + "\n", s, count=1)
else:
    for anchor in ("## Benchmark", "## Testing"):
        if anchor in s:
            s = s.replace(anchor, section + anchor, 1)
            break
    else:
        raise SystemExit("no Screenshots, Benchmark or Testing heading found; send me your section headings")
p.write_text(s)

print(f"README now shows {len(present)} screenshots:")
for f, *_ in present:
    print("  +", f)
for f, _, _, req in SHOTS:
    if not (d / f).exists():
        print(("  MISSING (needed): " if req else "  not present (optional): ") + f)
known = {x[0] for x in SHOTS}
extra = sorted(x.name for x in d.glob("*.png") if x.name not in known) if d.exists() else []
for e in extra:
    print("  not in README (unknown name):", e)
