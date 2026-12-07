"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircleIcon, CheckCircle2Icon, ClockIcon, MailCheckIcon } from "lucide-react";

import { AppShell } from "@/components/layout/app-shell";
import { ProjectRoleBadge } from "@/components/projects/project-role-badge";
import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";

function InviteAcceptInner() {
  const params = useParams<{ token: string }>();
  const token = params?.token ?? "";
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user, isLoading: authLoading, logout } = useAuth();
  const [acceptError, setAcceptError] = React.useState<string | null>(null);

  const previewQuery = useQuery({
    queryKey: ["invitation-preview", token],
    queryFn: () => api.invitations.preview(token),
    enabled: !!token,
    retry: false,
  });

  const acceptMutation = useMutation({
    mutationFn: () => api.invitations.accept(token),
    onSuccess: (project) => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      router.replace(`/projects/${project.id}/board`);
    },
    onError: (err) => {
      setAcceptError(
        err instanceof ApiError
          ? err.detail
          : "Could not accept invitation. Please check your account email.",
      );
    },
  });

  const nextUrl = `/invite/${encodeURIComponent(token)}`;

  return (
    <div className="flex min-h-[calc(100vh-10rem)] items-center justify-center py-6">
      <Card className="w-full max-w-md">
        {previewQuery.isLoading ? (
          <CardContent className="flex flex-col gap-3 py-8">
            <Skeleton className="h-6 w-48" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-10 w-full" />
          </CardContent>
        ) : previewQuery.isError || !previewQuery.data ? (
          <>
            <CardHeader>
              <div className="flex items-center gap-2 text-destructive">
                {previewQuery.error instanceof ApiError &&
                previewQuery.error.status === 410 ? (
                  <ClockIcon className="size-5" aria-hidden="true" />
                ) : (
                  <AlertCircleIcon className="size-5" aria-hidden="true" />
                )}
                <CardTitle>
                  {previewQuery.error instanceof ApiError &&
                  previewQuery.error.status === 410
                    ? "Invitation expired"
                    : "Invitation not available"}
                </CardTitle>
              </div>
              <CardDescription>
                {previewQuery.error instanceof ApiError
                  ? previewQuery.error.detail
                  : "This invitation link is invalid, already used, or was revoked."}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Button variant="outline" render={<Link href="/projects">Go to projects</Link>} />
            </CardContent>
          </>
        ) : (
          <>
            <CardHeader>
              <div className="flex items-center gap-2 text-primary">
                <MailCheckIcon className="size-5" aria-hidden="true" />
                <CardTitle className="text-xl">Project invitation</CardTitle>
              </div>
              <CardDescription>
                {previewQuery.data.inviter_name
                  ? `${previewQuery.data.inviter_name} invited you to join `
                  : "You were invited to join "}
                <strong className="font-semibold text-foreground">
                  {previewQuery.data.project_name}
                </strong>
                .
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <div className="flex items-center justify-between rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm">
                <span className="text-muted-foreground">Assigned role</span>
                <ProjectRoleBadge role={previewQuery.data.role} />
              </div>

              <p className="text-xs text-muted-foreground">
                Expires {new Date(previewQuery.data.expires_at).toLocaleString()}
              </p>

              {acceptError && (
                <Alert variant="destructive">
                  <AlertCircleIcon aria-hidden="true" />
                  <AlertTitle>Cannot accept invitation</AlertTitle>
                  <AlertDescription className="flex flex-col gap-2">
                    <span>{acceptError}</span>
                    {user && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="w-fit"
                        onClick={() => void logout()}
                      >
                        Switch account ({user.email})
                      </Button>
                    )}
                  </AlertDescription>
                </Alert>
              )}

              {authLoading ? (
                <Skeleton className="h-9 w-full" />
              ) : user ? (
                <div className="flex flex-col gap-2">
                  <Button
                    type="button"
                    className="w-full gap-2"
                    disabled={acceptMutation.isPending}
                    onClick={() => acceptMutation.mutate()}
                  >
                    <CheckCircle2Icon className="size-4" aria-hidden="true" />
                    <span>
                      {acceptMutation.isPending
                        ? "Joining project..."
                        : `Accept invitation as ${user.email}`}
                    </span>
                  </Button>
                </div>
              ) : (
                <div className="flex flex-col gap-2">
                  <Button
                    className="w-full"
                    render={
                      <Link href={`/login?next=${encodeURIComponent(nextUrl)}`}>
                        Sign in to accept
                      </Link>
                    }
                  />
                  <Button
                    variant="outline"
                    className="w-full"
                    render={
                      <Link href={`/register?next=${encodeURIComponent(nextUrl)}`}>
                        Create account to accept
                      </Link>
                    }
                  />
                </div>
              )}
            </CardContent>
          </>
        )}
      </Card>
    </div>
  );
}

export default function InvitePage() {
  return (
    <AppShell>
      <React.Suspense fallback={<Skeleton className="mx-auto mt-12 h-64 max-w-md rounded-xl" />}>
        <InviteAcceptInner />
      </React.Suspense>
    </AppShell>
  );
}
