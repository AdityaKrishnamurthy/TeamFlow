import type { Metadata } from "next";

import { RegisterForm } from "@/components/auth/register-form";
import { AppShell } from "@/components/layout/app-shell";

export const metadata: Metadata = {
  title: "Create account",
};

export default function RegisterPage() {
  return (
    <AppShell>
      <div className="flex min-h-[calc(100vh-10rem)] items-center justify-center py-6">
        <RegisterForm />
      </div>
    </AppShell>
  );
}
