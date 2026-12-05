# Cross-check 12_aggregation.R against baggr (Wiecek & Meager), which fits the same Rubin model by MCMC (Stan).
#
# Fits baggr's "rubin" model to the same inputs with the main priors of 12_aggregation.R, which
# baggr expresses exactly (scale s = 1 for FAFSA completion, 0.5 for enrollment):
#   prior_hypermean = normal(0, s), prior_hypersd = normal(0, 0.5 s) (baggr's hyper-SD is constrained >= 0,
#   so this is Half-Normal(0, 0.5 s)), and in the covariate model prior_beta = normal(0, slope SD) on every slope
#   (the ridge prior, 0.05 s), with the traits centered exactly as in 12_aggregation.R (cov_design, cov_x).
# baggr's names differ: its hypermean is `tau` (our mu), its hyper-SD `sigma_tau` (our sigma_beta),
# its covariate coefficients `beta` (our delta_*). The sensitivity priors are not checked
# (baggr's prior_hypersd allows only normal or uniform, and its hypermean prior cannot be flat).
#
# Input:  output/tables/pooling_hyper.csv (from 12_aggregation.R), plus its inputs
# Output: output/tables/pooling_baggr_check.csv   one row per outcome x model x parameter:
#         exact (12_aggregation.R) vs. baggr mean and 95% interval, and `match`
#         (|mean difference| < 0.1 posterior SD and both 95% bounds within 0.2 posterior SD).
#         40,000 iterations per chain: at 10,000, MCMC noise in the 97.5% tail of sigma_beta exceeded the tolerance.
#
# baggr was archived on CRAN on 2026-11-01. Install the last release (0.8.2) from the archive:
#   install.packages(c("rstan", "rstantools", "StanHeaders", "RcppParallel", "RcppEigen",
#                      "bayesplot", "forestplot", "ggplotify", "ggrepel", "gridExtra"))
#   install.packages("https://cran.r-project.org/src/contrib/Archive/baggr/baggr_0.8.2.tar.gz",
#                    repos = NULL, type = "source")
# Run from the repository root:  Rscript code/13_baggr_check.R

suppressPackageStartupMessages(library(baggr))
source(file.path(dirname(normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)))),
                 "12_aggregation.R"))   # inputs, covariate model and paths; runs nothing
set.seed(20261113)
TABLES <- file.path(OUTPUT, "tables")
INPUT  <- MAIN_INPUT   # the main pooled input of 12_aggregation.R (e = -3 ... 0 in every state)

summarise4 <- function(draws) summarise(draws)[c("mean", "sd", "q025", "q975")]

fit_baggr <- function(d, o, covariate) {
  # baggr Rubin model on one outcome's states d; baggr requires the columns tau (state estimate), se, group.
  # The covariate model passes the centered traits of 12_aggregation.R (cov_x) as baggr covariates.
  s <- OUTCOME_SCALE[[o]]
  data <- data.frame(group = d$state, tau = d$beta, se = d$se)
  args <- list(model = "rubin", pooling = "partial",
               prior_hypermean = normal(0, s), prior_hypersd = normal(0, 0.5 * s),
               iter = 40000, chains = 4, control = list(adapt_delta = 0.99),
               refresh = 0, seed = 20261113)
  cd <- if (covariate) cov_design(d, o)
  if (covariate) {
    data <- cbind(data, cov_x(cd, d)[, cd$vars, drop = FALSE])
    args <- c(args, list(covariates = cd$vars, prior_beta = normal(0, cd$slope_sd)))
  }
  list(fit = suppressMessages(do.call(baggr, c(list(data), args))), cd = cd)
}

baggr_draws <- function(m, covariate) {
  # Draws of the parameters reported in pooling_hyper.csv: mu, sigma_beta, slopes, and predictions for a new
  # state at the average traits (all centered traits 0), then CT and PA.
  fit <- m$fit
  te <- treatment_effect(fit, message = FALSE)
  hold <- state_covariates()
  hold <- hold[hold$state %in% HOLDOUT, ]
  # Predictive draws, one column per new state. With newdata, effect_draw returns [1 x rows x draws];
  # without covariates, every new state has the same predictive distribution.
  pred <- if (covariate) {
    z <- hold[intersect(m$cd$vars, names(hold))]                         # CT, PA traits (no nuisance)
    z <- rbind(as.data.frame(as.list(m$cd$center))[names(z)], z)        # new state at the average traits first
    new <- as.data.frame(cov_x(m$cd, z)[, m$cd$vars, drop = FALSE])     # missing nuisance set to its center
    t(effect_draw(fit, newdata = new, message = FALSE)[1, , ])
  } else replicate(nrow(hold) + 1, effect_draw(fit, message = FALSE))
  out <- list(mu = as.vector(te$tau), sigma_beta = as.vector(te$sigma_tau), new_state = pred[, 1])
  for (k in seq_len(nrow(hold))) out[[paste0("predict_", hold$state[k])]] <- pred[, k + 1]
  if (covariate) {
    fe <- fixed_effects(fit)
    for (j in seq_along(m$cd$vars)) out[[slope_names(m$cd)[j]]] <- as.vector(fe[, j])
  }
  out
}

# ---- Main ----------------------------------------------------------------------------------
est   <- read_estimates(INPUT)
exact <- read.csv(file.path(TABLES, "pooling_hyper.csv"))
exact <- exact[exact$input_spec == INPUT & exact$prior == "main", ]
rows  <- list()
for (o in unique(exact$outcome)) for (m in unique(exact$model[exact$outcome == o])) {
  cov <- m == "covariate"
  fb <- fit_baggr(est[est$outcome == o, ], o, cov)
  rhat <- max(rstan::summary(fb$fit$fit)$summary[, "Rhat"], na.rm = TRUE)
  draws <- baggr_draws(fb, cov)
  for (p in names(draws)) {
    e <- exact[exact$outcome == o & exact$model == m & exact$parameter == p, ]
    b <- summarise4(draws[[p]])
    rows[[length(rows) + 1]] <- data.frame(
      outcome = o, model = m, parameter = p,
      exact_mean = e$mean, exact_q025 = e$q025, exact_q975 = e$q975,
      baggr_mean = b[["mean"]], baggr_q025 = b[["q025"]], baggr_q975 = b[["q975"]],
      max_rhat = rhat,
      match = abs(b[["mean"]] - e$mean) < 0.1 * e$sd &&
              abs(b[["q025"]] - e$q025) < 0.2 * e$sd && abs(b[["q975"]] - e$q975) < 0.2 * e$sd)
  }
}
check <- do.call(rbind, rows)
write.csv(check, file.path(TABLES, "pooling_baggr_check.csv"), row.names = FALSE)
print(check[, c("outcome", "model", "parameter", "exact_mean", "baggr_mean", "max_rhat", "match")],
      row.names = FALSE, digits = 3)
message(sprintf("%d of %d parameters match", sum(check$match), nrow(check)))
