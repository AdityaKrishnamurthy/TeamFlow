"use client";

import * as React from "react";
import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";

import { KanbanCardView } from "@/components/board/kanban-card";
import type { Task } from "@/lib/api/types";

interface SortableKanbanCardProps {
  task: Task;
  canEdit: boolean;
  isSelected: boolean;
  referenceTimeMs?: number;
  onOpen: (taskId: string) => void;
}

export function SortableKanbanCard({
  task,
  canEdit,
  isSelected,
  referenceTimeMs,
  onOpen,
}: SortableKanbanCardProps) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({
    id: task.id,
    disabled: !canEdit,
    data: {
      type: "task",
      status: task.status,
      task,
    },
  });

  const style: React.CSSProperties = {
    transform: CSS.Transform.toString(transform),
    transition,
  };

  return (
    <div ref={setNodeRef} style={style}>
      <KanbanCardView
        task={task}
        canEdit={canEdit}
        isSelected={isSelected}
        isDragging={isDragging}
        referenceTimeMs={referenceTimeMs}
        onOpen={onOpen}
        dragHandleAttributes={attributes}
        dragHandleListeners={listeners as Record<string, unknown> | undefined}
      />
    </div>
  );
}
