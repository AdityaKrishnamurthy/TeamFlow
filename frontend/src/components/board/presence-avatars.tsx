"use client";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import type { PresenceUser } from "@/lib/api/types";
import type { RealtimeStatus } from "@/hooks/use-project-realtime";
import { getInitials } from "@/lib/navigation";
import { cn } from "cn";

const STATUS_META: Record<
  RealtimeStatus,
  { label: string; dotClass: string }
> = {
  connected: { label: "Live", dotClass: "bg-emerald-500" },
  connecting: { label: "Connecting", dotClass: "bg-amber-500 animate-pulse" },
  reconnecting: { label: "Reconnecting", dotClass: "bg-amber-500 animate-pulse" },
};

export function PresenceAvatars({
  users,
  status,
}: {
  users: PresenceUser[];
  status: RealtimeStatus;
}) {
  const statusInfo = STATUS_META[status];
  const visible = users.slice(0, 4);
  const overflow = Math.max(0, users.length - visible.length);
  const namesSummary =
    users.length > 0
      ? `Online now: ${users.map((u) => u.name).join(", ")}`
      : "No active viewers";

  return (
    <div
      className="flex items-center gap-2 rounded-lg border border-border bg-card px-2.5 py-1"
      aria-label={namesSummary}
      title={namesSummary}
    >
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <span className={cn("size-2 rounded-full", statusInfo.dotClass)} aria-hidden="true" />
        <span>{statusInfo.label}</span>
      </div>

      {users.length > 0 && (
        <div className="flex items-center -space-x-1.5 pl-1">
          {visible.map((member) => (
            <Avatar
              key={member.user_id}
              size="sm"
              className="ring-2 ring-background"
              title={member.name}
            >
              <AvatarFallback>{getInitials(member.name)}</AvatarFallback>
            </Avatar>
          ))}
          {overflow > 0 && (
            <span className="flex size-6 items-center justify-center rounded-full bg-muted text-[11px] font-medium text-muted-foreground ring-2 ring-background">
              +{overflow}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
