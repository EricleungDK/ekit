# Set up a repo: the driving guide

Only when the user asks to set taste-it up for a repo, or to write or prove its driving guide. Write beside the scenarios:

1. **Helper** `.ekit/scenarios/drive.py` (`lib.sh` for shell run files): the install and launch code scenarios repeat, as functions: real install into the temp cwd ([drivers.md](drivers.md)), launch, wait until ready, stop what launch started.
2. **Guide** `.ekit/scenarios/GUIDE.md`: `## Launch`, `## Ready`, `## Doctor` (how to tell this instance is worth driving: version, config, health), `## Drive` (what a user does with it), `## Cleanup`, then the field line `- proof: guide`. `## Launch` and `## Ready` name the helper's functions.
3. **Features** `.ekit/scenarios/FEATURES.md`: one top-level `- <name>` per user-facing feature, the name alone.
4. **Proof**: the proof scenario `guide`, SCENARIO.md + run.py that follows the guide end to end through the helper (launch, ready, doctor, one drive step, cleanup). Its run.py imports the helper:
   ```python
   import os, sys
   sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
   import drive
   ```
5. **Prove** it: full `RUN run`, then `RUN check`. `FAIL guide`: fix guide, helper or scenario; run both again.

Report the guide line `RUN check` printed: `driving guide: proven by guide` is the proof; otherwise report the guide as a draft, quoting the runner's `driving guide: draft (...)` line. Also each `no scenario: <name>` line: features no scenario's `- feature:` covers yet.
