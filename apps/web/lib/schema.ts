import { z } from "zod";
import { ChartPayloadSchema } from "./chart";

// Decimal and date values arrive as strings, so the cell union covers the wire format.
export const CellSchema = z.union([
  z.string(),
  z.number(),
  z.boolean(),
  z.null(),
]);
export type CellValue = z.infer<typeof CellSchema>;

export const JoinSchema = z.object({
  left: z.string(),
  right: z.string(),
  confidence: z.enum(["declared", "uncertain"]),
  reason: z.string(),
});
export type Join = z.infer<typeof JoinSchema>;

export const AttemptSchema = z.object({
  number: z.number(),
  error_category: z.string().nullable(),
  tokens: z.number(),
  rule: z.string().nullable().optional(),
});
export type Attempt = z.infer<typeof AttemptSchema>;

export const AnalysisSchema = z.object({
  kind: z.enum(["compare", "anomaly"]),
  grounded: z.boolean(),
  summary_source: z.enum([
    "model",
    "deterministic",
    "fallback_unverified",
    "fallback_provider",
    "fallback_empty",
  ]),
  totals: z.record(z.string(), CellSchema).nullable(),
  anomalies: z.array(z.record(z.string(), CellSchema)),
});
export type Analysis = z.infer<typeof AnalysisSchema>;

export const QueryResponseSchema = z.object({
  session_id: z.string(),
  sql: z.string().nullable(),
  explanation: z.string(),
  assumptions: z.array(z.string()),
  columns: z.array(z.string()),
  rows: z.array(z.array(CellSchema)),
  truncated: z.boolean(),
  error: z.string().nullable(),
  error_category: z.string().nullable(),
  clarification: z.string().nullable(),
  clarification_options: z.array(z.string()),
  tables: z.array(z.string()),
  joins: z.array(JoinSchema),
  uncertain_joins: z.array(JoinSchema),
  tokens: z.number(),
  latency_ms: z.number(),
  attempts: z.number(),
  attempt_log: z.array(AttemptSchema).default([]),
  chart: ChartPayloadSchema.nullable().default(null),
  chart_skipped: z.string().nullable().default(null),
  analysis: AnalysisSchema.nullable().default(null),
  data_through: z.string().nullable().default(null),
});
export type QueryResponse = z.infer<typeof QueryResponseSchema>;