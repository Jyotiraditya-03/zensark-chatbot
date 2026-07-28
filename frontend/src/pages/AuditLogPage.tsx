import { Loader2, AlertCircle, ScrollText } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useAuditLog } from "@/hooks/use-audit-log";

const ACTION_LABELS: Record<string, string> = {
  approve_leave: "Approved leave",
  reject_leave: "Rejected leave",
  upsert_leave_policy: "Saved leave policy",
  delete_leave_policy: "Deleted leave policy",
};

function actionVariant(action: string): "success" | "destructive" | "default" {
  if (action.startsWith("approve")) return "success";
  if (action.startsWith("reject") || action.startsWith("delete")) return "destructive";
  return "default";
}

export default function AuditLogPage() {
  const { data, isLoading, isError } = useAuditLog();
  const entries = data?.entries ?? [];

  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-display font-bold text-foreground mb-1 flex items-center gap-2">
          <ScrollText className="w-5 h-5 text-primary" />
          Audit Log
        </h1>
        <p className="text-sm text-muted-foreground mb-8">
          Who approved, rejected, or changed policy — and when. Covers both dashboard actions and chat-driven approvals.
        </p>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Recent Actions</CardTitle>
          </CardHeader>
          <CardContent>
            {isLoading && (
              <div className="h-32 flex items-center justify-center text-muted-foreground gap-2">
                <Loader2 className="w-5 h-5 animate-spin" /> Loading the audit log…
              </div>
            )}
            {isError && (
              <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
                <AlertCircle className="w-4 h-4 flex-shrink-0" />
                Couldn't load the audit log right now.
              </div>
            )}
            {!isLoading && !isError && entries.length === 0 && (
              <p className="text-sm text-muted-foreground py-6 text-center">No admin actions recorded yet.</p>
            )}
            {!isLoading && !isError && entries.length > 0 && (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>When</TableHead>
                    <TableHead>Who</TableHead>
                    <TableHead>Action</TableHead>
                    <TableHead>Target</TableHead>
                    <TableHead>Via</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {entries.map((e) => (
                    <TableRow key={e.id}>
                      <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                        {new Date(e.created_at).toLocaleString()}
                      </TableCell>
                      <TableCell className="text-sm">{e.actor_email}</TableCell>
                      <TableCell>
                        <Badge variant={actionVariant(e.action)}>{ACTION_LABELS[e.action] ?? e.action}</Badge>
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">{e.target ?? "—"}</TableCell>
                      <TableCell className="text-xs text-muted-foreground capitalize">
                        {typeof e.detail?.via === "string" ? e.detail.via : "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
