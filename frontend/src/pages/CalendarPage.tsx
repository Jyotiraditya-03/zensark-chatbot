import { Loader2, AlertCircle, CalendarDays, Users } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/hooks/use-auth";
import { holidayDate, holidayName, useHolidays } from "@/hooks/use-holidays";
import { useAdminLeaveCalendar } from "@/hooks/use-admin-hr";

function HolidaysTab() {
  const { data, isLoading, isError } = useHolidays();
  const holidays = data?.holidays ?? [];

  if (isLoading) {
    return (
      <div className="h-40 flex items-center justify-center text-muted-foreground gap-2">
        <Loader2 className="w-5 h-5 animate-spin" /> Loading holidays…
      </div>
    );
  }
  if (isError) {
    return (
      <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
        <AlertCircle className="w-4 h-4 flex-shrink-0" />
        Couldn't load the holiday calendar right now.
      </div>
    );
  }
  if (holidays.length === 0) {
    return <p className="text-sm text-muted-foreground py-6 text-center">No holidays listed for this year yet.</p>;
  }

  return (
    <div className="space-y-2">
      {holidays.map((h, i) => (
        <div
          key={i}
          className="flex items-center justify-between p-3 rounded-xl border border-border/40 bg-white/[0.02]"
        >
          <div className="flex items-center gap-2.5">
            <CalendarDays className="w-4 h-4 text-primary/70" />
            <span className="text-sm font-medium text-foreground">{holidayName(h)}</span>
          </div>
          <span className="text-xs text-muted-foreground">{holidayDate(h) ?? "—"}</span>
        </div>
      ))}
    </div>
  );
}

function TeamCalendarTab() {
  const { data, isLoading, isError } = useAdminLeaveCalendar();
  const whoIsOut = data?.who_is_out ?? [];

  if (isLoading) {
    return (
      <div className="h-40 flex items-center justify-center text-muted-foreground gap-2">
        <Loader2 className="w-5 h-5 animate-spin" /> Loading the team calendar…
      </div>
    );
  }
  if (isError) {
    return (
      <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
        <AlertCircle className="w-4 h-4 flex-shrink-0" />
        Couldn't load the team calendar right now.
      </div>
    );
  }
  if (whoIsOut.length === 0) {
    return <p className="text-sm text-muted-foreground py-6 text-center">No one on the team has approved leave in the next 14 days.</p>;
  }

  return (
    <div className="space-y-2">
      {whoIsOut.map((r, i) => (
        <div key={i} className="flex items-center justify-between p-3 rounded-xl border border-border/40 bg-white/[0.02]">
          <div className="flex items-center gap-2.5">
            <Users className="w-4 h-4 text-primary/70" />
            <span className="text-sm font-medium text-foreground">{r.employee_name ?? "Unknown"}</span>
          </div>
          <span className="text-xs text-muted-foreground">
            {r.from_date} to {r.to_date}
          </span>
        </div>
      ))}
    </div>
  );
}

export default function CalendarPage() {
  const { isAdmin } = useAuth();

  return (
    <AppShell>
      <div className="max-w-3xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-display font-bold text-foreground mb-1">Calendar</h1>
        <p className="text-sm text-muted-foreground mb-8">Company holidays{isAdmin ? " and who's out on the team" : ""}.</p>

        <Card>
          <CardContent className="pt-6">
            <Tabs defaultValue="holidays">
              <TabsList>
                <TabsTrigger value="holidays">Holidays</TabsTrigger>
                {isAdmin && <TabsTrigger value="team">Team Calendar</TabsTrigger>}
              </TabsList>
              <TabsContent value="holidays">
                <HolidaysTab />
              </TabsContent>
              {isAdmin && (
                <TabsContent value="team">
                  <TeamCalendarTab />
                </TabsContent>
              )}
            </Tabs>
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
