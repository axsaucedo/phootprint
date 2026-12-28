#!/bin/sh
# Enforces every line of FORBIDDEN.md. Runs from the root of the repository.
bad=0
fail() { echo "forbidden: $1"; bad=1; }

# Crates: the lock file holds only libc and us, and nothing runs at build time.
crates=$(sed -n 's/^name = "\(.*\)"/\1/p' Cargo.lock | sort | tr '\n' ' ')
[ "$crates" = "libc phootprint " ] || fail "crates in Cargo.lock: $crates"
[ ! -e build.rs ] || fail "build.rs"

# Words anywhere in the code, comments left out.
no() { if sed 's,//.*,,' src/*.rs | grep -nE "(^|[^a-zA-Z0-9_])($2)([^a-zA-Z0-9_]|$)"; then fail "$1"; fi; }
# Functions of libc, by their full name, so nothing of libc may be imported or declared again.
no_call() { no "$1" "libc::($2)"; }
no "hiding where a function comes from" 'use libc|extern'

no "a system walker" 'fts(_[a-z]+)?|ftw|nftw'
no "starting a program" 'Command|v?fork|exec[lv][a-zA-Z]*|posix_spawnp?|system|popen|dlsym|syscall|asm|global_asm'
no "std::fs, which can write" 'fs|File|OpenOptions|O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)'
no_call "removing or renaming" 'unlink(at)?|rmdir|remove|removefile|rename[a-z_]*|exchangedata'
no_call "creating or writing files" 'creat|mk[a-z]+(at)?|p?writev?|ftruncate|(sym)?link(at)?|f?clonefile(at)?|f?copyfile'
no_call "changing files" 'l?f?ch(mod|own|flags)(at)?|f?set(attrlist|xattr)(at)?|f?utimes'
no "changing files" 'libc::truncate'
exit $bad
