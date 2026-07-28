import { useMemo, type ComponentType } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Loader2, AlertCircle, Users, Building2, Download } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useAdminAnalytics } from "@/hooks/use-admin-hr";
import { exportToCsv } from "@/lib/csv";

// This app is dark-mode-only (see index.css - a single --background/--card
// token set, no light variant) - these are the app's own brand hues
// (--primary / --accent) rather than a separate chart palette, one flat
// hue per chart (magnitude comparison, not multi-series identity) per the
// dataviz skill's "sequential = one hue" rule.
const GRID_COLOR = "#1a2235";
const AXIS_COLOR = "#737c91";
const HEADCOUNT_HUE = "#4b8ef0";
const LEAVE_HUE = "#9b79e0";

interface TooltipPayloadEntry {
  value: number;
  name: string;
}

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: TooltipPayloadEntry[]; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border/50 bg-card px-3 py-2 shadow-xl text-xs">
      <p className="font-semibold text-foreground mb-0.5">{label}</p>
      <p className="text-muted-foreground">
        {payload[0].value} {payload[0].name}
      </p>
    </div>
  );
}

function StatTile({ icon: Icon, label, value }: { icon: ComponentType<{ className?: string }>; label: string; value: string | number }) {
  return (
    <Card>
      <CardContent className="pt-6 flex items-center gap-4">
        <div className="w-11 h-11 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center flex-shrink-0">
          <Icon className="w-5 h-5 text-primary" />
        </div>
        <div>
          <p className="text-2xl font-display font-bold text-foreground leading-none">{value}</p>
          <p className="text-xs text-muted-foreground mt-1">{label}</p>
        </div>
      </CardContent>
    </Card>
  );
}

function HorizontalBarCard({
  title,
  data,
  dataKey,
  categoryKey,
  seriesName,
  hue,
  emptyLabel,
}: {
  title: string;
  data: Record<string, string | number>[];
  dataKey: string;
  categoryKey: string;
  seriesName: string;
  hue: string;
  emptyLabel: string;
}) {
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="text-base">{title}</CardTitle>
          {data.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => exportToCsv(`${title.toLowerCase().replace(/\s+/g, "-")}.csv`, data, [categoryKey, dataKey])}
            >
              <Download className="w-3.5 h-3.5 mr-1.5" />
              Export CSV
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {data.length === 0 ? (
          <p className="text-sm text-muted-foreground py-6 text-center">{emptyLabel}</p>
        ) : (
          <>
            <div style={{ height: Math.max(160, data.length * 44) }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data} layout="vertical" margin={{ left: 8, right: 28 }}>
                  <CartesianGrid horizontal={false} stroke={GRID_COLOR} />
                  <XAxis type="number" stroke={AXIS_COLOR} fontSize={11} tickLine={false} axisLine={false} allowDecimals={false} />
                  <YAxis type="category" dataKey={categoryKey} stroke={AXIS_COLOR} fontSize={11} tickLine={false} axisLine={false} width={130} />
                  <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
                  <Bar dataKey={dataKey} name={seriesName} fill={hue} radius={[0, 4, 4, 0]} maxBarSize={22}>
                    <LabelList dataKey={dataKey} position="right" fill="#f0f4fc" fontSize={11} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>

            <details className="mt-4 group">
              <summary className="text-xs text-muted-foreground cursor-pointer hover:text-foreground transition-colors select-none">
                View as table
              </summary>
              <Table className="mt-3">
                <TableHeader>
                  <TableRow>
                    <TableHead className="capitalize">{categoryKey.replace("_", " ")}</TableHead>
                    <TableHead className="text-right capitalize">{seriesName}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((row) => (
                    <TableRow key={String(row[categoryKey])}>
                      <TableCell>{row[categoryKey]}</TableCell>
                      <TableCell className="text-right">{row[dataKey]}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </details>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export default function AnalyticsPage() {
  const { data, isLoading, isError } = useAdminAnalytics();

  const departmentData = useMemo(() => {
    if (!data) return [];
    return Object.entries(data.headcount_by_department)
      .map(([department, count]) => ({ department, count }))
      .sort((a, b) => b.count - a.count);
  }, [data]);

  const leaveTypeData = useMemo(() => {
    if (!data) return [];
    const totals: Record<string, number> = {};
    Object.values(data.leave_by_erecno).forEach((balances) => {
      balances.forEach((b) => {
        if (b.booked == null) return;
        totals[b.leave_type] = (totals[b.leave_type] ?? 0) + b.booked;
      });
    });
    return Object.entries(totals)
      .map(([leave_type, booked]) => ({ leave_type, booked }))
      .sort((a, b) => b.booked - a.booked);
  }, [data]);

  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground mb-1">Analytics</h1>
          <p className="text-sm text-muted-foreground">Org headcount and leave trends at a glance.</p>
        </div>

        {isLoading && (
          <div className="h-40 flex items-center justify-center text-muted-foreground gap-2">
            <Loader2 className="w-5 h-5 animate-spin" /> Loading analytics…
          </div>
        )}

        {isError && (
          <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            Couldn't load HR analytics right now.
          </div>
        )}

        {!isLoading && !isError && data && (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <StatTile icon={Users} label="Total headcount" value={data.headcount_total} />
              <StatTile icon={Building2} label="Departments" value={Object.keys(data.headcount_by_department).length} />
            </div>

            <HorizontalBarCard
              title="Headcount by Department"
              data={departmentData}
              dataKey="count"
              categoryKey="department"
              seriesName="employees"
              hue={HEADCOUNT_HUE}
              emptyLabel="No department data yet."
            />

            <HorizontalBarCard
              title="Leave Days Booked by Type (this year)"
              data={leaveTypeData}
              dataKey="booked"
              categoryKey="leave_type"
              seriesName="days booked"
              hue={LEAVE_HUE}
              emptyLabel="No leave data yet."
            />
          </>
        )}
      </div>
    </AppShell>
  );
}
