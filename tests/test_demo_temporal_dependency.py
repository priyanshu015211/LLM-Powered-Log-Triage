from examples.demo_temporal_dependency import run


def test_demo_shows_propagation_across_two_dependent_services_and_multi_hop():
    report = run()
    hops = {tuple(p["dependency_path"]) for p in report["propagation_paths"]}
    assert ("database", "checkout") in hops
    assert ("checkout", "payment") in hops
    assert ("database", "checkout", "payment") in hops  # multi-hop
    # INFO health probe (event 2) must not originate a candidate
    assert all(not p["source_event"].endswith("0002") for p in report["propagation_paths"])
    onset = report["service_onset_features"]
    assert [onset[s]["onset_rank"] for s in ("database", "checkout", "payment")] == [1, 2, 3]
