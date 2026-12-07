import { Badge } from "@/components/ui/badge";
import type { ProjectRole } from "@/lib/api/types";

const ROLE_STYLES: Record<ProjectRole, { label: string; className: string }> = {
  owner: {
    label: "Owner",
    className: "bg-primary/15 text-primary border-primary/25",
  },
  admin: {
    label: "Admin",
    className: "bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/25",
  },
  member: {
    label: "Member",
    className: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/25",
  },
  viewer: {
    label: "Viewer",
    className: "bg-muted text-muted-foreground border-border",
  },
};

export function ProjectRoleBadge({ role }: { role: ProjectRole }) {
  const style = ROLE_STYLES[role];
  return (
    <Badge variant="outline" className={style.className}>
      {style.label}
    </Badge>
  );
}
