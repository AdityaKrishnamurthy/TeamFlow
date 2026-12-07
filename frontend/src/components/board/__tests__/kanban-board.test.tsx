import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { KanbanCardView } from "@/components/board/kanban-card";
import { KanbanColumn } from "@/components/board/kanban-column";
import type { Task } from "@/lib/api/types";

const sampleTask: Task = {
  id: "task-1",
  project_id: "proj-1",
  title: "Ship WebSocket presence",
  description: null,
  status: "todo",
  priority: "high",
  assignee_id: "user-2",
  assignee: { id: "user-2", name: "Ada Lovelace", email: "ada@example.com" },
  comment_count: 3,
  due_date: null,
  position: "65536.0",
  version: 2,
  created_by: "user-1",
  created_at: "2026-12-07T00:00:00Z",
  updated_at: "2026-12-07T00:00:00Z",
};

describe("KanbanColumn and KanbanCardView", () => {
  it("renders task metadata, comment count, and fires onOpen on click", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();

    render(
      <KanbanColumn status="todo" tasks={[sampleTask]} canEdit onAddTask={vi.fn()}>
        <KanbanCardView task={sampleTask} canEdit onOpen={onOpen} />
      </KanbanColumn>,
    );

    expect(screen.getByText("To Do")).toBeInTheDocument();
    expect(screen.getByText("Ship WebSocket presence")).toBeInTheDocument();
    expect(screen.getByText("High")).toBeInTheDocument();
    expect(screen.getByLabelText("3 comments")).toBeInTheDocument();
    expect(screen.getByLabelText("Add task to To Do")).toBeInTheDocument();

    await user.click(screen.getByText("Ship WebSocket presence"));
    expect(onOpen).toHaveBeenCalledWith("task-1");
  });

  it("hides column add button for viewer read-only mode", () => {
    render(
      <KanbanColumn status="done" tasks={[]} canEdit={false} onAddTask={vi.fn()}>
        {null}
      </KanbanColumn>,
    );

    expect(screen.queryByLabelText("Add task to Done")).not.toBeInTheDocument();
    expect(screen.getByText("No tasks in Done")).toBeInTheDocument();
  });
});
