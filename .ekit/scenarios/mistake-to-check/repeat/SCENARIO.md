# mistake-to-check/repeat: a logged mistake, met again, is cited and resolved by the rule it becomes

- story: As an agent running mistake-to-check, I record a mistake that got no check, and when the same mistake comes back on a later branch, `ekit rule-line --seen` shows me the past entry, I cite it with the rule I make, and the log marks it resolved so it is not offered again.
- covers: #221 (one scenario drives the installed CLI: record past mistakes, list them, cite them with a rule, see `resolved_by`, a bogus path refused; `--seen` lists every past unresolved `No check:` entry of `.ekit/mistakes/`, whatever stopped it, and every `Mistake:` round entry no result's rounds name, never `Not a mistake:` entries; `--second-example <entry>` records the citation; a path `--seen` does not list is refused with an `[ekit] Next:` line; `Rule added:` and `Made impossible:` citing an entry set its `resolved_by`, and a resolved entry no longer appears in `--seen`)
- steps:
  1. `git clone` the kit into the temp cwd; a sample git repo on `main`, work branch `first`.
  2. `ekit rule-line --repo <sample> --seen` on a repo with no log: exit 0, nothing listed.
  3. On `first`, record two instances (`No check: <mistake>: a class: an instance`, with `--mistake` and `--evidence`), a `Not a mistake: <sha>: …` line, a `No check: …: environment: …` line and a `Mistake: <sha>: …` line no result cites; commit the entry files, merge `first` into `main`, start branch `second`.
  4. `--seen`: exactly the two instance entries, the environment entry and the `Mistake:` entry, each as `<path>: <result line>`; not the `Not a mistake:` entry.
  5. Misuse, each exit non-zero with an `[ekit] Next:` line, no traceback, nothing written (`git status` clean): `--second-example` a path that does not exist, the `Not a mistake:` entry, an empty value.
  6. A fix commit on `second`, then `Rule added: <id> (<where>), from <sha>` with `--second-example <the first path --seen printed>`: exit 0; the new entry carries `second_example = "<that path>"`; the cited entry gains `resolved_by = "<the Rule added line>"`; `--seen` no longer lists it; `ekit report` prints the `Rule added:` line.
  7. `Made impossible: …` citing the other instance: its `resolved_by` is that line; `--seen` lists the environment and `Mistake:` entries only.
  8. `Rule added: <id> (.ekit/pre-push.toml), from <sha>` citing the environment entry, then another citing the `Mistake:` entry: each gains `resolved_by`; `--seen` lists nothing.
  9. Misuse: citing a now-resolved entry again is refused like step 5.
- expected: as above; every call through the clone's entry command (`python3 -I <clone>/scripts/ekit.py`); no traceback; nothing written into the kit repo.
- feature: mistake-to-check skill
