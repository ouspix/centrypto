#!/usr/bin/env python3
"""Recover a hung Chrome collector using the authenticated bridge heartbeat."""

import argparse
import http.client
import json
import os
from pathlib import Path
import select
import shlex
import signal
import subprocess
import tempfile
import time
from typing import NamedTuple

BROWSER = 'centrypto-news-browser.service'
BRIDGE = 'centrypto-news-bridge.service'
STARTUP_GRACE_SECONDS = 300
STOP_TIMEOUT_SECONDS = 15
CRON_TAG = 'centrypto-news-watchdog'


class Service(NamedTuple):
    pid: int
    started_at: float
    restart: str


def running_service(unit):
    result = subprocess.check_output([
        '/usr/bin/systemctl', 'show', unit,
        '-p', 'SubState', '-p', 'MainPID', '-p', 'ActiveEnterTimestampMonotonic', '-p', 'Restart',
    ], text=True, timeout=4)
    fields = dict(line.split('=', 1) for line in result.splitlines() if '=' in line)
    pid = int(fields.get('MainPID', '0'))
    started = int(fields.get('ActiveEnterTimestampMonotonic', '0'))
    if fields.get('SubState') == 'running' and pid > 1 and started > 0:
        return Service(pid, started / 1_000_000, fields.get('Restart', ''))
    return None


def polling(bridge):
    # Both services run as the same collector user. Keep the existing token
    # in memory and send it only to the bridge's loopback socket.
    entries = Path(f'/proc/{bridge.pid}/environ').read_bytes().split(b'\0')
    prefix = b'NEWS_BRIDGE_TOKEN='
    token = next((entry[len(prefix):] for entry in entries if entry.startswith(prefix)), b'')
    if len(token) < 32:
        raise RuntimeError('bridge health credential unavailable')
    connection = http.client.HTTPConnection('127.0.0.1', 4318, timeout=4)
    try:
        connection.request('GET', '/v1/health', headers={'Authorization': b'Bearer ' + token})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f'bridge health returned HTTP {response.status}')
        health = json.loads(response.read(4096))
        if not isinstance(health, dict) or type(health.get('browserConnected')) is not bool:
            raise RuntimeError('bridge health response did not contain a polling heartbeat')
        return health['browserConnected']
    finally:
        connection.close()


def check(*, dry_run=False):
    browser, bridge = running_service(BROWSER), running_service(BRIDGE)
    if not browser or not bridge or browser.restart != 'always':
        return 'Skipped: collector services are not ready for automatic recovery'
    if polling(bridge):
        return 'Polling heartbeat is healthy'
    if time.monotonic() - max(browser.started_at, bridge.started_at) < STARTUP_GRACE_SECONDS:
        return 'Skipped: browser or bridge is within its five-minute startup grace period'
    if dry_run:
        return 'Polling heartbeat is stale: an active watchdog would check again and restart Chrome'

    # A pidfd is bound to the original process even if its PID gets recycled.
    try:
        pidfd = os.pidfd_open(browser.pid)
    except ProcessLookupError:
        return 'Skipped: collector process already exited'
    try:
        if running_service(BROWSER) != browser or running_service(BRIDGE) != bridge or polling(bridge):
            return 'Skipped: collector recovered or its service state changed'
        signal.pidfd_send_signal(pidfd, signal.SIGTERM)
        if not select.select([pidfd], [], [], STOP_TIMEOUT_SECONDS)[0]:
            signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        return f'Restart requested for collector process {browser.pid} after a stale polling heartbeat'
    except ProcessLookupError:
        return 'Collector process exited; systemd handles relaunch'
    finally:
        os.close(pidfd)


def install():
    if os.geteuid() == 0:
        raise RuntimeError('run --install as the collector user')
    target = Path.home() / '.local/lib/centrypto/news_watchdog.py'
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as staged:
        staged.write(Path(__file__).read_bytes())
    Path(staged.name).replace(target)

    existing = subprocess.run(['/usr/bin/crontab', '-l'], capture_output=True, text=True,
                              env={**os.environ, 'LC_ALL': 'C'}, timeout=5)
    if existing.returncode and 'no crontab for ' not in existing.stderr:
        raise RuntimeError('could not read existing crontab')
    lines = [line for line in existing.stdout.splitlines() if not line.endswith(f'# {CRON_TAG}')]
    lines.append(f'* * * * * /usr/bin/python3 {shlex.quote(str(target))} 2>&1'
                 f' | /usr/bin/logger -t {CRON_TAG} # {CRON_TAG}')
    subprocess.run(['/usr/bin/crontab', '-'], input='\n'.join(lines) + '\n',
                   text=True, timeout=5, check=True)
    return 'Installed collector watchdog to run every minute'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--install', action='store_true')
    mode.add_argument('--check', action='store_true', help='report health without sending signals')
    args = parser.parse_args()
    try:
        print(install() if args.install else check(dry_run=args.check))
    except (OSError, ValueError, RuntimeError, http.client.HTTPException, subprocess.SubprocessError) as error:
        # Diagnostics must never include the health token, including malformed input.
        detail = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print(f'Collector watchdog could not complete its check: {detail}')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
