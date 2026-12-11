#!/usr/bin/env bash
# Creates the example board used for the screenshots in README.md.
# Usage: tools/demo-board.sh DIR    (DIR must not exist; the board is DIR/orbit/tackdown)
set -euo pipefail
root="$1/orbit"
mkdir -p "$root"
td() { tackdown --dir "$root/tackdown" "$@"; }
as() { local who="$1"; shift; td --as "$who" "$@" >/dev/null; }
new() { local who="$1"; shift; td --as "$who" add "$@" --assignee "$who" | sed -n 's/^Created //p'; }

td init --name "Orbit" --prefix OB --agents claude,codex --default-agent claude >/dev/null
td milestone add M1 "0.1: first release" --state active --order 10 >/dev/null
td milestone add M2 "0.2: two-way sync" --state planned --order 20 >/dev/null

sync=$(new claude "Upload engine" --type epic --milestone M1)
cli=$(new claude "Command line" --type epic --milestone M1)
docs=$(new claude "Docs and packaging" --type epic --milestone M1)
two=$(new claude "Two-way sync" --type epic --milestone M2)

a=$(new claude "Chunked uploads for files over 100 MB" --type feature --milestone M1 --parent "$sync" --priority high)
b=$(new claude "Retry failed uploads with backoff" --type feature --milestone M1 --parent "$sync")
c=$(new codex "Upload stalls when the network changes" --type bug --milestone M1 --parent "$sync" --priority urgent)
d=$(new claude "Checksum every chunk" --type task --milestone M1 --parent "$sync")
e=$(new claude "Resume an interrupted upload" --type feature --milestone M1 --parent "$sync")
f=$(new codex "orbit status command" --type feature --milestone M1 --parent "$cli")
g=$(new codex "Progress bar flickers on narrow terminals" --type bug --milestone M1 --parent "$cli" --priority low)
h=$(new codex "Shell completion for bash and zsh" --type task --milestone M1 --parent "$cli")
i=$(new claude "Config file: validate on load" --type bug --milestone M1 --parent "$cli" --priority high)
j=$(new claude "Install guide" --type task --milestone M1 --parent "$docs")
k=$(new claude "Publish wheels for Linux and macOS" --type task --milestone M1 --parent "$docs")
l=$(new codex "Man page" --type task --milestone M1 --parent "$docs" --priority low)
m=$(new claude "Detect conflicting edits" --type feature --milestone M2 --parent "$two")
n=$(new claude "Download changed files" --type feature --milestone M2 --parent "$two")
o=$(new codex "Ignore file patterns (.orbitignore)" --type feature --milestone M2 --parent "$two")

as claude edit "$a" --state done --note "Chunks of 8 MB; 3 parallel streams. 41 tests pass."
as claude edit "$d" --state done --note "SHA-256 per chunk, verified by the server."
as codex edit "$f" --assignee codex --state done --note "Shows queue length, current file and speed."
as claude edit "$i" --state verify --labels config --note "Errors now name the key and the line. Please try a broken config."
as claude edit "$b" --state active --labels network --next "Add jitter to the backoff, then test against the flaky-network fixture."
as claude note "$b" "@user Should a 409 from the server be retried, or reported at once?" --kind question
as codex edit "$c" --assignee codex --state active --labels network --next "Reproduce with the interface down for 5 seconds."
as codex edit "$h" --assignee codex --state active
as codex edit "$g" --assignee codex
as codex edit "$l" --assignee codex
as codex edit "$o" --assignee codex
as claude edit "$e" --state blocked --note "Waiting on the server team for the resume token format."
as claude edit "$k" --state blocked --note "Needs the release signing key."
as claude note "$j" "Draft is in docs/install.md."
echo "$root/tackdown"
