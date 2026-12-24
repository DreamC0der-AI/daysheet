#!/bin/sh
# Collect the last 24 hours of news with Horizon, write the story pages, check the facts, find and save photos,
# then rebuild the site.
# The AI work uses the Claude plan signed in to Claude Code on this computer.
# Extra options go to Horizon, for example: ./daily.sh --hours 48
set -eu
cd "$(dirname "$0")"

# The Horizon version this project was tested with. It gets its final name only once that version is in place.
if [ ! -d horizon ]; then
  rm -rf horizon.part
  git clone --quiet https://github.com/Thysrael/Horizon.git horizon.part
  git -C horizon.part checkout --quiet 570e8677a47a4dc12c54f22a9a46e44db354f1db
  mv horizon.part horizon
fi

uv run --python 3.12 --directory horizon python ../run_horizon.py --data-dir ../news "$@"
uv run --python 3.12 --directory horizon python ../write_pages.py ||
  echo "The story pages were not written. The front page links to the original reports instead." >&2
uv run --python 3.12 --directory horizon python ../check_facts.py ||
  echo "The fact-check did not work, so today's stories are unchecked. See README.md to try again." >&2
uv run --python 3.12 --directory horizon python ../pictures.py ||
  echo "Photo search failed. Building the page without new photos." >&2
python3 save_photos.py ||
  echo "Photos were not saved. The page links to them on Wikimedia instead." >&2
python3 build.py
