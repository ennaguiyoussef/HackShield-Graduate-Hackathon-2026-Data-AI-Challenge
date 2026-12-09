const METRIC_CARDS = [
  { title: "Exactitude décision (Holdout)", value: "—", hint: "Split séparé indépendant" },
  { title: "Citations invalides", value: "0 %", hint: "Objectif strict : 0 %" },
  { title: "Fraude F1 / Seuil HITL", value: "—", hint: "Matrice de confusion + FP/FN" },
  { title: "Latence moy. / p95", value: "—", hint: "Télémétrie par agent (agent_runs)" },
];

export default function EvaluationPage() {
  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-xl font-semibold text-slate-900">
          Tableau de bord d&apos;évaluation
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Métriques mesurées sur le split Holdout séparé et les tests de perturbations
          (pièce manquante, date modifiée, fichier illisible).
        </p>

        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {METRIC_CARDS.map((card) => (
            <div key={card.title} className="rounded-lg border border-slate-200 bg-slate-50 p-4">
              <div className="text-xs font-medium text-slate-500">{card.title}</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">{card.value}</div>
              <div className="mt-1 text-xs text-slate-500">{card.hint}</div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
