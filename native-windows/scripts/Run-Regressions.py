"""Run Windows regressions against a disposable runtime copy and test-only pytest."""
import argparse
import os
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--test-deps', type=Path, required=True)
parser.add_argument('--report', type=Path, required=True)
args, selectors = parser.parse_known_args()
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding='utf-8')
sys.path[:0] = [str(args.runtime.resolve()), str(args.test_deps.resolve())]
os.chdir(args.runtime)
os.environ['SCHOOL_SCHEDULE_CODEX_DISABLE_KEYCHAIN'] = '1'
os.environ['SCHOOL_SCHEDULE_CODEX_HOME'] = str(args.report.parent / 'test-auth' / 'CodexHome')
os.environ['SCHOOL_SCHEDULE_CODEX_SESSION_DIR'] = str(args.report.parent / 'test-auth')
os.environ['SCHOOL_SCHEDULE_DESKTOP_BRIDGE_DIR'] = str(args.report.parent / 'test-auth')
import pytest
raise SystemExit(pytest.main(['-q', '--tb=short', '--durations=10', f'--junitxml={args.report}', *(selectors or ['tests'])]))
