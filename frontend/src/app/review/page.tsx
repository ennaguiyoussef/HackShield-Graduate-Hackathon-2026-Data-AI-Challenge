"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, FileWarning, RefreshCw, X } from "lucide-react";

import { decideReview, evaluateClaim, listReviews } from "@/lib/api";
import type { HumanReviewItem } from "@/lib/types";

export default function HumanReviewPage() {
  const [reviews, setReviews] = useState<HumanReviewItem[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("pending");
  const [queueFilter, setQueueFilter] = useState<"" | "human_review" | "fraud_review">("");
  const [reviewerName, setReviewerName] = useState<string>("Gestionnaire VeriClaim");
  const [comments, setComments] = useState<Record<string, string>>({});
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listReviews(statusFilter, queueFilter);
      setReviews(res.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Impossible de charger la file de revue.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, queueFilter]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const handleSeedDemoQueue = async () => {
    setLoading(true);
    setError(null);
    try {
      await Promise.all([evaluateClaim("CLM-SYN-002"), evaluateClaim("CLM-SYN-003")]);
      await loadQueue();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erreur lors de l'alimentation de la file.");
      setLoading(false);
    }
  };

  const handleDecision = async (
    item: HumanReviewItem,
    reviewStatus: "approved" | "rejected" | "need_more_docs"
  ) => {
    setLoading(true);
    setError(null);
    try {
      const rawAmount = amounts[item.id];
      const parsedAmount = rawAmount ? Number(rawAmount) : null;
      const finalDecision =
        reviewStatus === "approved"
          ? "covered"
          : reviewStatus === "rejected"
            ? "not_covered"
            : "undetermined";

      await decideReview(item.id, {
        review_status: reviewStatus,
        reviewer_name: reviewerName.trim() || "Gestionnaire VeriClaim",
        reviewer_comment: comments[item.id] ?? "",
        final_decision: finalDecision,
        final_amount_eur: parsedAmount !== null && !Number.isNaN(parsedAmount) ? parsedAmount : null,
      });
      await loadQueue();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erreur lors de la validation.");
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-900">
              Portail de revue humaine (HITL)
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              File d&apos;attente des dossiers orientés vers{" "}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">human_review</code>{" "}
              (ex. CLM-SYN-002) ou{" "}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">fraud_review</code>{" "}
              (ex. CLM-SYN-003). Un signal élevé ne constitue jamais une preuve.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={loading}
              onClick={() => void handleSeedDemoQueue()}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              Alimenter avec CLM-SYN-002 &amp; 003
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadQueue()}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Actualiser
            </button>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3 text-xs">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-slate-700"
          >
            <option value="pending">En attente (pending)</option>
            <option value="all">Tous les statuts</option>
            <option value="approved">Approuvés</option>
            <option value="rejected">Refusés</option>
            <option value="need_more_docs">Pièces demandées</option>
          </select>

          <select
            value={queueFilter}
            onChange={(e) =>
              setQueueFilter(e.target.value as "" | "human_review" | "fraud_review")
            }
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-slate-700"
          >
            <option value="">Toutes les files</option>
            <option value="human_review">human_review (pièces)</option>
            <option value="fraud_review">fraud_review (contradictions)</option>
          </select>

          <input
            type="text"
            value={reviewerName}
            onChange={(e) => setReviewerName(e.target.value)}
            placeholder="Nom du gestionnaire"
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-slate-800"
          />
        </div>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        <div className="mt-5 space-y-4">
          {reviews.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-500">
              Aucun dossier dans cette file. Cliquez sur « Alimenter avec CLM-SYN-002 &amp; 003 » pour tester le workflow HITL.
            </div>
          ) : (
            reviews.map((item) => (
              <div
                key={item.id}
                className="rounded-lg border border-slate-200 bg-slate-50 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-bold text-slate-900">{item.claim_id}</span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                        item.queue_type === "fraud_review"
                          ? "bg-red-100 text-red-800"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {item.queue_type}
                    </span>
                    <span className="rounded bg-white px-2 py-0.5 text-xs font-medium text-slate-600">
                      {item.review_status}
                    </span>
                  </div>
                  <div className="text-xs text-slate-600">
                    Score fraude : {(item.fraud_score ?? 0).toFixed(2)}
                  </div>
                </div>

                <p className="mt-2 text-xs text-slate-700">
                  {item.explanation || item.reviewer_comment}
                </p>

                {item.citations && item.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {item.citations.map((cit) => (
                      <span
                        key={cit}
                        className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[11px] text-emerald-900"
                      >
                        {cit}
                      </span>
                    ))}
                  </div>
                )}

                {item.review_status === "pending" ? (
                  <div className="mt-3 grid gap-2 sm:grid-cols-4">
                    <input
                      type="text"
                      value={comments[item.id] ?? ""}
                      onChange={(e) =>
                        setComments((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      placeholder="Note d'examen gestionnaire..."
                      className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs sm:col-span-2"
                    />
                    <input
                      type="number"
                      value={amounts[item.id] ?? ""}
                      onChange={(e) =>
                        setAmounts((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      placeholder="Montant retenu (EUR)"
                      className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                    />
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => void handleDecision(item, "approved")}
                        className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Valider
                      </button>
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => void handleDecision(item, "need_more_docs")}
                        className="inline-flex items-center gap-1 rounded bg-amber-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
                      >
                        <FileWarning className="h-3.5 w-3.5" />
                        Pièces
                      </button>
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => void handleDecision(item, "rejected")}
                        className="inline-flex items-center gap-1 rounded bg-rose-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-rose-700"
                      >
                        <X className="h-3.5 w-3.5" />
                        Refuser
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2 text-xs text-slate-600">
                    Traité par <span className="font-semibold">{item.reviewer_name ?? "—"}</span> ·
                    Décision : <span className="font-semibold">{item.final_decision ?? "—"}</span>
                    {item.final_amount_eur !== null ? ` · ${item.final_amount_eur} EUR` : ""}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  );
}
