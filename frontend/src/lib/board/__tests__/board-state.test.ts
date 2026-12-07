import { describe, expect, it } from "vitest";

import type { Task } from "@/lib/api/types";
import {
  applyRealtimeTaskEvent,
  compareDecimalPosition,
  computeOptimisticMove,
  groupTasksByColumn,
} from "@/lib/board/board-state";

function makeTask(overrides: Partial<Task> & { id: string }): Task {
  return {
    id: overrides.id,
    project_id: "proj-1",
    title: overrides.title ?? `Task ${overrides.id}`,
    description: null,
    status: overrides.status ?? "todo",
    priority: overrides.priority ?? "medium",
    assignee_id: null,
    assignee: null,
    comment_count: 0,
    due_date: null,
    position: overrides.position ?? "65536.0000000000",
    version: overrides.version ?? 1,
    created_by: "user-1",
    created_at: "2026-12-07T00:00:00Z",
    updated_at: "2026-12-07T00:00:00Z",
  };
}

describe("board-state", () => {
  it("compares arbitrary-precision fractional decimal positions accurately", () => {
    expect(
      compareDecimalPosition("100.0000000001", "100.0000000002"),
    ).toBeLessThan(0);
    expect(compareDecimalPosition("65536.5", "131072.0")).toBeLessThan(0);
    expect(compareDecimalPosition("200", "200.000")).toBe(0);
    expect(compareDecimalPosition("-1.5", "0.1")).toBeLessThan(0);
  });

  it("computes optimistic move neighbor IDs and preserves snapshot for rollback", () => {
    const t1 = makeTask({ id: "t1", status: "todo", position: "1000.0", version: 1 });
    const t2 = makeTask({ id: "t2", status: "in_progress", position: "1000.0", version: 2 });
    const t3 = makeTask({ id: "t3", status: "in_progress", position: "2000.0", version: 1 });

    const plan = computeOptimisticMove([t1, t2, t3], {
      taskId: "t1",
      targetStatus: "in_progress",
      targetIndex: 1,
    });

    expect(plan).not.toBeNull();
    expect(plan?.targetStatus).toBe("in_progress");
    expect(plan?.prevTaskId).toBe("t2");
    expect(plan?.nextTaskId).toBe("t3");
    expect(plan?.snapshot.find((t) => t.id === "t1")?.status).toBe("todo");

    const grouped = groupTasksByColumn(plan!.nextTasks);
    expect(grouped.todo).toHaveLength(0);
    expect(grouped.in_progress.map((t) => t.id)).toEqual(["t2", "t1", "t3"]);
  });

  it("ignores stale or equal version WebSocket events and applies newer ones", () => {
    const existing = makeTask({ id: "t1", status: "todo", title: "Local v3", version: 3 });

    // Stale v2 echo ignored
    const afterStale = applyRealtimeTaskEvent([existing], {
      type: "task.updated",
      version: 2,
      data: { ...existing, title: "Stale v2", version: 2 },
    });
    expect(afterStale[0].title).toBe("Local v3");

    // Equal v3 own-echo ignored
    const afterEqual = applyRealtimeTaskEvent([existing], {
      type: "task.moved",
      version: 3,
      data: { ...existing, status: "done", version: 3 },
    });
    expect(afterEqual[0].status).toBe("todo");

    // Newer v4 applied
    const afterNewer = applyRealtimeTaskEvent([existing], {
      type: "task.moved",
      version: 4,
      data: { ...existing, status: "in_review", version: 4 },
    });
    expect(afterNewer[0].status).toBe("in_review");
    expect(afterNewer[0].version).toBe(4);

    // Delete with stale version ignored, delete with current/newer applied
    expect(
      applyRealtimeTaskEvent(afterNewer, {
        type: "task.deleted",
        version: 2,
        data: { id: "t1" },
      }),
    ).toHaveLength(1);
    expect(
      applyRealtimeTaskEvent(afterNewer, {
        type: "task.deleted",
        version: 4,
        data: { id: "t1" },
      }),
    ).toHaveLength(0);
  });
});
