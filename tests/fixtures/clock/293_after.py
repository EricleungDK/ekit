# tests/py/test_eval_git_dir.py at 0514ed1, the lines that matter
def search_seconds(pattern, text, limit=5.0, search="p.search(t)"):
    """CPU seconds one search takes in a child Python, or None past `limit` on the clock (a runaway pattern never
    finishes)"""
    code = ("import re, sys, time; p = re.compile(sys.argv[1]); t = sys.stdin.read(); s = time.process_time(); "
            f"m = {search}; print(time.process_time() - s, bool(m))")
    try:
        out = subprocess.run([sys.executable, "-I", "-c", code, pattern], input=text, capture_output=True, text=True,
                             timeout=limit, check=True).stdout.split()
    except subprocess.TimeoutExpired:
        return None, None
    return float(out[0]), out[1] == "True"


NODE = shutil.which("node")


def node_search_seconds(pattern, text, limit=5.0, search="p.test(t)"):
    """search_seconds under node, as the harness evaluates the pattern: a RegExp with no flags"""
    code = ("const p = new RegExp(process.argv[1]), t = require('fs').readFileSync(0, 'utf8'), "
            f"s = process.cpuUsage(), m = {search}, u = process.cpuUsage(s); "
            "console.log((u.user + u.system) / 1e6, m)")
    try:
        out = subprocess.run([NODE, "-e", code, pattern], input=text, capture_output=True, text=True,
                             timeout=limit, check=True).stdout.split()
    except subprocess.TimeoutExpired:
        return None, None
    return float(out[0]), out[1] == "true"
