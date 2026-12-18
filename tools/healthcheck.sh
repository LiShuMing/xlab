#!/usr/bin/env bash
# Checks the tracked state of the repository only. Build outputs, local
# environments and other on-disk artifacts belong to the project that owns
# them; this script does not scan or judge them.
set -euo pipefail

warn_count=0
fail_count=0
FAST_MODE=0

usage() {
    cat <<'EOF'
Usage: bash tools/healthcheck.sh [--fast]

Checks tracked repository metadata (size, submodules, env/secret tracking, status).
  --fast   Skip full working-tree `du` scan (reports Git object store size only).
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --fast)
            FAST_MODE=1
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            printf 'FAIL: unknown argument: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

section() {
    printf '\n== %s ==\n' "$1"
}

warn() {
    warn_count=$((warn_count + 1))
    printf 'WARN: %s\n' "$*"
}

fail() {
    fail_count=$((fail_count + 1))
    printf 'FAIL: %s\n' "$*"
}

ok() {
    printf 'OK: %s\n' "$*"
}

human_du() {
    du -sh "$1" 2>/dev/null | awk 'NR == 1 {print $1}'
}

require_git_repo() {
    if ! git rev-parse --show-toplevel >/dev/null 2>&1; then
        printf 'FAIL: not inside a git repository\n' >&2
        exit 2
    fi
}

format_kib() {
    awk -v kib="$1" 'BEGIN {
        if (kib >= 1048576) printf "%.1fG", kib / 1048576;
        else if (kib >= 1024) printf "%.1fM", kib / 1024;
        else printf "%dK", kib;
    }'
}

print_repo_size() {
    section "Repository Size"

    local git_dir git_size
    git_dir="$(git rev-parse --absolute-git-dir)"
    git_size="$(human_du "$git_dir")"

    if [[ "$FAST_MODE" -eq 1 ]]; then
        printf 'git metadata: %s\n' "$git_size"
        printf 'worktree: skipped (--fast)\n'
    else
        local root_kib metadata_kib root_size worktree_size
        # Single du pass over `.` avoids scanning large untracked build trees twice.
        root_kib="$(du -sk . | awk '{print $1}')"
        root_size="$(format_kib "$root_kib")"
        metadata_kib=0
        if [[ -e .git ]]; then
            metadata_kib="$(du -sk .git | awk '{print $1}')"
        fi
        # In linked worktrees .git is a file; external Git objects are not in root.
        worktree_size="$(awk -v root="$root_kib" -v meta="$metadata_kib" \
            'BEGIN {if (root >= meta) printf "%.1fM", (root-meta)/1024; else print "n/a"}')"

        printf 'total:    %s\n' "$root_size"
        printf 'git metadata: %s\n' "$git_size"
        printf 'worktree: %s\n' "$worktree_size"
    fi

    if git --git-dir="$(git rev-parse --git-common-dir)" count-objects -vH >/dev/null 2>&1; then
        git --git-dir="$(git rev-parse --git-common-dir)" count-objects -vH | awk '/^(count|size|in-pack|packs|size-pack|garbage|size-garbage):/ {print}'
    fi
}

check_gitmodules() {
    section "Git Submodules"

    local declarations=() gitlinks=() record key path url entry found other
    local declaration_count=0 gitlink_count=0
    # Bash 3.2 (macOS) treats an empty array as unset under nounset.
    if [[ -f .gitmodules ]]; then
        if ! git config --file .gitmodules --list >/dev/null; then
            fail ".gitmodules cannot be parsed"
            return
        fi
        # -z separates records with NUL and key/value with newline, preserving spaces.
        while IFS= read -r -d '' record; do
            key="${record%%$'\n'*}"
            path="${record#*$'\n'}"
            if [[ -z "$path" ]]; then
                fail "empty submodule path declaration"
                continue
            fi
            for other in ${declarations[@]+"${declarations[@]}"}; do
                [[ "$path" != "$other" ]] || fail "duplicate submodule path: $path"
            done
            declarations[declaration_count]="$path"
            declaration_count=$((declaration_count + 1))
            url="$(git config --file .gitmodules --get "${key%.path}.url" || true)"
            if [[ -z "$url" || "$url" == *git@github.com:git@github.com* ]]; then
                fail "missing or suspicious submodule URL for: $path"
            fi
        done < <(git config -z --file .gitmodules --get-regexp '^submodule\..*\.path$' || true)
    fi

    while IFS= read -r -d '' entry; do
        [[ "$entry" == 160000\ * ]] || continue
        gitlinks[gitlink_count]="${entry#*$'\t'}"
        gitlink_count=$((gitlink_count + 1))
    done < <(git ls-files --stage -z)
    printf 'declarations: %d\ngitlinks: %d\n' "$declaration_count" "$gitlink_count"
    for path in ${declarations[@]+"${declarations[@]}"}; do
        found=0
        for other in ${gitlinks[@]+"${gitlinks[@]}"}; do
            [[ "$path" != "$other" ]] || found=1
        done
        [[ "$found" == 1 ]] || fail "declaration without gitlink: $path"
    done
    for path in ${gitlinks[@]+"${gitlinks[@]}"}; do
        found=0
        for other in ${declarations[@]+"${declarations[@]}"}; do
            [[ "$path" != "$other" ]] || found=1
        done
        [[ "$found" == 1 ]] || fail "gitlink without declaration: $path"
    done
    if [[ $gitlink_count == 0 ]]; then
        if [[ $declaration_count == 0 ]]; then
            ok "no submodules declared or tracked"
        fi
        return
    fi
    local status
    if status="$(git submodule status --recursive 2>/dev/null)"; then
        if [[ "$status" == +* || "$status" == U* || "$status" == *$'\n+'* || "$status" == *$'\nU'* ]]; then
            fail "submodule checkout differs from its recorded commit or is conflicted"
        elif [[ "$status" == -* || "$status" == *$'\n-'* ]]; then
            warn "tracked submodules are not initialized"
        else
            ok "tracked submodule checkouts match recorded commits"
        fi
    else
        fail "git submodule status failed"
    fi
}

check_env_tracking() {
    section "Tracked Env/Secret Files"

    local output
    output="$(
        git ls-files |
        grep -E '(^|/)\.env($|[.])|(^|/)\.secrect_key$|(^|/).*secret.*$|(^|/).*credentials.*$' |
        grep -Ev '\.env\.example$' |
        sort
    )" || true

    if [ -z "$output" ]; then
        ok "no tracked env/secret files"
    else
        fail "tracked env/secret-like files found"
        printf '%s\n' "$output"
    fi
}

print_git_status_summary() {
    section "Git Status Summary"

    git status --short |
    awk '
        {
            key=$1
            counts[key]++
        }
        END {
            if (NR == 0) {
                print "clean"
                exit
            }
            for (key in counts) print key, counts[key]
        }
    ' |
    sort
}

main() {
    require_git_repo
    cd "$(git rev-parse --show-toplevel)"

    print_repo_size
    check_gitmodules
    check_env_tracking
    print_git_status_summary

    section "Summary"
    printf 'warnings: %d\n' "$warn_count"
    printf 'failures: %d\n' "$fail_count"

    if [ "$fail_count" -gt 0 ]; then
        exit 1
    fi
}

main "$@"
