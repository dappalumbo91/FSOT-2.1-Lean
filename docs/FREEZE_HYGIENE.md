# Freeze hygiene

These notes sit beside the freeze files. Most of the files they describe were not edited after they were written. The exception is `predictions/toe_prereg_freeze.json`: commit `0e4e65c8` (2026-09-09) rewrote the `TOE-PREREG-20260806` record in that file in place as `TOE-PREREG-20260909`. The Kaggle copies preserve `TOE-PREREG-20260806` (see "Two mapping freezes").

## Ledger A hash

`predictions/LEDGER_A_FREEZE.yaml` had a generated-at comment of 2026-09-14T22:02:50.487368+00:00 and no hash. The yaml is unchanged. `predictions/LEDGER_A_FREEZE_SHA256.json` records SHA-256 `2ebfc79ec18aca0ac39ecf2481a49d8286ef113d60bee3fc3541c7a13ac49455` of those bytes, taken at 2026-10-02T05:13:52.095679+00:00. The header pin inside the yaml is AEB2AD.

## Two mapping freezes

`predictions/toe_prereg_freeze.json` (`TOE-PREREG-20260909`, frozen 2026-09-09T16:11:09.786611+00:00) is the sector preregistration hashed against pin D1D38A. Commit `0e4e65c8` (2026-09-09) rewrote the earlier `TOE-PREREG-20260806` record in this file in place, changing the freeze_id, frozen_at, five file pins and bundle_sha256; the 14 sector predictions are unchanged. The Kaggle copies `kaggle/fsot-prediction-monitor/dataset/toe_prereg_freeze.json` and `kaggle/fsot-prediction-monitor/kernel/toe_prereg_freeze.json` preserve `TOE-PREREG-20260806`.

`predictions/domain_freezes/AEB2AD_mapping.json` is a new freeze of the current core and extension mapping (407 domains) at live pin AEB2AD. `mapping_sha256` is `a2161f46bf7e805b7097d86732065988be42648bff33bf675ad9525f55f7b26b`, authority SHA-256 `aeb2adad6e80f487772c5df90a2e3dda71624ab831a6a83b94ab471ac9aac170`, frozen at 2026-10-02T05:13:52.330636+00:00. Both freezes stay.

New freezes are written by `scripts/freeze_domain.py`. A second run refuses to overwrite.

`scripts/evidence_tiers.py` reads that mapping file as one dated freeze per domain. The 407 domains move from exploratory to frozen pending. The 14 sector predictions in the untouched preregistration were already frozen pending, so the domain table is 421 frozen pending and 0 confirmed. Record counts are unchanged: exploratory 359,782, frozen pending 0, confirmed held-out 0, structural/identity 140,100. Confirmed held-out stays the accuracy claim. No data release dated after 2026-10-02 is recorded, so nothing promotes.

## Preregistration date

`predictions/preregistered_predictions_manifest.yaml` says `registered_at: 2026-07-10`. That claim is left as written.

Git history does not show the file on that day. The first commit that adds it is `dfebff1c305a8a205325e6edbefbe56839ce7eb7` on 2026-08-01T14:54:57-04:00, at `data/preregistered_predictions_manifest.yaml` (and a copy under `data/publication/zenodo_deposit_v1/files/data/`). Commit `7f29b189fb50c5c23b4fbe7afda95f4e4320bd3d` on 2026-08-06T09:25:17-04:00 moves it to `predictions/preregistered_predictions_manifest.yaml`.

No email and no timestamped upload earlier than that git add were found in this repository. Copies of the same `2026-07-10` string in the Kaggle pack and in `results/literature/2026-08-17_crossref.json` repeat the manifest. They are not a separate clock. The date with evidence is the git add, 2026-08-01.

## Two values of w_a

`predictions/toe_prereg_freeze.json` sector `PRED-wa` is **-1.018**. That is the D1D38A preregistered sector prediction. It stays.

`predictions/LEDGER_A_FREEZE.yaml` row `Dark_energy_wa` is **-0.808109771581081** (anchor -0.8081, expression `-gamma*e*phi/pi`). That is the Ledger A closed form under the yaml's AEB2AD header.

They are different objects. The current live closed form is the Ledger A value on pin AEB2AD. The preregistration is the older sector prediction and is not rewritten to match it.

## Freeze rule (approved by Damian Dec 9, 2026)

A sector preregistration freeze may only be made when it is better than the newest freeze. Better means a strictly lower total miss: the sum of z squared over all predictions that carry a z. Exactly equal totals are not better. This rule was approved by Damian Dec 9, 2026. A same-day suffix for the freeze id was declined.

- **Which z.** The z is the repo's own per-observable z, `sigma_equivalent` in `data/contested_observables_closure.json` (`scientific_measurement_lib.sigma_equivalent`: effective error percent divided by reference uncertainty percent). No new z is defined. Observables whose `sigma_equivalent` is null carry no z and are listed in `without_z`.
- **Stored in each new record.** `total_miss` holds `sum_z2`, `prediction_count` (predictions with a z), `observable_count`, `z_values`, `without_z`, the z source and its LF hash.
- **Gate.** `freeze_prereg()` in `scripts/build_toe_gap_closure.py` compares the new total with the newest record's. If the new total is not strictly lower, it prints the refusal with both totals, writes nothing, and the rest of the script keeps running. If the newest record's total cannot be established, it refuses and says so. A new freeze with no prediction that carries a z is refused. When the sets of predictions with a z differ, the totals are still compared as they are and the difference is printed.
- **Older records.** `TOE-PREREG-20260806`, `TOE-PREREG-20260909` and `TOE-PREREG-20261209` do not store `total_miss`, and they were not edited. The gate recomputes an older record's total from its pinned `data/contested_observables_closure.json` only when the working tree file reproduces the pinned hash (raw, LF or CRLF form). `20260806` reproduces (git blob `2f7a903d`). The pin shared by `20260909` and `20261209` (`54c876c1...`) matches no git blob, so their total is not reproducible. Every committed version of that file from `2f7a903d` onward has the same z values.
- **Totals.** Computed from those committed versions: sum z squared = 1.14426006 over 6 predictions with a z, out of 14 observables. The 6 are H0_Planck_CMB 0.2403, m_H 0.2934, r_c 0.0204, sigma_8 0.004, tau_reion 0.0005, w_a 1.0. The other 8 observables carry no z: H0_tension_SH0ES_vs_Planck, H0_tension_Carnegie_vs_Planck, S8_tension_Planck_vs_DES_Y3, Lithium_problem_factor, FRB_DM_excess_vs_IGM, N_eff, Omega_Lambda, D_H_ratio.
- **One record per id.** Each record is written to `predictions/toe_prereg_freeze_<id>.json` by exclusive create. If that file exists, nothing is written.
- **Readers.** `scripts/prediction_paths.py` has `newest_prereg_freeze_path()`, which picks the newest `predictions/toe_prereg_freeze_*.json` by id and falls back to `predictions/toe_prereg_freeze.json`. `evidence_tiers.py`, `held_out_prereg_report.py`, `run_prediction_monitor.py`, `build_contested_future_observation_ledger.py` and the `TOE_PREREG_FREEZE` constant in `prediction_paths.py` use it. `predictions/toe_prereg_freeze.json` stays in place as the `TOE-PREREG-20260909` record.
