#!/bin/sh
# Hook pre-push : refuse un push direct sur main.
# main ne reçoit que des pull requests fusionnées sur GitHub.
# prek fournit la branche de destination dans PRE_COMMIT_REMOTE_BRANCH.
set -eu

if [ "${PRE_COMMIT_REMOTE_BRANCH:-}" = "refs/heads/main" ]; then
    echo "Push direct sur main refusé : pousse une branche et ouvre une pull request." >&2
    exit 1
fi
