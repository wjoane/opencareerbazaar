from opencareerbazaar_shared.logging.redaction import redact, sanitize_text


def test_sensitive_keys_are_masked_case_insensitively():
    out = redact({"username": "jdoe", "Password": "hunter2", "API_KEY": "x"})
    assert out == {"username": "jdoe", "Password": "***", "API_KEY": "***"}


def test_non_sensitive_values_pass_through():
    assert redact({"portal": "workew", "count": 3}) == {"portal": "workew", "count": 3}


def test_returns_new_mapping():
    src = {"token": "abc"}
    out = redact(src)
    assert out == {"token": "***"}
    assert src == {"token": "abc"}


def test_compound_key_with_sensitive_segment_is_masked():
    out = redact({"s3_secret_access_key": "AKIA...", "authorization_header": "Bearer xyz"})
    assert out == {"s3_secret_access_key": "***", "authorization_header": "***"}


def test_hyphenated_and_dotted_compound_keys_are_masked():
    out = redact({"x-auth-token": "abc", "db.password.hash": "hashed"})
    assert out == {"x-auth-token": "***", "db.password.hash": "***"}


def test_nested_mapping_sensitive_keys_are_masked():
    out = redact({"config": {"host": "localhost", "password": "s3cr3t"}, "portal": "workew"})
    assert out == {"config": {"host": "localhost", "password": "***"}, "portal": "workew"}


def test_deeply_nested_mapping_is_fully_redacted():
    out = redact({"outer": {"inner": {"token": "t", "count": 3}}})
    assert out == {"outer": {"inner": {"token": "***", "count": 3}}}


def test_list_of_mappings_is_recursively_redacted():
    out = redact({"items": [{"authorization": "Bearer abc", "portal": "workew"}]})
    assert out == {"items": [{"authorization": "***", "portal": "workew"}]}


def test_tuple_of_mappings_is_recursively_redacted():
    out = redact({"pair": ({"token": "x"}, {"count": 1})})
    assert out["pair"] == ({"token": "***"}, {"count": 1})


def test_string_value_under_benign_key_is_sanitized():
    out = redact({"url": "https://api.example.com/v1?token=abc123&page=1"})
    assert "abc123" not in out["url"]
    assert "token=***" in out["url"]
    assert "page=1" in out["url"]


def test_string_value_with_bearer_under_benign_key_is_sanitized():
    out = redact({"detail": "auth failed: Bearer eyJhbGci.payload.sig"})
    assert "eyJhbGci" not in out["detail"]
    assert "Bearer ***" in out["detail"]


def test_sanitize_text_kv_query_string():
    result = sanitize_text("upstream error: token=abc&password=hunter2")
    assert "abc" not in result
    assert "hunter2" not in result
    assert "token=***" in result
    assert "password=***" in result


def test_sanitize_text_bearer_token():
    result = sanitize_text("HTTP 401: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig")
    assert "eyJhbGciOiJIUzI1NiJ9" not in result
    assert "Bearer ***" in result


def test_sanitize_text_colon_separator():
    assert "hunter2" not in sanitize_text("auth failed: password:hunter2")


def test_sanitize_text_case_insensitive():
    result = sanitize_text("Token=MySecretValue other=fine")
    assert "MySecretValue" not in result
    assert "other=fine" in result


def test_sanitize_text_passes_through_clean_text():
    msg = "scrape failed: connection refused by host"
    assert sanitize_text(msg) == msg


def test_sanitize_text_compound_underscore_key():
    result = sanitize_text("upload failed: s3_secret_access_key=AKIA1234")
    assert "AKIA1234" not in result
    assert "s3_secret_access_key=***" in result


def test_sanitize_text_hyphenated_key():
    result = sanitize_text("config: api-key=s3cr3t&page=1")
    assert "s3cr3t" not in result
    assert "api-key=***" in result
    assert "page=1" in result


def test_sanitize_text_private_hyphenated_key():
    result = sanitize_text("private-key=BEGIN_PRIVATE")
    assert "BEGIN_PRIVATE" not in result
    assert "private-key=***" in result


def test_sanitize_text_spaced_equals_separator():
    result = sanitize_text("password = hunter2")
    assert "hunter2" not in result
    assert "password = ***" in result


def test_sanitize_text_spaced_colon_separator():
    result = sanitize_text("password: hunter2")
    assert "hunter2" not in result
    assert "password: ***" in result


def test_sanitize_text_compound_underscore_colon_key():
    result = sanitize_text("s3_secret_access_key: AKIA1234")
    assert "AKIA1234" not in result
    assert "s3_secret_access_key: ***" in result


def test_sanitize_text_hyphenated_api_key_colon():
    result = sanitize_text("config: api-key: s3cr3t")
    assert "s3cr3t" not in result
    assert "api-key: ***" in result


def test_sanitize_text_private_hyphenated_key_colon():
    result = sanitize_text("private-key: BEGIN_PRIVATE")
    assert "BEGIN_PRIVATE" not in result
    assert "private-key: ***" in result


def test_sanitize_text_colon_compound_does_not_consume_prose():
    result = sanitize_text("auth failed: password:hunter2")
    assert "hunter2" not in result
    assert "password:***" in result


def test_non_string_keys_in_nested_mapping_do_not_crash():
    out = redact({"nested": {1: "one", "host": "localhost"}})
    assert out["nested"][1] == "one"
    assert out["nested"]["host"] == "localhost"
