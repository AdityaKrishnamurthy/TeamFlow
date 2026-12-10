"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { ArrowRightIcon } from "lucide-react";

import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/components/providers/auth-context";
import { ButtonLink } from "@/components/ui/button";
import { cn } from "cn";

const FEATURES = [
  {
    title: "Fractional Kanban order",
    body: "Drag cards smoothly between columns with single-row position updates and keyboard navigation.",
  },
  {
    title: "Optimistic concurrency",
    body: "ETag and If-Match version checks prevent silent overwrites when two teammates edit at once.",
  },
  {
    title: "Role-scoped projects",
    body: "Owner, admin, member, and viewer permissions enforced in one backend authorization layer.",
  },
];

type PreviewCard = { title: string; priority: "High" | "Medium" | "Urgent"; who: string; moving?: boolean };

const PREVIEW: { label: string; dot: string; cards: PreviewCard[] }[] = [
  {
    label: "To Do",
    dot: "bg-muted-foreground/60",
    cards: [
      { title: "Draft onboarding checklist", priority: "Medium", who: "AR" },
      { title: "Review invite email copy", priority: "High", who: "DO" },
    ],
  },
  {
    label: "In Progress",
    dot: "bg-signal",
    cards: [{ title: "Ship board search filters", priority: "Urgent", who: "MK", moving: true }],
  },
  {
    label: "Done",
    dot: "bg-emerald-500",
    cards: [{ title: "Set up project roles", priority: "High", who: "DO" }],
  },
];

const PRIORITY_CHIP: Record<PreviewCard["priority"], string> = {
  Urgent: "border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300",
  High: "border-orange-500/30 bg-orange-500/10 text-orange-700 dark:text-orange-300",
  Medium: "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300",
};

function BoardPreview() {
  return (
    <figure
      className="relative rounded-2xl border border-border bg-card p-3 shadow-[0_24px_48px_-24px_oklch(0.2_0.03_262/0.25)] sm:p-4"
      aria-label="Example of a TeamFlow board with three columns"
    >
      <div className="mb-3 flex items-center justify-between px-1">
        <span className="text-[13px] font-semibold tracking-tight">Product launch</span>
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full rounded-full bg-emerald-500 opacity-60 motion-safe:animate-ping" />
            <span className="relative inline-flex size-2 rounded-full bg-emerald-500" />
          </span>
          Live · 3 viewing
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2" aria-hidden="true">
        {PREVIEW.map((col) => (
          <div key={col.label} className="flex min-h-48 flex-col gap-2 rounded-xl border border-border/70 bg-lane p-2">
            <div className="flex items-center gap-1.5 px-0.5 pt-0.5">
              <span className={cn("size-2 rounded-full", col.dot)} />
              <span className="truncate text-[11px] font-semibold">{col.label}</span>
              <span className="ml-auto text-[11px] text-muted-foreground tabular-nums">{col.cards.length}</span>
            </div>
            {col.cards.map((card) => (
              <div
                key={card.title}
                className={cn(
                  "flex flex-col gap-2 rounded-lg border border-border/80 bg-card p-2 shadow-[0_1px_2px_oklch(0.2_0.02_262/0.06)]",
                  card.moving && "-rotate-1 border-signal/40 shadow-[0_10px_20px_-8px_oklch(0.2_0.03_262/0.3)] ring-2 ring-signal/40",
                )}
              >
                <span className="text-[11px] leading-snug font-medium">{card.title}</span>
                <span className="flex items-center justify-between gap-1">
                  <span className={cn("rounded border px-1 text-[10px] leading-4", PRIORITY_CHIP[card.priority])}>
                    {card.priority}
                  </span>
                  <span className="flex size-5 items-center justify-center rounded-full bg-muted text-[9px] font-semibold text-muted-foreground">
                    {card.who}
                  </span>
                </span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </figure>
  );
}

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
      <section className="mx-auto grid max-w-6xl items-center gap-12 py-8 sm:py-16 lg:grid-cols-[1.05fr_1fr] lg:gap-16">
        <div className="flex flex-col gap-5">
          <h1 className="max-w-xl text-4xl leading-[1.08] font-semibold tracking-[-0.03em] sm:text-5xl">
            Move tasks across the board without stepping on each other&apos;s edits.
          </h1>
          <p className="max-w-lg text-base leading-relaxed text-muted-foreground sm:text-lg">
            TeamFlow gives engineering and product teams scoped project roles, conflict-safe card updates,
            and live WebSocket synchronization powered by Postgres and Redis.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <ButtonLink size="lg"
              className="h-10 px-4 gap-2" href="/register">
                  <span>Create workspace</span>
                  <ArrowRightIcon className="size-4" aria-hidden="true" />
                </ButtonLink>
            <ButtonLink variant="outline" size="lg" className="h-10 px-4" href="/login">Sign in</ButtonLink>
          </div>
        </div>

        <BoardPreview />
      </section>

      <section aria-label="Features" className="mx-auto max-w-6xl pb-16">
        <dl className="grid gap-8 border-t border-border pt-8 sm:grid-cols-3">
          {FEATURES.map((f) => (
            <div key={f.title} className="flex flex-col gap-1.5">
              <dt className="text-sm font-semibold tracking-tight">{f.title}</dt>
              <dd className="text-sm leading-relaxed text-muted-foreground">{f.body}</dd>
            </div>
          ))}
        </dl>
      </section>
    </AppShell>
  );
}
