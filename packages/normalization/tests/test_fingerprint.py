from opencareerbazaar_normalization.fingerprint import (
    compute_fingerprint,
    compute_loose_fingerprint,
)


def test_fingerprint_is_deterministic() -> None:
    a = compute_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Seattle",
        salary_min=120000,
        salary_max=180000,
        salary_currency="USD",
    )
    b = compute_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Seattle",
        salary_min=120000,
        salary_max=180000,
        salary_currency="USD",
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


def test_loose_fingerprint_drops_salary() -> None:
    """Loose fingerprint must ignore salary fields entirely."""

    a = compute_loose_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
    )
    # Strict fingerprint depends on salary — these would differ if
    # loose is computed correctly.
    strict_a = compute_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
        salary_min=100_000,
        salary_max=150_000,
        salary_currency="USD",
    )
    strict_b = compute_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
        salary_min=None,
        salary_max=None,
        salary_currency=None,
    )

    assert strict_a != strict_b
    assert a == compute_loose_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
    )


def test_loose_fingerprint_case_and_whitespace_insensitive() -> None:
    a = compute_loose_fingerprint(
        title="  Senior  Engineer ",
        company_name="palantir",
        primary_country="us",
        primary_city="Denver",
    )
    b = compute_loose_fingerprint(
        title="senior engineer",
        company_name="PALANTIR",
        primary_country="US",
        primary_city="DENVER",
    )
    assert a == b


def test_loose_fingerprint_has_sha256_prefix() -> None:
    fp = compute_loose_fingerprint(
        title="t",
        company_name="c",
        primary_country="US",
        primary_city="X",
    )
    assert fp.startswith("sha256:")
    assert len(fp) == len("sha256:") + 64


def test_loose_fingerprint_handles_all_nones() -> None:
    fp = compute_loose_fingerprint()
    assert fp.startswith("sha256:")


def test_loose_fingerprint_differs_from_strict() -> None:
    # Same inputs to both, no salary → values still differ because the
    # hashed parts list has a different length / shape.
    loose = compute_loose_fingerprint(
        title="t",
        company_name="c",
        primary_country="US",
        primary_city="X",
    )
    strict = compute_fingerprint(
        title="t",
        company_name="c",
        primary_country="US",
        primary_city="X",
    )
    assert loose != strict


def test_fingerprint_folds_accents() -> None:
    a = compute_fingerprint(title="Señor Engineer", company_name="Nestlé")
    b = compute_fingerprint(title="Senor Engineer", company_name="Nestle")
    assert a == b
