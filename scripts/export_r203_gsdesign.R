# R2-03 G1/G2/G3 reference export from the pinned gsDesign build.
#
# Usage (one process, single-threaded BLAS/OpenMP):
#   Rscript --vanilla scripts/export_r203_gsdesign.R <output-dir>
#
# The design matches production (docs/specs/reference-oracle-inventory.md §3):
# equal information times t_i = i/K, symmetric rejection |Z_i| > b_i and total
# two-sided Lan-DeMets O'Brien-Fleming spending A(t) = 2*Phi(-z_(1-alpha/2)/sqrt(t)),
# split equally between the tails. The classical O'Brien-Fleming design
# b_i = C*sqrt(K/i) (Jennison-Turnbull C_B, R_B; G2) is exported separately.
#
# gsDesign 4.0.0's spending branch sizes through gsI, which receives neither the
# caller's tol nor r, and then rejects its own result against the caller's tol
# ("False positive rates not achieved" at tol = 1e-10). So this exporter calls the
# underlying routines directly: gsBound for boundaries (tol, r honoured),
# gsProbability for null and alternative crossing probabilities, and uniroot for
# the drift that gives the target directional (upper) first-exit power. gsDesign()
# itself, at its default tol, is kept as a cross-check column.

args <- commandArgs(trailingOnly = TRUE)
out_dir <- if (length(args) >= 1) args[[1]] else "."
dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)

stopifnot(as.character(getRversion()) == "4.6.2")
stopifnot(as.character(packageVersion("gsDesign")) == "4.0.0")
stopifnot(identical(
  packageDescription("gsDesign")$RemoteSha,
  "d15fcff2e16f252f4b4e3963c89120abe1fc5cb6"
))
suppressPackageStartupMessages(library(gsDesign))
options(gsDesign.quadrature = "jt")
stopifnot(gsDesign:::gsQuadratureMethod() == 0L)

ALPHAS <- c(0.01, 0.05, 0.10) # total two-sided alpha
POWERS <- c(0.80, 0.90)
KS <- 1:20
RESOLUTIONS <- c(32L, 64L, 80L) # 80 is the largest r gsDesign accepts
BOUND_TOL <- 1e-10 # gsBound absolute crossing-probability tolerance
ROOT_TOL <- 1e-14 # uniroot tolerance on the relative information scale

g17 <- function(x) ifelse(is.finite(x), sprintf("%.17g", x), as.character(x))

write_table <- function(rows, name) {
  df <- do.call(rbind, rows)
  num <- vapply(df, is.double, logical(1))
  df[num] <- lapply(df[num], g17)
  write.csv(df, file.path(out_dir, name), row.names = FALSE, quote = FALSE)
}

ld_cumulative_spend <- function(alpha_total, t) {
  2 * pnorm(qnorm(alpha_total / 2, lower.tail = FALSE) / sqrt(t), lower.tail = FALSE)
}

# gsDesign spending-function wrapper (per-side alpha in, per-side spend out),
# used only for the gsDesign() default-tol cross-check.
half_total_obf <- function(alpha, t, param = NULL) {
  out <- sfLDOF(2 * alpha, t, param = 1)
  out$spend <- pnorm(qnorm(alpha, lower.tail = FALSE) / sqrt(t), lower.tail = FALSE)
  out$name <- "Half of total two-sided Lan-DeMets OBF spending"
  out$sf <- half_total_obf
  out
}

upper_power <- function(info, t, a, b, r) {
  p <- gsProbability(k = length(t), theta = 1, n.I = info * t, a = a, b = b, r = r)
  sum(p$upper$prob)
}

# Smallest information (relative to the fixed design) giving the target upper
# first-exit power for fixed z-boundaries; theta = 1 per unit information.
solve_inflation <- function(t, a, b, r, alpha_total, power) {
  n_fix <- (qnorm(alpha_total / 2, lower.tail = FALSE) + qnorm(power))^2
  f <- function(ratio) upper_power(ratio * n_fix, t, a, b, r) - power
  root <- uniroot(f, c(0.9, 1.6), tol = ROOT_TOL, maxiter = 500)
  alt <- gsProbability(k = length(t), theta = 1, n.I = root$root * n_fix * t, a = a, b = b, r = r)
  list(
    inflation = root$root, n_fix = n_fix, power_residual = sum(alt$upper$prob) - power,
    alt_lower_total = sum(alt$lower$prob), iterations = root$iter, estim_prec = root$estim.prec,
    alt_upper = as.vector(alt$upper$prob), alt_lower = as.vector(alt$lower$prob)
  )
}

gsdesign_default_inflation <- function(K, t, alpha_total, power, sfu) {
  if (K < 2) {
    return(NA_real_)
  }
  tryCatch(
    {
      d <- gsDesign(
        k = K, test.type = 2, alpha = alpha_total / 2, beta = 1 - power,
        n.fix = 1, timing = t, sfu = sfu
      )
      max(d$n.I) / d$n.fix
    },
    error = function(e) NA_real_
  )
}

ld_looks <- list()
ld_sizing <- list()
cl_design <- list()
cl_sizing <- list()

for (r in RESOLUTIONS) {
  for (alpha_total in ALPHAS) {
    for (K in KS) {
      t <- seq_len(K) / K
      cum <- ld_cumulative_spend(alpha_total, t)
      inc_side <- diff(c(0, cum)) / 2
      bd <- gsBound(I = t, trueneg = inc_side, falsepos = inc_side, tol = BOUND_TOL, r = r)
      null <- gsProbability(k = K, theta = 0, n.I = t, a = bd$a, b = bd$b, r = r)
      up0 <- as.vector(null$upper$prob)
      lo0 <- as.vector(null$lower$prob)
      ld_looks[[length(ld_looks) + 1]] <- data.frame(
        design = "lan_demets_obf", resolution = r, alpha_total = alpha_total, K = K,
        look = seq_len(K), t = t, target_cumulative = cum, target_increment_per_side = inc_side,
        z_upper = bd$b, z_lower = bd$a, null_upper_increment = up0, null_lower_increment = lo0,
        null_cumulative = cumsum(up0 + lo0), nominal_p = 2 * pnorm(bd$b, lower.tail = FALSE),
        gsbound_error = if (is.null(bd$error)) NA_integer_ else bd$error
      )
      for (power in POWERS) {
        s <- solve_inflation(t, bd$a, bd$b, r, alpha_total, power)
        ld_sizing[[length(ld_sizing) + 1]] <- data.frame(
          design = "lan_demets_obf", resolution = r, alpha_total = alpha_total, power = power,
          K = K, inflation = s$inflation, n_fix = s$n_fix, power_residual = s$power_residual,
          alt_lower_total = s$alt_lower_total, root_iterations = s$iterations,
          root_estim_prec = s$estim_prec,
          gsdesign_default_tol_inflation = gsdesign_default_inflation(
            K, t, alpha_total, power, half_total_obf
          )
        )
      }

      # Classical O'Brien-Fleming: b_i = C*sqrt(K/i), total two-sided crossing alpha.
      shape <- sqrt(K / seq_len(K))
      crossing <- function(C) {
        p <- gsProbability(k = K, theta = 0, n.I = t, a = -C * shape, b = C * shape, r = r)
        sum(p$upper$prob) + sum(p$lower$prob)
      }
      z_fixed <- qnorm(alpha_total / 2, lower.tail = FALSE)
      croot <- uniroot(function(C) crossing(C) - alpha_total, c(z_fixed - 1e-9, z_fixed + 2),
        tol = 1e-15, maxiter = 500
      )
      C <- croot$root
      cl_design[[length(cl_design) + 1]] <- data.frame(
        design = "classical_obf", resolution = r, alpha_total = alpha_total, K = K,
        C_B = C, null_crossing_residual = crossing(C) - alpha_total,
        root_iterations = croot$iter,
        gsdesign_default_tol_C_B = if (K < 2) NA_real_ else tryCatch(
          gsDesign(k = K, test.type = 2, alpha = alpha_total / 2, beta = 0.2, sfu = "OF")$upper$bound[K],
          error = function(e) NA_real_
        )
      )
      for (power in POWERS) {
        s <- solve_inflation(t, -C * shape, C * shape, r, alpha_total, power)
        cl_sizing[[length(cl_sizing) + 1]] <- data.frame(
          design = "classical_obf", resolution = r, alpha_total = alpha_total, power = power,
          K = K, R_B = s$inflation, n_fix = s$n_fix, power_residual = s$power_residual,
          alt_lower_total = s$alt_lower_total, root_iterations = s$iterations,
          gsdesign_default_tol_R_B = gsdesign_default_inflation(K, t, alpha_total, power, "OF")
        )
      }
    }
  }
}

write_table(ld_looks, "ld_obf_looks.csv")
write_table(ld_sizing, "ld_obf_inflation.csv")
write_table(cl_design, "classical_obf_constants.csv")
write_table(cl_sizing, "classical_obf_inflation.csv")
writeLines(
  c(
    paste("R", as.character(getRversion())),
    paste("gsDesign", as.character(packageVersion("gsDesign"))),
    paste("gsDesign RemoteSha", packageDescription("gsDesign")$RemoteSha),
    paste("gsDesign Built", packageDescription("gsDesign")$Built),
    paste("quadrature", getOption("gsDesign.quadrature")),
    paste("BOUND_TOL", BOUND_TOL), paste("ROOT_TOL", ROOT_TOL),
    capture.output(sessionInfo())
  ),
  file.path(out_dir, "session.txt")
)
cat("wrote", out_dir, "\n")
