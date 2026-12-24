# Spike: frees

Run: 2026-12-24-disk-usage. macOS 27.3.1, APFS, 2026-12-24. Sizes are in MB of 1,000,000 bytes.

**Rule.** "Frees at least" is the sum of `ATTR_CMNEXT_PRIVATESIZE` over the inodes whose links are all inside the folder, each inode once. This is rule (a). Rule (b) overpromises in two cases, so it is out.

## What was run

A throwaway Python script calls `getattrlist` and deletes real files on a 2 GB sparse APFS image. The image is attached with `-nobrowse` under `./tmp`. Data files hold 50 MB of random bytes. Each case makes files in `in` and `out`, remounts, reads the attributes and the free space (`statvfs`, `f_bavail`), deletes `in`, remounts, and reads the free space again. "Right" means within 1 MB. The control passes first: 49,995,776 bytes freed for 50,003,968 allocated.

The full set ran twice. The compressed cases of the first run do not count: `ditto --hfsCompression` made a clone instead of compressing. The second run adds `--noclone`, and `UF_COMPRESSED` is set. The resource fork case and the case with one compressed clone outside ran once. All other cases agree between the runs within 1 MB.

Rule (b) is coded as the proposal gives it: rule (a), plus one `st_blocks * 512` for each clone id whose reference count is above 1 and equals the number of its members that go away.

## Results

| Deleted | Freed | Rule (a) | Rule (b) | Right |
|---|---|---|---|---|
| Control, one plain file | 50.0 | 50.0 | 50.0 | both |
| One of two full clones, the other outside | 0.0 | 0.0 | 0.0 | both |
| Both full clones | 50.0 | 0.0 | 50.0 | b |
| Clone with 10 MB changed: the original only | 10.0 | 10.0 | 10.0 | both |
| The same: the changed copy only | 10.0 | 10.0 | 10.0 | both |
| The same: both | 60.0 | 20.1 | 20.1 | none, both low |
| Clones changed in two different places, both | 70.0 | 40.1 | 40.1 | none, both low |
| Clone with 10 MB appended, both | 60.0 | 10.0 | 10.0 | none, both low |
| Hard links, all inside | 50.0 | 50.0 | 50.0 | both |
| Hard links, one outside | 0.0 | 0.0 | 0.0 | both |
| Two clones, one hard-linked, all inside | 50.0 | 0.0 | 50.0 | b |
| Two clones, one hard-linked to outside | 0.0 | 0.0 | 0.0 | both |
| Three clones, all | 50.0 | 0.0 | 50.0 | b |
| Three clones, two inside | 0.0 | 0.0 | 0.0 | both |
| Three clones, one changed, all inside | 60.0 | 10.0 | 60.0 | b |
| **Two full clones inside, a third changed outside** | 10.0 | 0.0 | **50.0** | a is low, **b overpromises** |
| **Changed copy and its clone inside, original outside** | 10.0 | 0.0 | **50.0** | a is low, **b overpromises** |
| Compressed file | 78.7 | 0.0 | 0.0 | none, both low |
| Two clones of a compressed file, both | 78.8 | 0.0 | 0.0 | none, both low |
| Compressed clone, the other outside | 0.0 | 0.0 | 0.0 | both |
| 50 MB data and 50 MB resource fork | 100.0 | 50.0 | 50.0 | none, both low |
| 50 MB data, then a hole up to 200 MB | 50.0 | 50.0 | 50.0 | both |
| Two clones of that file | 50.0 | 0.0 | 50.0 | b |

Rule (a) is above the measured value by at most 12,288 bytes. A case that frees nothing reads 8,192 bytes below zero, so this looks like file system bookkeeping, not data. A check needs that tolerance.

**Why (b) cannot be repaired from these fields.** The two inside clones read private 0, reference count 2 and flags 0x41, whether or not a changed copy outside still holds their blocks. Nothing on the files tells the cases apart.

## Lower bound only

- Clones that are all inside the folder. Rule (a) can say 0 where the delete frees everything.
- Clones changed in part, with more than one member inside. The blocks they still share are missing.
- Compressed files. Private size is 0 even when nothing is shared.
- Files with a resource fork. Only the data fork is counted.

So 0 means "nothing is promised", not "nothing is freed". The label must say "at least".

## What the fields say

- **Clone id and count.** Full clones share one id, and the count is the number of files. In the test this id equals the inode number of the first file.
- **After a partial change.** The changed file gets a new id. Two clones both drop to count 1, and with three the unchanged two drop to 2. The flags go from 0x41 (may share, shares all) to 0x1.
- **After one of two clones is deleted.** The other keeps its id, its count is 1, its private size is the whole file, and 0x1 stays set. So 0x1 means "may share", not "shares".
- **Hard links** do not change the count or the private size. Every link reports the full private size, so the link count must be checked.
- **Unsynced files** read the same before and after the remount.

| Object | Private size | `st_blocks * 512` | Count |
|---|---|---|---|
| Plain file, 1 MB | 1,003,520 | 1,003,520 | 1 |
| Compressed, 3.6 MB of text | 0 | 28,672 | 0 |
| Only a hole, 50 MB | 0 | 0 | 1 |
| Hole, then one byte | 16,384 | 16,384 | 1 |
| Symbolic link, empty file, folder with 2,000 entries | 0 | 0 | 0 |
| 1 MB data and 1 MB resource fork | 1,003,520 | 2,007,040 | 1 |
| One byte and a 100 KB extended attribute | 4,096 | 4,096 | 1 |

**Can private size exceed `st_blocks * 512`?** Never seen: not in the test files, and not in 36,375 files under `/usr/bin`, `/usr/lib`, `/usr/libexec`, `/usr/share`, `/System/Applications` and Xcode's `Developer/usr` (read only). No document found promises it. Of 27,411 compressed files there, 26,058 have blocks and private size 0.

## The call in Rust

This layout is compiled and run. It gives the same values as the Python script on a clone pair, a plain file, a symbolic link, a folder and a compressed file.

```rust
#[repr(C)]
struct AttrList { bitmapcount: u16, reserved: u16, common: u32, vol: u32, dir: u32, file: u32, fork: u32 } // 24 bytes
#[repr(C, packed(4))]
#[derive(Default, Clone, Copy)]
struct Reply { length: u32, returned: [u32; 5], private_size: i64, clone_id: u64, ext_flags: u64, clone_refcnt: u32 } // 52 bytes
unsafe extern "C" {
    fn getattrlist(path: *const std::ffi::c_char, list: *mut AttrList, buf: *mut Reply, size: usize, options: u32) -> i32;
}
const COMMON: u32 = 0x8000_0000; // ATTR_CMN_RETURNED_ATTRS
const FORK: u32 = 0x8 | 0x100 | 0x200 | 0x1000; // PRIVATESIZE, CLONEID, EXT_FLAGS, CLONE_REFCNT
const OPTIONS: u32 = 0x1 | 0x8 | 0x20; // NOFOLLOW, PACK_INVAL_ATTRS, ATTR_CMN_EXTENDED
```

- Set `bitmapcount` to 5 and the other fields to 0. The options argument is `unsigned int` on 64-bit.
- `PACK_INVAL_ATTRS` keeps the layout fixed. Check that the call returns 0, `length` is 52 and `returned[4]` is 0x1308. Otherwise the volume does not give every field.
- Rule (a) needs only the private size. The other three can be dropped, and the reply is then 32 bytes with `FORK = 0x8` (computed, not run).

## Not tested

Snapshots, encrypted volumes, other file systems, dataless iCloud files, files held open during the delete, and files that change during the scan. The manual page says private size leaves out blocks held by a snapshot.
