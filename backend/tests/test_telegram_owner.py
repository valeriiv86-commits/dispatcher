from app.telegram_owner import open_db, offset, process_update

OWNER = 1001


def message(uid, text, sender=OWNER, chat=OWNER, kind="private", **extra):
    return {"update_id": uid, "message": {
        "from": {"id": sender, "is_bot": False},
        "chat": {"id": chat, "type": kind},
        "text": text, **extra}}


def test_only_owner(tmp_path):
    db = open_db(tmp_path / "test.db")
    assert process_update(db, OWNER, message(1, "/task чужой", sender=2002)) is None
    assert process_update(db, OWNER, message(2, "/task группа", kind="group")) is None
    assert process_update(db, OWNER, message(3, "/task пересылка", forward_origin={"type": "user"})) is None
    assert process_update(db, OWNER, message(4, "/task чужой чат", chat=2002)) is None
    assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
    assert offset(db) == 5
    db.close()


def test_persistent_deduplication(tmp_path):
    path = tmp_path / "test.db"
    db = open_db(path)
    update = message(50, "/task проверить интерфейс")
    reply = process_update(db, OWNER, update)
    assert reply[0] == OWNER and "#1" in reply[1]
    assert "Агенту не отправлено" in reply[1]
    db.close()
    db = open_db(path)
    assert process_update(db, OWNER, update) is None
    assert offset(db) == 51
    assert db.execute("SELECT text,status FROM tasks").fetchall() == [
        ("проверить интерфейс", "queued_local")]
    assert "#1" in process_update(db, OWNER, message(51, "/tasks"))[1]
    db.close()


def test_task_validation_and_no_execution(tmp_path):
    db = open_db(tmp_path / "test.db")
    assert "1–1000" in process_update(db, OWNER, message(1, "/task"))[1]
    assert "1–1000" in process_update(db, OWNER, message(2, "/task " + "x"*1001))[1]
    assert process_update(db, OWNER, message(3, "rm -rf /")) is None
    assert process_update(db, OWNER, message(4, "/task rm -rf /"))[0] == OWNER
    assert db.execute("SELECT text,status FROM tasks").fetchall() == [
        ("rm -rf /", "queued_local")]
    assert "ИИ не подключён" in process_update(db, OWNER, message(5, "/status"))[1]
    db.close()


def test_conflicting_poller_is_not_retried(tmp_path):
    from app.telegram_owner import ApiFailure, run

    class Fake:
        def __init__(self):
            self.calls = []
        def call(self, method, data=None, timeout=15):
            self.calls.append(method)
            if method == "getWebhookInfo":
                return {"url": ""}
            raise ApiFailure(409)

    db = open_db(tmp_path / "test.db")
    api = Fake()
    run(api, db, OWNER)
    assert api.calls == ["getWebhookInfo", "getUpdates"]
    db.close()


def test_active_webhook_never_removed(tmp_path):
    from app.telegram_owner import run

    class Fake:
        def __init__(self):
            self.calls = []
        def call(self, method, data=None, timeout=15):
            self.calls.append(method)
            return {"url": "https://example.invalid/webhook"}

    db = open_db(tmp_path / "test.db")
    api = Fake()
    run(api, db, OWNER)
    assert api.calls == ["getWebhookInfo"]
    db.close()
