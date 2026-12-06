from rv_contracts.graph import ReplanOp, TaskGraph, TaskNode, TaskStatus
from rv_runtime import AgentRuntime


def test_taskgraph_replan_add():
    g = TaskGraph(graph_id="g1", agent="search", nodes=[])
    g.apply_replan(
        "need_browse",
        [ReplanOp(op="add", task_id="b1", kind="browse", payload={"url": "https://example.com"})],
    )
    assert g.revision == 1
    assert g.get("b1") is not None
    assert len(g.replan_log) == 1


def test_runtime_runs_and_replans():
    g = TaskGraph(
        graph_id="g2",
        agent="planner",
        nodes=[TaskNode(task_id="t1", kind="search", payload={"capability": "weather"})],
    )

    def dispatch(node):
        return {"status": "failed"}

    def replan(graph, node, result):
        if node.task_id == "t1" and not graph.get("ask"):
            return [("weather_failed", [ReplanOp(op="add", task_id="ask", kind="ask_human")])]
        return None

    def dispatch2(node):
        if node.kind == "ask_human":
            return {"status": "ok"}
        return dispatch(node)

    AgentRuntime(g, dispatch=dispatch2, replan=replan).run()
    assert g.get("ask") is not None
    assert g.get("ask").status == TaskStatus.OK
