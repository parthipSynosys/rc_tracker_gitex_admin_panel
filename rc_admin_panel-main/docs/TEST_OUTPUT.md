# Test output

Run on 2026-12-07 15:56 — Windows 11, Python 3.14.7, Node v24.18.0

## Backend (pytest)
```
collecting ... collected 44 items
tests/test_identity.py::test_uae_forms_are_the_same_player[050 123 4567] PASSED [  2%]
tests/test_identity.py::test_uae_forms_are_the_same_player[+971501234567] PASSED [  4%]
tests/test_identity.py::test_uae_forms_are_the_same_player[971501234567] PASSED [  6%]
tests/test_identity.py::test_uae_forms_are_the_same_player[00971501234567] PASSED [  9%]
tests/test_identity.py::test_uae_forms_are_the_same_player[+971 50 123 4567] PASSED [ 11%]
tests/test_identity.py::test_uae_forms_are_the_same_player[0501234567] PASSED [ 13%]
tests/test_identity.py::test_uae_forms_are_the_same_player[(050) 123-4567] PASSED [ 15%]
tests/test_identity.py::test_invalid_phones[] PASSED                     [ 18%]
tests/test_identity.py::test_invalid_phones[123] PASSED                  [ 20%]
tests/test_identity.py::test_invalid_phones[abc] PASSED                  [ 22%]
tests/test_identity.py::test_invalid_phones[050 123] PASSED              [ 25%]
tests/test_identity.py::test_invalid_phones[+971 12] PASSED              [ 27%]
tests/test_identity.py::test_invalid_phones[0501234567890123] PASSED     [ 29%]
tests/test_identity.py::test_invalid_phones[050-123-4567x] PASSED        [ 31%]
tests/test_identity.py::test_foreign_number_with_plus_is_kept PASSED     [ 34%]
tests/test_identity.py::test_mask_phone PASSED                           [ 36%]
tests/test_identity.py::test_names PASSED                                [ 38%]
tests/test_identity.py::test_display_name PASSED                         [ 40%]
tests/test_leaderboard.py::test_leaderboard_ties_and_nulls PASSED        [ 43%]
tests/test_migrations.py::test_alembic_upgrade_creates_schema PASSED     [ 45%]
tests/test_security_admin.py::test_device_key_required PASSED            [ 47%]
tests/test_security_admin.py::test_empty_device_key_rejects_everything PASSED [ 50%]
tests/test_security_admin.py::test_admin_roles PASSED                    [ 52%]
tests/test_security_admin.py::test_settings_validation PASSED            [ 54%]
tests/test_security_admin.py::test_csv_export_has_category_columns PASSED [ 56%]
tests/test_security_admin.py::test_delete_player_removes_personal_data PASSED [ 59%]
tests/test_security_admin.py::test_spa_and_api_404 PASSED                [ 61%]
tests/test_sessions.py::test_full_flow_and_contract_command PASSED       [ 63%]
tests/test_sessions.py::test_three_attempt_limit_and_every_score_stored PASSED [ 65%]
tests/test_sessions.py::test_check_never_returns_name PASSED             [ 68%]
tests/test_sessions.py::test_extra_attempt_granted_by_admin PASSED       [ 70%]
tests/test_sessions.py::test_concurrent_submits_one_201_one_409 PASSED   [ 72%]
tests/test_sessions.py::test_concurrent_submits_same_phone PASSED        [ 75%]
tests/test_sessions.py::test_second_submit_while_running_gets_track_busy PASSED [ 77%]
tests/test_sessions.py::test_ack_timeout_is_503_and_attempt_not_used PASSED [ 79%]
tests/test_sessions.py::test_device_rejects_busy_attempt_not_used PASSED [ 81%]
tests/test_sessions.py::test_duplicate_result_not_double_stored PASSED   [ 84%]
tests/test_sessions.py::test_result_stored_verbatim_with_null_total PASSED [ 86%]
tests/test_sessions.py::test_unknown_session_ids_never_500 PASSED        [ 88%]
tests/test_sessions.py::test_kiosk_closed_and_device_offline PASSED      [ 90%]
tests/test_sessions.py::test_validation_codes PASSED                     [ 93%]
tests/test_sessions.py::test_abandoned_session_closes_without_score PASSED [ 95%]
tests/test_sessions.py::test_rate_limit PASSED                           [ 97%]
tests/test_ws.py::test_live_feed_pushes_status_and_admin_feed_needs_token PASSED [100%]
============================= 44 passed in 8.08s ==============================
```

## Frontend unit (Vitest)
```
 RUN  v5.1.2 C:/Users/Hp/Desktop/gameWeb/driver-test-web/frontend
 ✓ src/kiosk/Countdown.test.tsx > Countdown > counts 6 -> 1 -> GO! and calls onDone once 32ms
 ✓ src/kiosk/Countdown.test.tsx > Countdown > is corrected by countdown_left from the device 4ms
 ✓ src/kiosk/Countdown.test.tsx > Countdown > ignores corrections that agree with the local clock 2ms
 ✓ src/kiosk/Countdown.test.tsx > Countdown > jumps to GO! when the device reports RUNNING 3ms
 ✓ src/kiosk/RegisterForm.test.tsx > RegisterForm > validates names and phones locally 4ms
 ✓ src/kiosk/RegisterForm.test.tsx > RegisterForm > shows chances left and only enables Submit when everything is valid 476ms
 ✓ src/kiosk/RegisterForm.test.tsx > RegisterForm > disables Submit when no chances are left 427ms
 ✓ src/kiosk/RegisterForm.test.tsx > RegisterForm > shows a friendly message for each error code 500ms
 ✓ src/kiosk/RegisterForm.test.tsx > RegisterForm > shows a phone error from the server 263ms
 ✓ src/kiosk/RegisterForm.test.tsx > RegisterForm > submits name + phone + consent and reports the started session 576ms
 Test Files  2 passed (2)
      Tests  10 passed (10)
   Start at  15:56:32
   Duration  3.71s (tests 49%, environment 38%, setup 9%, import 2%, transform 1%)
```

## Kiosk e2e (Playwright, real backend + device simulator)
```
Running 1 test using 1 worker
  ok 1 e2e\kiosk.spec.ts:3:1 › kiosk: register -> countdown -> live -> result -> leaderboard (device simulator) (13.2s)
  1 passed (16.3s)
```
