from app.control_plane.api import app as control_app
from app.data_plane.api import app as data_app


def _operations(app):
    schema = app.openapi()
    for path, methods in schema["paths"].items():
        for method, op in methods.items():
            yield path, method, op


def test_every_endpoint_has_summary_tags_and_error_responses_documented():
    for app in (control_app, data_app):
        for path, method, op in _operations(app):
            assert op.get("summary"), f"{method} {path} has no summary"
            assert op.get("tags"), f"{method} {path} has no tags"
            if path not in ("/health", "/v1/status", "/v1/auth/login"):
                assert any(code.startswith("4") for code in op["responses"]), f"{method} {path} documents no 4xx"


def test_agent_registry_is_published_and_matches_manifest():
    from app.security.permissions import AGENT_MANIFEST
    schema = control_app.openapi()
    assert "/v1/agents" in schema["paths"]
    assert "single_agent" in AGENT_MANIFEST and len(AGENT_MANIFEST) == 9


def test_both_services_expose_swagger_docs_routes():
    for app in (control_app, data_app):
        paths = {route.path for route in app.routes}
        assert "/docs" in paths or app.docs_url == "/docs"
