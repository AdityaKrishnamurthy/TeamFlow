import type { InfiniteData } from "@tanstack/react-query";
import type { PresenceUser, Task, TaskPage, TaskPriority, TaskStatus } from "@/lib/api/types";

export const COLUMN_ORDER: readonly TaskStatus[] = [
  "todo",
  "in_progress",
  "in_review",
  "done",
];

export const COLUMN_META: Record<
  TaskStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  todo: {
    label: "To Do",
    badgeClass: "bg-muted text-foreground",
    dotClass: "bg-slate-500",
  },
  in_progress: {
    label: "In Progress",
    badgeClass: "bg-blue-500/15 text-blue-700 dark:text-blue-300",
    dotClass: "bg-blue-500",
  },
  in_review: {
    label: "In Review",
    badgeClass: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    dotClass: "bg-amber-500",
  },
  done: {
    label: "Done",
    badgeClass: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
    dotClass: "bg-emerald-500",
  },
};

export const PRIORITY_META: Record<TaskPriority, { label: string; className: string }> = {
  low: {
    label: "Low",
    className: "bg-muted text-foreground border-border",
  },
  medium: {
    label: "Medium",
    className: "bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/25",
  },
  high: {
    label: "High",
    className: "bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/25",
  },
  urgent: {
    label: "Urgent",
    className: "bg-destructive/15 text-destructive border-destructive/30",
  },
};

/** Label maps so a closed Select shows "In Progress", not "in_progress". */
export const STATUS_SELECT_ITEMS = [
  { value: "todo", label: "To Do" },
  { value: "in_progress", label: "In Progress" },
  { value: "in_review", label: "In Review" },
  { value: "done", label: "Done" },
];

export const PRIORITY_SELECT_ITEMS = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "urgent", label: "Urgent" },
];

export function compareDecimalPosition(a: string, b: string): number {
  const cleanA = a.trim();
  const cleanB = b.trim();
  const negA = cleanA.startsWith("-");
  const negB = cleanB.startsWith("-");
  if (negA !== negB) {
    return negA ? -1 : 1;
  }

  const absA = negA ? cleanA.slice(1) : cleanA;
  const absB = negB ? cleanB.slice(1) : cleanB;
  const [intA = "0", fracA = ""] = absA.split(".");
  const [intB = "0", fracB = ""] = absB.split(".");

  const normIntA = intA.replace(/^0+/, "") || "0";
  const normIntB = intB.replace(/^0+/, "") || "0";

  let cmp = 0;
  if (normIntA.length !== normIntB.length) {
    cmp = normIntA.length < normIntB.length ? -1 : 1;
  } else if (normIntA !== normIntB) {
    cmp = normIntA < normIntB ? -1 : 1;
  } else {
    const maxFrac = Math.max(fracA.length, fracB.length);
    const paddedA = fracA.padEnd(maxFrac, "0");
    const paddedB = fracB.padEnd(maxFrac, "0");
    if (paddedA !== paddedB) {
      cmp = paddedA < paddedB ? -1 : 1;
    }
  }

  return negA ? -cmp : cmp;
}

export function sortTasksForColumn(tasks: Task[]): Task[] {
  return [...tasks].sort((left, right) => {
    const posCmp = compareDecimalPosition(left.position, right.position);
    if (posCmp !== 0) return posCmp;
    return left.id.localeCompare(right.id);
  });
}

export function groupTasksByColumn(tasks: Task[]): Record<TaskStatus, Task[]> {
  const grouped: Record<TaskStatus, Task[]> = {
    todo: [],
    in_progress: [],
    in_review: [],
    done: [],
  };
  for (const task of tasks) {
    grouped[task.status].push(task);
  }
  for (const status of COLUMN_ORDER) {
    grouped[status] = sortTasksForColumn(grouped[status]);
  }
  return grouped;
}

function approximatePosition(prevPos?: string, nextPos?: string): string {
  const prevNum = prevPos ? Number.parseFloat(prevPos) : NaN;
  const nextNum = nextPos ? Number.parseFloat(nextPos) : NaN;
  if (Number.isFinite(prevNum) && Number.isFinite(nextNum)) {
    return ((prevNum + nextNum) / 2).toFixed(6);
  }
  if (Number.isFinite(prevNum)) {
    return (prevNum + 1000).toFixed(6);
  }
  if (Number.isFinite(nextNum)) {
    return (nextNum / 2).toFixed(6);
  }
  return "1000.000000";
}

export interface OptimisticMovePlan {
  nextTasks: Task[];
  snapshot: Task[];
  movedTask: Task;
  targetStatus: TaskStatus;
  prevTaskId: string | null;
  nextTaskId: string | null;
}

export function computeOptimisticMove(
  tasks: Task[],
  params: {
    taskId: string;
    targetStatus: TaskStatus;
    targetIndex: number;
  },
): OptimisticMovePlan | null {
  const moving = tasks.find((t) => t.id === params.taskId);
  if (!moving) return null;

  const grouped = groupTasksByColumn(tasks);
  const destinationList = grouped[params.targetStatus].filter((t) => t.id !== params.taskId);
  const clampedIndex = Math.max(0, Math.min(params.targetIndex, destinationList.length));

  const prevTask = clampedIndex > 0 ? destinationList[clampedIndex - 1] : undefined;
  const nextTask =
    clampedIndex < destinationList.length ? destinationList[clampedIndex] : undefined;

  if (
    moving.status === params.targetStatus &&
    prevTask?.id === undefined &&
    nextTask?.id === undefined
  ) {
    // Single item dropped cleanly back in place
    return null;
  }

  const originalCol = grouped[moving.status];
  const originalIdx = originalCol.findIndex((t) => t.id === moving.id);
  if (moving.status === params.targetStatus && originalIdx === clampedIndex) {
    return null;
  }

  const optimisticPos = approximatePosition(prevTask?.position, nextTask?.position);
  const optimisticTask: Task = {
    ...moving,
    status: params.targetStatus,
    position: optimisticPos,
  };

  const nextTasks = tasks.map((t) => (t.id === moving.id ? optimisticTask : t));
  return {
    nextTasks,
    snapshot: tasks,
    movedTask: moving,
    targetStatus: params.targetStatus,
    prevTaskId: prevTask?.id ?? null,
    nextTaskId: nextTask?.id ?? null,
  };
}

export interface BoardRealtimeEvent {
  type: string;
  version?: number | null;
  actor_id?: string | null;
  data?: unknown;
}

export function upsertTaskRecord(tasks: Task[], incoming: Task): Task[] {
  const idx = tasks.findIndex((t) => t.id === incoming.id);
  if (idx === -1) {
    return [...tasks, incoming];
  }
  const current = tasks[idx];
  if (incoming.version < current.version) {
    return tasks;
  }
  const next = [...tasks];
  next[idx] = incoming;
  return next;
}

export function applyRealtimeTaskEvent(
  tasks: Task[],
  event: BoardRealtimeEvent,
): Task[] {
  if (
    event.type === "task.created" ||
    event.type === "task.updated" ||
    event.type === "task.moved"
  ) {
    const incoming = event.data as Task | undefined;
    if (!incoming || typeof incoming.id !== "string") {
      return tasks;
    }
    const existing = tasks.find((t) => t.id === incoming.id);
    const eventVersion = typeof event.version === "number" ? event.version : incoming.version;
    if (existing && eventVersion <= existing.version) {
      return tasks;
    }
    return upsertTaskRecord(tasks, incoming);
  }

  if (event.type === "task.deleted") {
    const payload = event.data as { id?: string } | undefined;
    const deletedId = payload?.id;
    if (!deletedId) return tasks;
    const existing = tasks.find((t) => t.id === deletedId);
    if (!existing) return tasks;
    if (typeof event.version === "number" && event.version < existing.version) {
      return tasks;
    }
    return tasks.filter((t) => t.id !== deletedId);
  }

  return tasks;
}

export function applyRealtimePresenceEvent(
  current: PresenceUser[],
  event: BoardRealtimeEvent,
): PresenceUser[] | null {
  if (event.type !== "presence" || !event.data || typeof event.data !== "object") {
    return null;
  }
  const data = event.data as {
    action?: string;
    user_id?: string;
    name?: string;
    users?: PresenceUser[];
  };
  if (Array.isArray(data.users)) {
    return data.users;
  }
  if (!data.user_id) return current;
  if (data.action === "joined") {
    if (current.some((u) => u.user_id === data.user_id)) return current;
    return [...current, { user_id: data.user_id, name: data.name ?? "Teammate" }];
  }
  if (data.action === "left") {
    return current.filter((u) => u.user_id !== data.user_id);
  }
  return current;
}

export function flattenUniqueTasks(pages: TaskPage[] | undefined): Task[] {
  if (!pages || pages.length === 0) return [];
  const seen = new Set<string>();
  const merged: Task[] = [];
  for (const page of pages) {
    for (const item of page.items) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        merged.push(item);
      }
    }
  }
  return merged;
}

export function mapTaskPagesCache(
  old: InfiniteData<TaskPage> | undefined,
  transform: (flatTasks: Task[]) => Task[],
): InfiniteData<TaskPage> | undefined {
  if (!old || old.pages.length === 0) return old;
  const updatedFlat = transform(flattenUniqueTasks(old.pages));
  const pages = old.pages.map((page, index) =>
    index === 0 ? { ...page, items: updatedFlat } : { ...page, items: [] },
  );
  return { ...old, pages };
}

