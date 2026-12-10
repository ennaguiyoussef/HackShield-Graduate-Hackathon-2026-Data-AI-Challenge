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
      setError(
        err instanceof Error
          ? err.message
          : "Impossible de charger la file de revue humaine."
      );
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
      setError(
        err instanceof Error ? err.message : "Erreur lors de l'alimentation de la file."
      );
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
        final_amount_eur:
          parsedAmount !== null && !Number.isNaN(parsedAmount) ? parsedAmount : null,
      });
      await loadQueue();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Erreur lors de l'enregistrement de la décision."
      );
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-3xl">
            File de revue humaine
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-muted">
            Arbitrage manuel des dossiers incomplets ou présentant des contradictions matérielles.
            Un signal de risque élevé oriente la vérification sans jamais constituer une preuve.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleSeedDemoQueue()}
            className="rounded-md bg-steel px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-steel-hover disabled:opacity-50"
          >
            Charger CLM-SYN-002 et 003
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadQueue()}
            className="inline-flex items-center gap-1.5 rounded-md border border-line bg-sheet px-3 py-2 text-xs font-medium text-ink transition-colors hover:bg-ledger"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Actualiser
          </button>
        </div>
      </div>

      {/* Barre de filtres */}
      <section className="flex flex-wrap items-center gap-3 rounded-md border border-line bg-sheet px-4 py-3 text-xs">
        <label className="flex items-center gap-2 text-ink-muted">
          <span>Statut</span>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-line bg-sheet px-2.5 py-1.5 text-ink"
          >
            <option value="pending">En attente</option>
            <option value="all">Tous les statuts</option>
            <option value="approved">Approuvés</option>
            <option value="rejected">Refusés</option>
            <option value="need_more_docs">Pièces demandées</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-ink-muted">
          <span>File</span>
          <select
            value={queueFilter}
            onChange={(e) =>
              setQueueFilter(e.target.value as "" | "human_review" | "fraud_review")
            }
            className="rounded-md border border-line bg-sheet px-2.5 py-1.5 text-ink"
          >
            <option value="">Toutes les files</option>
            <option value="human_review">Revue pièces (human_review)</option>
            <option value="fraud_review">Revue contradictions (fraud_review)</option>
          </select>
        </label>

        <label className="ml-auto flex items-center gap-2 text-ink-muted">
          <span>Gestionnaire</span>
          <input
            type="text"
            value={reviewerName}
            onChange={(e) => setReviewerName(e.target.value)}
            placeholder="Nom du gestionnaire"
            className="w-48 rounded-md border border-line bg-sheet px-2.5 py-1.5 text-ink"
          />
        </label>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-bordeaux-border bg-bordeaux-soft px-4 py-3 text-sm text-bordeaux"
        >
          {error}
        </div>
      )}

      {/* Liste des dossiers */}
      <div className="space-y-4">
        {reviews.length === 0 ? (
          <div className="rounded-md border border-dashed border-line bg-sheet p-8 text-center">
            <p className="font-serif text-lg text-ink">Aucun dossier dans cette file</p>
            <p className="mt-1 text-sm text-ink-muted">
              Utilisez le bouton « Charger CLM-SYN-002 et 003 » pour alimenter la file de revue.
            </p>
          </div>
        ) : (
          reviews.map((item) => {
            const isFraudQueue = item.queue_type === "fraud_review";
            return (
              <article
                key={item.id}
                className={`rounded-md border border-line border-l-4 bg-sheet p-5 ${
                  isFraudQueue ? "border-l-bordeaux" : "border-l-ochre"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="font-mono text-sm font-semibold text-ink">
                      {item.claim_id}
                    </span>
                    <span
                      className={`rounded border px-2 py-0.5 text-xs font-medium ${
                        isFraudQueue
                          ? "border-bordeaux-border bg-bordeaux-soft text-bordeaux"
                          : "border-ochre-border bg-ochre-soft text-ochre"
                      }`}
                    >
                      {isFraudQueue ? "Revue contradictions" : "Revue pièces"}
                    </span>
                    <span className="rounded bg-ledger px-2 py-0.5 text-xs text-ink-muted">
                      {item.review_status}
                    </span>
                  </div>
                  <div className="tabular-nums text-xs font-medium text-ink-muted">
                    Score de risque : {(item.fraud_score ?? 0).toFixed(2)}
                  </div>
                </div>

                <p className="mt-2.5 max-w-3xl text-sm leading-relaxed text-ink">
                  {item.explanation || item.reviewer_comment}
                </p>

                {item.citations && item.citations.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {item.citations.map((cit) => (
                      <span
                        key={cit}
                        className="rounded border border-verified-border bg-verified-soft px-2 py-0.5 font-mono text-[11px] text-verified"
                      >
                        {cit}
                      </span>
                    ))}
                  </div>
                )}

                {item.review_status === "pending" ? (
                  <div className="mt-4 grid gap-2.5 border-t border-line-soft pt-4 sm:grid-cols-[1fr_160px_auto]">
                    <input
                      type="text"
                      value={comments[item.id] ?? ""}
                      onChange={(e) =>
                        setComments((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      placeholder="Motif de la décision gestionnaire..."
                      className="rounded-md border border-line bg-sheet px-3 py-1.5 text-xs text-ink"
                    />
                    <input
                      type="number"
                      value={amounts[item.id] ?? ""}
                      onChange={(e) =>
                        setAmounts((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      placeholder="Montant retenu (€)"
                      className="tabular-nums rounded-md border border-line bg-sheet px-3 py-1.5 text-xs text-ink"
                    />
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => void handleDecision(item, "approved")}
                        className="inline-flex items-center gap-1.5 rounded-md bg-verified px-3 py-1.5 text-xs font-medium text-white transition-opacity hover:opacity-90"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Approuver
                      </button>
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => void handleDecision(item, "need_more_docs")}
                        className="inline-flex items-center gap-1.5 rounded-md bg-ochre px-3 py-1.5 text-xs font-medium text-white transition-opacity hover:opacity-90"
                      >
                        <FileWarning className="h-3.5 w-3.5" />
                        Demander pièces
                      </button>
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => void handleDecision(item, "rejected")}
                        className="inline-flex items-center gap-1.5 rounded-md bg-bordeaux px-3 py-1.5 text-xs font-medium text-white transition-opacity hover:opacity-90"
                      >
                        <X className="h-3.5 w-3.5" />
                        Refuser
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-3 border-t border-line-soft pt-3 text-xs text-ink-muted">
                    Traité par{" "}
                    <span className="font-semibold text-ink">{item.reviewer_name ?? "—"}</span>,
                    décision{" "}
                    <span className="font-semibold text-ink">{item.final_decision ?? "—"}</span>
                    {item.final_amount_eur !== null ? ` (${item.final_amount_eur} €)` : ""}
                  </div>
                )}
              </article>
            );
          })
        )}
      </div>
    </div>
  );
}