#!/usr/bin/env bash
# BiVox release orchestrator (staging copy — move to bivox/scripts/release.sh).
#
# Policy (agreed 2026-12-02):
#   • Code package (bivox_*.deb) ships on EVERY release — version = VER.
#   • Models package (bivox-models-ru-en_*.deb) ships ONLY when its payload
#     hash changed. Its version is INDEPENDENT (dist/models.ver).
#   • When models are unchanged, the release is CODE-ONLY and the notes carry
#     a permanent link to the models asset in the last release that shipped
#     them (GitHub release-download URLs are stable & never expire).
#
# Usage:
#   scripts/release.sh 0.2.7            # auto-detect models change via hash
#   scripts/release.sh 0.2.7 --force-models
#   BIVOX_NOTES=docs/RELEASE_v0.2.7.md scripts/release.sh 0.2.7
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD
VER=${1:?usage: release.sh <ver> [--force-models] [--dry-run]}
shift || true
FORCE=0; DRY=0
for f in "$@"; do
  case "$f" in
    --force-models) FORCE=1;;
    --dry-run) DRY=1;;
    *) echo "unknown flag: $f"; exit 2;;
  esac
done
TAG="v$VER"
OWNER=DirectX; SLUG=bivox
DL="https://github.com/$OWNER/$SLUG/releases/download"

echo "== 0. production-hygiene guards (D-023) =="
python3 tools/no_dev_paths_test.py
python3 tools/refusal_test.py
echo "guards PASS"

echo "== 1. build packages =="
if [ "$FORCE" = 1 ]; then export BIVOX_FORCE_MODELS=1; fi
# D-022 completeness: if the built models version was never attached to any
# release (models.shipped.ver mismatch), ship it WITHOUT a version bump
SHIPPED_VER=$(cat packaging/models.shipped.ver 2>/dev/null || echo 0.2.6)
CUR_VER=$(cat packaging/models.ver 2>/dev/null || echo 0.2.6)
if [ "$CUR_VER" != "$SHIPPED_VER" ]; then
  echo "models v$CUR_VER built but never shipped (release has v$SHIPPED_VER) — forcing ship"
  export BIVOX_MODELS_SHIP=1
fi
BIVOX_VERSION=$VER bash scripts/build_deb.sh

SKIP=$(cat dist/models.built)
MODELS_VER=$(cat packaging/models.ver 2>/dev/null || cat dist/models.ver 2>/dev/null)
CODE_DEB="dist/bivox_${VER}_amd64.deb"
MODELS_DEB="dist/bivox-models-ru-en_${MODELS_VER}_all.deb"

echo "== 2. resolve models link =="
if [ "$SKIP" = 1 ]; then
  echo "models UNCHANGED — code-only release; finding last models release…"
  MODELS_URL=$(gh release list --repo $OWNER/$SLUG --limit 30 \
    --json tagName -q '.[].tagName' | while read -r t; do
      name=$(gh release view "$t" --repo $OWNER/$SLUG \
        --json assets -q '.assets[].name' 2>/dev/null \
        | grep "^bivox-models-ru-en_" | head -1 || true)
      if [ -n "$name" ]; then echo "$DL/$t/$name"; break; fi
    done)
  if [ -z "${MODELS_URL:-}" ]; then
    echo "ERROR: no prior release with a models asset — cannot do code-only."; exit 1
  fi
  echo "models link: $MODELS_URL"
else
  MODELS_URL="$DL/$TAG/$(basename "$MODELS_DEB")"
  echo "models CHANGED — this release ships bivox-models-ru-en_$MODELS_VER"
fi

echo "== 3. release notes =="
NOTES=${BIVOX_NOTES:-docs/RELEASE_$TAG.md}
if [ ! -f "$NOTES" ]; then
  { echo "# BiVox $TAG"; echo ""; echo "_Stub — fill the changelog before publishing._"; } > "$NOTES"
fi
# append the install matrix exactly once (marker-guarded, re-runnable)
if ! grep -q "<!-- bivox-install-matrix -->" "$NOTES"; then
{
  echo ""
  echo "<!-- bivox-install-matrix -->"
  echo "## Install"
  echo ""
  echo "| Component | Package |"
  echo "| --- | --- |"
  echo "| Engine (code) | \`$(basename "$CODE_DEB")\` (this release) |"
  if [ "$SKIP" = 1 ]; then
    echo "| Models (unchanged, v$MODELS_VER) | [$MODELS_URL]($MODELS_URL) — already installed if you have any BiVox ≥ 0.2.6 |"
  else
    echo "| Models (updated, v$MODELS_VER) | \`$(basename "$MODELS_DEB")\` (this release) |"
  fi
  echo ""
  echo "\`\`\`bash"
  echo "sudo apt install ./bivox_${VER}_amd64.deb"
  if [ "$SKIP" != 1 ]; then
    echo "sudo apt install ./bivox-models-ru-en_${MODELS_VER}_all.deb"
  fi
  echo "systemctl --user daemon-reload"
  echo "systemctl --user restart bivox-core bivox-hotkey"
  echo "\`\`\`"
} >> "$NOTES"
fi

echo "== 4. tag + push =="
if [ "$SKIP" = 1 ]; then
  CHANGE="code-only (models unchanged, v$MODELS_VER linked)"
else
  CHANGE="code + models v$MODELS_VER"
fi
if [ "$DRY" = 1 ]; then
  echo "[dry-run] would: git add -A && git commit -m 'release: BiVox $TAG — $CHANGE'"
  echo "[dry-run] would: git tag -a $TAG && git push origin main $TAG"
  echo "[dry-run] notes written to $NOTES (inspect before real run)"
else
  git add -A
  git -c user.name=denis -c user.email=denis@localhost commit -q -m "release: BiVox $TAG — $CHANGE" || echo "(nothing to commit)"
  git tag -a "$TAG" -m "BiVox $TAG" -f
  git push origin main
  git push origin "$TAG" -f

  echo "== 5. create GitHub Release =="
  ASSETS=("$CODE_DEB")
  [ "$SKIP" = 0 ] && ASSETS+=("$MODELS_DEB")
  # SHA256SUMS must cover EXACTLY this release's assets (dist/ holds old debs)
  (cd dist && sha256sum $(basename "${ASSETS[@]}") > SHA256SUMS)
  ASSETS+=(dist/SHA256SUMS)
  gh release create "$TAG" --repo $OWNER/$SLUG \
    --title "BiVox $TAG — engine update" \
    --notes-file "$NOTES" \
    "${ASSETS[@]}"

  # record where THIS models version is hosted (git-tracked; shipped code pkgs
  # embed it so doctor prints the exact repair URL) + which version is shipped
  if [ "$SKIP" = 0 ]; then
    echo "$MODELS_VER" > packaging/models.shipped.ver
    echo "$MODELS_URL" > packaging/models.url
    git add packaging/models.url packaging/models.shipped.ver
    git -c user.name=denis -c user.email=denis@localhost commit -q \
      -m "chore(packaging): models $MODELS_VER hosted at $TAG (shipped.ver recorded)" || true
    git push origin main 2>&1 | tail -1
  fi

  echo "== done =="
  echo "https://github.com/$OWNER/$SLUG/releases/tag/$TAG"
  [ "$SKIP" = 1 ] && echo "models (unchanged, served from): $MODELS_URL" || true
fi
