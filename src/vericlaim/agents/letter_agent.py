"""Rédacteur de lettre de sortie traçable basé uniquement sur la décision et l'EvidenceStore (Carte 9)."""

from __future__ import annotations

from vericlaim.schemas.decision import (
    CoverageDecision,
    DecisionOutput,
    DecisionRoute,
    LetterDraft,
)
from vericlaim.schemas.evidence_store import EvidenceStore
from vericlaim.validators.blind_arbiter_guard import enforce_blind_boundary


class ClaimLetterAgent:
    """Génère un projet de lettre (règlement, refus, demande de pièces ou examen) avec citations."""

    name: str = "letter_agent"

    async def draft(
        self,
        decision: DecisionOutput,
        evidence_store: EvidenceStore,
    ) -> LetterDraft:
        """Rédige la lettre de sortie en ne citant que des identifiants vérifiables."""
        store = enforce_blind_boundary(evidence_store)
        valid_ev_ids = store.evidence_ids()
        verified_citations = [
            cit
            for cit in decision.citations
            if (cit.startswith("ev-") and cit in valid_ev_ids) or cit.upper().startswith("C-")
        ]
        citations_line = ", ".join(verified_citations) if verified_citations else "Aucune"

        if decision.decision == CoverageDecision.COVERED and not decision.needs_human_review:
            amount_str = (
                f"{decision.eligible_amount_eur:.2f} EUR"
                if decision.eligible_amount_eur is not None
                else "a confirmer"
            )
            subject = f"Dossier {decision.claim_id} — Accord de prise en charge et reglement"
            body = (
                f"Madame, Monsieur,\n\n"
                f"Suite a l'etude de votre dossier de sinistre automobile {decision.claim_id}, "
                f"nous vous confirmons la prise en charge du sinistre au titre de votre contrat.\n"
                f"Apres application de la franchise contractuelle (Clause C-05), le montant "
                f"eligible retenu pour indemnisation s'eleve a {amount_str}.\n\n"
                f"Motif de la decision : {decision.explanation}\n"
                f"References et preuves verifiees : {citations_line}.\n\n"
                f"Cordialement,\nService Indemnisation VeriClaim"
            )
            return LetterDraft(
                claim_id=decision.claim_id,
                subject=subject,
                body=body,
                tone="approval",
                citations=verified_citations,
            )

        if decision.decision == CoverageDecision.NOT_COVERED:
            subject = f"Dossier {decision.claim_id} — Notification de non-prise en charge"
            body = (
                f"Madame, Monsieur,\n\n"
                f"Apres examen de votre dossier de sinistre {decision.claim_id}, nous ne sommes "
                f"pas en mesure de donner une suite favorable a votre demande d'indemnisation.\n\n"
                f"Motif contractuel : {decision.explanation}\n"
                f"References et preuves verifiees : {citations_line}.\n\n"
                f"Vous disposez de la possibilite de nous transmettre tout element complementaire "
                f"si vous souhaitez un reexamen de votre dossier.\n\n"
                f"Cordialement,\nService Indemnisation VeriClaim"
            )
            return LetterDraft(
                claim_id=decision.claim_id,
                subject=subject,
                body=body,
                tone="decline",
                citations=verified_citations,
            )

        if decision.route == DecisionRoute.FRAUD_REVIEW:
            subject = f"Dossier {decision.claim_id} — Examen complementaire en cours"
            body = (
                f"Madame, Monsieur,\n\n"
                f"Votre dossier de sinistre {decision.claim_id} fait actuellement l'objet d'un "
                f"examen complementaire par un gestionnaire afin de verifier certains elements "
                f"factuels entre les pieces transmises.\n"
                f"Cette verification est une procedure standard et ne prejuge en rien de l'issue "
                f"finale de votre dossier.\n\n"
                f"References examinees : {citations_line}.\n\n"
                f"Nous reviendrons vers vous dans les meilleurs delais.\n\n"
                f"Cordialement,\nService Gestion des Sinistres VeriClaim"
            )
            return LetterDraft(
                claim_id=decision.claim_id,
                subject=subject,
                body=body,
                tone="under_review",
                citations=verified_citations,
            )

        # Par défaut : demande de pièces complémentaires / revue humaine (Clause C-03)
        subject = f"Dossier {decision.claim_id} — Demande de pieces complementaires"
        body = (
            f"Madame, Monsieur,\n\n"
            f"Afin de finaliser l'instruction de votre dossier de sinistre {decision.claim_id}, "
            f"nous avons besoin de pieces justificatives complementaires (notamment un devis de "
            f"reparation detaille et/ou des photographies exploitables des dommages).\n\n"
            f"Motif : {decision.explanation}\n"
            f"References examinees : {citations_line}.\n\n"
            f"Des reception de ces elements, un gestionnaire reprendra l'etude de votre dossier.\n\n"
            f"Cordialement,\nService Gestion des Sinistres VeriClaim"
        )
        return LetterDraft(
            claim_id=decision.claim_id,
            subject=subject,
            body=body,
            tone="request_documents",
            citations=verified_citations,
        )