export interface FieldValidationError {
  field: string;
  message: string;
}

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  code: string;
  detail: string;
  instance: string;
  errors?: FieldValidationError[];
  available?: number;
  missing_count?: number;
  unavailable?: number[];
}

export class ApiProblemError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: ProblemDetails;

  constructor(problem: ProblemDetails) {
    super(problem.detail);
    this.name = "ApiProblemError";
    this.status = problem.status;
    this.code = problem.code;
    this.problem = problem;
  }
}

export async function parseProblemResponse(response: Response): Promise<ApiProblemError> {
  const fallback: ProblemDetails = {
    type: "https://api.productensure.com/problems/internal-error",
    title: response.statusText || "Request failed",
    status: response.status,
    code: "INTERNAL",
    detail: "An unexpected error occurred.",
    instance: response.url,
  };
  try {
    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("json")) {
      const json = (await response.json()) as Partial<ProblemDetails>;
      return new ApiProblemError({
        type: json.type ?? fallback.type,
        title: json.title ?? fallback.title,
        status: json.status ?? response.status,
        code: json.code ?? fallback.code,
        detail: json.detail ?? fallback.detail,
        instance: json.instance ?? fallback.instance,
        errors: json.errors,
        available: json.available,
        missing_count: json.missing_count,
        unavailable: json.unavailable,
      });
    }
  } catch {
    // Ignore non-JSON body parse failures
  }
  return new ApiProblemError(fallback);
}
