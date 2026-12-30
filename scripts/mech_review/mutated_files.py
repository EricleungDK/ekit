"""mutmut's mutated files, handed from the baseline to the shards (#246). mutmut 3.8.1 writes three files for each file it
mutates and generates nothing again while the first is newer than its source: a shard given them skips the generation
the baseline has done, minutes for a large file. Without them mutmut generates its own, so nothing here is an error."""
import base64
import os
import shutil
import stat
import zlib

KINDS = ("", ".meta", ".spans")  # what mutmut adds to a file's name in mutants/, in the order it writes them


def _files(crate, path):
    return [os.path.join(crate, "mutants", path + kind) for kind in KINDS]


def pack(crate, paths):
    """{path: its three files, compressed, as text} for the mutated files of paths (crate-relative) in crate. A path is
    left out when one of its three is missing, or when one was written again after the next: the suite did that, not
    mutmut."""
    packed = {}
    for path in paths:
        files = _files(crate, path)
        try:
            written = [os.stat(file).st_mtime_ns for file in files]
        except OSError:
            continue
        if written == sorted(written):
            packed[path] = []
            for file in files:
                with open(file, "rb") as f:
                    packed[path].append(base64.b64encode(zlib.compress(f.read())).decode())
    return packed


def _beside(top, mutated=None):
    """what the checkout top holds beside the folder mutated: its folders with their mode, its files and links with their
    time and size. Not python's own bytecode: it reads that by its source's time and size."""
    found = set()
    for folder, folders, files in os.walk(top):
        folders[:] = [name for name in folders if os.path.join(folder, name) != mutated]
        for name in folders + files:
            if name != "__pycache__" and not name.endswith(".pyc"):
                made = os.lstat(os.path.join(folder, name))  # a link's own: it may lead nowhere
                written = not stat.S_ISDIR(made.st_mode) and (made.st_mtime_ns, made.st_size)
                found.add((folder, name, made.st_mode, written))
    return found


def watch(top, crate):
    """call it before mutmut lists, and call what it returns after: did that leave the checkout top as it was, beside the
    `mutants` in crate? No when a file went away or was closed meanwhile, nor in a repo with a `mutants` of its own."""
    before = _beside(top)

    def untouched():
        try:
            return _beside(top, os.path.normpath(os.path.join(crate, "mutants"))) == before
        except OSError:
            return False
    return untouched


def _unpacked(texts):
    """the bytes of a path's three files; None when texts is not what pack makes: never two of the three (mutmut would
    list no mutant for a mutated file whose .meta is missing)."""
    try:
        files = [zlib.decompress(base64.b64decode(text, validate=True)) for text in texts]
    except (TypeError, ValueError, zlib.error):
        return None
    return files if len(files) == len(KINDS) else None


def unpack(crate, paths, packed):
    """the files of paths that packed holds, put where mutmut looks in crate: written now, and so newer than the sources
    checked out there. The mutated file has its source's mode, as mutmut's copy does: a suite may run it as a program."""
    for path in paths:
        contents = _unpacked(packed.get(path)) if isinstance(packed, dict) else None
        if contents is None:
            continue
        files = _files(crate, path)
        copy = files[0]
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        for file, data in zip(files, contents):
            with open(file, "wb") as f:
                f.write(data)
        shutil.copymode(os.path.join(crate, path), copy)
