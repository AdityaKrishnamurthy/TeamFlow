"use client";

import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";

import { apiClient, getWebSocketUrl } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { PresenceUser, Task, TaskPage } from "@/lib/api/types";
import {
  applyRealtimePresenceEvent,
  applyRealtimeTaskEvent,
  type BoardRealtimeEvent,
} from "@/lib/board/board-state";

export type RealtimeStatus = "connecting" | "connected" | "reconnecting";

export function useProjectRealtime({
  projectId,
  enabled,
}: {
  projectId: string;
  enabled: boolean;
}) {
  const queryClient = useQueryClient();
  const [status, setStatus] = React.useState<RealtimeStatus>("connecting");
  const [onlineUsers, setOnlineUsers] = React.useState<PresenceUser[]>([]);

  React.useEffect(() => {
    if (!enabled || !projectId) {
      return;
    }

    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    async function connect() {
      if (cancelled) return;
      setStatus(attempt === 0 ? "connecting" : "reconnecting");

      let token = apiClient.getAccessToken();
      if (!token) {
        token = await apiClient.refreshAccessToken();
      }
      if (!token || cancelled) return;

      try {
        const presenceRes = await api.presence.list(projectId);
        if (!cancelled) {
          setOnlineUsers(presenceRes.users);
        }
      } catch {
        // Presence list failure will still resolve via WS presence frames
      }

      if (cancelled) return;
      const socketUrl = getWebSocketUrl(`/projects/${projectId}/ws`, token);
      ws = new WebSocket(socketUrl);

      ws.onopen = () => {
        if (cancelled) {
          ws?.close();
          return;
        }
        attempt = 0;
        setStatus("connected");
      };

      ws.onmessage = (messageEvent) => {
        if (cancelled || typeof messageEvent.data !== "string") return;
        let parsed: BoardRealtimeEvent;
        try {
          parsed = JSON.parse(messageEvent.data) as BoardRealtimeEvent;
        } catch {
          return;
        }

        if (parsed.type === "ping") {
          if (ws?.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "pong" }));
          }
          return;
        }

        if (parsed.type === "presence") {
          setOnlineUsers((prev) => applyRealtimePresenceEvent(prev, parsed) ?? prev);
          return;
        }

        if (
          parsed.type === "task.created" ||
          parsed.type === "task.updated" ||
          parsed.type === "task.moved" ||
          parsed.type === "task.deleted"
        ) {
          queryClient.setQueriesData<TaskPage>(
            { queryKey: ["project", projectId, "tasks"] },
            (old) => {
              if (!old) return old;
              return {
                ...old,
                items: applyRealtimeTaskEvent(old.items, parsed),
              };
            },
          );

          const taskData = parsed.data as { id?: string } | undefined;
          if (taskData?.id) {
            if (parsed.type === "task.deleted") {
              queryClient.removeQueries({
                queryKey: ["project", projectId, "task", taskData.id],
              });
            } else {
              const incoming = parsed.data as Task;
              queryClient.setQueryData<Task>(
                ["project", projectId, "task", taskData.id],
                (existing) => {
                  if (!existing || incoming.version > existing.version) {
                    return incoming;
                  }
                  return existing;
                },
              );
            }
          }
          return;
        }

        if (
          parsed.type === "comment.created" ||
          parsed.type === "comment.updated" ||
          parsed.type === "comment.deleted"
        ) {
          const commentData = parsed.data as { task_id?: string } | undefined;
          if (commentData?.task_id) {
            void queryClient.invalidateQueries({
              queryKey: ["task", commentData.task_id, "comments"],
            });
            void queryClient.invalidateQueries({
              queryKey: ["project", projectId, "tasks"],
            });
          }
        }
      };

      ws.onclose = () => {
        ws = null;
        if (cancelled) return;
        attempt += 1;
        setStatus("reconnecting");
        const delayMs = Math.min(1000 * 2 ** Math.min(attempt - 1, 4), 15_000);
        reconnectTimer = setTimeout(() => {
          void (async () => {
            if (attempt >= 2) {
              await apiClient.refreshAccessToken();
            }
            await connect();
          })();
        }, delayMs);
      };

      ws.onerror = () => {
        ws?.close();
      };
    }

    void connect();

    return () => {
      cancelled = true;
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
      }
      if (ws) {
        ws.close(1000);
      }
    };
  }, [projectId, enabled, queryClient]);

  return { status, onlineUsers };
}
