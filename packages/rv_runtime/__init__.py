from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from rv_contracts.graph import ReplanOp, TaskGraph, TaskNode, TaskStatus


Dispatcher = Callable[[TaskNode], Any]
Replanner = Callable[[TaskGraph, TaskNode, Any], list[tuple[str, list[ReplanOp]]] | None]
UpdateHook = Callable[[TaskGraph, TaskNode | None], None]


class AgentRuntime:
    """Per-layer TaskGraph executor with replan support and optional parallelism."""

    def __init__(
        self,
        graph: TaskGraph,
        *,
        dispatch: Dispatcher,
        replan: Replanner | None = None,
        max_parallel: int = 1,
        on_update: UpdateHook | None = None,
    ) -> None:
        self.graph = graph
        self.dispatch = dispatch
        self.replan = replan
        self.max_parallel = max(1, int(max_parallel))
        self.on_update = on_update

    def _notify(self, node: TaskNode | None = None) -> None:
        if self.on_update:
            try:
                self.on_update(self.graph, node)
            except Exception:  # noqa: BLE001 — UI hooks must not break planning
                pass

    def _run_one(self, node: TaskNode) -> TaskNode:
        node.status = TaskStatus.RUNNING
        self._notify(node)
        try:
            result = self.dispatch(node)
            node.result = result
            if isinstance(result, dict) and result.get("status") == "paused":
                node.status = TaskStatus.PAUSED
            elif isinstance(result, dict) and result.get("status") == "failed":
                node.status = TaskStatus.FAILED
            else:
                node.status = TaskStatus.OK
        except Exception as exc:  # noqa: BLE001 — layer decides via replan
            node.result = {"status": "failed", "error": str(exc)}
            node.status = TaskStatus.FAILED
        self._notify(node)
        return node

    def run(self) -> TaskGraph:
        self._notify(None)
        safety = 0
        while safety < 10_000:
            safety += 1
            ready = self.graph.ready_nodes()
            if not ready:
                if self.graph.is_idle() or all(
                    n.status != TaskStatus.PENDING for n in self.graph.nodes
                ):
                    break
                break

            batch = ready[: self.max_parallel]
            if len(batch) == 1 or self.max_parallel == 1:
                finished = [self._run_one(batch[0])]
            else:
                finished = []
                with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                    futs = {pool.submit(self._run_one, n): n for n in batch}
                    for fut in as_completed(futs):
                        finished.append(fut.result())

            # Apply replan serially in stable task_id order after the batch completes
            finished.sort(key=lambda n: n.task_id)
            for node in finished:
                if self.replan:
                    plans = self.replan(self.graph, node, node.result)
                    if plans:
                        for reason, ops in plans:
                            if ops:
                                self.graph.apply_replan(reason, ops)
                                self._notify(node)
        self._notify(None)
        return self.graph
