"use client";

import { useEffect, useState } from "react";

import { getMetrics } from "@/lib/api";
import type { MetricsResponse } from "@/lib/types";

export default function EvaluationPage() {
  const [data, setData] = useState<MetricsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const res = await getMetrics();
        if (active) {
          setData(res);
          setError(null);
        }
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Impossible de charger le rapport d'évaluation Holdout."
          );
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  if (error) {
    return (
      <div
        role="alert"
        className="rounded-md border border-bordeaux-border bg-bordeaux-soft p-5 text-sm text-bordeaux"
      >
        {error}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="rounded-md border border-line bg-sheet p-6 text-sm text-ink-muted">
        Chargement du rapport d&apos;évaluation Holdout...
      </div>
    );
  }

  const { report, live_storage } = data;
  const dr = report.decision_and_routing;
  const fr = report.fraud;
  const ex = report.extraction_and_evidences;
  const op = report.exploitation;

  const kpis = [
    {
      title: `Exactitude Holdout (${dr.total_cases} cas)`,
      value: `${(dr.decision_accuracy * 100).toFixed(2)} %`,
      detail: `Précision automatique : ${(dr.automatic_route_precision * 100).toFixed(1)} %`,
    },
    {
      title: "Taux de citations invalides",
      value: `${(dr.invalid_citation_decision_rate * 100).toFixed(2)} %`,
      detail: `${dr.decisions_without_valid_citation} décision sans citation valide`,
    },
    {
      title: "Score F1 détection fraude",
      value: `${(fr.f1 * 100).toFixed(2)} %`,
      detail: `Seuil calibré ${fr.review_threshold.toFixed(2)}, Précision ${(fr.precision * 100).toFixed(1)} % / Rappel ${(fr.recall * 100).toFixed(1)} %`,
    },
    {
      title: "Latence moyenne / p95",
      value: `${op.avg_latency_ms.toFixed(2)} ms`,
      detail: `p95 à ${op.p95_latency_ms.toFixed(2)} ms, coût local $${op.estimated_cost_usd_per_claim.toFixed(2)}`,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-3xl">
            Évaluation Holdout et robustesse
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-muted">
            Jeu de test disjoint ({report.dataset_protocol.holdout_ids}) séparé des cas de
            développement. Exact match extraction : {(ex.overall_field_exact_match * 100).toFixed(1)} %.
          </p>
        </div>
        <div className="rounded-md border border-line bg-sheet px-3.5 py-2 text-xs text-ink-muted">
          Stockage {live_storage.backend} :{" "}
          <span className="tabular-nums font-semibold text-ink">
            {live_storage.persisted_claims_count}
          </span>{" "}
          dossiers,{" "}
          <span className="tabular-nums font-semibold text-ink">
            {live_storage.pending_reviews_count}
          </span>{" "}
          revues en attente
        </div>
      </div>

      {/* Bandeau KPIs */}
      <section className="grid divide-y divide-line-soft overflow-hidden rounded-md border border-line bg-sheet sm:grid-cols-2 lg:grid-cols-4 lg:divide-x lg:divide-y-0">
        {kpis.map((card) => (
          <div key={card.title} className="p-5">
            <div className="text-xs font-medium text-ink-muted">{card.title}</div>
            <div className="mt-2 font-serif text-3xl font-medium tabular-nums text-ink">
              {card.value}
            </div>
            <div className="mt-1.5 text-xs text-ink-subtle">{card.detail}</div>
          </div>
        ))}
      </section>

      {/* Cas synthétiques + Perturbations */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-md border border-line bg-sheet">
          <div className="border-b border-line-soft px-5 py-3">
            <h2 className="text-sm font-semibold text-ink">
              Cas synthétiques obligatoires (5/5)
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-line-soft bg-ledger text-ink-muted">
                  <th className="px-5 py-2.5 font-medium">Dossier</th>
                  <th className="px-4 py-2.5 font-medium">Décision</th>
                  <th className="px-4 py-2.5 font-medium">Route</th>
                  <th className="px-5 py-2.5 font-medium">Verdict</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-soft">
                {report.dev_synthetic_results.map((row) => (
                  <tr key={row.claim_id}>
                    <td className="px-5 py-2.5 font-mono font-semibold text-ink">
                      {row.claim_id}
                    </td>
                    <td className="px-4 py-2.5 text-ink">{row.predicted_decision}</td>
                    <td className="px-4 py-2.5 text-ink-muted">{row.predicted_route}</td>
                    <td className="px-5 py-2.5">
                      <span
                        className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
                          row.passed
                            ? "border-verified-border bg-verified-soft text-verified"
                            : "border-bordeaux-border bg-bordeaux-soft text-bordeaux"
                        }`}
                      >
                        {row.passed ? "PASS" : "FAIL"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rounded-md border border-line bg-sheet">
          <div className="border-b border-line-soft px-5 py-3">
            <h2 className="text-sm font-semibold text-ink">
              Perturbations et modes dégradés (4/4)
            </h2>
          </div>
          <ul className="divide-y divide-line-soft text-xs">
            {report.perturbations.map((pert) => (
              <li key={pert.name} className="px-5 py-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-ink">{pert.name}</span>
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
                      pert.passed
                        ? "border-verified-border bg-verified-soft text-verified"
                        : "border-bordeaux-border bg-bordeaux-soft text-bordeaux"
                    }`}
                  >
                    {pert.passed ? "PASS" : "FAIL"} ({pert.observed_route ?? "—"})
                  </span>
                </div>
                <p className="mt-1 leading-relaxed text-ink-muted">{pert.summary}</p>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* Matrice de confusion + Analyse FP/FN + Limites */}
      <section className="rounded-md border border-line bg-sheet">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft px-5 py-3">
          <h2 className="text-sm font-semibold text-ink">
            Calibration fraude, erreurs d&apos;analyse et limites connues
          </h2>
          <div className="flex items-center gap-3 font-mono text-xs text-ink-muted">
            <span>TP={fr.confusion_matrix.tp}</span>
            <span>FP={fr.confusion_matrix.fp}</span>
            <span>TN={fr.confusion_matrix.tn}</span>
            <span>FN={fr.confusion_matrix.fn}</span>
          </div>
        </div>

        <div className="grid gap-5 p-5 md:grid-cols-2">
          <div className="rounded-md border border-ochre-border bg-ochre-soft/50 p-4 text-xs">
            <h3 className="font-semibold text-ochre">Exemples de faux positifs (FP)</h3>
            {fr.false_positive_examples.length === 0 ? (
              <p className="mt-1.5 text-ink-muted">Aucun faux positif relevé sur ce split.</p>
            ) : (
              fr.false_positive_examples.map((fp) => (
                <p key={fp.claim_id} className="mt-2 leading-relaxed text-ink">
                  <span className="font-mono font-semibold">{fp.claim_id}</span> (score{" "}
                  {fp.fraud_score.toFixed(2)}) : {fp.analysis}
                </p>
              ))
            )}
          </div>

          <div className="rounded-md border border-bordeaux-border bg-bordeaux-soft/50 p-4 text-xs">
            <h3 className="font-semibold text-bordeaux">Exemples de faux négatifs (FN)</h3>
            {fr.false_negative_examples.length === 0 ? (
              <p className="mt-1.5 text-ink-muted">Aucun faux négatif relevé sur ce split.</p>
            ) : (
              fr.false_negative_examples.map((fn) => (
                <p key={fn.claim_id} className="mt-2 leading-relaxed text-ink">
                  <span className="font-mono font-semibold">{fn.claim_id}</span> (score{" "}
                  {fn.fraud_score.toFixed(2)}) : {fn.analysis}
                </p>
              ))
            )}
          </div>
        </div>

        <div className="border-t border-line-soft px-5 py-4">
          <h3 className="text-xs font-semibold text-ink">Limites connues du prototype</h3>
          <ul className="mt-2 space-y-1.5 text-xs text-ink-muted">
            {report.known_limitations.map((lim, idx) => (
              <li key={idx} className="flex items-start gap-2">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-ink-subtle" />
                <span>{lim}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </div>
  );
}