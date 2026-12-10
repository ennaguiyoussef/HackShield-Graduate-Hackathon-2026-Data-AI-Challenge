"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileText,
  Play,
  ShieldAlert,
  Wrench,
} from "lucide-react";

import { checkHealth, evaluateClaim, listClaims } from "@/lib/api";
import type {
  ClaimCatalogItem,
  EvaluationStepResponse,
  HealthResponse,
  PerturbationType,
} from "@/lib/types";

const DECISION_BADGE: Record<string, string> = {
  covered: "bg-emerald-100 text-emerald-800 border-emerald-200",
  not_covered: "bg-rose-100 text-rose-800 border-rose-200",
  undetermined: "bg-amber-100 text-amber-800 border-amber-200",
};

const ROUTE_BADGE: Record<string, string> = {
  automatic: "bg-sky-100 text-sky-800 border-sky-200",
  human_review: "bg-amber-100 text-amber-800 border-amber-200",
  fraud_review: "bg-red-100 text-red-800 border-red-200",
};

export default function DemoPage() {
  const [claims, setClaims] = useState<ClaimCatalogItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>("CLM-DEMO-001");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [result, setResult] = useState<EvaluationStepResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loadInitial = useCallback(async () => {
    try {
      const [h, c] = await Promise.all([checkHealth(), listClaims()]);
      setHealth(h);
      setClaims(c.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "API FastAPI indisponible sur le port 8000.");
    }
  }, []);

  useEffect(() => {
    void loadInitial();
  }, [loadInitial]);

  const handleRun = async (perturbation: PerturbationType | null = null) => {
    setLoading(true);
    setError(null);
    try {
      const data = await evaluateClaim(selectedId, perturbation);
      setResult(data);
      const updated = await listClaims();
      setClaims(updated.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erreur lors de l'evaluation.");
    } finally {
      setLoading(false);
    }
  };

  const selectedClaim = claims.find((c) => c.claim_id === selectedId) ?? null;

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-900">
              Portail de démonstration VeriClaim (5 étapes)
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Orchestrateur déterministe parallèle, frontière{" "}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">EvidenceStore</code>{" "}
              stricte et arbitre aveugle aux pièces brutes.
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 font-medium text-slate-700">
              <Database className="h-3.5 w-3.5 text-emerald-600" />
              {health ? `DB: ${health.storage_backend}` : "API hors ligne"}
            </span>
          </div>
        </div>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {claims.map((item) => {
            const active = item.claim_id === selectedId;
            return (
              <button
                key={item.claim_id}
                type="button"
                onClick={() => setSelectedId(item.claim_id)}
                className={`rounded-lg border p-3 text-left transition-all ${
                  active
                    ? "border-slate-900 bg-slate-900 text-white shadow-sm"
                    : "border-slate-200 bg-slate-50 text-slate-800 hover:border-slate-400"
                }`}
              >
                <div className="text-sm font-semibold">{item.claim_id}</div>
                <div
                  className={`mt-1 text-xs ${active ? "text-slate-300" : "text-slate-500"}`}
                >
                  {item.incident_type} · {item.estimated_amount_eur} EUR
                </div>
                <div
                  className={`mt-1.5 inline-block rounded px-1.5 py-0.5 text-[11px] font-medium ${
                    active ? "bg-slate-800 text-slate-200" : "bg-white text-slate-600"
                  }`}
                >
                  {item.status}
                </div>
              </button>
            );
          })}
        </div>

        <div className="mt-5 flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleRun(null)}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            <span>{loading ? "Exécution..." : `Évaluer ${selectedId}`}</span>
          </button>

          <span className="ml-2 text-xs font-medium text-slate-500">Cas dégradés (perturbations) :</span>
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleRun("deleted_attachment")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50"
          >
            <Wrench className="h-3.5 w-3.5" />
            Pièce supprimée
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleRun("modified_date_contradiction")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-900 hover:bg-rose-100 disabled:opacity-50"
          >
            <AlertTriangle className="h-3.5 w-3.5" />
            Date devis modifiée
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleRun("corrupted_attachment")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-200 disabled:opacity-50"
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            Fichier illisible
          </button>
        </div>

        {selectedClaim && !result && (
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
            <span className="font-semibold">{selectedClaim.claim_id}</span> —{" "}
            {selectedClaim.incident_description} (Police :{" "}
            <span className="font-mono text-xs">{selectedClaim.policy_id}</span>, franchise{" "}
            {selectedClaim.deductible_eur} EUR, {selectedClaim.attachments.length} pièce(s)).
          </div>
        )}
      </section>

      {result && (
        <div className="space-y-5">
          {/* Étape 1 : Dossier entrant */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">
                1. Dossier entrant &amp; validation
              </h2>
              {result.perturbation_applied && (
                <span className="rounded-full bg-amber-100 px-3 py-0.5 text-xs font-semibold text-amber-900">
                  Perturbation active : {result.perturbation_applied}
                </span>
              )}
            </div>
            <div className="mt-3 grid gap-4 text-sm sm:grid-cols-4">
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">Dossier / Police</div>
                <div className="font-semibold text-slate-900">
                  {result.claim.claim_id} · {result.claim.policy_id}
                </div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">Date &amp; Type</div>
                <div className="font-semibold text-slate-900">
                  {result.claim.incident_date} · {result.claim.incident_type}
                </div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">Montant déclaré</div>
                <div className="font-semibold text-slate-900">
                  {result.claim.estimated_amount_eur} EUR
                </div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">Pièces jointes</div>
                <div className="font-semibold text-slate-900">
                  {result.claim.attachments.map((a) => `${a.path} (${a.exists ? "OK" : "ABSENT"})`).join(", ") || "Aucune"}
                </div>
              </div>
            </div>
          </section>

          {/* Étape 2 : Sorties des spécialistes */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-base font-semibold text-slate-900">
              2. Sorties parallèles des spécialistes
            </h2>
            <div className="mt-3 grid gap-4 md:grid-cols-2">
              {(["form", "pdf", "image", "contract"] as const).map((modality) => {
                const items = result.specialist_outputs[modality] ?? [];
                return (
                  <div key={modality} className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                    <div className="mb-2 flex items-center justify-between">
                      <span className="text-xs font-bold uppercase tracking-wider text-slate-700">
                        Modalité : {modality}
                      </span>
                      <span className="text-xs text-slate-500">{items.length} preuve(s)</span>
                    </div>
                    {items.length === 0 ? (
                      <p className="text-xs italic text-slate-500">Aucune preuve extraite.</p>
                    ) : (
                      <ul className="space-y-2 text-xs">
                        {items.map((ev) => (
                          <li key={ev.evidence_id} className="rounded border border-slate-200 bg-white p-2.5">
                            <div className="flex items-center justify-between gap-2">
                              <code className="font-mono font-semibold text-slate-900">
                                {ev.evidence_id}
                              </code>
                              <span className="text-slate-500">conf. {ev.confidence}</span>
                            </div>
                            <p className="mt-1 text-slate-700">{ev.claim}</p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {/* Étape 3 : EvidenceStore */}
          {result.evidence_store && (
            <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-semibold text-slate-900">
                  3. EvidenceStore validé (frontière aveugle)
                </h2>
                <div className="flex items-center gap-2 text-xs">
                  <span className="rounded-full bg-slate-100 px-2.5 py-1 font-medium text-slate-800">
                    Cohérence : {result.evidence_store.consistency.status}
                  </span>
                  <span className="rounded-full bg-slate-100 px-2.5 py-1 font-medium text-slate-800">
                    Score fraude : {result.evidence_store.fraud.score.toFixed(2)}
                  </span>
                </div>
              </div>
              {result.evidence_store.consistency.issues.length > 0 && (
                <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-amber-800">
                  {result.evidence_store.consistency.issues.map((issue, idx) => (
                    <li key={idx}>{issue}</li>
                  ))}
                </ul>
              )}
              <details className="mt-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-600 hover:text-slate-900">
                  Inspecter le JSON brut de l&apos;EvidenceStore ({result.evidence_store.evidences.length} preuves)
                </summary>
                <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">
                  {JSON.stringify(result.evidence_store, null, 2)}
                </pre>
              </details>
            </section>
          )}

          {/* Étape 4 : Décision, citations, fraude et lettre */}
          {result.decision && (
            <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-base font-semibold text-slate-900">
                  4. Décision de l&apos;arbitre aveugle, citations &amp; fraude
                </h2>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full border px-3 py-1 text-xs font-semibold ${
                      DECISION_BADGE[result.decision.decision] ?? "bg-slate-100 text-slate-800"
                    }`}
                  >
                    Décision : {result.decision.decision}
                  </span>
                  <span
                    className={`rounded-full border px-3 py-1 text-xs font-semibold ${
                      ROUTE_BADGE[result.decision.route] ?? "bg-slate-100 text-slate-800"
                    }`}
                  >
                    Route : {result.decision.route}
                  </span>
                </div>
              </div>

              <div className="mt-4 grid gap-4 sm:grid-cols-4">
                <div className="rounded-lg bg-slate-50 p-3 text-sm">
                  <div className="text-xs text-slate-500">Montant éligible</div>
                  <div className="text-lg font-bold text-slate-900">
                    {result.decision.eligible_amount_eur !== null
                      ? `${result.decision.eligible_amount_eur} EUR`
                      : "En attente HITL"}
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3 text-sm">
                  <div className="text-xs text-slate-500">Risque / Score fraude</div>
                  <div className="text-lg font-bold text-slate-900">
                    {result.decision.fraud_risk} ({result.decision.fraud_score.toFixed(2)})
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3 text-sm">
                  <div className="text-xs text-slate-500">Confiance</div>
                  <div className="text-lg font-bold text-slate-900">
                    {Math.round(result.decision.confidence * 100)} %
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3 text-sm">
                  <div className="text-xs text-slate-500">Revue humaine</div>
                  <div className="text-lg font-bold text-slate-900">
                    {result.decision.needs_human_review ? "Oui" : "Non"}
                  </div>
                </div>
              </div>

              <p className="mt-4 text-sm text-slate-700">{result.decision.explanation}</p>

              <div className="mt-3 flex flex-wrap gap-1.5">
                {result.decision.citations.map((cit) => (
                  <span
                    key={cit}
                    className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-xs text-emerald-900"
                  >
                    {cit}
                  </span>
                ))}
              </div>

              {result.decision.fraud_signals.length > 0 && (
                <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-xs font-semibold text-slate-700">
                    Signaux de risque explicables (signal != preuve)
                  </div>
                  <ul className="mt-1.5 list-disc space-y-1 pl-5 text-xs text-slate-600">
                    {result.decision.fraud_signals.map((sig, idx) => (
                      <li key={idx}>{sig}</li>
                    ))}
                  </ul>
                </div>
              )}

              {result.decision.letter_draft && (
                <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                    <FileText className="h-4 w-4" />
                    <span>Projet de lettre ({result.decision.letter_draft.tone}) — {result.decision.letter_draft.subject}</span>
                  </div>
                  <pre className="mt-2 whitespace-pre-wrap font-sans text-xs text-slate-700">
                    {result.decision.letter_draft.body}
                  </pre>
                </div>
              )}

              {result.decision.needs_human_review && (
                <div className="mt-4 flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
                  <span>
                    Dossier enregistré dans la file de revue ({result.storage_backend}).
                  </span>
                  <Link href="/review" className="font-semibold underline">
                    Ouvrir le portail de revue humaine →
                  </Link>
                </div>
              )}
            </section>
          )}

          {/* Étape 5 : Télémétrie & états d'erreur */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">
                5. Télémétrie déterministe &amp; états d&apos;erreur
              </h2>
              <span className="inline-flex items-center gap-1 text-xs text-slate-600">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                Stockage : {result.storage_backend}
              </span>
            </div>
            {result.error_codes.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {result.error_codes.map((code) => (
                  <span
                    key={code}
                    className="rounded bg-amber-100 px-2 py-0.5 font-mono text-xs text-amber-900"
                  >
                    {code}
                  </span>
                ))}
              </div>
            )}
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-4">Étape / Agent</th>
                    <th className="py-2 pr-4">Statut</th>
                    <th className="py-2 pr-4">Latence (ms)</th>
                    <th className="py-2">Code erreur</th>
                  </tr>
                </thead>
                <tbody>
                  {result.telemetry.map((tel, idx) => (
                    <tr key={`${tel.agent_name}-${idx}`} className="border-b border-slate-100">
                      <td className="py-1.5 pr-4 font-mono text-slate-900">{tel.agent_name}</td>
                      <td className="py-1.5 pr-4">{tel.status}</td>
                      <td className="py-1.5 pr-4">{tel.latency_ms.toFixed(3)}</td>
                      <td className="py-1.5 font-mono text-amber-800">{tel.error_code ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
