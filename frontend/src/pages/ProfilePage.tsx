import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, AlertCircle, UserCircle, Save } from "lucide-react";

import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { useProfile, useUpdateProfile } from "@/hooks/use-profile";

const profileFormSchema = z.object({
  mobile: z.string().max(30).optional(),
  emergency_contact_name: z.string().max(200).optional(),
  emergency_contact_number: z.string().max(30).optional(),
});

type ProfileFormValues = z.infer<typeof profileFormSchema>;

function ReadOnlyField({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground/70 mb-1">{label}</p>
      <p className="text-sm text-foreground">{value || "—"}</p>
    </div>
  );
}

function SelfServiceForm() {
  const { toast } = useToast();
  const updateMutation = useUpdateProfile();

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<ProfileFormValues>({ resolver: zodResolver(profileFormSchema) });

  const onSubmit = async (values: ProfileFormValues) => {
    const payload = Object.fromEntries(
      Object.entries(values).filter(([, v]) => typeof v === "string" && v.trim().length > 0),
    );
    if (Object.keys(payload).length === 0) {
      toast({ title: "Nothing to save", description: "Fill in at least one field first.", variant: "destructive" });
      return;
    }
    try {
      await updateMutation.mutateAsync(payload);
      toast({ title: "Profile updated" });
    } catch (err) {
      toast({
        title: "Couldn't update your profile",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
      <div>
        <Label htmlFor="mobile">Mobile number</Label>
        <Input id="mobile" className="mt-1.5" placeholder="+1 555 0100" {...register("mobile")} />
        {errors.mobile && <p className="text-xs text-destructive mt-1">{errors.mobile.message}</p>}
      </div>
      <div>
        <Label htmlFor="emergency_contact_name">Emergency contact name</Label>
        <Input id="emergency_contact_name" className="mt-1.5" {...register("emergency_contact_name")} />
      </div>
      <div>
        <Label htmlFor="emergency_contact_number">Emergency contact number</Label>
        <Input id="emergency_contact_number" className="mt-1.5" {...register("emergency_contact_number")} />
      </div>
      <Button type="submit" disabled={updateMutation.isPending} className="w-full">
        {updateMutation.isPending ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Save className="w-4 h-4 mr-2" />}
        Save changes
      </Button>
    </form>
  );
}

export default function ProfilePage() {
  const { data, isLoading, isError } = useProfile();

  return (
    <AppShell>
      <div className="max-w-3xl mx-auto px-6 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground mb-1 flex items-center gap-2">
            <UserCircle className="w-5 h-5 text-primary" />
            Profile
          </h1>
          <p className="text-sm text-muted-foreground">
            Your core details come from Zoho People and are read-only here. Mobile and emergency contact are yours to
            keep current.
          </p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Your Details</CardTitle>
          </CardHeader>
          <CardContent>
            {isLoading && (
              <div className="h-24 flex items-center justify-center text-muted-foreground gap-2">
                <Loader2 className="w-5 h-5 animate-spin" /> Loading your profile…
              </div>
            )}
            {isError && (
              <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
                <AlertCircle className="w-4 h-4 flex-shrink-0" />
                Couldn't load your profile right now.
              </div>
            )}
            {!isLoading && !isError && data && (
              <div className="grid grid-cols-2 gap-4">
                <ReadOnlyField label="Employee ID" value={data.employee_id} />
                <ReadOnlyField label="Name" value={[data.first_name, data.last_name].filter(Boolean).join(" ")} />
                <ReadOnlyField label="Department" value={data.department} />
                <ReadOnlyField label="Designation" value={data.designation} />
                <ReadOnlyField label="Date of joining" value={data.date_of_joining} />
                <ReadOnlyField label="Location" value={data.location} />
                <ReadOnlyField label="Status" value={data.employment_status} />
                <ReadOnlyField label="Email" value={data.email} />
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Update Contact Info</CardTitle>
          </CardHeader>
          <CardContent>
            <SelfServiceForm />
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
