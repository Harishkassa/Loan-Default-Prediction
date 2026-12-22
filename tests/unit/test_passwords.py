from loan_default.services.passwords import hash_password, verify_password


def test_only_the_right_password_matches():
    saved = hash_password("made-up password")
    assert "made-up" not in saved
    assert verify_password("made-up password", saved)
    assert not verify_password("other password", saved)
    assert not verify_password("made-up password", "not a hash")


def test_same_password_gives_different_hashes():
    assert hash_password("made-up password") != hash_password("made-up password")
