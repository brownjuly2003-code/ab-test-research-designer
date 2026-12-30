// This file is auto-generated from FastAPI OpenAPI components.
// Do not edit manually. Run `python scripts/generate_frontend_api_types.py`.

export type AdditionalContext = {
  llm_context?: string;
  observed_results?: SavedObservedResults | null;
};

export type AdvicePayload = {
  brief_assessment: string;
  key_risks: string[];
  design_improvements: string[];
  metric_recommendations: string[];
  interpretation_pitfalls: string[];
  additional_checks: string[];
};

export type AnalysisResponse = {
  calculations: CalculationResponse;
  report: ExperimentReport;
  advice: LlmAdviceResponse;
};

export type AnalysisRunRecord = {
  id: string;
  project_id: string;
  created_at: string;
  summary: AnalysisRunSummary;
  analysis: AnalysisResponse;
};

export type AnalysisRunSummary = {
  metric_type?: string | null;
  sample_size_per_variant?: number | null;
  total_sample_size?: number | null;
  estimated_duration_days?: number | null;
  warnings_count?: number;
  advice_available?: boolean;
};

export type ApiKeyCreateRequest = {
  name: string;
  scope: "read" | "write";
  role?: string | null;
  rate_limit_requests?: number | null;
  rate_limit_window_seconds?: number | null;
};

export type ApiKeyCreateResponse = {
  id: string;
  name: string;
  scope: "read" | "write";
  role?: string | null;
  created_at: string;
  last_used_at?: string | null;
  revoked_at?: string | null;
  rate_limit_requests?: number | null;
  rate_limit_window_seconds?: number | null;
  plaintext_key: string;
};

export type ApiKeyDeleteResponse = {
  id: string;
  deleted: boolean;
};

export type ApiKeyListResponse = {
  keys: ApiKeyRecord[];
  total?: number;
};

export type ApiKeyRecord = {
  id: string;
  name: string;
  scope: "read" | "write";
  role?: string | null;
  created_at: string;
  last_used_at?: string | null;
  revoked_at?: string | null;
  rate_limit_requests?: number | null;
  rate_limit_window_seconds?: number | null;
};

export type AssignmentDistributionBucket = {
  variation_index: number;
  count: number;
  fraction: number;
};

export type AssignmentPreviewRequest = {
  seed: string;
  num_variations: number;
  coverage?: number;
  weights?: number[] | null;
  sample_size?: number;
  user_id_prefix?: string;
  hash_version?: 1 | 2;
};

export type AssignmentPreviewResponse = {
  sample_size: number;
  in_experiment_fraction: number;
  distribution: AssignmentDistributionBucket[];
  sample_assignments: AssignmentPreviewSample[];
};

export type AssignmentPreviewSample = {
  user_id: string;
  variation_index: number;
};

export type AuditLogEntry = {
  id: number;
  ts: string;
  action: string;
  project_id?: string | null;
  project_name?: string | null;
  key_id?: string | null;
  actor?: string | null;
  request_id?: string | null;
  payload_diff?: { [key: string]: unknown[]; } | null;
  ip_address?: string | null;
};

export type AuditLogResponse = {
  entries: AuditLogEntry[];
  total?: number;
};

export type BanditRegretPoint = {
  step: number;
  bandit_cumulative_regret: number;
  uniform_cumulative_regret: number;
};

export type BanditSimulationRequest = {
  arm_rates: number[];
  horizon: number;
  num_simulations?: number;
  seed?: number | null;
};

export type BanditSimulationResponse = {
  arm_allocation: number[];
  best_arm_index: number;
  best_arm_allocation: number;
  probability_best_arm: number;
  final_bandit_regret: number;
  final_uniform_regret: number;
  regret_curve: BanditRegretPoint[];
  num_simulations: number;
  horizon: number;
};

export type CalculationRequest = {
  metric_type: "binary" | "continuous" | "ratio" | "count";
  baseline_value: number;
  std_dev?: number | null;
  exposure_per_user?: number | null;
  cuped_pre_experiment_std?: number | null;
  cuped_correlation?: number | null;
  mde_pct: number;
  planned_test?: ("z_test" | "fisher_exact" | "mann_whitney" | "tost") | null;
  equivalence_margin_pct?: number | null;
  alpha: number;
  power: number;
  expected_daily_traffic: number;
  audience_share_in_test: number;
  traffic_split: number[];
  variants_count: number;
  randomization_unit?: string | null;
  avg_cluster_size?: number | null;
  icc?: number | null;
  actual_counts?: number[] | null;
  seasonality_present?: boolean | null;
  active_campaigns_present?: boolean | null;
  long_test_possible?: boolean | null;
  n_looks?: number;
  analysis_mode?: "frequentist" | "bayesian";
  desired_precision?: number | null;
  credibility?: number;
  holdout_fraction?: number | null;
  mutually_exclusive_experiments?: number | null;
};

export type CalculationResponse = {
  calculation_summary: CalculationSummaryResponse;
  results: CalculationResultsResponse;
  assumptions: string[];
  warnings: WarningResponse[];
  bonferroni_note?: string | null;
  design_effect?: number | null;
  avg_cluster_size?: number | null;
  icc?: number | null;
  clusters_per_variant?: number | null;
  bayesian_sample_size_per_variant?: number | null;
  bayesian_credibility?: number | null;
  bayesian_desired_precision?: number | null;
  bayesian_note?: string | null;
  sequential_boundaries?: { [key: string]: unknown; }[] | null;
  sequential_inflation_factor?: number | null;
  sequential_adjusted_sample_size?: number | null;
  sequential_total_sample_size?: number | null;
  sequential_duration_days?: number | null;
  cuped_std?: number | null;
  cuped_sample_size_per_variant?: number | null;
  cuped_variance_reduction_pct?: number | null;
  cuped_duration_days?: number | null;
  cuped_theta?: number | null;
};

export type CalculationResultsResponse = {
  sample_size_per_variant: number;
  total_sample_size: number;
  effective_daily_traffic: number;
  estimated_duration_days: number;
  holdout_fraction?: number | null;
  mutually_exclusive_experiments?: number | null;
  allocated_daily_traffic?: number | null;
};

export type CalculationSummaryResponse = {
  metric_type: string;
  baseline_value: number;
  mde_pct: number;
  mde_absolute: number;
  alpha: number;
  adjusted_alpha?: number | null;
  power: number;
  planned_test?: string | null;
  equivalence_margin_pct?: number | null;
  equivalence_margin_absolute?: number | null;
};

export type CalculationsSection = {
  sample_size_per_variant: number;
  total_sample_size: number;
  estimated_duration_days: number;
  assumptions: string[];
  planned_test?: string | null;
  design_effect?: number | null;
  clusters_per_variant?: number | null;
};

export type CategoricalResultsRequest = {
  table: number[][];
  alpha?: number;
  test_type?: "chi_square" | "g_test";
};

export type CategoricalResultsResponse = {
  test_type: string;
  chi_square: number;
  degrees_of_freedom: number;
  p_value: number;
  is_significant: boolean;
  cramers_v: number;
  n_total: number;
  num_rows: number;
  num_cols: number;
  min_expected_count: number;
  low_expected_warning: boolean;
  verdict: string;
  interpretation: string;
};

export type ComparisonExportRequest = {
  project_ids: string[];
  analysis_run_ids?: { [key: string]: string; };
  format: "pdf" | "markdown";
};

export type ComparisonRangeSummary = {
  min: number;
  max: number;
  median: number;
};

export type ComparisonSensitivity = {
  cells: SensitivityCell[];
  current_mde?: number | null;
  current_power?: number | null;
  sample_size_basis?: "per_variant" | "average" | "unknown";
};

export type ConstraintsConfig = {
  seasonality_present: boolean;
  active_campaigns_present: boolean;
  returning_users_present: boolean;
  interference_risk: string;
  technical_constraints: string;
  legal_or_ethics_constraints: string;
  known_risks: string;
  deadline_pressure: string;
  long_test_possible: boolean;
  n_looks?: number;
  analysis_mode?: "frequentist" | "bayesian";
  desired_precision?: number | null;
  credibility?: number;
  holdout_fraction?: number | null;
  mutually_exclusive_experiments?: number | null;
};

export type ConversionCountBucket = {
  metric: string;
  count: number;
  value_sum: number;
};

export type ConversionEvent = {
  user_id: string;
  metric: string;
  value?: number;
  idempotency_key?: string | null;
  occurred_at?: string | null;
};

export type ConversionIngestRequest = {
  conversions: ConversionEvent[];
};

export type DecisionEvidenceSummary = {
  policy_version?: string | null;
  minimum_worthwhile_effect?: number | null;
  mwe_source?: string | null;
  planned_power?: number | null;
  require_practical_evidence?: boolean | null;
  winning_arms?: { [key: string]: unknown; }[];
  power_achieved_not_used?: boolean;
};

export type DecisionPolicySummary = {
  version: string;
  require_practical_evidence: boolean;
  practical_rule: string;
  mwe_scale: string;
  minimum_worthwhile_effect?: number | null;
  minimum_worthwhile_effect_relative_pct?: number | null;
  mwe_source: string;
  metric_type?: string | null;
  baseline_value?: number | null;
  planned_power?: number | null;
  evidence_fields?: string[];
};

export type DecisionReadoutResponse = {
  experiment_id: string;
  verdict: "ship" | "no_ship" | "keep_running";
  decision_status: "evaluable" | "not_evaluable";
  confidence: "high" | "medium" | "low";
  reasons?: DecisionReason[];
  blockers?: DecisionReason[];
  policy?: DecisionPolicySummary | null;
  evidence?: DecisionEvidenceSummary | null;
};

export type DecisionReason = {
  code: string;
  params?: { [key: string]: unknown; };
};

export type DescriptiveTrimmedResult = {
  metric_type: string;
  observed_effect: number;
  observed_effect_relative: number | null;
  control_rate?: number | null;
  treatment_rate?: number | null;
  ci_level: number;
  verdict: string;
  interpretation: string;
  lineage?: ResultsLineageDisclosure;
  effect_size?: number | null;
  effect_size_label?: string | null;
  effect_size_ci_lower?: number | null;
  effect_size_ci_upper?: number | null;
  ci_lower: null;
  ci_upper: null;
  p_value: null;
  test_statistic: null;
  is_significant: null;
  power_achieved: null;
};

export type DiagnosticsAuthSummary = {
  enabled: boolean;
  mode: string;
  write_enabled: boolean;
  readonly_enabled: boolean;
  legacy_tokens_enabled?: boolean;
  api_keys_enabled?: boolean;
  admin_token_enabled?: boolean;
  public_demo?: boolean;
  session_scope?: ("read" | "write" | "admin") | null;
  session_source?: ("legacy" | "api_key" | "admin_token" | "anonymous") | null;
  session_can_write?: boolean;
  session_admin_authenticated?: boolean;
  accepted_headers: string[];
  read_only_methods: string[];
};

export type DiagnosticsFrontendSummary = {
  serve_frontend_dist: boolean;
  dist_path?: string | null;
  dist_exists: boolean;
};

export type DiagnosticsGuardsSummary = {
  security_headers_enabled: boolean;
  rate_limit_enabled: boolean;
  rate_limit_requests: number;
  rate_limit_window_seconds: number;
  auth_failure_limit: number;
  auth_failure_window_seconds: number;
  max_request_body_bytes: number;
  max_workspace_body_bytes: number;
  max_slack_body_bytes?: number;
  slack_rate_limit_requests?: number;
  compute_admission_enabled?: boolean;
  compute_max_heavy_concurrent?: number;
};

export type DiagnosticsLlmSummary = {
  provider: string;
  base_url?: string | null;
  timeout_seconds: number;
  max_attempts: number;
  initial_backoff_seconds: number;
  backoff_multiplier: number;
};

export type DiagnosticsLoggingSummary = {
  level: string;
  format: string;
};

export type DiagnosticsNetworkSummary = {
  direct_peer: string | null;
  forwarded_for_chain: string[];
  trusted_proxy_hops: number;
  trusted_proxies?: string[] | null;
  resolved_client: string;
  resolved_from: "forwarded_header" | "direct_peer";
};

export type DiagnosticsResponse = {
  status: string;
  generated_at: string;
  started_at: string;
  uptime_seconds: number;
  environment: string;
  app_version: string;
  app_git_sha: string;
  request_timing_headers_enabled: boolean;
  storage: DiagnosticsStorageSummary;
  frontend: DiagnosticsFrontendSummary;
  llm: DiagnosticsLlmSummary;
  logging: DiagnosticsLoggingSummary;
  auth: DiagnosticsAuthSummary;
  guards: DiagnosticsGuardsSummary;
  network: DiagnosticsNetworkSummary;
  runtime: DiagnosticsRuntimeSummary;
  webhooks: DiagnosticsWebhooksSummary;
  topology: DiagnosticsTopologySummary;
  retention: DiagnosticsRetentionSummary;
};

export type DiagnosticsRetentionSummary = {
  exposures_days?: number;
  conversions_days?: number;
  audit_days?: number;
  webhook_deliveries_days?: number;
  auto_purge_enabled?: boolean;
  notes?: string;
};

export type DiagnosticsRuntimeSummary = {
  total_requests: number;
  success_responses: number;
  client_error_responses: number;
  server_error_responses: number;
  auth_rejections: number;
  rate_limited_responses?: number;
  request_body_rejections?: number;
  compute_capacity_rejections?: number;
  last_request_at?: string | null;
  last_error_at?: string | null;
  last_error_code?: string | null;
  process_time_ms_count?: number;
  process_time_ms_avg?: number | null;
  process_time_ms_max?: number | null;
  error_rate?: number;
};

export type DiagnosticsStorageSummary = {
  db_path?: string | null;
  db_parent_path?: string | null;
  disk_free_bytes?: number | null;
  db_exists: boolean;
  db_size_bytes: number;
  schema_version: number;
  sqlite_user_version: number;
  busy_timeout_ms: number;
  journal_mode: string;
  synchronous: string;
  write_probe_ok: boolean;
  write_probe_detail: string;
  projects_total: number;
  archived_projects_total: number;
  analysis_runs_total: number;
  export_events_total: number;
  project_revisions_total: number;
  workspace_bundle_schema_version: number;
  workspace_signature_enabled: boolean;
  latest_project_updated_at?: string | null;
};

export type DiagnosticsTopologySummary = {
  supported?: string;
  rate_limit_state?: string;
  runtime_counters_scope?: string;
  notes?: string;
};

export type DiagnosticsWebhooksSummary = {
  pending: number;
  retrying: number;
  delivered: number;
  failed: number;
  oldest_due_age_seconds?: number | null;
};

export type ExclusionEvent = {
  user_id: string;
  exclusion_reason?: string;
};

export type ExclusionIngestRequest = {
  exclusions: ExclusionEvent[];
};

export type ExperimentAssignmentRequest = {
  user_id: string;
  attributes?: { [key: string]: unknown; } | null;
  hash_version?: 1 | 2;
};

export type ExperimentAssignmentResponse = {
  experiment_id: string;
  user_id: string;
  seed: string;
  variation_index: number;
  in_experiment: boolean;
  hash?: number | null;
  num_variations: number;
  coverage: number;
  weights: number[];
  hash_version: number;
  sticky?: boolean;
  namespace_excluded?: boolean;
  targeting_excluded?: boolean;
  growthbook: GrowthBookAssignmentResult;
};

export type ExperimentDesignSection = {
  variants: VariantDefinition[];
  randomization_unit: string;
  traffic_split: number[];
  target_audience: string;
  inclusion_criteria: string;
  exclusion_criteria: string;
  recommended_duration_days: number;
  stopping_conditions: string[];
};

export type ExperimentInput = {
  project: ProjectContext;
  hypothesis: HypothesisContext;
  setup: ExperimentSetup;
  metrics: MetricsConfig;
  constraints: ConstraintsConfig;
  additional_context?: AdditionalContext;
};

export type ExperimentReport = {
  executive_summary: string;
  calculations: CalculationsSection;
  experiment_design: ExperimentDesignSection;
  metrics_plan: MetricsPlanSection;
  guardrail_metrics?: GuardrailMetricReport[];
  risks: RisksSection;
  recommendations: RecommendationsSection;
  open_questions: string[];
};

export type ExperimentSetup = {
  experiment_type: string;
  randomization_unit: string;
  traffic_split: number[];
  expected_daily_traffic: number;
  audience_share_in_test: number;
  variants_count: number;
  inclusion_criteria: string;
  exclusion_criteria: string;
  avg_cluster_size?: number | null;
  icc?: number | null;
  namespace?: NamespaceConfig | null;
  targeting_rules?: TargetingRule[];
};

export type ExportEventRecord = {
  id: string;
  project_id: string;
  analysis_run_id?: string | null;
  format: "markdown" | "html" | "pdf";
  created_at: string;
};

export type ExportResponse = {
  content: string;
};

export type ExposureCountBucket = {
  variation_index: number;
  count: number;
};

export type ExposureEvent = {
  user_id: string;
  variation_index: number;
  occurred_at?: string | null;
};

export type ExposureIngestRequest = {
  exposures: ExposureEvent[];
};

export type GrowthBookAssignmentResult = {
  key: string;
  variationId: number;
  inExperiment: boolean;
  hashUsed: boolean;
  hashAttribute: string;
  hashValue: string;
  bucket?: number | null;
};

export type GuardrailMetricInput = {
  name: string;
  metric_type: "binary" | "continuous";
  baseline_rate?: number | null;
  baseline_mean?: number | null;
  std_dev?: number | null;
  direction?: "increase_is_bad" | "decrease_is_bad";
  non_inferiority_margin_pct?: number | null;
};

export type GuardrailMetricReport = {
  name: string;
  metric_type: string;
  baseline: number;
  detectable_mde_pp?: number | null;
  detectable_mde_absolute?: number | null;
  note: string;
};

export type HTTPValidationError = {
  detail?: ValidationError[];
};

export type HealthResponse = {
  status: string;
  service: string;
  version: string;
  git_sha: string;
  environment: string;
};

export type HoldoutEvent = {
  user_id: string;
};

export type HoldoutIngestRequest = {
  holdout: HoldoutEvent[];
};

export type HypothesisCandidate = {
  change: string;
  rationale: string;
  primary_metric: string;
  expected_direction: "increase" | "decrease";
};

export type HypothesisContext = {
  change_description: string;
  target_audience: string;
  business_problem: string;
  hypothesis_statement: string;
  what_to_validate: string;
  desired_result: string;
};

export type HypothesisIdeationRequest = {
  project_context: { [key: string]: unknown; };
  business_problem?: string | null;
  setup?: { [key: string]: unknown; } | null;
  metrics?: { [key: string]: unknown; } | null;
  constraints?: { [key: string]: unknown; } | null;
  count?: number;
  [key: string]: unknown;
};

export type HypothesisIdeationResponse = {
  available: boolean;
  provider: string;
  model: string;
  hypotheses: HypothesisCandidate[];
  raw_text: string | null;
  error: string | null;
  error_code?: string | null;
};

export type IdentityIngestRequest = {
  identities: IdentityLink[];
};

export type IdentityLink = {
  anonymous_id: string;
  canonical_id: string;
};

export type IngestResultResponse = {
  received: number;
  recorded: number;
  deduplicated: number;
};

export type IngestionSummaryResponse = {
  experiment_id: string;
  exposures_total: number;
  exposure_counts: ExposureCountBucket[];
  conversions_total: number;
  conversion_counts: ConversionCountBucket[];
};

export type LiveAlwaysValidBlock = {
  status: string;
  always_valid_p_value?: number | null;
  confidence_level?: number | null;
  ci_sequence_lower?: number | null;
  ci_sequence_upper?: number | null;
  is_significant?: boolean | null;
  mixture_variance?: number | null;
  note?: string | null;
};

export type LiveArmStat = {
  variation_index: number;
  exposed_users: number;
  converted_users: number;
  conversion_rate?: number | null;
  mean?: number | null;
  std?: number | null;
  ratio?: number | null;
};

export type LiveComparison = {
  treatment_index: number;
  status: string;
  control: LiveArmStat;
  treatment: LiveArmStat;
  analysis?: ResultsResponse | null;
  probability_treatment_beats_control?: number | null;
  sequential_significant?: boolean | null;
  per_look_applicability?: PerLookApplicability | null;
  always_valid?: LiveAlwaysValidBlock | null;
  note?: string | null;
};

export type LiveCupedArmStat = {
  variation_index: number;
  covariate_users: number;
  exposed_users: number;
  coverage?: number | null;
  unadjusted_mean?: number | null;
  adjusted_mean?: number | null;
  adjusted_std?: number | null;
};

export type LiveCupedBlock = {
  status: string;
  note: string;
  theta?: number | null;
  num_covariates?: number | null;
  covariates?: LiveCupedCovariate[];
  variance_reduction_pct?: number | null;
  covariate_users_total?: number | null;
  exposed_users_total?: number | null;
  coverage_total?: number | null;
  selection_caveat?: string | null;
  comparisons?: LiveCupedComparison[];
};

export type LiveCupedComparison = {
  treatment_index: number;
  status: string;
  control: LiveCupedArmStat;
  treatment: LiveCupedArmStat;
  analysis?: ResultsResponse | null;
  variance_reduction_pct?: number | null;
  note?: string | null;
};

export type LiveCupedCovariate = {
  name: string;
  theta: number;
};

export type LiveEventTimingBlock = {
  status: string;
  metric?: string | null;
  horizon_days?: number | null;
  in_window?: number | null;
  late?: number | null;
  out_of_order?: number | null;
  total?: number | null;
};

export type LiveExclusionBlock = {
  status: string;
  total_filtered?: number | null;
  manual_filtered?: number | null;
  rate_spike_filtered?: number | null;
};

export type LiveGuardrailArmStat = {
  variation_index: number;
  exposed_users: number;
  point_estimate?: number | null;
};

export type LiveGuardrailBlock = {
  status: string;
  note: string;
  any_breached?: boolean;
  metrics?: LiveGuardrailMetricResult[];
};

export type LiveGuardrailComparison = {
  treatment_index: number;
  status: string;
  control: LiveGuardrailArmStat;
  treatment: LiveGuardrailArmStat;
  effect?: number | null;
  harm?: number | null;
  harm_lower_bound?: number | null;
  alpha?: number | null;
  margin?: number | null;
  p_value?: number | null;
  is_breached?: boolean | null;
  note?: string | null;
};

export type LiveGuardrailMetricResult = {
  name: string;
  metric_type: string;
  direction: string;
  margin_pct?: number | null;
  status: string;
  comparisons?: LiveGuardrailComparison[];
};

export type LiveHoldoutArmStat = {
  label: string;
  exposed_users: number;
  converted_users: number;
  conversion_rate?: number | null;
  mean?: number | null;
  std?: number | null;
};

export type LiveHoldoutBlock = {
  status: string;
  note: string;
  treated?: LiveHoldoutArmStat | null;
  holdout?: LiveHoldoutArmStat | null;
  analysis?: ResultsResponse | null;
  probability_treated_beats_holdout?: number | null;
  always_valid?: LiveAlwaysValidBlock | null;
  treated_users_total?: number | null;
  holdout_users_total?: number | null;
};

export type LiveIdentityResolutionBlock = {
  status: string;
  linked_identities?: number | null;
  canonicalized_events?: number | null;
  merged_users?: number | null;
};

export type LivePopulationBlock = {
  status: string;
  policy_version?: string | null;
  fingerprint?: string | null;
  treated_users?: number | null;
  holdout_users?: number | null;
  excluded_users?: number | null;
  manual_excluded?: number | null;
  rate_spike_excluded?: number | null;
  linked_identities?: number | null;
  policy_aligned?: boolean | null;
};

export type LiveSequentialBlock = {
  status: string;
  n_looks: number;
  planned_sample_size_per_variant?: number | null;
  total_exposed?: number;
  information_fraction?: number | null;
  current_boundary_z?: number | null;
  plan_stored?: boolean | null;
  note: string;
};

export type LiveSrmBlock = {
  status: string;
  chi_square?: number | null;
  p_value?: number | null;
  is_srm?: boolean;
  observed_counts?: number[];
  expected_counts?: number[];
  verdict: string;
};

export type LiveStatsResponse = {
  experiment_id: string;
  metric_type: string;
  primary_metric_name: string;
  exposures_total: number;
  conversions_total: number;
  disclaimer: string;
  srm: LiveSrmBlock;
  comparisons: LiveComparison[];
  sequential: LiveSequentialBlock;
  cuped: LiveCupedBlock;
  stratified: LiveStratifiedBlock;
  guardrail: LiveGuardrailBlock;
  holdout: LiveHoldoutBlock;
  event_timing: LiveEventTimingBlock;
  identity_resolution: LiveIdentityResolutionBlock;
  exclusions: LiveExclusionBlock;
  population: LivePopulationBlock;
};

export type LiveStratifiedBlock = {
  status: string;
  note: string;
  num_strata?: number | null;
  stratified_users_total?: number | null;
  exposed_users_total?: number | null;
  comparisons?: LiveStratifiedComparison[];
};

export type LiveStratifiedComparison = {
  treatment_index: number;
  status: string;
  effect?: number | null;
  alpha?: number | null;
  standard_error?: number | null;
  test_statistic?: number | null;
  p_value?: number | null;
  ci_lower?: number | null;
  ci_upper?: number | null;
  ci_level?: number | null;
  is_significant?: boolean | null;
  variance_reduction_pct?: number | null;
  num_strata?: number | null;
  strata?: LiveStratumEffect[];
  note?: string | null;
};

export type LiveStratumEffect = {
  stratum: string;
  users: number;
  control_users: number;
  treatment_users: number;
  effect?: number | null;
};

export type LlmAdviceRequest = {
  project_context: { [key: string]: unknown; };
  hypothesis?: { [key: string]: unknown; } | null;
  setup?: { [key: string]: unknown; } | null;
  metrics?: { [key: string]: unknown; } | null;
  constraints?: { [key: string]: unknown; } | null;
  additional_context?: { [key: string]: unknown; } | null;
  calculation_results?: { [key: string]: unknown; } | null;
  warnings?: { [key: string]: unknown; }[] | null;
  [key: string]: unknown;
};

export type LlmAdviceResponse = {
  available: boolean;
  provider: string;
  model: string;
  advice: AdvicePayload | null;
  raw_text: string | null;
  error: string | null;
  error_code?: string | null;
};

export type MetricPValue = {
  label: string;
  p_value: number;
};

export type MetricsConfig = {
  primary_metric_name: string;
  metric_type: "binary" | "continuous" | "ratio" | "count";
  baseline_value: number;
  expected_uplift_pct?: number | null;
  mde_pct: number;
  exposure_per_user?: number | null;
  planned_test?: ("z_test" | "fisher_exact" | "mann_whitney" | "tost") | null;
  equivalence_margin_pct?: number | null;
  alpha: number;
  power: number;
  std_dev?: number | null;
  cuped_pre_experiment_std?: number | null;
  cuped_correlation?: number | null;
  numerator_metric_name?: string | null;
  denominator_metric_name?: string | null;
  secondary_metrics?: string[];
  guardrail_metrics?: GuardrailMetricInput[];
};

export type MetricsPlanSection = {
  primary: string[];
  secondary: string[];
  guardrail: string[];
  diagnostic: string[];
};

export type ModelledRunRequest = {
  example: "synthetic" | "synthetic-guardrails";
  unit: "assigned_users" | "orders" | "revenue" | "unknown";
  csv_row: string;
};

export type MonteCarloSimulationResponse = {
  num_simulations: number;
  percentiles: { [key: string]: number; };
  probability_uplift_positive: number;
  probability_uplift_above_threshold: { [key: string]: number; };
  simulated_uplifts: number[];
};

export type MultiProjectComparisonRequest = {
  project_ids: string[];
  analysis_run_ids?: { [key: string]: string; };
};

export type MultiProjectComparisonResponse = {
  projects: ProjectComparisonItem[];
  shared_warnings: string[];
  shared_risks: string[];
  shared_assumptions: string[];
  unique_per_project: { [key: string]: ProjectUniqueInsights; };
  sample_size_range: ComparisonRangeSummary;
  duration_range: ComparisonRangeSummary;
  metric_types_used: string[];
  recommendation_highlights: string[];
  monte_carlo_distribution?: { [key: string]: MonteCarloSimulationResponse; } | null;
};

export type MultipleTestingMetricResult = {
  label: string;
  p_value: number;
  adjusted_p_value: number;
  rejected: boolean;
};

export type MultipleTestingRequest = {
  metrics: MetricPValue[];
  level?: number;
  method?: "bh" | "holm";
};

export type MultipleTestingResponse = {
  method: "bh" | "holm";
  level: number;
  num_tests: number;
  num_rejected: number;
  threshold_rank: number;
  critical_value: number;
  results: MultipleTestingMetricResult[];
};

export type NamespaceConfig = {
  id: string;
  range_start: number;
  range_end: number;
};

export type ObservedResultsBinary = {
  control_conversions: number;
  control_users: number;
  treatment_conversions: number;
  treatment_users: number;
  alpha?: number;
};

export type ObservedResultsContinuous = {
  control_mean: number;
  control_std: number;
  control_n: number;
  treatment_mean: number;
  treatment_std: number;
  treatment_n: number;
  alpha?: number;
  equivalence_margin?: number | null;
};

export type ObservedResultsCount = {
  control_events: number;
  control_exposure: number;
  treatment_events: number;
  treatment_exposure: number;
  alpha?: number;
};

export type ObservedResultsRanked = {
  control_values: number[];
  treatment_values: number[];
  alpha?: number;
  quantile?: number;
  trim?: number;
};

export type OmnibusGroupSummary = {
  n: number;
  mean?: number | null;
  std?: number | null;
  median?: number | null;
  mean_rank?: number | null;
};

export type OmnibusResultsRequest = {
  test_type: "welch_anova" | "kruskal_wallis";
  groups: number[][];
  alpha?: number;
};

export type OmnibusResultsResponse = {
  test_type: string;
  test_statistic: number;
  df_numerator: number;
  df_denominator?: number | null;
  p_value: number;
  is_significant: boolean;
  effect_size: number;
  effect_size_label: string;
  num_groups: number;
  n_total: number;
  group_summaries: OmnibusGroupSummary[];
  verdict: string;
  interpretation: string;
};

export type PairedResultsRequest = {
  test_type: "paired_t" | "wilcoxon" | "mcnemar";
  control_values: number[];
  treatment_values: number[];
  alpha?: number;
};

export type PairedResultsResponse = {
  test_type: string;
  n_pairs: number;
  effect: number;
  effect_label: string;
  ci_lower: number;
  ci_upper: number;
  ci_level: number;
  p_value: number;
  test_statistic: number;
  is_significant: boolean;
  effect_size?: number | null;
  effect_size_label?: string | null;
  method?: string | null;
  n_zero_differences?: number | null;
  n_discordant?: number | null;
  discordant_positive?: number | null;
  discordant_negative?: number | null;
  verdict: string;
  interpretation: string;
};

export type PerLookApplicability = {
  subject: "fixed_horizon" | "obf";
  status: "within_range" | "below_floor" | "unverified" | "unsupported";
  action: "allow" | "warn" | "block";
  reason_codes: ("PER_LOOK_N_BELOW_FLOOR" | "PER_LOOK_EXPECTED_EVENTS_BELOW_FLOOR" | "OUTCOME_CLASS_UNVERIFIED" | "PER_LOOK_DOMAIN_UNSUPPORTED" | "PER_LOOK_FLOOR_UNCONFIRMED")[];
  domain: string;
  report_sha256: string;
  domain_issues: string[];
  outcome_class: string | null;
  class_provenance: string;
  baseline: number | null;
  baseline_source: "design" | "unavailable";
  band: ("balanced" | "unequal") | null;
  allocation_band_assumption: boolean;
  planned_shares: number[] | null;
  planned_counts: number[] | null;
  achieved_counts: number[] | null;
  required_floor: number | null;
  required_events_per_arm: PerLookEvents | null;
  expected_events: PerLookEvents[] | null;
  actual_events: PerLookEvents[] | null;
};

export type PerLookEvents = {
  successes: number;
  failures: number;
};

export type PersistedBundleView = {
  bundle_id: string;
  verdicts: { [key: string]: string; };
  additional_checks?: { [key: string]: { [key: string]: unknown; }; };
  coverage?: { [key: string]: { [key: string]: unknown; }; };
};

export type PersistedDecisionRequest = {
  verdict: "ship" | "hold" | "stop";
  rationale: string;
  idempotency_key?: string | null;
};

export type PersistedOverrideRequest = {
  reason: string;
};

export type PersistedRunPortfolio = {
  runs: PersistedRunSummary[];
};

export type PersistedRunSummary = {
  run_id: string;
  protocol_revision_id: string;
  kind: string;
  status: string;
  started_at: string;
  completed_at: string;
  sealed_at: string;
  bundle_id: string;
  verdicts: { [key: string]: string; };
};

export type PersistedRunView = {
  run_id: string;
  protocol_revision_id: string;
  fixed_modelled_example?: boolean;
  kind: string;
  status: string;
  started_at: string;
  completed_at: string;
  sealed_at: string;
  protocol: { [key: string]: unknown; };
  run: { [key: string]: unknown; };
  sources: { [key: string]: unknown; }[];
  metrics: { [key: string]: unknown; }[];
  findings: { [key: string]: unknown; }[];
  estimates: { [key: string]: unknown; }[];
  decisions: { [key: string]: unknown; }[];
  report_available: boolean;
  bundle: PersistedBundleView;
};

export type PrePeriodEvent = {
  user_id: string;
  value: number;
  covariate_name?: string;
};

export type PrePeriodIngestRequest = {
  pre_period_values: PrePeriodEvent[];
};

export type ProjectArchiveResponse = {
  id: string;
  archived: boolean;
  archived_at?: string | null;
};

export type ProjectComparisonDelta = {
  sample_size_per_variant: number;
  total_sample_size: number;
  estimated_duration_days: number;
  warnings_count: number;
};

export type ProjectComparisonItem = {
  id: string;
  project_name: string;
  updated_at: string;
  analysis_created_at: string;
  last_analysis_at?: string | null;
  analysis_run_id: string;
  metric_type: string;
  primary_metric: string;
  sample_size_per_variant: number;
  total_sample_size: number;
  estimated_duration_days: number;
  warnings_count: number;
  warning_codes: string[];
  risk_highlights: string[];
  assumptions: string[];
  advice_available: boolean;
  executive_summary: string;
  warning_severity: string;
  recommendation_highlights: string[];
  sensitivity?: ComparisonSensitivity | null;
  observed_results?: ResultsResponse | DescriptiveTrimmedResult | null;
};

export type ProjectComparisonResponse = {
  base_project: ProjectComparisonItem;
  candidate_project: ProjectComparisonItem;
  deltas: ProjectComparisonDelta;
  shared_warning_codes: string[];
  base_only_warning_codes: string[];
  candidate_only_warning_codes: string[];
  shared_assumptions: string[];
  base_only_assumptions: string[];
  candidate_only_assumptions: string[];
  shared_risk_highlights: string[];
  base_only_risk_highlights: string[];
  candidate_only_risk_highlights: string[];
  metric_alignment_note: string;
  highlights: string[];
  summary: string;
};

export type ProjectContext = {
  project_name: string;
  domain: string;
  product_type: string;
  platform: string;
  market: string;
  project_description: string;
};

export type ProjectDeleteResponse = {
  id: string;
  deleted: boolean;
};

export type ProjectExportMarkRequest = {
  format: "markdown" | "html" | "pdf";
  analysis_run_id?: string | null;
};

export type ProjectHistoryResponse = {
  project_id: string;
  analysis_total: number;
  analysis_limit: number;
  analysis_offset: number;
  export_total: number;
  export_limit: number;
  export_offset: number;
  analysis_runs: AnalysisRunRecord[];
  export_events: ExportEventRecord[];
};

export type ProjectListItem = {
  id: string;
  project_name: string;
  hypothesis?: string | null;
  metric_type?: ("binary" | "continuous" | "ratio" | "count") | null;
  duration_days?: number | null;
  payload_schema_version: number;
  archived_at?: string | null;
  is_archived?: boolean;
  revision_count?: number;
  last_revision_at?: string | null;
  last_analysis_at?: string | null;
  last_analysis_run_id?: string | null;
  last_exported_at?: string | null;
  has_analysis_snapshot?: boolean;
  created_at: string;
  updated_at: string;
};

export type ProjectListResponse = {
  projects: ProjectListItem[];
  total?: number;
  offset?: number;
  limit?: number;
  has_more?: boolean;
};

export type ProjectRecord = {
  id: string;
  project_name: string;
  payload_schema_version: number;
  archived_at?: string | null;
  is_archived?: boolean;
  revision_count?: number;
  last_revision_at?: string | null;
  last_analysis_at?: string | null;
  last_analysis_run_id?: string | null;
  last_exported_at?: string | null;
  has_analysis_snapshot?: boolean;
  created_at: string;
  updated_at: string;
  payload: ExperimentInput;
};

export type ProjectRevisionHistoryResponse = {
  project_id: string;
  total: number;
  limit: number;
  offset: number;
  revisions: ProjectRevisionRecord[];
};

export type ProjectRevisionRecord = {
  id: string;
  project_id: string;
  source: "create" | "update" | "workspace_import";
  created_at: string;
  payload: ExperimentInput;
};

export type ProjectUniqueInsights = {
  warnings: string[];
  risks: string[];
  assumptions: string[];
};

export type RatioArm = {
  numerators: number[];
  denominators: number[];
};

export type RatioResultsRequest = {
  control_arm: RatioArm;
  treatment_arm: RatioArm;
  alpha?: number;
};

export type ReadinessCheck = {
  name: string;
  ok: boolean;
  detail: string;
};

export type ReadinessResponse = {
  status: string;
  generated_at: string;
  checks: ReadinessCheck[];
  auth_mode: string;
};

export type RecommendationsSection = {
  before_launch: string[];
  during_test: string[];
  after_test: string[];
};

export type ResultsLineageDisclosure = {
  status?: string;
  origin?: string;
  is_verifiable_evidence?: boolean;
  available_references?: ("protocol" | "metric" | "query" | "source" | "runner")[];
  missing_references?: ("protocol" | "metric" | "query" | "source" | "runner")[];
};

export type ResultsRequest = {
  metric_type: "binary" | "continuous" | "equivalence" | "mann_whitney" | "bootstrap" | "quantile" | "trimmed_t" | "fisher_exact" | "boschloo_exact" | "barnard_exact" | "count";
  binary?: ObservedResultsBinary | null;
  continuous?: ObservedResultsContinuous | null;
  ranked?: ObservedResultsRanked | null;
  count?: ObservedResultsCount | null;
};

export type ResultsResponse = {
  metric_type: string;
  observed_effect: number;
  observed_effect_relative: number | null;
  control_rate?: number | null;
  treatment_rate?: number | null;
  ci_level: number;
  verdict: string;
  interpretation: string;
  lineage?: ResultsLineageDisclosure;
  effect_size?: number | null;
  effect_size_label?: string | null;
  effect_size_ci_lower?: number | null;
  effect_size_ci_upper?: number | null;
  ci_lower: number;
  ci_upper: number;
  p_value: number;
  test_statistic: number;
  is_significant: boolean;
  power_achieved: number;
};

export type RetentionPurgeRequest = {
  exposures_days?: number | null;
  conversions_days?: number | null;
  audit_days?: number | null;
  webhook_deliveries_days?: number | null;
  dry_run?: boolean;
};

export type ReviewGuardrail = {
  name: string;
  status: string;
  rate: string;
  limit: string;
};

export type RisksSection = {
  statistical: string[];
  product: string[];
  technical: string[];
  operational: string[];
};

export type SavedObservedResults = {
  request: ResultsRequest;
  analysis: ResultsResponse | DescriptiveTrimmedResult;
  saved_at?: string | null;
};

export type SensitivityCell = {
  mde: number;
  power: number;
  sample_size_per_variant: number;
  duration_days: number;
};

export type SensitivityRequest = {
  metric_type: "binary" | "continuous" | "ratio" | "count";
  baseline_rate?: number | null;
  baseline_mean?: number | null;
  std_dev?: number | null;
  exposure_per_user?: number | null;
  planned_test?: string | null;
  equivalence_margin_pct?: number | null;
  randomization_unit?: string | null;
  avg_cluster_size?: number | null;
  icc?: number | null;
  holdout_fraction?: number | null;
  mutually_exclusive_experiments?: number | null;
  variants?: number;
  alpha?: number;
  daily_traffic?: number;
  audience_share?: number;
  traffic_split?: number[] | null;
  mde_values?: number[];
  power_values?: number[];
};

export type SensitivityResponse = {
  cells: SensitivityCell[];
  current_mde?: number | null;
  current_power?: number | null;
};

export type SrmCheckRequest = {
  observed_counts: number[];
  expected_fractions: number[];
};

export type SrmCheckResponse = {
  chi_square: number;
  p_value: number;
  is_srm: boolean;
  verdict: string;
  observed_counts: number[];
  expected_counts: number[];
};

export type StandaloneExportRequest = {
  project_name: string;
  hypothesis?: string | null;
  calculation: { [key: string]: unknown; };
  report_calculations?: CalculationsSection | null;
  design: { [key: string]: unknown; };
  ai_advice?: { [key: string]: unknown; } | null;
  sensitivity?: { [key: string]: unknown; } | null;
  results?: { [key: string]: unknown; } | null;
};

export type StratumEvent = {
  user_id: string;
  stratum: string;
};

export type StratumIngestRequest = {
  strata: StratumEvent[];
};

export type SurvivalArm = {
  durations: number[];
  events_observed: boolean[];
};

export type SurvivalArmSummary = {
  n: number;
  observed: number;
  expected: number;
};

export type SurvivalCurvePoint = {
  time: number;
  survival: number;
  at_risk: number;
  n_events: number;
  std_error: number;
  ci_lower: number;
  ci_upper: number;
};

export type SurvivalResultsRequest = {
  control_arm: SurvivalArm;
  treatment_arm: SurvivalArm;
  additional_arms?: SurvivalArm[];
  test_type?: "log_rank" | "fleming_harrington" | "cox";
  fh_rho?: number;
  fh_gamma?: number;
  alpha?: number;
};

export type SurvivalResultsResponse = {
  chi_square: number;
  chi_square_unrounded?: number | null;
  degrees_of_freedom: number;
  p_value: number;
  is_significant: boolean;
  test_type?: string;
  fh_rho?: number | null;
  fh_gamma?: number | null;
  hazard_ratio?: number | null;
  hazard_ratio_ci_lower?: number | null;
  hazard_ratio_ci_upper?: number | null;
  log_hazard_ratio?: number | null;
  log_hazard_ratio_se?: number | null;
  observed_control: number;
  expected_control: number;
  observed_treatment: number;
  expected_treatment: number;
  n_control: number;
  n_treatment: number;
  arm_summaries?: SurvivalArmSummary[];
  control_curve: SurvivalCurvePoint[];
  treatment_curve: SurvivalCurvePoint[];
  additional_arm_curves?: SurvivalCurvePoint[][];
  verdict: string;
  interpretation: string;
};

export type TargetingRule = {
  attribute: string;
  operator: "equals" | "not_equals" | "in" | "gt" | "lt" | "gte" | "lte";
  value: string | number | boolean | ((string | number | boolean)[]);
};

export type TemplateCreateRequest = {
  name: string;
  category?: string;
  description: string;
  tags?: string[];
  payload: ExperimentInput;
};

export type TemplateDeleteResponse = {
  id: string;
  deleted: boolean;
};

export type TemplateListResponse = {
  templates: TemplateRecord[];
  total?: number;
};

export type TemplateRecord = {
  id: string;
  name: string;
  category: string;
  description: string;
  built_in: boolean;
  payload: ExperimentInput;
  tags?: string[];
  usage_count?: number;
};

export type ValidationError = {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
  ctx?: {};
};

export type VariantDefinition = {
  name: string;
  description: string;
};

export type VerifiedReview = {
  analysis_bundle_id: string;
  decision_bundle_id: string;
  human_verdict: string;
  rationale: string;
  declared_reviewer: string;
  signature_present: boolean;
  estimate_count: number;
  effect: string;
  guardrails: ReviewGuardrail[];
};

export type WarningResponse = {
  code: string;
  severity: string;
  message: string;
  source: string;
};

export type WebhookDeleteResponse = {
  id: string;
  deleted: boolean;
};

export type WebhookDeliveryListResponse = {
  deliveries: WebhookDeliveryRecord[];
  total?: number;
};

export type WebhookDeliveryRecord = {
  id: string;
  subscription_id: string;
  event_id: number;
  status: "pending" | "delivered" | "failed" | "retrying";
  attempt_count: number;
  last_attempt_at?: string | null;
  delivered_at?: string | null;
  response_code?: number | null;
  response_body?: string | null;
  error_message?: string | null;
  next_attempt_at?: string | null;
  lease_expires_at?: string | null;
};

export type WebhookListResponse = {
  subscriptions: WebhookSubscriptionRecord[];
  total?: number;
};

export type WebhookSubscriptionCreateRequest = {
  name: string;
  target_url: string;
  secret: string;
  format: "generic" | "slack";
  event_filter?: string[];
  scope: "global" | "api_key";
  api_key_id?: string | null;
};

export type WebhookSubscriptionRecord = {
  id: string;
  name: string;
  target_url: string;
  secret?: string | null;
  format: "generic" | "slack";
  event_filter?: string[];
  scope: "global" | "api_key";
  api_key_id?: string | null;
  created_at: string;
  updated_at: string;
  last_delivered_at?: string | null;
  last_error_at?: string | null;
  enabled?: boolean;
};

export type WebhookSubscriptionUpdateRequest = {
  enabled?: boolean | null;
  event_filter?: string[] | null;
  target_url?: string | null;
};

export type WebhookTestResponse = {
  delivery_id: string;
  status: "delivered" | "failed" | "retrying" | "pending";
  response_code?: number | null;
  last_attempt_at?: string | null;
};

export type WorkspaceAnalysisRunRecord = {
  id: string;
  project_id: string;
  created_at: string;
  analysis: AnalysisResponse;
};

export type WorkspaceBundle = {
  schema_version?: number;
  generated_at: string;
  projects: WorkspaceProjectRecord[];
  analysis_runs: WorkspaceAnalysisRunRecord[];
  export_events: WorkspaceExportEventRecord[];
  project_revisions?: WorkspaceProjectRevisionRecord[];
  integrity?: WorkspaceIntegrity | null;
};

export type WorkspaceExportEventRecord = {
  id: string;
  project_id: string;
  analysis_run_id?: string | null;
  format: "markdown" | "html" | "pdf";
  created_at: string;
};

export type WorkspaceImportResponse = {
  status: string;
  imported_projects: number;
  imported_analysis_runs: number;
  imported_export_events: number;
  imported_project_revisions?: number;
};

export type WorkspaceIntegrity = {
  counts: WorkspaceIntegrityCounts;
  checksum_sha256: string;
  signature_hmac_sha256?: string | null;
};

export type WorkspaceIntegrityCounts = {
  projects: number;
  analysis_runs: number;
  export_events: number;
  project_revisions: number;
};

export type WorkspaceProjectRecord = {
  id: string;
  project_name: string;
  payload_schema_version: number;
  archived_at?: string | null;
  last_analysis_at?: string | null;
  last_analysis_run_id?: string | null;
  last_exported_at?: string | null;
  created_at: string;
  updated_at: string;
  payload: ExperimentInput;
};

export type WorkspaceProjectRevisionRecord = {
  id: string;
  project_id: string;
  source: "create" | "update" | "workspace_import";
  created_at: string;
  payload: ExperimentInput;
};

export type WorkspaceValidationResponse = {
  status: string;
  schema_version: number;
  counts: WorkspaceIntegrityCounts;
  checksum_sha256: string;
  signature_verified?: boolean;
};
