# Codebook

One entry per analysis dataset in `data/derived/`. Record variable definitions, units, missing-value codes, and observation keys.

## `fsa_fafsa_hs.parquet`

- **Produced by:** `code/01_clean_fsa.py`
- **Unit of observation:** FSA school record × graduating class, all states and territories. Records are not yet matched to NCES IDs. Multi-site virtual schools appear once per city under one school code.
- **Key (unique):** `class_year`, `source_file`, `row_in_file`
- **Source per class:** the newest file with the fixed prior-cycle columns for that class (Dec 31 of the next year; the newest June 30 file for the latest finished class). The newest class, which has no fixed columns yet, comes from the June 30 running count and has `kind = "preliminary"`.

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| `school_code` | string | — | FSA School Code: 12 characters = NCES public school ID; 8 = NCES private school (PSS) ID; 9 with "FN" = no NCES ID. In files from Dec 2022 on (classes 2021+). | FSA "School Code" | Null before class 2021, or when FSA gives an all-zero placeholder |
| `name` | string | — | School name as published, whitespace trimmed | FSA "Name" | Null for 6 records |
| `city` | string | — | School city | FSA "City" | Null for some territory and foreign records |
| `state` | string | — | Two-letter state, territory, or military code | FSA "State" | — |
| `row_in_file` | int | — | Row number within the source file (0-based, after the header) | derived | — |
| `class_year` | int | year | Graduating class (spring of that year), from the year in the column header | derived | — |
| `kind` | string | — | `final` = FSA's fixed prior-cycle columns; `preliminary` = June 30 running count for the current cycle | derived | — |
| `submitted_jun` | Int64 | applications | FAFSAs submitted by students at the school through June 30 of `class_year` | "Applications Submitted Jun YYYY" (or "Jun30 YYYY" if preliminary) | Null if suppressed (<5) |
| `completed_jun` | Int64 | applications | FAFSAs completed through June 30 of `class_year`; the FCR numerator | "Applications Complete Jun YYYY" (or "Jun30 YYYY" if preliminary) | Null if suppressed (<5) |
| `submitted_dec` | Int64 | applications | FAFSAs submitted through December 31 of `class_year` (15-month count) | "Applications Submitted Dec YYYY" | Null if suppressed, or if `kind = "preliminary"` |
| `completed_dec` | Int64 | applications | FAFSAs completed through December 31 of `class_year` | "Applications Complete Dec YYYY" | Null if suppressed, or if `kind = "preliminary"` |
| `*_lt5` | bool | — | True if the matching count was published as "<5" | derived | — |
| `snapshot_date` | date | — | "As of" date of the source file | file name | — |
| `source_file` | string | — | Local file name in `data/raw/US/fsa_fafsa_completion/` | — | — |

Known quirks (reported by the script, not corrected): in about 2,000 records the December count is below the June count, by about 1.4 applications on average, which reflects FSA revisions. A dozen state+name+city combinations repeat within a class.

## `fsa_school_codes.parquet`

- **Produced by:** `code/02_link_fsa_codes.py`
- **Unit of observation:** FSA school record × graduating class (same rows as `fsa_fafsa_hs.parquet`; join on the key).
- **Key (unique):** `class_year`, `source_file`, `row_in_file`
- **Purpose:** gives records from before the class of 2021, which have no School Code, a code: first the code FSA uses for the same school from 2021 on; then, for records still without one, the NCES ID from the CCD school directory of the class's senior year (public schools), then the PSS ID from the Private School Survey waves around that year (private schools); finally the code the same name and city received in another pre-2021 class. Codes are FSA's own format: 12-character NCES IDs for public schools, 8-character PSS IDs for private schools.

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| `class_year`, `source_file`, `row_in_file` | — | — | Key, as in `fsa_fafsa_hs.parquet` | — | — |
| `state`, `name`, `city` | string | — | As published by FSA | `fsa_fafsa_hs.parquet` | — |
| `school_code` | string | — | FSA's own School Code (classes 2021+) | `fsa_fafsa_hs.parquet` | Null before class 2021 |
| `code_linked` | string | — | `school_code` if present; otherwise the code linked from a 2021+ FSA record of the same school, the CCD NCES ID, or the PSS ID | derived | Null if not linked |
| `link_tier` | string | — | `fsa_code` (FSA's own code); `exact` (same state, name, city); `normalized` (same state and normalized name and city); `name_only` (same state and normalized name, different city); `name_only_rejected` (name-only candidate whose code was already taken by an exact/normalized link in that class, or contested by several records); `ccd_relinked` (an FSA-tier public code that the class's senior-year CCD lists under a clearly different name, replaced by the CCD school with the same name and city that year); `ambiguous_resolved` (a name+city that fits several FSA codes, linked to the only one present in that year's CCD or PSS); `ccd_exact` (CCD school, same state and normalized name and city, physical or mailing); `ccd_prefix` (CCD school in the same state and city whose normalized name starts with the FSA name, FSA name at least 12 characters); `ccd_name_only` (CCD school with the same normalized name in the state, different city); `ccd_fuzzy` (CCD school in the same state and city whose name agrees on distinctive words: after removing generic words and the city's own name, every word of the shorter name appears in the longer one, allowing slight misspellings of 5+ letter words of similar length, and these words make up at least half of the longer name's distinctive letters; only one code may pass); `pss_exact`, `pss_prefix`, `pss_name_only`, `pss_fuzzy` (the same four steps against the Private School Survey); `other_year` (same state and normalized name and city as linked records of other pre-2021 classes, all with one code); `ambiguous` (the key leads to several codes); `unlinked` (no match). CCD and PSS candidates exclude only schools whose highest grade is known to be below 12 (CCD `GSHI` PK–11; PSS `HIGR` 2–16); missing, not-applicable, and ungraded spans are kept. PSS waves used for class Y are those starting in Y−2 through Y (e.g. class of 2015: 2013-14 and 2015-16). Tiers `name_only` and later are rejected if the code is already taken in that class by another linked record or is contested. | derived | — |
| `n_candidate_codes` | Int64 | codes | Number of distinct codes the record's best-matching FSA key leads to | derived | Null if no FSA key matched |
| `ccd_name`, `ccd_city` | string | — | Name and city of the CCD school a `ccd_*` link matched, for checking | CCD directory (`ccd_sch_029_*`) | Null unless `link_tier` starts with `ccd_` |
| `candidate_code` | string | — | For records left `name_only_rejected`, `ambiguous`, or `unlinked`: the code(s) they were offered, several joined by `|` (first offer kept) | derived | Null if never offered a code, or if linked |
| `candidate_tier` | string | — | Tier that offered `candidate_code` | derived | Null with `candidate_code` |
| `pss_name`, `pss_city` | string | — | Name and city of the PSS school a `pss_*` link matched, for checking | PSS public-use file (`PINST`, `PL_CIT`/`PCITY`) | Null unless `link_tier` starts with `pss_` |

Normalization: uppercase; "&" → AND; punctuation removed; whole-word abbreviations expanded (SCH, SCHL → SCHOOL; HS, H S → HIGH SCHOOL; ACAD → ACADEMY; ST → SAINT; MT → MOUNT; and others listed in the script).

Known patterns (checked 2026-10-27): one code can cover several records in a class. These are multi-site or virtual schools listed once per city, or the same school listed twice in one file under two spellings (e.g. ST LOUIS / SAINT LOUIS). Counts for such records should be summed when collapsing to the code. Some schools' NCES IDs change over time (e.g. Granada Hills Charter, CA: 062271003050 in 2018, 060220603050 from 2021, apparently when it became its own district), so a code is not yet a stable school identifier across years. FSA's 2021+ codes describe schools as they are now, so an old name can carry another school's code; the year check (`ccd_relinked`, `ambiguous_resolved`) corrects this using each year's directory (e.g. Dothan High School, AL: 010123000445 through the class of 2019; after the 2019 merger with Northview the name uses Northview's ID 010123001501). About 1.4% of `ambiguous_resolved` links use a code whose name that year differs from FSA's, mostly renamed schools (e.g. Frederick A. Douglass HS = KIPP Renaissance, New Orleans). Fuzzy links (`ccd_fuzzy`, `pss_fuzzy`) are the least certain; in the study states they cover 0.09% and 0.03% of 2015–2020 completions.

## `fsa_school_panel.parquet`

- **Produced by:** `code/03_build_fsa_school_panel.py`
- **Unit of observation:** school × graduating class in the 15 study states (LA, IL, AL, MD, TX, CO, CA, IN, NH, NE, OK, NY, NJ, CT, PA), all sectors, classes 2015–2026.
- **Key (unique):** `school_id`, `class_year`
- **Built from:** `fsa_fafsa_hs.parquet` records with a code in `fsa_school_codes.parquet`, summed by school and class. Records in other states are left out here (the earlier FSA files keep every state). In the study states, records without a code are left out (2,111 records, 29,423 of 13.5 million completions: unlinked, ambiguous, rejected, and 30 network-level records). Unlinked second listings of a linked school (same class, city, candidate code, and matching name) are added to that school; network-level records (names ending in SCHOOLS or containing NETWORK) are not.

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| `school_id` | string | — | Stable school identifier: the most recent NCES ID for public schools (IDs in one state sharing NCES's 5-digit school number, never open in CCD in the same year, with matching names, are one school); the PSS ID for private schools; FSA's code otherwise | derived from FSA codes and CCD directories | — |
| `class_year` | int | year | Graduating class | `fsa_fafsa_hs.parquet` | — |
| `state`, `name`, `city` | string | — | From the school's largest FSA record that class | FSA | `city` null for some territory records |
| `sector` | string | — | `public` (12-character NCES ID), `private` (PSS ID), `no_nces_id` (FSA "FN" code) | derived | — |
| `submitted_jun`, `completed_jun`, `submitted_dec`, `completed_dec` | Int64 | applications | Sum over the school's records of the published counts (see `fsa_fafsa_hs.parquet`) | FSA | Null if every component is "<5" (or the column does not exist, e.g. December counts for a preliminary class) |
| `*_lt5` | bool | — | True if any component record's count was "<5". With one record the count is then null; with several, the sum is a lower bound | derived | — |
| `n_records` | int | records | FSA records summed into the row | derived | — |
| `codes` | string | — | Distinct linked codes of those records, joined by `|` | `fsa_school_codes.parquet` | — |
| `assign_rules` | string | — | Distinct `link_tier` values of those records, plus `duplicate_listing` for added second listings, joined by `|` | derived | — |
| `kind`, `snapshot_date`, `source_file` | — | — | As in `fsa_fafsa_hs.parquet` (from the largest record) | FSA | — |

Known gaps: a record whose name, once generic words and its own city are set aside, has no words left cannot be fuzzy-matched (e.g. GRANADA HILLS CHARTER HIGH SCHOOL, Granada Hills, class of 2019, is missing). Some multi-site charters (e.g. Inspire, Options for Youth in CA) are one `school_id` because CCD chains their IDs.

## Policy inputs: `data/policy/state_mandates.csv` and `data/policy/co_grantee_schools.csv`

Hand-entered from statutes and agency reports (sources in each row and in `docs/source-notes.md`); tracked in Git. Read by `code/05_build_analysis_panel.py`.

`state_mandates.csv`, one row per study state:

| Variable | Definition |
|---|---|
| `state` | Two-letter code |
| `effective_school_year` | School year the policy took effect, as written in the source |
| `first_covered_class` | First graduating class covered (e = 0). Colorado: earliest grantee school (2023); school-level classes are in `co_grantee_schools.csv` |
| `partial_rollout_class` | A class only partly covered; excluded from the dose window and reference class |
| `last_covered_class` | Last covered class if the policy was repealed or sunsets (LA 2024, NH 2024, NJ 2027); blank if ongoing |
| `policy_type` | `graduation_requirement`, `lea_requirement` (CA, NY), `lea_support_duty` (MD), `grant_schools_only` (CO), `completion_requirement` (PA: required but graduation not affected) |
| `requirement_on` | Who the requirement binds (students, LEAs, grantee schools) |
| `graduation_consequence` | `diploma_withheld`, `diploma_withheld_good_faith` (the district must award the diploma if the principal attests a good-faith effort to help: NH, RSA 193:26-a, II, 2021; IL, 105 ILCS 5/22-87(b)), or `none`. Pooling's `no_diploma` = 1 only for `none` |
| `adoption` | `statutory` or `regulatory` |
| `opt_out`, `waiver_by` | Whether an opt-out exists and who may sign or grant it |
| `alternative_application` | Application accepted in place of the FAFSA (e.g. TASFA, CADAA, TOPS online application) |
| `citation`, `source`, `notes` | Legal citation, source document and page, notes |
| `lea_support` | District (LEA) or school duty to help students file, during the covered classes: `assist` (must help students complete the form or run outreach: IL, AL, MD, NH, NY), `information` (must provide information or resources, or direct students to assistance: IN, OK, NJ, CA), `forms_only` (must provide opt-out forms: TX), `grant_funded` (grant-funded support at grantee schools: CO), `not_stated` (EdTrust describes none: LA, NE, CT; PA not covered) |
| `lea_support_detail`, `lea_support_source` | The duty in brief, and its source: EdTrust 2025 state profile page; CA and NH from the statute text |

`co_grantee_schools.csv`, one row per Colorado Fund My Future grantee high school (11): `grantee`, `school_name`, `nces_id` (12-digit NCES ID, matching `school_id` in `fsa_school_panel.parquet`), `program_launch`, `first_covered_class`, `partial_rollout_class` (Westminster's two schools: program launched spring 2023, so 2023 is partial and 2024 is the first covered class), `source`, `notes`.

## `policy_timing.parquet`

- **Produced by:** `code/05_build_analysis_panel.py`
- **Unit of observation:** treatment unit: one row per study state, except Colorado, which has one row per grantee school (25 rows).
- **Key (unique):** `state`, `school_id` (`school_id` missing for statewide rows)

| Variable | Type | Definition |
|---|---|---|
| `state`, `school_id`, `policy_type`, `first_covered_class`, `partial_rollout_class`, `last_covered_class` | — | From the policy inputs |
| `reference_class` | int | e = −1: last class before `first_covered_class` that is not a partial-rollout class |
| `dose_class_1`, `dose_class_2` | int | The two classes before `reference_class` (skipping partial-rollout classes); the dose is 1 − average FCR over them |
| `dose_clean_class_1`, `dose_clean_class_2` | int | The two newest classes before `reference_class` that are not partial-rollout, COVID (2020, 2021) or FAFSA-rollout (2024) classes; dose classes of the `clean_dose` spec |
| `dose_shifted` | bool | The clean dose classes differ from `dose_class_1/2` (AL, TX, MD, CA, IN, NH, CT, PA) |
| `post_first`, `post_last`, `n_post_classes` | Int64/int | Post-mandate classes with FSA data: e = 0 through the earlier of `last_covered_class` and the newest FSA class (missing / 0 if none yet) |
| `post_includes_preliminary` | bool | Post classes include FSA's preliminary (newest) class |
| `dose_in_fsa` | bool | Both dose classes are within the FSA data (class of 2015 on) |
| `dose_or_reference_covid` | bool | Dose or reference class is 2020 or 2021 |
| `dose_or_reference_2024` | bool | Dose or reference class is 2024 (delayed 2024-25 FAFSA) |
| `dose_or_reference_preliminary` | bool | Dose or reference class is FSA's preliminary class (CT, PA: reference 2026) |
| `post_includes_2024` | bool | Post classes include 2024 |

## `ccd_school_panel.parquet`

- **Produced by:** `code/04_build_ccd_school_panel.py`
- **Unit of observation:** public school × school year, 15 study states, school years 2014-15 to 2024-25. Only schools open that year (CCD statuses Open, New, Added, Changed Boundary/Agency, Reopened); closed, inactive, and future schools are dropped (856–1,300 per year).
- **Key (unique):** `school_id`, `class_year`
- **Sources:** CCD school files 029 (Directory), 129 (School Characteristics), 052 (Membership), 033 (Lunch), 059 (Staff); NCES EDGE school locale. CCD negative codes (−1 missing, −2 not applicable, −9 suppressed, ...) are missing.

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| `school_id` | string | — | Stable school ID (most recent NCES ID; `stable_ids` in `code/matching.py`); matches `fsa_school_panel.parquet` | derived | — |
| `nces_id` | string | — | NCES ID that year | 029 `NCESSCH` | — |
| `st_schid` | string | — | State's own school ID that year, as CCD reports it (e.g. `LA-001-001005`: state, state district code, state school code); links state data files to NCES IDs | 029 `ST_SCHID` | — |
| `class_year` | int | year | Spring year of the school year (2014-15 → 2015); grade-12 counts are that graduating class's seniors | derived | — |
| `state`, `name`, `lea_id`, `lea_name`, `city` | string | — | State, school name, district ID and name, physical city | 029 | — |
| `school_type` | string | — | CCD school type as published | 029 `SCH_TYPE_TEXT` | — |
| `school_type_std` | string | — | `regular`, `special_education`, `career_technical`, `alternative` (CCD renamed types in 2016-17) | derived | — |
| `charter` | bool | — | Charter school | 029 `CHARTER_TEXT` | Null if not applicable/missing |
| `virtual` | string | — | Virtual status as published (Yes/No through 2015-16; categories such as "Full virtual" later) | 029 `VIRTUAL` (2014-15, 2015-16); 129 `VIRTUAL_TEXT` (2016-17 on) | — |
| `level`, `gslo`, `gshi` | string | — | School level; lowest and highest grade offered | 029 | — |
| `n_grades` | Int64 | grades | Grades offered from `gslo` to `gshi`, PK and KG counted | derived | Null if a grade code is missing/ungraded |
| `title_i`, `nslp_status` | string | — | Title I status; National School Lunch Program status (incl. CEP) | 129 | `title_i` null from 2022-23 (no longer published) |
| `locale` | string | — | Urban-centric locale code (11–43) | EDGE (`LOCALE`; `LOCALE15` in 2015-16) | — |
| `enroll_total` | Int64 | students | Total enrollment | 052 (`TOTAL`/`MEMBER`; long files: Education Unit Total) | — |
| `enroll_g12` | Int64 | students | Grade-12 enrollment (fall count); the fallback FCR denominator where state graduate counts are missing | 052 | — |
| `enroll_g09`–`enroll_g11` | Int64 | students | Enrollment in grades 9–11 (fall count). Grade 9 lagged three years is a class's 9th-grade cohort (Deneault's school screen); grades 10–11 help check class sizes over time. Not denominators. | 052 | — |
| `race_american_indian`, `race_asian`, `race_hispanic`, `race_black`, `race_white`, `race_pacific_islander`, `race_two_or_more` | Int64 | students | Enrollment by race/ethnicity (long files: subtotal by race and sex minus adult education, summed over sex) | 052 | — |
| `frl_free`, `frl_reduced`, `frl_total` | Int64 | students | Free-lunch, reduced-price-lunch, and total FRL-eligible students. Where CCD has no FRL for a whole state-year (Illinois class 2021, school year 2020-21), `frl_total` = ISBE report card `% Student Enrollment - Low Income` × CCD `enroll_total`, rounded; `frl_free`/`frl_reduced` stay missing | 033; ISBE report card | ~4% missing |
| `frl_source` | string | | Source of `frl_total`: `ccd`, `isbe_low_income` (Illinois class 2021), or missing when `frl_total` is missing | step 4 | |
| `direct_cert` | Int64 | students | Directly certified students | 033 (2016-17 on) | Null before 2016-17 and where not reported (~73% of high-school rows) |
| `teachers_fte` | Float64 | FTE | Full-time-equivalent teachers | 059 (`FTE`; long files: `TEACHERS`) | ~5% missing |

Known breaks: Illinois's alternative and special-education schools stop reporting grade-12 students in 2020-21 (about 100 schools), and Connecticut stops listing about 150 alternative and special-education programs in 2016-17/2017-18; regular high schools are unaffected. Locale for 2014-15 comes from the 2014-15 EDGE geocode file listed under CCD.

## `ccd_grade9.parquet`

- **Produced by:** `code/04_build_ccd_school_panel.py` (`build_grade9`)
- **Unit of observation:** public school × school year, 15 study states, school years 2011-12 to 2024-25 (class years 2012–2025). Open schools only (universe-file `STATUS` 1, 3, 4, 5, 8 before 2014-15, the same statuses as the panel). Used only to form the 9th-grade cohort (`cohort9`) in step 5.
- **Key (unique):** `school_id`, `class_year`
- **Sources:** 2011-12 to 2013-14: CCD school universe files (`sc111a_supp`, `sc122a`, `sc132a`; column `G09`). 2014-15 on: `enroll_g09` of `ccd_school_panel.parquet`.

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| `school_id` | string | — | As in `ccd_school_panel.parquet` (`stable_ids`; ID chains are built from 2014-15 on, so a school whose NCES ID changed before 2014-15 keeps its old ID in the early years) | derived | — |
| `class_year` | int | year | Spring year of the school year | derived | — |
| `enroll_g09` | Int64 | students | Grade-9 enrollment (fall count) | universe `G09`; 052 | CCD negative codes missing; schools without grade 9 are missing (early years) or 0/missing (later years) |

## `analysis_panel.parquet`

- **Produced by:** `code/05_build_analysis_panel.py`
- **Unit of observation:** public school × graduating class in the 15 study states (FSA public rows joined to CCD and policy timing). No rows are dropped; sample screens are `f_*` columns.
- **Key (unique):** `school_id`, `class_year`
- **Follows:** Deneault (2023), `mergedata_aejep.do` and `main_aejep.do`.

Main variables (all FSA, CCD, and policy-timing columns are also carried):

| Variable | Type | Definition |
|---|---|---|
| `denominator`, `denominator_source` | Float64, string | Seniors: CCD grade-12 enrollment (`ccd_grade12`); to be replaced by state graduate counts where available. Missing for the class of 2026 (CCD 2025-26 membership not released) |
| `fcr`, `fcr_capped` | Float64, bool | `completed_jun / denominator`, capped at 1 (as Deneault); flag if the cap bound. Missing when completions are "<5" (as Deneault) or the denominator is missing/0 |
| `treated` | bool | Unit has policy timing (every school in 14 states; Colorado grantee schools only) |
| `e` | Int64 | Event time: `class_year − first_covered_class` |
| `post` | bool | Class covered: from `first_covered_class` through `last_covered_class` |
| `partial_rollout`, `after_repeal` | bool | Class is the unit's partial-rollout class; class is after the last covered class |
| `pre_fcr`, `dose` | Float64 | Mean `fcr` over the two dose classes (both required); `dose = 1 − pre_fcr` |
| `pre_fcr_clean`, `dose_clean` | Float64 | The same over `dose_clean_class_1/2` (robustness spec `clean_dose`); equal to `pre_fcr`, `dose` where `dose_shifted` is false |
| `weight` | Float64 | Mean over pre-mandate classes of `enroll_total / n_grades` (Deneault's weight) |
| `cohort9` | Int64 | The class's 9th-grade cohort: grade-9 enrollment three years earlier, from `ccd_grade9.parquet` (from the class of 2015 on; redefined 2026-11-08, previously from 2018 on and only for schools in the FSA panel three years earlier) |
| `student_teacher_ratio` | Float64 | `enroll_total / teachers_fte` |
| `share_white`, `share_black`, `share_hispanic`, `share_asian`, `share_frl` | Float64 | Shares of total enrollment (FRL capped at 1) |
| `enroll_total_sq` | Float64 | Total enrollment squared (Deneault control) |
| `in_window` | bool | Class is in the estimation window: e = −4 … +1 (to 0 if only one post class), limited to classes with a denominator (2015–2025) and covered classes, excluding a partial-rollout class |
| `window_classes_needed` | int | Number of window classes the school should have |
| `f_in_ccd` | bool | School is in CCD in some year |
| `f_not_special_ed` | bool | Never a special-education school (Deneault's screen) |
| `f_regular_cte` | bool | Always a regular or career/technical school (main screen from 2026-11-02: drops special-ed and alternative) |
| `f_not_virtual` | bool | Never fully or primarily virtual |
| `f_senior_share_ok` | bool | No estimation-window class in which the lowest grade is 9 or below and grade-12 enrollment is more than 75% of grades 9-12 (data-quality screen, main spec; `SENIOR_SHARE_MAX`) |
| `f_cohort9_positive` | bool | No class with a 9th-grade cohort of 0 (Deneault; cohorts observed from the class of 2015 on). Used only in the `deneault` spec since 2026-11-02 |
| `f_ratio_ok` | bool | Student/teacher ratio never below 5 and not above 100 in every year (Deneault) |
| `f_dose_ok` | bool | Both dose classes have `fcr` |
| `f_dose_clean_ok` | bool | Both clean dose classes have `fcr` (replaces `f_dose_ok` in `clean_dose`) |
| `f_balanced` | bool | `fcr` observed in every window class |
| `in_window_common`, `window_classes_needed_common`, `f_senior_share_ok_common`, `f_balanced_common` | bool, int, bool, bool | The same four columns for the common window e = −3 … 0 in every state (`WINDOWS` in step 5; same data limits and partial-rollout rule), used by spec `common_window`, the cross-state pooling input (DECISIONS 2026-11-15) |

Deneault's controls also include school ACT, which is not yet in the data.

## Output tables (`output/tables/`)

- `sample_screens_by_state.csv` (from `code/05_build_analysis_panel.py`): treated public schools with post-mandate classes in each state, and how many remain after each screen in design order (cumulative), plus the number passing Deneault's screens.
- `first_stage_by_state.csv` (from `code/06_first_stage.py`): one row per state and specification (`main`, `no_frl`, `deneault`: Deneault's screens with the no-FRL controls, every state; vs. `no_frl` it differs only in the screens; `clean_dose`: main with `dose_clean`, only where `dose_shifted`; `common_window`: main on the common window e = −3 … 0 in every state (`in_window_common`, `f_balanced_common`, `f_senior_share_ok_common`), the input to the cross-state pooling; also in `reduced_form_by_state.csv` and the event-study files), `controls` (`with_frl` or `no_frl`; every state's main uses `with_frl` since Illinois's FRL gap was filled, DECISIONS 2026-11-19): `beta` (coefficient on dose × post), `se` (clustered by school), `p`, `n_obs`, `n_schools`, `classes` (window), `mean_fcr_pre` (weighted mean completion rate before the mandate), `mean_dose`.
- `reduced_form_by_state.csv` (from `code/08_reduced_form.py`): one row per state and specification, as the first stage, for states with pre and post outcome classes: `outcome` (`enroll` = `pct_enrolled` / 100; `penroll` for Louisiana's `deneault` spec; other states' `deneault` rows use `enroll`), `window` (which enrollment rate), `beta`, `se`, `p`, `n_obs`, `n_schools`, `classes` (window classes with outcome data), `schools_first_stage_sample` (schools before requiring the outcome), `mean_y_pre` (weighted pre-mandate mean outcome), `mean_dose`, `fs_beta` / `fs_se` (first stage re-estimated on the same sample), `rf_fs_ratio` (`beta / fs_beta`, enrollment change per unit of FAFSA completion; no standard error), `dropped_no_outcome` / `dropped_partial_outcome` (first-stage schools left out because, in the window classes with outcome data, they have no outcome at all — unlinked or never published — or miss it in some classes, mostly suppressed small cells; `schools_first_stage_sample − n_schools` = their sum).
- `reduced_form_by_state.csv` also has rows with `spec = grad_denom` (graduate-denominator specification, DECISIONS 2026-11-02): FAFSA completion (and dose) = completions ÷ the state's graduate count (`outcome_graduates`) instead of CCD grade-12 enrollment, on the baseline main sample's schools; `schools_first_stage_sample` is the graduate-denominator first-stage sample; `fs_beta` is its first stage on the reduced-form sample; `mean_dose` is the graduate-based dose.
- `first_stage_grad_by_state.csv` (from `code/08_reduced_form.py`): the graduate-denominator first stage on each state's sample before requiring the outcome; columns as `first_stage_by_state.csv` (`mean_fcr_pre` and `mean_dose` per graduate).
- `graduate_denominator_check.csv` (from `code/08_reduced_form.py`): one row per state × class over treated public schools with both counts: `schools`, `graduates`, `ccd_grade12`, `ratio` (graduates ÷ grade-12 enrollment, sums), `median_school_ratio`, `schools_ratio_outside_half_to_1_5`. A break in `ratio` within a state would flag a change in how graduates are counted.
- `graduate_ratio_dose_test.csv` (from `code/08_reduced_form.py`): one row per state × `spec` for states with graduate counts in a pre and a post window class: main specification with outcome `grad_ratio` = state graduate count ÷ CCD grade-12 enrollment on dose × post (baseline dose, controls, weights, FE, clustering), on the main first-stage sample limited to classes with counts and schools with a count in each. `spec` = `main` or `main_trimmed` (schools with any ratio outside 0.5–1.5 dropped). Columns `beta`, `se`, `p`, `n_obs`, `n_schools`, `classes`, `mean_ratio_pre` (weighted pre-mandate mean), `mean_dose`. Tests whether the graduate count responds to the mandate by dose.
- `summary_stats_rf_by_state.csv` and `summary_stats_rf_by_dose_quartile.csv` (from `code/09_summary_stats.py`): school characteristics of each state's `main` reduced-form sample. `summary_stats_fs_by_state.csv` and `summary_stats_fs_by_dose_quartile.csv`: the same for the `main` first-stage sample (12 states; school counts equal `first_stage_by_state.csv` `n_schools`; `enroll` averaged over the schools and classes that have it). Each school is first averaged over its pre-mandate sample classes; the tables give the **unweighted mean and SD across schools** (`stat` = `mean`, `sd`; `n_schools` row), one column per state (or per dose quartile) plus `All`. Shares describe the average school, not the state's students (e.g. `share_black` = mean of school Black shares). Variables: `enroll_total`, `enroll_g12`, `share_white/black/hispanic/asian/frl` (CCD, as in the panel), `charter` (0/1; blank where CCD reports none, e.g. Nebraska), `city`/`suburb`/`town`/`rural` (0/1 from the first digit of NCES `locale`), `pre_fcr`, `dose`, `enroll` (pre-mandate college enrollment rate). Dose quartiles `Q1` (lowest dose, highest pre-mandate completion) to `Q4` are cut within each state, then pooled.
- `results_tables.html` (from `code/10_export_tables.py`): Tables 1A (first-stage sample), 1B (reduced-form sample), 2, 3, 4 (graduate denominator vs. baseline), 5-7F (clean dose, graduation, heterogeneity: 7A/7B each state's θ, 7C/7D its pooled θ_k with the pooled average and a new state from `pooling_heterogeneity*.csv`, 7E/7F θ per absolute unit), 8 (first covered class: event-study e = 0 and e = 1 vs. the headline β, each also × mean dose in percentage points; p-values from t with schools − 1 df) and 9 (mandate design, district support duty from `lea_support`, and waiver tier: `Family or adult student only`, `Superintendent (district or state)`, `School or district staff`, `Set by the district`, `No diploma consequence` (NY, PA), `No student requirement`, assigned from `state_mandates.csv` `waiver_by` and `graduation_consequence`; a good-faith attestation (IL, NH) is not a waiver), and appendix Tables A1 (event-study pre-trend p-values by state, outcome, denominator and test, from `event_study_pretrends.csv`), A2A/A2B (pre-trend p-values of the low / high trait groups, `heterogeneity_pretrends.csv`), A3 (pooled mu and sigma_beta by input window, model and prior, `pooling_hyper.csv`, `pooling_graduation_hyper.csv`), A4 (joint policy-trait model by slope prior, `pooling_covariates_joint.csv`) and A5 (leave-one-state-out predictions, † = estimate outside its 95% predictive interval, `pooling_loo.csv`, `pooling_graduation_loo.csv`) for the paper, formatted from the CSVs above (no new variables): coefficients with school-clustered SEs in parentheses and stars (* p<0.10, ** p<0.05, *** p<0.01; none on the same-sample first stage, whose p-value is not saved), and notes defining each state's outcome.
- `event_study_by_state.csv` (from `code/11_event_study.py`): one row per state, spec, outcome, and event time: `spec` (`main`: CCD grade-12 denominator; `grad_denom`: completions ÷ state graduate count, dose recomputed, on step 8's graduate-denominator schools; both use `enroll` for the enrollment outcome), `outcome` (`fcr` FAFSA completion, CCD grade-12 denominator; `enroll` college enrollment rate as a share), `e` (event time; `e = -1` is the omitted reference class, stored as `beta = se = 0`), `beta` (coefficient on dose × 1[e]: gap in the outcome between dose 1 and dose 0, relative to that gap at e = −1), `se` (school-clustered), `ci_lo` / `ci_hi` (95%, t with clusters − 1 df), `class_year`, `n_schools` (schools with the outcome in that class; panel unbalanced outside the estimation window), `post` (e ≥ 0), `n_obs`, `n_schools_total`. Sample: the state's main first-stage schools over all their classes, minus partial-rollout and post-repeal classes.
- `event_study_pretrends.csv` (from `code/11_event_study.py`): one row per state, spec, outcome, and test: `test` (`pre_all`: all β_k = 0 for k ≤ −2; `pre_no_dose`: k ≤ −2 except the spec's dose classes, whose FAFSA coefficients are mechanically negative; k ≤ −4 for `main` and `grad_denom`, other classes for `clean_dose`), `n_coefs`, `F` (cluster-robust Wald F), `p` (F with (n_coefs, clusters − 1) df), `classes` (event times tested), `n_obs`, `n_schools_total`. Blank `F`/`p` when no class is tested (e.g. Louisiana: FSA starts at e = −3).
- `pooling_hyper.csv` (from `code/12_aggregation.R`): Bayesian hierarchical pooling (Meager 2019; baggr's Rubin model) of each state's `main` `beta` and `se`, one row per `input_spec` (step-6/8 spec pooled: `common_window`, the main analysis, every prior; `main`, Deneault's window that differs across states, `main` prior only, window sensitivity) × `outcome` (`fafsa_completion` from `first_stage_by_state.csv`, `college_enrollment` from `reduced_form_by_state.csv`), `model`, `prior`, and `parameter`. Model: beta_hat_k ~ N(beta_k, se_k²), beta_k ~ N(mu + (Z_k − Zbar)'delta, sigma_beta²). `model` = `no_covariate` (delta = 0) or `covariate` (the joint policy traits of `pooling_covariates_joint.csv`, `completion_only`, `alt_app`, `lea_assist`, `staff_waiver`, centered on the pooled states' means; DECISIONS 2026-12-04). `prior` (scale s = 1 for FAFSA completion, 0.5 for college enrollment): `main` (weakly informative: mu ~ N(0, s²), sigma_beta ~ Half-Normal(0, 0.5s)); `flat_uniform` (flat mu, sigma_beta ~ Uniform(0, 1); BDA3 default); `half_cauchy_05` (main prior on mu, sigma_beta ~ half-Cauchy(0, 0.05), favoring similar states). In every prior set each slope has the ridge prior delta_j ~ N(0, (0.05s)²). sigma_beta is bounded at 1 in every prior (grid). `parameter`: `mu` (hypermean: pooled average effect; in `covariate`, the average fitted effect across the pooled states), `sigma_beta` (hyper-SD: SD of true state effects; in `covariate`, the spread the traits leave unexplained), `delta_<trait>` (`covariate` only: slope on the trait, the difference where it = 1 holding the other traits fixed), `new_state` (posterior predictive effect in a new state; in `covariate`, one with the pooled states' average traits), `predict_CT` / `predict_PA` (posterior predictive at each state's own traits; out-of-sample test). Columns `n_states`, `mean`, `sd`, `q025`, `q975` (95% interval), `p_gt0` (posterior probability > 0). 20,000 exact draws (sigma_beta on a grid), seed fixed. baggr's vignette writes the hypermean as τ, the hyper-SD as σ_τ, and the covariate coefficient as β.
- `pooling_states.csv` (from `code/12_aggregation.R`): one row per outcome × (`input_spec` = `common_window`) × `model` (`no_covariate`, `covariate`; main prior) × state: `completion_only`, `alt_app`, `lea_assist`, `staff_waiver` (the state's traits, as in `pooling_covariates_joint.csv`), `beta`, `se` (state estimate), `center_mean`, `center_q025`, `center_q975` (posterior mean and 95% interval of the state's center: mu, or its fitted center mu + (Z_k − Zbar)'delta in `covariate`), `beta_k_mean`, `beta_k_q025`, `beta_k_q975` (posterior of the state's true effect after partial pooling toward its center), `omega_k` (Meager's pooling factor, her eq. 6: se_k² ÷ (sigma_beta² + se_k²) at the model's posterior mean of sigma_beta²; the weight on the center in E[beta_k]; 0 = keeps its own estimate, 1 = fully pooled), `omega_bar` (average of `omega_k` over the outcome's states), `lambda_gp` (Gelman & Pardoe 2006 generalized pooling factor, Meager eq. 8: 1 − var_k(E[eps_k]) ÷ E[var_k(eps_k)], eps_k = beta_k − center_k, from posterior draws). `omega_bar` and `lambda_gp` repeat within an outcome × model.
- `pooling_covariates_joint.csv` (from `code/12_aggregation.R`, `joint_covariate_rows`): all policy covariates in one model with a ridge prior (Meager 2019, Sec. V.B), `common_window`, main prior on mu and sigma_beta; one row per `outcome` x `slope_prior` x `parameter`. Model: beta_k ~ N(mu + (Z_k - Zbar)'delta, sigma_beta^2), delta_j ~ N(0, `slope_sd`^2) independently; Z is centered within each outcome's states and holds `completion_only` (completion-only policy: `graduation_consequence` = `none`, CA, NY, PA), `alt_app` (`alternative_application` names an application for students who cannot file a FAFSA; Louisiana's citizens-only TOPS application = 0), `lea_assist` (`lea_support` = `assist`) and `staff_waiver` (school or district staff can waive the requirement for a student; the 'School or district staff' tier of `10_export_tables.waiver_tier`; a good-faith attestation is not a waiver). Columns `input_spec`, `outcome`, `slope_prior` (`main`, or the sensitivity checks `tight` and `loose`), `slope_sd` (prior SD of each slope: tight/main/loose 0.025/0.05/0.10 for FAFSA completion, halved to 0.0125/0.025/0.05 for college enrollment like every other prior, `SLOPE_SDS` x `OUTCOME_SCALE`), `n_states`, `parameter` (`mu`: average fitted effect across the outcome's states; a covariate name: its slope, the difference where the trait = 1 holding the other traits fixed; `sigma_beta`), `states_x1` (pooled states with the trait = 1; blank for `mu`, `sigma_beta`), `mean`, `sd`, `q025`, `q975`, `p_gt0`, `omega_bar`, `lambda_gp`. Slopes are cross-state associations, not causal effects.
- `heterogeneity_by_state.csv` (from `code/15_heterogeneity.py`): within-state heterogeneity on the `common_window` samples (steps 6/8), one row per `state` × `outcome` (`fcr` first stage, `enroll` reduced form) × `dimension` × `version`. Model: y ~ D×Post + D×Post×Z + class×Z + controls | school + class (main controls, weights, school-clustered SEs). `dimension`: from the panel (school mean over the sample's pre-mandate classes) `poverty` (`share_frl`), `hispanic` (`share_hispanic`), `size` (`enroll_total`), `rural` (NCES locale 41–43 in any pre class), `charter` (CCD charter in any pre class); from `school_traits.parquet` `nbhd_poverty`, `counselors`, `el_share`, `dist_2yr`, `dist_4yr`. `version`: `median` (Z = 1 above the state's median school; binary traits = the indicator) `zscore` (Z winsorized at the state's 1st/99th percentiles, then standardized within the state; not for binary traits), or `absolute` (same winsorizing, then (Z − common center) ÷ unit, only for traits measured the same way in every state: `hispanic` and `el_share` per 10 pp, `nbhd_poverty` per 100 IPR points (1× the poverty line), `size` per 500 students, `counselors` per 0.1 FTE per 100 students, `dist_2yr`/`dist_4yr` per 10 km; not FRL `poverty`; the center is the median school across all states' first-stage samples, so b is the effect at the same trait level in every state). Binary traits with fewer than 10 schools in a group are skipped (charter runs in CA, IL, IN, LA, NJ, NY, TX). Columns: `beta`, `beta_se` (effect at Z = 0: low group, the state mean, or the common center), `theta`, `theta_se`, `theta_p` (difference for Z = 1, or per SD), `beta_high` (= beta + theta, median only), `n_obs`, `n_schools`, `n_high`, `z_median`, `z_mean`, `z_sd` (trait in levels), `z_center` (`absolute` only: the common center), `classes`. Groups need ≥ 10 schools.
- `data/derived/school_traits.parquet` (from `code/15_heterogeneity.py`): one row per treated `state` × `school_id`, with `nces_id` (the school's ID in its last class up to the reference class) and federal-file traits, each from the newest file whose school year ends by the state's reference class (e = −1), else the oldest: `nbhd_poverty` (−IPR_EST, NCES EDGE School Neighborhood Poverty, income-to-poverty ratio in percent; higher = poorer; 2015-16 to 2021-22), `counselors` (CRDC counselor FTE per 100 students), `el_share` (CRDC English learners ÷ students; both CRDC traits missing where CRDC enrollment < 50; CRDC 2015-16, 2017-18, 2020-21, 2021-22; NCES ID built from LEAID + SCHID because the 2015-16 `COMBOKEY` is in scientific notation for some states; NYC schools matched to CRDC's NYC DOE rows, LEAID 3620580, on the 5-digit school part), `dist_2yr`, `dist_4yr` (km to the nearest public degree-granting 2-year / 4-year college open in IPEDS HD for the reference class's fall; school location from EDGE geocodes 2021-22, else 2018-19), and the years used (`crdc_year`, `poverty_year`, `ipeds_fall`).
- `heterogeneity_pretrends.csv` (from `code/15_heterogeneity.py`): step 11's event study run separately on each median group's schools (all their classes): `state`, `outcome`, `dimension`, `group` (`high`/`low`), `n_schools`, `pre_no_dose_classes`, `pre_no_dose_p`, `pre_all_p`.
- `pooling_heterogeneity.csv` (from `code/16_pool_heterogeneity.R`): `beta` (term `b`) and `theta` (term `theta`) from `heterogeneity_by_state.csv` pooled across states separately (independent parent distributions, Meager 2019 Sec. V.A), with step 12's model and main priors and no state covariates; one row per `outcome` × `dimension` × `version` × `term` × `parameter`: `mu` (average across states), `sigma_beta` (SD across states), `new_state` (posterior predictive for a state outside the sample). Columns `n_states`, `states`, `mean`, `sd`, `q025`, `q975`, `p_gt0`. b and theta are not summed: step 15 does not save their covariance.
- `pooling_heterogeneity_states.csv` (from `code/16_pool_heterogeneity.R`): one row per `outcome` × `dimension` × `version` × `term` × `state`: `estimate`, `se` (step 15), `shrunk_mean`, `shrunk_q025`, `shrunk_q975`, `shrunk_p_gt0` (the state's posterior, pulled toward mu), `omega_k` (weight on mu, se² ÷ (E[sigma_beta²] + se²)), `lambda_gp` (Gelman–Pardoe pooling factor of the cell).
- `data/derived/graduation_rates.parquet` (from `code/17_graduation.py`): one row per `state` × `class_year` × `code` (state school code): school-level **federal** 4-year adjusted cohort graduation rate from each state's own file (`state_files.GRAD_READERS`), linked to CCD as in step 7 (`school_id`, `link`). Columns: `name`, `cohort` (adjusted cohort, where published), `graduates` (where published), `grad_rate` (percent), `grad_rate_bound` (`>`, `<`, or empty), `grad_rate_coded` (bounded values coded as Deneault codes them), `file`. Sources: LA LDOE cohort rates; IL report card 4-year rate (report card year = class); AL ALSDE Federal Grad Rate; TX TEA longitudinal rates calculated for federal accountability (`CALC_FOR_STATE_ACCT` = No); CA CDE ACGR (regular-diploma graduates); IN IDOE Federal Graduation Rate files (classes 2018 on); NH iPlatform cohort graduation (names mapped to codes); NE NDE 4-year cohort; NY NYSED Total Cohort, 4-year outcome as of August (classes 2016 and 2018 unreadable); NJ School Performance Reports FederalGraduationRates (classes 2021 on; not NJDOE's state-calculation ACGR files). Oklahoma: none. Not used for any denominator.
- `graduation_by_state.csv` (from `code/17_graduation.py`): dose × post on `gradrate` = `grad_rate_coded` / 100, per `state` and `spec` (`common_window`, `main`), on the spec's first-stage sample limited to classes with the rate (step 8 `outcome_sample`): `beta`, `se`, `p`, `n_obs`, `n_schools`, `classes`, `schools_first_stage_sample`, `mean_gradrate_pre`, `mean_dose`.
- `pooling_graduation_hyper.csv`, `pooling_graduation_states.csv`, `pooling_graduation_loo.csv` (from `code/18_pool_graduation.R`): the `graduation_by_state.csv` estimates pooled with the step-12 model; same columns as `pooling_hyper.csv`, `pooling_states.csv`, `pooling_loo.csv`, with `outcome` = `graduation` (prior scale 0.5, as college enrollment). Its `covariate` model keeps the single uncentered `completion_only` indicator (`COVARIATE_MODEL = "completion_only"`): mu is the average of states with `completion_only` = 0, `delta` the difference for completion-only-policy states with prior N(0, (0.5s)²) (flat in `flat_uniform`), `new_state` a new state with `completion_only` = 0; `pooling_graduation_states.csv` has no trait columns besides `completion_only`. `predict_CT`/`predict_PA` rows are carried over from the step-12 code and are not reported.
- `graduation_edfacts_check.csv` (from `code/17_graduation.py`): per state, the state rate vs. EDFacts ACGR for the same school and class (classes up to 2021): `n_school_years`, `share_inside_range` (exact state rates within the EDFacts range ± 0.5), `corr_with_midpoint`, `mean_state_minus_mid`. New York is compared one school year later (EDFacts files its August outcome under the next year).
- `graduation_pretrends.csv` (from `code/17_graduation.py`): step 11's event-study Wald tests for `gradrate` on each state's main sample (`pre_all`: all classes ≤ −2; the dose classes are not mechanically related to the graduation rate, so `pre_all` is the relevant test).
- `pooling_loo.csv` (from `code/12_aggregation.R`): leave-one-state-out check, `input_spec` = `common_window`; one row per outcome × `dropped` state: its `beta`, `se`; `mu_mean`, `sigma_beta_mean` without it; `pred_mean`, `pred_q025`, `pred_q975` (posterior predictive for a new state); `inside_95` (whether the dropped state's `beta` lies in the predictive interval).
- `output/figures/pooling_forest.png` (from `code/12_aggregation.R`): covariate model, `common_window` input, main prior. Per outcome, each state's estimate with 95% CI (open, grey), its pooled effect with 95% interval (filled, blue) and its fitted center (diamond); at the bottom, mu with its 95% interval.
- `output/figures/pooling_covariates_joint.png` (from `code/12_aggregation.R`, `coef_plot`): covariate-model slopes with 95% intervals, one panel per outcome, one point per `slope_prior` (tight, main, loose; ordinal blues).
- `pooling_baggr_check.csv` (from `code/13_baggr_check.R`, optional): one row per `outcome` × `model` × `parameter` (as `pooling_hyper.csv`, `common_window` input and `main` prior only): `exact_mean`, `exact_q025`, `exact_q975` (from `pooling_hyper.csv`), `baggr_mean`, `baggr_q025`, `baggr_q975` (baggr 0.8.2 Rubin model, 4 chains × 40,000 iterations, the same main priors: `prior_hypermean = normal(0, s)`, `prior_hypersd = normal(0, 0.5s)`, half-normal because baggr bounds it at 0, and in `covariate` `prior_beta = normal(0, 0.05s)` on the centered traits), `max_rhat` (largest Stan R-hat in the fit), `match` (TRUE if the means differ by < 0.1 and both 95% bounds by < 0.2 posterior SDs of the exact result).
- `output/pooling_summary.md` and `output/pooling_summary.html` (from `code/14_pooling_report.R`): plain-language summary of the pooling (model, notation, what pooling does, priors, results, pooling metrics, prior sensitivity, leave-one-out, baggr check, caveats), with every number read from the pooling CSVs above. Equations and symbols are LaTeX: GitHub and VS Code render them in the `.md`; the `.html` (forest plot embedded) renders them with KaTeX 0.16.9 from cdnjs, so it needs internet access to show formatted math. Regenerated by `run.sh`; not edited by hand.

## `<dataset>.parquet`

- **Produced by:** `code/<script>.py`
- **Unit of observation:**
- **Key (unique):**

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| | | | | | |


## `data/derived/state_outcomes.parquet`

Built by `code/07_build_state_outcomes.py`. One row per school × class in each state's college-going file (Louisiana, Illinois, Alabama, Maryland, Texas, California, Indiana, New Hampshire, Nebraska, Oklahoma, New York, New Jersey so far).

- **Key (unique):** `state`, `class_year`, `code`
- **Rates** are percents as published. A published bound (e.g. `>99`) is stored as its number, with its direction in the matching `*_bound` column (`>` lower bound, `<` upper bound, empty if exact).
- **Breakdown names say their base:** `pct_of_enrolled_*` are shares of enrollees (LA); `pct_of_grads_*` are shares of all graduates (IL, AL). They are not comparable across states.

| Variable | Type | Units | Definition | Source | Missing |
|---|---|---|---|---|---|
| `state` | string | — | Two-letter state code | — | — |
| `class_year` | int | year | Graduating class (spring year). LA: file label "2015-2016 High School Graduates" = 2016. IL: report card year − 2 | state file | — |
| `code` | string | — | State's school code: LA 6-character LDOE site code; IL 15-digit RCDTS (as written in the file); NE 9-digit county + district + school code of the CCD school matched by district and name (`NAME:<district>:<school>` if none); OK CCD county-district-site key (`01-I025-705`) of the school matched by county and name (`NAME:<county>:<school>` if none); NY 12-digit BEDS code (`ENTITY_CD`); NJ 9-digit county-district-school (CDS) code | state file | — |
| `name` | string | — | School name in the state file | state file | — |
| `school_id` | string | — | Stable school ID (as in the panels), via the state code in CCD `st_schid`: same year, else same code in any year; LA alias `031002` → `323002` (Grambling Lab); IL codes compared without the 2-digit type code | derived | not linked (LA 84, IL 53 rows, mostly small or alternative sites) |
| `link` | string | — | `same_year`, `any_year`, or empty (not linked) | derived | — |
| `window` | string | — | Which enrollment rate `pct_enrolled` is: `la_fall_oct31` (enrollment start by Oct 31 of the fall after graduation), `il_12m_sep30` (first enrollment by Sep 30 of the year after graduation), `al_fall_public_instate` (enrolled the fall after graduation at an Alabama public college; no private or out-of-state colleges), `md_within_1yr` (enrolled full- or part-time, any degree status, within one year of graduation; MHEC + NSC), `tx_fall_texas` (enrolled the fall after graduation at a Texas public or private college; THECB; 'not trackable' graduates count as not enrolled), `ca_12m_any` (enrolled at any U.S. college within 12 months of completing high school; CDE, NSC), `in_year_after` (enrolled at any NSC-participating college in the year after graduation; CHE), `nh_year_after` (% of graduates enrolling at a 2- or 4-year college within the year after graduation; NH DOE iExplore; a published rate), `ne_year_after` (on-time public graduates enrolled at any NSC college between June 1 after graduation and May 31 of the next year; CCPE), `ok_year_after_instate` (first-time enrollment at an Oklahoma public or private college in the fall after graduation or later that academic year; OSRHE; no out-of-state colleges), `ny_16m_any` (enrolled at any college, New York or out of state, within 16 months of graduation; NYSED Report Card), `nj_fall` (enrolled at any NSC college in the fall after graduation; NJDOE; lower bound of the published range) | derived | — |
| `graduates` | float | students | High school graduates that school year (all graduates, not a 4-year cohort) | LA "Total HS Graduates"; AL ACHE "High School Graduates" (from ALSDE); MD MLDS "High School Graduates"; TX THECB "Total high school graduates"; CA CDE "High School Completers" (graduates plus non-graduate completers: CHSPE, GED, adult-education diploma); IN CHE "HSGrads"; NH iPlatform total completers (Completers By Status By School); NE CCPE "# On Time HS Grads" (on-time, 4 years or less, public graduates only); OK OSRHE "Number of Graduates" (public high schools; class 2013 on-time only); NY NYSED `TOTAL_GRAD_COUNT` (graduates of the calendar year); **NJ** NJDOE adjusted cohort graduation files "Graduated" (4-year cohort graduates with a state-endorsed diploma, classes 2020-2025; **a 4-year cohort, unlike the other states**, and not the outcome rate's denominator, which is all graduates of the year) | IL (not published); NJ `*`/`N` and classes before 2020; LA `<10`; MD `*`; TX schools with 25 or fewer graduates are not listed |
| `pct_enrolled` | float | percent | **The outcome:** % of the school's graduates enrolled in college in `window` (any U.S. 2- or 4-year college; LA: NSC, + Board of Regents from 2018; IL: NSC) | state file | suppressed |
| `pct_enrolled_bound` | string | — | Bound direction of `pct_enrolled` | state file | — |
| `enrolled` | float | students | LA, NH: `graduates × pct_enrolled / 100` (estimated); AL: published count (2-year + 4-year); MD: published within-one-year count; others: published counts | derived (LA), ACHE (AL), MLDS (MD) | IL; LA if either is missing; MD `*` |
| `enrolled_immediate`, `pct_enrolled_immediate`, `enrolled_within_2yr`, `pct_enrolled_within_2yr` | float | students, percent | **MD:** immediate (full-time, degree-seeking, fall) and within-two-years enrollment counts and rates (÷ graduates). Not to be confused with `enrolled_2yr` (AL: enrolled at 2-year colleges) | MLDS | MD `*`; within two years not yet reported for class 2024; other states |
| `enrolled_2yr`, `enrolled_4yr` | float | students | **AL:** graduates enrolled at Alabama public 2-year / 4-year colleges that fall | ACHE | LA, IL |
| `pct_of_enrolled_2yr`, `pct_of_enrolled_4yr`, `pct_of_enrolled_instate` (+ `_bound`) | float | percent | **LA:** of enrollees, % at 2-year, at 4-year, in state | LA file | suppressed; IL |
| `grad_rate`, `grad_rate_bound` | float, string | percent | **LA:** 4-year cohort graduation rate (classes 2014-2015 from the next year's School Performance Score file, 2016 on from the school graduation summaries). **NJ:** 4-year adjusted cohort graduation rate, state calculation (NJDOE ACGR files, classes 2020-2025) | LA files; NJ `njdoe_acgr` | not published; IL |
| `cohort_count` | float | students | **NJ:** 4-year adjusted cohort count (denominator of `grad_rate`) | NJ `njdoe_acgr` | other states; NJ `*`/`N`, classes before 2020 |
| `cohort_graduates` | float | students | **NY:** 4-year Total Cohort graduates as of August (NYSED graduation-rate databases, classes 2015, 2017, 2019-2025; rows outer-joined by class and BEDS code, so classes before 2021 and 2025 have no rate). The FAFSA graduate denominator for New York (step 8 `COHORT_DENOM_STATES`); `graduates` stays the Report Card count | NY `nysed_downloads` `*_gradrate*.zip` | other states; NY suppressed cells, classes 2016 and 2018 |
| `penroll` | float | share | **LA only (replication):** Deneault's outcome, `(pct_enrolled/100) × (grad_rate/100)` with bounds at the midpoint of the bounded range (`>99` → 99.5, `<1` → 0.5, `>95` → 97.5, `<5` → 2.5) | derived | classes 2012-2013; either input missing; IL |
| `pct_enrolled_16m` (+ `_bound`) | float | percent | **IL:** % of graduates with a first enrollment by Jan 31, two years after graduation (16-month rate). **NJ:** % of graduates enrolled at any point within 16 months of graduation (lower bound of the published range) | IL report card; NJDOE | suppressed; NJ classes 2024 on (not yet published); other states |
| `pct_of_grads_public`, `pct_of_grads_private`, `pct_of_grads_4yr`, `pct_of_grads_2yr`, `pct_of_grads_trade` (+ `_bound`) | float | percent | **IL:** % of all graduates enrolled within 12 months at a public, private, 4-year, 2-year, or trade/vocational (less-than-2-year) institution; 4-year + 2-year + trade = public + private = `pct_enrolled`. **AL:** `pct_of_grads_2yr`, `pct_of_grads_4yr` = Alabama public 2-/4-year enrollees ÷ graduates | IL report card; AL derived from ACHE counts | IL classes before 2017; suppressed; LA |
| `n_community_college` (+ `_bound`) | float | students | **IL:** number of graduates enrolled in community college | IL report card | outside classes 2017-2021; LA |
| `source_file` | string | — | LA: raw file the row was read from; IL: `report card <year>` | — | — |
| `not_found`, `not_trackable` | float | students | **TX:** graduates with a standard ID not found in Texas colleges that fall; graduates with a non-standard ID that cannot be matched (enrolled + not found + not trackable = graduates) | THECB | other states |
| `enrolled_instate`, `enrolled_outstate`, `enrolled_uc`, `enrolled_csu`, `enrolled_ccc`, `enrolled_instate_private`, `enrolled_outstate_4yr`, `enrolled_outstate_2yr` | float | students | **CA:** completers enrolled within 12 months in California / out of state; at UC, CSU, California community colleges, in-state private colleges; out-of-state 4-year and 2-year (in-state + out-of-state = enrolled; UC + CSU + CCC + private = in-state) | CDE | `*` (10 or fewer); other states |
| `enrolled_in_public` | float | students | **IN:** graduates enrolled at an Indiana public college | CHE | `DS`/`NULL`/`***` (suppressed); other states |
| `pct_enrolled_nde_oct15` | float | percent | **NE:** NDE's college-going % (enrolled on October 15 of the year after the first fall; previous Nebraska outcome), merged by class and code | NDE NEP | outside classes 2016-2023; suppressed (`*`, -1); other states |
| `ccpe_match` | string | — | **NE:** how the CCPE school was matched to a CCD code: `exact_same_year`, `exact_any_year`, `words_same_year`, `words_any_year`, `only_hs_same_year`, `only_hs_any_year`, or empty (not matched: 73 rows, classes 2008-2014, schools closed or merged before CCD 2014-15) | derived | other states |
| `enrolled_fall`, `pct_enrolled_fall` (+ `_bound`) | float | students, percent | **OK:** graduates entering an Oklahoma college directly in the fall after graduation, and % of graduates | OSRHE | other states |
| `first_time_any_class` | float | students | **OK:** first-time students that academic year from the school, from any graduating class (direct and delayed) | OSRHE | other states |
| `enrolled_outstate`, `pct_of_grads_outstate` (+ `_bound`) | float | students, percent | **OK:** graduates entering an out-of-state college for the first time during the following academic year, and % of graduates | OSRHE | classes before 2023; `.`; other states |
| `county` | string | — | **OK:** county in the OSRHE file | OSRHE | other states |
| `act_code` | string | — | **OK:** ACT high school code in the OSRHE file (not a state code) | OSRHE | classes from 2019; other states |
| `name_match` | string | — | **OK:** how the school was matched to CCD (steps as `ccpe_match`); empty if not matched (22 rows) | derived | other states |
| `enrolled_instate_public`, `enrolled_instate_private`, `enrolled_outstate`, `enrolled_2yr`, `enrolled_4yr` | float | students | **NY:** graduates enrolled within 16 months at a New York public, New York private, or out-of-state college; at a 2-year (incl. less than 2-year) or 4-year college (public + private + out of state = 2-year + 4-year = `enrolled`). Same names as AL (`enrolled_2yr`, `enrolled_4yr`: Alabama public colleges only), CA and OK (`enrolled_instate_private`, `enrolled_outstate`); compare across states with care | NYSED Report Card | `s` (suppressed); other states unless listed |

## `data/derived/reduced_form_panel.parquet`

- **Produced by:** `code/08_reduced_form.py`
- **Unit of observation:** as `analysis_panel.parquet` (school × class); every panel column is kept.
- **Key (unique):** `school_id`, `class_year`
- **Merge:** left join of `state_outcomes.parquet` (linked rows only) on `state`, `class_year`, `school_id` (one to one); no panel rows added or dropped.

| Variable | Type | Units | Definition | Source | Missing-value codes |
|---|---|---|---|---|---|
| `outcome_window` | string | — | `window` of the state outcome (which enrollment rate) | `state_outcomes` | no outcome for the school and class |
| `pct_enrolled` | float | percent | The state's published college enrollment rate (`state_outcomes.pct_enrolled`) | `state_outcomes` | no outcome; suppressed |
| `enroll` | float | share | `pct_enrolled / 100`, the reduced-form outcome | derived | as `pct_enrolled` |
| `outcome_graduates` | float | students | `state_outcomes.graduates` (state graduate count where published; NJ: 4-year cohort graduates); NY: `state_outcomes.cohort_graduates` (4-year cohort graduates, step 8 `COHORT_DENOM_STATES`) | `state_outcomes` | not published (IL); no row |
| `outcome_cohort_graduates` | float | students | `state_outcomes.cohort_graduates` (NY only) | `state_outcomes` | other states |
| `penroll` | float | share | **LA:** Deneault's outcome (see `state_outcomes`) | `state_outcomes` | other states; LA classes before 2014 |
| `outcome_link` | string | — | How the outcome row linked to CCD (`same_year`, `any_year`) | `state_outcomes` | no outcome |

