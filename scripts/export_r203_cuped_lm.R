# R2-03 G4, second producer: R/stats lm on the exact rows of the statsmodels fixture.
#
#   python scripts/export_r203_cuped.py --rows-dir <rows-dir>
#   Rscript --vanilla scripts/export_r203_cuped_lm.R <rows-dir> <output.json>
#
# <rows-dir> holds k2.csv and k3.csv: the rows stored in
# app/backend/tests/fixtures/statistical_oracle/cuped_multi_covariate.json, written
# by the first command. The output is committed as cuped_multi_covariate_lm.json
# beside that fixture. Base R only (stats, tools, utils): no packages, no project code.

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) {
  stop("usage: Rscript --vanilla export_r203_cuped_lm.R <rows-dir> <output.json>")
}
rows_dir <- args[1]
output <- args[2]
script <- sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)[1])

quoted <- function(x) paste0('"', x, '"')
number <- function(x) quoted(sprintf("%.17g", x))
json_array <- function(x) paste0("[", paste(x, collapse = ", "), "]")
json_rows <- function(m) {
  paste0("        ", apply(m, 1, function(row) json_array(number(row))), collapse = ",\n")
}
digest <- function(path) unname(tools::sha256sum(path))

case <- function(k) {
  path <- file.path(rows_dir, sprintf("k%d.csv", k))
  data <- utils::read.csv(path, colClasses = "numeric")
  covariates <- paste0("X", seq_len(k))
  stopifnot(identical(names(data), c("T", covariates, "y")))
  formula <- stats::as.formula(paste("y ~", paste(c("T", covariates), collapse = " + ")))
  fit <- stats::lm(formula, data = data)
  table <- cbind(summary(fit)$coefficients, stats::confint(fit, level = 0.95))
  stopifnot(identical(rownames(table), c("(Intercept)", "T", covariates)), ncol(table) == 6)
  paste(c(
    sprintf('    "k%d": {', k),
    sprintf('      "input_csv_sha256": %s,', quoted(digest(path))),
    sprintf('      "n": %d,', nrow(data)),
    sprintf('      "fit_rows": %s,', json_array(quoted(c("intercept", "T", covariates)))),
    '      "fit_columns": ["coefficient", "standard_error", "t", "p", "ci_lower", "ci_upper"],',
    '      "fit": [',
    json_rows(table),
    "      ],",
    sprintf('      "residual_df": %d,', stats::df.residual(fit)),
    sprintf('      "sse": %s,', number(stats::deviance(fit))),
    '      "coefficient_covariance": [',
    json_rows(stats::vcov(fit)),
    "      ]",
    "    }"
  ), collapse = "\n")
}

lines <- c(
  "{",
  '  "schema_version": 1,',
  '  "producer": {',
  '    "label": "R/stats lm on the rows of cuped_multi_covariate.json",',
  sprintf('    "r_version": %s,', quoted(R.version.string)),
  sprintf('    "platform": %s,', quoted(R.version$platform)),
  '    "exporter": "scripts/export_r203_cuped_lm.R",',
  sprintf('    "exporter_sha256": %s,', quoted(digest(script))),
  '    "command": "Rscript --vanilla scripts/export_r203_cuped_lm.R <rows-dir> <output.json>",',
  '    "calls": ["lm(y ~ T + X1 + ... + Xk)", "summary", "confint(level = 0.95)", "vcov", "df.residual", "deviance"]',
  "  },",
  '  "cases": {',
  paste0(case(2), ","),
  case(3),
  "  }",
  "}"
)
connection <- file(output, open = "wb")
writeLines(lines, connection, sep = "\n")
close(connection)
