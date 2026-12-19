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
$(find "$SCRIPT_DIR" \( -type d \( -name .git -o -name node_modules -o -name __pycache__ \) -prune \) -o -type f \( -name '*.sc' -o -name '*.scb' -o -name '*.scj' \) -print | sort)
EOF

if [ -d "$SCRIPT_DIR/projects" ]; then
  while IFS= read -r project_dir; do
    if find "$project_dir" -maxdepth 1 -type f -name '*.scj' -print -quit | grep -q .; then
      set -- "$@" "$project_dir"
    fi
  done <<EOF
$(find "$SCRIPT_DIR/projects" -mindepth 1 -maxdepth 1 -type d -print | sort)
EOF
fi

if [ "$#" -eq 0 ]; then
  printf 'No .sc, .scb, or .scj files found under %s\n' "$SCRIPT_DIR" >&2
  exit 1
fi

printf 'Choose a ScratchCode source file:\n'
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

if [ -d "$selected_source" ]; then
  printf '\nCompiling all .scj files in this project folder into one JAR.\n'
  target=jar
else
case "$selected_source" in
  *.scb)
    printf '\nCompiling a backend source as JavaScript.\n'
    target=backend
    ;;
  *.scj)
    printf '\nChoose a Java output type:\n'
    printf '  1) Java source (.java)\n'
    printf '  2) Runnable Java archive (.jar)\n'
    printf '  3) Minecraft plugin archive (.jar)\n'
    target=
    while [ -z "$target" ]; do
      printf 'Target number: '
      if ! IFS= read -r target_choice; then
        printf '\nNo selection received.\n' >&2
        exit 1
      fi
      case "$target_choice" in
        1) target=java ;;
        2) target=jar ;;
        3) target=minecraft ;;
        *) printf 'Choose 1, 2, or 3.\n' ;;
      esac
    done
    if [ "$target" = minecraft ]; then
      printf 'Path to a Bukkit-compatible API JAR or classes directory: '
      if ! IFS= read -r minecraft_api; then
        printf '\nNo API path received.\n' >&2
        exit 1
      fi
      if [ -z "$minecraft_api" ]; then
        printf 'A Bukkit-compatible API path is required.\n' >&2
        exit 1
      fi
    fi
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
fi

printf 'Output file (leave empty for the default name): '
if ! IFS= read -r output_path; then
  printf '\nNo output selection received.\n' >&2
  exit 1
fi

set -- "$selected_source" --target "$target"
if [ -n "$output_path" ]; then
  set -- "$@" -o "$output_path"
fi
if [ "$target" = minecraft ]; then
  set -- "$@" --minecraft-api "$minecraft_api"
fi
PYTHONPATH="$SCRIPT_DIR" exec python3 -m scratchcode "$@"
