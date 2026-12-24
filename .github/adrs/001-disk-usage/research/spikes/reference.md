# Spike 1: are the references right?

Run: 2026-12-24-disk-usage. Measured 2026-12-24 on macOS 27.3.1, APFS, with BSD `/usr/bin/du`, GNU `du` 9.11 (`gdu`) and `dust` 1.2.4. The scripts were throwaway and are not kept.

**In short:** on space all three can be trusted for the total of a folder that is not itself a symbolic link. For each folder below it, use BSD or GNU `du`, not `dust`. On length only `gdu --apparent-size -B1` is a reference.

## Definitions

- **Space** is the sum of `st_blocks * 512` from `lstat` over every entry reached, folders included, each inode once per device.
- **Length** is the sum of `st_size` from `lstat` over files and symbolic links, each inode once per device, folders as 0. The sentence is confirmed.

## What was run

A Python script (3.13, standard library) builds each tree, walks it with `lstat` and compares the sum with each program. BSD `du` is read in 512-byte blocks and with `-k`, `gdu` with `-B1` and `-k`, `dust` with `-b -c -P -o b -d 0`. The walk reads the same field as the programs, so it proves the walk and the sum, not the field. For plain files the expected space also comes from arithmetic: sizes rounded up to 4,096.

200 random trees of 5 to 60 entries mix nested folders, hard links to files and to symbolic links, holes and empty files. A prediction of every row is compared with `du -ak`, `gdu -a -B1` and `gdu -a --apparent-size -B1`, and the total with `dust`. **No tree differs.**

## What came out

"Equal" means the program prints exactly the `lstat` sum.

| Case | BSD du | GNU du | dust | Note |
|---|---|---|---|---|
| Plain files, known sizes | equal | equal | equal | also equals the arithmetic, 1,060,864 bytes |
| Hard links inside the tree | equal | equal | equal | total only, see below for folders |
| Hard link to outside the tree | equal | equal | equal | charged in full |
| Holes | equal | equal | equal | a 50 MB file with 100 KB written takes 224 blocks |
| Symbolic links inside | equal | equal | equal | 0 blocks, length is that of the target text |
| Symbolic link to a folder as the argument | equal, 0 | equal, 0 | **follows it**, 200,704 | |
| Broken symbolic link as the argument | equal, 0 | equal, 0 | **error, exit 1** | |
| Files compressed by macOS | equal | equal | equal | see the limits below |
| Empty files and folders | equal, 0 | equal, 0 | equal, 0 | APFS folders have 0 blocks |
| Spaces, accents, newline, tab, escape codes, emoji, `-rf`, `*` | equal | equal | equal | the two du print names raw, dust escapes control characters |
| Unreadable folder (000) or 111 folder inside | equal, exit 1 | equal, exit 1 | equal, **exit 0** | the contents are missing from all totals |
| Unreadable folder as the argument | **no number**, exit 1 | 0, exit 1 | 0, exit 0 | |
| Readable but not searchable (444) | equal, exit 1 | equal, exit 1 | equal, **exit 0, no message** | the names are seen, no size can be read |
| Another disk inside | equal | equal | equal | also when both disks use the same inode number |
| Another disk inside, `-x`, APFS or HFS+ | equal | equal | equal | |
| Another disk inside, `-x`, ExFAT | **4 KB more** | equal | equal | du adds the mount point's own blocks |
| FAT, folders that own blocks | equal | equal | equal | folder blocks count in all three |

An invalid UTF-8 name cannot exist on APFS: creating it fails with `EILSEQ`.

## Hard links in BSD du

- **The first path met pays in full.** Every later path of the same inode adds 0 to its folder. With `-a` the later path gets no row at all. A folder that holds only later paths still has a row, with 0.
- **It depends on order.** The order is the one the folder listing gives (`readdir`, the same as Python `os.listdir`), depth first, files and folders mixed. It is not by name and not by creation: folders made as `m k z b a` are listed as `z a m b k`, and `z` pays.
- **It depends on where du starts.** `du -k .` prints `a` 100 and `b` 0, but `du -k b` alone prints 100.
- With several arguments the order given decides: `du -k b a` charges `b`. If the arguments overlap, du can charge twice: `du -k . b` prints `b` 0, then `b` 100. GNU does not.
- GNU `du` charges the same path in every tree tried, also with folders of 12,000 files.
- `dust` charges another folder. In all five trees looked at, it was the one created first, the same in 30 runs of one tree. Its rule was not traced.

## Rounding with -k

- Each row is rounded up on its own from exact 512-byte blocks. A folder is not the sum of its rounded rows. On FAT, rows of 1, 4, 1 and 4 plus half a kilobyte for the folder give 10, and a 300-byte file gives 1. GNU gives the same rows.
- On APFS every block count seen is a multiple of 8, so `-k` is exact there. Rounding needs a FAT image with 512-byte clusters to be tested.

## Known errors of each reference

**BSD du**
- `-x` prints a row for the mount point and counts its own blocks. This shows as a number only where folders own blocks.
- An unreadable folder gets no row, only `du: PATH: Permission denied` on stderr.
- Overlapping arguments can count a hard link twice.
- `-A` is not our length: it is higher than the `lstat` sum in every non-empty case, by rounding, and charges an empty folder 512 bytes. It does count hard links once.

**GNU du**
- No wrong number found. It prints a row for an unreadable folder, and says `cannot read directory` for the folder and `cannot access` for a file in a 444 folder.

**dust**
- It exits with 0 when folders cannot be read, and is silent about files it cannot stat.
- It follows a symbolic link given as the argument.
- Its per-folder charge for hard links differs from du.
- `-s` counts a hard link every time and adds the `st_size` of folders.

All three count shared clone blocks in full, as the research page says. That is spike 2.

## What it means for the checks

1. Compare every folder row with `du -k`, run on the same starting folder. The tool must charge a hard link to the first path in listing order. A scan on several threads must therefore assign the charge after the scan, in one pass in listing order.
2. Compare totals with all three. Do not compare folder rows with `dust` when links cross folders.
3. Compare length, rows and total, with `gdu --apparent-size -B1` only.
4. Never add up rounded rows. Keep bytes and round up once per row when printing.
5. Unreadable: compare the paths on stderr and exit 1 with `du`. Compare the row itself with `gdu`, since BSD has none. A 444 folder reports files, not the folder.
6. One disk: compare the total with `gdu -x`. Leave the mount point out.
7. A new disk image changes by itself: macOS writes `.fseventsd` after mounting, and the first readings differed by 4 KB between programs. Wait until two walks agree, or measure a folder inside the image. On FAT, macOS may also add `._name` files.
8. A symbolic link as the argument: du says 0 and does not follow. A trailing slash follows it.

## ncdu JSON export, read not run

Source: [the published format](https://dev.yorhel.nl/ncdu/jsonfmt), read 2026-12-24. The file is one array: major version (must be 1), minor version (2 when `nlink` is used), a metadata object, then the top folder. A folder is an array whose first element describes the folder and whose other elements are its children. A file is a single object. Sizes are of the item itself, not totals.

| Field | Meaning | If absent |
|---|---|---|
| `name` | full absolute path for the top folder, plain name below it | **required, the only one** |
| `asize` | `st_size` | 0 |
| `dsize` | `st_blocks` in bytes | 0 |
| `dev` | device id, unique within the file | that of the parent, 0 at the top |
| `ino` | inode, needed to match hard links | 0, safe only when there is one link |
| `nlink` | link count, above 1 means a hard link (since 1.16) | 1 |
| `hlnkc` | true for a hard link, kept for versions before 1.16 | false |
| `read_error` | file: the stat failed. Folder: the listing failed or is incomplete | false |
| `excluded` | why it is not counted. For another disk: `otherfs`, which all versions can import | not excluded |

The metadata holds `progname`, `progver` and `timestamp`, and ncdu ignores it on import. The format gives `asize` as `st_size` for every item, while our length takes folders as 0, so the sum of `asize` over an export is not our length unless folders are skipped.

## Limits

- `ditto --hfsCompression` exits 0 but compresses nothing in the APFS worktree. It works on an HFS+ image. Compression on APFS is measured by reading Calculator.app (19 compressed files) and `/usr/share/dict` in place.
- Whether an unreadable folder's own blocks count is **not settled**. Folders have 0 blocks on APFS and HFS+, and FAT ignores the mode. It cannot change a number on those disks.
- Not tested: network disks, firmlinks, clones, extended attributes and resource forks, special files, a tree that changes during the scan, other macOS versions, and import of a file into ncdu, which is not installed.
