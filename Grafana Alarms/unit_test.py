# test_boto_3_alarm.py
import types
import pytest
import boto_3_alarm as alarm


def test_build_query_contains_expected_parts():
    q = alarm.build_query(alarm.ERROR_REGEX)

    assert "fields @timestamp, @logStream, @message" in q
    assert "| sort @timestamp desc" in q
    assert "| limit 200" in q
    assert f"| filter @message like /{alarm.ERROR_REGEX}/" in q
    assert q == q.strip()


class FakeLogsClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get_query_results(self, queryId):
        self.calls.append(queryId)
        return self.responses.pop(0)


def test_wait_for_query_to_finish_complete(monkeypatch):
    fake = FakeLogsClient(
        [{"status": "Complete", "results": [[{"field": "@message", "value": "error"}]]}]
    )

    monkeypatch.setattr(alarm.time, "sleep", lambda _: None)

    result = alarm.wait_for_query_to_finish(fake, "qid")
    assert result == [[{"field": "@message", "value": "error"}]]


@pytest.mark.parametrize("status", ["Failed", "Cancelled", "Timeout"])
def test_wait_for_query_to_finish_failure(status, monkeypatch):
    fake = FakeLogsClient([{"status": status}])
    monkeypatch.setattr(alarm.time, "sleep", lambda _: None)

    result = alarm.wait_for_query_to_finish(fake, "qid")
    assert result is None


def test_wait_for_query_to_finish_polls(monkeypatch):
    fake = FakeLogsClient(
        [
            {"status": "Running"},
            {"status": "Scheduled"},
            {"status": "Complete", "results": []},
        ]
    )

    sleeps = []
    monkeypatch.setattr(alarm.time, "sleep", lambda s: sleeps.append(s))

    result = alarm.wait_for_query_to_finish(fake, "qid")

    assert result == []
    assert sleeps == [1, 1]


class FakeBotoLogsClient:
    def start_query(self, **kwargs):
        return {"queryId": "qid"}


def run_main(monkeypatch, argv, wait_results):
    monkeypatch.setattr(alarm.boto3, "client", lambda _: FakeBotoLogsClient())
    monkeypatch.setattr(alarm, "wait_for_query_to_finish", lambda *_: wait_results)
    monkeypatch.setattr(alarm.time, "time", lambda: 1_700_000_000)

    import sys
    monkeypatch.setattr(sys, "argv", argv)

    return alarm.main()


def test_main_returns_1_on_query_failure(monkeypatch):
    rc = run_main(
        monkeypatch,
        ["boto_3_alarm.py", "--log-group", "test-group"],
        wait_results=None,
    )
    assert rc == 1


def test_main_returns_2_when_matches_found(monkeypatch, capsys):
    rc = run_main(
        monkeypatch,
        ["boto_3_alarm.py", "--log-group", "test-group"],
        wait_results=[
            [
                {"field": "@timestamp", "value": "ts"},
                {"field": "@logStream", "value": "stream"},
                {"field": "@message", "value": "ERROR boom\nline2"},
            ]
        ],
    )

    assert rc == 2
    out = capsys.readouterr().out
    assert "Matches found: 1" in out
    assert "ERROR boom\\nline2" in out


def test_main_returns_0_when_no_matches(monkeypatch):
    rc = run_main(
        monkeypatch,
        ["boto_3_alarm.py", "--log-group", "test-group"],
        wait_results=[],
    )
    assert rc == 0
