from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PAUSED = "paused"


class TaskNode(BaseModel):
    task_id: str
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    priority: int = 50
    idempotency_key: str | None = None
    budget: dict[str, int] = Field(default_factory=lambda: {"max_retries": 2, "timeout_sec": 60})
    result: Any | None = None


class ReplanOp(BaseModel):
    op: str
    task_id: str | None = None
    kind: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    priority: int | None = None
    idempotency_key: str | None = None


class ReplanEntry(BaseModel):
    at: str
    reason: str
    ops: list[ReplanOp]


class TaskGraph(BaseModel):
    graph_id: str
    agent: str
    goal_ref: str | None = None
    nodes: list[TaskNode] = Field(default_factory=list)
    revision: int = 0
    replan_log: list[ReplanEntry] = Field(default_factory=list)
    max_replan_count: int = 8
    max_nodes: int = 40

    def get(self, task_id: str) -> TaskNode | None:
        for n in self.nodes:
            if n.task_id == task_id:
                return n
        return None

    def ready_nodes(self) -> list[TaskNode]:
        done = {n.task_id for n in self.nodes if n.status in (TaskStatus.OK, TaskStatus.CANCELLED)}
        ready: list[TaskNode] = []
        for n in self.nodes:
            if n.status != TaskStatus.PENDING:
                continue
            if all(d in done for d in n.depends_on):
                ready.append(n)
        return sorted(ready, key=lambda x: -x.priority)

    def apply_replan(self, reason: str, ops: list[ReplanOp]) -> None:
        if len(self.replan_log) >= self.max_replan_count:
            raise RuntimeError(f"max_replan_count={self.max_replan_count} reached")
        for op in ops:
            self._apply_op(op)
        self.revision += 1
        self.replan_log.append(
            ReplanEntry(
                at=datetime.now(timezone.utc).isoformat(),
                reason=reason,
                ops=ops,
            )
        )

    def _apply_op(self, op: ReplanOp) -> None:
        if op.op == "add":
            if len(self.nodes) >= self.max_nodes:
                raise RuntimeError("max_nodes reached")
            if op.idempotency_key:
                for n in self.nodes:
                    if n.idempotency_key == op.idempotency_key:
                        return
            assert op.task_id and op.kind
            self.nodes.append(
                TaskNode(
                    task_id=op.task_id,
                    kind=op.kind,
                    payload=op.payload,
                    depends_on=op.depends_on,
                    priority=op.priority if op.priority is not None else 50,
                    idempotency_key=op.idempotency_key,
                )
            )
        elif op.op == "cancel":
            node = self.get(op.task_id or "")
            if node and node.status in (TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.PAUSED):
                node.status = TaskStatus.CANCELLED
        elif op.op == "patch_payload":
            node = self.get(op.task_id or "")
            if node:
                node.payload.update(op.payload)
        elif op.op == "reprioritize":
            node = self.get(op.task_id or "")
            if node and op.priority is not None:
                node.priority = op.priority
        elif op.op == "add_dependency":
            node = self.get(op.task_id or "")
            if node:
                for d in op.depends_on:
                    if d not in node.depends_on:
                        node.depends_on.append(d)
        else:
            raise ValueError(f"unsupported replan op: {op.op}")

    def is_idle(self) -> bool:
        return all(
            n.status in (TaskStatus.OK, TaskStatus.FAILED, TaskStatus.CANCELLED)
            for n in self.nodes
        ) and not any(n.status == TaskStatus.PAUSED for n in self.nodes)
