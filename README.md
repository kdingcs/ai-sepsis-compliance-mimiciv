# AI-Driven Sepsis Compliance Framework (MIMIC-IV)

This repository contains the code and logic used in the study:

> **Explainable AI Framework for Evaluating Sepsis Management in Critical Care: A MIMIC-IV Implementation Study**

---

## Overview

This project implements a **rule-based, explainable AI framework** that evaluates adherence to the **Surviving Sepsis Campaign (SSC) 1-hour bundle** using real-world data from **MIMIC-IV**.  

The framework translates sepsis management guidelines into computable logic, aligns events to a standardized “time zero,” and audits clinical actions against expected time windows for antibiotics, fluids, vasopressors, and lactate testing.  
All logic is explicitly defined for transparency and reproducibility.

---

## Key Features
- Rule-based translation of SSC 1-hour sepsis bundle  
- Temporal logic evaluation over patient timelines  
- Structured, explainable outputs showing compliance for each bundle element  
- Clear differentiation between original and strict (tautology-free) compliance metrics  
- Fully reproducible using MIMIC-IV data with standard SQL and Python (pandas) workflow  

---

## Method Summary

The framework defines:
- **Time Zero (T₀):** Earliest of blood culture, lactate ≥2, or antibiotic administration  
- **T₀-no-abx:** Earliest of culture or lactate ≥2 (to avoid circularity)  
- **Shock Flag:** Lactate ≥4, MAP <65, or any vasopressor  
- **Fluid Indication:** Lactate ≥4 or MAP <65  
- **Timing Rules:**  
  - Antibiotics ≤1 hour if shock, else ≤3 hours  
  - Fluids (if indicated) ≤3 hours  
  - Vasopressors (if shock) ≤3 hours  
  - Culture before antibiotics (delay categorized as minor/moderate/major)  

Outputs include compliance per element and an overall bundle compliance indicator under both standard and strict lactate definitions.

---

## Usage
To reproduce results:
1. **Obtain authorized access to the MIMIC-IV database.**  
   - The MIMIC-IV dataset is maintained by the MIT Laboratory for Computational Physiology.  
   - Due to licensing restrictions, this repository **does not include any patient-level data**.  
   - Researchers must complete the required data use agreement and training through [https://physionet.org/content/mimiciv/](https://physionet.org/content/mimiciv/) to gain access.  
2. Connect to your local MIMIC-IV PostgreSQL database.  
3. Run `sepsis_compliance_audit.py` to evaluate compliance.  
4. The script will produce a structured CSV summarizing bundle compliance for each admission.

The provided logic is fully modular and can be adapted to other EHR datasets with minimal modification.

---

## License
This repository is shared for academic and research use.  
Please reference the study and acknowledge the source when reproducing or extending this work.
