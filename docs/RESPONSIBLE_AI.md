# Responsible AI
- **Disclosure:** the app and every document are labelled synthetic; answers are AI-generated and
  must show verified sources or abstain.
- **No automated high-stakes decisions:** the assistant informs; it never approves leave, pay,
  hiring, performance or disciplinary outcomes (`facts.yaml → ai_usage.automated_employment_decisions: prohibited`).
- **Grounding over fluency:** unverified claims are withheld; "I don't know" is a correct outcome.
- **Privacy:** confidential/restricted/unknown data stays local (ADR 0004); no real personal data.
- **Bias/limitations:** small CPU models make mistakes; evaluation reports per-category failures
  and sample sizes; judge-model bias disclosed (P7).
- **Escalation:** users are pointed to the owning department for decisions or disputes.
- **Free-tier caution:** Gemini free tier may use inputs for product improvement with human
  review — hence only public synthetic data could ever be sent, after the Phase 6 gate.
