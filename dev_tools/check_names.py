"""Names used but never defined anywhere in a module (a missing function / constant would be a
NameError at run time).  Run before every release:   python3 check_names.py path/to/borehole_sections
Prints "ok" for every file without such a name.  (A quick substitute for pyflakes.)"""
import ast, builtins, sys, glob
FOUND = False
for path in sorted(glob.glob(sys.argv[1]+'/*.py')):
    t=ast.parse(open(path,encoding='utf-8').read())
    defined=set(dir(builtins))|{'__file__','__name__'}
    for n in ast.walk(t):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): defined.add(n.name)
        if isinstance(n,ast.arg): defined.add(n.arg)
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            for a in n.names: defined.add((a.asname or a.name).split('.')[0])
        if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del)): defined.add(n.id)
        if isinstance(n,ast.ExceptHandler) and n.name: defined.add(n.name)
        if isinstance(n,(ast.Global,ast.Nonlocal)): defined.update(n.names)
        if isinstance(n,ast.alias): pass
    bad={}
    for n in ast.walk(t):
        if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load) and n.id not in defined:
            bad.setdefault(n.id,[]).append(n.lineno)
    print(path.split('/')[-1], bad if bad else 'ok')
    FOUND = FOUND or bool(bad)
sys.exit(1 if FOUND else 0)
