"use client";

import * as React from "react";
import { CalendarIcon, MessageSquareIcon } from "lucide-react";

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
  referenceTimeMs?: number;
  onOpen?: (taskId: string) => void;
  dragHandleProps?: React.HTMLAttributes<HTMLElement>;
}

export function KanbanCardView({
  task,
  isSelected = false,
  isDragging = false,
  referenceTimeMs,
  onOpen,
  dragHandleProps,
}: KanbanCardViewProps) {
  const priorityStyle = PRIORITY_META[task.priority];
  const dueDateObj = task.due_date ? new Date(task.due_date) : null;
  const isOverdue =
    dueDateObj !== null &&
    referenceTimeMs !== undefined &&
    task.status !== "done" &&
    dueDateObj.getTime() < referenceTimeMs;

  return (
    <div
      data-testid={`task-card-${task.id}`}
      data-task-id={task.id}
      {...dragHandleProps}
      className={cn(
        "group relative flex flex-col gap-2.5 rounded-lg border border-border bg-card p-3 text-left text-card-foreground shadow-xs transition-shadow select-none hover:border-ring/50 hover:shadow-sm focus-visible:outline-2 focus-visible:outline-ring",
        isSelected && "ring-2 ring-primary",
        isDragging && "rotate-1 opacity-90 shadow-lg ring-2 ring-primary/60",
      )}
      onClick={() => {
        onOpen?.(task.id);
      }}
      onKeyDown={(e) => {
        dragHandleProps?.onKeyDown?.(e);
        if (!e.defaultPrevented && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onOpen?.(task.id);
        }
      }}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="line-clamp-2 text-sm leading-snug font-medium">
          {task.title}
        </span>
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
                  : "bg-muted text-muted-foreground",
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
