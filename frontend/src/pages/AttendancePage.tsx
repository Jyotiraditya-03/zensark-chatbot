import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, AlertCircle, Send } from "lucide-react";

import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/hooks/use-toast";
import { useAttendance, useRegularizeAttendance } from "@/hooks/use-attendance";

const regularizeSchema = z.object({
  date: z.string().min(1, "Date is required"),
  check_in: z.string().min(1, "Check-in time is required"),
  check_out: z.string().min(1, "Check-out time is required"),
  reason: z.string().max(1000).optional(),
});

type RegularizeForm = z.infer<typeof regularizeSchema>;

function RegularizeFields() {
  const { toast } = useToast();
  const regularizeMutation = useRegularizeAttendance();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<RegularizeForm>({ resolver: zodResolver(regularizeSchema) });

  const onSubmit = async (values: RegularizeForm) => {
    try {
      const payload = regularizeSchema.parse(values);
      await regularizeMutation.mutateAsync({ ...payload, reason: payload.reason ?? "" });
      toast({ title: "Regularization request submitted" });
      reset();
    } catch (err) {
      toast({
        title: "Couldn't submit that request",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
      <div>
        <Label htmlFor="date">Date</Label>
        <Input id="date" type="date" className="mt-1.5" {...register("date")} />
        {errors.date && <p className="text-xs text-destructive mt-1">{errors.date.message}</p>}
      </div>
      <div className="grid grid-cols-2 gap-4">
        <div>
          <Label htmlFor="check_in">Check-in</Label>
          <Input id="check_in" type="time" className="mt-1.5" {...register("check_in")} />
          {errors.check_in && <p className="text-xs text-destructive mt-1">{errors.check_in.message}</p>}
        </div>
        <div>
          <Label htmlFor="check_out">Check-out</Label>
          <Input id="check_out" type="time" className="mt-1.5" {...register("check_out")} />
          {errors.check_out && <p className="text-xs text-destructive mt-1">{errors.check_out.message}</p>}
        </div>
      </div>
      <div>
        <Label htmlFor="reason">Reason (optional)</Label>
        <Textarea id="reason" className="mt-1.5" rows={3} placeholder="e.g. forgot to check in" {...register("reason")} />
      </div>
      <Button type="submit" disabled={regularizeMutation.isPending} className="w-full">
        {regularizeMutation.isPending ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Send className="w-4 h-4 mr-2" />}
        Submit request
      </Button>
    </form>
  );
}

function AttendanceHistory() {
  const { data, isLoading, isError } = useAttendance();
  const records = data?.attendance ?? [];

  if (isLoading) {
    return (
      <div className="h-32 flex items-center justify-center text-muted-foreground gap-2">
        <Loader2 className="w-5 h-5 animate-spin" /> Loading your attendance…
      </div>
    );
  }
  if (isError) {
    return (
      <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
        <AlertCircle className="w-4 h-4 flex-shrink-0" />
        Couldn't load your attendance right now.
      </div>
    );
  }
  if (records.length === 0) {
    return <p className="text-sm text-muted-foreground py-6 text-center">No attendance records in the last 30 days.</p>;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Date</TableHead>
          <TableHead>Check-in</TableHead>
          <TableHead>Check-out</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {records.map((r, i) => (
          <TableRow key={r.record_id ?? i}>
            <TableCell className="font-medium">{r.date ?? "—"}</TableCell>
            <TableCell>{r.check_in ?? "—"}</TableCell>
            <TableCell>{r.check_out ?? "—"}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export default function AttendancePage() {
  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground mb-1">Attendance</h1>
          <p className="text-sm text-muted-foreground">Your check-in history, and a way to fix a missed entry.</p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Request a Correction</CardTitle>
          </CardHeader>
          <CardContent>
            <RegularizeFields />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Last 30 Days</CardTitle>
          </CardHeader>
          <CardContent>
            <AttendanceHistory />
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
