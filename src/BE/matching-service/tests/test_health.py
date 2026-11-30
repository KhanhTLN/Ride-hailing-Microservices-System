from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from matching import __main__ as entrypoint
from matching.config import Settings


def test_liveness_detects_stopped_workers_without_restarting_for_dependency_errors(monkeypatch):
    # Exercise the actual FastAPI endpoint created by the CLI, without DB/Kafka.
    runtime = SimpleNamespace(failed=False, stop=Event(), threads=[SimpleNamespace(is_alive=lambda: True)])

    class FakeRuntime:
        def __init__(self, *_):
            pass

        def __enter__(self):
            return runtime

        def __exit__(self, *_):
            pass

    settings = Settings(demo_mode=True)
    monkeypatch.setattr(entrypoint, "Settings", lambda: settings)
    database = Mock()
    database.session.side_effect = ConnectionError("Database is temporarily unavailable")
    monkeypatch.setattr(entrypoint, "Database", Mock(return_value=database))
    monkeypatch.setattr("matching.driver.DriverClient", Mock())
    monkeypatch.setattr("matching.runtime.Runtime", FakeRuntime)
    monkeypatch.setattr("confluent_kafka.admin.AdminClient", Mock())
    monkeypatch.setattr("sys.argv", ["matching"])

    def run(app, **_):
        with TestClient(app) as client:
            assert client.get("/internal/matching/health/ready").status_code == 503
            assert client.get("/internal/matching/health/live").status_code == 200
            runtime.failed = True
            assert client.get("/internal/matching/health/live").status_code == 503
            runtime.failed = False
            runtime.stop.set()
            assert client.get("/internal/matching/health/live").status_code == 503
            runtime.stop.clear()
            runtime.threads = [SimpleNamespace(is_alive=lambda: False)]
            assert client.get("/internal/matching/health/live").status_code == 503

    monkeypatch.setattr("uvicorn.run", run)
    entrypoint.main()
