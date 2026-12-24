#!/bin/sh
# Enforces every line of FORBIDDEN.md. Runs from the root of the repository.
bad=0
fail() { echo "forbidden: $1"; bad=1; }

# Crates: the lock file holds only libc and us, and nothing runs at build time.
crates=$(sed -n 's/^name = "\(.*\)"/\1/p' Cargo.lock | sort | tr '\n' ' ')
[ "$crates" = "disk-usage libc " ] || fail "crates in Cargo.lock: $crates"
[ ! -e build.rs ] || fail "build.rs"

no() { if grep -rnwE "$2" src; then fail "$1"; fi; }
no "a system walker" 'fts(_[a-z]+)?|ftw|nftw'
no "starting a program" 'Command|fork|vfork|exec[lv][a-zA-Z]*|posix_spawnp?|system|popen|dlsym|syscall|asm'
no "removing or renaming" 'remove_[a-z_]+|unlink(at)?|rmdir|removefile|rename[a-z_]*|exchangedata'
no "creating or writing files" 'File|OpenOptions|fs|O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)|creat|mk[a-z]+(at)?|create_[a-z_]+|p?writev?|f?truncate|(sym)?link(at)?|f?clonefile(at)?|f?copyfile|f?ch(mod|own|flags)(at)?|f?set(attrlist|xattr)(at)?|f?utimes'
exit $bad
