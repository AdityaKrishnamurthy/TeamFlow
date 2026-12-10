"use client";

import * as React from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircleIcon } from "lucide-react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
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
import { Textarea } from "@/components/ui/textarea";
import { PRIORITY_SELECT_ITEMS, STATUS_SELECT_ITEMS } from "@/lib/board/board-state";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { Member, TaskPriority, TaskStatus } from "@/lib/api/types";

const createTaskSchema = z.object({
  title: z
    .string()
    .trim()
    .min(1, "Task title is required.")
    .max(200, "Title must be at most 200 characters."),
  description: z.string().max(10000, "Description is too long.").optional(),
  status: z.enum(["todo", "in_progress", "in_review", "done"]),
  priority: z.enum(["low", "medium", "high", "urgent"]),
  assignee_id: z.string().optional(),
  due_date: z.string().optional(),
});

type CreateTaskValues = z.infer<typeof createTaskSchema>;

interface CreateTaskDialogProps {
  projectId: string;
  members: Member[];
  open: boolean;
  initialStatus: TaskStatus;
  onOpenChange: (open: boolean) => void;
}

export function CreateTaskDialog({
  projectId,
  members,
  open,
  initialStatus,
  onOpenChange,
}: CreateTaskDialogProps) {
  const queryClient = useQueryClient();

  const {
    register,
    control,
    setValue,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<CreateTaskValues>({
    resolver: zodResolver(createTaskSchema),
    defaultValues: {
      title: "",
      description: "",
      status: initialStatus,
      priority: "medium",
      assignee_id: "unassigned",
      due_date: "",
    },
  });

  React.useEffect(() => {
    if (open) {
      setValue("status", initialStatus);
    }
  }, [open, initialStatus, setValue]);

  const statusValue = useWatch({ control, name: "status" });
  const priorityValue = useWatch({ control, name: "priority" });
  const assigneeValue = useWatch({ control, name: "assignee_id" });

  const createMutation = useMutation({
    mutationFn: (values: CreateTaskValues) =>
      api.tasks.create(projectId, {
        title: values.title,
        description: values.description?.trim() ? values.description.trim() : null,
        status: values.status,
        priority: values.priority,
        assignee_id:
          values.assignee_id && values.assignee_id !== "unassigned"
            ? values.assignee_id
            : null,
        due_date: values.due_date ? new Date(values.due_date).toISOString() : null,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["project", projectId, "tasks"] });
      reset({
        title: "",
        description: "",
        status: initialStatus,
        priority: "medium",
        assignee_id: "unassigned",
        due_date: "",
      });
      onOpenChange(false);
    },
  });

  const errorMessage =
    createMutation.error instanceof ApiError
      ? createMutation.error.detail
      : createMutation.error
        ? "Could not create task. Please try again."
        : null;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next);
        if (!next) {
          createMutation.reset();
        }
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>New task</DialogTitle>
          <DialogDescription>
            Add a work item to the board. Shortcut: press <kbd className="rounded bg-muted px-1">c</kbd>{" "}
            from anywhere on the board.
          </DialogDescription>
        </DialogHeader>

        <form
          onSubmit={handleSubmit((values) => createMutation.mutate(values))}
          noValidate
          className="flex flex-col gap-4"
        >
          {errorMessage && (
            <Alert variant="destructive">
              <AlertCircleIcon aria-hidden="true" />
              <AlertTitle>Task creation failed</AlertTitle>
              <AlertDescription>{errorMessage}</AlertDescription>
            </Alert>
          )}

          <FieldGroup>
            <Field data-invalid={!!errors.title}>
              <FieldLabel htmlFor="task-create-title">Title</FieldLabel>
              <Input
                id="task-create-title"
                placeholder="Implement refresh token rotation"
                aria-invalid={!!errors.title}
                {...register("title")}
              />
              <FieldError errors={[errors.title]} />
            </Field>

            <Field data-invalid={!!errors.description}>
              <FieldLabel htmlFor="task-create-description">Description</FieldLabel>
              <Textarea
                id="task-create-description"
                rows={3}
                placeholder="Acceptance criteria, context, or links..."
                aria-invalid={!!errors.description}
                {...register("description")}
              />
              <FieldError errors={[errors.description]} />
            </Field>

            <div className="grid gap-3 sm:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="task-create-status">Column</FieldLabel>
                <Select
                  items={STATUS_SELECT_ITEMS}
                  value={statusValue}
                  onValueChange={(val) => {
                    if (
                      val === "todo" ||
                      val === "in_progress" ||
                      val === "in_review" ||
                      val === "done"
                    ) {
                      setValue("status", val);
                    }
                  }}
                >
                  <SelectTrigger id="task-create-status" className="w-full">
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
                <FieldLabel htmlFor="task-create-priority">Priority</FieldLabel>
                <Select
                  items={PRIORITY_SELECT_ITEMS}
                  value={priorityValue}
                  onValueChange={(val) => {
                    const p = val as TaskPriority | null;
                    if (p === "low" || p === "medium" || p === "high" || p === "urgent") {
                      setValue("priority", p);
                    }
                  }}
                >
                  <SelectTrigger id="task-create-priority" className="w-full">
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
                <FieldLabel htmlFor="task-create-assignee">Assignee</FieldLabel>
                <Select
                  items={[{ value: "unassigned", label: "Unassigned" }, ...members.map((m) => ({ value: m.user_id, label: m.name }))]}
                  value={assigneeValue ?? "unassigned"}
                  onValueChange={(val) => setValue("assignee_id", val ?? "unassigned")}
                >
                  <SelectTrigger id="task-create-assignee" className="w-full">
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
                <FieldLabel htmlFor="task-create-due">Due date</FieldLabel>
                <Input id="task-create-due" type="date" {...register("due_date")} />
              </Field>
            </div>
          </FieldGroup>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={createMutation.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Creating..." : "Create task"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
