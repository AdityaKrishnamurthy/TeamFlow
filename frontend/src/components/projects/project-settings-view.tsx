"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircleIcon,
  ArrowLeftIcon,
  CheckCircle2Icon,
  CopyIcon,
  KanbanIcon,
  MailPlusIcon,
  ShieldAlertIcon,
  Trash2Icon,
  UserMinusIcon,
} from "lucide-react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { RequireAuth } from "@/components/auth/require-auth";
import { AppShell } from "@/components/layout/app-shell";
import { ProjectRoleBadge } from "@/components/projects/project-role-badge";
import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { ProjectRole } from "@/lib/api/types";
import { getInitials } from "@/lib/navigation";

const ROLE_RANK: Record<ProjectRole, number> = {
  viewer: 0,
  member: 1,
  admin: 2,
  owner: 3,
};

const projectDetailsSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Project name is required.")
    .max(160, "Project name must be at most 160 characters."),
  description: z.string().max(2000, "Description is too long.").optional(),
});

const inviteSchema = z.object({
  email: z.string().email("Enter a valid teammate email address."),
  role: z.enum(["admin", "member", "viewer"]),
});

type ProjectDetailsValues = z.infer<typeof projectDetailsSchema>;
type InviteValues = z.infer<typeof inviteSchema>;

function ProjectSettingsContent({ projectId }: { projectId: string }) {
  const { user } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [detailsNotice, setDetailsNotice] = React.useState<string | null>(null);
  const [detailsError, setDetailsError] = React.useState<string | null>(null);
  const [memberError, setMemberError] = React.useState<string | null>(null);
  const [inviteError, setInviteError] = React.useState<string | null>(null);
  const [latestAcceptUrl, setLatestAcceptUrl] = React.useState<string | null>(null);
  const [copiedUrl, setCopiedUrl] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const [transferTarget, setTransferTarget] = React.useState<string>("");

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

  const actorRole = projectQuery.data?.role;
  const canManageInvites = actorRole === "owner" || actorRole === "admin";
  const isOwner = actorRole === "owner";

  const invitationsQuery = useQuery({
    queryKey: ["project", projectId, "invitations"],
    queryFn: () => api.invitations.list(projectId),
    enabled: !!user && !!projectId && canManageInvites,
  });

  const detailsForm = useForm<ProjectDetailsValues>({
    resolver: zodResolver(projectDetailsSchema),
    values: {
      name: projectQuery.data?.name ?? "",
      description: projectQuery.data?.description ?? "",
    },
  });

  const assignableRoles: Array<{ value: "admin" | "member" | "viewer"; label: string }> =
    actorRole === "owner"
      ? [
          { value: "admin", label: "Admin" },
          { value: "member", label: "Member" },
          { value: "viewer", label: "Viewer" },
        ]
      : [
          { value: "member", label: "Member" },
          { value: "viewer", label: "Viewer" },
        ];

  const inviteForm = useForm<InviteValues>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: "", role: "member" },
  });
  const inviteRole = useWatch({ control: inviteForm.control, name: "role" });

  const updateProjectMutation = useMutation({
    mutationFn: (values: ProjectDetailsValues) =>
      api.projects.update(projectId, {
        name: values.name,
        description: values.description?.trim() ? values.description.trim() : null,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["project", projectId], updated);
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      setDetailsError(null);
      setDetailsNotice("Project details saved.");
    },
    onError: (err) => {
      setDetailsNotice(null);
      setDetailsError(err instanceof ApiError ? err.detail : "Could not save project details.");
    },
  });

  const updateRoleMutation = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: ProjectRole }) =>
      api.projects.updateMemberRole(projectId, userId, { role }),
    onSuccess: () => {
      setMemberError(null);
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "members"] });
    },
    onError: (err) => {
      setMemberError(err instanceof ApiError ? err.detail : "Failed to update role.");
    },
  });

  const removeMemberMutation = useMutation({
    mutationFn: (userId: string) => api.projects.removeMember(projectId, userId),
    onSuccess: () => {
      setMemberError(null);
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "members"] });
    },
    onError: (err) => {
      setMemberError(err instanceof ApiError ? err.detail : "Failed to remove member.");
    },
  });

  const inviteMutation = useMutation({
    mutationFn: (values: InviteValues) => api.invitations.create(projectId, values),
    onSuccess: (created) => {
      setInviteError(null);
      setLatestAcceptUrl(created.accept_url ?? null);
      setCopiedUrl(false);
      inviteForm.reset({ email: "", role: "member" });
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "invitations"] });
    },
    onError: (err) => {
      setInviteError(err instanceof ApiError ? err.detail : "Failed to create invitation.");
    },
  });

  const revokeInviteMutation = useMutation({
    mutationFn: (invitationId: string) => api.invitations.revoke(projectId, invitationId),
    onSuccess: () => {
      setInviteError(null);
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "invitations"] });
    },
    onError: (err) => {
      setInviteError(err instanceof ApiError ? err.detail : "Failed to revoke invitation.");
    },
  });

  const transferMutation = useMutation({
    mutationFn: (newOwnerId: string) => api.projects.transferOwnership(projectId, newOwnerId),
    onSuccess: () => {
      setTransferTarget("");
      void queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err) => {
      setMemberError(err instanceof ApiError ? err.detail : "Ownership transfer failed.");
    },
  });

  const leaveMutation = useMutation({
    mutationFn: () => api.projects.leave(projectId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      router.replace("/projects");
    },
    onError: (err) => {
      setMemberError(err instanceof ApiError ? err.detail : "Failed to leave project.");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.projects.remove(projectId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      router.replace("/projects");
    },
    onError: (err) => {
      setDetailsError(err instanceof ApiError ? err.detail : "Failed to delete project.");
    },
  });

  if (projectQuery.isLoading) {
    return (
      <div className="mx-auto flex max-w-4xl flex-col gap-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full rounded-xl" />
        <Skeleton className="h-64 w-full rounded-xl" />
      </div>
    );
  }

  if (projectQuery.isError || !projectQuery.data) {
    return (
      <div className="mx-auto max-w-2xl">
        <Alert variant="destructive">
          <AlertCircleIcon aria-hidden="true" />
          <AlertTitle>Project unavailable</AlertTitle>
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
      </div>
    );
  }

  const project = projectQuery.data;
  const members = membersQuery.data ?? [];
  const otherMembers = members.filter((m) => m.user_id !== user?.id);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <Link href="/projects" className="hover:text-foreground hover:underline">
              Projects
            </Link>
            <span>/</span>
            <Link href={`/projects/${project.id}/board`} className="hover:text-foreground hover:underline">
              {project.name}
            </Link>
            <span>/</span>
            <span className="text-foreground">Settings</span>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight">{project.name}</h1>
            <ProjectRoleBadge role={project.role} />
          </div>
        </div>

        <ButtonLink variant="outline"
          size="sm" className="gap-1.5" href={`/projects/${project.id}/board`}>
              <KanbanIcon className="size-4" aria-hidden="true" />
              <span>Open board</span>
            </ButtonLink>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Project details</CardTitle>
          <CardDescription>
            {isOwner
              ? "Rename the project or update its description."
              : "Only the project owner can edit project metadata."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={detailsForm.handleSubmit((v) => updateProjectMutation.mutate(v))}
            noValidate
            className="flex flex-col gap-4"
          >
            {detailsError && (
              <Alert variant="destructive">
                <AlertCircleIcon aria-hidden="true" />
                <AlertTitle>Update failed</AlertTitle>
                <AlertDescription>{detailsError}</AlertDescription>
              </Alert>
            )}
            {detailsNotice && (
              <Alert>
                <CheckCircle2Icon aria-hidden="true" />
                <AlertTitle>Saved</AlertTitle>
                <AlertDescription>{detailsNotice}</AlertDescription>
              </Alert>
            )}

            <FieldGroup>
              <Field data-invalid={!!detailsForm.formState.errors.name}>
                <FieldLabel htmlFor="settings-project-name">Name</FieldLabel>
                <Input
                  id="settings-project-name"
                  disabled={!isOwner}
                  aria-invalid={!!detailsForm.formState.errors.name}
                  {...detailsForm.register("name")}
                />
                <FieldError errors={[detailsForm.formState.errors.name]} />
              </Field>

              <Field data-invalid={!!detailsForm.formState.errors.description}>
                <FieldLabel htmlFor="settings-project-description">Description</FieldLabel>
                <Textarea
                  id="settings-project-description"
                  rows={3}
                  disabled={!isOwner}
                  aria-invalid={!!detailsForm.formState.errors.description}
                  {...detailsForm.register("description")}
                />
                <FieldError errors={[detailsForm.formState.errors.description]} />
              </Field>
            </FieldGroup>

            {isOwner && (
              <div>
                <Button type="submit" disabled={updateProjectMutation.isPending}>
                  {updateProjectMutation.isPending ? "Saving..." : "Save details"}
                </Button>
              </div>
            )}
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Members ({members.length})</CardTitle>
          <CardDescription>Manage teammate access and project roles.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {memberError && (
            <Alert variant="destructive">
              <AlertCircleIcon aria-hidden="true" />
              <AlertTitle>Action failed</AlertTitle>
              <AlertDescription>{memberError}</AlertDescription>
            </Alert>
          )}

          {membersQuery.isLoading ? (
            <Skeleton className="h-32 w-full rounded-lg" />
          ) : (
            <div className="divide-y divide-border rounded-lg border border-border">
              {members.map((member) => {
                const isSelf = member.user_id === user?.id;
                const canManageTarget =
                  !isSelf &&
                  actorRole !== undefined &&
                  ROLE_RANK[member.role] < ROLE_RANK[actorRole];

                return (
                  <div
                    key={member.user_id}
                    className="flex flex-col justify-between gap-3 p-3 sm:flex-row sm:items-center"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <Avatar>
                        <AvatarFallback>{getInitials(member.name)}</AvatarFallback>
                      </Avatar>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="truncate text-sm font-medium">{member.name}</span>
                          {isSelf && (
                            <span className="text-xs text-muted-foreground">(you)</span>
                          )}
                        </div>
                        <p className="truncate text-xs text-muted-foreground">{member.email}</p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {canManageTarget ? (
                        <>
                          <Select
                            items={assignableRoles}
                            value={member.role}
                            onValueChange={(nextRole) => {
                              if (
                                nextRole &&
                                nextRole !== member.role &&
                                (nextRole === "admin" ||
                                  nextRole === "member" ||
                                  nextRole === "viewer")
                              ) {
                                updateRoleMutation.mutate({
                                  userId: member.user_id,
                                  role: nextRole,
                                });
                              }
                            }}
                          >
                            <SelectTrigger
                              className="w-28"
                              aria-label={`Role for ${member.name}`}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {assignableRoles.map((opt) => (
                                <SelectItem key={opt.value} value={opt.value}>
                                  {opt.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>

                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`Remove ${member.name}`}
                            disabled={removeMemberMutation.isPending}
                            onClick={() => removeMemberMutation.mutate(member.user_id)}
                          >
                            <UserMinusIcon className="size-4 text-destructive" aria-hidden="true" />
                          </Button>
                        </>
                      ) : (
                        <ProjectRoleBadge role={member.role} />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {canManageInvites && (
        <Card>
          <CardHeader>
            <CardTitle>Invitations</CardTitle>
            <CardDescription>
              Send single-use expiring links to bring teammates into this project.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            {inviteError && (
              <Alert variant="destructive">
                <AlertCircleIcon aria-hidden="true" />
                <AlertTitle>Invitation error</AlertTitle>
                <AlertDescription>{inviteError}</AlertDescription>
              </Alert>
            )}

            {latestAcceptUrl && (
              <Alert>
                <CheckCircle2Icon aria-hidden="true" />
                <AlertTitle>Invitation created</AlertTitle>
                <AlertDescription className="flex flex-col gap-2">
                  <span>Email queued via outbox worker. Share link directly if testing locally:</span>
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="max-w-full truncate rounded bg-muted px-2 py-1 text-xs">
                      {latestAcceptUrl}
                    </code>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="gap-1.5"
                      onClick={() => {
                        void navigator.clipboard?.writeText(latestAcceptUrl);
                        setCopiedUrl(true);
                      }}
                    >
                      <CopyIcon className="size-3.5" aria-hidden="true" />
                      <span>{copiedUrl ? "Copied" : "Copy link"}</span>
                    </Button>
                  </div>
                </AlertDescription>
              </Alert>
            )}

            <form
              onSubmit={inviteForm.handleSubmit((v) => inviteMutation.mutate(v))}
              noValidate
              className="grid gap-3 sm:grid-cols-[1fr_10rem_auto] sm:items-end"
            >
              <Field data-invalid={!!inviteForm.formState.errors.email}>
                <FieldLabel htmlFor="invite-email">Teammate email</FieldLabel>
                <Input
                  id="invite-email"
                  type="email"
                  placeholder="teammate@company.com"
                  aria-invalid={!!inviteForm.formState.errors.email}
                  {...inviteForm.register("email")}
                />
                <FieldError errors={[inviteForm.formState.errors.email]} />
              </Field>

              <Field>
                <FieldLabel htmlFor="invite-role">Role</FieldLabel>
                <Select
                  items={assignableRoles}
                  value={inviteRole}
                  onValueChange={(val) => {
                    if (val === "admin" || val === "member" || val === "viewer") {
                      inviteForm.setValue("role", val);
                    }
                  }}
                >
                  <SelectTrigger id="invite-role" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {assignableRoles.map((opt) => (
                      <SelectItem key={opt.value} value={opt.value}>
                        {opt.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>

              <Button type="submit" disabled={inviteMutation.isPending} className="gap-1.5">
                <MailPlusIcon className="size-4" aria-hidden="true" />
                <span>{inviteMutation.isPending ? "Sending..." : "Send invite"}</span>
              </Button>
            </form>

            <Separator />

            <div className="flex flex-col gap-2">
              <h3 className="text-sm font-medium">Pending invitations</h3>
              {invitationsQuery.isLoading ? (
                <Skeleton className="h-16 w-full rounded-lg" />
              ) : (invitationsQuery.data?.length ?? 0) === 0 ? (
                <p className="text-sm text-muted-foreground">No pending invitations.</p>
              ) : (
                <div className="divide-y divide-border rounded-lg border border-border">
                  {invitationsQuery.data?.map((inv) => (
                    <div
                      key={inv.id}
                      className="flex flex-wrap items-center justify-between gap-2 p-3"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">{inv.email}</p>
                        <p className="text-xs text-muted-foreground">
                          Expires {new Date(inv.expires_at).toLocaleDateString()}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <ProjectRoleBadge role={inv.role} />
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={revokeInviteMutation.isPending}
                          onClick={() => revokeInviteMutation.mutate(inv.id)}
                        >
                          Revoke
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-destructive">
            <ShieldAlertIcon className="size-4" aria-hidden="true" />
            <span>Danger zone</span>
          </CardTitle>
          <CardDescription>
            {isOwner
              ? "Transfer ownership to another member or permanently delete this project."
              : "Leave this project workspace."}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          {isOwner ? (
            <>
              {otherMembers.length > 0 && (
                <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                  <div className="flex flex-1 flex-col gap-1.5">
                    <label
                      htmlFor="transfer-owner-select"
                      className="text-sm font-medium"
                    >
                      Transfer ownership to another member
                    </label>
                    <Select
                      items={otherMembers.map((m) => ({ value: m.user_id, label: `${m.name} (${m.email})` }))}
                      value={transferTarget}
                      onValueChange={(val) => setTransferTarget(val ?? "")}
                    >
                      <SelectTrigger id="transfer-owner-select" className="w-full sm:max-w-xs">
                        <SelectValue placeholder="Choose a teammate" />
                      </SelectTrigger>
                      <SelectContent>
                        {otherMembers.map((m) => (
                          <SelectItem key={m.user_id} value={m.user_id}>
                            {m.name} ({m.email})
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={!transferTarget || transferMutation.isPending}
                    onClick={() => transferMutation.mutate(transferTarget)}
                  >
                    {transferMutation.isPending ? "Transferring..." : "Transfer ownership"}
                  </Button>
                </div>
              )}

              <Separator />

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-medium">Delete project</p>
                  <p className="text-xs text-muted-foreground">
                    Removes all tasks, comments, memberships, and activity history permanently.
                  </p>
                </div>
                <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
                  <DialogTrigger
                    render={
                      <Button type="button" variant="destructive" className="gap-1.5">
                        <Trash2Icon className="size-4" aria-hidden="true" />
                        <span>Delete project</span>
                      </Button>
                    }
                  />
                  <DialogContent className="sm:max-w-md">
                    <DialogHeader>
                      <DialogTitle>Delete {project.name}?</DialogTitle>
                      <DialogDescription>
                        This permanently deletes the project and every task inside it. This action
                        cannot be undone.
                      </DialogDescription>
                    </DialogHeader>
                    <DialogFooter>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => setDeleteOpen(false)}
                      >
                        Cancel
                      </Button>
                      <Button
                        type="button"
                        variant="destructive"
                        disabled={deleteMutation.isPending}
                        onClick={() => deleteMutation.mutate()}
                      >
                        {deleteMutation.isPending ? "Deleting..." : "Confirm delete"}
                      </Button>
                    </DialogFooter>
                  </DialogContent>
                </Dialog>
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-sm font-medium">Leave project</p>
                <p className="text-xs text-muted-foreground">
                  You will lose access to this project unless invited again.
                </p>
              </div>
              <Button
                type="button"
                variant="destructive"
                disabled={leaveMutation.isPending}
                onClick={() => leaveMutation.mutate()}
              >
                {leaveMutation.isPending ? "Leaving..." : "Leave project"}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <div>
        <ButtonLink variant="ghost"
          size="sm" className="gap-1.5" href="/projects">
              <ArrowLeftIcon className="size-4" aria-hidden="true" />
              <span>All projects</span>
            </ButtonLink>
      </div>
    </div>
  );
}

export function ProjectSettingsView() {
  const params = useParams<{ id: string }>();
  const projectId = params?.id ?? "";
  return (
    <AppShell>
      <RequireAuth>
        <ProjectSettingsContent projectId={projectId} />
      </RequireAuth>
    </AppShell>
  );
}
