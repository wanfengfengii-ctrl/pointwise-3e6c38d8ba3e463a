"""Run this project's full unittest suite and the level-check loopback lab.

This is the repository's single verification entry (see
.pointwise-runtime.json).  Both stages must pass; the level lab exercises the
real three-process loopback workflow documented in LEVEL_CHECKS.md.
"""
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def run_unittest_suite() -> tuple[bool, int]:
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'), top_level_dir=str(ROOT))
    if suite.countTestCases():
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    else:
        print('No tests discovered in tests/', file=sys.stderr)
        result = unittest.TestResult()
    for status, failed_cases in (
        ('FAIL', (test for test, _ in result.failures)),
        ('ERROR', (test for test, _ in result.errors)),
        ('UNEXPECTED_SUCCESS', result.unexpectedSuccesses),
    ):
        for test in failed_cases:
            print(f'{status} {test.id()}')
    successful = result.testsRun > 0 and result.wasSuccessful()
    print(f'TEST SUMMARY total={result.testsRun} failures={len(result.failures)} '
          f'errors={len(result.errors)} skipped={len(result.skipped)} '
          f'expected_failures={len(result.expectedFailures)} '
          f'unexpected_successes={len(result.unexpectedSuccesses)} '
          f'result={"PASS" if successful else "FAIL"}')
    return successful, result.testsRun


def run_level_lab() -> bool:
    print('LEVEL CHECK LAB: python3 -B level_checks_lab.py verify', flush=True)
    completed = subprocess.run(
        [sys.executable, '-B', str(ROOT / 'level_checks_lab.py'), 'verify'],
        cwd=ROOT,
    )
    return completed.returncode == 0


def main():
    unit_ok, _ = run_unittest_suite()
    lab_ok = run_level_lab()
    print(f'VERIFY SUMMARY unittest={"PASS" if unit_ok else "FAIL"} '
          f'level_lab={"PASS" if lab_ok else "FAIL"} '
          f'result={"PASS" if unit_ok and lab_ok else "FAIL"}', flush=True)
    return 0 if unit_ok and lab_ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
