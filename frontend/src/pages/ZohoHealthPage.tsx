import { Loader2, AlertCircle, CheckCircle2, XCircle, RefreshCw, Plug } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useZohoConnectionHealth } from "@/hooks/use-zoho-health";

export default function ZohoHealthPage() {
  const { data, isLoading, isError, isFetching, refetch } = useZohoConnectionHealth();

  return (
    <AppShell>
      <div className="max-w-4xl mx-auto px-6 py-8 space-y-8">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-display font-bold text-foreground mb-1 flex items-center gap-2">
              <Plug className="w-5 h-5 text-primary" />
              Zoho Connection Health
            </h1>
            <p className="text-sm text-muted-foreground">
              Whether the shared Zoho connection is alive, and the most recent Zoho API error - the fastest way to
              tell a real outage apart from the known OAuth-scope gap.
            </p>
          </div>
          <Button size="sm" variant="outline" onClick={() => refetch()} disabled={isFetching}>
            <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${isFetching ? "animate-spin" : ""}`} />
            Check again
          </Button>
        </div>

        {isLoading && (
          <div className="h-40 flex items-center justify-center text-muted-foreground gap-2">
            <Loader2 className="w-5 h-5 animate-spin" /> Checking the Zoho connection…
          </div>
        )}

        {isError && (
          <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            Couldn't reach this app's own backend to check Zoho's connection status.
          </div>
        )}

        {!isLoading && !isError && data && (
          <>
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Admin Connection</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {!data.admin_connection_configured ? (
                  <Badge variant="destructive" className="gap-1.5">
                    <XCircle className="w-3.5 h-3.5" /> Not configured
                  </Badge>
                ) : data.admin_connection_alive ? (
                  <Badge variant="success" className="gap-1.5">
                    <CheckCircle2 className="w-3.5 h-3.5" /> Connected
                  </Badge>
                ) : (
                  <Badge variant="destructive" className="gap-1.5">
                    <XCircle className="w-3.5 h-3.5" /> Connection failed
                  </Badge>
                )}
                {data.admin_connection_error && (
                  <p className="text-xs text-muted-foreground font-mono bg-muted/30 rounded-lg p-3 break-words">
                    {data.admin_connection_error}
                  </p>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Last Zoho API Error</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {data.last_zoho_api_error ? (
                  <>
                    <div className="flex items-center gap-2">
                      <Badge variant="warning">Since {new Date(data.last_zoho_api_error.at).toLocaleString()}</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground font-mono bg-muted/30 rounded-lg p-3 break-words">
                      {data.last_zoho_api_error.message}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      If this mentions an OAuth scope, the shared refresh token likely predates a scope change and
                      needs to be regenerated - see the Troubleshooting section in{" "}
                      <code className="text-xs">docs/ZOHO_ADMIN_TOKEN_SETUP.md</code>.
                    </p>
                  </>
                ) : (
                  <p className="text-sm text-muted-foreground">No Zoho API errors recorded since this server last started.</p>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Configured Scopes</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  {data.configured_scopes.map((scope) => (
                    <Badge key={scope} variant="outline" className="font-mono">
                      {scope}
                    </Badge>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">{data.configured_scopes_note}</p>
              </CardContent>
            </Card>
          </>
        )}
      </div>
    </AppShell>
  );
}
