"""Several runs of a suite at once, each in a copy of the checkout (#366). Python R3 runs the whole suite once for each
mutant that survived so far, each time with another edit in the source: in one checkout only one after the other."""
import contextlib
import os
import queue
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor


def at_once(job, items, crate, project_dir):
    """[(item, job(item, folder))] for items, in their order. folder is the project dir of a copy no other call uses at
    that time. As many go at once as the machine has CPUs, which is how many mutants mutmut runs at once. When a copy
    cannot be made (the disk is full, or the suite left something in the checkout that is no file) nothing runs: [].
    crate: the project dir in the checkout. No copy is left."""
    free = queue.Queue()

    def one(item):
        folder = free.get()
        try:
            return item, job(item, folder)
        finally:
            free.put(folder)
    with contextlib.suppress(OSError), tempfile.TemporaryDirectory() as tmp:
        for n, _ in enumerate(items[:os.cpu_count()]):
            shutil.copytree(crate.removesuffix(os.sep + project_dir), f"{tmp}/{n}/wt", symlinks=True)
            free.put(f"{tmp}/{n}/wt/{project_dir}")
        with ThreadPoolExecutor() as pool:  # a call waits for a free copy
            return list(pool.map(one, items))
    return []
