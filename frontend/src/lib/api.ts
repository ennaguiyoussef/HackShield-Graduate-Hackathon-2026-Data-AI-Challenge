import type {
  ClaimCatalogItem,
  EvaluationStepResponse,
  HealthResponse,
  HumanReviewItem,
  MetricsResponse,
  PerturbationType,
  ReviewDecisionPayload,
} from "@/lib/types";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });

  if (!response.ok) {
    const body = await response.text();
    throw new Error(`API ${response.status} sur ${path}: ${body.slice(0, 200)}`);
  }
  return (await response.json()) as T;
}

export async function checkHealth(): Promise<HealthResponse> {
  return fetchJson<HealthResponse>("/health");
}

export async function listClaims(): Promise<{ items: ClaimCatalogItem[]; status: string }> {
  return fetchJson<{ items: ClaimCatalogItem[]; status: string }>("/api/v1/claims");
}

export async function evaluateClaim(
  claimId: string,
  perturbation?: PerturbationType | null
): Promise<EvaluationStepResponse> {
  return fetchJson<EvaluationStepResponse>(
    `/api/v1/claims/${encodeURIComponent(claimId)}/evaluate`,
    {
      method: "POST",
      body: JSON.stringify({ perturbation: perturbation ?? null }),
    }
  );
}

export async function listReviews(
  status = "pending",
  queueType?: "human_review" | "fraud_review" | ""
): Promise<{ items: HumanReviewItem[]; status: string }> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (queueType) params.set("queue_type", queueType);
  const qs = params.toString();
  return fetchJson<{ items: HumanReviewItem[]; status: string }>(
    `/api/v1/reviews${qs ? `?${qs}` : ""}`
  );
}

export async function decideReview(
  reviewId: string,
  payload: ReviewDecisionPayload
): Promise<{ item: HumanReviewItem; status: string }> {
  return fetchJson<{ item: HumanReviewItem; status: string }>(
    `/api/v1/reviews/${encodeURIComponent(reviewId)}/decide`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function getMetrics(): Promise<MetricsResponse> {
  return fetchJson<MetricsResponse>("/api/v1/metrics");
}
