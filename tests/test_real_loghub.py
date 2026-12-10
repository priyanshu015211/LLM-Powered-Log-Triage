"""Real-data tests. Parser tests use verbatim LogHub lines; dataset tests skip if files are absent."""
from pathlib import Path

import pytest

from src.datasets.loghub_parsers import ingest_loghub

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "real_loghub"

OS_API = ('nova-api.log.1.2017-05-16_13:53:08 2017-05-16 00:00:00.008 25746 INFO nova.osapi_compute.wsgi.server '
          '[req-38101a0b-2096-447d-96ea-a692162415ae 113d3a99c3da401fbd62cc2caa5b96d2 '
          '54fadb412c4e40cdbaed9335e4c35a9e - - -] 10.11.10.1 "GET /v2/x/servers/detail HTTP/1.1" status: 200 len: 1893 time: 0.2477829')
OS_WARN = ('nova-compute.log.1.2017-05-16_13:55:31 2017-05-16 00:00:20.345 2931 WARNING nova.virt.libvirt.imagecache '
           '[req-addc1839-2ed5-4778-b57e-5854eb7b8b09 - - - - -] Unknown base file: /var/lib/nova/instances/_base/a489c868')
SYS_SSH = "Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure; logname= uid=0 euid=0 tty=NODEVssh ruser= rhost=218.188.2.4 "
SYS_BAD = "Jun 19 04:09:11 combo syslogd 1.4.1: restart."


def ingest(tmp_path, kind, lines):
    f = tmp_path / "x.log"
    f.write_text("\r\n".join(lines) + "\r\n")
    return ingest_loghub(f, kind)


def test_openstack_real_lines_service_is_file_prefix_with_request_id(tmp_path):
    r = ingest(tmp_path, "openstack", [OS_API, OS_WARN])
    a, w = (e.to_record() for e in r.events)
    assert (a["service"], a["severity"], a["timestamp_iso"]) == ("nova-api", "INFO", "2017-05-16T00:00:00.008000+00:00")
    assert a["attributes"]["request_id"] == "req-38101a0b-2096-447d-96ea-a692162415ae"
    assert (w["service"], w["severity"]) == ("nova-compute", "WARN")
    assert a["timestamp_tz_assumed"] is True
    assert r.accounting_ok() and not r.failures


def test_linux_syslog_with_parenthesised_tag_parses_without_inventing_severity(tmp_path):
    r = ingest(tmp_path, "linux_syslog", [SYS_SSH])
    e = r.events[0].to_record()
    assert e["service"] == "sshd" and e["severity"] is None
    assert e["timestamp_iso"] == "2005-06-14T15:16:01+00:00"
    assert "year_assumed" in e["parse_warnings"] and e["attributes"]["sub"] == "pam_unix"


def test_unparseable_real_line_is_reported_not_forced(tmp_path):
    r = ingest(tmp_path, "linux_syslog", [SYS_SSH, SYS_BAD])
    assert len(r.events) == 1 and len(r.failures) == 1 and r.failures[0].reason == "no_match"
    assert r.accounting_ok()


def test_event_ids_are_stable_across_runs(tmp_path):
    ids = lambda: [e.event_id for e in ingest(tmp_path, "openstack", [OS_API, OS_WARN]).events]
    assert ids() == ids()


def test_unknown_kind_rejected(tmp_path):
    (tmp_path / "x.log").write_text("x\n")
    with pytest.raises(ValueError):
        ingest_loghub(tmp_path / "x.log", "nope")


needs_data = pytest.mark.skipif(not (DATA / "OpenStack_2k.log").exists() or not (DATA / "Linux_2k.log").exists(),
                                reason="real LogHub samples not downloaded")


@needs_data
def test_real_openstack_sample_end_to_end():
    from examples.run_real_loghub import run
    rep = run("openstack")
    assert rep["sha256_matches_pinned"] and rep["ingest"]["accounting_ok"]
    assert (rep["ingest"]["events"], rep["ingest"]["failures"]) == (2000, 0)
    assert rep["data_quality"]["services"] == ["nova-api", "nova-compute", "nova-scheduler"]
    assert [(d["consumer"], d["provider"], d["observation_count"]) for d in rep["dependencies"]] == [("nova-api", "nova-compute", 43)]
    # Documented negative result: every WARN is in the provider, none in the consumer.
    assert rep["counts"]["propagation_paths"] == 0
    assert list(rep["service_onset_features"]) == ["nova-compute"]


@needs_data
def test_real_linux_sample_quality_and_no_fabricated_paths():
    from examples.run_real_loghub import run
    rep = run("linux")
    assert rep["sha256_matches_pinned"] and rep["ingest"]["accounting_ok"]
    assert rep["ingest"]["events"] + rep["ingest"]["failures"] == 2000
    assert rep["data_quality"]["missing_severity"] == rep["ingest"]["events"]
    assert rep["dependencies"] == [] and rep["counts"]["propagation_paths"] == 0
