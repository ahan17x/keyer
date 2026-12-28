"""Planted copies of gl_full run 51370192306's real results files (artifact
gl_full_results), to show what test/gl_report.py counts."""
import os, re, shutil, sys
src, dst = sys.argv[1], sys.argv[2]
for p in ("R1_skipped", "R2_error", "R3_timing_test_missing"):
    shutil.rmtree(os.path.join(dst, p), ignore_errors=True)
    shutil.copytree(src, os.path.join(dst, p))
def edit(path, f):
    t = open(path).read(); u = f(t); assert u != t, path; open(path, "w").write(u)
# R1: one zero-delay test reported as skipped (a runtime skip, e.g. pytest.skip at gate level)
edit(os.path.join(dst, "R1_skipped/gl_0.xml"), lambda t: re.sub(r'(<testcase [^>]*>)', r'\1<skipped message="planted: skipped at gate level" />', t, count=1))
# R2: one zero-delay test reported with an <error> element (cocotb's status "error")
edit(os.path.join(dst, "R2_error/gl_0.xml"), lambda t: re.sub(r'(<testcase [^>]*>)', r'\1<error message="planted: Test initialization failed" />', t, count=1))
# R3: one timing test of the slow corner has no result (a test renamed, so the group's filter no longer matches it)
edit(os.path.join(dst, "R3_timing_test_missing/timing_slow_tile0.xml"),
     lambda t: re.sub(r'<testcase classname="test" name="test_lockstep_uart_loopback".*?</testcase>', '', t, count=1, flags=re.S))
print("written")
