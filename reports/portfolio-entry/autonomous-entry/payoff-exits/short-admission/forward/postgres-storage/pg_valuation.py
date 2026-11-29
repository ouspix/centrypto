"""Supply PostgreSQL rows to the unchanged frozen evaluator."""

import argparse
from contextlib import contextmanager, closing
from itertools import count

from archive_runtime import connect
import evaluate as frozen


class Result:
    def __init__(self, connection, names, query, params):
        self.connection, self.names = connection, names
        self.query, self.params = query, params

    def __iter__(self):
        name = f"shadow_rows_{next(self.names)}"
        with self.connection.cursor(name=name) as cursor:
            cursor.itersize = 2048
            cursor.execute(self.query, self.params)
            yield from cursor

    def fetchone(self):
        with closing(iter(self)) as rows:
            return next(rows, None)


class ReadSnapshot:
    def __init__(self, connection):
        self.connection = connection
        self.names = count()

    @contextmanager
    def readonly(self, path):
        if path not in (frozen.OBSERVATIONS, frozen.PUBLIC):
            raise ValueError(f"No PostgreSQL source configured for {path}")
        yield self

    def execute(self, query, params=()):
        translated = query.replace("?", "%s")
        # SQLite's WITHOUT ROWID tables break otherwise identical keys by fingerprint.
        if " ORDER BY " in translated:
            translated = translated.rstrip().rstrip(";") + ",fingerprint"
        return Result(self.connection, self.names, translated, params)


@contextmanager
def snapshot():
    with connect() as connection, connection.transaction():
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield ReadSnapshot(connection)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("status","evaluate"))
    args = parser.parse_args()
    spec = frozen.load(frozen.PROTOCOL)
    frozen.check_lock(spec)
    frozen.torch.set_num_threads(2)
    frozen.torch.set_num_interop_threads(1)
    with snapshot() as archive:
        frozen.readonly = archive.readonly
        if args.stage == "status":
            frozen.health(spec)
        else:
            frozen.CACHE.mkdir(exist_ok=True,parents=True)
            with (frozen.CACHE/"valuation.lock").open("a") as handle:
                frozen.fcntl.flock(handle,frozen.fcntl.LOCK_EX|frozen.fcntl.LOCK_NB)
                frozen.evaluate(spec)


if __name__ == "__main__":
    main()
