#!/usr/bin/env python3
"""Check the tested req-group DWS baseline before any account or group operation."""
import json
import os
import re
import shutil
import subprocess
import sys

MIN_VERSION = (1, 0, 57)


def supported(version):
    # Only stable SemVer releases (optional build metadata); compare numeric components.
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:\+[0-9A-Za-z.-]+)?', str(version))
    return bool(match and tuple(map(int, match.group(1, 2, 3))) >= MIN_VERSION)


def check():
    executable = shutil.which('dws')
    result = {'ok': False, 'minimum_version': '.'.join(map(str, MIN_VERSION)),
              'version': None, 'executable': os.path.realpath(executable) if executable else None}
    if not executable:
        result['reason'] = 'dws_not_found'
    else:
        try:
            response = subprocess.run([executable, 'version', '--format', 'json'],
                                      capture_output=True, text=True, timeout=10, check=False)
            if response.returncode:
                raise ValueError('version command failed')
            payload = json.loads(response.stdout)
            version = payload.get('version') if isinstance(payload, dict) else None
            result['version'] = version if isinstance(version, str) else None
            result['ok'] = supported(version)
            result['reason'] = 'supported' if result['ok'] else 'unsupported_version'
        except (OSError, subprocess.TimeoutExpired, ValueError):
            result['reason'] = 'version_unavailable'
    if not result['ok']:
        result['remediation'] = ('req-group requires stable dws >= ' + result['minimum_version'] +
            '; install/upgrade DWS (dws upgrade --format json), then rerun this check. '
            'Check the executable path for older installations. Restart the listener after upgrading; '
            'updating skill files alone does not upgrade the CLI or its running process.')
    return result


if __name__ == '__main__':
    result = check()
    print(json.dumps(result, ensure_ascii=False), file=sys.stdout if result['ok'] else sys.stderr)
    raise SystemExit(0 if result['ok'] else 1)
