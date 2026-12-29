from __future__ import annotations

import pytest

from OpportunityEngine.query_safety import sanitize_searxng_query


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("!ddg Databricks migration", "Databricks migration"),
        ("site:linkedin.com/company !goc Databricks partner", "site:linkedin.com/company Databricks partner"),
        ("!general !bi !br buyer intent", "buyer intent"),
        ("!!google Databricks RFP", "Databricks RFP"),
        ("Databricks !ddg, migration", "Databricks, migration"),
        ("  Databricks   migration  ", "Databricks migration"),
    ],
)
def test_sanitizer_removes_only_standalone_bang_directives(value, expected):
    assert sanitize_searxng_query(value) == expected


def test_sanitizer_returns_empty_for_queries_containing_only_bang_directives():
    assert sanitize_searxng_query("!ddg !!google") == ""
