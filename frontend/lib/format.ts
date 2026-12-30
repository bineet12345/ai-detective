const indian = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export const rupees = (n: number) => `₹${indian.format(n)}`;
export const lakh = (n: number) => `₹${(n / 100_000).toFixed(n < 1_000_000 ? 1 : 0)} lakh`;
export const percent = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(1)}%`;
export const caseName = (id: string) => `Case ${Number(id.split("_")[1])}`;
export const shortDate = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
export const columnName = (c: string) => c.replaceAll("_", " ").replace(/ pct$/, " %");

export function cell(value: string | number | null) {
  if (value === null) return "none";
  const text = String(value);
  if (/^\d{4}-\d\d-\d\d(T00:00:00)?$/.test(text)) return shortDate(text.slice(0, 10));
  if (/^-?\d+(\.\d+)?$/.test(text)) return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(Number(text));
  return text;
}
export const isNumeric = (value: string | number | null) => value !== null && /^-?\d+(\.\d+)?$/.test(String(value));
