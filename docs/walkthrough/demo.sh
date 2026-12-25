#!/bin/sh
# Makes tmp/demo, the small folder that every step of WALKTHROUGH.md looks at. About 90 MB on disk.
set -eu
demo=$(dirname "$0")/../../tmp/demo
if [ -e "$demo" ]; then
    echo "tmp/demo is already there. To start again: chmod 700 tmp/demo/locked; rm -rf tmp/demo" >&2
    exit 1
fi
# Random bytes, so that no disk can squeeze them.
file() { head -c "$(($1 * 1024))" /dev/urandom > "$demo/$2"; }

mkdir -p "$demo/projects/web/assets" "$demo/projects/web/node_modules" "$demo/projects/notes"
mkdir -p "$demo/backup/monday" "$demo/backup/tuesday" "$demo/clones" "$demo/locked" "$demo/odd names"
file 40960 video.mov
file 6144 projects/web/assets/hero.png
file 3072 projects/web/node_modules/react.js
file 1024 projects/web/node_modules/lodash.js
file 12 projects/web/index.html
file 40 projects/notes/january.txt
file 92 projects/notes/february.txt

# One file with two names.
file 16384 backup/monday/db.bin
ln "$demo/backup/monday/db.bin" "$demo/backup/tuesday/db.bin"
file 20 backup/tuesday/log.txt

# Two files that share all their blocks.
file 12288 clones/original.bin
cp -c "$demo/clones/original.bin" "$demo/clones/copy.bin"

# 100 MB long, with almost nothing in it.
dd if=/dev/zero of="$demo/hole.img" bs=1 count=1 seek=104857599 2>&-

file 8 "odd names/-rf"
file 8 "odd names/ starts with a space"
file 8 "odd names/café 🦀"
file 8 "odd names/$(printf 'two\nlines')"
file 8 "odd names/$(printf '\033[31mred')"

# Last, since nothing can be put into it afterwards.
file 64 locked/secret.txt
chmod 000 "$demo/locked"
echo "tmp/demo is ready"
