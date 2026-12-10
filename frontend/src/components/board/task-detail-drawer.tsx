"use client";

import * as React from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  CheckCircle2Icon,
  Edit2Icon,
  Trash2Icon,
} from "lucide-react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type {
  Comment,
  Member,
  ProjectRole,
  Task,
  TaskPriority,
} from "@/lib/api/types";
import { COLUMN_META, PRIORITY_SELECT_ITEMS, STATUS_SELECT_ITEMS } from "@/lib/board/board-state";
import { getInitials } from "@/lib/navigation";

const editTaskSchema = z.object({
  title: z
    .string()
    .trim()
    .min(1, "Title is required.")
    .max(200, "Title must be at most 200 characters."),
  description: z.string().max(10000, "Description is too long."),
  status: z.enum(["todo", "in_progress", "in_review", "done"]),
  priority: z.enum(["low", "medium", "high", "urgent"]),
  assignee_id: z.string(),
  due_date: z.string(),
});

type EditTaskValues = z.infer<typeof editTaskSchema>;

function toDateInputValue(iso: string | null): string {
  if (!iso) return "";
  return iso.slice(0, 10);
}

interface TaskEditFormProps {
  projectId: string;
  task: Task;
  members: Member[];
  canEdit: boolean;
  canDelete: boolean;
  onUpdated: (task: Task) => void;
  onDeleted: () => void;
}

function TaskEditForm({
  projectId,
  task,
  members,
  canEdit,
  canDelete,
  onUpdated,
  onDeleted,
}: TaskEditFormProps) {
  const [conflictTask, setConflictTask] = React.useState<Task | null>(null);
  const [saveNotice, setSaveNotice] = React.useState<string | null>(null);
  const [saveError, setSaveError] = React.useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = React.useState(false);

  const form = useForm<EditTaskValues>({
    resolver: zodResolver(editTaskSchema),
    defaultValues: {
      title: task.title,
      description: task.description ?? "",
      status: task.status,
      priority: task.priority,
      assignee_id: task.assignee_id ?? "unassigned",
      due_date: toDateInputValue(task.due_date),
    },
  });

  const statusVal = useWatch({ control: form.control, name: "status" });
  const priorityVal = useWatch({ control: form.control, name: "priority" });
  const assigneeVal = useWatch({ control: form.control, name: "assignee_id" });

  const updateMutation = useMutation({
    mutationFn: async ({
      values,
      version,
    }: {
      values: EditTaskValues;
      version: number;
    }) => {
      const resp = await api.tasks.update(projectId, task.id, version, {
        title: values.title,
        description: values.description.trim() ? values.description.trim() : null,
        status: values.status,
        priority: values.priority,
        assignee_id:
          values.assignee_id && values.assignee_id !== "unassigned"
            ? values.assignee_id
            : null,
        due_date: values.due_date ? new Date(values.due_date).toISOString() : null,
      });
      return resp.data;
    },
    onSuccess: (updated) => {
      setConflictTask(null);
      setSaveError(null);
      setSaveNotice(`Saved version v${updated.version}.`);
      onUpdated(updated);
    },
    onError: (err) => {
      setSaveNotice(null);
      if (err instanceof ApiError && err.status === 409) {
        const latest = err.current as Task | undefined;
        if (latest && typeof latest.id === "string") {
          setConflictTask(latest);
        }
        setSaveError(null);
        return;
      }
      setSaveError(err instanceof ApiError ? err.detail : "Failed to save task changes.");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.tasks.remove(projectId, task.id),
    onSuccess: () => {
      onDeleted();
    },
    onError: (err) => {
      setSaveError(err instanceof ApiError ? err.detail : "Failed to delete task.");
    },
  });

  return (
    <form
      onSubmit={form.handleSubmit((values) =>
        updateMutation.mutate({ values, version: task.version }),
      )}
      noValidate
      className="flex flex-col gap-4"
    >
      {conflictTask && (
        <Alert variant="destructive" data-testid="task-conflict-banner">
          <AlertTriangleIcon aria-hidden="true" />
          <AlertTitle>Edit conflict detected (409)</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <span>
              Another user updated this task to <strong>v{conflictTask.version}</strong> (
              {COLUMN_META[conflictTask.status].label}, &ldquo;{conflictTask.title}&rdquo;).
            </span>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setConflictTask(null);
                  onUpdated(conflictTask);
                }}
              >
                Load latest version
              </Button>
              <Button
                type="button"
                size="sm"
                variant="destructive"
                disabled={updateMutation.isPending}
                onClick={() =>
                  void form.handleSubmit((values) =>
                    updateMutation.mutate({ values, version: conflictTask.version }),
                  )()
                }
              >
                Overwrite with my edits
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}

      {saveError && (
        <Alert variant="destructive">
          <AlertCircleIcon aria-hidden="true" />
          <AlertTitle>Save failed</AlertTitle>
          <AlertDescription>{saveError}</AlertDescription>
        </Alert>
      )}

      {saveNotice && (
        <Alert>
          <CheckCircle2Icon aria-hidden="true" />
          <AlertTitle>Updated</AlertTitle>
          <AlertDescription>{saveNotice}</AlertDescription>
        </Alert>
      )}

      <FieldGroup>
        <Field data-invalid={!!form.formState.errors.title}>
          <FieldLabel htmlFor="drawer-task-title">Title</FieldLabel>
          <Input
            id="drawer-task-title"
            disabled={!canEdit}
            aria-invalid={!!form.formState.errors.title}
            {...form.register("title")}
          />
          <FieldError errors={[form.formState.errors.title]} />
        </Field>

        <Field data-invalid={!!form.formState.errors.description}>
          <FieldLabel htmlFor="drawer-task-description">Description</FieldLabel>
          <Textarea
            id="drawer-task-description"
            rows={4}
            disabled={!canEdit}
            aria-invalid={!!form.formState.errors.description}
            {...form.register("description")}
          />
          <FieldError errors={[form.formState.errors.description]} />
        </Field>

        <div className="grid gap-3 sm:grid-cols-2">
          <Field>
            <FieldLabel htmlFor="drawer-task-status">Status</FieldLabel>
            <Select
                  items={STATUS_SELECT_ITEMS}
              disabled={!canEdit}
              value={statusVal}
              onValueChange={(val) => {
                if (
                  val === "todo" ||
                  val === "in_progress" ||
                  val === "in_review" ||
                  val === "done"
                ) {
                  form.setValue("status", val);
                }
              }}
            >
              <SelectTrigger id="drawer-task-status" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="todo">To Do</SelectItem>
                <SelectItem value="in_progress">In Progress</SelectItem>
                <SelectItem value="in_review">In Review</SelectItem>
                <SelectItem value="done">Done</SelectItem>
              </SelectContent>
            </Select>
          </Field>

          <Field>
            <FieldLabel htmlFor="drawer-task-priority">Priority</FieldLabel>
            <Select
                  items={PRIORITY_SELECT_ITEMS}
              disabled={!canEdit}
              value={priorityVal}
              onValueChange={(val) => {
                const p = val as TaskPriority | null;
                if (p === "low" || p === "medium" || p === "high" || p === "urgent") {
                  form.setValue("priority", p);
                }
              }}
            >
              <SelectTrigger id="drawer-task-priority" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="low">Low</SelectItem>
                <SelectItem value="medium">Medium</SelectItem>
                <SelectItem value="high">High</SelectItem>
                <SelectItem value="urgent">Urgent</SelectItem>
              </SelectContent>
            </Select>
          </Field>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Field>
            <FieldLabel htmlFor="drawer-task-assignee">Assignee</FieldLabel>
            <Select
                  items={[{ value: "unassigned", label: "Unassigned" }, ...members.map((m) => ({ value: m.user_id, label: m.name }))]}
              disabled={!canEdit}
              value={assigneeVal}
              onValueChange={(val) => form.setValue("assignee_id", val ?? "unassigned")}
            >
              <SelectTrigger id="drawer-task-assignee" className="w-full">
                <SelectValue placeholder="Unassigned" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="unassigned">Unassigned</SelectItem>
                {members.map((m) => (
                  <SelectItem key={m.user_id} value={m.user_id}>
                    {m.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>

          <Field>
            <FieldLabel htmlFor="drawer-task-due">Due date</FieldLabel>
            <Input
              id="drawer-task-due"
              type="date"
              disabled={!canEdit}
              {...form.register("due_date")}
            />
          </Field>
        </div>
      </FieldGroup>

      <div className="flex flex-wrap items-center justify-between gap-2">
        {canEdit && (
          <Button type="submit" disabled={updateMutation.isPending}>
            {updateMutation.isPending ? "Saving..." : "Save changes"}
          </Button>
        )}

        {canDelete && (
          <div className="flex items-center gap-2">
            {confirmDelete ? (
              <>
                <Button
                  type="button"
                  size="sm"
                  variant="destructive"
                  disabled={deleteMutation.isPending}
                  onClick={() => deleteMutation.mutate()}
                >
                  {deleteMutation.isPending ? "Deleting..." : "Confirm delete"}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setConfirmDelete(false)}
                >
                  Cancel
                </Button>
              </>
            ) : (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="gap-1.5 text-destructive hover:text-destructive"
                onClick={() => setConfirmDelete(true)}
              >
                <Trash2Icon className="size-4" aria-hidden="true" />
                <span>Delete task</span>
              </Button>
            )}
          </div>
        )}
      </div>
    </form>
  );
}

interface TaskCommentsPanelProps {
  taskId: string;
  projectId: string;
  projectRole: ProjectRole;
}

function TaskCommentsPanel({
  taskId,
  projectId,
  projectRole,
}: TaskCommentsPanelProps) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [newBody, setNewBody] = React.useState("");
  const [commentError, setCommentError] = React.useState<string | null>(null);
  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [editingBody, setEditingBody] = React.useState("");

  const canComment = projectRole !== "viewer";
  const canDeleteAny = projectRole === "owner" || projectRole === "admin";

  const commentsQuery = useInfiniteQuery({
    queryKey: ["task", taskId, "comments"],
    queryFn: ({ pageParam }) => api.comments.list(taskId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
  });

  const createCommentMutation = useMutation({
    mutationFn: (body: string) => api.comments.create(taskId, body),
    onSuccess: () => {
      setNewBody("");
      setCommentError(null);
      void queryClient.invalidateQueries({ queryKey: ["task", taskId, "comments"] });
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
    },
    onError: (err) => {
      setCommentError(err instanceof ApiError ? err.detail : "Could not post comment.");
    },
  });

  const editCommentMutation = useMutation({
    mutationFn: ({ commentId, body }: { commentId: string; body: string }) =>
      api.comments.update(commentId, body),
    onSuccess: () => {
      setEditingId(null);
      setEditingBody("");
      setCommentError(null);
      void queryClient.invalidateQueries({ queryKey: ["task", taskId, "comments"] });
    },
    onError: (err) => {
      setCommentError(err instanceof ApiError ? err.detail : "Could not update comment.");
    },
  });

  const deleteCommentMutation = useMutation({
    mutationFn: (commentId: string) => api.comments.remove(commentId),
    onSuccess: () => {
      setCommentError(null);
      void queryClient.invalidateQueries({ queryKey: ["task", taskId, "comments"] });
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
    },
    onError: (err) => {
      setCommentError(err instanceof ApiError ? err.detail : "Could not delete comment.");
    },
  });

  const comments: Comment[] = commentsQuery.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="flex flex-col gap-4">
      <h3 className="text-sm font-semibold">Comments ({comments.length})</h3>

      {commentError && (
        <Alert variant="destructive">
          <AlertCircleIcon aria-hidden="true" />
          <AlertTitle>Comment error</AlertTitle>
          <AlertDescription>{commentError}</AlertDescription>
        </Alert>
      )}

      {canComment && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const trimmed = newBody.trim();
            if (!trimmed) return;
            createCommentMutation.mutate(trimmed);
          }}
          className="flex flex-col gap-2"
        >
          <Textarea
            rows={2}
            placeholder="Write a comment..."
            aria-label="New comment"
            value={newBody}
            onChange={(e) => setNewBody(e.target.value)}
          />
          <div className="flex justify-end">
            <Button
              type="submit"
              size="sm"
              disabled={!newBody.trim() || createCommentMutation.isPending}
            >
              {createCommentMutation.isPending ? "Posting..." : "Post comment"}
            </Button>
          </div>
        </form>
      )}

      {commentsQuery.isLoading ? (
        <Skeleton className="h-24 w-full rounded-lg" />
      ) : comments.length === 0 ? (
        <p className="text-xs text-muted-foreground">No comments yet.</p>
      ) : (
        <div className="flex flex-col gap-3">
          {comments.map((comment) => {
            const isAuthor = comment.author_id === user?.id;
            const allowEdit = canComment && isAuthor;
            const allowDelete = (canComment && isAuthor) || canDeleteAny;

            return (
              <div
                key={comment.id}
                className="flex flex-col gap-2 rounded-lg border border-border bg-muted/30 p-3 text-sm"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Avatar size="sm">
                      <AvatarFallback>
                        {getInitials(comment.author_name ?? "Former user")}
                      </AvatarFallback>
                    </Avatar>
                    <span className="text-xs font-medium">
                      {comment.author_name ?? "Former member"}
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {new Date(comment.created_at).toLocaleString()}
                      {comment.edited_at ? " (edited)" : ""}
                    </span>
                  </div>

                  <div className="flex items-center gap-1">
                    {allowEdit && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        aria-label="Edit comment"
                        onClick={() => {
                          setEditingId(comment.id);
                          setEditingBody(comment.body);
                        }}
                      >
                        <Edit2Icon className="size-3.5" aria-hidden="true" />
                      </Button>
                    )}
                    {allowDelete && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        aria-label="Delete comment"
                        disabled={deleteCommentMutation.isPending}
                        onClick={() => deleteCommentMutation.mutate(comment.id)}
                      >
                        <Trash2Icon className="size-3.5 text-destructive" aria-hidden="true" />
                      </Button>
                    )}
                  </div>
                </div>

                {editingId === comment.id ? (
                  <div className="flex flex-col gap-2">
                    <Textarea
                      rows={2}
                      value={editingBody}
                      onChange={(e) => setEditingBody(e.target.value)}
                    />
                    <div className="flex justify-end gap-2">
                      <Button
                        type="button"
                        size="xs"
                        variant="outline"
                        onClick={() => setEditingId(null)}
                      >
                        Cancel
                      </Button>
                      <Button
                        type="button"
                        size="xs"
                        disabled={!editingBody.trim() || editCommentMutation.isPending}
                        onClick={() =>
                          editCommentMutation.mutate({
                            commentId: comment.id,
                            body: editingBody.trim(),
                          })
                        }
                      >
                        Save
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p className="whitespace-pre-wrap text-sm">{comment.body}</p>
                )}
              </div>
            );
          })}

          {commentsQuery.hasNextPage && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={commentsQuery.isFetchingNextPage}
              onClick={() => void commentsQuery.fetchNextPage()}
            >
              {commentsQuery.isFetchingNextPage ? "Loading..." : "Load earlier comments"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

interface TaskDetailDrawerProps {
  projectId: string;
  taskId: string | null;
  projectRole: ProjectRole;
  members: Member[];
  initialTask?: Task;
  onClose: () => void;
}

export function TaskDetailDrawer({
  projectId,
  taskId,
  projectRole,
  members,
  initialTask,
  onClose,
}: TaskDetailDrawerProps) {
  const queryClient = useQueryClient();

  const taskQuery = useQuery({
    queryKey: ["project", projectId, "task", taskId ?? ""],
    queryFn: () => api.tasks.get(projectId, taskId ?? ""),
    enabled: !!taskId && !!projectId,
    initialData: initialTask,
  });

  const task = taskQuery.data;
  const canEdit = projectRole !== "viewer";
  const canDelete = projectRole === "owner" || projectRole === "admin";

  return (
    <Sheet
      open={!!taskId}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose();
      }}
    >
      <SheetContent side="right" className="w-full overflow-y-auto p-5 sm:max-w-xl">
        <SheetHeader className="p-0 pb-3">
          <div className="flex flex-wrap items-center gap-2 pr-8">
            <SheetTitle className="text-lg">
              {task ? task.title : "Task details"}
            </SheetTitle>
            {task && (
              <Badge variant="outline" className="font-mono text-xs">
                v{task.version}
              </Badge>
            )}
          </div>
          <SheetDescription>
            {task
              ? `${COLUMN_META[task.status].label} · Optimistic locking via If-Match`
              : "Loading task metadata and comments..."}
          </SheetDescription>
        </SheetHeader>

        {taskQuery.isLoading && !task ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-32 w-full" />
          </div>
        ) : taskQuery.isError && !task ? (
          <Alert variant="destructive">
            <AlertCircleIcon aria-hidden="true" />
            <AlertTitle>Task unavailable</AlertTitle>
            <AlertDescription>
              {taskQuery.error instanceof ApiError
                ? taskQuery.error.detail
                : "This task could not be loaded or may have been deleted."}
            </AlertDescription>
          </Alert>
        ) : task ? (
          <div className="flex flex-col gap-6 pt-2">
            <TaskEditForm
              key={`${task.id}-${task.version}`}
              projectId={projectId}
              task={task}
              members={members}
              canEdit={canEdit}
              canDelete={canDelete}
              onUpdated={(updated) => {
                queryClient.setQueryData(["project", projectId, "task", task.id], updated);
                void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
              }}
              onDeleted={() => {
                queryClient.removeQueries({ queryKey: ["project", projectId, "task", task.id] });
                void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
                onClose();
              }}
            />

            <Separator />

            <TaskCommentsPanel
              taskId={task.id}
              projectId={projectId}
              projectRole={projectRole}
            />
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
