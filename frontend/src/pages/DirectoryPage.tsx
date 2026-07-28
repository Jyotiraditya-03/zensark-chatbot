import { useMemo, useState } from "react";
import { Loader2, AlertCircle, Search, Mail, Download } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { useDirectory } from "@/hooks/use-directory";
import { exportToCsv } from "@/lib/csv";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return parts
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

export default function DirectoryPage() {
  const { data, isLoading, isError } = useDirectory();
  const [query, setQuery] = useState("");

  const entries = data?.directory ?? [];
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter(
      (e) =>
        e.name.toLowerCase().includes(q) ||
        e.email.toLowerCase().includes(q) ||
        (e.department ?? "").toLowerCase().includes(q) ||
        (e.designation ?? "").toLowerCase().includes(q),
    );
  }, [entries, query]);

  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8">
        <div className="flex items-center justify-between mb-1">
          <h1 className="text-2xl font-display font-bold text-foreground">Directory</h1>
          {entries.length > 0 && (
            <Button size="sm" variant="outline" onClick={() => exportToCsv("directory.csv", filtered)}>
              <Download className="w-3.5 h-3.5 mr-1.5" />
              Export CSV
            </Button>
          )}
        </div>
        <p className="text-sm text-muted-foreground mb-6">Find a colleague across the company.</p>

        <div className="relative mb-6">
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by name, department, or designation…"
            className="pl-9"
          />
        </div>

        {isLoading && (
          <div className="h-40 flex items-center justify-center text-muted-foreground gap-2">
            <Loader2 className="w-5 h-5 animate-spin" /> Loading the directory…
          </div>
        )}

        {isError && (
          <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            Couldn't load the directory right now.
          </div>
        )}

        {!isLoading && !isError && filtered.length === 0 && (
          <p className="text-sm text-muted-foreground py-10 text-center">
            {entries.length === 0 ? "The directory hasn't synced yet." : "No matches."}
          </p>
        )}

        {!isLoading && !isError && filtered.length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {filtered.map((e) => (
              <div
                key={e.email}
                className="flex items-center gap-3 p-3.5 rounded-2xl border border-border/40 bg-white/[0.02] hover:bg-white/[0.04] transition-colors"
              >
                <Avatar>
                  <AvatarFallback>{initials(e.name)}</AvatarFallback>
                </Avatar>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-foreground truncate">{e.name}</p>
                  <p className="text-xs text-muted-foreground truncate">
                    {[e.designation, e.department].filter(Boolean).join(" · ") || "—"}
                  </p>
                </div>
                <a
                  href={`mailto:${e.email}`}
                  className="w-8 h-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-primary hover:bg-primary/10 transition-all flex-shrink-0"
                  title={e.email}
                >
                  <Mail className="w-3.5 h-3.5" />
                </a>
              </div>
            ))}
          </div>
        )}
      </div>
    </AppShell>
  );
}
