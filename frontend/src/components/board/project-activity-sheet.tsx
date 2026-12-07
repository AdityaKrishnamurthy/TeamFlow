"use client";

import * as React from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { HistoryIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api/endpoints";

export function ProjectActivitySheet({ projectId }: { projectId: string }) {
  const [open, setOpen] = React.useState(false);

  const activityQuery = useInfiniteQuery({
    queryKey: ["project", projectId, "activity"],
    queryFn: ({ pageParam }) => api.activity.list(projectId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
    enabled: open && !!projectId,
  });

  const entries = activityQuery.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger
        render={
          <Button type="button" variant="outline" size="sm" className="gap-1.5">
            <HistoryIcon className="size-4" aria-hidden="true" />
            <span>Activity</span>
          </Button>
        }
      />
      <SheetContent side="right" className="w-full overflow-y-auto p-5 sm:max-w-md">
        <SheetHeader className="p-0 pb-3">
          <SheetTitle>Project activity</SheetTitle>
          <SheetDescription>
            Transactional audit trail of tasks, moves, comments, and memberships.
          </SheetDescription>
        </SheetHeader>

        {activityQuery.isLoading ? (
          <div className="flex flex-col gap-2 pt-2">
            <Skeleton className="h-14 w-full rounded-lg" />
            <Skeleton className="h-14 w-full rounded-lg" />
            <Skeleton className="h-14 w-full rounded-lg" />
          </div>
        ) : entries.length === 0 ? (
          <p className="pt-4 text-sm text-muted-foreground">No recorded activity yet.</p>
        ) : (
          <div className="flex flex-col gap-2.5 pt-2">
            {entries.map((entry) => (
              <div
                key={entry.id}
                className="flex flex-col gap-1 rounded-lg border border-border bg-muted/30 p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-foreground">
                    {entry.actor_name ?? "System"}
                  </span>
                  <span className="text-muted-foreground">
                    {new Date(entry.created_at).toLocaleString()}
                  </span>
                </div>
                <p className="text-muted-foreground">
                  <code className="rounded bg-muted px-1 py-0.5 text-[11px] text-foreground">
                    {entry.action}
                  </code>
                  {typeof entry.metadata.title === "string" ? ` · ${entry.metadata.title}` : ""}
                </p>
              </div>
            ))}

            {activityQuery.hasNextPage && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={activityQuery.isFetchingNextPage}
                onClick={() => void activityQuery.fetchNextPage()}
              >
                {activityQuery.isFetchingNextPage ? "Loading..." : "Load older activity"}
              </Button>
            )}
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
