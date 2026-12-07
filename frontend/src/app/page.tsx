import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export default function Home() {
  return (
    <main className="flex flex-1 items-center justify-center p-6">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>TeamFlow</CardTitle>
          <CardDescription>
            Multi-tenant project tracker with live Kanban boards.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <p className="text-sm text-muted-foreground">
            Workspace foundation ready. Authentication and project views will be
            connected in upcoming milestones.
          </p>
          <Button type="button" disabled>
            Board coming soon
          </Button>
        </CardContent>
      </Card>
    </main>
  );
}
