# Research Harness

This package runs reproducible taxonomy-model experiments for the paper topic:
development of taxonomic models of subject areas for a collection of documents.

Dry-run smoke test:

```bash
python3 -m research.run_experiment --config research/configs/twenty_newsgroups.yaml --dry-run --skip-service
```

The dry-run uses a tiny synthetic corpus, writes metrics and figures, and does not call the API service.

Full local service run:

```bash
python3 -m research.run_experiment --config research/configs/twenty_newsgroups.yaml
```

Set `methods.service_enabled: true` in the config when the API and worker are running and the service method should be executed.

The service has changed since the first experiments: results from before 22 December 2026, and the parameters
used for them, are reproduced from commit `6cbc1b9`.

