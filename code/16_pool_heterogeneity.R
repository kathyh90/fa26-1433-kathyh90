# Pool the within-state heterogeneity estimates across states with the same Bayesian hierarchical
# model as the main pooling (code/12_aggregation.R, main priors), following Meager (2019, Sec. V.A).
#
# Input: output/tables/heterogeneity_by_state.csv (code/15_heterogeneity.py), per state x outcome x
#   dimension x version: b (dose x post effect at Z = 0) and theta (additional effect at Z = 1), with SEs.
# Model, for each outcome x dimension x version and each term t in {b, theta}, states k:
#   t_hat_k ~ N(t_k, se_k^2),  t_k ~ N(mu_t, sigma_t^2)
# b and theta get independent parent distributions (fit separately), as in Meager's eq. (3) with
# independence enforced "for tractability". Step 15 does not save the within-state covariance of
# b_hat and theta_hat, so the likelihood treats them as independent too; their sum (the effect at
# Z = 1) is therefore not pooled here.
# No state-level covariates (DECISIONS 2026-12-04: the completion-only-policy and alt_app models are dropped).
#
# Writes (output/tables/):
#   pooling_heterogeneity.csv         mu, sigma_beta, and the predictive effect for a new state
#   pooling_heterogeneity_states.csv  each state's estimate, its shrunk posterior, and omega_k
# Run from the repository root:  Rscript code/16_pool_heterogeneity.R

source(file.path(dirname(normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)))),
                 "12_aggregation.R"))   # functions and paths only (its main block runs under Rscript alone)
set.seed(20261119)

TERMS <- c(b = "beta", theta = "theta")   # pooled term -> estimate column (SE column: <column>_se)
OUTCOME_NAME <- c(fcr = "fafsa_completion", enroll = "college_enrollment")   # step-15 outcome -> OUTCOME_SCALE

het <- read.csv(file.path(OUTPUT, "tables", "heterogeneity_by_state.csv"))
cells <- split(het, list(het$outcome, het$dimension, het$version), drop = TRUE)
main_prior <- function(d) prior_sets(OUTCOME_SCALE[[OUTCOME_NAME[[d$outcome[1]]]]])[[MAIN_PRIOR]]
cell_id <- function(d) data.frame(outcome = d$outcome[1], dimension = d$dimension[1], version = d$version[1])

pool_term <- function(d, term) {
  # Fit one term of one cell; return the hyperparameter rows and the state rows.
  y <- d[[TERMS[[term]]]]; se <- d[[paste0(TERMS[[term]], "_se")]]
  fit <- fit_pool(y, se, matrix(1, nrow(d)), main_prior(d))
  par <- list(mu = fit$b[, 1], sigma_beta = fit$sigma_beta, new_state = predict_new(fit, 1))
  hyper <- do.call(rbind, lapply(names(par), function(nm) cbind(
    cell_id(d), term = term, n_states = nrow(d), states = paste(d$state, collapse = " "),
    parameter = nm, t(summarise(par[[nm]])))))
  s <- t(apply(fit$beta_k, 2, summarise))
  omega <- se^2 / (mean(fit$sigma_beta^2) + se^2)   # weight on mu (Meager eq. 6)
  states <- cbind(cell_id(d), term = term, state = d$state, estimate = y, se = se,
                  shrunk_mean = s[, "mean"], shrunk_q025 = s[, "q025"], shrunk_q975 = s[, "q975"],
                  shrunk_p_gt0 = s[, "p_gt0"], omega_k = omega, lambda_gp = gelman_pardoe(fit, matrix(1, nrow(d))))
  list(hyper = hyper, states = states)
}

res <- lapply(cells, function(d) { d <- d[order(d$state), ]; lapply(names(TERMS), function(t) pool_term(d, t)) })
hyper <- do.call(rbind, lapply(unlist(res, recursive = FALSE), `[[`, "hyper"))
states <- do.call(rbind, lapply(unlist(res, recursive = FALSE), `[[`, "states"))
rownames(hyper) <- rownames(states) <- NULL

write.csv(hyper, file.path(OUTPUT, "tables", "pooling_heterogeneity.csv"), row.names = FALSE)
write.csv(states, file.path(OUTPUT, "tables", "pooling_heterogeneity_states.csv"), row.names = FALSE)
cat(sprintf("Wrote pooling_heterogeneity.csv (%d rows), pooling_heterogeneity_states.csv (%d rows, = %d input rows x 2 terms)\n",
            nrow(hyper), nrow(states), nrow(het)))
stopifnot(nrow(states) == 2 * nrow(het))
show <- hyper[hyper$term == "theta" & hyper$parameter %in% c("mu", "new_state"),
              c("outcome", "dimension", "version", "n_states", "parameter", "mean", "q025", "q975", "p_gt0")]
print(show, row.names = FALSE, digits = 3)
