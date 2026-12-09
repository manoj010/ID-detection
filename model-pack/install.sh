#!/usr/bin/env bash
# Copies the model files in this folder to where ID Verify reads them, and checks every file.
#   ./model-pack/install.sh        (run from anywhere)
# Safe to run again: files that are already in place and correct are skipped.
set -euo pipefail

pack="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$pack")"
bad=0; copied=0; skipped=0

# pack folder -> destination (relative to the project folder)
maps=("docuguard:models" "insightface/models/buffalo_l:storage/insightface/models/buffalo_l")

want_hash() { grep -F " *$1" "$pack/CHECKSUMS.sha256" | cut -d' ' -f1 || true; }
file_hash() { sha256sum "$1" | cut -d' ' -f1; }

for m in "${maps[@]}"; do
  from="${m%%:*}"; to="${m##*:}"
  if [ ! -d "$pack/$from" ]; then echo "Missing in the pack: $from" >&2; bad=$((bad+1)); continue; fi
  mkdir -p "$root/$to"
  for f in "$pack/$from"/*; do
    [ -f "$f" ] || continue
    name="$(basename "$f")"; want="$(want_hash "$from/$name")"; target="$root/$to/$name"
    if [ -f "$target" ] && [ -n "$want" ] && [ "$(file_hash "$target")" = "$want" ]; then skipped=$((skipped+1)); continue; fi
    cp "$f" "$target"
    if [ -n "$want" ] && [ "$(file_hash "$target")" != "$want" ]; then
      echo "Checksum mismatch: $from/$name (download it again)" >&2; bad=$((bad+1))
    else
      copied=$((copied+1)); echo "copied  $to/$name"
    fi
  done
done

if ls "$pack"/docshield/*.gguf >/dev/null 2>&1; then
  lm="$HOME/.lmstudio/models/local/docshield-7b"; mkdir -p "$lm"
  for f in "$pack"/docshield/*.gguf; do cp "$f" "$lm/"; echo "copied  $lm/$(basename "$f")"; done
else
  echo "No DocShield .gguf in model-pack/docshield. See model-pack/README.md if this machine runs DocShield itself."
fi

echo; echo "$copied copied, $skipped already in place, $bad problem(s)."
[ "$bad" -eq 0 ] || exit 1
echo "Next: docker compose up -d --build   (or ./start.sh without Docker)"
