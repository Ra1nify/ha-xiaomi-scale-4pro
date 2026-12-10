"""Unit tests for 3-tier hybrid person identification engine."""

from conftest import load_module

const = load_module("const")
ident = load_module("identifier")
MemberProfile = ident.MemberProfile
identify_weigh_in = ident.identify_weigh_in


def test_l3_small_object_flag_and_light_weight():
    members = [MemberProfile("m1", "Alice", 165, 28, "female", profile_id=1)]
    r1 = identify_weigh_in(4.2, members, measure_status=5)
    assert r1.kind == "small_object"
    assert r1.method == "small_object_flag"

    r2 = identify_weigh_in(6.5, members, impedance_low=None)
    assert r2.kind == "small_object"
    assert r2.method == "light_weight"


def test_l1_profile_id_match():
    members = [
        MemberProfile("m1", "Alice", 165, 28, "female", profile_id=1),
        MemberProfile("m2", "Bob", 180, 30, "male", profile_id=2),
    ]
    r = identify_weigh_in(85.5, members, profile_id=2, impedance_low=455.0)
    assert r.kind == "member"
    assert r.member.member_id == "m2"
    assert r.method == "profile_id"


def test_l2_2d_biometric_separates_similar_weights_by_impedance():
    # Alice and Carol both weigh ~63kg, but have very different 50kHz impedance
    members = [
        MemberProfile(
            "alice", "Alice", 162, 29, "female", profile_id=0,
            reference_weight=63.0, reference_impedance=580.0,
        ),
        MemberProfile(
            "carol", "Carol", 174, 29, "male", profile_id=0,
            reference_weight=63.5, reference_impedance=440.0,
        ),
    ]
    r_alice = identify_weigh_in(63.2, members, profile_id=0, impedance_low=575.0)
    assert r_alice.kind == "member"
    assert r_alice.member.member_id == "alice"
    assert r_alice.method == "biometric_2d"
    assert r_alice.ambiguous is False

    r_carol = identify_weigh_in(63.2, members, profile_id=0, impedance_low=448.0)
    assert r_carol.kind == "member"
    assert r_carol.member.member_id == "carol"
    assert r_carol.method == "biometric_2d"


def test_l2_guest_threshold_protects_member_history():
    members = [
        MemberProfile(
            "m1", "Alice", 165, 28, "female", profile_id=1,
            reference_weight=55.0, reference_impedance=560.0,
        ),
    ]
    # 90kg visitor with unknown profile_id should be routed to Guest
    r = identify_weigh_in(90.0, members, profile_id=0, impedance_low=430.0)
    assert r.kind == "guest"
    assert r.method == "guest_threshold_exceeded"
