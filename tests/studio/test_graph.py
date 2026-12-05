from contextlib import contextmanager
from types import SimpleNamespace
from studio_worker.graph import create_graph


def test_graph_pauses_for_review_and_resumes_without_writing_again():
    calls = []
    def node(state):
        calls.append("draft")
        return {"draft": "done"}
    graph = create_graph(node, node, node, node, node, node, needs_repair=lambda state: False)
    from langgraph.checkpoint.memory import InMemorySaver
    graph = graph.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "one"}}
    from langgraph.types import Command
    result = graph.invoke({"run_id": "one"}, config)
    assert result["__interrupt__"]
    before = len(calls)
    graph.invoke(Command(resume={"decision": "approve"}), config)
    assert len(calls) == before
