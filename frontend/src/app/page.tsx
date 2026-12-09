const DEMO_CASES = [
  { id: "CLM-DEMO-001", label: "CLM-DEMO-001 — Cas complet SVG + devis (sample-claim)" },
  { id: "CLM-SYN-001", label: "CLM-SYN-001 — Collision couverte (automatic, C-01 / C-05)" },
  { id: "CLM-SYN-002", label: "CLM-SYN-002 — Devis manquant (human_review, C-03)" },
  { id: "CLM-SYN-003", label: "CLM-SYN-003 — Contradictions (fraud_review, C-01 / C-04)" },
  { id: "CLM-SYN-004", label: "CLM-SYN-004 — Panne mécanique exclue (not_covered, C-02)" },
];

const PIPELINE_STEPS = [
  "1. Dossier entrant & validation schéma",
  "2. Sorties parallèles des spécialistes (Form / Doc / Vision)",
  "3. EvidenceStore typé & identifiants ev-*",
  "4. Arbitre aveugle, citations vérifiées & score de fraude",
  "5. Scénario dégradé / perturbation (pièce manquante ou illisible)",
];

export default function DemoPage() {
  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-xl font-semibold text-slate-900">
          Portail de démonstration VeriClaim (5 étapes)
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Sélectionnez un dossier synthétique pour inspecter l&apos;extraction multimodale,
          l&apos;EvidenceStore validé et la décision tracée de l&apos;arbitre aveugle.
        </p>

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {DEMO_CASES.map((item) => (
            <div
              key={item.id}
              className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm"
            >
              <div className="font-semibold text-slate-900">{item.id}</div>
              <div className="mt-0.5 text-xs text-slate-600">{item.label}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-base font-semibold text-slate-900">
          Chaîne d&apos;exécution observable (SUBMISSION.md)
        </h2>
        <ol className="mt-3 space-y-2">
          {PIPELINE_STEPS.map((step) => (
            <li
              key={step}
              className="rounded-lg border border-slate-100 bg-slate-50 px-4 py-2.5 text-sm text-slate-700"
            >
              {step}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
