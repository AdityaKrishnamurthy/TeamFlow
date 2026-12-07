import { Suspense } from "react";
import type { Metadata } from "next";

import { LoginForm } from "@/components/auth/login-form";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = {
  title: "Sign in",
};

export default function LoginPage() {
  return (
    <AppShell>
      <div className="flex min-h-[calc(100vh-10rem)] items-center justify-center py-6">
        <Suspense fallback={<Skeleton className="h-80 w-full max-w-md rounded-xl" />}>
          <LoginForm />
        </Suspense>
      </div>
    </AppShell>
  );
}
