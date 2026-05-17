from jobfitengine_normalization.fingerprint import compute_fingerprint


def test_fingerprint_is_deterministic() -> None:
    a = compute_fingerprint(
        title="Senior Engineer", company_name="Palantir",
        primary_country="US", primary_city="Seattle",
        salary_min=120000, salary_max=180000, salary_currency="USD",
    )
    b = compute_fingerprint(
        title="Senior Engineer", company_name="Palantir",
        primary_country="US", primary_city="Seattle",
        salary_min=120000, salary_max=180000, salary_currency="USD",
    )
    assert a == b
    assert a.startswith("sha256:")


def test_fingerprint_changes_with_inputs() -> None:
    a = compute_fingerprint(title="A", company_name="X")
    b = compute_fingerprint(title="B", company_name="X")
    assert a != b


def test_fingerprint_normalizes_case_and_whitespace() -> None:
    a = compute_fingerprint(title="Senior Engineer", company_name="Palantir")
    b = compute_fingerprint(title="  senior   engineer  ", company_name="PALANTIR")
    assert a == b
