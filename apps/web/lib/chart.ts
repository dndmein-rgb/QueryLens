import { z } from "zod";

export const ChartPayloadSchema = z.object({
  type: z.enum(["bar", "line", "pie"]),
  title: z.string(),
  x_key: z.string(),
  y_keys: z.array(z.string()).min(1),
  data: z.array(z.record(z.string(), z.union([z.string(), z.number(), z.null()]))),
});
export type ChartPayload = z.infer<typeof ChartPayloadSchema>;