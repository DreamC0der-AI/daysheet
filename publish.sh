#!/bin/sh
# Save the newest edition to GitHub, which then puts it online. Run it after daily.sh.
# It uploads only news/ and site/. If it finds saved changes to anything else, it stops.
set -eu
cd "$(dirname "$0")"

git add news site
if ! git diff --cached --quiet -- news site; then
  git commit --quiet -m "Edition of $(date -u +%Y-%m-%d)" -- news site
fi

git fetch --quiet origin main
if [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ]; then
  echo "There is no new edition to publish."
  exit 0
fi
if ! git merge-base --is-ancestor origin/main HEAD; then
  echo "GitHub has changes that are not here. Run 'git pull --rebase', then try again." >&2
  exit 1
fi
if [ -n "$(git log --format=%h origin/main..HEAD -- . ':!news' ':!site')" ]; then
  echo "There are unpublished changes to other files. Check them and run 'git push' yourself." >&2
  exit 1
fi
git push --quiet origin HEAD:main
echo "Published. The site updates in a minute or two."
