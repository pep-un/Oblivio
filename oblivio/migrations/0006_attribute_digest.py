import hashlib
import unicodedata

from django.db import migrations, models


def fill_digests(apps, schema_editor):
    attributes = apps.get_model("oblivio", "ProfileAttribute").objects.using(schema_editor.connection.alias)
    seen = set()
    for attribute in attributes.order_by("pk").iterator():
        value = " ".join(unicodedata.normalize("NFKC", attribute.value).casefold().split())
        digest = hashlib.sha256(value.encode()).hexdigest()
        key = (attribute.profile_id, attribute.kind, digest)
        if not value or key in seen:
            raise RuntimeError(
                f"Empty or equivalent attribute at ID {attribute.pk}. Review before migrating."
            )
        seen.add(key)
        attributes.filter(pk=attribute.pk).update(value_digest=digest)


class Migration(migrations.Migration):

    dependencies = [
        ('oblivio', '0005_resource_match'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='profileattribute',
            name='unique_profile_attribute_value',
        ),
        migrations.AddField(
            model_name='profileattribute',
            name='value_digest',
            field=models.CharField(editable=False, max_length=64, null=True),
        ),
        migrations.RunPython(fill_digests, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='profileattribute',
            name='value_digest',
            field=models.CharField(editable=False, max_length=64),
        ),
        migrations.AddConstraint(
            model_name='profileattribute',
            constraint=models.UniqueConstraint(fields=('profile', 'kind', 'value_digest'), name='unique_profile_attribute_digest'),
        ),
    ]
