# Pool the state estimates with a Bayesian hierarchical model (Meager 2019, AEJ: Applied).
#
# Inputs (written by 06_first_stage.py and 08_reduced_form.py):
#   output/tables/first_stage_by_state.csv    beta, se per state and spec (FAFSA completion)
#   output/tables/reduced_form_by_state.csv   beta, se per state and spec (college enrollment)
# Input spec (DECISIONS 2026-11-15): common_window (e = -3 ... 0 in every state, so every state's
# estimate has the same pre-period baseline and post class); sensitivity: main (Deneault's window,
# e = -4 ... +1 where available, so windows differ across states), main prior only.
#   data/policy/state_mandates.csv            state policy traits -> state-level covariates (state_covariates)
#
# Model, for each outcome, states k = 1..K:
#   beta_hat_k ~ N(beta_k, se_k^2)       (state estimate, SE treated as known)
#   beta_k ~ N(mu, sigma_beta^2)                         (no_covariate model)
#   beta_k ~ N(mu + (Z_k - Zbar)'delta, sigma_beta^2)    (covariate model, COVARIATE_MODEL = "joint", DECISIONS
#     2026-12-04: the policy traits JOINT_COVARIATES, centered within the outcome's states, so mu is the average
#     fitted effect; Meager 2019, Sec. V.B)
# mu = hypermean (average effect), sigma_beta = hyper-SD, delta = slopes on the traits.
# Main priors (weakly informative, on the 0-1 dose scale; all scales halved for enrollment):
#   mu ~ N(0, 1), sigma_beta ~ Half-Normal(0, 0.5), each slope delta_j ~ N(0, 0.05^2) (ridge, SLOPE_SDS["main"]).
# Sensitivity: flat mu with uniform(0, 1) sigma_beta (BDA3 default); half-Cauchy(0, 0.05) sigma_beta. The ridge
# prior on the slopes is kept in every prior set. Step 18 sets COVARIATE_MODEL = "completion_only": the
# single, uncentered completion-only-policy indicator with delta ~ N(0, 0.5^2) (flat in the flat set).
# The posterior is exact: sigma_beta is drawn from its marginal on a fine grid, then (mu, delta) and
# beta_k from their normal conditionals (Gelman et al., BDA3 ch. 5). Base R only.
# Pooling metrics: omega_k = se_k^2 / (sigma_beta^2 + se_k^2) (Meager eq. 6) at the posterior mean of
# sigma_beta^2, its average omega_bar, and Gelman & Pardoe's (2006) lambda (Meager eq. 8).
#
# Outputs (output/tables/, output/figures/):
#   pooling_hyper.csv       mu, slopes, sigma_beta, and predicted effects for CT, PA and a new state (both inputs)
#   pooling_states.csv      each state's estimate, its posterior (shrunk) effect, and pooling metrics (both models)
#   pooling_loo.csv         leave-one-state-out: predicted effect of the dropped state vs. its estimate
#   pooling_forest.pdf/.png covariate model (PDF in output/paper/figures): state estimates, shrunk effects, each state's fitted center, and mu
#                           (the paper's Figure 3; PDF for the paper, PNG for pooling_summary.md)
#   pooling_covariates_joint.csv  the covariate model at each slope prior in SLOPE_SDS (tight, main, loose):
#                           mu, one slope per covariate, sigma_beta
#   pooling_covariates_joint.pdf/.png  slopes with 95% intervals by outcome and slope prior
#   policy_traits.csv       the joint model's four policy traits (state_covariates) for all 15 mandate states (NA where
#                           a trait does not apply: Maryland has no student requirement), so
#                           the paper's Table 1 (10_export_tables.py) shows exactly the coding the model uses
#
# Run from the repository root:  Rscript code/12_aggregation.R

set.seed(20261113)

# ---- Paths (mirror code/config.py) ---------------------------------------------------------
script_dir <- function() {
  # Folder of this script when run with Rscript; fall back to code/ under the working directory.
  arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
  if (length(arg)) dirname(normalizePath(sub("^--file=", "", arg))) else file.path(getwd(), "code")
}
ROOT   <- dirname(script_dir())
OUTPUT <- file.path(ROOT, "output")
PAPER_FIGURES <- file.path(OUTPUT, "paper", "figures")   # PDFs the paper reads
POLICY <- file.path(ROOT, "data", "policy", "state_mandates.csv")

N_DRAWS  <- 20000                               # posterior draws per model
SIGMA_GRID <- seq(0, 1, length.out = 5001)[-1]  # effects are on a 0-1 rate scale, so sigma_beta < 1
HOLDOUT  <- c("CT", "PA")                       # no post-mandate data yet: out-of-sample predictions
MAIN_INPUT <- "common_window"                   # step 6/8 spec pooled in the main analysis
SENSITIVITY_INPUT <- "main"                     # Deneault's window, differs across states

# Prior scale by outcome: the enrollment effects are smaller, so all prior scales are halved.
OUTCOME_SCALE <- c(fafsa_completion = 1, college_enrollment = 0.5)

prior_sets <- function(s) {
  # Prior sets for an outcome with scale s. b_sd: prior SDs of (mu, delta), Inf = flat.
  # log_sigma: log prior density of sigma_beta, up to a constant.
  list(
    main           = list(b_sd = c(1, 0.5) * s, log_sigma = function(t) dnorm(t, 0, 0.5 * s, log = TRUE)),
    flat_uniform   = list(b_sd = c(Inf, Inf),    log_sigma = function(t) 0 * t),
    half_cauchy_05 = list(b_sd = c(1, 0.5) * s, log_sigma = function(t) dcauchy(t, 0, 0.05, log = TRUE))
  )
}
MAIN_PRIOR <- "main"

# ---- Inputs --------------------------------------------------------------------------------
read_estimates <- function(spec = MAIN_INPUT) {
  # One row per state x outcome from one step-6/8 specification, with the state traits (state_covariates).
  fs <- read.csv(file.path(OUTPUT, "tables", "first_stage_by_state.csv"))
  rf <- read.csv(file.path(OUTPUT, "tables", "reduced_form_by_state.csv"))
  fs <- transform(fs[fs$spec == spec, c("state", "beta", "se")], outcome = "fafsa_completion")
  rf <- transform(rf[rf$spec == spec, c("state", "beta", "se")], outcome = "college_enrollment")
  est <- merge(rbind(fs, rf), state_covariates(), by = "state", all.x = TRUE)
  stopifnot(!anyNA(est[JOINT_COVARIATES]), !anyDuplicated(est[c("state", "outcome")]))
  for (o in unique(est$outcome))
    message(sprintf("%s, %s: %d states (%s)", spec, o, sum(est$outcome == o),
                    paste(sort(est$state[est$outcome == o]), collapse = " ")))
  attr(est, "spec") <- spec
  est
}

policy_covariate <- function() {
  # Completion-only policy: x_k = 1 when the mandate does not withhold the diploma (CA, NY, PA).
  m <- read.csv(POLICY)
  data.frame(state = m$state, completion_only = as.integer(m$graduation_consequence == "none"))
}

# Joint covariate model (DECISIONS 2026-12-04): the policy traits fit together, each slope ~ N(0, slope_sd^2)
# (Bayesian ridge). SLOPE_SDS are on the FAFSA scale and, like every other prior, multiplied by OUTCOME_SCALE
# (halved for enrollment); "main" is the main prior, "tight" and "loose" are sensitivity checks.
JOINT_COVARIATES <- c("completion_only", "alt_app", "lea_assist", "staff_waiver")
SLOPE_SDS        <- c(tight = 0.025, main = 0.05, loose = 0.10)
COVARIATE_MODEL  <- "joint"   # covariate model of hyper_rows/state_rows; 18_pool_graduation.R sets "completion_only"

staff_waives <- function(waiver_by) {
  # Same rule as 10_export_tables.waiver_tier's 'School or district staff' tier: school or district staff can
  # waive (counselor, principal, teacher, designee; an LEA exemption); a good-faith attestation is not a waiver.
  sapply(tolower(waiver_by), function(w) {
    parts <- strsplit(w, ";", fixed = TRUE)[[1]]
    w <- paste(parts[!grepl("good-faith", parts, fixed = TRUE)], collapse = ";")
    !grepl("local education provider", w, fixed = TRUE) && grepl("counselor|principal|teacher|designee|exempt", w)
  }, USE.NAMES = FALSE)
}

state_covariates <- function() {
  # State traits from state_mandates.csv, each 0/1: completion_only (completion-only policy: the mandate does
  # not withhold the diploma; CA, NY, PA); alt_app (any aid application other than the FAFSA satisfies the
  # requirement, for undocumented students or, as Louisiana's TOPS application, for citizens); lea_assist (districts must assist students to file);
  # staff_waiver (school or district staff can waive; staff_waives). A state with no student requirement
  # (Maryland: lea_support_duty) has no requirement type, alternative application or waiver: NA; only its
  # district duty (lea_assist) applies. Maryland is in no model, so the NAs never enter a fit.
  m <- read.csv(POLICY)
  out <- data.frame(state = m$state, completion_only = as.integer(m$graduation_consequence == "none"),
                    alt_app = as.integer(!grepl("^none", m$alternative_application)),
                    lea_assist = as.integer(m$lea_support == "assist"),
                    staff_waiver = as.integer(staff_waives(m$waiver_by)))
  out[m$policy_type == "lea_support_duty", c("completion_only", "alt_app", "staff_waiver")] <- NA
  out
}

# ---- Model ---------------------------------------------------------------------------------
fit_pool <- function(y, se, X, prior) {
  # Exact posterior draws of the normal hierarchical model with known SEs.
  # y, se: state estimates and SEs; X: K x p design (intercept, covariate);
  # prior: one element of prior_sets() (normal or flat prior on b, log prior on sigma_beta).
  # Returns draws of b (mu, delta), sigma_beta, and beta_k (K columns).
  X <- as.matrix(X)
  P0 <- diag(1 / prior$b_sd[seq_len(ncol(X))]^2, ncol(X))   # prior precision of b (0 = flat)
  cond_b <- function(t) {
    # Normal conditional of b given sigma_beta = t: precision A, mean m.
    w <- 1 / (se^2 + t^2)
    A <- crossprod(X, w * X) + P0
    list(w = w, A = A, m = solve(A, crossprod(X, w * y)))
  }
  log_post <- sapply(SIGMA_GRID, function(t) {
    # log p(sigma_beta | y) with b integrated out under its normal (or flat) prior
    cb <- cond_b(t)
    -0.5 * determinant(cb$A)$modulus + 0.5 * sum(log(cb$w)) -
      0.5 * (sum(cb$w * y^2) - drop(crossprod(cb$m, cb$A %*% cb$m)))
  }) + prior$log_sigma(SIGMA_GRID)
  p <- exp(log_post - max(log_post))
  sigma <- sample(SIGMA_GRID, N_DRAWS, replace = TRUE, prob = p)

  b <- t(sapply(sigma, function(t) {
    cb <- cond_b(t)
    drop(cb$m + backsolve(chol(cb$A), rnorm(ncol(X))))   # draw from N(m, A^-1)
  }))
  if (ncol(X) == 1) b <- t(b)
  prior_mean <- b %*% t(X)                                # N_DRAWS x K: mu + delta * x_k
  # beta_k | b, sigma_beta, y is normal with precision 1/sigma^2 + 1/se_k^2 and mean
  # omega_k * (mu + delta * x_k) + (1 - omega_k) * beta_hat_k, omega_k = se_k^2 / (sigma^2 + se_k^2) (eq. 6).
  prec <- outer(1 / sigma^2, rep(1, length(y))) + outer(rep(1, N_DRAWS), 1 / se^2)
  m <- (prior_mean / sigma^2 + outer(rep(1, N_DRAWS), y / se^2)) / prec
  beta_k <- m + matrix(rnorm(length(m)), N_DRAWS) / sqrt(prec)
  list(b = b, sigma_beta = sigma, beta_k = beta_k)
}

predict_new <- function(fit, x) {
  # Posterior predictive effect for a new state with covariate row x (e.g. c(1, 0)).
  drop(fit$b %*% x) + rnorm(N_DRAWS) * fit$sigma_beta
}

summarise <- function(draws) {
  # Posterior mean, SD, 95% interval, and share of draws above zero.
  c(mean = mean(draws), sd = sd(draws), q025 = unname(quantile(draws, 0.025)),
    q975 = unname(quantile(draws, 0.975)), p_gt0 = mean(draws > 0))
}

cov_design <- function(d, o, slope_sd = SLOPE_SDS[["main"]]) {
  # The covariate model for one outcome's states d (COVARIATE_MODEL): its traits `vars`, the values subtracted
  # from them (`center`), and the ridge prior SD of each slope (NULL = the prior set's delta prior).
  #   "joint":             JOINT_COVARIATES, centered on their means in d,
  #                        slope SD = slope_sd x OUTCOME_SCALE (halved for enrollment like every other prior).
  #   "completion_only": completion_only alone, uncentered (mu = states with completion_only = 0);
  #                        NULL if it does not vary.
  if (COVARIATE_MODEL == "completion_only") {
    if (length(unique(d$completion_only)) < 2) return(NULL)
    return(list(vars = "completion_only", center = c(completion_only = 0), slope_sd = NULL))
  }
  vars <- JOINT_COVARIATES
  list(vars = vars, center = colMeans(d[vars]), slope_sd = slope_sd * OUTCOME_SCALE[[o]])
}

cov_x <- function(cd, z) {
  # Design matrix (intercept, centered traits) for the rows of z.
  X <- cbind(mu = 1, sweep(as.matrix(z[cd$vars]), 2, cd$center))
  colnames(X) <- c("mu", cd$vars)
  X
}

cov_prior <- function(prior, cd) {
  # The prior set with the ridge prior SD on every slope (joint model); unchanged for the single-covariate model.
  if (!is.null(cd$slope_sd)) prior$b_sd <- c(prior$b_sd[1], rep(cd$slope_sd, length(cd$vars)))
  prior
}

slope_names <- function(cd) if (length(cd$vars) == 1) "delta" else paste0("delta_", cd$vars)

fit_model <- function(d, o, cov, prior_name) {
  # Fit the no-covariate (cov = FALSE) or covariate model to one outcome's states. Returns the fit, its design X
  # and covariate model cd, or NULL when the covariate model cannot be fit (no trait varies).
  cd <- if (cov) cov_design(d, o)
  if (cov && is.null(cd)) return(NULL)
  X <- if (cov) cov_x(cd, d) else matrix(1, nrow(d))
  stopifnot(qr(X)$rank == ncol(X))   # every slope identified from the data, not only the prior
  prior <- prior_sets(OUTCOME_SCALE[[o]])[[prior_name]]
  if (cov) prior <- cov_prior(prior, cd)
  list(fit = fit_pool(d$beta, d$se, X, prior), X = X, cd = cd)
}

# ---- Runs ----------------------------------------------------------------------------------
hyper_rows <- function(est, priors = names(prior_sets(1))) {
  # mu, slopes, sigma_beta, and predictive effects for each outcome x model x prior. The new state has the
  # average traits of the pooled states (joint model) or completion_only = 0 (single-covariate model).
  out <- list()
  holdout <- state_covariates()
  holdout <- holdout[holdout$state %in% HOLDOUT, ]
  for (o in unique(est$outcome)) for (cov in c(FALSE, TRUE)) for (pr in priors) {
    d <- est[est$outcome == o, ]
    m <- fit_model(d, o, cov, pr)
    if (is.null(m)) next
    fit <- m$fit
    par <- list(mu = fit$b[, 1], sigma_beta = fit$sigma_beta, new_state = predict_new(fit, c(1, rep(0, ncol(m$X) - 1))))
    if (cov) for (j in seq_along(m$cd$vars)) par[[slope_names(m$cd)[j]]] <- fit$b[, j + 1]
    for (s in seq_len(nrow(holdout)))
      par[[paste0("predict_", holdout$state[s])]] <- predict_new(fit, if (cov) drop(cov_x(m$cd, holdout[s, ])) else 1)
    for (nm in names(par))
      out[[length(out) + 1]] <- data.frame(input_spec = attr(est, "spec"), outcome = o,
                                           model = if (cov) "covariate" else "no_covariate",
                                           prior = pr, n_states = nrow(d), parameter = nm,
                                           t(summarise(par[[nm]])))
  }
  do.call(rbind, out)
}

state_rows <- function(est) {
  # Each state's estimate, its shrunk posterior effect, and pooling metrics (main prior), for both models.
  # In the covariate model, states are pulled toward their own fitted center mu + (Z_k - Zbar)'delta (spec eq. 6).
  out <- list()
  traits <- intersect(JOINT_COVARIATES, setdiff(names(est), "completion_only"))   # none in step 18
  for (o in unique(est$outcome)) for (cov in c(FALSE, TRUE)) {
    d <- est[est$outcome == o, ]
    m <- fit_model(d, o, cov, MAIN_PRIOR)
    if (is.null(m)) next
    fit <- m$fit
    s <- t(apply(fit$beta_k, 2, summarise))
    omega <- d$se^2 / (mean(fit$sigma_beta^2) + d$se^2)   # weight on the cross-state center
    center <- fit$b %*% t(m$X)                             # draws of each state's center
    out[[length(out) + 1]] <- cbind(data.frame(
      input_spec = attr(est, "spec"), outcome = o, model = if (cov) "covariate" else "no_covariate", state = d$state,
      completion_only = d$completion_only), d[traits], data.frame(beta = d$beta, se = d$se, center_mean = colMeans(center),
      center_q025 = apply(center, 2, quantile, 0.025), center_q975 = apply(center, 2, quantile, 0.975),
      beta_k_mean = s[, "mean"], beta_k_q025 = s[, "q025"], beta_k_q975 = s[, "q975"],
      omega_k = omega, omega_bar = mean(omega), lambda_gp = gelman_pardoe(fit, m$X)), row.names = NULL)
  }
  do.call(rbind, out)
}

gelman_pardoe <- function(fit, X) {
  # Gelman & Pardoe (2006) pooling factor: 1 - var_k(E[eps_k]) / E[var_k(eps_k)],
  # eps_k = beta_k - (mu + delta * x_k) from posterior draws (= beta_k - mu without the covariate).
  eps <- fit$beta_k - fit$b %*% t(X)
  1 - var(colMeans(eps)) / mean(apply(eps, 1, var))
}

loo_rows <- function(est) {
  # Drop each state, refit, and predict the dropped state's effect (main prior, no covariate).
  out <- list()
  for (o in unique(est$outcome)) {
    d <- est[est$outcome == o, ]
    for (k in seq_len(nrow(d))) {
      fit <- fit_pool(d$beta[-k], d$se[-k], matrix(1, nrow(d) - 1), prior_sets(OUTCOME_SCALE[[o]])[[MAIN_PRIOR]])
      pred <- summarise(predict_new(fit, 1))
      out[[length(out) + 1]] <- data.frame(
        input_spec = attr(est, "spec"), outcome = o, dropped = d$state[k], beta = d$beta[k], se = d$se[k],
        mu_mean = mean(fit$b[, 1]), sigma_beta_mean = mean(fit$sigma_beta),
        pred_mean = pred[["mean"]], pred_q025 = pred[["q025"]], pred_q975 = pred[["q975"]],
        inside_95 = d$beta[k] >= pred[["q025"]] && d$beta[k] <= pred[["q975"]])
    }
  }
  do.call(rbind, out)
}

joint_covariate_rows <- function(est, slope_sds = SLOPE_SDS) {
  # The covariate model (Meager 2019, Sec. V.B; cov_design) at each slope prior in slope_sds:
  # beta_k ~ N(mu + (Z_k - Zbar)'delta, sigma_beta^2), main prior on mu and
  # sigma_beta, delta_j ~ N(0, slope_sd^2) independently (ridge). delta_j is the association holding the other
  # traits fixed, not a causal effect.
  out <- list()
  for (o in unique(est$outcome)) {
    d <- est[est$outcome == o, ]
    for (sp in names(slope_sds)) {
      cd <- cov_design(d, o, slope_sds[[sp]])
      X <- cov_x(cd, d)
      stopifnot(qr(X)$rank == ncol(X))
      fit <- fit_pool(d$beta, d$se, X, cov_prior(prior_sets(OUTCOME_SCALE[[o]])[[MAIN_PRIOR]], cd))
      par <- c(split(fit$b, col(fit$b)), list(fit$sigma_beta))
      names(par) <- c(colnames(X), "sigma_beta")
      omega <- d$se^2 / (mean(fit$sigma_beta^2) + d$se^2)
      for (nm in names(par))
        out[[length(out) + 1]] <- data.frame(
          input_spec = attr(est, "spec"), outcome = o, slope_prior = sp, slope_sd = cd$slope_sd,
          n_states = nrow(d), parameter = nm,
          states_x1 = if (nm %in% cd$vars) paste(sort(d$state[d[[nm]] == 1]), collapse = " ") else "",
          t(summarise(par[[nm]])), omega_bar = mean(omega), lambda_gp = gelman_pardoe(fit, X))
    }
  }
  do.call(rbind, out)
}

# Plot colors (validated palette, light surface): state estimates in secondary ink, pooled effects in series-1
# blue; the slope priors tight -> main -> loose as an ordinal blue ramp (steps 250, 500, 700).
INK_2  <- "#666666"
BLUE   <- "#257de0"
RAMP_3 <- c(tight = "#84b9f3", main = "#2370cd", loose = "#0e3d7e")
OUTCOME_LABEL <- c(fafsa_completion = "FAFSA completion", college_enrollment = "College-going")
STATE_NAME <- c(LA = "Louisiana", IL = "Illinois", AL = "Alabama", MD = "Maryland", TX = "Texas",
                CO = "Colorado", CA = "California", IN = "Indiana", NH = "New Hampshire", NE = "Nebraska",
                OK = "Oklahoma", NY = "New York", NJ = "New Jersey", CT = "Connecticut", PA = "Pennsylvania")
TRAIT_LABEL <- c(completion_only = "Completion-only requirement", alt_app = "Alternative aid application",
                 lea_assist = "Required LEA assistance", staff_waiver = "Staff can waive")

legend_below <- function(...) {
  # A one-row legend centered below every panel of the current figure.
  par(fig = c(0, 1, 0, 1), oma = c(0, 0, 0, 0), mar = c(0, 0, 0, 0), new = TRUE)
  plot.new()
  legend("bottom", bty = "n", cex = 0.85, horiz = TRUE, ...)
}

save_plot <- function(stem, width, height, draw) {
  # Draw a figure twice: PNG in output/figures (for pooling_summary.md) and PDF (vector) in output/paper/figures
  # (for the paper); stem is the file name without extension; size in pixels at 150 dpi.
  dir.create(PAPER_FIGURES, recursive = TRUE, showWarnings = FALSE)
  png(file.path(OUTPUT, "figures", paste0(stem, ".png")), width = width, height = height, res = 150); draw(); invisible(dev.off())
  pdf(file.path(PAPER_FIGURES, paste0(stem, ".pdf")), width = width / 150, height = height / 150); draw(); invisible(dev.off())
}

lab <- function(x) {
  # Text label for the current device: pdf() prints '-' as a minus sign, so words like "College-going" get a
  # soft hyphen (Latin-1 0xAD, which pdf() prints as a hyphen) there.
  if (names(dev.cur()) == "pdf") gsub("-", "\uad", x, fixed = TRUE) else x
}

forest_plot <- function(states, hyper, stem) {
  # Covariate model (main prior): each state's estimate (open) with 95% CI, its shrunk effect (filled) with 95%
  # interval, and its fitted center mu + (Z_k - Zbar)'delta (diamond); at the bottom, mu (filled square, so the
  # diamond means only the fitted center) with its 95% interval.
  save_plot(stem, 1800, 1050, function() {
  op <- par(mfrow = c(1, 2), mar = c(4, 8.5, 3, 1), oma = c(2.5, 0, 0, 0))
  for (o in unique(states$outcome)) {
    d <- states[states$outcome == o & states$model == "covariate", ]
    d <- d[order(d$beta), ]
    mu <- hyper[hyper$input_spec == MAIN_INPUT & hyper$outcome == o & hyper$model == "covariate" &
                hyper$prior == MAIN_PRIOR & hyper$parameter == "mu", ]
    y <- seq_len(nrow(d)) + 1
    lo <- d$beta - 1.96 * d$se; hi <- d$beta + 1.96 * d$se
    plot(NA, xlim = range(lo, hi, 0), ylim = c(0.4, max(y) + 0.5), yaxt = "n", bty = "l",
         xlab = expression("Effect of dose" %*% "post"), ylab = "", main = lab(OUTCOME_LABEL[[o]]))
    abline(v = 0, lty = 3, col = "grey60"); abline(h = 1.5, col = "grey85")
    axis(2, at = y, labels = STATE_NAME[d$state], las = 1, tick = FALSE)
    axis(2, at = 1, labels = expression("Average," ~ mu), las = 1, tick = FALSE)
    segments(lo, y + 0.15, hi, y + 0.15, col = INK_2); points(d$beta, y + 0.15, col = INK_2, cex = 1.1)
    segments(d$beta_k_q025, y - 0.15, d$beta_k_q975, y - 0.15, col = BLUE, lwd = 2)
    points(d$beta_k_mean, y - 0.15, pch = 19, col = BLUE, cex = 1.1)
    points(d$center_mean, y - 0.15, pch = 23, bg = "white", col = "grey20", cex = 1.1)
    segments(mu$q025, 1, mu$q975, 1, col = BLUE, lwd = 5)
    points(mu$mean, 1, pch = 22, bg = BLUE, col = BLUE, cex = 1.6)
  }
  legend_below(legend = c("State estimate (95% CI)", "Pooled state effect (95%)", "State's fitted center",
                          "Average effect, \u03bc (95%)"),
               pch = c(1, 19, 23, 22), col = c(INK_2, BLUE, "grey20", BLUE), pt.bg = c("white", "white", "white", BLUE))
  par(op)
  })
}

coef_plot <- function(joint, stem) {
  # Covariate model slopes with 95% intervals: one panel per outcome, one row
  # per trait, one point per slope prior (tight, main, loose; SDs halved for enrollment).
  save_plot(stem, 1800, 900, function() {
  op <- par(mfrow = c(1, 2), mar = c(4, 12, 3.5, 1), oma = c(2.5, 0, 0, 0))
  for (o in unique(joint$outcome)) {
    d <- joint[joint$outcome == o & joint$parameter %in% names(TRAIT_LABEL), ]
    traits <- rev(intersect(names(TRAIT_LABEL), d$parameter))
    off <- c(tight = 0.22, main = 0, loose = -0.22)
    y <- match(d$parameter, traits) + off[d$slope_prior]
    sds <- tapply(d$slope_sd, d$slope_prior, unique)[names(RAMP_3)]
    plot(NA, xlim = range(d$q025, d$q975, 0), ylim = c(0.5, length(traits) + 0.5), yaxt = "n", bty = "l",
         xlab = "Slope: difference in effect where the trait = 1", ylab = "", main = lab(OUTCOME_LABEL[[o]]))
    mtext(sprintf("Slope SD: tight %s, main %s, loose %s", sds[["tight"]], sds[["main"]], sds[["loose"]]),
          side = 3, line = 0.4, cex = 0.8, col = INK_2)
    abline(v = 0, lty = 3, col = "grey60")
    axis(2, at = seq_along(traits), labels = lab(TRAIT_LABEL[traits]), las = 1, tick = FALSE)
    col <- RAMP_3[d$slope_prior]
    segments(d$q025, y, d$q975, y, col = col, lwd = 2)
    points(d$mean, y, pch = 19, col = col, cex = 1.1)
  }
  legend_below(legend = paste(names(RAMP_3), "slope prior"), pch = 19, col = RAMP_3)
  par(op)
  })
}

# ---- Main ----------------------------------------------------------------------------------
# Runs only when called with Rscript; source() from code/16_pool_heterogeneity.R loads the functions only.
if (sys.nframe() == 0L) {
  est    <- read_estimates()
  hyper  <- rbind(hyper_rows(est), hyper_rows(read_estimates(SENSITIVITY_INPUT), priors = MAIN_PRIOR))
  states <- state_rows(est)
  loo    <- loo_rows(est)

  dir.create(file.path(OUTPUT, "figures"), showWarnings = FALSE)
  write.csv(hyper,  file.path(OUTPUT, "tables", "pooling_hyper.csv"),  row.names = FALSE)
  write.csv(states, file.path(OUTPUT, "tables", "pooling_states.csv"), row.names = FALSE)
  write.csv(loo,    file.path(OUTPUT, "tables", "pooling_loo.csv"),    row.names = FALSE)
  write.csv(state_covariates(), file.path(OUTPUT, "tables", "policy_traits.csv"), row.names = FALSE)
  forest_plot(states, hyper, "pooling_forest")
  main <- hyper[hyper$prior == MAIN_PRIOR & hyper$parameter %in% c("mu", "sigma_beta"), ]
  print(main[, c("input_spec", "outcome", "model", "n_states", "parameter", "mean", "q025", "q975")], row.names = FALSE, digits = 3)
  print(unique(states[, c("outcome", "model", "omega_bar", "lambda_gp")]), row.names = FALSE, digits = 3)

  set.seed(20261204)   # own seed, so the joint model never changes the outputs above
  joint <- joint_covariate_rows(est)
  write.csv(joint, file.path(OUTPUT, "tables", "pooling_covariates_joint.csv"), row.names = FALSE)
  coef_plot(joint, "pooling_covariates_joint")
  print(joint[joint$slope_prior == "main", c("outcome", "parameter", "mean", "q025", "q975", "p_gt0")],
        row.names = FALSE, digits = 3)
}
