#!/usr/bin/env bash
# Compile the app's Tailwind CSS (replaces the in-browser Play CDN, which compiled CSS on every
# page load and re-scanned the DOM on every large render). Tailwind v3, default config — the same
# version line the Play CDN served. Scans the page and its modules for class names; every class
# in this app is written out whole in that source, never assembled from fragments.
#
# Output is gitignored and built by deploy.sh / deploy-staging.sh. When it is absent (a fresh
# checkout, ./run_local.sh) server._index_html falls back to the Play CDN, so nothing breaks.
set -euo pipefail
cd "$(dirname "$0")/.."
npx -y tailwindcss@3.4.17 \
  --input scripts/tailwind.in.css \
  --content 'apps_script/Preview.html,apps_script/modules/*.js' \
  --output apps_script/tailwind.build.css --minify 2>&1 | grep -v "^$" | grep -vi "browserslist" || true
test -s apps_script/tailwind.build.css
echo "✓ built apps_script/tailwind.build.css ($(wc -c < apps_script/tailwind.build.css | tr -d ' ') bytes)"
