# The Hillstrom email experiment

[Study description](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html) · [Direct gzip download](https://github.com/maks-sh/scikit-uplift-data/releases/download/hillstrom-v1/hillstorm_no_indices.csv.gz)

The release has 64,000 assignments and 12 fields. Outcomes cover two weeks. The labels refer to merchandise categories. Customer gender is unknown.

- The real run downloads the compressed file into `data/raw/hillstrom.csv.gz` once.
- To use an existing file, pass `--csv` followed by its path. Both the plain CSV and gzip work.
- The loader checks the ordered content against a SHA-256 reference. Keep the row order intact. A technical row ID is assigned by source position.
- The synthetic run generates a separate sample locally. Raw data, fitted models and individual predictions are excluded from version control.
