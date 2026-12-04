"""Everything that can be checked without QGIS, one after another:   python3 run_checks.py [folder]

folder = the folder that contains borehole_sections/ (default: unpacks the borehole_sections_*.zip next to
dev_tools/).  Ends with exit code 0 only when every check passed."""
import glob
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def package_parent():
    if len(sys.argv) > 1:
        return sys.argv[1]
    if os.path.isdir(os.path.join(ROOT, "borehole_sections")):
        return ROOT
    zips = sorted(glob.glob(os.path.join(ROOT, "borehole_sections_*.zip")))
    if not zips:
        sys.exit("borehole_sections was not found")
    tmp = tempfile.mkdtemp(prefix="bhs_checks_")
    with zipfile.ZipFile(zips[-1]) as zf:
        zf.extractall(tmp)
    return tmp


def run(title, cmd, env=None):
    print(f"\n=== {title}")
    result = subprocess.run(cmd, env=env)
    return result.returncode == 0


parent = package_parent()
pkg = os.path.join(parent, "borehole_sections")
env = dict(os.environ, BOREHOLE_PKG_PARENT=parent)
ok = True
ok &= run("syntax", [sys.executable, "-m", "compileall", "-q", pkg])
ok &= run("undefined names", [sys.executable, os.path.join(HERE, "check_names.py"), pkg])
ok &= run("lint (lite)", [sys.executable, os.path.join(HERE, "lint_lite.py"), pkg, "120"])
ok &= run("tests", [sys.executable, "-m", "unittest", "discover", "-s", os.path.join(ROOT, "tests"),
                    "-p", "test_*.py"], env)
print("\nALL CHECKS PASSED" if ok else "\nSOME CHECK FAILED")
sys.exit(0 if ok else 1)
