# Flaky protocol

1. **Quantify**: run the single test alone N× (N ≥ 10, or 20 for rare flakes), then once in the full suite; record the pass rate `k/N`.
   Same N at the parent (base) commit, in a temp worktree removed after. Report `branch k/N · base k/N`; base clean → new, caused by this change.
2. **Find the cause**: ordering, shared state, real time, network, port reuse, unawaited async, test parallelism. Rate 0 alone but nonzero in the suite → run under load (`--parallel`, `stress`).
3. **Fix the cause**, red first where possible (a test forcing the bad ordering or timing).
4. **Re-quantify**, same N: report `before k/N → after k/N`.

Keep timeouts and retry counts as they are; a fix that only raises a global timeout, adds retries or skips the test is a mask: report it as one, get user sign-off.
