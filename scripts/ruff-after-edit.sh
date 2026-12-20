#!/bin/sh
# Hook Claude Code (PostToolUse, déclaré dans .claude/settings.json) : corrige et
# formate le fichier Python que l'agent vient d'éditer.
# Claude Code décrit l'édition en JSON sur l'entrée standard.
# Code 2 : ce qui est écrit sur la sortie d'erreur est rapporté à l'agent, qui corrige.
set -eu

file=$(jq -r '.tool_input.file_path // empty')

case "$file" in
    "$CLAUDE_PROJECT_DIR"/*.py) ;;
    *) exit 0 ;;
esac

ruff() {
    uv run --project "$CLAUDE_PROJECT_DIR" ruff "$@" >&2
}

status=0
# F401 (import inutilisé) est signalé, pas corrigé : l'agent ajoute souvent l'import
# dans une édition et son usage dans la suivante. Le retirer entre les deux casserait le code.
ruff check --fix --unfixable F401 --force-exclude --quiet "$file" || status=2
ruff format --force-exclude --quiet "$file" || status=2
exit "$status"
