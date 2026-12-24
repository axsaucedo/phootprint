# Phase 4 learnings

- 2026-12-24. dust gives up on 12 of 12 soak roots. One folder of mode 444 with a folder inside is enough, and among 50 random trees there is always one. So in the soak the total rests on `du`, `gdu` and `lstat`, not on dust. `make test` runs tree by tree, and dust still checks the other trees there.
- 2026-12-24. 50 trees under one root make the soak cheap: 500 trees take 25 seconds at load 100, so 10,000 should take under 10 minutes. Naming the seed of a failing root runs its 50 trees one by one and takes about a minute, so the soak stops after 5 failing roots.
- 2026-12-24. The first speed tree had 41,589 of 200,000 entries in one folder, because the folder weights had no cap. The ratio there was 0.79. With a largest folder of 8,385 it is 0.89, but the load moves it too, so the two numbers do not show what the folder size costs.
- 2026-12-24. The spike has 0.67 to 0.69 at load 24, on another tree. At load 120 the ranges of both programs are wide (588-1132 and 665-1324 ms). The median of 20 rounds passes, but a ratio from a loaded machine is not a precise number.
