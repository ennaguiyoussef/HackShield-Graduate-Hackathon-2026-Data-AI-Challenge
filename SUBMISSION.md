# Checklist de rendu — VeriClaim (`WISD-Team`)

> **Équipe :** `WISD-Team` (Youssef & Abderrahim) · **Branche :** `BRANCH_WISD-Team` · **Périmètre :** Automobile — Niveau Avancé

---

## À remettre

- [x] dépôt lisible avec instructions d'installation -> [`README.md`](README.md), [`requirements.txt`](requirements.txt), [`docker-compose.yml`](docker-compose.yml) ;
- [x] prototype exécutable sur au moins un dossier complet -> [`data/sample-claim/claim.json`](data/sample-claim/claim.json) (`CLM-DEMO-001`) et [`data/synthetic-dataset/claims.json`](data/synthetic-dataset/claims.json) (`CLM-SYN-001`..`004`), exécutables sans clé API ;
- [x] schéma ou contrat de l'`EvidenceStore` -> [`contracts/evidence-store.schema.json`](contracts/evidence-store.schema.json), validé par [`src/vericlaim/validators/schema_validator.py`](src/vericlaim/validators/schema_validator.py) et [`src/vericlaim/schemas/evidence_store.py`](src/vericlaim/schemas/evidence_store.py) ;
- [x] au moins une décision avec citations vérifiables -> [`results/example-decision.json`](results/example-decision.json) (`CLM-SYN-001` : `covered`, `1550 EUR`, citations `C-01`, `C-05` et 7 `ev-*` vérifiés par [`src/vericlaim/validators/citation_validator.py`](src/vericlaim/validators/citation_validator.py)) ;
- [x] score de fraude et explication des signaux -> [`src/vericlaim/agents/fraud_agent.py`](src/vericlaim/agents/fraud_agent.py) (`ExplainableFraudAgent`, seuil `0.60`, signaux neutres citant les `evidence_id`, distinction stricte signal vs preuve) ;
- [x] cas d'erreur ou de revue humaine -> [`src/vericlaim/schemas/errors.py`](src/vericlaim/schemas/errors.py) (5 états d'erreur), `CLM-SYN-002` (`human_review`, Clause `C-03`), `CLM-SYN-003` (`fraud_review`, Clause `C-04`), portail HITL `/review` et [`src/vericlaim/evaluation/perturbations.py`](src/vericlaim/evaluation/perturbations.py) ;
- [x] évaluation avec protocole et chiffres -> [`results/evaluation-report.json`](results/evaluation-report.json) (split Holdout séparé de 24 dossiers `CLM-HOLD-001..024` + 4 perturbations) et [`results/vehide-benchmark.json`](results/vehide-benchmark.json) (échantillon réel VehiDE hors Git) ;
- [x] limites, coût, latence et risques -> section dédiée dans [`README.md`](README.md#6-latence-co%C3%BBt-estim%C3%A9-mod%C3%A8les--licences) et `known_limitations` dans [`results/evaluation-report.json`](results/evaluation-report.json) ;
- [x] présentation de 5 à 8 minutes -> [presentation](https://drive.google.com/file/d/1klBoMQXnuWHB0d2ix0Vf5-XmSXpfyVBL/view?usp=drivesdk) ;
- [x] aucune donnée personnelle ni secret dans le dépôt -> données 100 % synthétiques, [`.gitignore`](.gitignore) durci (`.env`, `data/vehide/*`, `*.db`, fichiers locaux exclus), scan secrets vérifié (`0` occurrence).

---

## Format de démonstration

1. Présenter le dossier entrant.
2. Montrer les sorties des spécialistes.
3. Montrer l'`EvidenceStore` et les identifiants de preuves.
4. Afficher la décision, les citations et le score de fraude.
5. Exécuter un cas dégradé et expliquer le comportement attendu.

---

## Questions de soutenance

### 1. Quelle partie est déterministe et quelle partie est probabiliste ?
- **100 % déterministe** : l'orchestrateur [`VeriClaimOrchestrator`](src/vericlaim/orchestrator/pipeline.py) (ordre des étapes, parallélisme `asyncio`, retries, états d'erreur), la validation entrante et la classification domaine ([`validator.py`](src/vericlaim/ingestion/validator.py), [`classifier.py`](src/vericlaim/ingestion/classifier.py)), l'extraction formulaire/PDF/TXT/SVG ([`FormAgent`](src/vericlaim/agents/form_agent.py), [`DocAgent`](src/vericlaim/agents/doc_agent.py), parseur SVG), l'audit de cohérence ([`ConsistencyAuditorAgent`](src/vericlaim/agents/consistency.py)), l'agrégation calibrée du score de fraude ([`ExplainableFraudAgent`](src/vericlaim/agents/fraud_agent.py)), la validation JSON Schema + citations 3 niveaux, et l'arbitre aveugle ([`BlindArbiter`](src/vericlaim/agents/arbiter.py)).
- **Probabiliste / IA optionnelle** : le scoring lexical/dense du RAG contractuel ([`ContractRAGAgent`](src/vericlaim/agents/contract_rag.py), déterministe sur le corpus local via `rank_bm25` + vecteur dense), l'analyse visuelle VLM sur photos JPG/PNG/VehiDE ([`ImageAgent`](src/vericlaim/agents/image_agent.py) avec Gemini Vision quand configuré) et la transcription audio ([`AudioAgent`](src/vericlaim/agents/audio_agent.py)), chacun doté d'un fallback local déterministe vérifié en CI.

### 2. Comment empêchez-vous l'arbitre d'utiliser une pièce brute ?
- **Séparation structurelle et typage strict** : la signature de `BlindArbiter.adjudicate(evidence_store: EvidenceStore, clauses: list[ContractClause])` n'accepte aucun `ClaimInput`, aucun chemin de fichier et aucun octet brut.
- **Garde-fou runtime** : [`enforce_blind_boundary`](src/vericlaim/validators/blind_arbiter_guard.py) inspecte les arguments et lève une erreur explicite (`TypeError` / `BlindArbiterBoundaryError`) si un objet de type `ClaimInput`, `Attachment`, `Path` ou contenant `attachments`/`raw_data` est transmis.
- **Preuve par test destructif** : [`test_dedicated_blind_arbiter_without_any_raw_files`](tests/unit/test_perturbations_and_blind_arbiter.py) et `test_blind_arbiter_runs_when_raw_files_are_deleted` suppriment physiquement le répertoire des pièces brutes (`shutil.rmtree`) avant d'appeler `BlindArbiter.adjudicate()`, confirmant qu'il fonctionne sans accès disque.

### 3. Comment détectez-vous une citation inventée ?
- Le validateur 3 niveaux [`validate_citations`](src/vericlaim/validators/citation_validator.py) contrôle systématiquement chaque décision :
  1. **Existence** : chaque citation `C-xx` doit exister dans les clauses chargées et chaque `ev-*` dans `evidence_store.evidences`.
  2. **Support matériel** : les preuves citées doivent figurer dans les preuves invoquées et étayer le statut (`consistent` / `ambiguous` / `inconsistent`).
  3. **Cohérence sémantique** : la décision et les montants ne doivent pas contredire les clauses citées (ex. citer `C-01` avec `not_covered` sans exclusion `C-02` est rejeté).
- En cas d'échec, l'orchestrateur lève [`PipelineErrorCode.CITATION_INVALID`](src/vericlaim/schemas/errors.py), tente une régénération bornée et, si l'anomalie persiste, bloque la décision automatique et escalade vers `needs_human_review` (`test_citation_invalid_retry_and_human_review_escalation`). Résultat mesuré sur le Holdout : **0.00 % de citations invalides (`0/24`)**.

### 4. Quels cas doivent obligatoirement être transmis à un humain ?
- **Pièce manquante, vide ou illisible (`C-03`)** : statut `ambiguous`, codes `low_quality` / `extraction_failed` / `needs_human_review`, routage `human_review` et `fraud_risk = unknown` (jamais assimilé à une fraude — ex. `CLM-SYN-002`).
- **Contradictions inter-modales ou suspicion élevée (`C-04`)** : `fraud_score >= 0.60` ou statut `inconsistent` (ex. écart de montant > 35 % ou >= 1 000 EUR, date de devis antérieure au sinistre, contradiction de zone) -> routage `fraud_review` pour validation humaine (`CLM-SYN-003`).
- **Panne technique ou citation invalide non résolue** : échec répété d'un spécialiste ou citation invalide après régénération -> routage `human_review` (`specialist_unavailable`).
- **Confiance insuffisante ou cas hors couverture claire** : toute décision `undetermined` alimente la file HITL [`/review`](frontend/src/app/review/page.tsx).

### 5. Qu'avez-vous mesuré, et quelles erreurs restent non mesurées ?
- **Ce qui a été mesuré** :
  - **5/5** cas dev/démo (`100 %`) et **24 cas Holdout disjoints** (`CLM-HOLD-001..024`) : exactitude décision & routage **91.67 %**, précision `automatic / human_review / fraud_review` = **92.31 % / 100 % / 83.33 %**, F1 fraude **83.33 %** (`TP=5, FP=1, TN=17, FN=1`), **0.00 %** citations invalides, **100 %** exact match d'extraction, latence locale **10.85 ms moy / 12.42 ms p95**, coût **$0.00** local (**~$0.018** estimé cloud).
  - **Robustesse** : `4/4` perturbations & pannes, `4/4` tests adverses d'injection de prompt, `5/5` tests audio et **30 vraies photos VehiDE** (`2 324` appariées hors Git : 3 appels VLM Gemini réussis + 27 bascules propres sur fallback local après `HTTP 429`, `severity_exact_match_rate: 36.67 %`).
- **Erreurs et angles qui restent non mesurés** :
  - **Qualité OCR sur vrais scans PDF bruités / manuscrits** (les PDF testés sont vectoriels via `pypdf`, aucun OCR image Tesseract/VLM systématique sur scans dégradés).
  - **Précision fine du VLM sur plusieurs centaines d'images VehiDE** (limitée à 30 images avec 3 réponses VLM complètes à cause du quota gratuit `HTTP 429`).
  - **Taux de reconnaissance vocale (WER)** sur de vrais appels téléphoniques bruités en conditions réelles (l'agent audio est validé sur fichiers WAV/JSON synthétiques et transcripteurs simulés).
  - **Dérive et détection de fraude collusive à grande échelle** nécessitant un historique multi-dossiers en production (`claim_history`) et une calibration empirique sur sinistres réels.
