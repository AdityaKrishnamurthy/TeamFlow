"use client";

import * as React from "react";
import { PlusIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Task, TaskStatus } from "@/lib/api/types";
import { COLUMN_META } from "@/lib/board/board-state";
import { cn } from "cn";

interface KanbanColumnProps {
  status: TaskStatus;
  tasks: Task[];
  canEdit: boolean;
  onAddTask: (status: TaskStatus) => void;
  children: React.ReactNode;
  dropContainerRef?: (node: HTMLElement | null) => void;
  isOver?: boolean;
}

export function KanbanColumn({
  status,
  tasks,
  canEdit,
  onAddTask,
  children,
  dropContainerRef,
  isOver = false,
}: KanbanColumnProps) {
  const meta = COLUMN_META[status];

  return (
    <section
      ref={dropContainerRef}
      data-testid={`kanban-column-${status}`}
      aria-label={`${meta.label} column (${tasks.length} tasks)`}
      className={cn(
        "flex min-h-[22rem] flex-col gap-3 rounded-xl border border-border/70 bg-lane p-2.5 transition-[background-color,border-color] duration-150",
        isOver && "border-signal/60 bg-signal/[0.06]",
      )}
    >
      <header className="flex items-center justify-between gap-2 px-0.5">
        <div className="flex items-center gap-2">
          <span className={cn("size-2.5 rounded-full", meta.dotClass)} aria-hidden="true" />
          <h2 className="text-[13px] font-semibold tracking-tight">{meta.label}</h2>
          <Badge variant="secondary" className={cn("h-5 px-1.5 text-xs tabular-nums", meta.badgeClass)}>
            {tasks.length}
          </Badge>
        </div>

        {canEdit && (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Add task to ${meta.label}`}
            onClick={() => onAddTask(status)}
          >
            <PlusIcon className="size-4" aria-hidden="true" />
          </Button>
        )}
      </header>

      <div className="flex flex-1 flex-col gap-2">
        {tasks.length === 0 ? (
          <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-border/80 px-3 py-8 text-center text-xs text-muted-foreground">
            No tasks in {meta.label}
          </div>
        ) : (
          children
        )}
      </div>
    </section>
  );
}
