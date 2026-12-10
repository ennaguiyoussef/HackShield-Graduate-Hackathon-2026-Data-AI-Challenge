"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileText,
  Lock,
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
  SourceType,
} from "@/lib/types";

const DECISION_STYLE: Record<string, { badge: string; label: string }> = {
  covered: {
    badge: "border-verified-border bg-verified-soft text-verified",
    label: "Couvert",
  },
  not_covered: {
    badge: "border-bordeaux-border bg-bordeaux-soft text-bordeaux",
    label: "Non couvert",
  },
  undetermined: {
    badge: "border-ochre-border bg-ochre-soft text-ochre",
    label: "Indéterminé",
  },
};

const ROUTE_STYLE: Record<string, { badge: string; label: string }> = {
  automatic: {
    badge: "border-steel/25 bg-steel-soft text-steel",
    label: "Traitement automatique",
  },
  human_review: {
    badge: "border-ochre-border bg-ochre-soft text-ochre",
    label: "Revue humaine",
  },
  fraud_review: {
    badge: "border-bordeaux-border bg-bordeaux-soft text-bordeaux",
    label: "Revue fraude",
  },
};

const STATUS_DOT: Record<string, string> = {
  automatic: "bg-verified",
  human_review: "bg-ochre",
  fraud_review: "bg-bordeaux",
};

const MODALITY_LABELS: Record<Exclude<SourceType, "audio">, string> = {
  form: "Déclaration (Formulaire)",
  pdf: "Devis & pièces écrites",
  image: "Imagerie des dommages",
  contract: "Clauses contractuelles (RAG)",
};

const PIPELINE_STEPS = [
  { num: 1, title: "Dossier entrant" },
  { num: 2, title: "Extraction parallèle" },
  { num: 3, title: "Frontière EvidenceStore" },
  { num: 4, title: "Arbitre aveugle" },
  { num: 5, title: "Télémétrie" },
];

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
      setError(
        err instanceof Error
          ? err.message
          : "Le serveur FastAPI est inaccessible sur le port 8000. Démarrez le backend puis actualisez."
      );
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
      setError(
        err instanceof Error ? err.message : "L'instruction du dossier a échoué côté API."
      );
    } finally {
      setLoading(false);
    }
  };

  const selectedClaim = claims.find((c) => c.claim_id === selectedId) ?? null;
  const totalLatencyMs = result
    ? result.telemetry.reduce((acc, item) => acc + item.latency_ms, 0)
    : 0;
  const maxStepLatency = result
    ? Math.max(...result.telemetry.map((t) => t.latency_ms), 0.1)
    : 1;

  return (
    <div className="space-y-6">
      {/* En-tête de poste */}
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-3xl">
            Instruction et arbitrage de sinistres
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-muted">
            Pipeline déterministe à 5 étapes avec extraction multimodale parallèle, validation
            stricte de l&apos;EvidenceStore et décision isolée des pièces brutes.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-2 rounded-md border border-line bg-sheet px-3 py-1.5 font-medium text-ink">
            <Database
              className={`h-3.5 w-3.5 ${health ? "text-verified" : "text-bordeaux"}`}
            />
            <span>
              {health ? `Stockage : ${health.storage_backend}` : "API hors ligne"}
            </span>
          </span>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-bordeaux-border bg-bordeaux-soft px-4 py-3 text-sm text-bordeaux"
        >
          {error}
        </div>
      )}

      {/* Split-pane Workbench : Rail gauche dossiers + Espace d'instruction */}
      <div className="grid gap-6 lg:grid-cols-[290px_minmax(0,1fr)] lg:items-start">
        {/* Rail gauche : Index des dossiers */}
        <aside className="rounded-md border border-line bg-sheet lg:sticky lg:top-20">
          <div className="border-b border-line-soft px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Dossiers disponibles</h2>
            <p className="mt-0.5 text-xs text-ink-subtle">
              Sélectionnez un sinistre pour l&apos;instruire
            </p>
          </div>
          <div className="divide-y divide-line-soft">
            {claims.map((item) => {
              const active = item.claim_id === selectedId;
              const dotColor = STATUS_DOT[item.status] ?? "bg-line";
              return (
                <button
                  key={item.claim_id}
                  type="button"
                  onClick={() => setSelectedId(item.claim_id)}
                  className={`relative flex w-full flex-col gap-1 px-4 py-3 text-left transition-colors ${
                    active
                      ? "bg-steel-soft/75 text-ink"
                      : "bg-sheet text-ink hover:bg-ledger"
                  }`}
                >
                  {active && (
                    <span
                      aria-hidden="true"
                      className="absolute inset-y-0 left-0 w-1 bg-steel"
                    />
                  )}
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-ink">
                      {item.claim_id}
                    </span>
                    <span className="tabular-nums text-xs font-semibold text-ink">
                      {item.estimated_amount_eur} €
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-xs text-ink-muted">
                    <span className="truncate">{item.incident_type}</span>
                    <span className="inline-flex items-center gap-1.5 text-[11px] text-ink-subtle">
                      <span className={`h-1.5 w-1.5 rounded-full ${dotColor}`} />
                      {item.status}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </aside>

        {/* Colonne principale d'instruction */}
        <div className="space-y-5">
          {/* Barre de commande du dossier actif */}
          <section className="rounded-md border border-line bg-sheet p-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="font-mono text-sm font-semibold text-steel">
                    {selectedId}
                  </span>
                  {selectedClaim && (
                    <span className="text-xs text-ink-subtle">
                      Police {selectedClaim.policy_id}, franchise {selectedClaim.deductible_eur} €
                    </span>
                  )}
                </div>
                {selectedClaim && (
                  <p className="mt-1.5 max-w-2xl text-sm text-ink">
                    {selectedClaim.incident_description}
                  </p>
                )}
              </div>

              <button
                type="button"
                disabled={loading}
                onClick={() => void handleRun(null)}
                className="inline-flex items-center gap-2 rounded-md bg-steel px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-steel-hover disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                <span>{loading ? "Instruction en cours..." : `Instruire ${selectedId}`}</span>
              </button>
            </div>

            {/* Simulateur de mode dégradé */}
            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line-soft pt-3.5">
              <span className="text-xs font-medium text-ink-muted">
                Tester un mode dégradé :
              </span>
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleRun("deleted_attachment")}
                className="inline-flex items-center gap-1.5 rounded-md border border-ochre-border bg-ochre-soft/70 px-2.5 py-1 text-xs font-medium text-ochre transition-colors hover:bg-ochre-soft disabled:opacity-50"
              >
                <Wrench className="h-3.5 w-3.5" />
                Supprimer le devis
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleRun("modified_date_contradiction")}
                className="inline-flex items-center gap-1.5 rounded-md border border-bordeaux-border bg-bordeaux-soft/70 px-2.5 py-1 text-xs font-medium text-bordeaux transition-colors hover:bg-bordeaux-soft disabled:opacity-50"
              >
                <AlertTriangle className="h-3.5 w-3.5" />
                Antidater le devis
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleRun("corrupted_attachment")}
                className="inline-flex items-center gap-1.5 rounded-md border border-line bg-ledger px-2.5 py-1 text-xs font-medium text-ink transition-colors hover:bg-desk disabled:opacity-50"
              >
                <ShieldAlert className="h-3.5 w-3.5" />
                Corrompre un fichier
              </button>
            </div>
          </section>

          {!result && (
            <div className="rounded-md border border-dashed border-line bg-sheet/70 p-8 text-center">
              <p className="font-serif text-lg text-ink">
                Prêt pour l&apos;instruction de {selectedId}
              </p>
              <p className="mx-auto mt-1 max-w-md text-sm text-ink-muted">
                Lancez l&apos;instruction pour observer l&apos;extraction parallèle, la construction
                de l&apos;EvidenceStore et la décision de l&apos;arbitre aveugle.
              </p>
            </div>
          )}

          {result && (
            <>
              {/* Ruban séquentiel des 5 étapes */}
              <nav
                aria-label="Progression des 5 étapes"
                className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-5"
              >
                {PIPELINE_STEPS.map((step) => (
                  <div key={step.num} className="bg-sheet px-3 py-2.5">
                    <div className="flex items-center gap-2">
                      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-white">
                        {step.num}
                      </span>
                      <span className="truncate text-xs font-medium text-ink">{step.title}</span>
                    </div>
                  </div>
                ))}
              </nav>

              {/* ÉTAPE 1 : Dossier entrant */}
              <section className="rounded-md border border-line bg-sheet">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft px-5 py-3">
                  <h2 className="text-sm font-semibold text-ink">
                    1. Dossier entrant et validation
                  </h2>
                  {result.perturbation_applied && (
                    <span className="rounded border border-ochre-border bg-ochre-soft px-2.5 py-0.5 text-xs font-medium text-ochre">
                      Perturbation active : {result.perturbation_applied}
                    </span>
                  )}
                </div>
                <dl className="grid divide-y divide-line-soft sm:grid-cols-4 sm:divide-x sm:divide-y-0">
                  <div className="px-5 py-3.5">
                    <dt className="text-xs text-ink-subtle">Dossier et police</dt>
                    <dd className="mt-1 font-mono text-xs font-semibold text-ink">
                      {result.claim.claim_id}
                    </dd>
                    <dd className="font-mono text-[11px] text-ink-muted">
                      {result.claim.policy_id}
                    </dd>
                  </div>
                  <div className="px-5 py-3.5">
                    <dt className="text-xs text-ink-subtle">Date et nature</dt>
                    <dd className="mt-1 tabular-nums text-sm font-semibold text-ink">
                      {result.claim.incident_date}
                    </dd>
                    <dd className="text-xs text-ink-muted">{result.claim.incident_type}</dd>
                  </div>
                  <div className="px-5 py-3.5">
                    <dt className="text-xs text-ink-subtle">Montant déclaré</dt>
                    <dd className="mt-1 tabular-nums text-sm font-semibold text-ink">
                      {result.claim.estimated_amount_eur} €
                    </dd>
                  </div>
                  <div className="px-5 py-3.5">
                    <dt className="text-xs text-ink-subtle">Pièces jointes</dt>
                    <dd className="mt-1 space-y-0.5 text-xs text-ink">
                      {result.claim.attachments.length === 0 ? (
                        <span className="text-ink-subtle">Aucune pièce jointe</span>
                      ) : (
                        result.claim.attachments.map((att) => (
                          <div key={att.path} className="flex items-center justify-between gap-2">
                            <span className="truncate font-mono text-[11px]">{att.path}</span>
                            <span
                              className={
                                att.exists
                                  ? "font-medium text-verified"
                                  : "font-medium text-bordeaux"
                              }
                            >
                              {att.exists ? "OK" : "Absent"}
                            </span>
                          </div>
                        ))
                      )}
                    </dd>
                  </div>
                </dl>
              </section>

              {/* ÉTAPE 2 : Extraction parallèle par modalité */}
              <section className="rounded-md border border-line bg-sheet">
                <div className="border-b border-line-soft px-5 py-3">
                  <h2 className="text-sm font-semibold text-ink">
                    2. Extraction parallèle des spécialistes
                  </h2>
                </div>
                <div className="grid divide-y divide-line-soft md:grid-cols-2 md:divide-x md:divide-y-0">
                  {(["form", "pdf", "image", "contract"] as const).map((modality, idx) => {
                    const items = result.specialist_outputs[modality] ?? [];
                    return (
                      <div
                        key={modality}
                        className={`p-5 ${idx >= 2 ? "md:border-t md:border-line-soft" : ""}`}
                      >
                        <div className="mb-3 flex items-center justify-between">
                          <h3 className="text-xs font-semibold text-ink">
                            {MODALITY_LABELS[modality]}
                          </h3>
                          <span className="tabular-nums text-xs text-ink-subtle">
                            {items.length} preuve{items.length > 1 ? "s" : ""}
                          </span>
                        </div>
                        {items.length === 0 ? (
                          <p className="text-xs italic text-ink-subtle">
                            Aucune preuve extraite sur cette modalité.
                          </p>
                        ) : (
                          <ul className="space-y-2.5">
                            {items.map((ev) => (
                              <li
                                key={ev.evidence_id}
                                className="border-l-2 border-line pl-3 text-xs"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <code className="font-mono font-medium text-steel">
                                    {ev.evidence_id}
                                  </code>
                                  <span className="tabular-nums text-[11px] text-ink-subtle">
                                    conf. {Math.round(ev.confidence * 100)} %
                                  </span>
                                </div>
                                <p className="mt-0.5 leading-relaxed text-ink-muted">{ev.claim}</p>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                </div>
              </section>

              {/* ÉTAPE 3 : FRONTIÈRE AVEUGLE EVIDENCESTORE (Élément architectural distinctif) */}
              {result.evidence_store && (
                <section className="overflow-hidden rounded-md border border-ink bg-sheet">
                  <div className="flex flex-wrap items-center justify-between gap-3 bg-ink px-5 py-3 text-white">
                    <div className="flex items-center gap-2.5">
                      <Lock className="h-4 w-4 text-white/80" />
                      <div>
                        <h2 className="text-sm font-semibold text-white">
                          3. Frontière aveugle EvidenceStore
                        </h2>
                        <p className="text-[11px] text-white/70">
                          Seul ce contrat JSON validé est transmis à l&apos;arbitre — aucun fichier
                          brut ne franchit cette limite.
                        </p>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="rounded border border-white/20 bg-white/10 px-2.5 py-0.5 font-medium text-white">
                        Cohérence : {result.evidence_store.consistency.status}
                      </span>
                      <span className="tabular-nums rounded border border-white/20 bg-white/10 px-2.5 py-0.5 font-medium text-white">
                        Score fraude : {result.evidence_store.fraud.score.toFixed(2)}
                      </span>
                    </div>
                  </div>

                  <div className="p-5">
                    {result.evidence_store.consistency.issues.length > 0 ? (
                      <ul className="space-y-1.5 text-xs text-bordeaux">
                        {result.evidence_store.consistency.issues.map((issue, idx) => (
                          <li key={idx} className="flex items-start gap-2">
                            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-bordeaux" />
                            <span>{issue}</span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-xs text-verified">
                        Aucune incohérence détectée entre la déclaration, le devis et l&apos;imagerie.
                      </p>
                    )}

                    <details className="mt-3.5 border-t border-line-soft pt-3">
                      <summary className="cursor-pointer text-xs font-medium text-steel hover:underline">
                        Inspecter le contrat JSON EvidenceStore (
                        {result.evidence_store.evidences.length} preuves)
                      </summary>
                      <pre className="mt-2.5 max-h-72 overflow-auto rounded-md bg-ink p-4 font-mono text-[11px] leading-relaxed text-white/90">
                        {JSON.stringify(result.evidence_store, null, 2)}
                      </pre>
                    </details>
                  </div>
                </section>
              )}

              {/* ÉTAPE 4 : Décision de l'arbitre aveugle, fraude calibrée & Lettre officielle */}
              {result.decision && (
                <section className="rounded-md border border-line bg-sheet">
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line-soft px-5 py-3.5">
                    <h2 className="text-sm font-semibold text-ink">
                      4. Décision de l&apos;arbitre aveugle, citations et lettre
                    </h2>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded border px-2.5 py-0.5 text-xs font-semibold ${
                          DECISION_STYLE[result.decision.decision]?.badge ??
                          "border-line bg-ledger text-ink"
                        }`}
                      >
                        {DECISION_STYLE[result.decision.decision]?.label ??
                          result.decision.decision}
                      </span>
                      <span
                        className={`rounded border px-2.5 py-0.5 text-xs font-semibold ${
                          ROUTE_STYLE[result.decision.route]?.badge ??
                          "border-line bg-ledger text-ink"
                        }`}
                      >
                        {ROUTE_STYLE[result.decision.route]?.label ?? result.decision.route}
                      </span>
                    </div>
                  </div>

                  {/* Chiffres clés du verdict */}
                  <div className="grid divide-y divide-line-soft border-b border-line-soft sm:grid-cols-4 sm:divide-x sm:divide-y-0">
                    <div className="px-5 py-4">
                      <div className="text-xs text-ink-subtle">Montant éligible</div>
                      <div className="mt-1 font-serif text-2xl font-medium tabular-nums text-ink">
                        {result.decision.eligible_amount_eur !== null
                          ? `${result.decision.eligible_amount_eur} €`
                          : "En attente"}
                      </div>
                    </div>
                    <div className="px-5 py-4">
                      <div className="text-xs text-ink-subtle">Risque fraude calibré</div>
                      <div className="mt-1 flex items-baseline gap-2">
                        <span className="font-serif text-2xl font-medium tabular-nums text-ink">
                          {result.decision.fraud_score.toFixed(2)}
                        </span>
                        <span className="text-xs font-medium text-ink-muted">
                          ({result.decision.fraud_risk})
                        </span>
                      </div>
                      {/* Barre de calibration avec seuils 0.30 et 0.60 */}
                      <div className="relative mt-2 h-1.5 w-full overflow-hidden rounded-full bg-desk">
                        <div
                          className={`h-full ${
                            result.decision.fraud_score >= 0.6
                              ? "bg-bordeaux"
                              : result.decision.fraud_score >= 0.3
                                ? "bg-ochre"
                                : "bg-verified"
                          }`}
                          style={{
                            width: `${Math.min(100, Math.max(4, result.decision.fraud_score * 100))}%`,
                          }}
                        />
                        <span
                          title="Seuil intermédiaire 0.30"
                          className="absolute inset-y-0 left-[30%] w-px bg-ink/40"
                        />
                        <span
                          title="Seuil revue fraude 0.60"
                          className="absolute inset-y-0 left-[60%] w-px bg-ink/70"
                        />
                      </div>
                    </div>
                    <div className="px-5 py-4">
                      <div className="text-xs text-ink-subtle">Confiance moyenne</div>
                      <div className="mt-1 font-serif text-2xl font-medium tabular-nums text-ink">
                        {Math.round(result.decision.confidence * 100)} %
                      </div>
                    </div>
                    <div className="px-5 py-4">
                      <div className="text-xs text-ink-subtle">Revue humaine requise</div>
                      <div className="mt-1 font-serif text-2xl font-medium text-ink">
                        {result.decision.needs_human_review ? "Oui" : "Non"}
                      </div>
                    </div>
                  </div>

                  <div className="space-y-5 p-5">
                    {/* Motivation et citations */}
                    <div>
                      <p className="max-w-3xl text-sm leading-relaxed text-ink">
                        {result.decision.explanation}
                      </p>
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {result.decision.citations.map((cit) => (
                          <span
                            key={cit}
                            className="rounded border border-verified-border bg-verified-soft px-2 py-0.5 font-mono text-[11px] font-medium text-verified"
                          >
                            {cit}
                          </span>
                        ))}
                      </div>
                    </div>

                    {/* Signaux explicables */}
                    {result.decision.fraud_signals.length > 0 && (
                      <div className="rounded-md border border-line-soft bg-ledger p-4">
                        <div className="text-xs font-semibold text-ink">
                          Signaux de risque explicables (un signal ne constitue jamais une preuve)
                        </div>
                        <ul className="mt-2 space-y-1.5 text-xs leading-relaxed text-ink-muted">
                          {result.decision.fraud_signals.map((sig, idx) => (
                            <li key={idx} className="flex items-start gap-2">
                              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-ink-muted" />
                              <span>{sig}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Projet de lettre sur feuille de correspondance */}
                    {result.decision.letter_draft && (
                      <div className="rounded-md border border-line bg-[#FAFBFD] p-5 sm:p-6">
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft pb-3">
                          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                            <FileText className="h-4 w-4 text-steel" />
                            <span>{result.decision.letter_draft.subject}</span>
                          </div>
                          <span className="rounded bg-ledger px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                            {result.decision.letter_draft.tone}
                          </span>
                        </div>
                        <pre className="mt-4 max-w-2xl whitespace-pre-wrap font-serif text-[15px] leading-relaxed text-ink">
                          {result.decision.letter_draft.body}
                        </pre>
                      </div>
                    )}

                    {/* Lien file de revue humaine */}
                    {result.decision.needs_human_review && (
                      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-ochre-border bg-ochre-soft px-4 py-3 text-xs text-ochre">
                        <span>
                          Ce dossier a été inscrit dans la file de revue humaine (
                          {result.storage_backend}).
                        </span>
                        <Link
                          href="/review"
                          className="rounded bg-ochre px-3 py-1.5 font-medium text-white transition-opacity hover:opacity-90"
                        >
                          Ouvrir la file de revue
                        </Link>
                      </div>
                    )}
                  </div>
                </section>
              )}

              {/* ÉTAPE 5 : Télémétrie déterministe */}
              <section className="rounded-md border border-line bg-sheet">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft px-5 py-3">
                  <h2 className="text-sm font-semibold text-ink">
                    5. Télémétrie déterministe et états d&apos;erreur
                  </h2>
                  <div className="flex items-center gap-3 text-xs text-ink-muted">
                    <span className="tabular-nums">
                      Total : {totalLatencyMs.toFixed(2)} ms
                    </span>
                    <span className="inline-flex items-center gap-1 text-verified">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      {result.storage_backend}
                    </span>
                  </div>
                </div>

                {result.error_codes.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 border-b border-line-soft bg-ochre-soft/40 px-5 py-2.5">
                    {result.error_codes.map((code) => (
                      <span
                        key={code}
                        className="rounded border border-ochre-border bg-ochre-soft px-2 py-0.5 font-mono text-[11px] font-medium text-ochre"
                      >
                        {code}
                      </span>
                    ))}
                  </div>
                )}

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-line-soft bg-ledger text-ink-muted">
                        <th className="px-5 py-2.5 font-medium">Agent / Étape</th>
                        <th className="px-4 py-2.5 font-medium">Statut</th>
                        <th className="px-4 py-2.5 font-medium">Latence (ms)</th>
                        <th className="px-5 py-2.5 font-medium">Code erreur</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line-soft">
                      {result.telemetry.map((tel, idx) => {
                        const widthPct = Math.max(
                          4,
                          Math.min(100, (tel.latency_ms / maxStepLatency) * 100)
                        );
                        return (
                          <tr key={`${tel.agent_name}-${idx}`}>
                            <td className="px-5 py-2 font-mono text-ink">{tel.agent_name}</td>
                            <td className="px-4 py-2">
                              <span
                                className={
                                  tel.status === "ok"
                                    ? "font-medium text-verified"
                                    : "font-medium text-ochre"
                                }
                              >
                                {tel.status}
                              </span>
                            </td>
                            <td className="px-4 py-2">
                              <div className="flex items-center gap-2.5">
                                <span className="w-14 tabular-nums text-ink">
                                  {tel.latency_ms.toFixed(3)}
                                </span>
                                <div className="hidden h-1.5 w-24 overflow-hidden rounded-full bg-desk sm:block">
                                  <div
                                    className="h-full bg-steel"
                                    style={{ width: `${widthPct}%` }}
                                  />
                                </div>
                              </div>
                            </td>
                            <td className="px-5 py-2 font-mono text-ochre">
                              {tel.error_code ?? "—"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}