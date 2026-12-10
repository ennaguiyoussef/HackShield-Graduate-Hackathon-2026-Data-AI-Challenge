<p align="center">
  <img src="docs/assets/vericlaim-hero.png" alt="VeriClaim — Banniere d'architecture multimodale et arbitrage aveugle" width="100%" />
</p>

<h1 align="center">VeriClaim — Tri Multimodal &amp; Arbitrage Aveugle de Sinistres Auto</h1>

<p align="center">
  <strong>HackShield Graduate Hackathon 2026 (Track Data &amp; IA) — Équipe <code>WISD-Team</code> (Youssef &amp; Abderrahim)</strong><br />
  Branche : <code>BRANCH_WISD-Team</code> · Périmètre : Automobile — <strong>Niveau Avancé</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Next.js-14-000000?style=flat-square&logo=next.js&logoColor=white" alt="Next.js 14" />
  <img src="https://img.shields.io/badge/Supabase-PostgreSQL%20%2B%20SQLite%20Fallback-3ECF8E?style=flat-square&logo=supabase&logoColor=white" alt="Supabase" />
  <img src="https://img.shields.io/badge/Pytest-65%2F65%20Passing-16A34A?style=flat-square&logo=pytest&logoColor=white" alt="Pytest 65/65" />
  <img src="https://img.shields.io/badge/Ruff-0%20Errors-16A34A?style=flat-square" alt="Ruff 0 Errors" />
  <img src="https://img.shields.io/badge/Invalid%20Citations-0.00%25-059669?style=flat-square" alt="0% Invalid Citations" />
</p>

---

**VeriClaim** est un prototype complet d’instruction multimodale et d’arbitrage de sinistres automobiles (assureur fictif *VeriClaim Mutual*). Il transforme un dossier hétérogène — formulaire JSON, devis/facture PDF ou TXT, photos de dommages (SVG synthétiques et photos JPG/PNG/VehiDE), et piste audio/transcript optionnelle — en une **décision traçable**, un **score de risque de fraude explicable**, des **citations contractuelles vérifiées** et un **projet de lettre**, tout en imposant une **frontière aveugle stricte** autour de l’arbitre.

> [!IMPORTANT]
> **100 % exécutable sans clé API ni téléchargement externe** : le dépôt fournit un mode fallback local déterministe intégral (`data/sample-claim/`, `data/synthetic-dataset/`, SQLite automatique si Supabase n’est pas configuré) et des connecteurs optionnels vers Gemini Vision / LLM OpenAI-compatible et Supabase PostgreSQL.

---

## Sommaire

1. [Principes non négociables &amp; garanties d’architecture](#1-principes-non-négociables--garanties-darchitecture)
2. [Architecture multimodale &amp; frontière `EvidenceStore`](#2-architecture-multimodale--frontière-evidencestore)
3. [Portail Web Next.js 14 (Aperçu de l’application)](#3-portail-web-nextjs-14-aperçu-de-lapplication)
4. [Installation &amp; exécution reproductibles de zéro](#4-installation--exécution-reproductibles-de-zéro)
5. [Évaluation mesurée (Holdout, perturbations, sécurité &amp; VehiDE)](#5-évaluation-mesurée-holdout-perturbations-sécurité--vehide)
6. [Latence, coût estimé, modèles &amp; licences](#6-latence-coût-estimé-modèles--licences)
7. [Limites connues &amp; pistes d’amélioration](#7-limites-connues--pistes-damélioration)
8. [Structure du dépôt](#8-structure-du-dépôt)

---

## 1. Principes non négociables &amp; garanties d’architecture

- **Coordinateur 100 % déterministe** : l’enchaînement des étapes, le parallélisme `asyncio`, l’isolation des pannes, les retries typés et les 5 états d’erreur (`invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`) sont pilotés par du code statique dans [`VeriClaimOrchestrator`](src/vericlaim/orchestrator/pipeline.py), jamais par un LLM.
- **Frontière aveugle stricte (`EvidenceStore`)** : les spécialistes lisent les pièces brutes et émettent des preuves normalisées validées contre [`contracts/evidence-store.schema.json`](contracts/evidence-store.schema.json). [`BlindArbiter`](src/vericlaim/agents/arbiter.py) et [`enforce_blind_boundary`](src/vericlaim/validators/blind_arbiter_guard.py) refusent toute pièce brute et fonctionnent même après suppression physique du dossier source (`test_dedicated_blind_arbiter_without_any_raw_files`).
- **Zéro citation inventée** : un validateur 3 niveaux ([`citation_validator.py`](src/vericlaim/validators/citation_validator.py)) vérifie l’existence de chaque `evidence_id` (`^ev-[a-z0-9-]+$`) et clause (`C-01`..`C-05`), leur présence dans les preuves invoquées et leur cohérence sémantique avec la décision. Toute citation invalide déclenche `citation_invalid`, une régénération bornée, puis une escalade humaine.
- **Humain dans la boucle &amp; anti-accusation (Clauses `C-03` &amp; `C-04`)** : un score de fraude élevé (`>= 0.60`) oriente vers `fraud_review` avec des signaux factuels neutres (jamais présentés comme preuve de fraude). Une pièce manquante ou illisible oriente vers `human_review` (`fraud_risk = unknown`), jamais vers la fraude.
- **Défense anti-injection &amp; zéro secret dans Git** : [`doc_agent.py`](src/vericlaim/agents/doc_agent.py) et [`audio_agent.py`](src/vericlaim/agents/audio_agent.py) neutralisent les injections de prompt avant extraction ; aucune donnée personnelle, clé API ou image VehiDE n’est stockée dans le dépôt.

---

## 2. Architecture multimodale &amp; frontière `EvidenceStore`

<p align="center">
  <img src="docs/assets/vericlaim-architecture.png" alt="Architecture VeriClaim — Orchestration parallèle et frontière EvidenceStore" width="100%" />
</p>

```mermaid
flowchart LR
    subgraph S1["1. Ingestion & Garde-fous [Déterministe]"]
        A["Dossier JSON + Pièces brutes<br/>(Form, PDF/TXT, Images, Audio)"] --> B["validate_claim_input<br/>+ classify_claim_domain"]
    end

    subgraph S2["2. Spécialistes Parallèles [asyncio]"]
        B --> F["FormAgent"]
        B --> D["DocAgent<br/>(pypdf + anti-injection)"]
        B --> I["ImageAgent<br/>(SVG + VLM / CV local)"]
        B --> AU["AudioAgent<br/>(WAV/JSON + transcript)"]
    end

    subgraph WALL["3. FRONTIÈRE STRICTE EvidenceStore"]
        F & D & I & AU --> V["JSON Schema Draft 2020-12<br/>+ Pydantic v2 Validator<br/>(Zéro pièce brute au-delà)"]
    end

    subgraph S4["4. Raisonnement & Arbitre Aveugle"]
        V --> RAG["ContractRAGAgent<br/>(BM25 + Dense, C-01..C-05)"]
        V --> CONS["ConsistencyAuditorAgent<br/>(Dates, Montants, Zones, Audio)"]
        RAG & CONS --> FRAUD["ExplainableFraudAgent<br/>(Score 0..1, Signal != Preuve)"]
        FRAUD --> ARB["BlindArbiter<br/>+ Validateur Citations 3 niveaux<br/>+ ClaimLetterAgent"]
    end

    subgraph S5["5. Routage & Persistance"]
        ARB --> R1["automatic"]
        ARB --> R2["human_review (C-03)"]
        ARB --> R3["fraud_review (C-04)"]
        R1 & R2 & R3 --> DB["FastAPI + Next.js 14<br/>Supabase PostgreSQL / SQLite"]
    end
```

### Séparation Déterministe vs Probabiliste / IA Optionnelle

| Composant | Nature | Rôle exact |
| --- | --- | --- |
| `validate_claim_input`, `classify_claim_domain`, `VeriClaimOrchestrator` | **100 % Déterministe** | Contrôle d’entrée, graphe statique `asyncio`, retries, timeout, codes d’erreur |
| `FormAgent`, `DocAgent` (`pypdf` + regex + anti-injection), parseur SVG | **100 % Déterministe** | Extraction factuelle structurée et filtrage des lignes d’injection |
| `ImageAgent` (photos JPG/PNG/VehiDE) &amp; `AudioAgent` | **Hybride (IA optionnelle + fallback déterministe)** | VLM / transcription Gemini si configurés dans `.env` ; sinon contrôle qualité (`wave`/dimensions/contraste) + heuristique CV / transcript local |
| `ContractRAGAgent` | **Déterministe / Hybride lexical + dense** | Chunking par clause (`C-01`..`C-05`), `rank_bm25` + cosinus TF-IDF dense local |
| `ConsistencyAuditorAgent` &amp; `ExplainableFraudAgent` | **100 % Déterministe &amp; Calibré** | Recoupement multi-modal (dates, montants, zones, audio) et pondération transparente bornée `[0..1]` |
| `BlindArbiter` &amp; Validateurs (`schema_validator`, `citation_validator`, `blind_arbiter_guard`) | **100 % Déterministe (Arbitre aveugle)** | Décision sans accès aux pièces brutes et rejet bloquant de toute citation absente ou sémantiquement incohérente |

---

## 3. Portail Web Next.js 14 (Aperçu de l’application)

L’interface [`frontend/`](frontend/) offre trois postes complémentaires reliés à l’API FastAPI ([`src/vericlaim/api/`](src/vericlaim/api/)) et persistés dans Supabase PostgreSQL (ou SQLite local) :

| Poste | Capture d’écran | Fonctionnalités clés |
| --- | --- | --- |
| **Instruction en 5 étapes (`/`)** | <img src="docs/assets/ui-instruction.png" alt="Interface Instruction VeriClaim en 5 étapes" width="420" /> | Sélection des dossiers (`CLM-DEMO-001`, `CLM-SYN-001..004`), injection de cas dégradés en un clic (pièce supprimée, date modifiée, fichier corrompu), preuve de la frontière `EvidenceStore`, décision, citations, signaux de fraude, projet de lettre et télémétrie par agent. |
| **File de Revue Humaine HITL (`/review`)** | <img src="docs/assets/ui-review.png" alt="Interface Revue Humaine HITL VeriClaim" width="420" /> | File filtrable `human_review` (C-03) et `fraud_review` (C-04), inspection des signaux sans accusation, décision finale du gestionnaire (`approved` / `rejected` / `need_more_docs`) avec commentaire et montant révisé persistés en base. |
| **Tableau d’Évaluation Holdout (`/evaluation`)** | <img src="docs/assets/ui-evaluation.png" alt="Dashboard Évaluation Holdout VeriClaim" width="420" /> | KPI sur le split Holdout indépendant (24 cas), matrice de confusion fraude, distribution des scores, exemples FP/FN, latence par étape et résultats des perturbations. |

---

## 4. Installation &amp; exécution reproductibles de zéro

### Prérequis
- **Python 3.11+** (testé sous Python 3.12.10)
- **Node.js 18+** / npm (pour le frontend Next.js 14)
- **Optionnel** : Docker &amp; Docker Compose, compte Supabase ou clé Gemini API (aucun requis pour la démo complète locale)

### Option A — Installation locale complète (Windows PowerShell ou Linux/macOS)

1. **Créer l’environnement virtuel et installer les dépendances backend :**

   *Windows PowerShell :*
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python -m pip install pytest pytest-asyncio ruff
   python -m pip install --no-deps -e .
   ```

   *Linux / macOS :*
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt pytest pytest-asyncio ruff
   pip install --no-deps -e .
   ```

2. **Configuration optionnelle `.env` :**
   ```powershell
   Copy-Item .env.example .env
   ```
   > Laissez `.env` vide pour exécuter l’ensemble du pipeline en **mode local déterministe + SQLite**. Pour activer Gemini Vision/LLM ou Supabase PostgreSQL, renseignez uniquement vos clés locales dans `.env` (exclu de Git par [`.gitignore`](.gitignore)).

3. **Vérifier les tests, le linter et générer les rapports d’évaluation :**
   ```powershell
   ruff check src tests
   pytest -v
   python -m vericlaim.evaluation.runner
   ```

4. **Démarrer le Backend FastAPI et le Frontend Next.js :**
   ```powershell
   # Terminal 1 — API FastAPI (http://localhost:8000/docs et /health)
   uvicorn vericlaim.api.main:app --reload --port 8000

   # Terminal 2 — Portail Web Next.js (http://localhost:3000)
   cd frontend
   npm ci
   npm run dev
   ```

### Option B — Lancement via Docker Compose

```powershell
Copy-Item .env.example .env
docker compose up --build
```

- **Portail Web** : `http://localhost:3000`
- **API Swagger** : `http://localhost:8000/docs`
- **Healthcheck (backend de stockage &amp; statut LLM)** : `http://localhost:8000/health`

### Persistance Supabase PostgreSQL &amp; Fallback SQLite

- Le schéma PostgreSQL complet ([`sql/supabase_schema.sql`](sql/supabase_schema.sql)) définit 6 tables (`claims`, `evidence_stores`, `decisions`, `human_reviews`, `agent_runs`, `claim_history`) avec RLS activé et droits CRUD explicites pour `anon`, `authenticated` et `service_role`.
- [`SupabaseClaimRepository`](src/vericlaim/storage/repository.py) gère à la fois les nouvelles clés `sb_publishable_` / `sb_secret_` (en-tête `apikey` sans JWT `Bearer`) et les clés JWT legacy. En l’absence de `.env` ou d’erreur réseau, [`VeriClaimService`](src/vericlaim/api/service.py) bascule automatiquement sur `SQLiteClaimRepository` (`data/cache/vericlaim.db`).

---

## 5. Évaluation mesurée (Holdout, perturbations, sécurité &amp; VehiDE)

<p align="center">
  <img src="docs/assets/vericlaim-metrics.png" alt="Synthèse des métriques d'évaluation VeriClaim" width="100%" />
</p>

### 5.1 Cas de référence visibles (`5/5` — 100 %)

Les 4 cas synthétiques de [`data/synthetic-dataset/`](data/synthetic-dataset/) ainsi que [`data/sample-claim/`](data/sample-claim/) (`CLM-DEMO-001`) obtiennent **100 % de concordance** sur la décision, le routage, les clauses citées, le niveau de risque et le montant éligible (`results/example-decision.json` + `results/evaluation-report.json`) :

| Dossier | Scénario | Décision | Routage | Risque fraude | Montant éligible | Clauses |
| --- | --- | --- | --- | --- | --- | --- |
| `CLM-DEMO-001` | Collision parking + devis 1 850 EUR (franchise 300 EUR) | `covered` | `automatic` | `low` (`0.10`) | `1550 EUR` | `C-01`, `C-05` |
| `CLM-SYN-001` | Collision latérale + devis 1 850 EUR (franchise 300 EUR) | `covered` | `automatic` | `low` (`0.10`) | `1550 EUR` | `C-01`, `C-05` |
| `CLM-SYN-002` | Collision avant, devis manquant | `undetermined` | `human_review` | `unknown` (`0.00`) | `null` | `C-03` |
| `CLM-SYN-003` | 9 800 EUR déclarés vs devis 1 850 EUR daté avant incident | `undetermined` | `fraud_review` | `high` (`0.95`) | `null` | `C-01`, `C-04` |
| `CLM-SYN-004` | Panne mécanique (`third_party_liability`) | `not_covered` | `automatic` | `low` (`0.05`) | `0 EUR` | `C-02` |

### 5.2 Split Holdout indépendant (`24` cas `CLM-HOLD-001..024` disjoints)

Conformément à [`RESULTS_EXPECTATIONS.md`](RESULTS_EXPECTATIONS.md), [`holdout.py`](src/vericlaim/evaluation/holdout.py) génère **24 dossiers disjoints** des cas visibles et [`runner.py`](src/vericlaim/evaluation/runner.py) exporte les mesures vérifiées dans [`results/evaluation-report.json`](results/evaluation-report.json) :

| Catégorie | Métrique mesurée | Valeur observée |
| --- | --- | --- |
| **Décision &amp; routage** | Exactitude décision &amp; routage | **91.67 %** (`22/24`) |
| | Précision `automatic` / `human_review` / `fraud_review` | **92.31 %** / **100.00 %** / **83.33 %** |
| | Taux d’abstention (`undetermined`) | **45.83 %** |
| | **Décisions avec citation invalide** | **0.00 %** (`0/24`) |
| **Détection de fraude** | Seuil de revue (`fraud_review`) / seuil moyen | **`0.60`** / **`0.30`** |
| | Précision / Rappel / F1 | **83.33 %** / **83.33 %** / **83.33 %** |
| | Matrice de confusion (`TP / FP / TN / FN`) | **`5 / 1 / 17 / 1`** |
| | Distribution scores (`[0..0.30[` / `[0.30..0.60[` / `[0.60..1.0]`) | `18 / 0 / 6` (min `0.0`, max `0.97`, médiane `0.10`) |
| **Extraction &amp; preuves** | Exact match global &amp; par champ (`date`, `type`, `montant`, `doc_date`, `image`) | **100.00 %** |
| | Citations existantes dans `EvidenceStore` | **100.00 %** |
| | Citations soutenant réellement la conclusion | **100.00 %** |
| | Erreurs de schéma / régénérations | **`0`** / **`0`** |

- **Exemple de Faux Positif (`CLM-HOLD-023`, score `0.65`)** : assuré maladroit surestimant le sinistre (3 500 EUR vs 1 400 EUR) et confondant avant/arrière dans sa description — orienté de manière appropriée vers une vérification humaine `fraud_review` (résolue en HITL).
- **Exemple de Faux Négatif (`CLM-HOLD-024`, score `0.10`)** : surfacturation collusive cohérente en surface entre formulaire, devis et photos — limite identifiée nécessitant un historique multi-sinistres (`claim_history`) et une grille de barèmes.

### 5.3 Perturbations, robustesse adversariale, audio &amp; échantillon réel VehiDE

- **Perturbations &amp; pannes (`4/4` réussies)** : suppression du devis (`human_review`, `extraction_failed`), date du devis antérieure au sinistre (`fraud_review`), fichier texte corrompu (`low_quality` + `human_review`), crash simulé de `DocAgent` (`extraction_failed` isolé + escalade `human_review`).
- **Tests adverses d’injection (`4/4` bloqués)** : [`test_adversarial_injection.py`](tests/unit/test_adversarial_injection.py) prouve qu’une injection FR/EN dans un devis (`CLM-SYN-003`, `CLM-SYN-004`, injection pure ou payload hostile dans `EvidenceItem.claim`) est neutralisée et ne peut jamais forcer `covered` ni injecter une clause fictive (`C-99`).
- **Modalité Audio (`5/5` tests)** : [`test_audio_agent.py`](tests/unit/test_audio_agent.py) valide le contrôle WAV/JSON, l’assainissement du transcript et la détection de contradiction inter-modale audio vs devis.
- **Benchmark Vision réel sur VehiDE (`results/vehide-benchmark.json`)** : exécuté via Google Colab/Drive sur le split validation officiel (**2 324** images appariées avec `0Val_via_annos.json`, **0** image binaire dans Git) sur un échantillon aléatoire de **30 photos** (`seed=42`). Les 3 premières requêtes VLM Gemini ont correctement identifié zone et confiance (`0.92`–`0.95` : `avant_droit` `severe`, `aile` `minor`, `retroviseur_exterieur` `moderate`), puis le dépassement de quota gratuit Gemini (`HTTP 429`) sur les 27 autres a démontré la **bascule automatique sans crash** vers le fallback CV local (`severity_exact_match_rate: 36.67 %`).

---

## 6. Latence, coût estimé, modèles &amp; licences

| Profil d’exécution | Latence moyenne / dossier | Latence p95 / dossier | Coût estimé / dossier | Remarque |
| --- | --- | --- | --- | --- |
| **Mode déterministe local** (Holdout 24 cas) | **10.85 ms** | **12.42 ms** | **$0.00** | Exécution complète hors ligne (`input_validator` 0.01 ms, `doc_agent` 0.93 ms, `image_agent` 0.78 ms, `schema_validator` 2.63 ms, `contract_rag` 2.29 ms, `blind_arbiter` 0.22 ms). |
| **Mode Cloud LLM / VLM** (Gemini Flash) | ~2–5 s (texte) · ~23.65 s (VLM Colab/Drive) | ~45.16 s (avec timeout/fallback 429) | **~$0.018** | Coût théorique pour 1 appel VLM image + 1 appel synthèse par dossier ; appels VLM soumis aux quotas du fournisseur gratuit. |

### Modèles, datasets &amp; licences

| Ressource | Usage dans VeriClaim | Licence / Source | Stockage Git |
| --- | --- | --- | --- |
| `data/sample-claim/` &amp; `data/synthetic-dataset/` | Démonstration, clauses `C-01`..`C-05`, 4 cas canoniques | Synthétique (kit Hackathon) | Inclus |
| **VehiDE** (`hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection`) | Benchmark vision réel sur 30 photos validation (2 324 annotations appariées) | **Apache 2.0** (Kaggle) | **Exclu** (`.gitignore`, exécuté hors Git sur Drive/Colab ; seul [`results/vehide-benchmark.json`](results/vehide-benchmark.json) est exporté) |
| **Gemini (`gemini-flash-latest`)** | Connecteur VLM / transcription audio optionnel | API Google AI Studio (clé utilisateur dans `.env`) | Clé exclue |
| Stack backend &amp; frontend | `Pydantic v2`, `FastAPI`, `pypdf`, `rank_bm25`, `jsonschema`, `Next.js 14`, `Tailwind CSS` | Licences Open Source permissives (MIT / BSD / Apache 2.0) | Dépendances via `requirements.txt` / `package.json` |

---

## 7. Limites connues &amp; pistes d’amélioration

1. **Analyse raster sans VLM** : en mode 100 % local sans clé API, [`ImageAgent`](src/vericlaim/agents/image_agent.py) vérifie la signature binaire, les dimensions minimales (`>= 64x64 px`) et le contraste Pillow, puis applique une heuristique locale (à ne pas utiliser en production sans VLM ou modèle de détection fine-tuné sur VehiDE).
2. **Fraude collusive cohérente en surface (`CLM-HOLD-024`)** : sans historique inter-sinistres connecté en base (`claim_history`) ni référentiel tarifaire constructeur par pièce, une facture gonflée mais cohérente sur toutes les modalités reste difficile à détecter.
3. **Quotas API gratuits** : sur Gemini gratuit, l’enchaînement rapide de photos haute résolution déclenche `HTTP 429` après quelques images — notre architecture y répond déjà sans crash par bascule automatique vers le fallback local et escalade prudente.
4. **Périmètre contrat** : le RAG contractuel est calibré sur le corpus synthétique automobile (`C-01`..`C-05`) et devrait être indexé sur des conditions générales multi-produits pour une mise en production réelle.

---

## 8. Structure du dépôt

```text
├── contracts/
│   └── evidence-store.schema.json   # Contrat JSON Schema Draft 2020-12 de l'EvidenceStore
├── data/
│   ├── sample-claim/                # CLM-DEMO-001 (SVG + devis + expected-evidence-store.json)
│   ├── synthetic-dataset/           # CLM-SYN-001..004, policies.json, auto-policy-synthetic.md
│   └── vehide/README.md             # Instructions VehiDE local (aucune image dans Git)
├── docs/assets/                     # Schémas d'architecture et captures UI du README
├── frontend/                        # Portail Web Next.js 14 + TypeScript + Tailwind (/, /review, /evaluation)
├── results/
│   ├── example-decision.json        # Décision de référence CLM-SYN-001
│   ├── evaluation-report.json       # Rapport complet Holdout (24 cas) + perturbations + coûts
│   └── vehide-benchmark.json        # Rapport benchmark réel sur échantillon VehiDE (sans image)
├── sql/
│   └── supabase_schema.sql          # Schéma PostgreSQL Supabase (6 tables, index, RLS)
├── src/vericlaim/
│   ├── agents/                      # Form, Doc, Image, Audio, ContractRAG, Consistency, Fraud, BlindArbiter, Letter
│   ├── api/                         # API FastAPI + service métier + routes claims/reviews/metrics
│   ├── evaluation/                  # Holdout (24 cas), perturbations, métriques, runner, vehide_benchmark
│   ├── ingestion/                   # Chargeurs, validation entrante, classifieur domaine auto
│   ├── orchestrator/                # Coordinateur déterministe asyncio + télémétrie
│   ├── schemas/                     # Modèles Pydantic v2 & codes d'erreur obligatoires
│   ├── storage/                     # Connecteur Supabase PostgREST + fallback SQLite
│   └── validators/                  # JSON Schema, validateur citations 3 niveaux, garde-fou arbitre aveugle
├── tests/unit/                      # 65 tests pytest (unitaires, E2E, perturbations, injection, audio, VehiDE)
├── docker-compose.yml               # Déploiement Backend FastAPI + Frontend Next.js
├── BRIEF.md · ARCHITECTURE.md · DATASETS.md · EVALUATION.md · RESULTS_EXPECTATIONS.md · SUBMISSION.md
```
