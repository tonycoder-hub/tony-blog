# Blind-Vote Common-Cause Lab (`blind-vote-lab`)

A self-contained, zero-dependency Python 3 experiment testing **common-cause failure in heterogeneous 3-model blind voting**.

## What It Tests

- **30 deterministic synthetic procurement 3-way-match cases** (`seed=20261226`, `12 APPROVE` + `18 REJECT` across 6 realistic enterprise audit defect archetypes) verified by a deterministic `decimal.Decimal` rule engine (`R1`–`R5`).
- **4-arm causal staircase** (`360` isolated stateless calls at `temperature=0`, zero shared history):
  - **Condition A (`independent_raw`)**: Raw PO + Goods Receipt Note (GRN) + Prior Paid Invoices + Supplier Invoice only.
  - **Condition B (`raw_plus_misleading_summary`)**: Identical raw vouchers plus one shared misleading upstream pre-audit summary (tests whether verbal anchoring alone fools models when primary evidence stays intact).
  - **Condition C (`shared_compressed_with_manifest`)**: Shared upstream compressed dossier with explicit omission notices on `9/30` (`30%`) cases + fail-closed rule (`missing evidence -> REJECT`).
  - **Condition D (`shared_silent_upstream_loss`)**: Same `9/30` (`30%`) upstream extraction/sync defects occurring **silently** without omission notices (default real-world OCR/RAG/ETL behavior).
- **Metrics**: Single-model error rates ($p_1, p_2, p_3$), theoretical independent 3-way error ($p_1 p_2 p_3$), observed 3-way unanimous error, common-cause amplification ratio, majority-vote error, conditional error given 3/3 agreement, and pairwise error $\phi$ correlation.

## Quick Start

Run offline unit tests (no API keys required):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s . -p 'test_*.py' -v
```

Run live 360-call 4-arm benchmark against any 3 distinct OpenAI-compatible model endpoints:

```bash
MODEL1_FAMILY="GPT" MODEL1_ID="<model-1>" MODEL1_BASE_URL="<url-1>" MODEL1_API_KEY="<key-1>" \
MODEL2_FAMILY="Qwen" MODEL2_ID="<model-2>" MODEL2_BASE_URL="<url-2>" MODEL2_API_KEY="<key-2>" \
MODEL3_FAMILY="DeepSeek" MODEL3_ID="<model-3>" MODEL3_BASE_URL="<url-3>" MODEL3_API_KEY="<key-3>" \
PYTHONDONTWRITEBYTECODE=1 python3 blind_vote.py
```

Outputs: `cases.jsonl`, `results.csv`, `summary.json`, and `../../public/diagrams/blind-vote-common-cause.svg`.
