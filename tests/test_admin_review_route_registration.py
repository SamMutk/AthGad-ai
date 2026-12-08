from pathlib import Path

from flask import url_for

import app as app_module


def test_admin_review_response_endpoint_is_registered_and_builds_url():
    flask_app = app_module.app
    rules = flask_app.url_map._rules_by_endpoint.get(
        "admin_respond_to_site_review", []
    )

    assert any(
        rule.rule == "/admin/reviews/<int:review_id>/respond"
        and "POST" in rule.methods
        for rule in rules
    )

    with flask_app.test_request_context():
        assert url_for(
            "admin_respond_to_site_review", review_id=17
        ) == "/admin/reviews/17/respond"


def test_admin_reviews_template_handles_null_review_ids():
    template = Path("templates/admin/reviews.html").read_text(encoding="utf-8")

    assert "{% if review.review_id is not none %}" in template
    assert 'action="/admin/reviews/{{ review.review_id }}/respond"' in template
    assert "/respond/None" not in template
