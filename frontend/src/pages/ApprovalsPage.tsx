import { useState } from "react";
import { Loader2, AlertCircle, Check, X, ClipboardCheck } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { useApproveLeave, usePendingLeaveRequests, useRejectLeave } from "@/hooks/use-admin-hr";
import type { LeaveRequest } from "@/hooks/use-leave";

function RequestRow({
  request,
  selected,
  onToggleSelected,
}: {
  request: LeaveRequest;
  selected: boolean;
  onToggleSelected: (checked: boolean) => void;
}) {
  const { toast } = useToast();
  const approveMutation = useApproveLeave();
  const rejectMutation = useRejectLeave();
  const [rejectOpen, setRejectOpen] = useState(false);
  const [comment, setComment] = useState("");

  const recordId = request.record_id;

  const handleApprove = async () => {
    if (!recordId) return;
    try {
      await approveMutation.mutateAsync(recordId);
      toast({ title: `Approved ${request.employee_name ?? "employee"}'s request` });
    } catch (err) {
      toast({
        title: "Couldn't approve that request",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  const handleReject = async () => {
    if (!recordId) return;
    try {
      await rejectMutation.mutateAsync({ recordId, comment });
      toast({ title: `Rejected ${request.employee_name ?? "employee"}'s request` });
      setRejectOpen(false);
      setComment("");
    } catch (err) {
      toast({
        title: "Couldn't reject that request",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  return (
    <div className="flex items-center gap-3 p-4 rounded-2xl border border-border/40 bg-white/[0.02]">
      <Checkbox checked={selected} onCheckedChange={(v) => onToggleSelected(v === true)} disabled={!recordId} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-foreground">{request.employee_name ?? "Unknown employee"}</p>
        <p className="text-xs text-muted-foreground mt-0.5">
          {request.leave_type ?? "Leave"} · {request.from_date} to {request.to_date}
        </p>
        {request.reason && <p className="text-xs text-muted-foreground/70 mt-1 italic">"{request.reason}"</p>}
      </div>
      <div className="flex items-center gap-2 flex-shrink-0">
        <Button size="sm" variant="outline" onClick={() => setRejectOpen(true)} disabled={rejectMutation.isPending}>
          <X className="w-3.5 h-3.5 mr-1" /> Reject
        </Button>
        <Button size="sm" onClick={handleApprove} disabled={approveMutation.isPending}>
          {approveMutation.isPending ? <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" /> : <Check className="w-3.5 h-3.5 mr-1" />}
          Approve
        </Button>
      </div>

      <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reject this leave request?</DialogTitle>
            <DialogDescription>
              {request.employee_name ?? "This employee"}'s {request.leave_type ?? "leave"} request ({request.from_date} to{" "}
              {request.to_date}). Add an optional note for them.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Optional reason for the employee…"
            rows={3}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRejectOpen(false)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={handleReject} disabled={rejectMutation.isPending}>
              {rejectMutation.isPending && <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" />}
              Confirm reject
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function BulkActionBar({
  count,
  onApproveAll,
  onRejectAll,
  onClear,
  busy,
}: {
  count: number;
  onApproveAll: () => void;
  onRejectAll: () => void;
  onClear: () => void;
  busy: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-3 p-3 rounded-xl bg-primary/8 border border-primary/20">
      <p className="text-sm text-foreground font-medium">{count} selected</p>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="ghost" onClick={onClear} disabled={busy}>
          Clear
        </Button>
        <Button size="sm" variant="outline" onClick={onRejectAll} disabled={busy}>
          {busy ? <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" /> : <X className="w-3.5 h-3.5 mr-1" />}
          Reject all
        </Button>
        <Button size="sm" onClick={onApproveAll} disabled={busy}>
          {busy ? <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" /> : <Check className="w-3.5 h-3.5 mr-1" />}
          Approve all
        </Button>
      </div>
    </div>
  );
}

export default function ApprovalsPage() {
  const { data, isLoading, isError } = usePendingLeaveRequests();
  const requests = data?.requests ?? [];
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkBusy, setBulkBusy] = useState(false);
  const { toast } = useToast();
  const approveMutation = useApproveLeave();
  const rejectMutation = useRejectLeave();

  const toggle = (recordId: string, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(recordId);
      else next.delete(recordId);
      return next;
    });
  };

  const toggleAll = (checked: boolean) => {
    if (!checked) {
      setSelected(new Set());
      return;
    }
    setSelected(new Set(requests.map((r) => r.record_id).filter((id): id is string => !!id)));
  };

  const clearSelection = () => setSelected(new Set());

  const runBulk = async (action: "approve" | "reject") => {
    setBulkBusy(true);
    const ids = Array.from(selected);
    try {
      const results = await Promise.allSettled(
        ids.map((id) =>
          action === "approve" ? approveMutation.mutateAsync(id) : rejectMutation.mutateAsync({ recordId: id, comment: "" }),
        ),
      );
      const failures = results.filter((r) => r.status === "rejected").length;
      if (failures === 0) {
        toast({ title: `${action === "approve" ? "Approved" : "Rejected"} ${ids.length} request(s)` });
      } else {
        toast({
          title: `${ids.length - failures} succeeded, ${failures} failed`,
          description: "Some requests couldn't be processed — try them individually.",
          variant: "destructive",
        });
      }
      setSelected(new Set());
    } finally {
      setBulkBusy(false);
    }
  };

  const allSelected = requests.length > 0 && selected.size === requests.filter((r) => r.record_id).length;

  return (
    <AppShell>
      <div className="max-w-3xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-display font-bold text-foreground mb-1">Approvals</h1>
        <p className="text-sm text-muted-foreground mb-8">Leave requests awaiting your decision.</p>

        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="text-base flex items-center gap-2">
                <ClipboardCheck className="w-4 h-4 text-primary" />
                Pending Requests {requests.length > 0 && `(${requests.length})`}
              </CardTitle>
              {requests.length > 0 && (
                <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
                  <Checkbox checked={allSelected} onCheckedChange={(v) => toggleAll(v === true)} />
                  Select all
                </label>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {isLoading && (
              <div className="h-32 flex items-center justify-center text-muted-foreground gap-2">
                <Loader2 className="w-5 h-5 animate-spin" /> Loading pending requests…
              </div>
            )}
            {isError && (
              <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
                <AlertCircle className="w-4 h-4 flex-shrink-0" />
                Couldn't load pending requests right now.
              </div>
            )}
            {!isLoading && !isError && requests.length === 0 && (
              <p className="text-sm text-muted-foreground py-6 text-center">Nothing awaiting approval.</p>
            )}

            {selected.size > 0 && (
              <BulkActionBar
                count={selected.size}
                busy={bulkBusy}
                onClear={clearSelection}
                onApproveAll={() => runBulk("approve")}
                onRejectAll={() => runBulk("reject")}
              />
            )}

            {!isLoading &&
              !isError &&
              requests.map((r, i) => (
                <RequestRow
                  key={r.record_id ?? i}
                  request={r}
                  selected={!!r.record_id && selected.has(r.record_id)}
                  onToggleSelected={(checked) => r.record_id && toggle(r.record_id, checked)}
                />
              ))}
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
