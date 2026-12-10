#!/usr/bin/env bash
# One-step setup for a new Linux / macOS computer.   ./setup.sh
#
#   1. checks Docker is running
#   2. installs the model pack (model-pack/ -> models/ and storage/insightface/), checking every file
#   3. creates .env and asks for the DocShield address (skip with --docshield-url / press Enter)
#   4. docker compose up -d --build, waits until the server answers, and prints how to open it
#
# Safe to run again. Options:
#   --docshield-url http://192.168.1.5:1234   --docshield-key TOKEN   --docshield-model docshield-7b@q8_0
#   --open-access   no API key (only on a computer nobody else can reach)
#   --no-start      do steps 1-3 only
set -euo pipefail
cd "$(dirname "$0")"

url=""; key=""; model=""; open=0; start=1
while [ $# -gt 0 ]; do
  case "$1" in
    --docshield-url) url="${2:-}"; shift 2 ;;
    --docshield-key) key="${2:-}"; shift 2 ;;
    --docshield-model) model="${2:-}"; shift 2 ;;
    --open-access) open=1; shift ;;
    --no-start) start=0; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 1 ;;
  esac
done

step() { printf '\n== %s\n' "$1"; }
fail() { printf '\n%s\n' "$1" >&2; exit 1; }
get_env() { grep -E "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '\r' || true; }
set_env() {  # set_env NAME VALUE: replace the line or add it
  if grep -qE "^$1=" .env; then
    tmp="$(mktemp)"; awk -v n="$1" -v v="$2" 'BEGIN{FS=OFS="="} $1==n {print n "=" v; next} {print}' .env > "$tmp" && cat "$tmp" > .env && rm -f "$tmp"
  else printf '%s=%s\n' "$1" "$2" >> .env; fi
}

step "1/4 Docker"
command -v docker >/dev/null 2>&1 || fail "Docker is not installed. Install Docker (https://docs.docker.com/engine/install/), then run this again."
docker info >/dev/null 2>&1 || fail "Docker is installed but not running (or you need sudo / the docker group). Start it, then run this again."
echo "Docker is running."

step "2/4 Model files"
pth=$(ls models/*.pth 2>/dev/null | wc -l | tr -d " " || true)
if [ -d model-pack/docuguard ]; then
  bash ./model-pack/install.sh || fail "The model pack has problems (see above). Download it again."
elif [ "$pth" -ge 8 ]; then
  echo "Models already in models/ ($pth files)."
else
  fail "No model files found. Download the model pack (https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing), unzip it into this folder so model-pack/docuguard exists, then run this again."
fi

step "3/4 Settings (.env)"
if [ ! -f .env ]; then cp .env.example .env; echo "Created .env"; else echo ".env already exists (kept)."; fi
[ -n "$url" ] && set_env DOCSHIELD_BASE_URL "$url"
[ -n "$key" ] && set_env DOCSHIELD_API_KEY "$key"
[ -n "$model" ] && set_env DOCSHIELD_MODEL "$model"
[ "$open" = 1 ] && set_env ALLOW_OPEN_ACCESS true
if [ -z "$(get_env DOCSHIELD_BASE_URL)" ] && [ -t 0 ]; then
  echo "DocShield reads the document text. Where is it? (the LM Studio / ngrok address, e.g. https://xxxx.ngrok-free.app)"
  read -r -p "DocShield URL (Enter to use LM Studio on this computer, port 1234): " u || true
  if [ -n "${u:-}" ]; then
    set_env DOCSHIELD_BASE_URL "$u"
    if [ -z "$(get_env DOCSHIELD_API_KEY)" ]; then
      read -r -p "DocShield key (Enter if it needs none): " k || true
      [ -n "${k:-}" ] && set_env DOCSHIELD_API_KEY "$k"
    fi
  fi
fi
d="$(get_env DOCSHIELD_BASE_URL)"; echo "DocShield: ${d:-LM Studio on this computer (http://host.docker.internal:1234)}"
if [ "$(get_env ALLOW_OPEN_ACCESS)" = true ]; then echo "API key:   none (open access)"
elif [ -n "$(get_env API_KEY)" ]; then echo "API key:   from .env"; else echo "API key:   generated on first start"; fi
[ "$start" = 1 ] || { echo; echo "Stopped before starting (--no-start). Next: docker compose up -d --build"; exit 0; }

step "4/4 Starting (the first build downloads PyTorch, about 5-15 minutes)"
docker compose up -d --build
port="$(get_env PORT)"; port="${port:-8100}"
printf 'Waiting for the server'
health=""
for _ in $(seq 1 90); do
  health="$(curl -fsS --max-time 5 "http://localhost:$port/health" 2>/dev/null || true)"
  [ -n "$health" ] && break
  printf '.'; sleep 2
done
echo
[ -n "$health" ] || fail "The server did not answer in 3 minutes. See: docker compose logs api"

printf '\nReady: http://localhost:%s\n' "$port"
echo "$health" | python3 -c "
import sys, json
h = json.load(sys.stdin)
d = h['docshield']
print('  database %s · image check models %s · text check %s' % (h['database'], h['docuguard']['builtin_models'],
      'off' if not d['enabled'] else 'online' if d.get('working') else 'NOT answering (check the DocShield URL in Settings)'))
" 2>/dev/null || true
echo '  Sign in:  superadmin / superadmin on a new database. Change this password at once (My account).'
if echo "$health" | grep -q '"auth_required":true'; then
  k="$(docker compose logs api 2>/dev/null | grep 'generated key' | tail -1 | sed -n 's/.*asks for it): \([^ ]*\).*/\1/p')"
  if [ -n "$k" ]; then echo "  API key: $k   (for API calls)"
  else echo '  API key for API calls: API_KEY in .env, or docker compose logs api | grep "generated key"'; fi
fi
