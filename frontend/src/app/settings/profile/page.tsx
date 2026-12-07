"use client";

import * as React from "react";
import Link from "next/link";
import { zodResolver } from "@hookform/resolvers/zod";
import { AlertCircleIcon, ArrowLeftIcon, CheckCircle2Icon } from "lucide-react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { RequireAuth } from "@/components/auth/require-auth";
import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/components/providers/auth-context";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";

const profileSchema = z.object({
  name: z.string().trim().min(1, "Name is required.").max(120, "Name is too long."),
});

const passwordSchema = z.object({
  current_password: z.string().min(1, "Current password is required."),
  new_password: z.string().min(8, "New password must be at least 8 characters."),
});

type ProfileValues = z.infer<typeof profileSchema>;
type PasswordValues = z.infer<typeof passwordSchema>;

function ProfileSettingsContent() {
  const { user, setUser } = useAuth();
  const [profileMsg, setProfileMsg] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );
  const [pwMsg, setPwMsg] = React.useState<{ type: "ok" | "err"; text: string } | null>(null);

  const profileForm = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    values: { name: user?.name ?? "" },
  });

  const passwordForm = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    defaultValues: { current_password: "", new_password: "" },
  });

  async function onSaveProfile(values: ProfileValues) {
    setProfileMsg(null);
    try {
      const updated = await api.users.updateMe(values.name);
      setUser(updated);
      setProfileMsg({ type: "ok", text: "Profile name updated." });
    } catch (err) {
      setProfileMsg({
        type: "err",
        text: err instanceof ApiError ? err.detail : "Failed to update profile.",
      });
    }
  }

  async function onChangePassword(values: PasswordValues) {
    setPwMsg(null);
    try {
      await api.users.changePassword(values);
      passwordForm.reset();
      setPwMsg({
        type: "ok",
        text: "Password updated. Other active sessions have been signed out.",
      });
    } catch (err) {
      setPwMsg({
        type: "err",
        text: err instanceof ApiError ? err.detail : "Failed to update password.",
      });
    }
  }

  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6">
      <div className="flex items-center gap-3">
        <Button
          variant="ghost"
          size="sm"
          render={
            <Link href="/projects" className="gap-1.5">
              <ArrowLeftIcon className="size-4" aria-hidden="true" />
              <span>Back to projects</span>
            </Link>
          }
        />
      </div>

      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Profile settings</h1>
        <p className="text-sm text-muted-foreground">
          Manage your display name and account security credentials.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Profile details</CardTitle>
          <CardDescription>Signed in as {user?.email}</CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={profileForm.handleSubmit(onSaveProfile)}
            noValidate
            className="flex flex-col gap-4"
          >
            {profileMsg && (
              <Alert variant={profileMsg.type === "err" ? "destructive" : "default"}>
                {profileMsg.type === "err" ? (
                  <AlertCircleIcon aria-hidden="true" />
                ) : (
                  <CheckCircle2Icon aria-hidden="true" />
                )}
                <AlertTitle>{profileMsg.type === "err" ? "Error" : "Saved"}</AlertTitle>
                <AlertDescription>{profileMsg.text}</AlertDescription>
              </Alert>
            )}

            <FieldGroup>
              <Field data-invalid={!!profileForm.formState.errors.name}>
                <FieldLabel htmlFor="profile-name">Display name</FieldLabel>
                <Input
                  id="profile-name"
                  type="text"
                  aria-invalid={!!profileForm.formState.errors.name}
                  {...profileForm.register("name")}
                />
                <FieldError errors={[profileForm.formState.errors.name]} />
              </Field>
            </FieldGroup>

            <div>
              <Button type="submit" disabled={profileForm.formState.isSubmitting}>
                {profileForm.formState.isSubmitting ? "Saving..." : "Save changes"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Change password</CardTitle>
          <CardDescription>
            Updating your password revokes all existing refresh token sessions.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={passwordForm.handleSubmit(onChangePassword)}
            noValidate
            className="flex flex-col gap-4"
          >
            {pwMsg && (
              <Alert variant={pwMsg.type === "err" ? "destructive" : "default"}>
                {pwMsg.type === "err" ? (
                  <AlertCircleIcon aria-hidden="true" />
                ) : (
                  <CheckCircle2Icon aria-hidden="true" />
                )}
                <AlertTitle>{pwMsg.type === "err" ? "Error" : "Password changed"}</AlertTitle>
                <AlertDescription>{pwMsg.text}</AlertDescription>
              </Alert>
            )}

            <FieldGroup>
              <Field data-invalid={!!passwordForm.formState.errors.current_password}>
                <FieldLabel htmlFor="current-password">Current password</FieldLabel>
                <Input
                  id="current-password"
                  type="password"
                  autoComplete="current-password"
                  aria-invalid={!!passwordForm.formState.errors.current_password}
                  {...passwordForm.register("current_password")}
                />
                <FieldError errors={[passwordForm.formState.errors.current_password]} />
              </Field>

              <Field data-invalid={!!passwordForm.formState.errors.new_password}>
                <FieldLabel htmlFor="new-password">New password</FieldLabel>
                <Input
                  id="new-password"
                  type="password"
                  autoComplete="new-password"
                  aria-invalid={!!passwordForm.formState.errors.new_password}
                  {...passwordForm.register("new_password")}
                />
                <FieldError errors={[passwordForm.formState.errors.new_password]} />
              </Field>
            </FieldGroup>

            <div>
              <Button type="submit" disabled={passwordForm.formState.isSubmitting}>
                {passwordForm.formState.isSubmitting ? "Updating..." : "Update password"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}

export default function ProfileSettingsPage() {
  return (
    <AppShell>
      <RequireAuth>
        <ProfileSettingsContent />
      </RequireAuth>
    </AppShell>
  );
}
