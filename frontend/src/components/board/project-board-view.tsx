"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  useSensor,
  useSensors,
  type Announcements,
  type DragEndEvent,
  type DragOverEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import { sortableKeyboardCoordinates } from "@dnd-kit/sortable";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircleIcon, PlusIcon, SettingsIcon } from "lucide-react";

import { RequireAuth } from "@/components/auth/require-auth";
import { CreateTaskDialog } from "@/components/board/create-task-dialog";
import { DroppableKanbanColumn } from "@/components/board/droppable-kanban-column";
import { KanbanCardView } from "@/components/board/kanban-card";
import { PresenceAvatars } from "@/components/board/presence-avatars";
import { SortableKanbanCard } from "@/components/board/sortable-kanban-card";
import { TaskDetailDrawer } from "@/components/board/task-detail-drawer";
import { AppShell } from "@/components/layout/app-shell";
import { ProjectRoleBadge } from "@/components/projects/project-role-badge";
import { useAuth } from "@/components/providers/auth-context";
import { useProjectRealtime } from "@/hooks/use-project-realtime";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { Task, TaskPage, TaskStatus } from "@/lib/api/types";
import {
  COLUMN_META,
  COLUMN_ORDER,
  computeOptimisticMove,
  groupTasksByColumn,
  upsertTaskRecord,
} from "@/lib/board/board-state";

function resolveDropTarget(
  over: DragOverEvent["over"] | DragEndEvent["over"],
  columns: Record<TaskStatus, Task[]>,
): { targetStatus: TaskStatus; targetIndex: number } | null {
  if (!over) return null;
  const overId = String(over.id);
  if (overId.startsWith("col:")) {
    const colStatus = overId.slice(4) as TaskStatus;
    if (COLUMN_ORDER.includes(colStatus)) {
      return { targetStatus: colStatus, targetIndex: columns[colStatus].length };
    }
    return null;
  }

  for (const status of COLUMN_ORDER) {
    const idx = columns[status].findIndex((t) => t.id === overId);
    if (idx !== -1) {
      return { targetStatus: status, targetIndex: idx };
    }
  }
  return null;
}

function ProjectBoardInner({ projectId }: { projectId: string }) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const selectedTaskId = searchParams.get("task");
  const [createOpen, setCreateOpen] = React.useState(false);
  const [createStatus, setCreateStatus] = React.useState<TaskStatus>("todo");
  const [activeTaskId, setActiveTaskId] = React.useState<string | null>(null);
  const [moveNotice, setMoveNotice] = React.useState<string | null>(null);
  const [referenceTimeMs] = React.useState<number>(() => Date.now());

  const setSelectedTaskId = React.useCallback(
    (nextTaskId: string | null) => {
      const nextParams = new URLSearchParams(searchParams.toString());
      if (nextTaskId) {
        nextParams.set("task", nextTaskId);
      } else {
        nextParams.delete("task");
      }
      const qs = nextParams.toString();
      router.replace(`${pathname}${qs ? `?${qs}` : ""}`, { scroll: false });
    },
    [pathname, router, searchParams],
  );

  const tasksQueryKey = React.useMemo(
    () => ["project", projectId, "tasks", { q: "", assignee_id: "", priority: "" }] as const,
    [projectId],
  );

  const projectQuery = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.projects.get(projectId),
    enabled: !!user && !!projectId,
  });

  const membersQuery = useQuery({
    queryKey: ["project", projectId, "members"],
    queryFn: () => api.projects.listMembers(projectId),
    enabled: !!user && !!projectId && projectQuery.isSuccess,
  });

  const tasksQuery = useQuery({
    queryKey: tasksQueryKey,
    queryFn: () => api.tasks.list(projectId, { sort: "position", limit: 200 }),
    enabled: !!user && !!projectId && projectQuery.isSuccess,
  });

  const realtime = useProjectRealtime({
    projectId,
    enabled: !!user && !!projectId && projectQuery.isSuccess,
  });

  const sensors = useSensors(
    useSensor(PointerSensor, {
      activationConstraint: { distance: 6 },
    }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );

  const moveMutation = useMutation({
    mutationFn: async (plan: NonNullable<ReturnType<typeof computeOptimisticMove>>) => {
      const response = await api.tasks.move(projectId, plan.movedTask.id, plan.movedTask.version, {
        status: plan.targetStatus,
        prev_task_id: plan.prevTaskId,
        next_task_id: plan.nextTaskId,
      });
      return response.data;
    },
    onSuccess: (updatedTask) => {
      setMoveNotice(null);
      queryClient.setQueryData<TaskPage>(tasksQueryKey, (old) =>
        old ? { ...old, items: upsertTaskRecord(old.items, updatedTask) } : old,
      );
    },
    onError: (err, plan) => {
      if (err instanceof ApiError && err.status === 409) {
        const currentTask = err.current as Task | undefined;
        if (currentTask && typeof currentTask.id === "string") {
          queryClient.setQueryData<TaskPage>(tasksQueryKey, (old) =>
            old ? { ...old, items: upsertTaskRecord(old.items, currentTask) } : old,
          );
        } else {
          queryClient.setQueryData<TaskPage>(tasksQueryKey, (old) =>
            old ? { ...old, items: plan.snapshot } : old,
          );
        }
        void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
        setMoveNotice(
          "Move conflicted with another teammate's update. Board refreshed to the latest version.",
        );
        return;
      }

      queryClient.setQueryData<TaskPage>(tasksQueryKey, (old) =>
        old ? { ...old, items: plan.snapshot } : old,
      );
      setMoveNotice(
        err instanceof ApiError
          ? `Could not move task: ${err.detail}`
          : "Network error moving task. Card restored to its previous position.",
      );
    },
  });

  const tasks = React.useMemo(() => tasksQuery.data?.items ?? [], [tasksQuery.data?.items]);
  const columns = React.useMemo(() => groupTasksByColumn(tasks), [tasks]);
  const activeTask = React.useMemo(
    () => tasks.find((t) => t.id === activeTaskId) ?? null,
    [tasks, activeTaskId],
  );

  const announcements: Announcements = React.useMemo(
    () => ({
      onDragStart({ active }) {
        const task = tasks.find((t) => t.id === String(active.id));
        if (!task) return;
        return `Picked up task ${task.title} from ${COLUMN_META[task.status].label}.`;
      },
      onDragOver({ active, over }) {
        const task = tasks.find((t) => t.id === String(active.id));
        const dest = resolveDropTarget(over, columns);
        if (!task || !dest) return;
        return `Task ${task.title} moved over ${COLUMN_META[dest.targetStatus].label}.`;
      },
      onDragEnd({ active, over }) {
        const task = tasks.find((t) => t.id === String(active.id));
        const dest = resolveDropTarget(over, columns);
        if (!task || !dest) return;
        return `Dropped task ${task.title} into ${COLUMN_META[dest.targetStatus].label}.`;
      },
      onDragCancel({ active }) {
        const task = tasks.find((t) => t.id === String(active.id));
        if (!task) return;
        return `Cancelled moving task ${task.title}.`;
      },
    }),
    [tasks, columns],
  );

  function handleDragStart(event: DragStartEvent) {
    setActiveTaskId(String(event.active.id));
  }

  function handleDragEnd(event: DragEndEvent) {
    setActiveTaskId(null);
    const { active, over } = event;
    if (!over) return;

    const dest = resolveDropTarget(over, columns);
    if (!dest) return;

    const plan = computeOptimisticMove(tasks, {
      taskId: String(active.id),
      targetStatus: dest.targetStatus,
      targetIndex: dest.targetIndex,
    });
    if (!plan) return;

    setMoveNotice(null);
    void queryClient.cancelQueries({ queryKey: ["project", projectId, "tasks"] });
    queryClient.setQueryData<TaskPage>(tasksQueryKey, (old) =>
      old ? { ...old, items: plan.nextTasks } : old,
    );
    moveMutation.mutate(plan);
  }

  if (projectQuery.isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-10 w-72" />
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {COLUMN_ORDER.map((col) => (
            <Skeleton key={col} className="h-96 w-full rounded-xl" />
          ))}
        </div>
      </div>
    );
  }

  if (projectQuery.isError || !projectQuery.data) {
    return (
      <Alert variant="destructive" className="mx-auto max-w-2xl">
        <AlertCircleIcon aria-hidden="true" />
        <AlertTitle>Unable to open board</AlertTitle>
        <AlertDescription className="flex flex-col gap-3">
          <span>
            {projectQuery.error instanceof ApiError
              ? projectQuery.error.detail
              : "You do not have access to this project."}
          </span>
          <Button
            variant="outline"
            size="sm"
            className="w-fit"
            render={<Link href="/projects">Back to projects</Link>}
          />
        </AlertDescription>
      </Alert>
    );
  }

  const project = projectQuery.data;
  const canEdit = project.role !== "viewer";

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <Link href="/projects" className="text-sm text-muted-foreground hover:text-foreground">
            Projects
          </Link>
          <span className="text-sm text-muted-foreground">/</span>
          <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{project.name}</h1>
          <ProjectRoleBadge role={project.role} />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <PresenceAvatars users={realtime.onlineUsers} status={realtime.status} />
          {canEdit && (
            <Button
              type="button"
              size="sm"
              className="gap-1.5"
              onClick={() => {
                setCreateStatus("todo");
                setCreateOpen(true);
              }}
            >
              <PlusIcon className="size-4" aria-hidden="true" />
              <span>New task</span>
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            render={
              <Link href={`/projects/${project.id}/settings`} className="gap-1.5">
                <SettingsIcon className="size-4" aria-hidden="true" />
                <span>Settings</span>
              </Link>
            }
          />
        </div>
      </div>

      {moveNotice && (
        <Alert variant="destructive">
          <AlertCircleIcon aria-hidden="true" />
          <AlertTitle>Board sync notice</AlertTitle>
          <AlertDescription className="flex items-center justify-between gap-3">
            <span>{moveNotice}</span>
            <Button type="button" variant="outline" size="sm" onClick={() => setMoveNotice(null)}>
              Dismiss
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {tasksQuery.isError ? (
        <Alert variant="destructive">
          <AlertCircleIcon aria-hidden="true" />
          <AlertTitle>Could not load tasks</AlertTitle>
          <AlertDescription className="flex items-center justify-between gap-3">
            <span>
              {tasksQuery.error instanceof ApiError
                ? tasksQuery.error.detail
                : "Network error loading board tasks."}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void tasksQuery.refetch()}
            >
              Retry
            </Button>
          </AlertDescription>
        </Alert>
      ) : tasksQuery.isLoading ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {COLUMN_ORDER.map((col) => (
            <Skeleton key={col} className="h-96 w-full rounded-xl" />
          ))}
        </div>
      ) : (
        <DndContext
          id="teamflow-kanban-dnd"
          sensors={sensors}
          collisionDetection={closestCorners}
          accessibility={{ announcements }}
          onDragStart={handleDragStart}
          onDragEnd={handleDragEnd}
          onDragCancel={() => setActiveTaskId(null)}
        >
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {COLUMN_ORDER.map((status) => (
              <DroppableKanbanColumn
                key={status}
                status={status}
                tasks={columns[status]}
                canEdit={canEdit}
                onAddTask={(colStatus) => {
                  setCreateStatus(colStatus);
                  setCreateOpen(true);
                }}
              >
                {columns[status].map((task) => (
                  <SortableKanbanCard
                    key={task.id}
                    task={task}
                    canEdit={canEdit}
                    isSelected={selectedTaskId === task.id}
                    referenceTimeMs={referenceTimeMs}
                    onOpen={(tid) => setSelectedTaskId(tid)}
                  />
                ))}
              </DroppableKanbanColumn>
            ))}
          </div>

          <DragOverlay>
            {activeTask ? (
              <div className="w-72 rotate-1 opacity-95">
                <KanbanCardView
                  task={activeTask}
                  canEdit={false}
                  referenceTimeMs={referenceTimeMs}
                />
              </div>
            ) : null}
          </DragOverlay>
        </DndContext>
      )}

      <CreateTaskDialog
        projectId={project.id}
        members={membersQuery.data ?? []}
        open={createOpen}
        initialStatus={createStatus}
        onOpenChange={setCreateOpen}
      />

      <TaskDetailDrawer
        projectId={project.id}
        taskId={selectedTaskId}
        projectRole={project.role}
        members={membersQuery.data ?? []}
        initialTask={tasks.find((t) => t.id === selectedTaskId)}
        onClose={() => setSelectedTaskId(null)}
      />
    </div>
  );
}

export function ProjectBoardView() {
  const params = useParams<{ id: string }>();
  const projectId = params?.id ?? "";
  return (
    <AppShell fullWidth>
      <RequireAuth>
        <ProjectBoardInner projectId={projectId} />
      </RequireAuth>
    </AppShell>
  );
}
