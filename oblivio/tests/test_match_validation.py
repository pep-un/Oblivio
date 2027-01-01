from itertools import product

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.utils import timezone

from oblivio.models import Match


class MatchValidationTests(SimpleTestCase):
    def test_manual_transition_matrix(self):
        status = Match.ValidationStatus
        now = timezone.now()
        for before, after in product(status.values, repeat=2):
            with self.subTest(before=before, after=after):
                removed = now if before == status.CONFIRMED_POSITIVE else None
                validated = None if before == status.DISCOVERED else now
                match = Match(validation_status=before, validation_at=validated, resolved_at=removed)
                self.assertEqual(match.apply_validation(after), before != after)
                self.assertEqual(match.validation_status, after)
                self.assertEqual(match.resolved_at, removed if before == after else None)
                if before == after or after == status.DISCOVERED:
                    self.assertEqual(match.validation_at, validated if before == after else None)
                else:
                    self.assertGreaterEqual(match.validation_at, now)

    def test_identity_change_clears_previous_resolution_even_if_same_status(self):
        match = Match(
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            validation_at=timezone.now(), resolved_at=timezone.now(),
        )
        changed = match.apply_validation(Match.ValidationStatus.CONFIRMED_POSITIVE, identity_changed=True)
        self.assertTrue(changed)
        self.assertIsNone(match.resolved_at)

    def test_invalid_status_is_rejected(self):
        match = Match()
        with self.assertRaises(ValidationError):
            match.apply_validation("removed")
        self.assertEqual(match.validation_status, Match.ValidationStatus.DISCOVERED)
