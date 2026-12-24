"""선택 검사. Gunicorn 설치 후 python -m pytest -q check_gunicorn.py로 실행한다."""
import json
import signal
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from urllib.request import urlopen

from test_transactions import post

import pytest


pytestmark = [pytest.mark.contract, pytest.mark.integration]


def wait_until(check):
    deadline = monotonic() + 10
    while not check():
        if monotonic() > deadline:
            raise AssertionError("워커 대기 시간 초과")
        sleep(0.05)


def test_worker_transactions(db, kit_estimate, tmp_path):
    access = tmp_path / "access.log"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        base = f"http://127.0.0.1:{sock.getsockname()[1]}/next/"
        server = subprocess.Popen([
            sys.executable, "-m", "gunicorn", "--workers", "2", "--bind", f"fd://{sock.fileno()}",
            "--access-logfile", str(access), "--access-logformat", "%(p)s %(U)s",
            'app:create_app(base_path="/next/")',
        ], pass_fds=(sock.fileno(),))

    def catalog():
        with urlopen(base + "products", timeout=5) as response:
            return json.load(response)

    def prices(price, quantity=30):
        return {"estimate": kit_estimate, "version": 1, "lines": [
            {"kit_id": 2, "quantity": 120, "price": price},
            {"kit_id": 3, "quantity": quantity, "price": price},
        ]}

    def workers(path):
        return {line.split()[0] for line in access.read_text().splitlines() if line.endswith("/next/" + path)}

    try:
        before = catalog()
        assert post(base + "prices", prices(50, quantity=0)) == 400
        assert catalog() == before
        # 두 워커가 같은 행을 기다리게 한 뒤 한꺼번에 잠금을 푼다.
        with ThreadPoolExecutor(2) as pool:
            with db.transaction():
                db.execute("SELECT id FROM estimate WHERE id=%s FOR UPDATE", (kit_estimate,))
                saves = [pool.submit(post, base + "prices", prices(p)) for p in (100, 200)]
                wait_until(lambda: db.execute("""
                    SELECT count(*) FROM pg_locks
                    WHERE relation = 'estimate'::regclass AND mode = 'RowShareLock' AND pid <> pg_backend_pid()
                """).fetchone()[0] == 2)
            assert sorted(job.result() for job in saves) == [204, 409]
        saved = catalog()
        assert saved["estimates"][0]["version"] == 2
        assert [row["price"] for row in saved["lines"]] in ([100, 100], [200, 200])
        original = workers("prices")
        assert len(original) == 2
        server.send_signal(signal.SIGHUP)

        def restarted():
            assert catalog() == saved
            return len(workers("products") - original) >= 2

        wait_until(restarted)
        assert db.execute("SELECT count(*) FROM mail").fetchone() == (1,)
    finally:
        server.terminate()
        server.wait(timeout=10)
