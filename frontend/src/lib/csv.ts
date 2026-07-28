// Client-side CSV export - no backend endpoint needed, just serializes
// data the page already fetched and triggers a download.

function escapeCsvCell(value: unknown): string {
  const str = value == null ? "" : String(value);
  if (/[",\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function toCsv<T extends object>(rows: T[], columns?: (keyof T)[]): string {
  if (rows.length === 0) return "";
  const keys = columns ?? (Object.keys(rows[0]) as (keyof T)[]);
  const header = keys.map((k) => escapeCsvCell(String(k))).join(",");
  const lines = rows.map((row) => keys.map((k) => escapeCsvCell(row[k as keyof T])).join(","));
  return [header, ...lines].join("\n");
}

export function downloadCsv(filename: string, csv: string): void {
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export function exportToCsv<T extends object>(filename: string, rows: T[], columns?: (keyof T)[]): void {
  downloadCsv(filename, toCsv(rows, columns));
}
