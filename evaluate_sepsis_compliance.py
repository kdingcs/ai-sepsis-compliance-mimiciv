import pandas as pd
from sqlalchemy import create_engine

ENGINE_URI = "postgresql+psycopg2://mimicuser@localhost:5432/mimic"
OUTPUT_CSV = "sepsis_compliance_refined_full.csv"

engine = create_engine(ENGINE_URI)

query = """
WITH sepsis_icd AS (
    SELECT DISTINCT hadm_id
    FROM mimiciv_hosp.diagnoses_icd
    WHERE icd_code IN (
        '0380','0381','0382','0383','0384','0388','0389',
        '99591','99592','78552',
        'A410','A411','A412','A414','A4150','A4151','A4152','A418','A4181','A4189','A419',
        'R6520','R6521'
    )
),
icu_flag AS (
    SELECT DISTINCT hadm_id
    FROM mimiciv_icu.icustays
),
sepsis_admissions AS (
    SELECT 
        a.subject_id,
        a.hadm_id,
        a.admittime,
        CASE WHEN i.hadm_id IS NOT NULL THEN TRUE ELSE FALSE END AS had_icu
    FROM mimiciv_hosp.admissions a
    INNER JOIN sepsis_icd s ON a.hadm_id = s.hadm_id
    LEFT JOIN icu_flag i ON a.hadm_id = i.hadm_id
),

-- Lactate definitions
lactate_labitems AS (
    SELECT itemid
    FROM mimiciv_hosp.d_labitems
    WHERE LOWER(label) LIKE '%lactate%'
      AND LOWER(label) NOT LIKE '%dehydrogenase%'
),
first_lactate AS (
    SELECT hadm_id, charttime AS lactate_time, valuenum AS lactate_value
    FROM (
        SELECT
            hadm_id, charttime, valuenum,
            ROW_NUMBER() OVER (PARTITION BY hadm_id ORDER BY charttime) AS rn
        FROM mimiciv_hosp.labevents
        WHERE itemid IN (SELECT itemid FROM lactate_labitems)
          AND valuenum IS NOT NULL
    ) t
    WHERE rn = 1
),
first_lactate_ge2 AS (
    SELECT
        le.hadm_id,
        MIN(le.charttime) AS lactate_ge2_time
    FROM mimiciv_hosp.labevents le
    WHERE le.itemid IN (SELECT itemid FROM lactate_labitems)
      AND le.valuenum IS NOT NULL
      AND le.valuenum >= 2.0
    GROUP BY le.hadm_id
),
lactate_ge2_value AS (
    SELECT DISTINCT ON (le.hadm_id)
        le.hadm_id,
        le.valuenum AS lactate_ge2_value
    FROM mimiciv_hosp.labevents le
    JOIN first_lactate_ge2 flg ON flg.hadm_id = le.hadm_id
    WHERE le.itemid IN (SELECT itemid FROM lactate_labitems)
      AND le.charttime = flg.lactate_ge2_time
    ORDER BY le.hadm_id, le.charttime
),
first_lactate_ge4 AS (
    SELECT
        le.hadm_id,
        MIN(le.charttime) AS lactate_ge4_time
    FROM mimiciv_hosp.labevents le
    WHERE le.itemid IN (SELECT itemid FROM lactate_labitems)
      AND le.valuenum IS NOT NULL
      AND le.valuenum >= 4.0
    GROUP BY le.hadm_id
),

-- Blood cultures
first_culture AS (
    SELECT hadm_id, MIN(charttime) AS culture_time
    FROM mimiciv_hosp.microbiologyevents
    WHERE LOWER(spec_type_desc) LIKE '%blood%'
    GROUP BY hadm_id
),

-- Antibiotics
first_antibiotic_emar AS (
    SELECT 
        hadm_id,
        MIN(charttime) AS abx_time
    FROM mimiciv_hosp.emar
    WHERE LOWER(medication) ~ (
        '\\yampicillin\\y|\\yamoxicillin\\y|amp/sul|amox/clav|\\yunasyn\\y|\\yaugmentin\\y|\\ypiperacillin\\y|\\ytazobactam\\y|pip/?tazo|\\yzosyn\\y|'
        '\\ycef\\w*|\\yceph\\w*|\\ycefoxitin\\y|\\ycefotaxime\\y|\\yceftriaxone\\y|\\yceftazidime\\y|\\ycefepime\\y|'
        '\\ymeropenem\\y|\\yimipenem\\y|\\yertapenem\\y|\\ydoripenem\\y|\\yaztreonam\\y|'
        '\\yvancomycin\\y|\\ylinezolid\\y|\\ydaptomycin\\y|'
        '\\ylevofloxacin\\y|\\yciprofloxacin\\y|\\ymoxifloxacin\\y|'
        '\\ygentamicin\\y|\\ytobramycin\\y|\\yamikacin\\y|'
        '\\yclindamycin\\y|\\ymetronidazole\\y|\\ytigecycline\\y|\\ycolistin\\y|\\ypolymyxin\\y'
    )
    GROUP BY hadm_id
),
first_antibiotic_rx AS (
    SELECT 
        hadm_id, 
        MIN(starttime) AS abx_time
    FROM mimiciv_hosp.prescriptions
    WHERE LOWER(drug) ~ (
        '\\yampicillin\\y|\\yamoxicillin\\y|amp/sul|amox/clav|\\yunasyn\\y|\\yaugmentin\\y|\\ypiperacillin\\y|\\ytazobactam\\y|pip/?tazo|\\yzosyn\\y|'
        '\\ycef\\w*|\\yceph\\w*|\\ycefoxitin\\y|\\ycefotaxime\\y|\\yceftriaxone\\y|\\yceftazidime\\y|\\ycefepime\\y|'
        '\\ymeropenem\\y|\\yimipenem\\y|\\yertapenem\\y|\\ydoripenem\\y|\\yaztreonam\\y|'
        '\\yvancomycin\\y|\\ylinezolid\\y|\\ydaptomycin\\y|'
        '\\ylevofloxacin\\y|\\yciprofloxacin\\y|\\ymoxifloxacin\\y|'
        '\\ygentamicin\\y|\\ytobramycin\\y|\\yamikacin\\y|'
        '\\yclindamycin\\y|\\ymetronidazole\\y|\\ytigecycline\\y|\\ycolistin\\y|\\ypolymyxin\\y'
    )
    GROUP BY hadm_id
),
first_antibiotic AS (
    SELECT
        COALESCE(e.hadm_id, r.hadm_id) AS hadm_id,
        COALESCE(e.abx_time, r.abx_time) AS abx_time
    FROM first_antibiotic_emar e
    FULL OUTER JOIN first_antibiotic_rx r USING (hadm_id)
),

-- IV fluids
fluid_items_icu AS (
    SELECT itemid
    FROM mimiciv_icu.d_items
    WHERE LOWER(label) ~ 'saline|ringer|plasmalyte|na ?cl|sodium chloride'
),
icu_fluids AS (
    SELECT 
        hadm_id,
        MIN(starttime) AS icu_fluid_time
    FROM mimiciv_icu.inputevents
    WHERE itemid IN (SELECT itemid FROM fluid_items_icu)
      AND COALESCE(statusdescription,'') != 'Canceled'
      AND amount IS NOT NULL
      AND amount >= 250 -- avoid tiny flushes
    GROUP BY hadm_id
),
hosp_fluids AS (
    SELECT 
        hadm_id,
        MIN(charttime) AS hosp_fluid_time
    FROM mimiciv_hosp.emar
    WHERE LOWER(medication) ~ 'saline|ringer|plasmalyte|na ?cl|sodium chloride'
      AND LOWER(medication) NOT LIKE '%flush%'
    GROUP BY hadm_id
),
all_fluids AS (
    SELECT 
        COALESCE(i.hadm_id, h.hadm_id) AS hadm_id,
        LEAST(
            COALESCE(i.icu_fluid_time, TIMESTAMP '9999-12-31'),
            COALESCE(h.hosp_fluid_time, TIMESTAMP '9999-12-31')
        ) AS first_fluid_time
    FROM icu_fluids i
    FULL OUTER JOIN hosp_fluids h ON i.hadm_id = h.hadm_id
),

vaso_items_icu AS (
    SELECT itemid
    FROM mimiciv_icu.d_items
    WHERE LOWER(label) ~ 'norepinephrine|epinephrine|phenylephrine|vasopressin|dopamine'
),
icu_vaso AS (
    SELECT 
        hadm_id,
        MIN(starttime) AS icu_vaso_time
    FROM mimiciv_icu.inputevents
    WHERE itemid IN (SELECT itemid FROM vaso_items_icu)
      AND COALESCE(statusdescription,'') != 'Canceled'
    GROUP BY hadm_id
),
hosp_vaso AS (
    SELECT 
        emar.hadm_id,
        MIN(emar.charttime) AS hosp_vaso_time
    FROM mimiciv_hosp.emar emar
    JOIN mimiciv_hosp.emar_detail ed ON emar.emar_id = ed.emar_id
    WHERE LOWER(emar.medication) ~ 'norepinephrine|epinephrine|phenylephrine|vasopressin|dopamine'
    GROUP BY emar.hadm_id
),
all_vaso AS (
    SELECT 
        COALESCE(i.hadm_id, h.hadm_id) AS hadm_id,
        LEAST(
            COALESCE(i.icu_vaso_time, TIMESTAMP '9999-12-31'),
            COALESCE(h.hosp_vaso_time, TIMESTAMP '9999-12-31')
        ) AS first_vaso_time
    FROM icu_vaso i
    FULL OUTER JOIN hosp_vaso h ON i.hadm_id = h.hadm_id
),

-- Hypotension: MAP < 65 (ICU)
map_items AS (
    SELECT itemid
    FROM mimiciv_icu.d_items
    WHERE LOWER(label) ~ 'mean arterial pressure|\\bmap\\b'
),
first_map_lt65 AS (
    SELECT 
        ce.hadm_id,
        MIN(ce.charttime) AS map_lt65_time
    FROM mimiciv_icu.chartevents ce
    WHERE ce.itemid IN (SELECT itemid FROM map_items)
      AND ce.valuenum IS NOT NULL
      AND ce.valuenum < 65
    GROUP BY ce.hadm_id
),

-- Suspected infection / time zero anchors
suspected_infection AS (
    SELECT 
        sa.hadm_id,
        LEAST(
            COALESCE(fa.abx_time, TIMESTAMP '9999-12-31'),
            COALESCE(fc.culture_time, TIMESTAMP '9999-12-31'),
            COALESCE(flg.lactate_ge2_time, TIMESTAMP '9999-12-31')
        ) AS sepsis_time_zero,
        LEAST(
            COALESCE(fc.culture_time, TIMESTAMP '9999-12-31'),
            COALESCE(flg.lactate_ge2_time, TIMESTAMP '9999-12-31')
        ) AS sepsis_time_zero_no_abx
    FROM sepsis_admissions sa
    LEFT JOIN first_antibiotic fa   ON sa.hadm_id = fa.hadm_id
    LEFT JOIN first_culture   fc    ON sa.hadm_id = fc.hadm_id
    LEFT JOIN first_lactate_ge2 flg ON sa.hadm_id = flg.hadm_id
),

-- Combine to base
base AS (
    SELECT 
        sa.subject_id,
        sa.hadm_id,
        sa.admittime,
        sa.had_icu,
        si.sepsis_time_zero,
        si.sepsis_time_zero_no_abx,

        fl.lactate_time,
        fl.lactate_value,

        flg.lactate_ge2_time,
        lg2v.lactate_ge2_value,
        fl4.lactate_ge4_time,

        fm.map_lt65_time,

        fc.culture_time,
        fa.abx_time,

        af.first_fluid_time,
        av.first_vaso_time

    FROM sepsis_admissions sa
    LEFT JOIN suspected_infection si ON sa.hadm_id = si.hadm_id
    LEFT JOIN first_lactate fl ON sa.hadm_id = fl.hadm_id
    LEFT JOIN first_lactate_ge2 flg ON sa.hadm_id = flg.hadm_id
    LEFT JOIN lactate_ge2_value lg2v ON sa.hadm_id = lg2v.hadm_id
    LEFT JOIN first_lactate_ge4 fl4 ON sa.hadm_id = fl4.hadm_id
    LEFT JOIN first_map_lt65 fm ON sa.hadm_id = fm.hadm_id
    LEFT JOIN first_culture fc ON sa.hadm_id = fc.hadm_id
    LEFT JOIN first_antibiotic fa ON sa.hadm_id = fa.hadm_id
    LEFT JOIN all_fluids af ON sa.hadm_id = af.hadm_id
    LEFT JOIN all_vaso av ON sa.hadm_id = av.hadm_id
)

SELECT 
    *,

    -- Lactate timing vs original T0 (kept for reporting)
    CASE 
        WHEN sepsis_time_zero IS NULL THEN 'no_time_zero'
        WHEN lactate_time IS NULL THEN 'missing'
        WHEN lactate_time <= sepsis_time_zero + INTERVAL '1 hour' THEN 'compliant'
        WHEN lactate_time <= sepsis_time_zero + INTERVAL '3 hours' THEN 'delayed'
        ELSE 'late'
    END AS lactate_status,

    -- Culture before antibiotic
    CASE 
        WHEN culture_time IS NULL THEN 'missing_culture'
        WHEN abx_time IS NULL THEN 'missing_antibiotic'
        WHEN culture_time <= abx_time THEN 'compliant'
        ELSE 'culture_after_abx'
    END AS blood_culture_before_abx_status,

    -- Indication flags
    CASE WHEN (lactate_ge4_time IS NOT NULL OR map_lt65_time IS NOT NULL) THEN TRUE ELSE FALSE END AS fluid_required_flag,
    CASE WHEN (lactate_ge4_time IS NOT NULL OR map_lt65_time IS NOT NULL OR first_vaso_time IS NOT NULL) THEN TRUE ELSE FALSE END AS shock_flag,

    -- Antibiotic timing vs T0 EXCLUDING antibiotics, using composite shock flag
    CASE 
        WHEN sepsis_time_zero_no_abx IS NULL THEN 'no_time_zero'
        WHEN abx_time IS NULL THEN 'missing'
        WHEN (lactate_ge4_time IS NOT NULL OR map_lt65_time IS NOT NULL OR first_vaso_time IS NOT NULL)
             AND abx_time <= sepsis_time_zero_no_abx + INTERVAL '1 hour' THEN 'compliant'
        WHEN (lactate_ge4_time IS NOT NULL OR map_lt65_time IS NOT NULL OR first_vaso_time IS NOT NULL)
             AND abx_time <= sepsis_time_zero_no_abx + INTERVAL '3 hours' THEN 'delayed'
        WHEN (lactate_ge4_time IS NULL AND map_lt65_time IS NULL AND first_vaso_time IS NULL)
             AND abx_time <= sepsis_time_zero_no_abx + INTERVAL '3 hours' THEN 'compliant'
        ELSE 'late'
    END AS antibiotic_status,

    -- Fluids: indicated if lactate>=4 OR hypotension; time vs T0 without abx
    CASE 
        WHEN sepsis_time_zero_no_abx IS NULL THEN 'no_time_zero'
        WHEN (lactate_ge4_time IS NULL AND map_lt65_time IS NULL) THEN 'not_indicated'
        WHEN first_fluid_time IS NULL THEN 'not_given'
        WHEN first_fluid_time <= sepsis_time_zero_no_abx + INTERVAL '3 hours' THEN 'compliant'
        ELSE 'delayed'
    END AS fluid_status,

    -- Vasopressors: indicated if SHOCK (lactate>=4 OR hypotension OR vaso used); time vs T0 without abx
    CASE 
        WHEN sepsis_time_zero_no_abx IS NULL THEN 'no_time_zero'
        WHEN (lactate_ge4_time IS NULL AND map_lt65_time IS NULL AND first_vaso_time IS NULL) THEN 'not_indicated'
        WHEN first_vaso_time IS NULL THEN 'missing_vaso'
        WHEN first_vaso_time <= sepsis_time_zero_no_abx + INTERVAL '3 hours' THEN 'compliant'
        ELSE 'delayed'
    END AS vasopressor_status

FROM base
ORDER BY subject_id, hadm_id;
"""

def main():
    try:
        conn = engine.raw_connection()
        df = pd.read_sql(query, conn)
    finally:
        conn.close()

    df['lactate_abnormal'] = df['lactate_ge2_time'].notna()

    # === Strict lactate-origin handling (unchanged) ===
    df['lactate_origin_timezero'] = (
        df['lactate_time'].notna() &
        df['sepsis_time_zero'].notna() &
        (df['lactate_time'] == df['sepsis_time_zero'])
    )

    # Fetch second lactate within 1 hour for origin-time-zero cases
    lactate_origin_ids = df.loc[df['lactate_origin_timezero'], 'hadm_id'].dropna().unique().tolist()
    second_lactate_map = {}
    if lactate_origin_ids:
        id_list = ",".join(str(int(i)) for i in lactate_origin_ids)
        second_lactate_sql = f"""
        WITH lactate_labitems AS (
            SELECT itemid
            FROM mimiciv_hosp.d_labitems
            WHERE LOWER(label) LIKE '%lactate%'
              AND LOWER(label) NOT LIKE '%dehydrogenase%'
        ),
        first_lactate AS (
            SELECT hadm_id, MIN(charttime) AS lactate_time
            FROM mimiciv_hosp.labevents
            WHERE itemid IN (SELECT itemid FROM lactate_labitems)
              AND hadm_id IN ({id_list})
            GROUP BY hadm_id
        ),
        second_lactate AS (
            SELECT le.hadm_id, MIN(le.charttime) AS second_time
            FROM mimiciv_hosp.labevents le
            JOIN first_lactate fl ON le.hadm_id = fl.hadm_id
            WHERE le.itemid IN (SELECT itemid FROM lactate_labitems)
              AND le.charttime > fl.lactate_time
              AND le.charttime <= fl.lactate_time + INTERVAL '1 hour'
              AND le.hadm_id IN ({id_list})
            GROUP BY le.hadm_id
        )
        SELECT hadm_id, second_time FROM second_lactate;
        """
        try:
            conn2 = engine.raw_connection()
            df_second = pd.read_sql(second_lactate_sql, conn2)
        finally:
            conn2.close()
        for _, row in df_second.iterrows():
            second_lactate_map[row['hadm_id']] = row['second_time']

    def strict_lactate_compliance(row):
        if pd.isna(row['sepsis_time_zero']):
            return False
        if row['lactate_origin_timezero']:
            second = second_lactate_map.get(row['hadm_id'])
            return (second is not None) and (second <= row['sepsis_time_zero'] + pd.Timedelta(hours=1))
        else:
            return row['lactate_status'] == 'compliant'

    df['lactate_compliance_strict'] = df.apply(strict_lactate_compliance, axis=1)
    df['tautological_lactate'] = df['lactate_origin_timezero'] & (df['lactate_status'] == 'compliant')

    # Culture-after-antibiotic delay severity
    df['culture_minus_abx_minutes'] = (df['culture_time'] - df['abx_time']).dt.total_seconds() / 60.0

    def bucket_culture_delay(row):
        if row['blood_culture_before_abx_status'] != 'culture_after_abx':
            return None
        delay = row['culture_minus_abx_minutes']
        if pd.isna(delay):
            return 'unknown'
        if delay <= 15:
            return 'minor'
        if delay <= 60:
            return 'moderate'
        return 'major'

    df['culture_after_abx_severity'] = df.apply(bucket_culture_delay, axis=1)

    # Full compliance calculations 
    def is_fully_compliant_orig(row):
        if pd.isna(row['sepsis_time_zero']):
            return False
        core_ok = (
            row['lactate_status'] == 'compliant' and
            row['antibiotic_status'] == 'compliant' and
            row['blood_culture_before_abx_status'] == 'compliant'
        )
        fluid_ok = True
        if row['fluid_required_flag']:
            fluid_ok = row['fluid_status'] == 'compliant'
        vaso_ok = True
        if row['shock_flag']:
            vaso_ok = row['vasopressor_status'] == 'compliant'
        return core_ok and fluid_ok and vaso_ok

    def is_fully_compliant_strict_lactate(row):
        if pd.isna(row['sepsis_time_zero']):
            return False
        core_ok = (
            row['lactate_compliance_strict'] and
            row['antibiotic_status'] == 'compliant' and
            row['blood_culture_before_abx_status'] == 'compliant'
        )
        fluid_ok = True
        if row['fluid_required_flag']:
            fluid_ok = row['fluid_status'] == 'compliant'
        vaso_ok = True
        if row['shock_flag']:
            vaso_ok = row['vasopressor_status'] == 'compliant'
        return core_ok and fluid_ok and vaso_ok

    df['fully_compliant'] = df.apply(is_fully_compliant_orig, axis=1)
    df['fully_compliant_strict_lactate'] = df.apply(is_fully_compliant_strict_lactate, axis=1)

    # Summary
    def summary_with_unassessable(df_):
        total = len(df_)
        unassessable = df_['sepsis_time_zero'].isna().sum()
        assessable = total - unassessable
        fully = df_['fully_compliant'].sum()
        strict_fully = df_['fully_compliant_strict_lactate'].sum()
        print("\nTotal sepsis admissions:", total)
        print("  Unassessable (no time zero):", unassessable)
        print("  Assessable:", assessable)
        print(f"  Fully compliant (original): {fully} ({(fully/total if total else 0):.2%})")
        print(f"  Fully compliant (strict lactate): {strict_fully} ({(strict_fully/total if total else 0):.2%})")
        if assessable > 0:
            print(f"  Fully compliant (of assessable, original): {fully/assessable:.2%}")
            print(f"  Fully compliant (of assessable, strict):  {strict_fully/assessable:.2%}")

    def print_condition(col, name):
        counts = df[col].value_counts(dropna=False).to_dict()
        print(f"\n{name}:")
        for status, cnt in sorted(counts.items(), key=lambda x: str(x[0])):
            print(f"  {str(status):<22}: {cnt}")

    print("\n=== Refined compliance (FIX: hypotension in indications; composite shock; T0-no-abx for all timed actions) ===")
    summary_with_unassessable(df)
    print_condition('lactate_status', 'Lactate timing')
    print_condition('lactate_compliance_strict', 'Strict lactate compliance (second required if origin)')
    print_condition('antibiotic_status', 'Antibiotic timing (T0 excludes abx; composite shock)')
    print_condition('blood_culture_before_abx_status', 'Culture before antibiotic')
    print_condition('fluid_status', 'IV fluids (conditional)')
    print_condition('vasopressor_status', 'Vasopressor (conditional)')

    # Tautological lactate and culture delay severity
    tauto_total = df['tautological_lactate'].sum()
    print(f"\nTautological lactate-origin time-zero cases contributing to lactate compliant: {tauto_total}")
    severity_counts = df['culture_after_abx_severity'].value_counts(dropna=False).to_dict()
    print("\nCulture-after-antibiotic delay severity among culture_after_abx:")
    for sev in ['minor', 'moderate', 'major', 'unknown', None]:
        if sev in severity_counts:
            label = sev if sev is not None else 'other'
            print(f"  {label:<8}: {severity_counts[sev]}")


    df.to_csv(OUTPUT_CSV, index=False)
    print(f"\nExported detailed compliance to '{OUTPUT_CSV}'.")

if __name__ == "__main__":
    main()
