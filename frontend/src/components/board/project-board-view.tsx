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
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import {
  AlertCircleIcon,
  EyeIcon,
  PlusIcon,
  SearchIcon,
  SettingsIcon,
  XIcon,
} from "lucide-react";

import { RequireAuth } from "@/components/auth/require-auth";
import { CreateTaskDialog } from "@/components/board/create-task-dialog";
import { DroppableKanbanColumn } from "@/components/board/droppable-kanban-column";
import { KanbanCardView } from "@/components/board/kanban-card";
import { PresenceAvatars } from "@/components/board/presence-avatars";
import { ProjectActivitySheet } from "@/components/board/project-activity-sheet";
import { SortableKanbanCard } from "@/components/board/sortable-kanban-card";
import { TaskDetailDrawer } from "@/components/board/task-detail-drawer";
import { AppShell } from "@/components/layout/app-shell";
import { ProjectRoleBadge } from "@/components/projects/project-role-badge";
import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button, ButtonLink } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useProjectRealtime } from "@/hooks/use-project-realtime";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { Task, TaskPage, TaskPriority, TaskStatus } from "@/lib/api/types";
import {
  COLUMN_META,
  COLUMN_ORDER,
  computeOptimisticMove,
  flattenUniqueTasks,
  groupTasksByColumn,
  mapTaskPagesCache,
  upsertTaskRecord,
} from "@/lib/board/board-state";

const PRIORITY_FILTER_ITEMS = [
  { value: "all", label: "All priorities" },
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "urgent", label: "Urgent" },
];

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName.toLowerCase();
  return (
    tag === "input" ||
    tag === "textarea" ||
    tag === "select" ||
    target.isContentEditable
  );
}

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
  const urlQuery = searchParams.get("q") ?? "";
  const urlAssignee = searchParams.get("assignee") ?? "";
  const rawPriority = searchParams.get("priority") ?? "";
  const urlPriority: TaskPriority | "" =
    rawPriority === "low" ||
    rawPriority === "medium" ||
    rawPriority === "high" ||
    rawPriority === "urgent"
      ? rawPriority
      : "";

  const [searchDraft, setSearchDraft] = React.useState(urlQuery);
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);
  const [createOpen, setCreateOpen] = React.useState(false);
  const [createStatus, setCreateStatus] = React.useState<TaskStatus>("todo");
  const [activeTaskId, setActiveTaskId] = React.useState<string | null>(null);
  const [moveNotice, setMoveNotice] = React.useState<string | null>(null);
  const [referenceTimeMs] = React.useState<number>(() => Date.now());

  const updateUrlParams = React.useCallback(
    (updates: Record<string, string | null>) => {
      const nextParams = new URLSearchParams(searchParams.toString());
      for (const [key, val] of Object.entries(updates)) {
        if (val && val.trim()) {
          nextParams.set(key, val);
        } else {
          nextParams.delete(key);
        }
      }
      const qs = nextParams.toString();
      router.replace(`${pathname}${qs ? `?${qs}` : ""}`, { scroll: false });
    },
    [pathname, router, searchParams],
  );

  React.useEffect(() => {
    const trimmed = searchDraft.trim();
    if (trimmed === urlQuery) return;
    const handle = setTimeout(() => {
      updateUrlParams({ q: trimmed || null });
    }, 250);
    return () => clearTimeout(handle);
  }, [searchDraft, urlQuery, updateUrlParams]);

  const setSelectedTaskId = React.useCallback(
    (nextTaskId: string | null) => {
      updateUrlParams({ task: nextTaskId });
    },
    [updateUrlParams],
  );

  const tasksQueryKey = React.useMemo(
    () =>
      [
        "project",
        projectId,
        "tasks",
        { q: urlQuery, assignee_id: urlAssignee, priority: urlPriority },
      ] as const,
    [projectId, urlQuery, urlAssignee, urlPriority],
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

  const tasksQuery = useInfiniteQuery({
    queryKey: tasksQueryKey,
    queryFn: ({ pageParam }) =>
      api.tasks.list(projectId, {
        q: urlQuery || undefined,
        assignee_id: urlAssignee || undefined,
        priority: urlPriority || undefined,
        sort: "position",
        limit: 100,
        cursor: pageParam,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
    enabled: !!user && !!projectId && projectQuery.isSuccess,
  });

  const realtime = useProjectRealtime({
    projectId,
    enabled: !!user && !!projectId && projectQuery.isSuccess,
  });

  const projectRole = projectQuery.data?.role;
  const canEdit = projectRole !== undefined && projectRole !== "viewer";

  React.useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === "Escape") {
        if (document.activeElement === searchInputRef.current) {
          searchInputRef.current?.blur();
          return;
        }
        if (selectedTaskId) {
          setSelectedTaskId(null);
        }
        return;
      }

      if (isEditableElement(e.target)) return;

      if (e.key === "/") {
        e.preventDefault();
        searchInputRef.current?.focus();
      } else if (e.key === "c" && canEdit && !selectedTaskId && !createOpen) {
        e.preventDefault();
        setCreateStatus("todo");
        setCreateOpen(true);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [canEdit, createOpen, selectedTaskId, setSelectedTaskId]);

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
      queryClient.setQueryData<InfiniteData<TaskPage>>(tasksQueryKey, (old) =>
        mapTaskPagesCache(old, (items) => upsertTaskRecord(items, updatedTask)),
      );
    },
    onError: (err, plan) => {
      if (err instanceof ApiError && err.status === 409) {
        const currentTask = err.current as Task | undefined;
        if (currentTask && typeof currentTask.id === "string") {
          queryClient.setQueryData<InfiniteData<TaskPage>>(tasksQueryKey, (old) =>
            mapTaskPagesCache(old, (items) => upsertTaskRecord(items, currentTask)),
          );
        } else {
          queryClient.setQueryData<InfiniteData<TaskPage>>(tasksQueryKey, (old) =>
            mapTaskPagesCache(old, () => plan.snapshot),
          );
        }
        void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
        setMoveNotice(
          "Move conflicted with another teammate's update. Board refreshed to the latest version.",
        );
        return;
      }

      queryClient.setQueryData<InfiniteData<TaskPage>>(tasksQueryKey, (old) =>
        mapTaskPagesCache(old, () => plan.snapshot),
      );
      setMoveNotice(
        err instanceof ApiError
          ? `Could not move task: ${err.detail}`
          : "Network error moving task. Card restored to its previous position.",
      );
    },
  });

  const tasks = React.useMemo(
    () => flattenUniqueTasks(tasksQuery.data?.pages),
    [tasksQuery.data?.pages],
  );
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
    queryClient.setQueryData<InfiniteData<TaskPage>>(tasksQueryKey, (old) =>
      mapTaskPagesCache(old, () => plan.nextTasks),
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
          <ButtonLink variant="outline"
            size="sm"
            className="w-fit" href="/projects">Back to projects</ButtonLink>
        </AlertDescription>
      </Alert>
    );
  }

  const project = projectQuery.data;
  const members = membersQuery.data ?? [];
  const hasFilters = Boolean(urlQuery || urlAssignee || urlPriority);

  return (
    <div className="flex flex-col gap-4">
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
          <ProjectActivitySheet projectId={project.id} />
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
          <ButtonLink variant="outline"
            size="sm" className="gap-1.5" href={`/projects/${project.id}/settings`}>
                <SettingsIcon className="size-4" aria-hidden="true" />
                <span>Settings</span>
              </ButtonLink>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-3">
        <div className="flex flex-1 flex-wrap items-center gap-2.5">
          <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
            <SearchIcon
              className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              ref={searchInputRef}
              type="search"
              placeholder="Search tasks (press /)"
              aria-label="Search tasks"
              value={searchDraft}
              onChange={(e) => setSearchDraft(e.target.value)}
              className="pl-8"
            />
          </div>

          <Select
            items={PRIORITY_FILTER_ITEMS}
            value={urlPriority || "all"}
            onValueChange={(val) =>
              updateUrlParams({ priority: val && val !== "all" ? val : null })
            }
          >
            <SelectTrigger className="w-36" aria-label="Filter by priority">
              <SelectValue placeholder="All priorities" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All priorities</SelectItem>
              <SelectItem value="low">Low</SelectItem>
              <SelectItem value="medium">Medium</SelectItem>
              <SelectItem value="high">High</SelectItem>
              <SelectItem value="urgent">Urgent</SelectItem>
            </SelectContent>
          </Select>

          <Select
            items={[
              { value: "all", label: "All assignees" },
              ...members.map((m) => ({ value: m.user_id, label: m.name })),
            ]}
            value={urlAssignee || "all"}
            onValueChange={(val) =>
              updateUrlParams({ assignee: val && val !== "all" ? val : null })
            }
          >
            <SelectTrigger className="w-44" aria-label="Filter by assignee">
              <SelectValue placeholder="All assignees" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All assignees</SelectItem>
              {members.map((m) => (
                <SelectItem key={m.user_id} value={m.user_id}>
                  {m.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          {hasFilters && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="gap-1"
              onClick={() => {
                setSearchDraft("");
                updateUrlParams({ q: null, assignee: null, priority: null });
              }}
            >
              <XIcon className="size-3.5" aria-hidden="true" />
              <span>Clear</span>
            </Button>
          )}
        </div>

        <div className="hidden items-center gap-2 text-xs text-muted-foreground lg:flex">
          {canEdit ? (
            <>
              <span>Shortcuts:</span>
              <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono">
                c
              </kbd>
              <span>new task</span>
              <span>·</span>
              <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono">
                /
              </kbd>
              <span>search</span>
            </>
          ) : (
            <span className="inline-flex items-center gap-1.5">
              <EyeIcon className="size-3.5" aria-hidden="true" />
              <span>View-only role</span>
            </span>
          )}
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
        <>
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

          {tasksQuery.hasNextPage && (
            <div className="flex justify-center pt-2">
              <Button
                type="button"
                variant="outline"
                disabled={tasksQuery.isFetchingNextPage}
                onClick={() => void tasksQuery.fetchNextPage()}
              >
                {tasksQuery.isFetchingNextPage ? "Loading more tasks..." : "Load more tasks"}
              </Button>
            </div>
          )}
        </>
      )}

      <CreateTaskDialog
        projectId={project.id}
        members={members}
        open={createOpen}
        initialStatus={createStatus}
        onOpenChange={setCreateOpen}
      />

      <TaskDetailDrawer
        projectId={project.id}
        taskId={selectedTaskId}
        projectRole={project.role}
        members={members}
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
