"""Private macOS input regressions; no GUI, real input, or credentials."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    start = re.search(r'^' + re.escape(name) + r'\(\) \{', source, re.M).start()
    return source[start:source.index('\n}', start) + 2]


class PrivateInput(unittest.TestCase):
    def shell(self, value, guard=0, focus=0, delivery=0):
        source = (ROOT / 'desk').read_text()
        dispatch = source[source.index('    type)\n'):source.index('    front) window_title')]
        definitions = '\n'.join(function(source, n) for n in ('typed_private', 'then_look'))
        script = '''set -u
die() { echo "$*" >&2; exit 2; }
helper() { echo Fixture; }
short() { printf '%s' "$*"; }
guard_keys() { return "$GUARD_RESULT"; }
focus_still() { return "$FOCUS_RESULT"; }
look() { echo observed; }
private_helper() {
    [ "$#" = 1 ] && [ "$1" = typeascii-stdin ] || return 90
    actual=$(cat)
    [ -n "$actual" ] || return 2
    [ "$actual" = "$EXPECTED" ] || return 91
    echo delivered
    return "$DELIVERY_RESULT"
}
BIN=private_helper
act() { echo "$1"; shift; "$@" </dev/null & wait "$!"; }
cmd=type
set -- --private-ascii-stdin
'''
        result = subprocess.run(
            ['bash', '-c', script + definitions + '\ncase "$cmd" in\n' + dispatch + '\nesac'],
            input=value, text=True, capture_output=True,
            env={'PATH': '/usr/bin:/bin', 'EXPECTED': value, 'GUARD_RESULT': str(guard),
                 'FOCUS_RESULT': str(focus), 'DELIVERY_RESULT': str(delivery)},
        )
        if value:
            self.assertNotIn(value, result.stdout + result.stderr)
        return result

    def test_stdin_reaches_helper_without_secret_arguments_or_action_labels(self):
        result = self.shell('FixtureSecret!42')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['비밀값 키보드 입력 · Fixture', 'delivered', 'observed'])

    def test_empty_input_has_no_delivery(self):
        result = self.shell('')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('delivered', result.stdout)
        self.assertNotIn('observed', result.stdout)

    def test_guard_focus_and_helper_failures_preserve_exit_code(self):
        for options, code in [({'guard': 1}, 1), ({'guard': 6}, 6), ({'focus': 6}, 6), ({'delivery': 6}, 6)]:
            with self.subTest(options=options):
                result = self.shell('FixtureSecret!42', **options)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertNotIn('observed', result.stdout)
                if not options.get('delivery'):
                    self.assertNotIn('delivered', result.stdout)

    @unittest.skipUnless(Path('/usr/bin/swiftc').exists(), 'requires macOS Swift compiler')
    def test_ascii_mapping_and_invalid_payloads_before_any_key(self):
        source = (ROOT / 'desk-helper.swift').read_text()
        codes = re.search(r'let keyCodes: \[String: CGKeyCode\] = \[.*?\n\]', source, re.S)[0]
        start = source.index('func privateASCIIInput() {')
        implementation = source[start:source.index('\n}', start) + 2]
        fixture = '''import Foundation
typealias CGKeyCode = UInt16
func die(_ message: String) -> Never { exit(2) }
func key(_ combo: String) { print(combo) }
'''
        with tempfile.TemporaryDirectory() as folder:
            swift = Path(folder) / 'main.swift'
            binary = Path(folder) / 'fixture'
            swift.write_text(fixture + codes + '\n' + implementation + '\nprivateASCIIInput()\n')
            subprocess.run(['/usr/bin/swiftc', str(swift), '-o', str(binary)], check=True, capture_output=True)
            result = subprocess.run([str(binary)], input='Az!_? 19', text=True, capture_output=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout.splitlines(), ['shift+a', 'z', 'shift+1', 'shift+-', 'shift+/', 'space', '1', '9'])
            for invalid in ['', 'safe\nnext', 'safe\n', 'safe\x00', 'safe한글', 'x' * 4097]:
                result = subprocess.run([str(binary)], input=invalid, text=True, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
