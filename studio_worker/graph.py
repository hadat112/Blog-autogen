"""Checkpointable drafting graph, including a pure human interrupt."""
from typing import TypedDict
from langgraph.graph import StateGraph, END
from langgraph.types import interrupt


class StoryState(TypedDict, total=False):
    run_id: str
    draft: dict
    outline: dict
    techniques: list
    matches: list
    hook_qa: dict
    qa: dict
    repairs: int
    decision: dict


def create_graph(retrieve, write, compare, hook_qa, story_qa, repair, needs_repair):
    graph = StateGraph(StoryState)
    for name, action in [
        ("retrieve", retrieve), ("write", write), ("compare", compare),
        ("hook_qa", hook_qa), ("story_qa", story_qa), ("repair", repair),
    ]:
        graph.add_node(name, action)
    def review(state):
        return {"decision": interrupt({"run_id": state["run_id"], "step": "review"})}
    graph.add_node("review", review)
    graph.set_entry_point("retrieve")
    for source, target in [("retrieve", "write"), ("write", "compare"),
                           ("compare", "hook_qa"), ("hook_qa", "story_qa"),
                           ("repair", "compare"), ("review", END)]:
        graph.add_edge(source, target)
    graph.add_conditional_edges("story_qa", lambda state: "repair" if needs_repair(state) else "review")
    return graph
