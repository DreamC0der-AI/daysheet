#!/bin/sh
# Save the newest edition to GitHub. Run it after daily.sh.
# It uploads only news/ and site/, never changes to the scripts.
set -eu
cd "$(dirname "$0")"

git add news site
if git diff --cached --quiet -- news site; then
  echo "There is no new edition to save."
  exit 0
fi
git commit --quiet -m "Edition of $(date -u +%Y-%m-%d)" -- news site
git push origin HEAD:main
