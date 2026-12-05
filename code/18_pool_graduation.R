# Pool the graduation-outcome estimates (code/17_graduation.py) across states with the same
# Bayesian hierarchical model as the main pooling (code/12_aggregation.R).
#
# Input: output/tables/graduation_by_state.csv, the dose x post coefficient on the federal 4-year ACGR
#   (0-1) per state, common window (main input) and Deneault's window (sensitivity).
# Model, states k:  beta_hat_k ~ N(beta_k, se_k^2),  beta_k ~ N(mu + delta * completion_only_k, sigma_beta^2),
#   no_covariate (delta = 0) and covariate (CA, NY = 1) models, all three prior sets of step 12.
# Prior scale: the enrollment scale (0.5), since a graduation effect, like an enrollment effect, is a
#   downstream share of the FAFSA effect on a rate near its ceiling (mean pre-mandate ACGR about 0.9).
#
# Writes output/tables/pooling_graduation_hyper.csv, pooling_graduation_states.csv,
# pooling_graduation_loo.csv (same columns as the step-12 files).
# Run from the repository root:  Rscript code/18_pool_graduation.R

source(file.path(dirname(normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)))),
                 "12_aggregation.R"))   # functions and paths only
set.seed(20261120)
OUTCOME_SCALE[["graduation"]] <- OUTCOME_SCALE[["college_enrollment"]]
COVARIATE_MODEL <- "completion_only"   # step 12's functions with the single completion-only-policy covariate (not the joint model)

read_graduation <- function(spec = MAIN_INPUT) {
  # One row per state from one step-17 specification, with the policy covariate.
  g <- read.csv(file.path(OUTPUT, "tables", "graduation_by_state.csv"))
  est <- merge(transform(g[g$spec == spec, c("state", "beta", "se")], outcome = "graduation"),
               policy_covariate(), by = "state", all.x = TRUE)
  stopifnot(!anyNA(est$completion_only), !anyDuplicated(est$state))
  message(sprintf("%s, graduation: %d states (%s)", spec, nrow(est), paste(sort(est$state), collapse = " ")))
  attr(est, "spec") <- spec
  est
}

est    <- read_graduation()
hyper  <- rbind(hyper_rows(est), hyper_rows(read_graduation(SENSITIVITY_INPUT), priors = MAIN_PRIOR))
states <- state_rows(est)
loo    <- loo_rows(est)
for (x in list(list(hyper, "hyper"), list(states, "states"), list(loo, "loo")))
  write.csv(x[[1]], file.path(OUTPUT, "tables", sprintf("pooling_graduation_%s.csv", x[[2]])), row.names = FALSE)
cat(sprintf("Wrote pooling_graduation_{hyper,states,loo}.csv: %d, %d, %d rows\n", nrow(hyper), nrow(states), nrow(loo)))
print(hyper[hyper$prior == MAIN_PRIOR & hyper$parameter %in% c("mu", "sigma_beta", "delta", "new_state"),
            c("input_spec", "model", "n_states", "parameter", "mean", "q025", "q975", "p_gt0")], row.names = FALSE, digits = 3)
print(unique(states[, c("model", "omega_bar", "lambda_gp")]), row.names = FALSE, digits = 3)
print(loo[!loo$inside_95, c("dropped", "beta", "pred_q025", "pred_q975")], row.names = FALSE, digits = 3)
