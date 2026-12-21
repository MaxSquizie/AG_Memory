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
            reply = next(self.server.replies)
            if reply == 422:
                self.send_error(422)
                return
            self.respond({"choices": [reply if isinstance(reply, dict) else {"message": {"content": reply}}]})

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
    first = driver.process("Антон студент.", Turn("b"))[-1].decision
    assert first.admissible and first.probes[0].responses == ("invalid", "1")
    second = driver.process("Мария врач.", Turn("c"))[-1].decision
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


@pytest.mark.parametrize("middle", ["Если он спит, ", "Он спит и "])
def test_scoped_probes_keep_absolute_offsets_and_local_context(local_server, middle):
    session = ModelSession(local_server.endpoint)
    prefix = "Я вижу реку. "
    fragment = middle + "на столе стоит арбуз"
    text = prefix + fragment + "."
    local_server.replies = iter(["?"])
    stop = Driver(session).process(text, Turn("stop"))[-1].decision
    assert not stop.admissible and len(stop.probes) == 1
    (probe,) = stop.probes
    payload = json.loads(local_server.calls[-1][1]["messages"][-1]["content"])
    assert payload["text"] == fragment and payload["site"]["slot"] == "morphology"
    assert payload["site"]["context_span"] == [len(prefix), len(text) - 1]
    assert text[slice(*payload["site"]["target_span"])] == text[slice(*probe.span)] == "стоит"
    local_server.replies = iter([str(probe.options.index("стоять (VERB)") + 1), "0"])
    rejected = Driver(session).process(text, Turn("reject"))[-1].decision
    assert not rejected.admissible and rejected.issues[0].subcode == "NO_ALTERNATIVE"
    assert [p.slot for p in rejected.probes] == ["morphology", "role"]


def test_bounded_choice_requires_complete_final_answer(local_server):
    session = ModelSession(local_server.endpoint)
    local_server.replies = iter(
        [
            {"message": {"content": "", "reasoning_content": "1"}},
            '{"choice":"2"}',
            {"finish_reason": "length", "message": {"content": "1"}},
            '{"choice":"1","choice":"2"}',
        ]
    )
    driver = Driver(session)
    accepted = driver.process("Антон студент.", Turn("one"))[-1].decision
    assert accepted.probes[0].responses == ("Нет итогового ответа модели", "2")
    schema = local_server.calls[-1][1]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["choice"]["enum"] == ["0", "?", "1", "2"]
    rejected = driver.process("Антон студент.", Turn("two"))[-1].decision
    assert not rejected.admissible and rejected.issues[0].subcode == "PROBE_NO_ANSWER"


def test_unsupported_schema_falls_back_once_per_session(local_server):
    session = ModelSession(local_server.endpoint)
    local_server.replies = iter([422, "1", "?"])
    assert [session.select_options("x", "?", ["a"]) for _ in range(2)] == ["1", "?"]
    assert ["response_format" in body for _, body, _ in local_server.calls[-3:]] == [True, False, False]


def test_agent_and_parser_use_separate_credentials_and_protocols(local_server):
    from ah.agent.dialogue_response import respond

    server = local_server
    server.replies = iter(["1", "Ответ из памяти.", "?"])
    parser = ModelSession(Endpoint(server.endpoint.url, key="parser-test"))
    agent = Endpoint(server.endpoint.url, key="agent-test")
    assert parser.select_options("ввод", "choose", ("a", "b")) == "1"
    answer, _ = respond(agent, {"current_input": "Вопрос?", "recent_dialogue": ["история"]})
    assert answer == "Ответ из памяти."
    assert parser.select_options("ввод", "choose", ("a", "b")) == "?"
    calls = [v for v in server.calls if not isinstance(v, str)]
    assert [v[2] for v in calls] == ["Bearer parser-test", "Bearer agent-test", "Bearer parser-test"]
    assert "response_format" not in calls[1][1]
    for _, body, _ in calls[::2]:
        assert "response_format" in body
        assert "история" not in str(body) and answer not in str(body)


def test_schema_retry_and_strict_offline_replay(local_server, tmp_path):
    from ah.core.journal import JournalChannel
    from ah.incremental.execution import InputRun
    from ah.incremental.probes import ask

    log = JournalChannel(tmp_path / "input")
    local_server.replies = iter([422, "1"])
    calls = []
    for replay in (False, True):
        run = InputRun(Driver(replay_only=replay), Turn("s"), "дождь", log)
        session = ModelSession(local_server.endpoint)
        with run.executing(), run.driver.costs.window(("s",)):
            _, answer = ask(session, "s", (0, 5), "дождь", "Which reading fits?", ("A", "B"),
                            slot="sense", grounds=("local",))
            assert answer == "1"
            assert run.driver.costs.used[("s",), "calls"] == 2
        records = run.calls.attempts(run.run_id, 1)
        assert [r["state"] for r in records] == ["FAILED", "RECEIVED"]
        assert [r["attempt"] for r in records] == [1, 2]
        if replay:
            assert local_server.calls == calls
        else:
            calls = list(local_server.calls)
