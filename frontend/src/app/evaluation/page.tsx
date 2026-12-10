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
          setError(err instanceof Error ? err.message : "Impossible de charger les metriques.");
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        {error}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
        Chargement du tableau de bord d&apos;évaluation Holdout...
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
      hint: `Précision auto : ${(dr.automatic_route_precision * 100).toFixed(1)} %`,
    },
    {
      title: "Citations invalides",
      value: `${(dr.invalid_citation_decision_rate * 100).toFixed(2)} %`,
      hint: `${dr.decisions_without_valid_citation} décision(s) invalide(s)`,
    },
    {
      title: "Fraude F1 (P / R)",
      value: `${(fr.f1 * 100).toFixed(2)} %`,
      hint: `Seuil ${fr.review_threshold.toFixed(2)} · TP=${fr.confusion_matrix.tp} FP=${fr.confusion_matrix.fp} TN=${fr.confusion_matrix.tn} FN=${fr.confusion_matrix.fn}`,
    },
    {
      title: "Latence moy. / p95",
      value: `${op.avg_latency_ms.toFixed(2)} ms`,
      hint: `p95: ${op.p95_latency_ms.toFixed(2)} ms · DB: ${live_storage.backend}`,
    },
  ];

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-xl font-semibold text-slate-900">
              Tableau de bord d&apos;évaluation &amp; Holdout
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Split indépendant ({report.dataset_protocol.holdout_ids}) disjoint de CLM-SYN-001..004.
              Exact match extraction : {(ex.overall_field_exact_match * 100).toFixed(1)} % · Coût
              local : ${op.estimated_cost_usd_per_claim.toFixed(2)}/dossier.
            </p>
          </div>
          <div className="rounded-lg bg-slate-100 px-3 py-1.5 text-xs text-slate-700">
            Stockage live ({live_storage.backend}) : {live_storage.persisted_claims_count} dossier(s),{" "}
            {live_storage.pending_reviews_count} revue(s) en attente
          </div>
        </div>

        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {kpis.map((card) => (
            <div key={card.title} className="rounded-lg border border-slate-200 bg-slate-50 p-4">
              <div className="text-xs font-medium text-slate-500">{card.title}</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">{card.value}</div>
              <div className="mt-1 text-xs text-slate-500">{card.hint}</div>
            </div>
          ))}
        </div>
      </section>

      <div className="grid gap-6 md:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">
            Cas synthétiques obligatoires (5/5)
          </h2>
          <table className="mt-3 w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-2">Dossier</th>
                <th className="py-2">Décision</th>
                <th className="py-2">Route</th>
                <th className="py-2">Statut</th>
              </tr>
            </thead>
            <tbody>
              {report.dev_synthetic_results.map((row) => (
                <tr key={row.claim_id} className="border-b border-slate-100">
                  <td className="py-1.5 font-mono font-semibold">{row.claim_id}</td>
                  <td className="py-1.5">{row.predicted_decision}</td>
                  <td className="py-1.5">{row.predicted_route}</td>
                  <td className="py-1.5 font-semibold text-emerald-700">
                    {row.passed ? "PASS" : "FAIL"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">
            Perturbations &amp; mode dégradé (4/4)
          </h2>
          <ul className="mt-3 space-y-2 text-xs">
            {report.perturbations.map((pert) => (
              <li key={pert.name} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="flex items-center justify-between font-semibold text-slate-900">
                  <span>{pert.name}</span>
                  <span className={pert.passed ? "text-emerald-700" : "text-rose-700"}>
                    {pert.passed ? "PASS" : "FAIL"} ({pert.observed_route ?? "—"})
                  </span>
                </div>
                <p className="mt-1 text-slate-600">{pert.summary}</p>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-base font-semibold text-slate-900">
          Analyse Faux Positifs / Faux Négatifs &amp; Limites connues
        </h2>
        <div className="mt-3 grid gap-4 md:grid-cols-2 text-xs">
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
            <div className="font-semibold text-amber-900">Exemples Faux Positifs (FP)</div>
            {fr.false_positive_examples.map((fp) => (
              <p key={fp.claim_id} className="mt-1 text-amber-800">
                <span className="font-mono font-semibold">{fp.claim_id}</span> (score{" "}
                {fp.fraud_score.toFixed(2)}) : {fp.analysis}
              </p>
            ))}
          </div>
          <div className="rounded-lg border border-rose-200 bg-rose-50 p-3">
            <div className="font-semibold text-rose-900">Exemples Faux Négatifs (FN)</div>
            {fr.false_negative_examples.map((fn) => (
              <p key={fn.claim_id} className="mt-1 text-rose-800">
                <span className="font-mono font-semibold">{fn.claim_id}</span> (score{" "}
                {fn.fraud_score.toFixed(2)}) : {fn.analysis}
              </p>
            ))}
          </div>
        </div>
        <ul className="mt-4 list-disc space-y-1 pl-5 text-xs text-slate-600">
          {report.known_limitations.map((lim, idx) => (
            <li key={idx}>{lim}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}
