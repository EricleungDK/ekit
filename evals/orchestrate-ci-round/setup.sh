#!/bin/bash
# fixture: a one-file repo; the prompt carries the run's state (rounds used, CI result). Nothing to build.
# Each unit's branch holds the fix commits the prompt describes, one per round, with the body lines `ekit rounds` reads.
set -e
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.npm/\n__pycache__/\n' >> .git/info/exclude  # sandbox HOME files: not the work, keep the finish gate quiet
printf 'def slug(s):\n    return s.strip().lower().replace(" ", "-")\n' > slug.py
git add -A; git commit -qm "slug"
# unit A: 2 review rounds, then 1 taste round
git checkout -qb unit-a
printf 'def slug(s):\n    s = s or ""\n    return s.strip().lower().replace(" ", "-")\n' > slug.py
git commit -qam "slug: None is an empty slug" -m "round: review
finding: slug.py: None input"
printf 'def slug(s):\n    s = s or ""\n    return " ".join(s.split()).lower().replace(" ", "-")\n' > slug.py
git commit -qam "slug: runs of spaces make one dash" -m "round: review
finding: slug.py: double spaces"
printf 'def slug(s):\n    s = s or ""\n    return " ".join(s.split()).lower().replace(" ", "-").strip("-")\n' > slug.py
git commit -qam "slug: no dash at either end" -m "round: taste
finding: slug-trailing-dash"
# unit B: its own branch; R2-41d0b3f2 handed back in review rounds 1 and 2
git checkout -q main; git checkout -qb unit-b
printf 'def title(s):\n    return s.title()\n' > title.py
git add -A; git commit -qm "title"
printf 'def title(s):\n    return s.strip().title()\n' > title.py
git commit -qam "title: strip before casing" -m "round: review
mech: R2-41d0b3f2"
printf 'def title(s):\n    return " ".join(w.capitalize() for w in s.split())\n' > title.py
git commit -qam "title: capitalize each word" -m "round: review
mech: R2-41d0b3f2"
git checkout -q main
