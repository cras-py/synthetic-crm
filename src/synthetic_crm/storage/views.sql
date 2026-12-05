-- =============================================================================
-- Synthetic CRM RevOps Analytical Views & Macros (DuckDB)
-- =============================================================================

-- 1. Temporal Monthly Subscription Ledger (Account x Month ARR rollforward)
CREATE OR REPLACE VIEW vw_subscription_ledger_monthly AS
WITH calendar_months AS (
    SELECT
        CAST(d AS DATE) AS month_start,
        LEAST(
            LAST_DAY(CAST(d AS DATE)),
            (SELECT MAX(event_date) FROM opportunity_line_item_history)
        ) AS as_of_date
    FROM generate_series(DATE '2024-01-01', DATE '2026-12-01', INTERVAL 1 MONTH) AS t(d)
),
account_month_arr AS (
    SELECT
        m.month_start,
        m.as_of_date,
        s.account_id,
        ROUND(SUM(s.arr), 2) AS ending_arr
    FROM calendar_months m
    JOIN subscriptions s
      ON s.start_date <= m.as_of_date
     AND COALESCE(s.terminated_date, s.end_date) >= m.as_of_date
    GROUP BY 1, 2, 3
),
all_account_months AS (
    SELECT DISTINCT month_start, as_of_date, account_id FROM account_month_arr
    UNION
    SELECT
        CAST(month_start + INTERVAL 1 MONTH AS DATE) AS month_start,
        LEAST(
            LAST_DAY(CAST(month_start + INTERVAL 1 MONTH AS DATE)),
            (SELECT MAX(event_date) FROM opportunity_line_item_history)
        ) AS as_of_date,
        account_id
    FROM account_month_arr
    WHERE month_start < DATE '2026-12-01'
),
joined AS (
    SELECT
        am.month_start,
        am.as_of_date,
        am.account_id,
        a.segment,
        a.cuisine_type,
        a.billing_region,
        DATE_TRUNC('month', a.initial_customer_date)::DATE AS cohort_month,
        COALESCE(prev.ending_arr, 0.0) AS beginning_arr,
        COALESCE(curr.ending_arr, 0.0) AS ending_arr
    FROM all_account_months am
    JOIN accounts a ON a.account_id = am.account_id
    LEFT JOIN account_month_arr curr
      ON curr.month_start = am.month_start AND curr.account_id = am.account_id
    LEFT JOIN account_month_arr prev
      ON prev.month_start = CAST(am.month_start - INTERVAL 1 MONTH AS DATE)
     AND prev.account_id = am.account_id
)
SELECT
    month_start,
    as_of_date,
    account_id,
    segment,
    cuisine_type,
    billing_region,
    cohort_month,
    ROUND(beginning_arr, 2) AS beginning_arr,
    ROUND(CASE WHEN beginning_arr = 0 AND ending_arr > 0 THEN ending_arr ELSE 0 END, 2) AS new_arr,
    ROUND(CASE WHEN beginning_arr > 0 AND ending_arr > beginning_arr THEN ending_arr - beginning_arr ELSE 0 END, 2) AS expansion_arr,
    ROUND(CASE WHEN beginning_arr > 0 AND ending_arr > 0 AND ending_arr < beginning_arr THEN beginning_arr - ending_arr ELSE 0 END, 2) AS contraction_arr,
    ROUND(CASE WHEN beginning_arr > 0 AND ending_arr = 0 THEN beginning_arr ELSE 0 END, 2) AS churn_arr,
    ROUND(ending_arr, 2) AS ending_arr
FROM joined;


-- 2. Monthly Executive ARR Waterfall
CREATE OR REPLACE VIEW vw_arr_monthly_waterfall AS
SELECT
    month_start,
    as_of_date,
    COUNT(DISTINCT CASE WHEN ending_arr > 0 THEN account_id END) AS active_customers,
    ROUND(SUM(beginning_arr), 2) AS beginning_arr,
    ROUND(SUM(new_arr), 2) AS new_arr,
    ROUND(SUM(expansion_arr), 2) AS expansion_arr,
    ROUND(SUM(contraction_arr), 2) AS contraction_arr,
    ROUND(SUM(churn_arr), 2) AS churn_arr,
    ROUND(SUM(ending_arr), 2) AS ending_arr,
    ROUND(SUM(ending_arr) / NULLIF(COUNT(DISTINCT CASE WHEN ending_arr > 0 THEN account_id END), 0), 2) AS avg_arr_per_customer
FROM vw_subscription_ledger_monthly
GROUP BY 1, 2
ORDER BY 1;


-- 3. SaaS ARR Cohort Layer Cake
CREATE OR REPLACE VIEW vw_arr_cohort_layer_cake AS
WITH cohort_monthly AS (
    SELECT
        DATE_TRUNC('quarter', cohort_month)::DATE AS cohort_quarter,
        month_start,
        DATEDIFF('month', DATE_TRUNC('quarter', cohort_month)::DATE, month_start) AS months_since_cohort,
        COUNT(DISTINCT CASE WHEN ending_arr > 0 THEN account_id END) AS active_logos,
        ROUND(SUM(ending_arr), 2) AS active_arr
    FROM vw_subscription_ledger_monthly
    WHERE cohort_month IS NOT NULL
      AND ending_arr > 0
    GROUP BY 1, 2, 3
),
cohort_base AS (
    SELECT
        cohort_quarter,
        FIRST(active_arr ORDER BY month_start) AS initial_observed_arr,
        FIRST(active_logos ORDER BY month_start) AS initial_observed_logos
    FROM cohort_monthly
    GROUP BY 1
)
SELECT
    cm.cohort_quarter,
    cm.month_start,
    cm.months_since_cohort,
    cm.active_logos,
    cm.active_arr,
    cb.initial_observed_arr,
    ROUND(100.0 * cm.active_arr / NULLIF(cb.initial_observed_arr, 0), 2) AS net_dollar_retention_pct,
    ROUND(100.0 * cm.active_logos / NULLIF(cb.initial_observed_logos, 0), 2) AS logo_retention_pct
FROM cohort_monthly cm
JOIN cohort_base cb ON cb.cohort_quarter = cm.cohort_quarter
ORDER BY 1, 2;


-- 4. Trailing 12-Month & 24-Month GRR / NRR by Segment
CREATE OR REPLACE VIEW vw_retention_trailing AS
WITH snap AS (
    SELECT MAX(as_of_date) AS snap_date FROM vw_subscription_ledger_monthly
),
arr_now AS (
    SELECT account_id, segment, ending_arr AS arr_now
    FROM vw_subscription_ledger_monthly
    WHERE as_of_date = (SELECT snap_date FROM snap)
),
arr_12m AS (
    SELECT account_id, segment, ending_arr AS arr_12m_ago
    FROM vw_subscription_ledger_monthly
    WHERE month_start = DATE '2025-12-01' AND ending_arr > 0
),
arr_24m AS (
    SELECT account_id, segment, ending_arr AS arr_24m_ago
    FROM vw_subscription_ledger_monthly
    WHERE month_start = DATE '2024-12-01' AND ending_arr > 0
)
SELECT
    'Trailing 12M (Dec 2025 -> Dec 2026)' AS window_label,
    a12.segment,
    COUNT(*) AS cohort_accounts,
    ROUND(SUM(a12.arr_12m_ago), 2) AS starting_arr,
    ROUND(SUM(COALESCE(an.arr_now, 0)), 2) AS ending_arr,
    ROUND(SUM(LEAST(COALESCE(an.arr_now, 0), a12.arr_12m_ago)), 2) AS retained_gross_arr,
    ROUND(100.0 * SUM(LEAST(COALESCE(an.arr_now, 0), a12.arr_12m_ago)) / NULLIF(SUM(a12.arr_12m_ago), 0), 2) AS grr_pct,
    ROUND(100.0 * SUM(COALESCE(an.arr_now, 0)) / NULLIF(SUM(a12.arr_12m_ago), 0), 2) AS nrr_pct
FROM arr_12m a12
LEFT JOIN arr_now an ON an.account_id = a12.account_id
GROUP BY 1, 2
UNION ALL
SELECT
    'Trailing 24M (Dec 2024 -> Dec 2026)' AS window_label,
    a24.segment,
    COUNT(*) AS cohort_accounts,
    ROUND(SUM(a24.arr_24m_ago), 2) AS starting_arr,
    ROUND(SUM(COALESCE(an.arr_now, 0)), 2) AS ending_arr,
    ROUND(SUM(LEAST(COALESCE(an.arr_now, 0), a24.arr_24m_ago)), 2) AS retained_gross_arr,
    ROUND(100.0 * SUM(LEAST(COALESCE(an.arr_now, 0), a24.arr_24m_ago)) / NULLIF(SUM(a24.arr_24m_ago), 0), 2) AS grr_pct,
    ROUND(100.0 * SUM(COALESCE(an.arr_now, 0)) / NULLIF(SUM(a24.arr_24m_ago), 0), 2) AS nrr_pct
FROM arr_24m a24
LEFT JOIN arr_now an ON an.account_id = a24.account_id
GROUP BY 1, 2;


-- 4b. Parameterized LTM / Period ARR & Retention Bridge at Account x Product Pillar Grain
--     Columns: prior_arr, logo_churn, product_churn, downsell, grr_pct,
--              cross_sell, upsell, nrr_pct, new_logos, ending_arr
CREATE OR REPLACE MACRO ltm_arr_bridge_account_pillar(p_start, p_end) AS TABLE
WITH s_start AS (
    SELECT
        s.account_id,
        p.product_pillar,
        ROUND(SUM(s.arr), 2) AS arr_start
    FROM subscriptions s
    JOIN products p ON p.product_id = s.product_id
    WHERE s.start_date <= p_start
      AND COALESCE(s.terminated_date, s.end_date) >= p_start
    GROUP BY 1, 2
),
s_end AS (
    SELECT
        s.account_id,
        p.product_pillar,
        ROUND(SUM(s.arr), 2) AS arr_end
    FROM subscriptions s
    JOIN products p ON p.product_id = s.product_id
    WHERE s.start_date <= p_end
      AND COALESCE(s.terminated_date, s.end_date) >= p_end
    GROUP BY 1, 2
),
acc_totals AS (
    SELECT
        COALESCE(a.account_id, b.account_id) AS account_id,
        COALESCE(a.acc_start, 0.0) AS acc_arr_start,
        COALESCE(b.acc_end, 0.0) AS acc_arr_end
    FROM (SELECT account_id, SUM(arr_start) AS acc_start FROM s_start GROUP BY 1) a
    FULL OUTER JOIN (SELECT account_id, SUM(arr_end) AS acc_end FROM s_end GROUP BY 1) b
      ON a.account_id = b.account_id
),
cells AS (
    SELECT
        COALESCE(st.account_id, en.account_id) AS account_id,
        COALESCE(st.product_pillar, en.product_pillar) AS product_pillar,
        COALESCE(st.arr_start, 0.0) AS arr_start,
        COALESCE(en.arr_end, 0.0) AS arr_end,
        acct.acc_arr_start,
        acct.acc_arr_end
    FROM s_start st
    FULL OUTER JOIN s_end en
      ON st.account_id = en.account_id
     AND st.product_pillar = en.product_pillar
    JOIN acc_totals acct
      ON acct.account_id = COALESCE(st.account_id, en.account_id)
)
SELECT
    c.account_id,
    a.account_name,
    a.segment,
    a.cuisine_type,
    c.product_pillar,
    ROUND(c.arr_start, 2) AS prior_arr,
    ROUND(CASE WHEN c.acc_arr_start > 0 AND c.acc_arr_end = 0 THEN -c.arr_start ELSE 0.0 END, 2) AS logo_churn,
    ROUND(CASE WHEN c.acc_arr_start > 0 AND c.acc_arr_end > 0 AND c.arr_start > 0 AND c.arr_end = 0 THEN -c.arr_start ELSE 0.0 END, 2) AS product_churn,
    ROUND(CASE WHEN c.acc_arr_start > 0 AND c.acc_arr_end > 0 AND c.arr_start > 0 AND c.arr_end > 0 AND c.arr_end < c.arr_start THEN c.arr_end - c.arr_start ELSE 0.0 END, 2) AS downsell,
    CASE
        WHEN c.arr_start > 0 THEN ROUND(100.0 * LEAST(c.arr_end, c.arr_start) / c.arr_start, 2)
        ELSE NULL
    END AS grr_pct,
    ROUND(CASE WHEN c.acc_arr_start > 0 AND c.arr_start = 0 AND c.arr_end > 0 THEN c.arr_end ELSE 0.0 END, 2) AS cross_sell,
    ROUND(CASE WHEN c.acc_arr_start > 0 AND c.arr_start > 0 AND c.arr_end > c.arr_start THEN c.arr_end - c.arr_start ELSE 0.0 END, 2) AS upsell,
    CASE
        WHEN c.arr_start > 0 THEN ROUND(100.0 * c.arr_end / c.arr_start, 2)
        ELSE NULL
    END AS nrr_pct,
    ROUND(CASE WHEN c.acc_arr_start = 0 AND c.arr_end > 0 THEN c.arr_end ELSE 0.0 END, 2) AS new_logos,
    ROUND(c.arr_end, 2) AS ending_arr
FROM cells c
JOIN accounts a ON a.account_id = c.account_id;


-- 4c. Executive Summary: LTM ARR & Retention Bridge by Product Pillar + Total (Pillar Grain vs Account Grain)
CREATE OR REPLACE MACRO ltm_arr_bridge_summary(p_start, p_end) AS TABLE
WITH detail AS (
    SELECT * FROM ltm_arr_bridge_account_pillar(p_start, p_end)
),
by_pillar AS (
    SELECT
        product_pillar AS grouping_label,
        'Pillar' AS grain,
        ROUND(SUM(prior_arr), 2) AS prior_arr,
        ROUND(SUM(logo_churn), 2) AS logo_churn,
        ROUND(SUM(product_churn), 2) AS product_churn,
        ROUND(SUM(downsell), 2) AS downsell,
        ROUND(100.0 * (SUM(prior_arr) + SUM(logo_churn) + SUM(product_churn) + SUM(downsell)) / NULLIF(SUM(prior_arr), 0), 2) AS grr_pct,
        ROUND(SUM(cross_sell), 2) AS cross_sell,
        ROUND(SUM(upsell), 2) AS upsell,
        ROUND(100.0 * (SUM(prior_arr) + SUM(logo_churn) + SUM(product_churn) + SUM(downsell) + SUM(cross_sell) + SUM(upsell)) / NULLIF(SUM(prior_arr), 0), 2) AS nrr_pct,
        ROUND(SUM(new_logos), 2) AS new_logos,
        ROUND(SUM(ending_arr), 2) AS ending_arr
    FROM detail
    GROUP BY 1
),
total_pillar_grain AS (
    SELECT
        'TOTAL (Account x Pillar Grain)' AS grouping_label,
        'Account x Pillar' AS grain,
        ROUND(SUM(prior_arr), 2) AS prior_arr,
        ROUND(SUM(logo_churn), 2) AS logo_churn,
        ROUND(SUM(product_churn), 2) AS product_churn,
        ROUND(SUM(downsell), 2) AS downsell,
        ROUND(100.0 * (SUM(prior_arr) + SUM(logo_churn) + SUM(product_churn) + SUM(downsell)) / NULLIF(SUM(prior_arr), 0), 2) AS grr_pct,
        ROUND(SUM(cross_sell), 2) AS cross_sell,
        ROUND(SUM(upsell), 2) AS upsell,
        ROUND(100.0 * (SUM(prior_arr) + SUM(logo_churn) + SUM(product_churn) + SUM(downsell) + SUM(cross_sell) + SUM(upsell)) / NULLIF(SUM(prior_arr), 0), 2) AS nrr_pct,
        ROUND(SUM(new_logos), 2) AS new_logos,
        ROUND(SUM(ending_arr), 2) AS ending_arr
    FROM detail
),
acc_rollup AS (
    SELECT
        account_id,
        SUM(prior_arr) AS prior_arr,
        SUM(ending_arr) AS ending_arr
    FROM detail
    GROUP BY 1
),
total_account_grain AS (
    SELECT
        'TOTAL (Account Grain)' AS grouping_label,
        'Account' AS grain,
        ROUND(SUM(prior_arr), 2) AS prior_arr,
        ROUND(SUM(CASE WHEN prior_arr > 0 AND ending_arr = 0 THEN -prior_arr ELSE 0.0 END), 2) AS logo_churn,
        0.0 AS product_churn,
        ROUND(SUM(CASE WHEN prior_arr > 0 AND ending_arr > 0 AND ending_arr < prior_arr THEN ending_arr - prior_arr ELSE 0.0 END), 2) AS downsell,
        ROUND(100.0 * SUM(CASE WHEN prior_arr > 0 THEN LEAST(ending_arr, prior_arr) ELSE 0.0 END) / NULLIF(SUM(prior_arr), 0), 2) AS grr_pct,
        0.0 AS cross_sell,
        ROUND(SUM(CASE WHEN prior_arr > 0 AND ending_arr > prior_arr THEN ending_arr - prior_arr ELSE 0.0 END), 2) AS upsell,
        ROUND(100.0 * SUM(CASE WHEN prior_arr > 0 THEN ending_arr ELSE 0.0 END) / NULLIF(SUM(prior_arr), 0), 2) AS nrr_pct,
        ROUND(SUM(CASE WHEN prior_arr = 0 AND ending_arr > 0 THEN ending_arr ELSE 0.0 END), 2) AS new_logos,
        ROUND(SUM(ending_arr), 2) AS ending_arr
    FROM acc_rollup
)
SELECT * FROM by_pillar
UNION ALL SELECT * FROM total_pillar_grain
UNION ALL SELECT * FROM total_account_grain;


-- 5. Pipeline Inspection Bridge Macro:
--    Answers: "Why did open pipeline for [p_start, p_end] change from A to B
--              between from_date and to_date?"
CREATE OR REPLACE MACRO pipeline_bridge(p_start, p_end, from_date, to_date) AS TABLE
WITH s1 AS (
    SELECT
        opportunity_line_item_id,
        opportunity_id,
        segment,
        opportunity_type,
        close_date,
        is_closed,
        is_won,
        total_arr
    FROM opportunity_line_item_history
    WHERE valid_from <= from_date
      AND (valid_to IS NULL OR valid_to > from_date)
      AND is_active_line = TRUE
),
s2 AS (
    SELECT
        opportunity_line_item_id,
        opportunity_id,
        segment,
        opportunity_type,
        close_date,
        is_closed,
        is_won,
        total_arr
    FROM opportunity_line_item_history
    WHERE valid_from <= to_date
      AND (valid_to IS NULL OR valid_to > to_date)
      AND is_active_line = TRUE
),
combined AS (
    SELECT
        COALESCE(s1.opportunity_line_item_id, s2.opportunity_line_item_id) AS oli_id,
        (s1.opportunity_line_item_id IS NOT NULL AND NOT s1.is_closed AND s1.close_date BETWEEN p_start AND p_end) AS in_s1,
        (s2.opportunity_line_item_id IS NOT NULL AND NOT s2.is_closed AND s2.close_date BETWEEN p_start AND p_end) AS in_s2,
        (s1.opportunity_line_item_id IS NOT NULL AND NOT s1.is_closed) AS open_s1,
        (s2.opportunity_line_item_id IS NOT NULL AND NOT s2.is_closed) AS open_s2,
        (s1.opportunity_line_item_id IS NULL) AS created_after_d1,
        s1.close_date AS cd1,
        s2.close_date AS cd2,
        COALESCE(s1.total_arr, 0.0) AS arr1,
        COALESCE(s2.total_arr, 0.0) AS arr2,
        COALESCE(s2.is_closed, FALSE) AS closed_s2,
        COALESCE(s2.is_won, FALSE) AS won_s2
    FROM s1
    FULL OUTER JOIN s2
      ON s1.opportunity_line_item_id = s2.opportunity_line_item_id
),
deltas AS (
    SELECT
        CASE WHEN in_s1 THEN arr1 ELSE 0.0 END AS beginning_pipeline,
        CASE
            WHEN created_after_d1 AND in_s2 THEN arr2
            WHEN created_after_d1 AND closed_s2 AND cd2 BETWEEN p_start AND p_end THEN arr2
            ELSE 0.0
        END AS new_pipeline_created,
        CASE WHEN open_s1 AND cd1 > p_end AND in_s2 THEN arr2 ELSE 0.0 END AS pulled_in_from_future,
        CASE WHEN open_s1 AND cd1 < p_start AND in_s2 THEN arr2 ELSE 0.0 END AS pushed_in_from_prior,
        CASE
            WHEN in_s1 AND in_s2 AND arr2 > arr1 THEN arr2 - arr1
            WHEN in_s1 AND closed_s2 AND arr2 > arr1 THEN arr2 - arr1
            ELSE 0.0
        END AS value_expanded,
        CASE
            WHEN in_s1 AND in_s2 AND arr2 < arr1 THEN -(arr1 - arr2)
            WHEN in_s1 AND closed_s2 AND arr2 < arr1 THEN -(arr1 - arr2)
            ELSE 0.0
        END AS value_contracted,
        CASE WHEN in_s1 AND open_s2 AND cd2 > p_end THEN -arr1 ELSE 0.0 END AS pushed_out_to_future,
        CASE WHEN in_s1 AND open_s2 AND cd2 < p_start THEN -arr1 ELSE 0.0 END AS pulled_earlier,
        CASE
            WHEN in_s1 AND closed_s2 AND won_s2 THEN -arr2
            WHEN created_after_d1 AND closed_s2 AND won_s2 AND cd2 BETWEEN p_start AND p_end THEN -arr2
            ELSE 0.0
        END AS closed_won,
        CASE
            WHEN in_s1 AND closed_s2 AND NOT won_s2 THEN -arr2
            WHEN created_after_d1 AND closed_s2 AND NOT won_s2 AND cd2 BETWEEN p_start AND p_end THEN -arr2
            ELSE 0.0
        END AS closed_lost,
        CASE WHEN in_s2 THEN arr2 ELSE 0.0 END AS ending_pipeline
    FROM combined
)
SELECT '01_beginning_open_pipeline' AS bucket, ROUND(SUM(beginning_pipeline), 2) AS arr FROM deltas
UNION ALL SELECT '02_new_pipeline_created', ROUND(SUM(new_pipeline_created), 2) FROM deltas
UNION ALL SELECT '03_pulled_in_from_future', ROUND(SUM(pulled_in_from_future), 2) FROM deltas
UNION ALL SELECT '04_pushed_in_from_prior', ROUND(SUM(pushed_in_from_prior), 2) FROM deltas
UNION ALL SELECT '05_value_expanded', ROUND(SUM(value_expanded), 2) FROM deltas
UNION ALL SELECT '06_value_contracted', ROUND(SUM(value_contracted), 2) FROM deltas
UNION ALL SELECT '07_pushed_out_to_future', ROUND(SUM(pushed_out_to_future), 2) FROM deltas
UNION ALL SELECT '08_pulled_earlier', ROUND(SUM(pulled_earlier), 2) FROM deltas
UNION ALL SELECT '09_closed_won', ROUND(SUM(closed_won), 2) FROM deltas
UNION ALL SELECT '10_closed_lost', ROUND(SUM(closed_lost), 2) FROM deltas
UNION ALL SELECT '11_ending_open_pipeline', ROUND(SUM(ending_pipeline), 2) FROM deltas;


-- 6. Pipeline Velocity by Quarter & Segment (New Business + Expansion)
CREATE OR REPLACE VIEW vw_pipeline_velocity AS
SELECT
    DATE_TRUNC('quarter', close_date)::DATE AS close_quarter,
    segment,
    opportunity_type,
    COUNT(*) AS closed_opps,
    SUM(CASE WHEN is_won THEN 1 ELSE 0 END) AS won_opps,
    ROUND(100.0 * SUM(CASE WHEN is_won THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS win_rate_pct,
    ROUND(AVG(CASE WHEN is_won THEN total_arr END), 2) AS asp_arr,
    ROUND(AVG(CASE WHEN is_won THEN sales_cycle_days END), 1) AS avg_won_cycle_days,
    ROUND(
        (COUNT(*) * (SUM(CASE WHEN is_won THEN 1.0 ELSE 0.0 END) / NULLIF(COUNT(*), 0))
         * COALESCE(AVG(CASE WHEN is_won THEN total_arr END), 0))
        / NULLIF(AVG(CASE WHEN is_won THEN sales_cycle_days END), 0),
        2
    ) AS pipeline_velocity_arr_per_day
FROM opportunities
WHERE is_closed = TRUE
  AND opportunity_type IN ('New Business', 'Expansion')
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;


-- 7. Monthly Bookings Metric Decomposition (New + Expansion ARR)
--    Decomposes MoM Bookings delta into Closed-Opp Volume, Win Rate, and ASP effects (LMDI/Shapley)
CREATE OR REPLACE VIEW vw_bookings_monthly_decomposition AS
WITH base AS (
    SELECT
        DATE_TRUNC('month', close_date)::DATE AS close_month,
        COUNT(*) AS closed_opps,
        SUM(CASE WHEN is_won THEN 1 ELSE 0 END) AS won_opps,
        ROUND(SUM(CASE WHEN is_won THEN new_arr + expansion_arr ELSE 0 END), 2) AS bookings_arr,
        ROUND(AVG(CASE WHEN is_won THEN new_arr + expansion_arr END), 2) AS asp_arr,
        ROUND(AVG(CASE WHEN is_won THEN discount_pct END) * 100.0, 2) AS avg_discount_pct,
        ROUND(AVG(CASE WHEN is_won THEN location_count_at_close END), 2) AS avg_locations
    FROM opportunities
    WHERE is_closed = TRUE
      AND opportunity_type IN ('New Business', 'Expansion')
    GROUP BY 1
),
lagged AS (
    SELECT
        close_month,
        closed_opps,
        won_opps,
        CAST(won_opps AS DOUBLE) / NULLIF(closed_opps, 0) AS win_rate,
        asp_arr,
        bookings_arr,
        avg_discount_pct,
        avg_locations,
        LAG(closed_opps) OVER (ORDER BY close_month) AS prev_opps,
        LAG(CAST(won_opps AS DOUBLE) / NULLIF(closed_opps, 0)) OVER (ORDER BY close_month) AS prev_wr,
        LAG(asp_arr) OVER (ORDER BY close_month) AS prev_asp,
        LAG(bookings_arr) OVER (ORDER BY close_month) AS prev_bookings
    FROM base
)
SELECT
    close_month,
    closed_opps,
    won_opps,
    ROUND(win_rate * 100.0, 2) AS win_rate_pct,
    asp_arr,
    bookings_arr,
    ROUND(bookings_arr - prev_bookings, 2) AS mom_bookings_delta,
    -- Additive sequential + midpoint decomposition: Bookings = Opps * WinRate * ASP
    ROUND((closed_opps - prev_opps) * ((win_rate + prev_wr) / 2.0) * ((asp_arr + prev_asp) / 2.0), 2) AS volume_effect,
    ROUND(((closed_opps + prev_opps) / 2.0) * (win_rate - prev_wr) * ((asp_arr + prev_asp) / 2.0), 2) AS win_rate_effect,
    ROUND(((closed_opps + prev_opps) / 2.0) * ((win_rate + prev_wr) / 2.0) * (asp_arr - prev_asp), 2) AS asp_effect,
    avg_discount_pct,
    avg_locations
FROM lagged
ORDER BY 1;


-- 8. Funnel Conversion by Lead Source & Segment
CREATE OR REPLACE VIEW vw_funnel_conversion AS
SELECT
    COALESCE(l.lead_source, '(Missing Lead Source)') AS lead_source,
    l.segment,
    COUNT(*) AS total_leads,
    SUM(CASE WHEN l.is_mql THEN 1 ELSE 0 END) AS mqls,
    SUM(CASE WHEN l.is_sql THEN 1 ELSE 0 END) AS sqls,
    SUM(CASE WHEN l.is_converted THEN 1 ELSE 0 END) AS converted_opps,
    SUM(CASE WHEN o.is_won THEN 1 ELSE 0 END) AS closed_won_opps,
    ROUND(100.0 * SUM(CASE WHEN l.is_mql THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS lead_to_mql_pct,
    ROUND(100.0 * SUM(CASE WHEN l.is_converted THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN l.is_mql THEN 1 ELSE 0 END), 0), 2) AS mql_to_opp_pct,
    ROUND(100.0 * SUM(CASE WHEN o.is_won THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN l.is_converted THEN 1 ELSE 0 END), 0), 2) AS opp_to_won_pct,
    ROUND(100.0 * SUM(CASE WHEN o.is_won THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS lead_to_won_pct,
    ROUND(SUM(CASE WHEN o.is_won THEN o.total_arr ELSE 0 END), 2) AS won_arr
FROM leads l
LEFT JOIN opportunities o ON o.opportunity_id = l.converted_opportunity_id
GROUP BY 1, 2
ORDER BY won_arr DESC;


-- 9. Whitespace (Active Customers x Eligible Unowned Recurring Products)
CREATE OR REPLACE VIEW vw_account_whitespace AS
WITH snap AS (
    SELECT MAX(event_date) AS snap_date FROM opportunity_line_item_history
),
owned AS (
    SELECT DISTINCT account_id, product_id
    FROM subscriptions
    WHERE status = 'Active'
      AND start_date <= (SELECT snap_date FROM snap)
      AND COALESCE(terminated_date, end_date) >= (SELECT snap_date FROM snap)
),
in_pipe AS (
    SELECT DISTINCT o.account_id, oli.product_id
    FROM opportunities o
    JOIN opportunity_line_items oli ON oli.opportunity_id = o.opportunity_id
    WHERE o.is_closed = FALSE
)
SELECT
    a.account_id,
    a.account_name,
    a.segment,
    a.cuisine_type,
    a.location_count,
    p.product_id,
    p.product_code,
    p.product_name,
    p.product_pillar,
    p.product_family,
    CASE
        WHEN ow.product_id IS NOT NULL THEN 'Owned'
        WHEN ip.product_id IS NOT NULL THEN 'In Open Pipeline'
        ELSE 'Whitespace'
    END AS whitespace_status,
    ROUND(
        CASE
            WHEN p.pricing_model IN ('Per Location', 'Tiered GMV') THEN p.list_price * a.location_count
            WHEN p.pricing_model = 'Per Employee' THEN p.list_price * a.employee_count
            ELSE p.list_price
        END * CASE a.segment WHEN 'SMB' THEN 0.92 WHEN 'Mid-Market' THEN 0.86 ELSE 0.78 END,
        2
    ) AS estimated_arr_potential
FROM accounts a
JOIN products p
  ON p.is_recurring = TRUE
 AND p.is_active = TRUE
 AND CONTAINS(p.target_segments, a.segment)
 AND (p.applicable_cuisines = 'All' OR CONTAINS(p.applicable_cuisines, a.cuisine_type))
 AND NOT STARTS_WITH(p.product_code, 'POS-CORE-')
 AND NOT STARTS_WITH(p.product_code, 'PAY-CP-')
LEFT JOIN owned ow ON ow.account_id = a.account_id AND ow.product_id = p.product_id
LEFT JOIN in_pipe ip ON ip.account_id = a.account_id AND ip.product_id = p.product_id
WHERE a.account_status = 'Customer';


-- 10. Greenfield TAM (Prospect Accounts)
CREATE OR REPLACE VIEW vw_greenfield_tam AS
WITH open_nb AS (
    SELECT account_id, COUNT(*) AS open_opp_count, ROUND(SUM(total_arr), 2) AS open_pipe_arr
    FROM opportunities
    WHERE is_closed = FALSE AND opportunity_type = 'New Business'
    GROUP BY 1
)
SELECT
    a.account_id,
    a.account_name,
    a.segment,
    a.cuisine_type,
    a.billing_region,
    a.location_count,
    a.estimated_annual_gmv,
    COALESCE(o.open_opp_count, 0) > 0 AS has_active_opportunity,
    COALESCE(o.open_pipe_arr, 0.0) AS open_pipe_arr,
    ROUND(
        a.location_count * CASE a.segment WHEN 'SMB' THEN 17500 WHEN 'Mid-Market' THEN 14800 ELSE 10500 END,
        2
    ) AS estimated_greenfield_arr
FROM accounts a
LEFT JOIN open_nb o ON o.account_id = a.account_id
WHERE a.account_status = 'Prospect';


-- 11. CRM Hygiene Audit (Open Opportunities)
CREATE OR REPLACE VIEW vw_crm_hygiene_audit AS
WITH snap AS (
    SELECT MAX(event_date) AS snap_date FROM opportunity_line_item_history
),
quote_counts AS (
    SELECT
        opportunity_id,
        COUNT(*) AS quote_count,
        MAX(CASE WHEN is_primary THEN net_arr END) AS primary_quote_arr
    FROM quotes
    GROUP BY 1
),
oli_counts AS (
    SELECT opportunity_id, COUNT(*) AS oli_count
    FROM opportunity_line_items
    GROUP BY 1
)
SELECT
    o.opportunity_id,
    o.opportunity_name,
    o.segment,
    o.opportunity_type,
    o.stage_name,
    o.close_date,
    o.total_arr,
    o.push_count,
    o.next_step,
    o.primary_quote_id,
    COALESCE(qc.quote_count, 0) AS quote_count,
    COALESCE(oc.oli_count, 0) AS oli_count,
    u.is_active AS owner_is_active,
    (o.close_date < (SELECT snap_date FROM snap)) AS flag_past_due_close_date,
    (o.next_step IS NULL OR o.next_step IN ('TBD', 'Follow up next week', 'Check in', 'Waiting on prospect', 'Sent email')) AS flag_missing_or_stale_next_step,
    (o.push_count >= 3) AS flag_excessive_pushes,
    (o.primary_quote_id IS NULL) AS flag_no_primary_quote,
    (o.stage_name = '2-Discovery' AND COALESCE(qc.quote_count, 0) = 0) AS flag_stage2_no_quote,
    (COALESCE(oc.oli_count, 0) = 0) AS flag_zero_olis,
    (o.primary_quote_id IS NOT NULL AND ABS(COALESCE(qc.primary_quote_arr, o.total_arr) - o.total_arr) > 1.0) AS flag_quote_oli_sync_drift,
    (NOT u.is_active) AS flag_inactive_owner
FROM opportunities o
JOIN users u ON u.user_id = o.owner_id
LEFT JOIN quote_counts qc ON qc.opportunity_id = o.opportunity_id
LEFT JOIN oli_counts oc ON oc.opportunity_id = o.opportunity_id
WHERE o.is_closed = FALSE;
