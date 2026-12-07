"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircleIcon, FolderKanbanIcon, KanbanIcon, SettingsIcon } from "lucide-react";

import { RequireAuth } from "@/components/auth/require-auth";
import { AppShell } from "@/components/layout/app-shell";
import { CreateProjectDialog } from "@/components/projects/create-project-dialog";
import { ProjectRoleBadge } from "@/components/projects/project-role-badge";
import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";

function ProjectsContent() {
  const { user } = useAuth();
  const router = useRouter();
  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: api.projects.list,
    enabled: !!user,
  });

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Projects</h1>
          <p className="text-sm text-muted-foreground">
            Workspaces you own or collaborate on.
          </p>
        </div>
        <CreateProjectDialog
          onCreated={(created) => {
            router.push(`/projects/${created.id}/board`);
          }}
        />
      </div>

      {projectsQuery.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 3 }).map((_, idx) => (
            <Skeleton key={idx} className="h-44 w-full rounded-xl" />
          ))}
        </div>
      ) : projectsQuery.isError ? (
        <Alert variant="destructive">
          <AlertCircleIcon aria-hidden="true" />
          <AlertTitle>Failed to load projects</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
            <span>
              {projectsQuery.error instanceof ApiError
                ? projectsQuery.error.detail
                : "Please check your connection and try again."}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void projectsQuery.refetch()}
            >
              Retry
            </Button>
          </AlertDescription>
        </Alert>
      ) : (projectsQuery.data?.length ?? 0) === 0 ? (
        <Card className="border-dashed">
          <CardContent className="flex flex-col items-center justify-center gap-3 py-12 text-center">
            <div className="flex size-12 items-center justify-center rounded-full bg-muted">
              <FolderKanbanIcon className="size-6 text-muted-foreground" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-1">
              <h2 className="text-base font-medium">No projects yet</h2>
              <p className="max-w-sm text-sm text-muted-foreground">
                Create your first project to invite teammates and organize tasks on a live Kanban board.
              </p>
            </div>
            <CreateProjectDialog
              triggerLabel="Create your first project"
              onCreated={(created) => {
                router.push(`/projects/${created.id}/board`);
              }}
            />
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {projectsQuery.data?.map((project) => (
            <Card key={project.id} className="flex flex-col justify-between">
              <CardHeader className="gap-2">
                <div className="flex items-start justify-between gap-2">
                  <CardTitle className="line-clamp-1 text-base">{project.name}</CardTitle>
                  <ProjectRoleBadge role={project.role} />
                </div>
                <CardDescription className="line-clamp-2 min-h-10">
                  {project.description || "No project description added yet."}
                </CardDescription>
              </CardHeader>

              <CardFooter className="flex items-center justify-between gap-2 border-t border-border/60 pt-3">
                <Button
                  size="sm"
                  render={
                    <Link href={`/projects/${project.id}/board`} className="gap-1.5">
                      <KanbanIcon className="size-3.5" aria-hidden="true" />
                      <span>Open board</span>
                    </Link>
                  }
                />
                <Button
                  variant="ghost"
                  size="sm"
                  render={
                    <Link
                      href={`/projects/${project.id}/settings`}
                      className="gap-1.5"
                      aria-label={`Settings for ${project.name}`}
                    >
                      <SettingsIcon className="size-3.5" aria-hidden="true" />
                      <span>Settings</span>
                    </Link>
                  }
                />
              </CardFooter>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ProjectsPage() {
  return (
    <AppShell>
      <RequireAuth>
        <ProjectsContent />
      </RequireAuth>
    </AppShell>
  );
}
