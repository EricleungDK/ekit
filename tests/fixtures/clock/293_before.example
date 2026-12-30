# tests/py/test_eval_git_dir.py at 0514ed1~1, the lines that matter
def search_seconds(pattern, text, limit=5.0):
    """seconds one search takes in a child Python, or None past `limit` (a runaway pattern never finishes)"""
    code = ("import re, sys, time; p = re.compile(sys.argv[1]); t = sys.stdin.read(); s = time.perf_counter(); "
            "m = p.search(t); print(time.perf_counter() - s, bool(m))")
    try:
        out = subprocess.run([sys.executable, "-I", "-c", code, pattern], input=text, capture_output=True, text=True,
                             timeout=limit, check=True).stdout.split()
    except subprocess.TimeoutExpired:
        return None, None
    return float(out[0]), out[1] == "True"


NODE = shutil.which("node")
NODE_SEARCH = ("const p = new RegExp(process.argv[1]), t = require('fs').readFileSync(0, 'utf8'), "
               "s = performance.now(), m = p.test(t); console.log((performance.now() - s) / 1000, m)")


def node_search_seconds(pattern, text, limit=5.0):
    """search_seconds under node, as the harness evaluates the pattern: a RegExp with no flags"""
    try:
        out = subprocess.run([NODE, "-e", NODE_SEARCH, pattern], input=text, capture_output=True, text=True,
                             timeout=limit, check=True).stdout.split()
    except subprocess.TimeoutExpired:
        return None, None
    return float(out[0]), out[1] == "true"
