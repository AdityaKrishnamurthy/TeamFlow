"use client";

import * as React from "react";
import Link from "next/link";
import { KanbanIcon, LogOutIcon, MoonIcon, SettingsIcon, SunIcon } from "lucide-react";

import { useAuth } from "@/components/providers/auth-context";
import { useTheme } from "@/components/providers/theme-provider";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button, ButtonLink } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { getInitials } from "@/lib/navigation";

interface AppShellProps {
  children: React.ReactNode;
  headerLeft?: React.ReactNode;
  headerRight?: React.ReactNode;
  fullWidth?: boolean;
}

export function AppShell({
  children,
  headerLeft,
  headerRight,
  fullWidth = false,
}: AppShellProps) {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-primary focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-30 border-b border-border bg-background/95 backdrop-blur-xs">
        <div
          className={
            fullWidth
              ? "flex h-14 items-center justify-between gap-2 px-3 sm:px-6"
              : "mx-auto flex h-14 max-w-7xl items-center justify-between gap-2 px-3 sm:px-6"
          }
        >
          <div className="flex min-w-0 items-center gap-3">
            <Link
              href={user ? "/projects" : "/"}
              className="-ml-1.5 flex shrink-0 items-center gap-2 rounded-md px-1.5 py-1 text-sm font-semibold tracking-tight hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
            >
              <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
                <KanbanIcon className="size-4" aria-hidden="true" />
              </span>
              <span>TeamFlow</span>
            </Link>
            {headerLeft}
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {headerRight}

            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {theme === "dark" ? (
                <SunIcon className="size-4" aria-hidden="true" />
              ) : (
                <MoonIcon className="size-4" aria-hidden="true" />
              )}
            </Button>

            {user ? (
              <DropdownMenu>
                <DropdownMenuTrigger
                  render={
                    <Button
                      type="button"
                      variant="ghost"
                      className="h-9 gap-2 px-2"
                      aria-label="Account menu"
                    >
                      <Avatar size="sm">
                        <AvatarFallback>{getInitials(user.name)}</AvatarFallback>
                      </Avatar>
                      <span className="hidden max-w-28 truncate text-sm font-medium sm:inline">
                        {user.name}
                      </span>
                    </Button>
                  }
                />
                <DropdownMenuContent align="end" className="w-56">
                  <DropdownMenuGroup>
                  <DropdownMenuLabel className="font-normal">
                    <div className="flex flex-col gap-0.5">
                      <span className="truncate text-sm font-medium text-foreground">
                        {user.name}
                      </span>
                      <span className="truncate text-xs text-muted-foreground">
                        {user.email}
                      </span>
                    </div>
                  </DropdownMenuLabel>
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    render={
                      <Link href="/settings/profile" className="flex w-full items-center gap-2">
                        <SettingsIcon className="size-4" aria-hidden="true" />
                        <span>Profile settings</span>
                      </Link>
                    }
                  />
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    variant="destructive"
                    onClick={() => {
                      void logout();
                    }}
                  >
                    <LogOutIcon className="size-4" aria-hidden="true" />
                    <span>Sign out</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : (
              <nav className="flex items-center gap-1.5" aria-label="Authentication">
                <ButtonLink variant="ghost"
                  size="sm" href="/login">Sign in</ButtonLink>
                <ButtonLink size="sm" href="/register">Get started</ButtonLink>
              </nav>
            )}
          </div>
        </div>
      </header>

      <main
        id="main-content"
        className={
          fullWidth
            ? "flex-1 px-3 py-4 sm:px-6"
            : "mx-auto w-full max-w-7xl flex-1 px-3 py-6 sm:px-6"
        }
      >
        {children}
      </main>
    </div>
  );
}
