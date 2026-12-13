# EgoFit API v1

The API is available under `/api/v1/`. It is a client API for athlete/mobile
workflows. The existing HTML views and admin portal remain separate.

## Authentication

Password login and OTP login return a short-lived access token and a rotating
refresh token:

```http
Authorization: Bearer <access_token>
```

Access tokens expire after `API_ACCESS_TOKEN_TTL_MINUTES` (15 minutes by
default). Refresh tokens expire after `API_REFRESH_TOKEN_TTL_DAYS` (30 days by
default). Refresh token rotation revokes the previous token family, and logout
revokes the active family. Only SHA-256 hashes of tokens are stored.

Never put bearer tokens in URLs, logs, browser local storage, or error reports.
Use an OS-secure mobile keychain or an equivalent server-side secret store.

## Main endpoints

- `GET /health/`
- `POST /auth/register/`, `POST /auth/login/`
- `POST /auth/otp/request/`, `POST /auth/otp/verify/`
- `POST /auth/password-reset/request/`, `POST /auth/password-reset/confirm/`
- `POST /auth/refresh/`, `POST /auth/logout/`
- `GET/PATCH /me/`, `GET /me/capabilities/`, `PATCH /me/metrics/{weight|height|birth_date|blood_group}/`
- `GET /me/psych-tests/` — screening catalog, mood-triggered suggestions and the signed-in athlete's latest result summaries. `POST /me/psych-tests/{phq9|gad7|pss10|asrs}/` accepts `{"answers": [..]}`, scores and stores the submission, and creates the existing coach health alert when the result meets follow-up criteria. These screening results are not diagnoses.
- `GET /ai/workout-insights/` — 30-day adherence, 14-day workload comparison, RPE/RIR fatigue signals, strength trends and rule observations. This does not change a program.
- `GET/POST /me/measurements/{circumference|caliper}/` — measurement values, ISO `measured_at` or Jalali `date`, method, protocol version and trial number; circumference records also accept and return optional `weight_measurement_method` (`scale`, `bioimpedance`, `self_reported` or `other`). New records default the protocol to `tape-v1` or `skinfold-v1` and trial number to `1` when omitted; the server assigns the athlete source.
- `GET/PATCH /me/training-preferences/` — goal, weekly sessions, training experience in months, optional session duration in minutes, preferred days and equipment IDs. GET returns both `experience_months` and the compatible `experience_years`; PATCH accepts `experience_months` or the legacy `experience_years`. `primary_goal` uses the shared key from `/library/goals/`; GET also returns `goal_catalog` items with `id`, `key` and Persian `name`. PATCH accepts legacy goal aliases and stores the shared key.
- `GET/PATCH /me/nutrition-preferences/` — dietary pattern, nutrition and energy goals, meals and snacks per day, training time, budget, structured exclusions, cuisine preferences, `preferred_foods` and `disliked_food_items` library ID arrays, and an optional athlete fasting preference. Stored patterns are `none`, `omnivore`, `vegetarian`, `vegan`, `pescatarian`, `ketogenic`, `mediterranean`, `high_protein`, `paleo` and `other`; the web UI merges `vegetarian`/`vegan` into one `plant_based` option, so API clients keep sending the stored values. `plant_based_variant` is accepted when an API client uses the web alias. `fasting_protocol` accepts `14:10`, `16:8`, or `18:6`; the ketogenic protocol accepts `skd`, `tkd` or `ckd`. `preferred_eating_window_start` and `preferred_eating_window_end` are optional local `HH:MM` times and, when supplied, must match the selected eating-window duration. This records a preference only; it does not approve or schedule a plan. Structured exclusions and cuisine preferences accept arrays of supported keys; free-text exclusions are retained for human review and are not parsed into automatic food exclusions.
- Admin/coach nutrition library endpoints include foods, supplements and athlete nutrition plans. Food create/update payloads may include `plan_role`, `cost_tier`, `nutrition_basis`, `micronutrients` as a sparse object with per-100-g canonical keys: `vitamin_a_mcg`, `vitamin_d_mcg`, `vitamin_e_mg`, `vitamin_k_mcg`, `vitamin_c_mg`, `vitamin_b1_mg`, `vitamin_b2_mg`, `vitamin_b3_mg`, `choline_b4_mg`, `vitamin_b5_mg`, `vitamin_b6_mg`, `folate_b9_mcg`, `vitamin_b12_mcg`, `calcium_mg`, `iron_mg`, `magnesium_mg`, `phosphorus_mg`, `potassium_mg`, `sodium_mg`, `zinc_mg`, `copper_mg`, `manganese_mg` and `selenium_mcg`, plus `evidence_sources`; omitted nutrients remain unknown. Foods also accept optional `sugar_alcohols_g` (per the recorded food basis); `net_carbs_g` is returned only when fiber and sugar alcohol data are known, otherwise it is `null`. Food-list `plan_status=pending|approved|rejected` filters automatic-plan review status. Create/update cannot set that status: foods must be approved through staff review after activation, nutrition review and source attribution. Imported food records remain inactive, unreviewed and pending until staff review.
- Supplement library payloads include `ketogenic_compatibility` (`unknown`, `compatible`, `incompatible`), `serving_description`, and optional `net_carbs_g_per_serving`; an unknown value stays `null` and compatibility is never inferred from a supplement name.
- Nutrition plan writes accept `ketogenic_protocol` (`""`, `skd`, `tkd`, `ckd`), `fasting_protocol` (`""`, `14:10`, `16:8`, `18:6`), optional local `eating_window_start`, `eating_window_end`, `workout_time`, and item-level `meal_time`, `fiber_g`, and `sugar_alcohols_g`. Publishing a fasting plan requires a matching eating-window duration and a time for every meal inside that window, in chronological order; overnight windows are supported. Plan responses include the selected protocols, window/workout/meal times, and totals for fiber and net carbohydrates; net-carbohydrate totals are `null` if any row lacks either input. Coach/admin plan bundle responses also include `athlete_fasting_preference` as an unapproved preference for review. The athlete's preference does not approve or schedule fasting, set macro goals, or automatically prescribe supplement doses; the coach confirms the schedule and records plan details. This version does not schedule 20:4, OMAD, 5:2, or alternate-day fasting. No additional medical screening fields are collected.
- `GET /me/training-insights/` — 30-day adherence, estimated muscle recovery and recent e1RM history used by automatic programming.
- `GET/PUT/DELETE /me/exercise-preferences/` — list or update an exercise as `favorite`, `avoid` or `pain`; DELETE accepts `exercise_id` and removes only the signed-in athlete's preference.
- `GET/POST /me/workout-sessions/` — independent session history and set results linked to the athlete's own published program day. POST requires `program_id`, `program_day_id` and a `sets` array; each set references its program exercise and slot. `actual_load_kg` is interpreted using the movement's pressure type: body-weight movements use the athlete's profile weight, added loads are combined with body weight where required, and assisted loads are subtracted and clamped at zero. `duration_seconds` stores time-based performance; the server snapshots the body weight it used in the response's `body_weight_kg` field. RPE and RIR accept zero. Mark planned warm-up rows with `is_warmup: true`; they are stored but excluded from e1RM, progression and working-set PR calculations. Results create progression recommendations; assisted movements are flagged for replacement review, and only a coach-approved load, rep target or deload can affect a later generated program. Programs with periodization metadata expose the active cycle and deload-adjusted working sets. Send an optional `Idempotency-Key` header (1–64 characters) so a retry returns the existing session; reusing that key with a different body returns `400`.
- `GET /coach/athletes/{athlete_id}/training-recommendations/` and `PATCH /coach/athletes/{athlete_id}/training-recommendations/{recommendation_id}/` — read evidence-backed, rule-based training adjustments and record a coach decision. Decisions are stored for review and do not silently edit a program.
- `POST /me/password/change/`, `POST /me/phone/request/`, `POST /me/phone/confirm/`
- `GET /me/dashboard/`, `/me/courses/`, `/me/orders/`, `/me/notifications/`
- `GET /me/documents/`, `GET /me/analysis/` (analysis accepts `start`/`end` Jalali dates, e.g. `?start=1404/10/12&end=1405/8/15`)
- `GET/POST /me/coach-application/` — an athlete reads the latest application status or submits a request to become a coach (multipart: `full_name`, `phone`, `biography`, optional `resume`, optional `photo`)
- `GET /courses/`, `GET /courses/{id}/`, `POST /courses/{id}/enroll/`
- `POST /courses/{id}/comments/` and `/replies/`
- `GET /articles/`, `GET /articles/{slug}/`, `GET /search/`
- `GET/POST /me/coach-requests/`
- `GET /me/programs/` returns the active training-cycle phase, scheduled weekdays and saved session-duration estimates; its set prescriptions reflect deload weeks. `POST /me/programs/{id}/performance/` applies the same pressure-type rules to `records[].value`: body-weight records use profile weight, combined loads include body weight, assisted loads are subtracted and clamped at zero, and `mode: "time"` values are seconds. A zero effective assisted load is valid.
- `GET /cart/`, `POST /cart/items/{id}/`, `DELETE /cart/items/{id}/delete/`, `DELETE /cart/empty/`
- `POST /orders/`, `POST /orders/{id}/discount/`, `POST /orders/{id}/payment/`
- `GET /me/documents/{id}/download/`, `POST /me/documents/{id}/payment/`, `GET /episodes/{id}/video/`
- `GET /payments/documents/verify/`

## Automatic nutrition planning

The planner is available to administrators at
`/accounts/admin/nutrition-planner/` and coaches at
`/accounts/coach/nutrition-planner/`. The web planner searches athletes within
the caller's permitted scope, creates an editable draft, supports regeneration
of one day, and publishes the reviewed plan to the athlete's nutrition guidance.
Legacy per-user nutrition-plan pages redirect to the planner.

- `GET /admin/users/{user_id}/nutrition-plan/targets/` and
  `GET /coach/athletes/{athlete_id}/nutrition-plan/targets/` calculate targets;
  the response reports TDEE, BMR, requested calories, the effective daily
  ceiling (the lower of the selected target and TDEE), energy goal and its
  source, macro targets, somatotype display data, warnings and missing profile
  fields. Protein targets use goal, activity and energy deficit, remain between
  1 and 3.3 g/kg body weight, and do not receive an extra multiplier solely for
  fasting or ketogenic protocols; the `high_protein` pattern targets
  2.0 g/kg (2.2 g/kg on an energy deficit) up to the same 3.3 g/kg cap. The response also includes the protein range
  and whether a staff health-record review is required.
- `POST /admin/users/{user_id}/nutrition-plan/generate/` and
  `POST /coach/athletes/{athlete_id}/nutrition-plan/generate/` create or replace
  the automatic draft and return the standard plan bundle. Settings accept
  `goal`, `energy_goal`, `dietary_pattern`, `plant_based_variant`, `fasting_base_pattern`,
  `fasting_protocol`, `ketogenic_protocol`, `meals_per_day`, `snacks_per_day`,
  `training_time`, `workout_time`, `budget_level`, `calorie_adjustment`,
  `days_count` (`7`, `14` or `21`), `eating_window_start`, and arrays of
  `preferred_food_ids` and `disliked_food_ids`.
  Generated plans persist an additive `allocation_policy` in `generation_settings`
  and `targets`; it records the effective calorie ceiling and per-event energy
  allocations. Snack allocations target 22.5% of a main-meal allocation, and
  generation fails if the reviewed food library cannot satisfy daily calorie,
  protein, or the 15–30% actual calorie range for every snack separately.
  Automatic plans
  created under an older policy must be regenerated before publishing. Publish
  rechecks the constraints against edited item rows; manual plans are unchanged.
- Plan `PATCH` accepts the existing editable item bundle with `day_number` and
  `grams`; each item remains a saved nutrition snapshot. Items may include the
  optional `macros_source` value `auto` or `manual`. `auto` asks the server to
  recalculate the library-linked food values from `grams` and the food's
  `nutrition_basis`; omitted values retain the legacy manual snapshot behavior.
  Plan totals are always recalculated on the server. Publish endpoints
  accept `{"acknowledge_safety": true}` when a below-floor calorie target has
  been flagged and `{"acknowledge_medical_review": true,
  "medical_review_fingerprint": "…"}` when active structured health records
  require staff review. Use the fingerprint from the staff plan response so a
  change to the health record between review and publication forces a refresh.
  Medical review is tracked separately from the calorie acknowledgement.
  Without the required explicit acknowledgement, publication returns a
  validation error. Staff plan responses include only the review status and
  opaque audit fingerprint, not health-record text. Published plans
  expose source, duration, target snapshot, warnings, safety acknowledgement
  and each item's day number.
- Food API responses include the suggested `plan_role`, approximate
  `cost_tier`, `nutrition_basis` and `auto_plan_status`. Imported classifier
  suggestions stay pending; a human must review and approve the food in the
  staff library before automatic generation can use it. Nutrition values are
  normalized to per-100-g calculations using `nutrition_basis` and
  `serving_grams` where needed.

Automatic targets use Mifflin–St Jeor BMR with the site's activity factor,
then apply the selected adjustment to TDEE. The planner flags low-calorie and
rapid-loss estimates, protein or carbohydrate deviations, low fiber, limited
catalog variety, and unparsed free-text exclusions. The somatotype is
informational and does not alter energy or food amounts. Supplement suggestions
are separate from food macros and are only shown when reviewed recommendation
rules exist.

## Coach and administrator endpoints

Every endpoint in this section requires a bearer token. Administrator routes
require `User.is_admin` and their configured domain permission; coach routes
require the separate `User.is_coach` role and, for roster, health, training,
and request actions, the matching coach capability. The two roles are
independent and can be held together. `GET /me/capabilities/` returns the
signed-in user's effective roles and permissions. A coach can access an athlete
only while `athlete.coach_id` points to that coach. Role selection in a client
never grants server access.

- `GET /coach/athletes/` (supports `q`, `page`, `page_size`)
- `GET /coach/athletes/{athlete_id}/analysis/` (accepts `start`/`end` Jalali dates)
- `GET/POST /coach/athletes/{athlete_id}/documents/`
- `GET /coach/athletes/{athlete_id}/documents/{document_id}/download/`
- `GET/POST /coach/athletes/{athlete_id}/programs/`
- `POST /coach/athletes/{athlete_id}/measurements/{circumference|caliper|health}/` — record data on the coach's own athlete. Circumference/caliper accept numeric fields, an optional Jalali `date`, `measurement_method`, `protocol_version`, and `trial_number`; circumference also accepts optional `weight_measurement_method` when supplied by newer clients. The chosen date/time is stored in `measured_at`, with the coach as source and actor. Health entries from coaches are limited to active training-relevant injury/abnormality information; medication, allergy and free-text clinical details are restricted to the athlete/admin record.
- `GET/POST /coach/articles/` — a coach's own posts; `POST` (multipart with `title`, `reading_time`, `article_excerpt`, `article_description`, `image`) creates a draft that stays `pending` until an administrator approves it
- `GET /coach/athlete-requests/` (supports `status=pending|handled`) — program requests submitted by the coach's own athletes
- `PATCH /coach/athlete-requests/{request_id}/handled/` — mark one of the coach's own athlete requests as handled
- `GET/POST /coach/exercise-suggestions/` — a coach requests a new exercise/corrective movement (`kind`, `name_fa`, `name_en`, `goal`, optional `image`) for administrator review
- `PATCH /coach/profile/` — a coach updates `biography`, `profile_picture` and `phone`
- `GET /admin/users/` (supports `q`, `role`, `page`, `page_size`)
- `GET /admin/users/{user_id}/analysis/` (accepts `start`/`end` Jalali dates)
- `PATCH /admin/users/{user_id}/coach-role/` with `{"is_coach": true|false}`
- `PATCH /admin/users/{user_id}/role/` with `{"role": "admin"|"coach"|"athlete"}` — audited one-step role change; the administrator cannot demote themselves
- `PATCH /admin/users/{user_id}/coach/` with `{"coach_id": <id|null>}`
- `POST /admin/users/{user_id}/password/` with `{"new_password": "..."}`
- `GET/POST /admin/users/{user_id}/documents/`
- `GET /admin/users/{user_id}/documents/{document_id}/download/`
- `GET/POST /admin/users/{user_id}/programs/`
- `GET /admin/transactions/` (includes course orders, document payments and workout-program payments)
- `GET /admin/articles/` (supports `status=pending|approved|rejected`, `page`, `page_size`)
- `PATCH /admin/articles/{article_id}/moderate/` with `{"publication_status": "approved"|"rejected"|"pending"}`
- `GET /admin/coach-applications/` and `PATCH /admin/coach-applications/{application_id}/review/` with `{"action": "approve"|"reject", "reason": "..."}` — rejection reasons are mandatory and are delivered as an in-app notification
- `GET /admin/exercise-suggestions/` and `PATCH /admin/exercise-suggestions/{suggestion_id}/review/` with `{"action": "approve"|"reject", "reason": "..."}`
- `GET /admin/analytics/overview/` — site-wide athlete/coach totals, measurement counts, pending review counts, per-coach athlete counts and financial analytics for successful course, workout-program and document payments. Optional `from_date` and `to_date` query parameters accept Jalali dates in `YYYY/MM/DD`; the default range is the latest 30 local calendar days. The `financial` object includes the selected period, summary totals, category breakdown, coach revenue shares, and a daily (or monthly for ranges over 90 days) time series.
- `GET /admin/program-templates/` — list templates available to this administrator or enabled coach; supports `q`, `page` and `page_size`
- `POST /admin/automatic-programming/` with `action: "preview"|"save"` and automatic-program inputs, including optional `athlete_goal` and accessible `template` IDs. Administrators need the training-program permission and may target any athlete; a coach needs the automatic-programming capability and may target only their own active roster. Coach saves are always published and free.
- `GET/POST /admin/courses/`, `PATCH /admin/courses/{course_id}/`
- `POST /admin/courses/{course_id}/seasons/`, `POST /admin/seasons/{season_id}/episodes/`
- `GET /me/media/{media_id}/{image|video}/`

Document uploads use `multipart/form-data`. Send `upload_kind=document` with a
PDF `file`, `title`, optional boolean `requires_payment`, and optional `price`; or send
`upload_kind=media` with an approved image and/or video. The upload forms use
the site's extension/MIME/size validators. Course image and episode video
uploads also use the site's image/video validators.

Workout creation accepts `title`, optional program metadata, `days` and
`correctives` JSON arrays matching `GymProgramService`'s editor payload. The
service enforces exercise ownership-by-catalog, prescribed values, payload
limits and database constraints. Coaches cannot make paid or unpublished
programs.

## Cart, orders and notification state

API carts are stored server-side and keyed by the authenticated user instead of
the Django session, so bearer clients keep their cart across app restarts and
devices while never sending cookies:

- `GET /cart/` returns `{"items": [{"product": ..., "quantity": n, "price": "..."}], "total_price": "..."}`.
- `POST /cart/items/{course_id}/` adds a course and returns the updated cart.
- `DELETE /cart/items/{course_id}/delete/` removes a course and returns the cart.
- `DELETE /cart/empty/` clears the cart.
- `POST /orders/` prices every line from the current catalog (client-supplied
  prices are ignored), creates the order and empties the cart.

The notifications feed returns `{"id", "key", "title", "message", "created_at",
"read", "global"}`. Synthetic feed entries carry a `null` `id`; only entries with
a numeric `id` can be marked read with `POST /me/notifications/{id}/read/`.

`POST /admin/automatic-programming/` accepts `action` (`preview`|`save`),
`user`, `program_type`, `difficulty` (id), `goal` (a canonical key from the
shared goal catalog), `sessions_per_week`, `movements_per_session`, optional
`athlete_goal` (the same shared key returned by
`GET /me/training-preferences/`), accessible `template` ID,
equipment/abnormality and muscle-target fields (`target_muscles`,
`muscle_counts_json`, and `session_muscle_targets_json` with `muscle` IDs), and
`seed` for reproducible generation. `program_type` also accepts
`push_leg_pull_leg` (four sessions) and `agonist_antagonist`. The optional
Priority System fields are `priority_enabled`, root `priority_body_part` ID,
`priority_sessions` (1–3), and `priority_movements` (1–5, no more than the
session movement count); evenly spaced sessions are selected, with the 2-of-4
and 3-of-6 schedules fixed to days 1/3 and 2/4/6. Per-exercise `training_method`
is stored with the saved program item. A method-specific set/repetition/rest
library is used when complete; otherwise the preview marks its normal-library
fallback. Advanced methods without dedicated rules remain selectable and are
saved as metadata for coach review. This replaces the former
secondary-movement target contract. It returns the generated program payload
with algorithm version, adherence and recovery metadata, weekly volume targets
by main body-part category, warm-up prescriptions, previous
performance, selection rationale and compatibility scores. A saved preview
links approved coach decisions to that new program revision.
Saved programs carry a revision; each logged session snapshots that revision and
the targets that were active when it was performed.

The `is_admin` and `is_coach` fields remain independent, so one account may
hold both roles. Administrator access is split into editable permission groups
for users, coaches, health, training, the exercise library, content, analytics,
and access management. Coach capabilities are configured through coach groups;
their athlete queries remain limited to their assigned roster. Existing admins
are migrated as full administrators to preserve their access, and existing
coaches receive the base coach group. `/Mpannel/` is restricted to full admins;
the account's admin portal and coach portal keep their existing URLs.

Automatic programming requires the training-program permission for admins or
the automatic-programming capability for coaches. The existing per-coach
`can_use_automatic_programming` toggle remains supported during the transition.
Coach-created automatic programs are always free and published. Recommendation
decisions, templates, adherence, recovery and the athlete's exercise
preferences are applied through the same generation service used by the web
portal.
Course publication uses a new `is_published` flag rather than the existing
`is_compeleted` (course completion) flag. Unpublished courses disappear from
public discovery; paid users retain course access, while new free enrollments
are blocked. Private client media is served through authenticated, ownership-
checked API routes with private cache headers.
## Security rules

- API requests never authenticate from Django's browser session cookie.
- Write endpoints require a valid bearer token and enforce object ownership.
- Input fields are explicitly allowlisted; model fields such as `user`, `is_admin`,
  payment status, ownership, and moderation state cannot be mass-assigned.
- OTP, login, registration, and comment writes are rate-limited.
- Password reset responses do not reveal whether a phone number is registered.
- CORS is disabled by default. If a browser client needs it, set
  `API_CORS_ALLOWED_ORIGINS` to exact HTTPS origins separated by commas; wildcard
  origins are not supported.
- The native Android app in `MobileApp/` uses bearer authentication and reads
  its base URL from `LIARA_PUBLIC_BASE_URL` (default `https://egofit.ir`) during
  the Gradle build. It never receives database credentials; only the Django
  server connects to MySQL.
- Privileged writes are action-specific, require explicit admin/coach roles,
  check target ownership, and emit structured audit log events without logging
  request bodies, file names, phone numbers, or passwords.

## Public exercise library

The read-only library API is available for public catalog and mobile-client
use:

- `GET /library/` returns resource names, paths, and counts.
- `GET /library/filters/` returns all lookup values for client-side filters.
- `GET /library/exercises/` lists exercises with `q`, relationship-id filters,
  `page`, and `page_size` (maximum 100).
- `GET /library/exercises/{id}/` returns the complete exercise and media
  contract.
- Exercise records include `sport_type`, `importance_factor` (1–5),
  `suitable_abnormalities`, and `excluded_abnormalities`. Difficulty lookups are
  ordered as مبتدی, مقدماتی, متوسط, پیشرفته, بسیار پیشرفته. Legacy exercises
  whose difficulty or sport has not yet been reviewed return `null` for that
  field; the automatic generator skips exercises with no difficulty.
- `GET /library/corrective-exercises/` and
  `/library/corrective-exercises/{id}/` expose corrective exercises.
- `GET /library/cardio-exercises/` and `/library/cardio-exercises/{id}/` expose
  continuous and interval movements, including the equipment needed to perform
  them.
- `GET /library/muscles/` and `/library/muscles/{id}/` expose muscle anatomy.
- Lookup tables are available through `/library/{lookup}/` and
  `/library/{lookup}/{id}/`, including `body-parts`, `movement-types`,
  `joint-types`, `power-types`, `difficulty-levels`, `equipment-types`,
  `execution-equipment-types`,
  `abnormality-types`, `pressure-types`, `sport-types`, `goals`, `set-types`,
  `repetition-types`, and `rest-types`.
  Body-part lookup items include `parent_id` and a nullable `parent` object;
  exercise records include `body_part_needs_review` for legacy categories that
  still need a coach to choose the correct leaf category.
  The admin taxonomy groups chest (lower/mid/upper), shoulders (front/side/rear
  deltoid), legs (quadriceps/hamstrings/inner/outer thigh), glutes, calves,
  arms, upper back, lower back and abdomen under main categories. Each exercise
  uses a leaf category; uncertain legacy assignments are flagged and omitted
  from automatic exercise selection until reviewed.

Goal records expose a canonical `key`; set, repetition and rest records expose
the same value as both `goal` and `goal_key`.

All library endpoints are GET-only. They never expose admin writes or allow
mass assignment of library records.

Measurement history is returned in descending `measured_at` order. `recorded_at`
remains the database insertion timestamp; date-range filters use the actual
measurement timestamp. Athlete-facing screens render Jalali dates from that
stored timestamp.
