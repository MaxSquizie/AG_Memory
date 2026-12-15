import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from ah.incremental.driver import Driver, Turn
from ah.incremental.server import Endpoint, ModelSession


@pytest.fixture
def local_server():
    class Handler(BaseHTTPRequestHandler):
        def respond(self, obj):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(obj).encode())

        def do_GET(self):
            self.server.calls.append(self.path)
            if self.path == "/api/v1/models" and self.server.native:
                self.respond(
                    {
                        "models": [
                            {"type": "llm", "key": "cold", "loaded_instances": []},
                            {
                                "type": "llm",
                                "key": "hot",
                                "loaded_instances": [{"id": i} for i in self.server.ids],
                            },
                        ]
                    }
                )
            elif self.path == "/v1/models":
                self.respond({"data": [{"id": i} for i in self.server.ids]})
            else:
                self.send_error(404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.calls.append((self.path, body, self.headers.get("Authorization")))
            self.respond({"choices": [{"message": {"content": next(self.server.replies)}}]})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.calls = []
        server.ids = ["running"]
        server.native = True
        server.endpoint = Endpoint(f"http://127.0.0.1:{server.server_port}/v1", key="test")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("native", [True, False])
def test_probe_transport_is_lazy_reuses_active_model_and_preserves_abstention(local_server, native):
    server = local_server
    server.native = native
    server.replies = iter(["invalid", "1", "?"])
    driver = Driver(ModelSession(server.endpoint))
    assert driver.process("Я вижу реку.", Turn("a"))[-1].decision.admissible
    assert not server.calls
    first = driver.process("Он читает.", Turn("b"))[-1].decision
    assert first.admissible and first.probes[0].responses == ("invalid", "1")
    second = driver.process("Он пишет.", Turn("c"))[-1].decision
    assert not second.admissible and second.issues[0].code == "AMBIGUOUS"
    assert server.calls.count("/api/v1/models") == 1 and server.calls.count("/v1/models") == int(not native)
    assert server.calls[-3] == server.calls[-2]
    for path, body, auth in server.calls[-3:]:
        assert path == "/v1/chat/completions" and body["model"] == "running" and auth == "Bearer test"
        assert set(json.loads(body["messages"][-1]["content"])["options"]) == {"1", "2"}


def test_no_automatic_model_load_or_arbitrary_choice(local_server):
    server = local_server
    for ids in ([], ["left", "right"]):
        server.ids = ids
        with pytest.raises(RuntimeError):
            server.endpoint.resolve()
    assert Endpoint(server.endpoint.url, "right").resolve() == "right"
    assert server.calls == ["/api/v1/models"] * 3


def test_morphology_narrows_the_graph_before_role_selection_and_never_uses_legacy(
    local_server, tmp_path, monkeypatch
):
    from ah.formalizer import native_frontend
    from ah.incremental.ir_compiler import commit_frontier
    from tools.formalizer_v7_test_support import native_fixture

    def unexpected(*args, **kwargs):
        pytest.fail("Legacy interpretation entered")

    monkeypatch.setattr(native_frontend, "run_srl", unexpected)
    monkeypatch.setattr(native_frontend, "_interpret_state", unexpected)
    server = local_server
    server.replies = iter(["?"])
    session = ModelSession(server.endpoint)
    text = "У причала стоит катер."
    pending = Driver(session).process(text, Turn("start"))[-1].decision
    assert not pending.admissible and len(pending.probes) == 1
    options = pending.probes[0].options
    assert len({o.split(" (")[0] for o in options}) > 1
    choice = next(str(i) for i, o in enumerate(options, 1) if o.startswith("стоять ("))
    server.replies = iter([choice, "?"])
    narrowed = Driver(session).process(text, Turn("wait"))[-1].decision
    assert not narrowed.admissible and len(narrowed.probes) == 2
    role = str(narrowed.probes[-1].options.index("LOCATION") + 1)
    server.replies = iter([choice, role])
    step = Driver(session).process(text, Turn("final"))[-1]
    assert step.decision.admissible and step.decision.readings == 1
    store, binding, release = native_fixture(tmp_path / "ledger")
    _, report = commit_frontier(step, text, store, binding, release, session)
    (root,) = report.node_refs
    assert set(store.ledger.data["nodes"][root]["actants"]) == {"SUBJECT", "LOCATION"}
    assert len(binding.input_snapshot(report.observation_id, 1)["frontier_evidence"]["probes"]) == 2
