# Pool the within-state heterogeneity coefficients (theta) across states with the same
# Bayesian hierarchical model as the main pooling (code/12_aggregation.R, main priors).
#
# Input: output/tables/heterogeneity_by_state.csv (code/15_heterogeneity.py), one theta and SE
#   per state x outcome x dimension x version (theta = how much larger the dose x post effect is
#   in high-Z schools, or per within-state SD of Z).
# Model, for each outcome x dimension x version, states k:
#   theta_hat_k ~ N(theta_k, se_k^2),  theta_k ~ N(mu + delta * x_k, sigma_beta^2)
#   no_covariate: delta = 0; covariate: x_k = 1 for a completion requirement without a diploma
#   consequence (CA, NY; PA not pooled), 0 for a graduation requirement (state_mandates.csv,
#   graduation_consequence == "none", the same indicator as the main pooling).
#   alt_app: x_k = 1 if the state has its own aid application for students who cannot file a FAFSA
#   (state_mandates.csv alternative_application: IL, TX, CA, NY, NJ; Louisiana's TOPS application is
#   for U.S. citizens, so 0). Used for the likely-undocumented proxies (Hispanic share, EL share).
# mu: average heterogeneity across states (x_k = 0 states in a covariate model);
# delta: how much the heterogeneity differs where x_k = 1.
#
# Writes output/tables/pooling_heterogeneity.csv.
# Run from the repository root:  Rscript code/16_pool_heterogeneity.R

source(file.path(dirname(normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)))),
                 "12_aggregation.R"))   # functions and paths only (its main block runs under Rscript alone)
set.seed(20261119)

het <- read.csv(file.path(OUTPUT, "tables", "heterogeneity_by_state.csv"))
alt_app <- function() {
  # 1 if the state has an aid application for students who cannot file a FAFSA (not a citizens-only one).
  m <- read.csv(POLICY)
  data.frame(state = m$state, alt_app = as.integer(!grepl("^none", m$alternative_application) &
                                                     !grepl("citizens", m$alternative_application)))
}
het <- merge(merge(het, policy_covariate(), by = "state", all.x = TRUE), alt_app(), by = "state", all.x = TRUE)
stopifnot(!anyNA(het$no_diploma), !anyNA(het$alt_app))
MODELS <- c(no_covariate = "", covariate = "no_diploma", alt_app = "alt_app")   # model -> covariate column

out <- list()
for (key in split(het, list(het$outcome, het$dimension, het$version), drop = TRUE)) {
  d <- key[order(key$state), ]
  for (model in names(MODELS)) {
    x <- MODELS[[model]]
    cov <- nzchar(x)
    X <- if (cov && length(unique(d[[x]])) == 2) cbind(1, d[[x]]) else matrix(1, nrow(d))
    if (cov && ncol(X) == 1) next                       # covariate needs both groups present
    fit <- fit_pool(d$theta, d$theta_se, X, prior_sets(OUTCOME_SCALE[[c(fcr = "fafsa_completion",
                                                                          enroll = "college_enrollment")[[d$outcome[1]]]]])[[MAIN_PRIOR]])
    par <- list(mu = fit$b[, 1], sigma_beta = fit$sigma_beta)
    if (cov) par$delta <- fit$b[, 2]
    for (nm in names(par))
      out[[length(out) + 1]] <- data.frame(
        outcome = d$outcome[1], dimension = d$dimension[1], version = d$version[1],
        model = model, n_states = nrow(d),
        states = paste(d$state, collapse = " "), parameter = nm, t(summarise(par[[nm]])))
  }
}
res <- do.call(rbind, out)
write.csv(res, file.path(OUTPUT, "tables", "pooling_heterogeneity.csv"), row.names = FALSE)
cat(sprintf("Wrote pooling_heterogeneity.csv: %d rows (%d outcome x dimension x version cells)\n",
            nrow(res), length(unique(paste(res$outcome, res$dimension, res$version)))))
show <- res[res$parameter %in% c("mu", "delta"), c("outcome", "dimension", "version", "model", "n_states",
                                                    "parameter", "mean", "q025", "q975", "p_gt0")]
print(show, row.names = FALSE, digits = 3)
