import type { CellValue } from "./schema";

const ISO_MONTH_START = /^(\d{4})-(\d{2})-01T00:00:00(\.0+)?$/;

/**
 * Display a cell without losing precision.
 *
 * Numbers are formatted with separators. Strings are shown exactly as received,
 * because a numeric string might be a money value ("1234.50") or a text code
 * ("2025"). Reformatting strings would corrupt one of those.
 *
 * Timestamps that fall on the first of a month are shown as YYYY-MM, since the
 * server sends month buckets as full timestamps.
 */
export function formatCell(value: CellValue): string {
  if (value === null) return "NULL";
  if (typeof value === "number")
    return value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  if (typeof value === "string") {
    const month = ISO_MONTH_START.exec(value);
    if (month) return `${month[1]}-${month[2]}`;
  }
  return String(value);
}

export function isNumericLike(value: CellValue): boolean {
  return (
    typeof value === "number" ||
    (typeof value === "string" && /^-?\d+(\.\d+)?$/.test(value))
  );
}