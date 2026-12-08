from app.config import get_settings
from app.db import session_factory
from app.models import TrainedModel
from app.services import registry, training
from tests.conftest import ADMIN, png


def add_samples(client, label, n, doc_type="citizenship", fraud_type=None, start=0):
    files = [("files", (f"{label}{i}.png", png((start + i, 10, 10)), "image/png")) for i in range(n)]
    data = {"doc_type": doc_type, "label": label}
    if fraud_type:
        data["fraud_type"] = fraud_type
    return client.post("/v1/training/samples", headers=ADMIN, files=files, data=data)


def fake_trainer(*, task, epochs, batch_size, learning_rate, save_path, progress_cb):
    for e in range(1, epochs + 1):
        progress_cb({"task": task["name"], "epoch": e, "epochs": epochs, "val_acc": 0.75})
    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_bytes(b"weights")
    return {"val_acc": 0.75, "num_samples": len(task["samples"])}


def trainer_scoring(acc):
    def run(**kw):
        res = fake_trainer(**kw)
        return {**res, "val_acc": acc}
    return run


def test_admin_upload_and_readiness(client):
    res = add_samples(client, "real", 2)
    assert res.status_code == 201, res.text
    summary = res.json()["summary"]
    assert summary["doc_types"][0]["binary_ready"] is False
    summary = add_samples(client, "fake", 2, start=100).json()["summary"]
    row = summary["doc_types"][0]
    assert (row["doc_type"], row["real"], row["fake"], row["from_admin"], row["binary_ready"]) == ("citizenship", 2, 2, 4, True)


def test_upload_skips_bad_files(client):
    files = [("files", ("ok.png", png(), "image/png")), ("files", ("bad.png", b"xx", "image/png"))]
    res = client.post("/v1/training/samples", headers=ADMIN, files=files, data={"doc_type": "passport", "label": "real"})
    assert res.status_code == 201
    assert len(res.json()["added"]) == 1 and res.json()["errors"][0]["filename"] == "bad.png"


def test_not_enough_data_is_refused(client):
    add_samples(client, "real", 1)
    res = client.post("/v1/training/runs", headers=ADMIN, json={"stage": "binary"})
    assert res.status_code == 422


def test_run_creates_active_model_version_and_rollback(client, monkeypatch, engines):
    monkeypatch.setattr(training, "trainer_fn", fake_trainer)
    monkeypatch.setattr(get_settings(), "min_activate_samples", 4)
    monkeypatch.setattr(get_settings(), "min_activate_val_acc", 0.7)
    add_samples(client, "real", 2)
    add_samples(client, "fake", 2, start=100)

    with session_factory()() as db:
        run = training.start_run(db, stage="binary", doc_type="citizenship", arch="vit", epochs=2,
                                 batch_size=4, learning_rate=1e-4, by="test", background=False)
        assert run.status == "completed", run.error
        assert run.progress == 100 and len(run.history) == 3  # 2 epochs + activation decision

    models = client.get("/v1/models", headers=ADMIN).json()["trained"]
    assert len(models) == 1 and models[0]["active"] and models[0]["doc_type"] == "citizenship"
    first = models[0]["id"]

    # the pipeline now gets the trained model for citizenship
    with session_factory()() as db:
        assert registry.lookup_for(db)("binary", "citizenship").id == first
        assert registry.lookup_for(db)("binary", "passport") is None

    # a second run makes a new active version only when it scores higher; the first can be re-activated
    monkeypatch.setattr(training, "trainer_fn", trainer_scoring(0.9))
    with session_factory()() as db:
        training.start_run(db, stage="binary", doc_type=None, arch="vit", epochs=1,
                           batch_size=4, learning_rate=1e-4, by="test", background=False)
    models = client.get("/v1/models", headers=ADMIN).json()["trained"]
    assert [m["active"] for m in models] == [True, False]
    client.post(f"/v1/models/{first}/activate", headers=ADMIN)
    with session_factory()() as db:
        assert registry.active_model(db, "binary", "citizenship").id == first
        assert db.query(TrainedModel).filter_by(active=True).count() == 1

    client.post(f"/v1/models/{first}/deactivate", headers=ADMIN)
    with session_factory()() as db:
        assert registry.active_model(db, "binary", "citizenship") is None


def test_failed_run_is_recorded(client, monkeypatch):
    def boom(**_):
        raise RuntimeError("out of memory")
    monkeypatch.setattr(training, "trainer_fn", boom)
    add_samples(client, "real", 2)
    add_samples(client, "fake", 2, start=100)
    with session_factory()() as db:
        run = training.start_run(db, stage="binary", doc_type=None, arch="vit", epochs=1,
                                 batch_size=4, learning_rate=1e-4, by="test", background=False)
        assert run.status == "failed" and run.error == "out of memory"
    # the lock was released, so another run can start
    monkeypatch.setattr(training, "trainer_fn", fake_trainer)
    assert client.post("/v1/training/runs", headers=ADMIN, json={"stage": "binary"}).status_code == 202


def test_delete_sample(client):
    sid = add_samples(client, "real", 1).json()["added"][0]["id"]
    assert client.delete(f"/v1/training/samples/{sid}", headers=ADMIN).json()["deleted"] is True
    assert client.get(f"/v1/training/samples/{sid}/image", headers=ADMIN).status_code == 404


def test_weak_or_worse_models_are_kept_inactive(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "min_activate_samples", 4)
    monkeypatch.setattr(s, "min_activate_val_acc", 0.8)
    add_samples(client, "real", 2)
    add_samples(client, "fake", 2, start=100)

    def run_with(acc):
        monkeypatch.setattr(training, "trainer_fn", trainer_scoring(acc))
        with session_factory()() as db:
            r = training.start_run(db, stage="binary", doc_type=None, arch="vit", epochs=1,
                                   batch_size=4, learning_rate=1e-4, by="t", background=False)
            return r.history[-1]

    weak = run_with(0.6)
    assert weak["activated"] is False and "below 80%" in weak["note"]
    good = run_with(0.9)
    assert good["activated"] is True
    same = run_with(0.9)
    assert same["activated"] is False and "does not beat" in same["note"]

    monkeypatch.setattr(s, "min_activate_samples", 20)
    small = run_with(0.99)
    assert small["activated"] is False and "needs 20" in small["note"]

    models = client.get("/v1/models", headers=ADMIN).json()["trained"]
    assert sum(m["active"] for m in models) == 1
    assert all(m["activation_note"] for m in models)
