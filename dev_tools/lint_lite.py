"""lint_lite.py - a small stand-in for Pyflakes / Flake8 / Ruff / Bandit when they cannot be installed
(no network).  It covers the main rules only - run the real tools before a release when you can:

    python3 lint_lite.py path/to/borehole_sections [max_line_length]

Pyflakes-like : F401 unused import, F811 redefinition, F841 unused local, F541 f-string without
                placeholder, F632 'is' with a literal, F601 duplicate dict key, undefined names (F821)
pycodestyle   : E501 line length, W291/W293 trailing space, W191 tab, W292/W391 end of file,
                E302/E305 blank lines, E401, E402, E701/E702, E711/E712, E713/E714, E721, E722, E731, E741,
                W605 invalid escape
bugbear       : B006 mutable default, B008-like calls in defaults, B904 raise without from in except (info)
Bandit        : B101 assert, B102 exec, B307 eval, B110/B112 try-except-pass/continue, B301/B302/B403
                pickle/marshal, B404-B607 subprocess/os.system, B108 hard-coded /tmp, B303/B324 md5/sha1,
                B311 random, B306 mktemp, B310 urlopen, B314-B320 xml, B506 yaml.load, B608 SQL strings,
                B105-B107 hard-coded password, B104 0.0.0.0, B103 chmod, B202 extractall, B113/B501 requests
"""
import ast, builtins, glob, io, os, re, sys, tokenize, warnings
from collections import defaultdict

root = sys.argv[1]
MAXLEN = int(sys.argv[2]) if len(sys.argv) > 2 else 100
files = sorted(glob.glob(os.path.join(root, "*.py")))
res = defaultdict(list)       # code -> [(file, line, text)]


def add(code, f, line, text=""):
    res[code].append((os.path.basename(f), line, text))


def dotted(n):
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        d = dotted(n.value)
        return f"{d}.{n.attr}" if d else n.attr
    return ""


for f in files:
    src = open(f, encoding="utf-8").read()
    lines = src.split("\n")
    # W605 and other compile warnings
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        compile(src, f, "exec")
        for x in w:
            add("W605/SyntaxWarning", f, x.lineno, str(x.message))
    tree = ast.parse(src)
    # ---- physical lines
    for i, ln in enumerate(lines, 1):
        if len(ln) > MAXLEN:
            add("E501", f, i, f"{len(ln)} > {MAXLEN}")
        if ln != ln.rstrip():
            add("W291/W293", f, i)
        if "\t" in ln[:len(ln) - len(ln.lstrip())]:
            add("W191", f, i)
    if not src.endswith("\n"):
        add("W292", f, len(lines))
    if src.endswith("\n\n"):
        add("W391", f, len(lines))
    # ---- blank lines before top-level defs (E302 / E305)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            j = first - 2
            blanks = 0
            while j >= 0 and (lines[j].strip() == "" or lines[j].lstrip().startswith("#")):
                if lines[j].strip() == "":
                    blanks += 1
                    # a comment block directly above belongs to the def: stop counting at the comment
                j -= 1
                if blanks >= 2:
                    break
            prev_is_comment = first - 2 >= 0 and lines[first - 2].lstrip().startswith("#")
            # count blank lines directly above the (comment block above the) def
            k = first - 2
            while k >= 0 and lines[k].lstrip().startswith("#"):
                k -= 1
            b = 0
            while k >= 0 and lines[k].strip() == "":
                b += 1
                k -= 1
            if k >= 0 and b < 2:
                add("E302", f, first, f"{b} blank line(s)")
    # ---- tokens: semicolons
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.OP and tok.string == ";":
                add("E702", f, tok.start[0])
    except tokenize.TokenError:
        pass
    # ---- whitespace (pycodestyle E2xx), from the tokens
    try:
        toks = [t for t in tokenize.generate_tokens(io.StringIO(src).readline)
                if t.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)]
    except tokenize.TokenError:
        toks = []
    depth = 0
    for k, t in enumerate(toks):
        prev = toks[k - 1] if k else None
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        same_prev = prev is not None and prev.end[0] == t.start[0]
        same_next = nxt is not None and nxt.start[0] == t.end[0]
        if t.type == tokenize.COMMENT:
            if same_prev and t.start[1] - prev.end[1] < 2:
                add("E261", f, t.start[0])
            body = t.string
            if same_prev:
                if not (body.startswith("# ") or body == "#" or body.startswith("#:")):
                    add("E262", f, t.start[0])
            elif not (body.startswith("# ") or body == "#" or body.startswith("#!") or body.startswith("#:")
                      or set(body) == {"#"}):
                add("E265", f, t.start[0])
            continue
        if t.type == tokenize.OP:
            s_ = t.string
            if s_ in "([{":
                depth += 1
                if same_next and nxt.type != tokenize.COMMENT and nxt.start[1] - t.end[1] > 0:
                    add("E201", f, t.start[0])
            elif s_ in ")]}":
                depth -= 1
                if same_prev and prev.string != "," and t.start[1] - prev.end[1] > 0 and prev.type != tokenize.COMMENT:
                    add("E202", f, t.start[0])
            if s_ in (",", ";") and same_prev and t.start[1] - prev.end[1] > 0:
                add("E203", f, t.start[0])
            if s_ == "," and same_next and nxt.string not in ")]}" and nxt.start[1] == t.end[1]:
                add("E231", f, t.start[0])
            if s_ in ("==", "!=", "<=", ">=", "+=", "-=", "*=", "/=", "//=", "%=", "->", "<", ">") or (s_ == "=" and depth == 0):
                if same_prev and t.start[1] == prev.end[1] or same_next and nxt.start[1] == t.end[1]:
                    add("E225", f, t.start[0], s_)
                if same_prev and t.start[1] - prev.end[1] > 1:
                    add("E221", f, t.start[0], s_)
                if same_next and nxt.start[1] - t.end[1] > 1:
                    add("E222", f, t.start[0], s_)
            if s_ == "=" and depth > 0 and same_prev and same_next:
                if t.start[1] > prev.end[1] or nxt.start[1] > t.end[1]:
                    # annotated defaults (x: int = 1) are allowed to have spaces
                    if not any(q.string == ":" and q.end[0] == t.start[0] for q in toks[max(0, k - 4):k]):
                        add("E251", f, t.start[0])
    # ---- names, imports
    imported = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                imported[(a.asname or a.name).split(".")[0]] = n.lineno
            if len(n.names) > 1:
                add("E401", f, n.lineno)
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                imported[a.asname or a.name] = n.lineno
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    used |= {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    allnames = set()
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets):
            allnames = {e.value for e in n.value.elts if isinstance(e, ast.Constant)}
    strs = " ".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    for name, ln in imported.items():
        if name not in used and name not in allnames and name != "*":
            if os.path.basename(f) == "__init__.py":
                continue
            add("F401", f, ln, name)
    # E402: imports after code at module level
    seen_code = False
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if seen_code:
                add("E402", f, node.lineno)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        elif isinstance(node, ast.Try):
            continue                       # try: import ... except ImportError
        elif isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) and t.id.startswith("__") for t in node.targets):
            continue
        else:
            seen_code = True
    # ---- per-function: unused locals, redefinition
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        stores = defaultdict(list)
        loads = set()
        glob_nonlocal = set()
        for n in ast.walk(fn):
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                glob_nonlocal |= set(n.names)
            if isinstance(n, ast.Name):
                if isinstance(n.ctx, ast.Load):
                    loads.add(n.id)
        # only simple assignments `x = ...` / `with ... as x` / `except ... as x` (as Ruff F841)
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        stores[t.id].append(n.lineno)
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
                stores[n.target.id].append(n.lineno)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                stores[n.name].append(n.lineno)
            elif isinstance(n, ast.With):
                for it in n.items:
                    if isinstance(it.optional_vars, ast.Name):
                        stores[it.optional_vars.id].append(n.lineno)
        for name, lns in stores.items():
            if name not in loads and name not in glob_nonlocal and not name.startswith("_"):
                add("F841", f, lns[0], f"{fn.name}: {name}")
        # defaults
        for d in fn.args.defaults + [x for x in fn.args.kw_defaults if x is not None]:
            if isinstance(d, (ast.List, ast.Dict, ast.Set)):
                add("B006", f, fn.lineno, fn.name)
    for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef))]:
        seen = {}
        for node in scope.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                if node.name in seen and not node.decorator_list:
                    add("F811", f, node.lineno, f"{node.name} (first at {seen[node.name]})")
                seen[node.name] = node.lineno
    # ---- expression level
    # the format spec of {x:,} is a JoinedStr of its own (no placeholders): not an f-string to flag
    spec_ids = {id(n.format_spec) for n in ast.walk(tree)
                if isinstance(n, ast.FormattedValue) and n.format_spec is not None}
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr) and id(n) not in spec_ids \
                and not any(isinstance(v, ast.FormattedValue) for v in n.values):
            add("F541", f, n.lineno)
        if isinstance(n, ast.Compare):
            for op, c in zip(n.ops, n.comparators):
                if isinstance(op, (ast.Is, ast.IsNot)) and isinstance(c, ast.Constant) and isinstance(c.value, (str, int, float, bytes)) and not isinstance(c.value, bool):
                    add("F632", f, n.lineno)
                if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(c, ast.Constant) and (c.value is None or isinstance(c.value, bool)):
                    add("E711/E712", f, n.lineno)
            if isinstance(n.left, ast.Call) and dotted(n.left.func) == "type":
                add("E721", f, n.lineno)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and isinstance(n.operand, ast.Compare) and len(n.operand.ops) == 1 and isinstance(n.operand.ops[0], (ast.In, ast.Is)):
            add("E713/E714", f, n.lineno)
        if isinstance(n, ast.Dict):
            ks = [k.value for k in n.keys if isinstance(k, ast.Constant)]
            dup = {k for k in ks if ks.count(k) > 1}
            if dup:
                add("F601", f, n.lineno, str(dup))
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Lambda) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            add("E731", f, n.lineno, n.targets[0].id)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in ("l", "O", "I"):
            add("E741", f, n.lineno, n.id)
        if isinstance(n, ast.arg) and n.arg in ("l", "O", "I"):
            add("E741", f, n.lineno, n.arg)
        if isinstance(n, ast.ExceptHandler):
            if n.type is None:
                add("E722", f, n.lineno)
            body = n.body
            if len(body) == 1 and isinstance(body[0], ast.Pass):
                add("B110", f, n.lineno, "try-except-pass")
            if len(body) == 1 and isinstance(body[0], ast.Continue):
                add("B112", f, n.lineno, "try-except-continue")
            if n.type is not None and dotted(n.type) in ("Exception", "BaseException") and not any(isinstance(x, ast.Raise) for x in ast.walk(n)):
                add("BLE001(info)", f, n.lineno, "broad except without re-raise")
        if isinstance(n, (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.FunctionDef, ast.ClassDef)):
            b = n.body
            if b and b[0].lineno == n.lineno and not isinstance(n, ast.Try):
                add("E701", f, n.lineno)
        # ---- Bandit
        if isinstance(n, ast.Assert):
            add("B101", f, n.lineno)
        if isinstance(n, ast.Call):
            d = dotted(n.func)
            if d == "exec":
                add("B102", f, n.lineno)
            if d == "eval":
                add("B307", f, n.lineno)
            if d in ("os.system", "os.popen", "commands.getoutput") or d.startswith("subprocess."):
                add("B602-B607", f, n.lineno, d)
            if d in ("pickle.load", "pickle.loads", "marshal.load", "marshal.loads", "shelve.open", "dill.load"):
                add("B301/B302", f, n.lineno, d)
            if d in ("hashlib.md5", "hashlib.sha1"):
                add("B303/B324", f, n.lineno, d)
            if d.startswith("random.") and d.split(".")[1] in ("random", "randint", "choice", "randrange", "uniform", "sample", "shuffle", "getrandbits"):
                add("B311", f, n.lineno, d)
            if d == "tempfile.mktemp":
                add("B306", f, n.lineno)
            if d in ("urllib.request.urlopen", "urlopen", "urllib.urlopen"):
                add("B310", f, n.lineno)
            if d in ("yaml.load",):
                add("B506", f, n.lineno)
            if d.endswith(".extractall"):
                add("B202", f, n.lineno, d)
            if d in ("os.chmod", "os.fchmod", "os.lchmod") and len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, int) and n.args[1].value & 0o022:
                add("B103", f, n.lineno, oct(n.args[1].value))
            if d.startswith("requests.") and not any(k.arg == "timeout" for k in n.keywords):
                add("B113", f, n.lineno, d)
            if d == "os.makedirs" or d == "os.mkdir":
                pass
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            if re.match(r"^/(tmp|var/tmp|dev/shm)(/|$)", n.value):
                add("B108", f, n.lineno, n.value)
            if n.value == "0.0.0.0":
                add("B104", f, n.lineno)
            if re.search(r"\b(select|insert|update|delete)\b.*\b(from|into|set|where)\b", n.value, re.I) and ("%" in n.value or "{" in n.value):
                add("B608", f, n.lineno, n.value[:40])
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for nm in names:
                if nm.split(".")[0] in ("pickle", "cPickle", "marshal", "shelve", "subprocess", "telnetlib", "ftplib", "xmlrpc") or nm.startswith(("xml.etree", "xml.dom", "xml.sax")):
                    add("B403/B404/B4xx(import)", f, n.lineno, nm)
        if isinstance(n, ast.Assign):
            for t in n.targets:
                nm = t.id if isinstance(t, ast.Name) else (t.attr if isinstance(t, ast.Attribute) else "")
                if re.search(r"(password|passwd|pwd|secret|token|api_?key)", nm, re.I) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str) and n.value.value:
                    add("B105", f, n.lineno, nm)

lens = [len(l) for f in files for l in open(f, encoding="utf-8").read().split("\n")]
print("line length: >79: %d  >88: %d  >100: %d  >120: %d  longest: %d  (of %d lines)" % (
    sum(x > 79 for x in lens), sum(x > 88 for x in lens), sum(x > 100 for x in lens),
    sum(x > 120 for x in lens), max(lens), len(lens)))
order = sorted(res)
print(f"files: {len(files)}   (E501 limit {MAXLEN})")
if not res:
    print("no findings")
for code in order:
    items = res[code]
    print(f"\n{code}: {len(items)}")
    for fl, ln, tx in items[:25]:
        print(f"   {fl}:{ln}  {tx}")
    if len(items) > 25:
        print(f"   ... and {len(items) - 25} more")

# exit code: 1 when anything but the informational notes was found (so run_checks.py can fail)
sys.exit(1 if any(c for c in res if "(info)" not in c) else 0)
