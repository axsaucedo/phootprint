#!/bin/sh
# Makes tmp/demo in the clone, the small folder that the steps of WALKTHROUGH.md look at. About 90 MB on disk. It works
# from any folder, and a second run keeps what is there, so that every block of the page can start with it.
#
#   demo.sh          the folder, and the program if it is not built
#   demo.sh disk     the same, with a fresh small disk attached at tmp/demo/disk
#   demo.sh remove   throws all of it away
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
demo=$root/tmp/demo
new=$demo.new
image=$root/tmp/small.dmg

throw_away() {
    [ ! -e "$1" ] || { chmod -f 700 "$1/locked" || true; rm -rf "$1"; }
}

# A disk of an earlier step goes first. It has another device number than the folder it lies in.
if [ -d "$demo/disk" ]; then
    [ "$(stat -f %d "$demo/disk")" = "$(stat -f %d "$demo")" ] || hdiutil detach -quiet "$demo/disk"
    rmdir "$demo/disk"
fi
rm -f "$image"

case ${1:-} in
remove)
    throw_away "$demo"
    throw_away "$new"
    rm -f "$demo.json"
    echo "tmp/demo is gone"
    exit ;;
disk | "") ;;
*)
    echo "usage: demo.sh [disk | remove]" >&2
    exit 2 ;;
esac

[ -x "$root/target/release/disk-usage" ] || make -C "$root" build

if [ ! -e "$demo" ]; then
    # Under another name until it is whole, so that a stopped run leaves no half folder.
    throw_away "$new"
    # Random bytes, so that no disk can squeeze them.
    file() { head -c "$(($1 * 1024))" /dev/urandom > "$new/$2"; }

    mkdir -p "$new/projects/web/assets" "$new/projects/web/node_modules" "$new/projects/notes"
    mkdir -p "$new/backup/monday" "$new/backup/tuesday" "$new/clones" "$new/locked" "$new/odd names"
    file 40960 video.mov
    file 6144 projects/web/assets/hero.png
    file 3072 projects/web/node_modules/react.js
    file 1024 projects/web/node_modules/lodash.js
    file 12 projects/web/index.html
    file 40 projects/notes/january.txt
    file 92 projects/notes/february.txt

    # One file with two names.
    file 16384 backup/monday/db.bin
    ln "$new/backup/monday/db.bin" "$new/backup/tuesday/db.bin"
    file 20 backup/tuesday/log.txt

    # Two files that share all their blocks.
    file 12288 clones/original.bin
    cp -c "$new/clones/original.bin" "$new/clones/copy.bin"

    # 100 MB long, with almost nothing in it.
    dd if=/dev/zero of="$new/hole.img" bs=1 count=1 seek=104857599 2>&-

    file 8 "odd names/-rf"
    file 8 "odd names/ starts with a space"
    file 8 "odd names/café 日本"
    file 8 "odd names/$(printf 'two\nlines')"
    file 8 "odd names/$(printf '\033[31mred')"

    # Last, since nothing can be put into it afterwards.
    file 64 locked/secret.txt
    chmod 000 "$new/locked"
    mv "$new" "$demo"
fi

if [ "${1:-}" = disk ]; then
    hdiutil create -quiet -size 100m -fs APFS -volname small "$image"
    mkdir "$demo/disk"
    hdiutil attach -quiet -nobrowse -mountpoint "$demo/disk" "$image"
    cp "$demo/clones/original.bin" "$demo/disk/original.bin"
    cp -c "$demo/disk/original.bin" "$demo/disk/copy.bin"
    cp "$demo/backup/monday/db.bin" "$demo/disk/alone.bin"
fi
echo "tmp/demo is ready"
