"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRightIcon, CheckCircle2Icon, LayersIcon, ShieldCheckIcon, ZapIcon } from "lucide-react";

import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/components/providers/auth-context";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export default function HomePage() {
  const { user, isLoading } = useAuth();
  const router = useRouter();

  React.useEffect(() => {
    if (!isLoading && user) {
      router.replace("/projects");
    }
  }, [isLoading, user, router]);

  return (
    <AppShell>
      <section className="mx-auto flex max-w-4xl flex-col gap-10 py-8 sm:py-16">
        <div className="flex flex-col gap-4">
          <div className="inline-flex w-fit items-center gap-2 rounded-full border border-border bg-muted/50 px-3 py-1 text-xs font-medium text-muted-foreground">
            <ZapIcon className="size-3.5 text-primary" aria-hidden="true" />
            <span>Real-time Kanban workspace</span>
          </div>
          <h1 className="max-w-2xl text-3xl font-semibold tracking-tight sm:text-5xl">
            Move tasks across the board without stepping on each other&apos;s edits.
          </h1>
          <p className="max-w-xl text-base leading-relaxed text-muted-foreground">
            TeamFlow gives engineering and product teams scoped project roles, conflict-safe card updates,
            and live WebSocket synchronization powered by Postgres and Redis.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-2">
            <Button
              size="lg"
              render={
                <Link href="/register" className="gap-2">
                  <span>Create workspace</span>
                  <ArrowRightIcon className="size-4" aria-hidden="true" />
                </Link>
              }
            />
            <Button
              variant="outline"
              size="lg"
              render={<Link href="/login">Sign in</Link>}
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <Card>
            <CardHeader className="gap-2">
              <LayersIcon className="size-5 text-primary" aria-hidden="true" />
              <CardTitle className="text-base">Fractional Kanban order</CardTitle>
              <CardDescription>
                Drag cards smoothly between columns with single-row position updates and keyboard navigation.
              </CardDescription>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="gap-2">
              <CheckCircle2Icon className="size-5 text-primary" aria-hidden="true" />
              <CardTitle className="text-base">Optimistic concurrency</CardTitle>
              <CardDescription>
                ETag and If-Match version checks prevent silent overwrites when two teammates edit at once.
              </CardDescription>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="gap-2">
              <ShieldCheckIcon className="size-5 text-primary" aria-hidden="true" />
              <CardTitle className="text-base">Role-scoped projects</CardTitle>
              <CardDescription>
                Owner, admin, member, and viewer permissions enforced in one backend authorization layer.
              </CardDescription>
            </CardHeader>
          </Card>
        </div>
      </section>
    </AppShell>
  );
}
