import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, AlertCircle, Plus, Trash2, Settings } from "lucide-react";

import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/hooks/use-toast";
import { useDeleteLeavePolicy, useLeavePolicies, useUpsertLeavePolicy } from "@/hooks/use-leave-policy";

const policySchema = z.object({
  leave_type: z.string().min(1, "Leave type is required"),
  annual_entitlement: z.coerce.number().min(0, "Must be 0 or more"),
  accrual_frequency: z.enum(["monthly", "quarterly", "yearly"]),
  accrual_anchor_day: z.coerce.number().int().min(1).max(28),
});

type PolicyForm = z.infer<typeof policySchema>;

function PolicyFormFields() {
  const { toast } = useToast();
  const upsertMutation = useUpsertLeavePolicy();

  const {
    register,
    handleSubmit,
    reset,
    setValue,
    formState: { errors },
  } = useForm<PolicyForm>({
    resolver: zodResolver(policySchema),
    defaultValues: { accrual_frequency: "monthly", accrual_anchor_day: 1 },
  });

  const onSubmit = async (values: PolicyForm) => {
    try {
      const payload = policySchema.parse(values);
      await upsertMutation.mutateAsync(payload);
      toast({ title: `Saved policy for ${payload.leave_type}` });
      reset({ leave_type: "", annual_entitlement: 0, accrual_frequency: "monthly", accrual_anchor_day: 1 });
    } catch (err) {
      toast({
        title: "Couldn't save that policy",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
      <div>
        <Label htmlFor="leave_type">Leave type</Label>
        <Input id="leave_type" className="mt-1.5" placeholder="e.g. Earned Leave" {...register("leave_type")} />
        {errors.leave_type && <p className="text-xs text-destructive mt-1">{errors.leave_type.message}</p>}
        <p className="text-xs text-muted-foreground/70 mt-1">
          Must match the leave type's exact name in Zoho People for the accrual projection to attach correctly.
        </p>
      </div>

      <div>
        <Label htmlFor="annual_entitlement">Annual entitlement (days/year)</Label>
        <Input id="annual_entitlement" type="number" step="0.5" min="0" className="mt-1.5" {...register("annual_entitlement")} />
        {errors.annual_entitlement && <p className="text-xs text-destructive mt-1">{errors.annual_entitlement.message}</p>}
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <Label htmlFor="accrual_frequency">Accrual frequency</Label>
          <Select onValueChange={(v) => setValue("accrual_frequency", v as PolicyForm["accrual_frequency"])} defaultValue="monthly">
            <SelectTrigger className="mt-1.5">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="monthly">Monthly</SelectItem>
              <SelectItem value="quarterly">Quarterly</SelectItem>
              <SelectItem value="yearly">Yearly</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label htmlFor="accrual_anchor_day">Accrual day of month</Label>
          <Input
            id="accrual_anchor_day"
            type="number"
            min="1"
            max="28"
            className="mt-1.5"
            {...register("accrual_anchor_day")}
          />
          {errors.accrual_anchor_day && <p className="text-xs text-destructive mt-1">{errors.accrual_anchor_day.message}</p>}
        </div>
      </div>

      <Button type="submit" disabled={upsertMutation.isPending} className="w-full">
        {upsertMutation.isPending ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Plus className="w-4 h-4 mr-2" />}
        Save policy
      </Button>
    </form>
  );
}

function PolicyTable() {
  const { data, isLoading, isError } = useLeavePolicies();
  const deleteMutation = useDeleteLeavePolicy();
  const { toast } = useToast();
  const [deleting, setDeleting] = useState<string | null>(null);

  const handleDelete = async (leaveType: string) => {
    setDeleting(leaveType);
    try {
      await deleteMutation.mutateAsync(leaveType);
      toast({ title: `Removed policy for ${leaveType}` });
    } catch (err) {
      toast({
        title: "Couldn't remove that policy",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    } finally {
      setDeleting(null);
    }
  };

  if (isLoading) {
    return (
      <div className="h-32 flex items-center justify-center text-muted-foreground gap-2">
        <Loader2 className="w-5 h-5 animate-spin" /> Loading policies…
      </div>
    );
  }
  if (isError) {
    return (
      <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
        <AlertCircle className="w-4 h-4 flex-shrink-0" />
        Couldn't load the leave policy right now.
      </div>
    );
  }

  const policies = data?.policies ?? [];
  if (policies.length === 0) {
    return <p className="text-sm text-muted-foreground py-6 text-center">No leave policies configured yet.</p>;
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Leave type</TableHead>
          <TableHead>Entitlement</TableHead>
          <TableHead>Accrual</TableHead>
          <TableHead>Next accrual</TableHead>
          <TableHead className="text-right">Action</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {policies.map((p) => (
          <TableRow key={p.leave_type}>
            <TableCell className="font-medium">{p.leave_type}</TableCell>
            <TableCell>{p.annual_entitlement}/year</TableCell>
            <TableCell className="capitalize">{p.accrual_frequency} (day {p.accrual_anchor_day})</TableCell>
            <TableCell>
              {p.projection
                ? `+${p.projection.accrual_amount} on ${p.projection.next_accrual_date} (${p.projection.days_until}d)`
                : "—"}
            </TableCell>
            <TableCell className="text-right">
              <Button
                variant="ghost"
                size="sm"
                disabled={deleting === p.leave_type}
                onClick={() => handleDelete(p.leave_type)}
              >
                {deleting === p.leave_type ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export default function PolicySettingsPage() {
  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground mb-1 flex items-center gap-2">
            <Settings className="w-5 h-5 text-primary" />
            Leave Policy Settings
          </h1>
          <p className="text-sm text-muted-foreground">
            Configure annual entitlements and accrual schedules per leave type — this is what powers the "how many
            leaves do I get" and "when's my next accrual" answers across chat and the dashboard.
          </p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Add or Update a Policy</CardTitle>
          </CardHeader>
          <CardContent>
            <PolicyFormFields />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Configured Policies</CardTitle>
          </CardHeader>
          <CardContent>
            <PolicyTable />
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
