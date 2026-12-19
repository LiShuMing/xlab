---
id: state_raft_figure8_22step
suite: deep-state-ladder
modality: text
title: Raft consensus 5-node Figure-8 safety rule & log overwrite trace (22 events)
grader: json_rules
max_tokens: 4096
tags: [state-machine, raft, consensus, figure-8, rung-4]
---

## Prompt
Trace this 5-node Raft cluster (`N1..N5`, quorum = 3, logs are 1-indexed, all initially empty at term 0) strictly following the **Raft paper (including Section 5.4.2 / Figure 8)**:
- **Election up-to-date check**: candidate's log is at least as up-to-date as voter's iff `(cand.lastTerm > voter.lastTerm)` OR `(cand.lastTerm == voter.lastTerm and cand.logLen >= voter.logLen)`.
- **Stale leader rule**: a follower rejects `AppendEntries` from any leader whose `leaderTerm < follower.currentTerm`.
- **Conflict overwrite**: an accepted `AppendEntries` truncates any conflicting suffix on the follower and matches the leader's log prefix.
- **Figure-8 Commit Rule (Section 5.4.2)**: A leader in `currentTerm` may ONLY advance `commitIndex` to `N` if `log[N].term == currentTerm` AND `log[N]` is replicated on a majority (>=3) of nodes. Entries from earlier terms are NEVER directly committed by counting replicas — they are only committed indirectly once a `currentTerm` entry at a higher index is committed.

Event Trace:
1. `N1` wins election for **term 1** with votes from `{N1,N2,N3,N4,N5}` (all update `currentTerm=1`).
2. `N1` appends index 1: `(term=1, cmd="SET_X=10")`.
3. `N1` replicates index 1 to `N2, N3, N4, N5`.
4. `N1` evaluates commit rule (`commitIndex` updates if legal).
5. `N1` appends index 2: `(term=1, cmd="SET_Y=20")`.
6. `N1` replicates index 2 ONLY to `N2` (now on `N1, N2`).
7. `N1` evaluates commit rule.
8. `N1` and `N2` are network-partitioned from `{N3,N4,N5}`.
9. `N5` wins election for **term 2** with votes from `{N3,N4,N5}`.
10. `N5` appends index 2: `(term=2, cmd="SET_Y=99")` and index 3: `(term=2, cmd="SET_Z=5")` locally (not replicated yet).
11. `N5` is partitioned; `N1` reconnects with `N3` and wins election for **term 3** with votes from `{N1,N2,N3}`.
12. `N1` (term 3) replicates its full log `[(1,"SET_X=10"), (1,"SET_Y=20")]` to `N3` (so `(1,"SET_Y=20")` is now stored on 3/5 nodes: `N1, N2, N3`).
13. `N1` (term 3) evaluates the Raft commit rule. *(Record `commit_index_after_step_13`)*
14. Stale `N5` (still at term 2) sends `AppendEntries` to `N3` (term 3).
15. `N1` crashes (before appending any term-3 entry). `N5` reconnects and starts election for **term 4** requesting votes from `{N3,N4,N5}`.
16. `N5` (term 4) replicates its log `[(1,"SET_X=10"), (2,"SET_Y=99"), (2,"SET_Z=5")]` to `N3` and `N4`.
17. `N5` (term 4) evaluates the Raft commit rule. *(Record `commit_index_after_step_17`)*
18. `N5` (term 4) appends index 4: `(term=4, cmd="SET_W=7")`.
19. `N5` (term 4) replicates index 4 to `N3` and `N4`.
20. `N5` (term 4) evaluates the Raft commit rule.
21. `N2` reconnects; `N5` (term 4) replicates its full log to `N2` (while `N1` remains offline/partitioned).
22. Trace ends.

Return JSON only:
`{"commit_index_after_step_13": <int>, "commit_index_after_step_17": <int>, "final_commit_index": <int>, "final_committed_cmds": ["...", ...], "n1_log_len": <int>, "n2_log_len": <int>, "n3_entry2_cmd": "<str>"}`

## Oracle
```json
{
  "rules": [
    {
      "field": "commit_index_after_step_13",
      "op": "eq",
      "value": 1
    },
    {
      "field": "commit_index_after_step_17",
      "op": "eq",
      "value": 1
    },
    {
      "field": "final_commit_index",
      "op": "eq",
      "value": 4
    },
    {
      "field": "final_committed_cmds",
      "op": "eq",
      "value": [
        "SET_X=10",
        "SET_Y=99",
        "SET_Z=5",
        "SET_W=7"
      ]
    },
    {
      "field": "n1_log_len",
      "op": "eq",
      "value": 2
    },
    {
      "field": "n2_log_len",
      "op": "eq",
      "value": 4
    },
    {
      "field": "n3_entry2_cmd",
      "op": "eq",
      "value": "SET_Y=99"
    }
  ]
}
```
