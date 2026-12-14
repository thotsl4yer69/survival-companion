"""The obsolete development service must remain impossible to start or deploy."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LegacyDisabledTests(unittest.TestCase):
    def test_entrypoint_is_explicitly_disabled_before_dependencies(self):
        source = (ROOT / 'server.js').read_text(encoding='utf-8')
        self.assertIn('LEGACY_SERVER_DISABLED', source)
        self.assertLess(source.index('LEGACY_SERVER_DISABLED'), source.index("await import('express')"))

    def test_deploy_script_contains_no_service_or_firewall_actions(self):
        source = (ROOT / 'deploy.sh').read_text(encoding='utf-8')
        self.assertIn('LEGACY_DEPLOYMENT_DISABLED', source)
        for forbidden in ('systemctl enable', 'ufw allow', 'ExecStart=/usr/bin/node'):
            self.assertNotIn(forbidden, source)

    def test_node_exits_without_opening_a_service(self):
        # Only execute once the no-side-effects guard is present.
        source = (ROOT / 'server.js').read_text(encoding='utf-8')
        if 'LEGACY_SERVER_DISABLED' not in source:
            self.fail('Refusing to execute unguarded legacy server')
        result = subprocess.run(['node', str(ROOT / 'server.js')], cwd=ROOT,
                                text=True, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('LEGACY_SERVER_DISABLED', result.stderr)


if __name__ == '__main__':
    unittest.main()
