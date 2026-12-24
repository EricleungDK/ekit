"""What `mutmut results --all True` prints, read from the files it prints it from (#244): mutmut 3.8.1 keeps each mutated
file's mutants and exit codes in `mutants/<file>.meta`, and starting it to print them costs about half a second."""
import json
import os

VERSION = "mutmut, version 3.8.1"  # what `mutmut --version` says of the one version whose files are read here
FIELDS = {"exit_code_by_key", "hash_by_function_name", "type_check_error_by_key", "durations_by_key",
          "estimated_durations_by_key"}  # all a .meta holds (its SourceFileMutationData.save)
# its status_by_exit_code (stats.py); every other exit code is `suspicious` there
STATUS = {None: "not checked", 0: "survived", 1: "killed", 2: "check was interrupted by user", 3: "killed", 5: "no tests",
          24: "timeout", 33: "no tests", 34: "skipped", 35: "suspicious", 36: "timeout", 37: "caught by type check",
          152: "timeout", 255: "timeout", -24: "timeout", -11: "segfault", -9: "segfault"}


def _exit_codes(crate, path):
    """{mutant name: exit code, None before its run} of one mutated file; None when its .meta is not one mutmut 3.8.1
    writes (none, cut short, another shape)."""
    try:
        with open(os.path.join(crate, "mutants", path + ".meta")) as f:  # as mutmut reads it: it writes ASCII
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict) or set(meta) != FIELDS or not isinstance(meta["exit_code_by_key"], dict):
        return None
    codes = meta["exit_code_by_key"]
    return codes if all(code is None or type(code) is int for code in codes.values()) else None


def printed(crate, paths, version):
    """the lines `mutmut results --all True` prints in crate, for its mutated files paths (only_mutate, crate-relative);
    None when the files do not say it plainly, so mutmut is to be asked: another version, a file _exit_codes cannot
    read, or one mutant name in two files."""
    if version.strip() != VERSION:
        return None
    out = {}
    for path in paths:
        codes = _exit_codes(crate, path)
        if codes is None or not out.keys().isdisjoint(codes):
            return None
        out.update(codes)
    return "".join(f"    {name}: {STATUS.get(code, 'suspicious')}\n" for name, code in out.items())
