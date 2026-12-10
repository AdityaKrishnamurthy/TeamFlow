"use client";

import * as React from "react";
import { CalendarIcon, GripVerticalIcon, MessageSquareIcon } from "lucide-react";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import type { Task } from "@/lib/api/types";
import { PRIORITY_META } from "@/lib/board/board-state";
import { getInitials } from "@/lib/navigation";
import { cn } from "cn";

interface KanbanCardViewProps {
  task: Task;
  isSelected?: boolean;
  isDragging?: boolean;
  canEdit?: boolean;
  referenceTimeMs?: number;
  onOpen?: (taskId: string) => void;
  dragHandleAttributes?: React.HTMLAttributes<HTMLElement>;
  dragHandleListeners?: Record<string, unknown>;
}

export function KanbanCardView({
  task,
  isSelected = false,
  isDragging = false,
  canEdit = false,
  referenceTimeMs,
  onOpen,
  dragHandleAttributes,
  dragHandleListeners,
}: KanbanCardViewProps) {
  const priorityStyle = PRIORITY_META[task.priority];
  const dueDateObj = task.due_date ? new Date(task.due_date) : null;
  const isOverdue =
    dueDateObj !== null &&
    referenceTimeMs !== undefined &&
    task.status !== "done" &&
    dueDateObj.getTime() < referenceTimeMs;

  const pointerListeners = canEdit && dragHandleListeners
    ? {
        onPointerDown: dragHandleListeners.onPointerDown as React.PointerEventHandler<HTMLElement> | undefined,
        onMouseDown: dragHandleListeners.onMouseDown as React.MouseEventHandler<HTMLElement> | undefined,
        onTouchStart: dragHandleListeners.onTouchStart as React.TouchEventHandler<HTMLElement> | undefined,
      }
    : undefined;

  return (
    <div
      data-testid={`task-card-${task.id}`}
      data-task-id={task.id}
      {...pointerListeners}
      className={cn(
        "group relative flex flex-col gap-2.5 rounded-lg border border-border/80 bg-card p-3 text-left text-card-foreground shadow-[0_1px_2px_oklch(0.2_0.02_262/0.06)] transition-[box-shadow,border-color] duration-150 select-none hover:border-foreground/15 hover:shadow-[0_4px_12px_-2px_oklch(0.2_0.02_262/0.1)]",
        canEdit && "cursor-grab active:cursor-grabbing",
        isSelected && "ring-2 ring-signal",
        isDragging && "opacity-40 ring-2 ring-signal/50",
      )}
      onClick={() => {
        onOpen?.(task.id);
      }}
    >
      <div className="flex items-start justify-between gap-2">
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onOpen?.(task.id);
          }}
          className="line-clamp-2 flex-1 rounded text-left text-sm leading-snug font-medium focus-visible:outline-2 focus-visible:outline-ring"
        >
          {task.title}
        </button>

        {canEdit && dragHandleAttributes && (
          <button
            type="button"
            aria-label={`Reorder or move ${task.title}`}
            title="Drag or press Space to move card"
            onClick={(e) => e.stopPropagation()}
            {...dragHandleAttributes}
            {...dragHandleListeners}
            className="mt-0.5 shrink-0 rounded p-0.5 text-muted-foreground/70 hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
          >
            <GripVerticalIcon className="size-3.5" aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="outline" className={cn("h-5 px-1.5 text-[11px]", priorityStyle.className)}>
            {priorityStyle.label}
          </Badge>

          {dueDateObj && (
            <span
              className={cn(
                "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px]",
                isOverdue
                  ? "bg-destructive/15 font-medium text-destructive"
                  : "bg-muted text-foreground",
              )}
            >
              <CalendarIcon className="size-3" aria-hidden="true" />
              <span>{dueDateObj.toLocaleDateString(undefined, { month: "short", day: "numeric" })}</span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 text-muted-foreground">
          {task.comment_count > 0 && (
            <span
              className="inline-flex items-center gap-1 text-[11px]"
              aria-label={`${task.comment_count} comments`}
            >
              <MessageSquareIcon className="size-3" aria-hidden="true" />
              <span>{task.comment_count}</span>
            </span>
          )}

          {task.assignee && (
            <Avatar size="sm" title={`Assigned to ${task.assignee.name}`}>
              <AvatarFallback>{getInitials(task.assignee.name)}</AvatarFallback>
            </Avatar>
          )}
        </div>
      </div>
    </div>
  );
}
