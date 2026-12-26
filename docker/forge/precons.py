import gzip
import json
import sys
import time
import urllib.parse
import urllib.request

HEADERS = {"User-Agent": "MTG-Assistant-Gateway-CI/1.0", "Accept": "application/json"}
COUNT = 40


def get(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=120) as r:
        data = r.read()
    return json.loads(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)


def front(name: str) -> str:
    return name.split(" // ", 1)[0].strip().casefold()


def game_changers() -> set[str]:
    out: set[str] = set()
    url = "https://api.scryfall.com/cards/search?" + urllib.parse.urlencode(
        {"q": "is:gamechanger", "unique": "cards"}
    )
    while url:
        page = get(url)
        out.update(front(c["name"]) for c in page.get("data", []))
        url = page.get("next_page") if page.get("has_more") else None
        time.sleep(0.1)
    return out


def bracket_of(names: list[str], changers: set[str]) -> tuple[list[str], int]:
    held = sorted({n for n in names if front(n) in changers})
    return held, 2 if not held else 3 if len(held) <= 3 else 4


def main(path: str) -> None:
    listing = [
        d
        for d in get("https://mtgjson.com/api/v5/DeckList.json")["data"]
        if d.get("type") == "Commander Deck" and d.get("releaseDate")
    ]
    listing.sort(key=lambda d: d["releaseDate"], reverse=True)
    changers = game_changers()
    if len(changers) < 10:
        sys.exit(f"only {len(changers)} game changers from Scryfall; refusing to write")
    out = []
    for meta in listing:
        if len(out) >= COUNT:
            break
        deck = get(f"https://mtgjson.com/api/v5/decks/{meta['fileName']}.json")["data"]
        commanders = deck.get("commander") or []
        main = deck.get("mainBoard") or []
        if not 1 <= len(commanders) <= 2 or sum(c.get("count", 1) for c in commanders + main) != 100:
            continue
        names = [c["name"] for c in commanders + main]
        held, bracket = bracket_of(names, changers)
        out.append(
            {
                "name": meta["name"],
                "release_date": meta["releaseDate"],
                "commander": [c["name"] for c in commanders],
                "main": [[c.get("count", 1), c["name"]] for c in main],
                "game_changers": held,
                "bracket": bracket,
            }
        )
    if len(out) < 3:
        sys.exit(f"only {len(out)} complete Commander precons found; refusing to write")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(f"{len(out)} precons -> {path}: " + "; ".join(f"{d['name']} (bracket {d['bracket']})" for d in out))


if __name__ == "__main__":
    main(sys.argv[1])
