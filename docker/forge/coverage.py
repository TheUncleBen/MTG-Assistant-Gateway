import json
import sys

import forge_service

pool = json.loads(open(sys.argv[1], encoding="utf-8").read())
floor = float(sys.argv[2]) if len(sys.argv) > 2 else 99.5
words = sys.argv[3] if len(sys.argv) > 3 else "legal cards"
missing = sorted(n for n in pool if forge_service.resolve(n) is None)
share = 100 * (len(pool) - len(missing)) / len(pool)
print(f"Forge {forge_service.VERSION}: {len(pool) - len(missing)} of {len(pool)} {words} ({share:.2f}%)")
print("MISSING: " + "; ".join(missing))
if share < floor:
    sys.exit(f"coverage {share:.2f}% is below the {floor}% floor")
