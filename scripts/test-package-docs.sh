#!/usr/bin/env bash
set -euo pipefail

archive="$(find dist -maxdepth 1 -name 'flatnotes-*.tar.gz' -print -quit)"
if [[ -z "$archive" ]]; then
  echo "Application archive not found." >&2
  exit 1
fi

archive_contents="$(tar -tzf "$archive")"

for file in \
  "flatnotes/README.md" \
  "flatnotes/readme-it.md" \
  "flatnotes/CONTRIBUTING.md" \
  "flatnotes/EDITION" \
  "flatnotes/wiki/Editions-and-Releases.md" \
  "flatnotes/wiki/Home.md" \
  "flatnotes/wiki/Encrypted-Notes.md" \
  "flatnotes/wiki/API-Reference.md" \
  "flatnotes/wiki/Security-and-Cryptography.md" \
  "flatnotes/wiki/Operations-and-Backup.md"; do
  if ! grep -Fxq "$file" <<< "$archive_contents"; then
    echo "Missing release documentation: $file" >&2
    exit 1
  fi
done

for source in wiki/*.md; do
  if ! grep -Fxq "flatnotes/$source" <<< "$archive_contents"; then
    echo "Missing release wiki page: $source" >&2
    exit 1
  fi
done

packaged_edition="$(tar -xOzf "$archive" flatnotes/EDITION)"
expected_edition="$(cat .github/edition)"
if [[ "$packaged_edition" != "$expected_edition" ]]; then
  echo "Application archive contains the wrong edition marker." >&2
  exit 1
fi

echo "Application archive includes edition metadata, contributor guidance and every wiki Markdown page."
