from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mission_enemies
from karten import karten
from services.card_validation import summarize_validation_issues, validate_cards, validate_mission_enemies


def main() -> int:
    enemies = mission_enemies.all_mission_enemies()
    issues = validate_cards(karten) + validate_mission_enemies(enemies)
    if issues:
        print("Probleme gefunden:")
        print(summarize_validation_issues(issues, max_items=None))
        return 1
    print(f"karten.py ist valide ({len(karten)} Karten), mission_enemies.py auch ({len(enemies)} Gegner).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
