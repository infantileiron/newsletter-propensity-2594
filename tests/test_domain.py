from unittest import TestCase

from app.domain.contracts import POLICY, Q, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


C = {'actor':'demo-viewer', 'role':'viewer', 'revision':1, 'generation':1}
PAY = {'receipt':'PMT-1','edition':'ED-B','reader':'R-2','market':'north','day':47,'state':'paid','settlement':'SET-51'}


def merge(rows, change):
    mapping = {row['id']: row for row in rows}
    mapping.update((row['id'], row) for row in change['changes'])
    return list(mapping.values())


class NewsletterTests(TestCase):
    def test_pending_trial_does_not_enter_mature_denominator(self):
        result = evaluate(Q, RECORDS, POLICY, C)['items'][1]
        self.assertEqual(result['calibration']['awaiting_maturity'], 1)
        self.assertEqual(result['calibration']['mature_exposure_readers'], 2)

    def test_accepted_settlement_changes_recommendation_order(self):
        recorded = apply('reconcile_payment', PAY, RECORDS, POLICY, C)
        result = evaluate(Q, merge(RECORDS, recorded), POLICY, C)['items'][0]
        self.assertEqual(result['id'], 'ED-B')
        self.assertEqual(result['calibration']['mature_paid_readers'], 1)

    def test_attribution_uses_latest_click_before_payment_in_same_market(self):
        touches = [*RECORDS, dict(RECORDS[4], id='TOUCH-NEW', clicked=45),
                   dict(RECORDS[4], id='TOUCH-OTHER', clicked=46, market='south'),
                   dict(RECORDS[4], id='TOUCH-FUTURE', clicked=48)]
        result = apply('reconcile_payment', PAY, touches, POLICY, C)
        self.assertEqual(result['response']['attributed_touch'], 'TOUCH-NEW')

    def test_duplicate_settlement_does_not_change_totals(self):
        rows = merge(RECORDS, apply('reconcile_payment', PAY, RECORDS, POLICY, C))
        with self.assertRaisesRegex(ValueError, '凭证已经'):
            apply('reconcile_payment', dict(PAY, receipt='PMT-2'), rows, POLICY, C)

    def test_refund_only_changes_day_on_or_after_refund(self):
        rows = merge(RECORDS, apply('reconcile_payment', PAY, RECORDS, POLICY, C))
        refund = apply('reconcile_payment', dict(PAY, state='refund', day=54), rows, POLICY, C)
        rows = merge(rows, refund)
        self.assertEqual(evaluate(dict(Q, day=53), rows, POLICY, C)['items'][0]['id'], 'ED-B')
        self.assertEqual(evaluate(Q, rows, POLICY, C)['items'][0]['id'], 'ED-A')

    def test_duplicated_exposure_deduplicates_reader_under_same_edition(self):
        duplicated = dict(RECORDS[4], id='TOUCH-NEW', clicked=44)
        result = evaluate(Q, [*RECORDS, duplicated], POLICY, C)['items'][1]
        self.assertEqual(result['calibration']['mature_trial_readers'], 1)

    def test_payment_after_measurement_window_rejected(self):
        with self.assertRaisesRegex(ValueError, '观察窗'):
            apply('reconcile_payment', dict(PAY, day=49), RECORDS, POLICY, C)

    def test_boolean_budget_rejected_and_consent_required(self):
        with self.assertRaises(ValueError):
            evaluate(dict(Q, budget_cents=True), RECORDS, POLICY, C)
        with self.assertRaisesRegex(ValueError, '同意'):
            apply('log_trial', {'edition':'ED-B','market':'north','touch':'TOUCH-NEW'}, RECORDS, POLICY, C)
