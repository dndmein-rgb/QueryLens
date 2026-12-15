import type { CellValue } from "./schema";

/**
 * Display a cell without losing precision.
 *
 * Numbers are formatted with separators. Strings are shown exactly as received,
 * because a numeric string might be a money value ("1234.50") or a text code
 * ("2025"). Reformatting strings would corrupt one of those.
 */
export function formatCell(value: CellValue): string {
  if (value === null) return "NULL";
  if (typeof value === "number")
    return value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return String(value);
}

export function isNumericLike(value: CellValue): boolean {
  return (
    typeof value === "number" ||
    (typeof value === "string" && /^-?\d+(\.\d+)?$/.test(value))
  );
}
