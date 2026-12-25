"use client";

import * as React from "react";
import { usePathname, useRouter } from "next/navigation";

import { useAuth } from "@/components/providers/auth-context";
import { Button, ButtonLink } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const { user, isLoading, sessionError, retrySession } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  React.useEffect(() => {
    if (!isLoading && !user && !sessionError) {
      const nextParam = pathname ? `?next=${encodeURIComponent(pathname)}` : "";
      router.replace(`/login${nextParam}`);
    }
  }, [isLoading, user, sessionError, pathname, router]);

  if (sessionError && !user && !isLoading) {
    const nextParam = pathname ? `?next=${encodeURIComponent(pathname)}` : "";
    return (
      <div className="mx-auto flex max-w-md flex-col items-start gap-4 px-4 py-16">
        <div className="w-full rounded-xl border bg-card p-6 shadow-xs">
          <h1 className="text-lg font-semibold">Reconnecting to TeamFlow</h1>
          <p className="mt-2 text-sm text-muted-foreground">{sessionError}</p>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button type="button" onClick={() => void retrySession()}>
              Retry connection
            </Button>
            <ButtonLink variant="outline" href={`/login${nextParam}`}>
              Sign in instead
            </ButtonLink>
          </div>
        </div>
      </div>
    );
  }

  if (isLoading || !user) {
    return (
      <div className="mx-auto flex max-w-5xl flex-col gap-4 px-4 py-8">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-32 w-full rounded-xl" />
      </div>
    );
  }

  return <>{children}</>;
}
