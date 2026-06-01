def test_package_imports() -> None:
    import jobfitengine_shared

    assert jobfitengine_shared.__all__ == []
