"""Observation orchestration regressions; no real capture, GUI, or input."""
import ast
import importlib.util
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.pycache_prefix = str(Path.home() / '.cache/desk/test-pycache')
ROOT = Path(__file__).resolve().parents[1]


def shell_function(name):
    source = (ROOT / 'desk').read_text()
    start = re.search(r'^' + name + r'\(\) \{', source, re.M).start()
    line = source[start:source.index('\n', start)]
    if line.rstrip().endswith('}'):
        return line
    return source[start:source.index('\n}', start) + 2]


@unittest.skipIf(sys.platform == "win32", "macOS Bash functions require a Unix shell")
class MacFlow(unittest.TestCase):
    def run_shell(self, script):
        with tempfile.TemporaryDirectory() as state:
            functions = '\n'.join(shell_function(n) for n in ('look', 'typed', 'then_look', 'click_text', 'click_effect'))
            return subprocess.run(['bash', '-c', 'set -eu\nSTATE="$1"\nQUIET=0\n'+functions+'\n'+script, 'test', state], text=True, capture_output=True)

    def test_batch_has_no_intermediate_scan_and_one_complete_final_result(self):
        result = self.run_shell('''
settle() { echo settled; }
see() { echo 'elements + image'; }
guard_keys() { return 0; }
focus_still() { return 0; }
focus() { cat >/dev/null; }
helper_stub() { case "$1" in focused) printf 'field\\tname\\t0,0,10,10\\n';; type|typekeys) echo delivered;; *) return 90;; esac; }
BIN=helper_stub
search_text() { echo 'unexpected OCR' >&2; return 99; }
QUIET=1
then_look typed 'fixture text'
then_look typed --keys 'next'
QUIET=0
then_look true
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['delivered', 'delivered', 'settled', 'elements + image'])

    def test_input_failure_does_not_recognize_or_continue(self):
        result = self.run_shell('''
settle() { echo unexpected; }
see() { echo unexpected; }
then_look false
''')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_name_click_uses_last_list_without_hidden_recognition(self):
        result = self.run_shell('''
touch "$STATE/elements.tsv"
see_build() { echo 'unexpected recognition'; return 99; }
find_hits() { echo fixture; }
choose_hit() { echo fixture; }
press_line() { echo clicked; }
click_text fixture
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'clicked')

    def test_quiet_click_does_not_wait_or_capture_result(self):
        result = self.run_shell('''
QUIET=1
touch "$STATE/pre.png"
sleep() { echo unexpected; return 99; }
capture() { echo unexpected; return 99; }
click_effect
[ ! -f "$STATE/pre.png" ]
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')


class LinuxFlow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        tree = ast.parse((ROOT / 'linux/desk_linux.py').read_text())
        session = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Session')
        session.body = [n for n in session.body if isinstance(n, ast.FunctionDef) and n.name in ('observe', 'after', 'keywindow')]
        self.click, self.fusion = Mock(), Mock()
        self.scope = {'STATE': Path(self.temp.name), 'CLICK': self.click, 'FUSION': self.fusion,
                      'STYLE': {'scanControl': '#0000ff', 'scanText': '#ffff00', 'scanDetection': '#ff00ff'},
                      'DeskError': type('DeskError', (Exception,), {})}
        exec(compile(ast.Module(body=[session], type_ignores=[]), 'desk_linux.py', 'exec'), self.scope)
        self.session = self.scope['Session']()
        self.window = {'id': 1, 'pid': 2, 'box': [0, 0, 100, 100], 'epoch': 'fixture', 'app': 'Fixture', 'title': 'Test'}
        self.elements = [{'box': [10, 10, 20, 20], 'kind': 'button', 'name': 'OK', 'state': '', 'src': ['A']}]
        s = self.session
        s.quiet = False
        s.current = Mock(return_value=self.window)
        s.capture = Mock(return_value=(Path(self.temp.name) / 'result.png', [0, 0, 100, 100]))
        s.recognize = Mock(return_value=(self.elements, [{'focused': True}]))
        s.accessibility = Mock(return_value=[])
        s.idle = Mock()
        s.marks = Mock()
        s.backend = SimpleNamespace(region=[0, 0, 100, 100])
        s.place_marks = Mock()

    def test_final_capture_is_recognized_once_and_reusable(self):
        output = self.session.after(self.window)
        self.session.capture.assert_called_once_with()
        self.session.recognize.assert_called_once()
        self.session.accessibility.assert_not_called()
        self.session.idle.assert_not_called()
        self.assertIs(self.session.observation['elements'], self.elements)
        self.assertIn('OK', output)
        self.assertIn('-marked.png', output)
        self.fusion.redact_image.assert_called_once()
        self.session.marks.scan.assert_called_once()

    def test_quiet_action_has_no_capture_or_recognition(self):
        self.session.quiet = True
        self.assertEqual(self.session.after(self.window), '입력 완료')
        self.session.capture.assert_not_called()
        self.session.recognize.assert_not_called()
        self.assertIsNone(self.session.observation)

    def test_user_intervention_during_capture_is_refused(self):
        self.session.current.side_effect = [self.window, {**self.window, 'epoch': 'changed'}]
        with self.assertRaises(self.scope['DeskError']):
            self.session.after(self.window)
        self.session.recognize.assert_not_called()

    def test_window_change_during_capture_is_refused(self):
        self.session.current.side_effect = [self.window, {**self.window, 'id': 5}]
        with self.assertRaises(self.scope['DeskError']):
            self.session.after(self.window)
        self.session.recognize.assert_not_called()


class WindowsFlow(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('windows_flow', ROOT / 'windows/desk_windows.py')
        self.win = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.win)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.win.STATE = Path(self.temp.name)
        self.win.CLICK = Mock()
        self.window = {'app': 'Fixture', 'title': 'Test'}

    def test_final_recognition_uses_native_result_capture(self):
        w = self.win
        result = {'closed': False, 'after': self.window, 'preBox': [0, 0, 100, 100], 'postBox': [0, 0, 100, 100], 'editBox': None}
        with patch.multiple(w, wait_idle=Mock(), load=Mock(return_value={'window': self.window, 'inputEpoch': 'fixture'}),
                            blocked_host=Mock(), log=Mock(), native=Mock(return_value=result), remember=Mock(),
                            image_changes=Mock(return_value=(True, True)), snapshot=Mock()):
            w.action('key', ['return'])
            w.snapshot.assert_called_once_with(frame=(w.STATE / 'post.png', result['postBox'], self.window, 'fixture'))

    def test_name_click_never_silently_recognizes_again(self):
        w = self.win
        for valid in (True, False):
            with self.subTest(valid=valid):
                cached = {'window': self.window, 'elements': []} if valid else None
                def load(name):
                    return {'expect.json': {'window': self.window}, 'elements.json': cached,
                            'observation.json': {'inputEpoch': 'fixture'}}.get(name)
                w.CLICK.input_epoch.return_value = 'fixture'
                with patch.multiple(w, build=Mock(), ensure_session=Mock(), wait_idle=Mock(), blocked_host=Mock(),
                                    load=Mock(side_effect=load), signature=Mock(return_value=1), snapshot=Mock()):
                    with self.assertRaises(w.DeskError) as error:
                        w.dispatch('click-text', ['Missing'])
                    self.assertEqual(error.exception.code, 1 if valid else 6)
                    w.snapshot.assert_not_called()


if __name__ == '__main__':
    unittest.main()
