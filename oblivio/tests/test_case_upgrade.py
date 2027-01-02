from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class CaseUpgradeTests(TransactionTestCase):
    def test_existing_matches_remain_unassigned(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [("oblivio", "0005_resource_match")]
        executor.migrate(previous)
        try:
            apps = executor.loader.project_state(previous).apps
            user = apps.get_model("oblivio", "User").objects.create(username="upgrade")
            profile = apps.get_model("oblivio", "Profile").objects.create(
                owner=user, display_name="Upgrade"
            )
            resource = apps.get_model("oblivio", "Resource").objects.create(
                profile=profile, url="https://upgrade.example/"
            )
            attribute = apps.get_model("oblivio", "ProfileAttribute").objects.create(
                profile=profile, kind="alias", value="sample"
            )
            match = apps.get_model("oblivio", "Match").objects.create(
                resource=resource, attribute=attribute, notes="keep"
            )
        finally:
            MigrationExecutor(connection).migrate(latest)
        current = executor.loader.project_state(latest).apps
        restored = current.get_model("oblivio", "Match").objects.get(pk=match.pk)
        self.assertIsNone(restored.case_id)
        self.assertEqual(restored.notes, "keep")
        self.assertEqual(restored.attribute_id, attribute.pk)
        self.assertEqual(restored.resource_id, resource.pk)
        self.assertEqual(restored.attribute.value, "sample")
        self.assertEqual(len(restored.attribute.value_digest), 64)
