#!/bin/sh
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PROJECT_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)"
DRY_RUN="${HIKARI_LAUNCHER_DRY_RUN:-0}"

PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export PATH

if ! command -v uv >/dev/null 2>&1; then
    case "$DRY_RUN" in
        1|true|TRUE|yes|YES|on|ON)
            printf '%s\n' "DRY RUN: would install uv from https://astral.sh/uv/install.sh."
            printf '%s\n' "DRY RUN: would start HIKARI after prerequisite setup."
            exit 0
            ;;
    esac

    printf '%s\n' "uv is not installed; installing it from Astral's official installer."
    installer="$(mktemp "${TMPDIR:-/tmp}/hikari-uv.XXXXXX")"
    trap 'rm -f "$installer"' EXIT HUP INT TERM
    curl -fsSL "https://astral.sh/uv/install.sh" -o "$installer"
    /bin/sh "$installer"
    rm -f "$installer"
    trap - EXIT HUP INT TERM
    PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    export PATH
fi

if ! command -v uv >/dev/null 2>&1; then
    printf '%s\n' "HIKARI launcher error: uv is not available after installation." >&2
    exit 1
fi

cd "$PROJECT_ROOT"
exec uv run --no-sync python "scripts/launchers/launch_hikari.py" "$@"
