#!/bin/bash
set -e

# Get PR metadata from the current branch name, which follows the
# git-policy convention: <type>/<issue>-short-description (issue segment optional).
# A slice branch, <type>/spec-<number>-<name>, has no issue.
# Output: JSON {type, issue, slug, branch}
#   type            conventional commit type from the branch prefix ("" if non-conforming)
#   issue           numeric issue from the branch name ("" if none)
#   slug            the short-description segment

BRANCH=$(git branch --show-current)

TYPE=""
ISSUE=""
SLUG=""

if [[ "$BRANCH" =~ ^(feat|fix|chore|docs|refactor|test|ci|perf|build)/(([0-9]+)-)?([^/]+)$ ]]; then
    TYPE="${BASH_REMATCH[1]}"
    ISSUE="${BASH_REMATCH[3]}"
    SLUG="${BASH_REMATCH[4]}"
fi

# printf instead of jq, which is not installed everywhere. Drop quotes, the only
# JSON-special character git allows in branch names.
printf '{"type": "%s", "issue": "%s", "slug": "%s", "branch": "%s"}\n' \
    "$TYPE" "$ISSUE" "${SLUG//\"/}" "${BRANCH//\"/}"
