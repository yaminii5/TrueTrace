import { ApiProblemError } from "./errors";

export interface FormFeedback {
  banner: string;
  fields: Record<string, string>;
}

export function extractProblemFeedback(
  err: unknown,
  fallbackMessage = "Unable to complete request. Please try again.",
): FormFeedback {
  if (err instanceof ApiProblemError) {
    const fields: Record<string, string> = {};
    for (const item of err.problem.errors ?? []) {
      if (item.field) {
        fields[item.field] = item.message;
      }
    }
    return {
      banner: err.message || fallbackMessage,
      fields,
    };
  }
  if (err instanceof Error && err.message) {
    return { banner: err.message, fields: {} };
  }
  return { banner: fallbackMessage, fields: {} };
}
