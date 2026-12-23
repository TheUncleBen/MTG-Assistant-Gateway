#!/usr/bin/env bash
# CI smoke test of a Forge image (.github/workflows/forge-image.yml): drops to PUID/PGID, answers
# /health with Forge's card count, resolves card names, and plays one two-player game to the end.
#   scripts/ci_smoke_forge.sh <local image tag>
set -eux
docker run -d --name forge -p 18100:8000 -e PUID=1234 -e PGID=1234 -e FORGE_XMX=1g "$1"
for i in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:18100/health; then break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:18100/health | python3 -c 'import json,sys; h=json.load(sys.stdin); print(h); sys.exit(h["cards"] < 30000)'
docker exec forge grep '^Uid:' /proc/1/status | grep -qw 1234
# the memory guards' choom (util-linux) is in the image and works for the unprivileged user
docker exec -u 1234:1234 forge choom -n 1000 -- cat /proc/self/oom_score_adj | grep -qx 1000
echo "Idle:"; docker stats --no-stream --format '{{.MemUsage}}' forge
curl -fsS -X POST http://127.0.0.1:18100/check -H 'Content-Type: application/json' \
  -d '{"names":["liesa, forgotten archangel","Fire // Ice","Not A Real Card"]}' \
  | python3 -c 'import json,sys; r=json.load(sys.stdin)["resolved"]; print(r); sys.exit(not (r["liesa, forgotten archangel"]=="Liesa, Forgotten Archangel" and r["Fire // Ice"] and r["Not A Real Card"] is None))'
red='[[24,"Mountain"],[4,"Raging Goblin"],[4,"Goblin Piker"],[4,"Hill Giant"],[4,"Gray Ogre"],[4,"Lightning Bolt"],[4,"Shock"],[4,"Goblin Raider"],[4,"Bloodrock Cyclops"],[4,"Fire Elemental"]]'
green='[[24,"Forest"],[4,"Grizzly Bears"],[4,"Llanowar Elves"],[4,"Giant Growth"],[4,"Craw Wurm"],[4,"Runeclaw Bear"],[4,"Giant Spider"],[4,"Elvish Warrior"],[4,"Trained Armodon"],[4,"Spined Wurm"]]'
# run_job <json body> <expected games>: submit, wait (polling memory) and check every game finished.
run_job() {
  job=$(curl -fsS -X POST http://127.0.0.1:18100/jobs -H 'Content-Type: application/json' -d "$1" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
  for i in $(seq 1 240); do
    view=$(curl -fsS "http://127.0.0.1:18100/jobs/$job")
    state=$(echo "$view" | python3 -c 'import json,sys; print(json.load(sys.stdin)["state"])')
    echo "$state $(docker stats --no-stream --format '{{.MemUsage}} {{.CPUPerc}}' forge)"
    case "$state" in queued|running) sleep 5 ;; *) break ;; esac
  done
  echo "$view" | python3 -m json.tool
  echo "$view" | python3 -c 'import json,sys; v=json.load(sys.stdin); n=int(sys.argv[1]); sys.exit(not (v["state"]=="done" and v["games_done"]==n and all(r["winner"] or r["draw"] for r in v["results"])))' "$2"
}
run_job "{\"format\":\"Constructed\",\"games\":2,\"decks\":[{\"main\":$red},{\"main\":$green}]}" 2
# One four-player Commander game between the newest bundled precons: the realistic Pi load.
precons=$(curl -fsS http://127.0.0.1:18100/precons | python3 -c 'import json,sys; p=json.load(sys.stdin)["precons"]; print(json.dumps([{"precon": d["name"]} for d in p[:4]]))')
seed=$(python3 -c 'import secrets; print(secrets.randbelow(2**53))')
run_job "{\"format\":\"Commander\",\"games\":1,\"seed\":$seed,\"decks\":$precons}" 1
echo "$view" | python3 -c 'import json,sys; h=json.load(sys.stdin)["header"]; print("HEADER:", h); sys.exit(f" seed {sys.argv[1]}" not in h)' "$seed"
deck=$(echo "$precons" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)[:1]))')
openings=""
for games in 3 1; do
  seed=$(python3 -c 'import secrets; print(secrets.randbelow(2**53))')
  run_job "{\"format\":\"Commander\",\"games\":$games,\"seed\":$seed,\"parallel\":2,\"decks\":$deck,\"solo\":{\"until_turn\":3,\"game_seconds\":15}}" "$games"
  openings="$openings$(echo "$view" | python3 -c 'import json,sys; [print(json.dumps(r["solo"]["opening"])) for r in json.load(sys.stdin)["results"]]')
"
done
echo "$openings" | python3 -c '
import json, sys
games = [json.loads(line) for line in sys.stdin if line.strip()]
for n, opening in enumerate(games, 1):
    print(f"GAME {n} OPENING:", opening)
same = [(a + 1, b + 1) for a in range(len(games)) for b in range(a + 1, len(games)) if games[a] == games[b]]
print("SAME OPENINGS:", same or "none")
sys.exit(len(games) != 4 or not all(len(g) > 1 for g in games) or bool(same))
'
docker logs forge | tail -20
docker rm -f forge
