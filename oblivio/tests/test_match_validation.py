from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.utils import timezone

from oblivio.models import Match
from oblivio.services import apply_match_validation


class MatchValidationTests(SimpleTestCase):
    def test_manual_transition_matrix(self):
        for before in Match.ValidationStatus.values:
            for after in Match.ValidationStatus.values:
                with self.subTest(before=before, after=after):
                    now = timezone.now()
                    match = Match(
                        validation_status=before,
                        validation_at=now if before != Match.ValidationStatus.DISCOVERED else None,
                        resolved_at=now if before == Match.ValidationStatus.CONFIRMED_POSITIVE else None,
                    )
                    fields = apply_match_validation(match, after)
                    self.assertEqual(match.validation_status, after)
                    if before == after:
                        self.assertEqual(fields, set())
                        self.assertEqual(match.resolved_at, now if before == Match.ValidationStatus.CONFIRMED_POSITIVE else None)
                    else:
                        self.assertIn("validation_status", fields)
                        self.assertIsNone(match.resolved_at)
                        if after == Match.ValidationStatus.DISCOVERED:
                            self.assertIsNone(match.validation_at)
                        else:
                            self.assertGreaterEqual(match.validation_at, now)

    def test_identity_change_clears_previous_resolution_even_if_same_status(self):
        match = Match(
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            validation_at=timezone.now(), resolved_at=timezone.now(),
        )
        fields = apply_match_validation(match, Match.ValidationStatus.CONFIRMED_POSITIVE, identity_changed=True)
        self.assertIn("resolved_at", fields)
        self.assertIsNone(match.resolved_at)

    def test_invalid_status_is_rejected(self):
        match = Match()
        with self.assertRaises(ValidationError):
            apply_match_validation(match, "removed")
        self.assertEqual(match.validation_status, Match.ValidationStatus.DISCOVERED)
