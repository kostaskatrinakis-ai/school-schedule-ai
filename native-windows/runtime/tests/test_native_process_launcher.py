import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


LAUNCHER = Path(__file__).resolve().parents[1] / 'scripts' / 'native_process_launcher.py'


class NativeProcessLauncherTests(unittest.TestCase):
    def test_child_output_and_exit_code_are_preserved(self):
        code = 'import sys; print("launcher-child"); sys.exit(7)'
        result = subprocess.run([sys.executable, '-B', str(LAUNCHER), '-c', code],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(result.stdout.strip(), 'launcher-child')

    @unittest.skipIf(os.name == 'nt', 'POSIX process groups')
    def test_posix_child_has_a_private_process_group(self):
        code = 'import os; print(os.getpgrp() == os.getpid())'
        result = subprocess.run([sys.executable, '-B', str(LAUNCHER), '-c', code],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'True')

    def test_windows_branch_starts_a_group_and_returns_child_status(self):
        spec = importlib.util.spec_from_file_location('launcher_under_test', LAUNCHER)
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        child = Mock()
        child.wait.return_value = 7
        popen = Mock(return_value=child)
        with patch.object(launcher, 'os', SimpleNamespace(name='nt')), \
             patch.object(launcher, 'subprocess', SimpleNamespace(
                 Popen=popen, CREATE_NEW_PROCESS_GROUP=512)), \
             patch.object(launcher, 'sys', SimpleNamespace(
                 executable='python.exe', argv=['launcher.py', '-c', 'pass'])):
            self.assertEqual(launcher.main(), 7)
        popen.assert_called_once_with(['python.exe', '-c', 'pass'], creationflags=512)
        child.wait.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
