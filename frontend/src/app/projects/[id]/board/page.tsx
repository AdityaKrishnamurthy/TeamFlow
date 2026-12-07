import { Suspense } from "react";
import type { Metadata } from "next";

import { ProjectBoardView } from "@/components/board/project-board-view";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = {
  title: "Board",
};

export default function ProjectBoardPage() {
  return (
    <Suspense
      fallback={
        <div className="p-6">
          <Skeleton className="h-96 w-full rounded-xl" />
        </div>
      }
    >
      <ProjectBoardView />
    </Suspense>
  );
}
