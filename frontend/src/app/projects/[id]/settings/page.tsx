import { Suspense } from "react";
import type { Metadata } from "next";

import { ProjectSettingsView } from "@/components/projects/project-settings-view";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = {
  title: "Project settings",
};

export default function ProjectSettingsPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-4xl p-6">
          <Skeleton className="h-72 w-full rounded-xl" />
        </div>
      }
    >
      <ProjectSettingsView />
    </Suspense>
  );
}
