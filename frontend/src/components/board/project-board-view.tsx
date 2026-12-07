"use client";

import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircleIcon, PlusIcon, SettingsIcon } from "lucide-react";

import { RequireAuth } from "@/components/auth/require-auth";
import { CreateTaskDialog } from "@/components/board/create-task-dialog";
import { KanbanCardView } from "@/components/board/kanban-card";
import { KanbanColumn } from "@/components/board/kanban-column";
import { AppShell } from "@/components/layout/app-shell";
import { ProjectRoleBadge } from "@/components/projects/project-role-badge";
import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { TaskStatus } from "@/lib/api/types";
import { COLUMN_ORDER, groupTasksByColumn } from "@/lib/board/board-state";

function ProjectBoardInner({ projectId }: { projectId: string }) {
  const { user } = useAuth();
  const [createOpen, setCreateOpen] = React.useState(false);
  const [createStatus, setCreateStatus] = React.useState<TaskStatus>("todo");
  const [referenceTimeMs] = React.useState<number>(() => Date.now());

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
    queryKey: ["project", projectId, "tasks", { q: "", assignee_id: "", priority: "" }],
    queryFn: () => api.tasks.list(projectId, { sort: "position", limit: 200 }),
    enabled: !!user && !!projectId && projectQuery.isSuccess,
  });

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
  const tasks = tasksQuery.data?.items ?? [];
  const columns = groupTasksByColumn(tasks);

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
            <Button type="button" variant="outline" size="sm" onClick={() => void tasksQuery.refetch()}>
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
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {COLUMN_ORDER.map((status) => (
            <KanbanColumn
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
                <KanbanCardView key={task.id} task={task} referenceTimeMs={referenceTimeMs} />
              ))}
            </KanbanColumn>
          ))}
        </div>
      )}

      <CreateTaskDialog
        projectId={project.id}
        members={membersQuery.data ?? []}
        open={createOpen}
        initialStatus={createStatus}
        onOpenChange={setCreateOpen}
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
