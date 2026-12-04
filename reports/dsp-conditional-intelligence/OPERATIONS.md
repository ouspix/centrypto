# Runbook

The single research unit is `centrypto-conditional-shadow.service` in the Centrypto-Recovery WSL user manager. Its source is [centrypto-conditional-shadow.service](centrypto-conditional-shadow.service). It is enabled for the recovery user, who already has linger enabled. The recorder returns after the registered end, and a later start can close an incomplete archive while leaving the missing slots visible. Windows or WSL host downtime still removes observation time. There is no data backfill into first-seen observations. The retired research timers and observers keep their inactive state.

The sealed runtime uses `websockets==15.0.1` from the isolated `.runtime/dsp-v3/conditional-intelligence/env` target and the existing scientific Python. The process checks the study hash and dependency version on launch. Market records live in `.runtime/dsp-v3/conditional-intelligence/shadow.sqlite3`, with UTC decision, exchange-event and local receipt times. There is no database connection to production.

Use the health table rather than inspecting intermediate study performance.

~~~bash
systemctl --user status centrypto-conditional-shadow.service
journalctl --user -u centrypto-conditional-shadow.service -n 50 --no-pager
sqlite3 -readonly .runtime/dsp-v3/conditional-intelligence/shadow.sqlite3 'SELECT time_ms,state,detail FROM health ORDER BY time_ms DESC LIMIT 10'
~~~

To reproduce historical diagnostics or the software-only tests, restore the pinned market and endpoint tapes using the [native audit recovery guide](../dsp-native-audit/RECOVERY.md), then run from the repository root.

~~~bash
p=.runtime/dsp-v3/full-history/cuda-venv/bin/python
r=.runtime/dsp-v3/conditional-intelligence
d=reports/dsp-conditional-intelligence
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 PYTHONPATH="$PWD/$r/env"
"$p" -B "$d/test_shadow.py"
"$p" -B "$d/history_checks.py"
"$p" -B "$d/transition.py"
~~~

The frozen prospective scorer refuses to run before January 31, 2027 00:00 UTC. It opens the SQLite database read-only, checks the freeze digest, and writes exactly one result directory.

~~~bash
"$p" -B "$d/evaluate.py"
~~~

The verified G: copy under **G:\Backup\Centrypto-conditional-intelligence-20261204** contains historical results, the preregistration, code and start metadata. It describes the kickoff state. The live research tape remains in the scoped WSL SQLite archive. [Historical manifest](HISTORICAL_ARTIFACTS.json)
