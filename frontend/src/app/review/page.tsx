export default function HumanReviewPage() {
  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-xl font-semibold text-slate-900">
          Portail de revue humaine (HITL)
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          File d&apos;attente des dossiers orientés vers{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">human_review</code>{" "}
          (pièce manquante, ex. CLM-SYN-002) ou{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">fraud_review</code>{" "}
          (contradictions matérielles, ex. CLM-SYN-003). Un score élevé reste un signal, jamais une preuve.
        </p>

        <div className="mt-4 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-500">
          Connecté à <code className="font-mono text-xs">/api/v1/reviews</code> (Carte 12 — prêt pour le branchement API).
        </div>
      </section>
    </div>
  );
}
