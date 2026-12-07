import type { components } from "./schema";

export type Schemas = components["schemas"];

export type User = Schemas["UserResponse"];
export type AuthResponse = Schemas["AuthResponse"];
export type Project = Schemas["ProjectResponse"];
export type ProjectRole = Schemas["ProjectRole"];
export type ProjectCreateRequest = Schemas["ProjectCreateRequest"];
export type ProjectUpdateRequest = Schemas["ProjectUpdateRequest"];
export type Member = Schemas["MemberResponse"];
export type MemberRoleUpdateRequest = Schemas["MemberRoleUpdateRequest"];
export type Invitation = Schemas["InvitationResponse"];
export type InvitationCreateRequest = Schemas["InvitationCreateRequest"];
export type InvitationPreview = Schemas["InvitationPreviewResponse"];
export type Task = Schemas["TaskResponse"];
export type TaskCreateRequest = Schemas["TaskCreateRequest"];
export type TaskUpdateRequest = Schemas["TaskUpdateRequest"];
export type TaskMoveRequest = Schemas["TaskMoveRequest"];
export type TaskPage = Schemas["TaskPageResponse"];
export type TaskStatus = Schemas["TaskStatus"];
export type TaskPriority = Schemas["TaskPriority"];
export type Comment = Schemas["CommentResponse"];
export type CommentPage = Schemas["CommentPageResponse"];
export type ActivityLog = Schemas["ActivityLogResponse"];
export type ActivityPage = Schemas["ActivityPageResponse"];
export type PresenceUser = Schemas["PresenceUser"];
export type PresenceResponse = Schemas["PresenceResponse"];

export interface ProblemDetail {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  instance?: string;
  request_id?: string;
  errors?: Array<{
    loc?: Array<string | number>;
    msg?: string;
    type?: string;
  }>;
  current?: unknown;
}
