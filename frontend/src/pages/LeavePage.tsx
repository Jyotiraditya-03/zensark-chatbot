import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, Send, X, AlertCircle } from "lucide-react";

import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/hooks/use-toast";
import { useApplyLeave, useCancelLeave, useLeaveBalance, useLeaveRequests } from "@/hooks/use-leave";

const applyLeaveSchema = z
  .object({
    leave_type: z.string().min(1, "Select a leave type"),
    from_date: z.string().min(1, "Start date is required"),
    to_date: z.string().min(1, "End date is required"),
    day_type: z.enum(["full", "half"]),
    reason: z.string().max(1000).optional(),
  })
  .refine((data) => data.to_date >= data.from_date, {
    message: "End date can't be before the start date",
    path: ["to_date"],
  });

type ApplyLeaveForm = z.infer<typeof applyLeaveSchema>;

function statusVariant(status: string | null): "default" | "success" | "warning" | "destructive" {
  const s = (status || "").toLowerCase();
  if (s.includes("approve") || s.includes("confirm")) return "success";
  if (s.includes("reject") || s.includes("denied") || s.includes("cancel")) return "destructive";
  if (s.includes("pending") || s.includes("await")) return "warning";
  return "default";
}

function ApplyLeaveFields() {
  const { toast } = useToast();
  const { data: balanceData } = useLeaveBalance();
  const applyMutation = useApplyLeave();

  const leaveTypes = (balanceData?.balances ?? []).map((b) => b.leave_type).filter(Boolean);

  const {
    register,
    handleSubmit,
    reset,
    setValue,
    watch,
    formState: { errors },
  } = useForm<ApplyLeaveForm>({
    resolver: zodResolver(applyLeaveSchema),
    defaultValues: { day_type: "full", reason: "" },
  });

  const onSubmit = async (values: ApplyLeaveForm) => {
    try {
      const payload = applyLeaveSchema.parse(values);
      await applyMutation.mutateAsync({ ...payload, reason: payload.reason ?? "" });
      toast({ title: "Leave request submitted", description: "You'll be notified once it's reviewed." });
      reset({ leave_type: "", from_date: "", to_date: "", day_type: "full", reason: "" });
    } catch (err) {
      toast({
        title: "Couldn't submit your request",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
      <div>
        <Label htmlFor="leave_type">Leave type</Label>
        {leaveTypes.length > 0 ? (
          <Select onValueChange={(v) => setValue("leave_type", v, { shouldValidate: true })} value={watch("leave_type") || undefined}>
            <SelectTrigger className="mt-1.5">
              <SelectValue placeholder="Select a leave type" />
            </SelectTrigger>
            <SelectContent>
              {leaveTypes.map((t) => (
                <SelectItem key={t} value={t}>
                  {t}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <Input id="leave_type" className="mt-1.5" placeholder="e.g. Earned Leave" {...register("leave_type")} />
        )}
        {errors.leave_type && <p className="text-xs text-destructive mt-1">{errors.leave_type.message}</p>}
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <Label htmlFor="from_date">From</Label>
          <Input id="from_date" type="date" className="mt-1.5" {...register("from_date")} />
          {errors.from_date && <p className="text-xs text-destructive mt-1">{errors.from_date.message}</p>}
        </div>
        <div>
          <Label htmlFor="to_date">To</Label>
          <Input id="to_date" type="date" className="mt-1.5" {...register("to_date")} />
          {errors.to_date && <p className="text-xs text-destructive mt-1">{errors.to_date.message}</p>}
        </div>
      </div>

      <div>
        <Label htmlFor="day_type">Duration</Label>
        <Select onValueChange={(v) => setValue("day_type", v as "full" | "half")} defaultValue="full">
          <SelectTrigger className="mt-1.5">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="full">Full day(s)</SelectItem>
            <SelectItem value="half">Half day</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div>
        <Label htmlFor="reason">Reason (optional)</Label>
        <Textarea id="reason" className="mt-1.5" rows={3} placeholder="Let your manager know why" {...register("reason")} />
      </div>

      <Button type="submit" disabled={applyMutation.isPending} className="w-full">
        {applyMutation.isPending ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Send className="w-4 h-4 mr-2" />}
        Submit request
      </Button>
    </form>
  );
}

function RequestsTable() {
  const { data, isLoading, isError } = useLeaveRequests();
  const cancelMutation = useCancelLeave();
  const { toast } = useToast();
  const [cancelling, setCancelling] = useState<string | null>(null);

  const handleCancel = async (recordId: string | null) => {
    if (!recordId) return;
    setCancelling(recordId);
    try {
      await cancelMutation.mutateAsync(recordId);
      toast({ title: "Leave request cancelled" });
    } catch (err) {
      toast({
        title: "Couldn't cancel that request",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    } finally {
      setCancelling(null);
    }
  };

  if (isLoading) {
    return (
      <div className="h-32 flex items-center justify-center text-muted-foreground gap-2">
        <Loader2 className="w-5 h-5 animate-spin" /> Loading your requests…
      </div>
    );
  }

  if (isError) {
    return (
      <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
        <AlertCircle className="w-4 h-4 flex-shrink-0" />
        Couldn't load your leave requests right now.
      </div>
    );
  }

  const requests = data?.requests ?? [];

  if (requests.length === 0) {
    return <p className="text-sm text-muted-foreground py-6 text-center">No leave requests yet.</p>;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Type</TableHead>
          <TableHead>From</TableHead>
          <TableHead>To</TableHead>
          <TableHead>Status</TableHead>
          <TableHead className="text-right">Action</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {requests.map((r, i) => {
          const isPending = (r.status || "").toLowerCase().includes("pending");
          return (
            <TableRow key={r.record_id ?? i}>
              <TableCell className="font-medium">{r.leave_type ?? "—"}</TableCell>
              <TableCell>{r.from_date ?? "—"}</TableCell>
              <TableCell>{r.to_date ?? "—"}</TableCell>
              <TableCell>
                <Badge variant={statusVariant(r.status)}>{r.status ?? "Unknown"}</Badge>
              </TableCell>
              <TableCell className="text-right">
                {isPending && r.record_id && (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={cancelling === r.record_id}
                    onClick={() => handleCancel(r.record_id)}
                  >
                    {cancelling === r.record_id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <X className="w-3.5 h-3.5" />}
                    <span className="ml-1">Cancel</span>
                  </Button>
                )}
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

export default function LeavePage() {
  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground mb-1">Leave</h1>
          <p className="text-sm text-muted-foreground">Apply for time off and track your requests.</p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Apply for Leave</CardTitle>
          </CardHeader>
          <CardContent>
            <ApplyLeaveFields />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Your Requests</CardTitle>
          </CardHeader>
          <CardContent>
            <RequestsTable />
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
