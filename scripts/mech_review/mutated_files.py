"""mutmut's mutated files, handed from the baseline to the shards (#246). mutmut 3.8.1 writes three files for each file it
mutates and generates nothing again while the first is newer than its source: a shard given them skips the generation
the baseline has done, minutes for a large file. Without them mutmut generates its own, so nothing here is an error."""
import os
import zipfile
import zlib

ARCHIVE = "ekit-r3-mutated.zip"
KINDS = ("", ".meta", ".spans")  # what mutmut adds to a file's name in mutants/, in the order it writes them


def save(crate, paths, out):
    """the mutated files of paths (crate-relative) in crate into out's archive. A file is left out when one of its three
    is missing, or when one was written again after the next: the suite did that, not mutmut."""
    with zipfile.ZipFile(os.path.join(out, ARCHIVE), "w", zipfile.ZIP_DEFLATED) as archive:
        for i, path in enumerate(paths):
            files = [os.path.join(crate, "mutants", path + kind) for kind in KINDS]
            try:
                written = [os.stat(f).st_mtime_ns for f in files]
            except OSError:
                continue
            if written == sorted(written):
                for kind, f in zip(KINDS, files):
                    archive.write(f, f"{i}{kind}")


def load(crate, paths, src):
    """src's archive put where mutmut looks in crate, written now and so newer than the sources checked out there. paths
    are save's, in its order. All of it is read before anything is written: a damaged archive leaves nothing, and never
    one of a file's three without the others (mutmut would list no mutant for a file whose .meta is missing)."""
    try:
        with zipfile.ZipFile(os.path.join(src, ARCHIVE)) as archive:
            held, files = set(archive.namelist()), {}
            for i, path in enumerate(paths):
                if held.issuperset(f"{i}{kind}" for kind in KINDS):
                    files.update((path + kind, archive.read(f"{i}{kind}")) for kind in KINDS)
    except (OSError, EOFError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error):
        return
    for name, data in files.items():
        file = os.path.join(crate, "mutants", name)
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(file, "wb") as f:
            f.write(data)
