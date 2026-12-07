"use client";

import * as React from "react";
import { useDroppable } from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";

import { KanbanColumn } from "@/components/board/kanban-column";
import type { Task, TaskStatus } from "@/lib/api/types";

interface DroppableKanbanColumnProps {
  status: TaskStatus;
  tasks: Task[];
  canEdit: boolean;
  onAddTask: (status: TaskStatus) => void;
  children: React.ReactNode;
}

export function DroppableKanbanColumn({
  status,
  tasks,
  canEdit,
  onAddTask,
  children,
}: DroppableKanbanColumnProps) {
  const { setNodeRef, isOver } = useDroppable({
    id: `col:${status}`,
    data: {
      type: "column",
      status,
    },
  });

  return (
    <KanbanColumn
      status={status}
      tasks={tasks}
      canEdit={canEdit}
      onAddTask={onAddTask}
      dropContainerRef={setNodeRef}
      isOver={isOver}
    >
      <SortableContext items={tasks.map((t) => t.id)} strategy={verticalListSortingStrategy}>
        {children}
      </SortableContext>
    </KanbanColumn>
  );
}
