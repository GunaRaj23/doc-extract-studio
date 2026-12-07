# Doc Extract Studio

Turn an invoice into typed JSON and give reviewers the exact source lines to check. An optional local language model proposes an extraction. Deterministic code checks its structure, evidence, and arithmetic before returning a review report. Neither outcome authorizes payment or updates another system.

## Try it offline

From the repository root, with Python 3.10+. No Python dependencies, API keys, or network are needed for the fixture demo.

```sh
python -m doc_extract demo
python -m doc_extract demo review
python -m unittest discover -s tests -v
```

These are **hand-authored fixture replays**, not model outputs. The clean fixture returns `checks_passed` and links the first item to source line 6. The review fixture returns `needs_review` because the proposed quantity is 40 instead of 4 and the printed invoice total does not reconcile. The latter deliberately exits with code 2.

```text
checks_passed  → schema, evidence and arithmetic checks passed
needs_review   → inspect the proposed values and issue codes
```

## Generate an extraction locally

Install [Ollama](https://ollama.com/download) and start its local server if the desktop app is not already running. Download the [Qwen2.5 1.5B model](https://ollama.com/library/qwen2.5:1.5b) once, then run:

```sh
ollama pull qwen2.5:1.5b
python -m doc_extract extract examples/clean.txt
```

This calls Ollama's [chat endpoint](https://docs.ollama.com/api/chat) at `127.0.0.1:11434` and passes the invoice schema as the [structured output format](https://docs.ollama.com/capabilities/structured-outputs). There is no alternate host, redirect handling, tool list, or credential setup in the code. Use your own trusted local Ollama server. The integration tests mock the HTTP boundary; they do not run inference, so a live model may generate a different result or be flagged.

Already have model output from another source? Validate the raw extraction object without generating anything:

```sh
python -m doc_extract verify examples/clean.txt examples/clean.json
```

Use the shape in `examples/clean.json`, not the entire report wrapper emitted by the CLI. Exit codes: **0** checks passed; **2** well-formed JSON with review issues (report still on stdout); **1** unreadable input, schema failure, or provider failure; **2** is also argparse's conventional invalid-argument code, in which case no report is emitted.

## What the checks catch

| Stage | Checks |
| --- | --- |
| Decode | Required fields, types and bounds, valid calendar date, duplicate and unknown JSON keys. Ambiguous fields can be null. Currency is an explicit supported code, not inferred from a symbol. |
| Cite | Every populated field must provide a unique, verbatim source line. Check values against the cited text and ensure no item reuses a source line. |
| Reconcile | Quantity × unit price = line amount; line amounts sum to subtotal; subtotal + tax = total. Arithmetic uses integer cents. |
| Report | Return original proposed values, per-field issue codes, and 1-based evidence line numbers for side-by-side review. |

The expected input is a short UTF-8 plain-text invoice (up to 16 KB), with an ISO date and currency code, decimal-point prices with two places, one item per line, and amount labels such as subtotal, tax, and total. This is not OCR or a general parser for scanned PDFs, multi-line table rows, currency symbols without codes, tax-inclusive pricing, credits, or discounts.

A cited value can still be semantically wrong: a model could choose the wrong printed identifier or omit an item while staying internally consistent. Document text is passed as data, no actions are exposed to the model, and the generated content is treated as untrusted. Those constraints reduce risk but do not guarantee the model ignores all document instructions. Use synthetic inputs for demos and require human review for real invoices.
