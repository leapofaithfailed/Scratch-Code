#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ "$#" -gt 0 ]; then
  PYTHONPATH="$SCRIPT_DIR" exec python3 -m scratchcode "$@"
fi

set --
while IFS= read -r source_file; do
  set -- "$@" "$source_file"
done <<EOF
$(find "$SCRIPT_DIR" \( -type d \( -name .git -o -name node_modules -o -name __pycache__ \) -prune \) -o -type f \( -name '*.sc' -o -name '*.scb' \) -print | sort)
EOF

if [ "$#" -eq 0 ]; then
  printf 'No .sc or .scb files found under %s\n' "$SCRIPT_DIR" >&2
  exit 1
fi

printf 'Choose a .sc or .scb source file:\n'
index=1
for source_file do
  printf '  %s) %s\n' "$index" "$source_file"
  index=$((index + 1))
done

selected_source=
while [ -z "$selected_source" ]; do
  printf 'Source number: '
  if ! IFS= read -r source_choice; then
    printf '\nNo selection received.\n' >&2
    exit 1
  fi
  index=1
  for source_file do
    if [ "$source_choice" = "$index" ]; then
      selected_source=$source_file
      break
    fi
    index=$((index + 1))
  done
  if [ -z "$selected_source" ]; then
    printf 'Choose one of the listed numbers.\n'
  fi
done

case "$selected_source" in
  *.scb)
    printf '\nCompiling a backend source as JavaScript.\n'
    target=backend
    ;;
  *)
printf '\nChoose an output type:\n'
printf '  1) Scratch project (.sb3)\n'
printf '  2) Web page (.html)\n'
printf '  3) Browser JavaScript (.js)\n'
printf '  4) Discord bot (.js)\n'
target=
while [ -z "$target" ]; do
  printf 'Target number: '
  if ! IFS= read -r target_choice; then
    printf '\nNo selection received.\n' >&2
    exit 1
  fi
  case "$target_choice" in
    1) target=scratch ;;
    2) target=html ;;
    3) target=js ;;
    4) target=discord ;;
    *) printf 'Choose 1, 2, 3, or 4.\n' ;;
  esac
done
    ;;
esac

printf 'Output file (leave empty for the default name): '
if ! IFS= read -r output_path; then
  printf '\nNo output selection received.\n' >&2
  exit 1
fi

if [ -n "$output_path" ]; then
  PYTHONPATH="$SCRIPT_DIR" exec python3 -m scratchcode "$selected_source" --target "$target" -o "$output_path"
fi
PYTHONPATH="$SCRIPT_DIR" exec python3 -m scratchcode "$selected_source" --target "$target"
