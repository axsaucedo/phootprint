# Timeline

Wall-clock times of the run, local time. The run is a price measurement, so every phase start, gate and delay goes here.

| When | What |
|---|---|
| 2026-12-24 17:36 | starting kit committed |
| 2026-12-24 17:54 | orchestrator starts, reads the brief |
| 2026-12-24 17:54 | research proposal written |
| 2026-12-24 17:56 | research proposal reviewed (1 minute of review), three spikes start |
| 2026-12-24 18:02 | reference spike done, 5 minutes |
| 2026-12-24 18:03 | frees spike done, 6 minutes |
| 2026-12-24 18:18 | speed spike done, 22 minutes, on a machine at load 20 |
| 2026-12-24 18:19 | findings, two ADRs and plan written |
| 2026-12-24 18:22 | design reviewed and approved, phase 1 and the holdouts start |
| 2026-12-24 18:40 | phase 1 reported after 17 minutes, merged, 21 of 21 checks pass on main |
| 2026-12-24 18:41 | phases 2 and 3 start side by side, they touch different files |
| 2026-12-24 19:03 | the overseeing session adds two safety rules |
| 2026-12-24 19:12 | the overseeing session limits the run to two workers and two jobs, load average 217 to 246 on 10 cores |
| 2026-12-24 19:14 | holdouts written, 52 minutes, 133 checks, proven against a stand-in only |
| 2026-12-24 19:18 | phase 3 reported after 37 minutes, merged, 31 of 31 checks pass on main in 5 minutes at load 200 |
| 2026-12-24 19:23 | phase 2 reported after 42 minutes |
| 2026-12-24 19:25 | first holdout run, intents 1 to 6: 43 failures, 1 cause seen so far, `-n0` is refused |
| 2026-12-24 19:33 | phase 2 finished with the screen merged in, short options combine |
| 2026-12-24 19:34 | phase 4 reported after 9 minutes |
| 2026-12-24 19:40 | phases 2 and 4 merged, 39 of 39 checks pass on main, in 5 to 7 minutes at load 110 to 125 |
| 2026-12-24 19:51 | holdouts pass but for one disk image that would not detach in intent 8. Speed 0.94 times `dust` |
| 2026-12-24 19:55 | intents 8 and 10 rerun, all pass |
| 2026-12-24 20:02 | soak done, 10,000 trees, 0 differences |
| 2026-12-24 20:04 | report written, the run stops |
| 2026-12-25 06:34 | the run opens again for two requests of the owner: phactory's look, and a walkthrough |
| 2026-12-25 07:04 | the look reported after 29 minutes, merged at 07:11, 48 of 48 checks pass on main |
| 2026-12-25 07:20 | holdouts follow the new layout, 160 of 160 pass |
| 2026-12-25 07:31 | walkthrough written, 10 minutes, one defect found |
| 2026-12-25 07:39 | defect fixed, 49 of 49 checks pass on main |
| 2026-12-25 07:50 | an independent reader followed the walkthrough, 8 minutes |
| 2026-12-25 07:54 | merged as 08d2686, 158 of 158 holdouts on intents 1 to 9 pass, the run stops |
| 2026-12-25 13:07 | the owner asks for absolute paths in the walkthrough |
| 2026-12-25 13:22 | 24 of 25 blocks run alone from / by a worker who did not write them, merged as 34c6519 |
