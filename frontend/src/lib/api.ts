import type { DecisionOutput, EvaluationSummary, HumanReviewItem } from "@/lib/types";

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
    throw new Error(`API error ${response.status} on ${path}`);
  }
  return (await response.json()) as T;
}

export async function checkHealth(): Promise<{ status: string; service: string; version: string }> {
  return fetchJson("/health");
}

export async function listClaims(): Promise<{ items: Array<Record<string, unknown>>; status: string }> {
  return fetchJson("/api/v1/claims");
}

export async function evaluateClaim(claimId: string): Promise<DecisionOutput | Record<string, unknown>> {
  return fetchJson(`/api/v1/claims/${encodeURIComponent(claimId)}/evaluate`, {
    method: "POST",
  });
}

export async function listReviews(): Promise<{ items: HumanReviewItem[]; status: string }> {
  return fetchJson("/api/v1/reviews");
}

export async function getMetrics(): Promise<{ report: EvaluationSummary | null; status: string }> {
  return fetchJson("/api/v1/metrics");
}
