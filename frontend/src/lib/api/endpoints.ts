import { apiClient, type ApiResponse } from "./client";
import type {
  ActivityPage,
  AuthResponse,
  Comment,
  CommentPage,
  Invitation,
  InvitationCreateRequest,
  InvitationPreview,
  Member,
  MemberRoleUpdateRequest,
  PresenceResponse,
  Project,
  ProjectCreateRequest,
  ProjectUpdateRequest,
  Task,
  TaskCreateRequest,
  TaskMoveRequest,
  TaskPage,
  TaskPriority,
  TaskStatus,
  TaskUpdateRequest,
  User,
} from "./types";

export const api = {
  auth: {
    async register(payload: { name: string; email: string; password: string }): Promise<User> {
      const res = await apiClient.request<User>("/auth/register", {
        method: "POST",
        body: payload,
        skipAuth: true,
      });
      return res.data;
    },

    async login(payload: { email: string; password: string }): Promise<AuthResponse> {
      const res = await apiClient.request<AuthResponse>("/auth/login", {
        method: "POST",
        body: payload,
        skipAuth: true,
      });
      apiClient.setAccessToken(res.data.access_token);
      return res.data;
    },

    async refresh(): Promise<AuthResponse> {
      const res = await apiClient.request<AuthResponse>("/auth/refresh", {
        method: "POST",
        skipAuth: true,
        skipAuthRetry: true,
      });
      apiClient.setAccessToken(res.data.access_token);
      return res.data;
    },

    async logout(): Promise<void> {
      try {
        await apiClient.request<void>("/auth/logout", {
          method: "POST",
          skipAuthRetry: true,
        });
      } finally {
        apiClient.setAccessToken(null);
      }
    },
  },

  users: {
    async me(): Promise<User> {
      const res = await apiClient.request<User>("/users/me");
      return res.data;
    },

    async updateMe(name: string): Promise<User> {
      const res = await apiClient.request<User>("/users/me", {
        method: "PATCH",
        body: { name },
      });
      return res.data;
    },

    async changePassword(payload: {
      current_password: string;
      new_password: string;
    }): Promise<void> {
      await apiClient.request<void>("/users/me/password", {
        method: "POST",
        body: payload,
      });
    },
  },

  projects: {
    async list(): Promise<Project[]> {
      const res = await apiClient.request<Project[]>("/projects");
      return res.data;
    },

    async get(projectId: string): Promise<Project> {
      const res = await apiClient.request<Project>(`/projects/${projectId}`);
      return res.data;
    },

    async create(payload: ProjectCreateRequest): Promise<Project> {
      const res = await apiClient.request<Project>("/projects", {
        method: "POST",
        body: payload,
        idempotent: true,
      });
      return res.data;
    },

    async update(projectId: string, payload: ProjectUpdateRequest): Promise<Project> {
      const res = await apiClient.request<Project>(`/projects/${projectId}`, {
        method: "PATCH",
        body: payload,
      });
      return res.data;
    },

    async remove(projectId: string): Promise<void> {
      await apiClient.request<void>(`/projects/${projectId}`, {
        method: "DELETE",
      });
    },

    async listMembers(projectId: string): Promise<Member[]> {
      const res = await apiClient.request<Member[]>(`/projects/${projectId}/members`);
      return res.data;
    },

    async updateMemberRole(
      projectId: string,
      userId: string,
      payload: MemberRoleUpdateRequest,
    ): Promise<Member> {
      const res = await apiClient.request<Member>(
        `/projects/${projectId}/members/${userId}`,
        {
          method: "PATCH",
          body: payload,
        },
      );
      return res.data;
    },

    async removeMember(projectId: string, userId: string): Promise<void> {
      await apiClient.request<void>(`/projects/${projectId}/members/${userId}`, {
        method: "DELETE",
      });
    },

    async leave(projectId: string): Promise<void> {
      await apiClient.request<void>(`/projects/${projectId}/leave`, {
        method: "POST",
      });
    },

    async transferOwnership(projectId: string, newOwnerId: string): Promise<Project> {
      const res = await apiClient.request<Project>(
        `/projects/${projectId}/transfer-ownership`,
        {
          method: "POST",
          body: { new_owner_id: newOwnerId },
        },
      );
      return res.data;
    },
  },

  invitations: {
    async list(projectId: string): Promise<Invitation[]> {
      const res = await apiClient.request<Invitation[]>(`/projects/${projectId}/invitations`);
      return res.data;
    },

    async create(projectId: string, payload: InvitationCreateRequest): Promise<Invitation> {
      const res = await apiClient.request<Invitation>(`/projects/${projectId}/invitations`, {
        method: "POST",
        body: payload,
        idempotent: true,
      });
      return res.data;
    },

    async revoke(projectId: string, invitationId: string): Promise<void> {
      await apiClient.request<void>(`/projects/${projectId}/invitations/${invitationId}`, {
        method: "DELETE",
      });
    },

    async preview(token: string): Promise<InvitationPreview> {
      const res = await apiClient.request<InvitationPreview>(
        `/invitations/${encodeURIComponent(token)}`,
        { skipAuth: true },
      );
      return res.data;
    },

    async accept(token: string): Promise<Project> {
      const res = await apiClient.request<Project>(
        `/invitations/${encodeURIComponent(token)}/accept`,
        { method: "POST" },
      );
      return res.data;
    },
  },

  tasks: {
    async list(
      projectId: string,
      params?: {
        q?: string;
        status?: TaskStatus;
        priority?: TaskPriority;
        assignee_id?: string;
        sort?: "position" | "created_at";
        cursor?: string;
        limit?: number;
      },
    ): Promise<TaskPage> {
      const search = new URLSearchParams();
      if (params?.q) search.set("q", params.q);
      if (params?.status) search.set("status", params.status);
      if (params?.priority) search.set("priority", params.priority);
      if (params?.assignee_id) search.set("assignee_id", params.assignee_id);
      if (params?.sort) search.set("sort", params.sort);
      if (params?.cursor) search.set("cursor", params.cursor);
      if (params?.limit) search.set("limit", String(params.limit));
      const qs = search.toString();
      const res = await apiClient.request<TaskPage>(
        `/projects/${projectId}/tasks${qs ? `?${qs}` : ""}`,
      );
      return res.data;
    },

    async get(projectId: string, taskId: string): Promise<Task> {
      const res = await apiClient.request<Task>(`/projects/${projectId}/tasks/${taskId}`);
      return res.data;
    },

    async create(projectId: string, payload: TaskCreateRequest): Promise<Task> {
      const res = await apiClient.request<Task>(`/projects/${projectId}/tasks`, {
        method: "POST",
        body: payload,
        idempotent: true,
      });
      return res.data;
    },

    async update(
      projectId: string,
      taskId: string,
      version: number,
      payload: TaskUpdateRequest,
    ): Promise<ApiResponse<Task>> {
      return apiClient.request<Task>(`/projects/${projectId}/tasks/${taskId}`, {
        method: "PATCH",
        body: payload,
        headers: { "If-Match": `"${version}"` },
      });
    },

    async move(
      projectId: string,
      taskId: string,
      version: number,
      payload: TaskMoveRequest,
    ): Promise<ApiResponse<Task>> {
      return apiClient.request<Task>(`/projects/${projectId}/tasks/${taskId}/move`, {
        method: "POST",
        body: payload,
        headers: { "If-Match": `"${version}"` },
      });
    },

    async remove(projectId: string, taskId: string): Promise<void> {
      await apiClient.request<void>(`/projects/${projectId}/tasks/${taskId}`, {
        method: "DELETE",
      });
    },
  },

  comments: {
    async list(taskId: string, cursor?: string): Promise<CommentPage> {
      const qs = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
      const res = await apiClient.request<CommentPage>(`/tasks/${taskId}/comments${qs}`);
      return res.data;
    },

    async create(taskId: string, body: string): Promise<Comment> {
      const res = await apiClient.request<Comment>(`/tasks/${taskId}/comments`, {
        method: "POST",
        body: { body },
        idempotent: true,
      });
      return res.data;
    },

    async update(commentId: string, body: string): Promise<Comment> {
      const res = await apiClient.request<Comment>(`/comments/${commentId}`, {
        method: "PATCH",
        body: { body },
      });
      return res.data;
    },

    async remove(commentId: string): Promise<void> {
      await apiClient.request<void>(`/comments/${commentId}`, {
        method: "DELETE",
      });
    },
  },

  activity: {
    async list(projectId: string, cursor?: string): Promise<ActivityPage> {
      const qs = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
      const res = await apiClient.request<ActivityPage>(
        `/projects/${projectId}/activity${qs}`,
      );
      return res.data;
    },
  },

  presence: {
    async list(projectId: string): Promise<PresenceResponse> {
      const res = await apiClient.request<PresenceResponse>(
        `/projects/${projectId}/presence`,
      );
      return res.data;
    },
  },
};
