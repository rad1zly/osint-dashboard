"""Test suite API — jalankan: pytest tests/ -v (dari backend/, pakai DB /tmp terpisah)."""
import os

os.environ["DATABASE_URL"] = "sqlite:////tmp/osint_pytest.db"
os.environ["COLLECT_SCHEDULER"] = "0"  # test tanpa scheduler thread
os.environ["AUTH_ENFORCE"] = "0"       # test kontrak lama tanpa bearer; test RBAC mengaktifkan AUTH_ENFORCE=1
if os.path.exists("/tmp/osint_pytest.db"):
    os.remove("/tmp/osint_pytest.db")

import pytest
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.main import app
from app.models import init_db, get_session, Account, Camp, AccountCamp, Issue, Post

init_db()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def seeded(client):
    s = get_session()
    iss = Issue(name="isu uji", query='"tes"', stance_target="Pemerintah")
    s.add(iss)
    s.flush()
    now = datetime.now(timezone.utc)
    for i in range(4):
        s.add(Account(id=f"u{i}|twitter", handle=f"u{i}", platform="twitter"))
        s.add(Post(id=f"tp{i}", account_id=f"u{i}|twitter", issue_id=iss.id, platform="twitter",
                   created_at=now, sentiment="negative", engagement=10 * i,
                   content_text=f"tes @u{(i+1)%4}"))
    s.commit()
    s.add(Camp(id="uji", label="Kubu Uji", camp_type="patron", hue_index=0))
    s.add(AccountCamp(account_id="u0|twitter", camp_id="uji", score=1.0, basis="seed",
                      evidence=[{"source": "u1|twitter", "target": "u0|twitter", "type": "rt", "weight": 2}]))
    s.commit()
    yield {"issue_id": iss.id}


def test_health(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and "version" in h and "started_at" in h


def test_topics_crud_cycle(client):
    r = client.post("/api/topics", json={"name": "Topik Baru Uji", "query": '"keyword uji"'})
    assert r.status_code == 201 and r.json()["active"] is True
    tid = r.json()["id"]
    assert client.post("/api/topics", json={"name": "Topik Baru Uji", "query": '"x"'}).status_code == 409
    r = client.put(f"/api/topics/{tid}", json={"name": "Topik Ubah", "query": '"keyword baru"', "active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    r = client.delete(f"/api/topics/{tid}")
    assert r.status_code == 200 and r.json()["action"] == "deleted"  # 0 post → hapus permanen
    assert tid not in [t["id"] for t in client.get("/api/topics").json()["topics"]]


def test_topics_validation(client):
    assert client.post("/api/topics", json={"name": "x", "query": '"y"'}).status_code == 422
    assert client.put("/api/topics/999999", json={"name": "Tidak Ada", "query": '"x"'}).status_code == 404


def test_graph_contract(client, seeded):
    g = client.get("/api/graph", params={"issue": "isu uji"}).json()
    assert set(g["nodes"][0].keys()) >= {"id", "label", "stance_score", "camp", "issues_count", "seed_only"}
    ids = {n["id"] for n in g["nodes"]}
    assert not [e for e in g["edges"] if e["source"] not in ids or e["target"] not in ids]  # 0 dangling


def test_camps_and_buzzer_map(client, seeded):
    camps = client.get("/api/camps").json()["camps"]
    assert camps and camps[0]["id"] == "uji" and camps[0]["members"] == 1
    bm = client.get("/api/buzzer_map").json()
    assert bm["accounts"] and bm["matrix"] and "unassigned_candidates" in bm
    bercamp = [a for a in bm["accounts"] if a["camp"] == "uji"]
    assert bercamp and bercamp[0]["camp_evidence"] is not None
    a = bm["accounts"][0]
    assert {"id", "camp", "issues_count", "stance_vector", "cluster_id"} <= set(a.keys())


def test_situation(client, seeded):
    sit = client.get("/api/situation", params={"hours": 24}).json()
    assert any(i["issue"] == "isu uji" for i in sit["issues"])


def test_dossier(client, seeded):
    d = client.get("/api/accounts/u1%7Ctwitter/dossier").json()
    assert d["stance_basis"] in ("insufficient", "aggregate", "seed", "manual")
    assert "stance_note" in d


def test_stance_endpoint_cycle(client, seeded):
    aid = "u1%7Ctwitter"
    r = client.post(f"/api/accounts/{aid}/stance", json={"stance_score": 0.9})
    assert r.status_code == 200 and r.json()["basis"] == "manual"
    assert client.post(f"/api/accounts/{aid}/stance", json={"stance_score": 5.0}).status_code == 422
    assert client.delete(f"/api/accounts/{aid}/stance").json()["removed"] == 1


def test_avatar_allowlist(client):
    assert client.get("/api/avatar", params={"url": "https://evil.com/x.png"}).status_code == 403
    assert client.get("/api/avatar", params={"url": "http://pbs.twimg.com/x.jpg"}).status_code == 403


def test_graph_platform_filter(client, seeded):
    """§9a regresi: filter platforms HARUS mengubah hasil (bukti kemarin vacuous)."""
    s = get_session()
    s.add(Account(id="u_tiktok|tiktok", handle="u_tiktok", platform="tiktok"))
    s.add(Post(id="tp_tt", account_id="u_tiktok|tiktok", issue_id=seeded["issue_id"],
               platform="tiktok", created_at=datetime.now(timezone.utc),
               sentiment="neutral", engagement=5, content_text="tes tiktok"))
    s.commit(); s.close()
    g_tw = client.get("/api/graph", params={"issue": "isu uji", "platforms": "twitter"}).json()
    g_tt = client.get("/api/graph", params={"issue": "isu uji", "platforms": "tiktok"}).json()
    assert {n["platform"] for n in g_tw["nodes"]} <= {"twitter"}
    assert {n["platform"] for n in g_tt["nodes"]} == {"tiktok"}
    assert len(g_tt["nodes"]) != len(g_tw["nodes"])


def test_accounts_directory_and_camp_grouping(client, seeded):
    s = get_session()
    cp = s.get(Camp, "uji")
    cp.content_keywords = ["tes"]
    s.commit(); s.close()

    # Direktori akun
    r = client.get("/api/accounts", params={"q": "u1"})
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1
    assert data["accounts"][0]["id"] == "u1|twitter"

    # Jejak postingan (track record) dengan highlight keyword kubu
    rp = client.get("/api/accounts/u1%7Ctwitter/posts")
    assert rp.status_code == 200
    pdata = rp.json()
    assert pdata["total"] >= 1
    assert pdata["posts"][0]["matched_camps"][0]["camp_id"] == "uji"

    # Tetapkan kelompok/kubu manual & hapus kembali
    ra = client.post("/api/accounts/u1%7Ctwitter/camp", json={"camp_id": "uji", "note": "terkonfirmasi"})
    assert ra.status_code == 200 and ra.json()["basis"] == "manual"
    rd = client.delete("/api/accounts/u1%7Ctwitter/camp/uji")
    assert rd.status_code == 200 and rd.json()["removed"] == 1

    # Recompute auto-klasifikasi
    rr = client.post("/api/camps/recompute")
    assert rr.status_code == 200 and "assigned" in rr.json()


def test_graph_merge_platforms(client, seeded):
    """§9b regresi: dua akun satu orang (identity link) → satu node merged, 0 self-loop."""
    from app.models import IdentityLink
    s = get_session()
    s.add(Account(id="u0|tiktok", handle="u0", platform="tiktok"))
    s.add(Post(id="tp_tt2", account_id="u0|tiktok", issue_id=seeded["issue_id"],
               platform="tiktok", created_at=datetime.now(timezone.utc),
               sentiment="neutral", engagement=3, content_text="tes"))
    s.add(IdentityLink(account_id="u0|tiktok", person_id="u0|twitter", basis="manual", confidence=1.0))
    s.commit(); s.close()
    g = client.get("/api/graph", params={"issue": "isu uji", "merge_platforms": 1}).json()
    merged = [n for n in g["nodes"] if n.get("merged_accounts") and len(n["merged_accounts"]) > 1]
    assert merged, "harus ada node merged"
    m = merged[0]
    assert m["id"] == "u0|twitter"  # id orang = akun pertama (stabil)
    assert isinstance(m["platform"], list) and "tiktok" in m["platform"]
    assert {"handle": "u0", "platform": "tiktok"} in m["merged_accounts"]
    assert not [e for e in g["edges"] if e["source"] == e["target"]]  # 0 self-loop


def test_camps_config_crud(client):
    """CRUD kubu via /api/camps/config: baca file, PUT (backup + re-import), validasi."""
    import json as j
    from pathlib import Path
    os.environ["CAMPS_CONFIG_FILE"] = "/tmp/camps_config_test.json"
    cfg = Path("/tmp/camps_config_test.json")
    cfg.write_text(j.dumps({"camps": [{"id": "a", "label": "Kubu A"}]}))
    try:
        assert client.get("/api/camps/config").json()["camps"][0]["id"] == "a"
        new = {"camps": [{"id": "a", "label": "Kubu A Baru"},
                          {"id": "b", "label": "Kubu B", "content_keywords": ["kw"]}]}
        r = client.put("/api/camps/config", json=new)
        assert r.status_code == 200 and (r.json()["import"]["camps_inserted"]
                                         + r.json()["import"]["camps_updated"]) >= 1
        disk = j.loads(cfg.read_text())
        assert disk["camps"][0]["label"] == "Kubu A Baru" and len(disk["camps"]) == 2
        assert cfg.with_suffix(".json.bak").exists()  # backup sebelum timpa
        assert client.put("/api/camps/config", json={"camps": []}).status_code == 422
        assert client.put("/api/camps/config", json={"camps": [{"id": "a"}]}).status_code == 422
        assert client.put("/api/camps/config", json={"camps": [
            {"id": "a", "label": "x"}, {"id": "a", "label": "y"}]}).status_code == 422
    finally:
        os.environ.pop("CAMPS_CONFIG_FILE", None)


def test_auth_login_and_rbac(client):
    """Login superadmin/admin/analyst + penegakan RBAC (401/403) + CRUD pengguna."""
    os.environ["AUTH_ENFORCE"] = "1"
    try:
        # Tanpa token → 401
        assert client.get("/api/users").status_code == 401

        # Login gagal → 401
        assert client.post("/api/auth/login", json={"username": "superadmin", "password": "wrong"}).status_code == 401

        # Login analyst → bisa /api/auth/me, tapi 403 di /api/users dan POST /api/topics
        r_an = client.post("/api/auth/login", json={"username": "analyst", "password": "Analyst#2026"})
        assert r_an.status_code == 200 and r_an.json()["user"]["role"] == "analyst"
        tok_an = {"Authorization": f"Bearer {r_an.json()['token']}"}
        assert client.get("/api/auth/me", headers=tok_an).status_code == 200
        assert client.get("/api/users", headers=tok_an).status_code == 403
        assert client.post("/api/topics", headers=tok_an, json={"name": "Ditolak", "query": '"x"'}).status_code == 403

        # Login admin → 403 di /api/users, tapi bisa kelola topik
        r_ad = client.post("/api/auth/login", json={"username": "admin", "password": "Admin#2026"})
        assert r_ad.status_code == 200 and r_ad.json()["user"]["role"] == "admin"
        tok_ad = {"Authorization": f"Bearer {r_ad.json()['token']}"}
        assert client.get("/api/users", headers=tok_ad).status_code == 403

        # Login superadmin → penuh CRUD /api/users
        r_sa = client.post("/api/auth/login", json={"username": "superadmin", "password": "SuperAdmin#2026"})
        assert r_sa.status_code == 200 and r_sa.json()["user"]["role"] == "superadmin"
        tok_sa = {"Authorization": f"Bearer {r_sa.json()['token']}"}
        assert len(client.get("/api/users", headers=tok_sa).json()["users"]) >= 3

        cu = client.post("/api/users", headers=tok_sa, json={
            "username": "analis_baru", "full_name": "Analis Baru", "password": "Password#123", "role": "analyst",
        })
        assert cu.status_code == 201
        uid = cu.json()["user"]["id"]
        assert client.put(f"/api/users/{uid}", headers=tok_sa, json={"role": "admin"}).json()["user"]["role"] == "admin"
        assert client.delete(f"/api/users/{uid}", headers=tok_sa).status_code == 200
    finally:
        os.environ["AUTH_ENFORCE"] = "0"


def test_issue_profiles_rank_and_scope(client, seeded):
    with get_session() as s:
        issue_id = seeded["issue_id"]
        other = Issue(name="Isu lain profil", query='"lain"')
        s.add(other)
        s.flush()
        now = datetime.now(timezone.utc)
        s.get(Post, "tp0").created_at = now - timedelta(hours=2)
        s.get(Post, "tp1").post_type = "quoted"
        s.get(Post, "tp1").shares = 15
        s.add(Post(id="profile-other", issue_id=other.id, account_id="u0|twitter",
                   created_at=now - timedelta(days=1), engagement=10000, content_text="Post milik isu lain"))
        s.commit()

    response = client.get("/api/issue_participants", params={"issue": "isu uji", "limit": 1, "focus": "u2|twitter"})
    assert response.status_code == 200
    data = response.json()
    assert data["issue"]["id"] == issue_id
    assert data["rankings"] == {
        "early": ["u0|twitter"], "amplifiers": ["u1|twitter"], "engagement": ["u3|twitter"], "original": [],
    }
    profiles = {item["id"]: item for item in data["accounts"]}
    assert profiles["u2|twitter"]["roles"] == {}
    assert profiles["u0|twitter"]["engagement_total"] == 0
    assert profiles["u1|twitter"]["reposts"] == 1

    params = {"issue": "isu uji", "order": "oldest"}
    posts = client.get("/api/accounts/u0%7Ctwitter/posts", params=params).json()
    assert posts["total"] == 1
    assert [post["id"] for post in posts["posts"]] == ["tp0"]
    dossier = client.get("/api/accounts/u0%7Ctwitter/dossier", params={"issue": "isu uji"}).json()
    assert dossier["stats"]["posts_total"] == 1
    assert dossier["stats"]["engagement_max"] == 0
    assert client.get("/api/issue_participants", params={"issue": "Tidak ada"}).status_code == 404


def test_issue_spread_separates_authorship_and_paginates(client):
    from app.context_matcher import explicit_direction_cues
    from app.models import Interaction

    assert explicit_direction_cues('Saya tidak mendukung Tokoh Beta', ['Tokoh Beta']) == "mention"
    assert explicit_direction_cues('Ia menulis “Tokoh Beta”, lalu saya setuju.', ['Tokoh Beta']) == "mention"
    now = datetime.now(timezone.utc)
    with get_session() as s:
        issue = Issue(name="Peran penyebaran uji", query='"peran penyebaran"')
        s.add_all([
            issue,
            Camp(id="spread-alfa", label="Tokoh Alfa", content_keywords=["Tokoh Alfa"]),
            Camp(id="spread-beta", label="Tokoh Beta", content_keywords=["Tokoh Beta"]),
        ])
        s.flush()
        kinds = [
            ("post", "Saya kritik keras Tokoh Alfa.", 15),
            ("tweet", "Saya kritik keras Tokoh Alfa.", 10),
            ("reply", "Tokoh Beta rapat hari ini.", 5),
            ("quoted", "Saya mendukung Tokoh Beta.", 100),
            ("tweet", "RT @sumber Saya mendukung Tokoh Beta.", 200),
            (None, "Format tidak tercatat", 4),
        ]
        for number in range(4):
            account = Account(id=f"spread-{number}|twitter", handle=f"spread-{number}", platform="twitter")
            s.add(account)
            for index, (kind, text, engagement) in enumerate(kinds if number == 0 else kinds[4:5]):
                s.add(Post(
                    id=f"spread-{number}-{index}", account_id=account.id, issue_id=issue.id,
                    post_type=kind, content_text=text, created_at=now - timedelta(minutes=number),
                    engagement=engagement + number, shares=0,
                ))
        s.add_all([
            Interaction(issue_id=issue.id, source_account_id="spread-0|twitter", target_account_id="spread-1|twitter",
                        type="mention", weight=2),
            Interaction(issue_id=None, source_account_id="spread-0|twitter", target_account_id="spread-1|twitter",
                        type="reply", weight=10),
        ])
        s.commit()

    params = {"issue": "Peran penyebaran uji", "limit": 2}
    first = client.get("/api/issue_participants", params=params).json()
    second = client.get("/api/issue_participants", params={**params, "amplifier_offset": 2}).json()
    assert first["amplifiers_page"]["has_next"]
    assert not second["amplifiers_page"]["has_next"]
    assert len(set(first["rankings"]["amplifiers"] + second["rankings"]["amplifiers"])) == 4
    assert first["rankings"]["original"] == ["spread-0|twitter"]
    assert "links" not in first
    terrain = client.get("/api/issue_participants", params={**params, "limit": 4, "include_links": 1}).json()
    assert terrain["links"] == [{"source": "spread-0|twitter", "target": "spread-1|twitter", "weight": 2}]
    repost_only = client.get("/api/issue_participants", params={**params, "amplifier_kind": "repost_only"}).json()
    assert "spread-0|twitter" not in repost_only["rankings"]["amplifiers"]
    assert len(repost_only["rankings"]["amplifiers"]) == 2
    assert repost_only["amplifiers_page"]["has_next"]
    originals = client.get("/api/issue_participants", params={**params, "amplifier_kind": "original"}).json()
    assert originals["rankings"]["amplifiers"] == ["spread-0|twitter"]
    mixed = next(account for account in first["accounts"] if account["id"] == "spread-0|twitter")
    assert mixed["first_original_at"]
    assert mixed["activity"] == {
        "original": {"posts": 2, "engagement": 25},
        "reply": {"posts": 1, "engagement": 5},
        "quote": {"posts": 1, "engagement": 100},
        "repost": {"posts": 1, "engagement": 200},
        "unknown": {"posts": 1, "engagement": 4},
    }
    posts = client.get("/api/accounts/spread-0%7Ctwitter/posts", params={
        "issue": params["issue"], "kind": "repost",
    }).json()
    assert posts["total"] == 1 and posts["posts"][0]["kind"] == "repost"
    assert posts["summary"]["authored_targets"] == {
        "spread-alfa": {"mentions": 1, "criticism": 1},
        "spread-beta": {"mentions": 1},
    }
    topics = client.get("/api/topics", params={"include_engagement": True}).json()["topics"]
    assert next(topic for topic in topics if topic["name"] == params["issue"])["engagement_24h"] == 940


def test_buzzer_paging_preserves_national_totals(client, seeded):
    first = client.get("/api/buzzer_map", params={"limit": 1}).json()
    second = client.get("/api/buzzer_map", params={"limit": 1, "offset": 1}).json()
    assert len(first["accounts"]) == len(second["accounts"]) == 1
    assert first["accounts"][0]["id"] != second["accounts"][0]["id"]
    assert first["summary"] == second["summary"]
    assert first["summary"]["total_accounts"] > len(first["accounts"])


def test_multi_issue_rankings_distinguish_media(client):
    from app.buzzer_map import invalidate_buzzer_map

    with get_session() as s:
        media_camp = Camp(id="uji-rank-media", label="Media Uji", camp_type="media")
        political_camp = Camp(id="uji-rank-patron", label="Tokoh Nusaraja", content_keywords=["Tokoh Nusaraja"])
        issues = [Issue(name=f"Uji aktor lintas {number}", query='"uji"', category="political") for number in range(3)]
        s.add_all([media_camp, political_camp, *issues])
        s.flush()
        fixtures = [
            ("uji_redaksi_utama", "media", False, 3),
            ("uji_biro_utama", None, True, 2),
            ("uji_portalberita", None, False, 2),
            ("uji_warga_utama", None, False, 2),
            ("meta.ai", None, False, 3),
            ("999999900001", None, False, 3),
            ("999999900002", None, False, 2),
            ("RadioElshinta", None, False, 3),
        ]
        for handle, tier, tagged_media, issue_count in fixtures:
            aid = f"{handle}|twitter"
            display_name = "Warga dengan nama" if handle == "999999900002" else None
            s.add(Account(id=aid, handle=handle, display_name=display_name, tier=tier))
            if tagged_media:
                s.add(AccountCamp(account_id=aid, camp_id=media_camp.id, basis="manual"))
            for issue in issues[:issue_count]:
                s.add(Post(id=f"{handle}-{issue.id}", account_id=aid, issue_id=issue.id,
                           post_type="tweet", content_text="Saya kritik Tokoh Nusaraja." if handle == "uji_warga_utama"
                           else "RT @sumber: Saya dukung Tokoh Nusaraja."))
        s.commit()

    invalidate_buzzer_map()
    data = client.get("/api/buzzer_map", params={"limit": 1}).json()
    rankings = data["top_multi_issue"]
    media = {a["label"]: a["media_basis"] for a in rankings["media"]}
    assert media["uji_redaksi_utama"] == "tier"
    assert media["uji_biro_utama"] == "media_camp"
    assert media["uji_portalberita"] == "handle_pattern"
    assert media["RadioElshinta"] == "known_media"
    assert {"uji_warga_utama", "Warga dengan nama"} <= {a["label"] for a in rankings["other"]}
    actors = {a["label"]: a for a in rankings["other"]}
    assert actors["uji_warga_utama"]["content_signals"] == [
        {"target": "uji-rank-patron", "direction": "menyerang", "posts": 1, "source_url": None},
    ]
    assert actors["Warga dengan nama"]["own_posts"] == 0
    assert actors["Warga dengan nama"]["redistributed_posts"] == 2
    assert actors["Warga dengan nama"]["content_signals"] == []
    assert not {"meta.ai", "999999900001", "999999900002"} & {
        a["label"] for group in rankings.values() for a in group
    }
    assert data["summary"]["automated_multi_issue_accounts"] >= 1
    assert data["summary"]["unresolved_multi_issue_accounts"] >= 1
    assert not ({a["id"] for a in rankings["other"]} & {a["id"] for a in rankings["media"]})
    assert len(data["accounts"]) == 1
    invalidate_buzzer_map()


def test_analysis_writes_require_login_and_respect_roles(client, seeded, monkeypatch):
    monkeypatch.setenv("AUTH_ENFORCE", "1")
    assert client.get("/api/actor_map").status_code == 401
    account = "/api/accounts/u1%7Ctwitter"
    assert client.get(f"{account}/dossier").status_code == 401
    assert client.post(f"{account}/stance", json={"stance_score": 0.25}).status_code == 401
    assert client.delete(f"{account}/stance").status_code == 401
    assert client.post(f"{account}/camp", json={"camp_id": "uji"}).status_code == 401
    assert client.post(f"{account}/profile").status_code == 401
    assert client.post("/api/camps/recompute").status_code == 401
    assert client.post("/api/identity/auto_link").status_code == 401
    assert client.post("/api/trends/sync").status_code == 401

    login = client.post("/api/auth/login", json={"username": "analyst", "password": "Analyst#2026"})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.post("/api/camps/recompute", headers=headers).status_code == 403
    assert client.post("/api/trends/sync", headers=headers).status_code == 403
    assert client.post(f"{account}/stance", headers=headers, json={"stance_score": 0.25}).status_code == 200
    assert client.delete(f"{account}/stance", headers=headers).status_code == 200


def test_collector_distinguishes_outage_and_refreshes_engagement(seeded, monkeypatch):
    from app import collector

    values = {
        "id": "poll-engagement", "name": "u1", "platform": "twitter",
        "createdAt": int(datetime.now(timezone.utc).timestamp() * 1000), "engagement": 10,
    }
    calls = iter([
        {"status": "Error", "message": "EMPTY_RESULT_SET"},
        {"status": "Error", "message": "service unavailable"},
        {"status": "Success", "data": [list(values), list(values.values())]},
        {"status": "Success", "data": [list(values), [*list(values.values())[:-1], 75]]},
    ])
    monkeypatch.setattr(collector, "run_mi_retry", lambda *args, **kwargs: next(calls))

    with get_session() as s:
        issue = s.get(Issue, seeded["issue_id"])
        cycle = {"successful_windows": 0, "errors": []}
        assert collector.collect_issue(s, issue, 1, cycle=cycle) == 0
        assert cycle == {"successful_windows": 1, "errors": []}
        assert collector.collect_issue(s, issue, 1, cycle=cycle) == 0
        assert len(cycle["errors"]) == 1 and cycle["successful_windows"] == 1
        assert collector.collect_issue(s, issue, 1) == 1
        assert collector.collect_issue(s, issue, 1) == 0
        assert s.get(Post, "poll-engagement").engagement == 75


def test_account_evidence_proposes_a_camp_and_preserves_correction(client, monkeypatch):
    from app import collector
    from app.account_evidence import refresh_account_evidence
    from app.camp_scoring import compute_camp_scores

    handle = "fixture-autoevidence"
    account_id = f"{handle}|twitter"
    now = datetime.now(timezone.utc)
    created = int((now - timedelta(days=3)).timestamp() * 1000)
    found = [
        ["id", "name", "platform", "type", "contentText", "url", "createdAt"],
        *[[f"autoevidence-{i}", handle, "twitter", "tweet",
           f"Saya dukung Tokoh Zam Alfa karena {reason}.", f"https://example.com/{i}", created]
          for i, reason in enumerate(("angkutan umum", "transparansi pengadaan", "subsidi listrik"))],
        ["autoevidence-wrong-platform", handle, "tiktok", "post", "Saya dukung Tokoh Zam Alfa.",
         "https://example.com/platform", created],
        ["autoevidence-repost", handle, "twitter", "retweet", "Saya dukung Tokoh Zam Alfa.",
         "https://example.com/repost", created],
    ]

    def fetch_evidence(_query, *, username, platforms, date_start, date_end, **kwargs):
        assert username == handle and platforms == ["twitter"]
        return {"status": "Success", "data": found if date_start <= created <= date_end else []}

    monkeypatch.setattr(collector, "run_mi_retry", fetch_evidence)
    with get_session() as session:
        issue = Issue(name="Uji bukti otomatis", query="fixture")
        other_issue = Issue(name="Kebijakan publik lain untuk bukti otomatis", query="fixture")
        session.add_all([
            issue, other_issue, Account(id=account_id, handle=handle, platform="twitter"),
            Camp(id="autoevidence-alfa", label="Tokoh Zam Alfa", content_keywords=["Tokoh Zam Alfa"]),
            Camp(id="autoevidence-beta", label="Tokoh Zam Beta", content_keywords=["Tokoh Zam Beta"]),
        ])
        session.flush()
        session.add(Post(id="autoevidence-issue", account_id=account_id, issue_id=issue.id, post_type="tweet",
                         created_at=now, engagement=1_000_000_000,
                         content_text="Saya kritik Tokoh Zam Alfa soal tarif air."))
        session.commit()
        assert refresh_account_evidence(session, limit=1) == {"checked": 1, "inserted": 3, "failed_windows": 0}
        assert refresh_account_evidence(session, account_ids=[account_id])["inserted"] == 0
        assert session.query(Post).filter_by(account_id=account_id, issue_id=None).count() == 3
        assert session.query(Post).filter_by(issue_id=issue.id).count() == 1
        assert not compute_camp_scores(session).get("error")
        assert session.query(AccountCamp).filter_by(account_id=account_id).one_or_none() is None
        for index, issue_id in enumerate((issue.id, other_issue.id, other_issue.id)):
            session.get(Post, f"autoevidence-{index}").issue_id = issue_id
        session.commit()
        assert not compute_camp_scores(session).get("error")
        assert session.query(AccountCamp).filter_by(account_id=account_id).one().camp_id == "autoevidence-alfa"
        response = client.post(f"/api/accounts/{handle}%7Ctwitter/camp", json={
            "camp_id": "autoevidence-beta", "replace_camp_id": "autoevidence-alfa",
        })
        assert response.status_code == 200
        assert not compute_camp_scores(session).get("error")
        assignment = session.query(AccountCamp).filter_by(account_id=account_id).one()
        assert (assignment.camp_id, assignment.basis) == ("autoevidence-beta", "manual")


def test_scheduler_continues_after_failure(client, monkeypatch):
    from app import collector, main

    calls = []

    class EndTestLoop(Exception):
        pass

    class InlineThread:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    def simulated_cycle():
        calls.append(len(calls))
        if len(calls) == 1:
            raise RuntimeError("synthetic lock")
        return {"baru_total": 0, "errors": [], "successful_windows": 1, "collection_succeeded": True}

    def sleep(_seconds):
        if len(calls) == 1:
            assert client.get("/api/health").json()["last_cycle"]["status"] == "failed"
        if len(calls) == 2:
            raise EndTestLoop

    monkeypatch.setenv("COLLECT_SCHEDULER", "1")
    monkeypatch.setattr(collector, "run_collect_cycle", simulated_cycle)
    monkeypatch.setattr(main, "time", type("Clock", (), {"sleep": staticmethod(sleep)}))
    monkeypatch.setattr(main, "threading", type("Threads", (), {"Thread": InlineThread}))
    with pytest.raises(EndTestLoop):
        main.start_collector_scheduler()
    health = client.get("/api/health").json()
    assert health["last_cycle"]["status"] == "ok"
    assert health["last_successful_cycle"] == health["last_cycle"]["at"]


def test_recorded_graph_uses_historical_event_time(client):
    from app.collector import upsert_post
    from app.models import Interaction, IssueReference

    with get_session() as session:
        topic = Issue(name="Graf historis uji", query='"historis"', active=0)
        session.add(topic)
        session.flush()
        start = datetime.now(timezone.utc) - timedelta(days=130)
        end = start + timedelta(days=3)
        session.add(IssueReference(issue_id=topic.id, kind="archive", source_url="https://example.com/source"))
        for idx, date in enumerate((end, start)):
            upsert_post(session, {
                "id": f"test-recorded-{idx}", "name": "historical-test-a", "platform": "twitter",
                "createdAt": int(date.timestamp() * 1000), "contentText": "@historical_test_b percakapan historis",
            }, issue_id=topic.id)
            session.commit()
        edge = session.query(Interaction).filter_by(issue_id=topic.id).one()
        assert edge.first_seen.replace(tzinfo=timezone.utc) == start.replace(microsecond=start.microsecond // 1000 * 1000)
        assert edge.last_seen.replace(tzinfo=timezone.utc) == end.replace(microsecond=end.microsecond // 1000 * 1000)

    recent = client.get("/api/graph", params={"issue": "Graf historis uji"}).json()
    assert not recent["nodes"]
    history = client.get("/api/graph", params={"issue": "Graf historis uji", "recorded": True}).json()
    assert len(history["nodes"]) == 2 and len(history["edges"]) == 1
    assert history["edges"][0]["first_seen"] == int(start.timestamp() * 1000)
    topics = client.get("/api/topics").json()["topics"]
    assert next(i for i in topics if i["name"] == "Graf historis uji")["reference"]["kind"] == "archive"


def test_fact_check_feed_registers_fresh_issue_once(monkeypatch):
    from app import fact_check_sync
    from app.models import IssueReference

    class Feed:
        content = b"""<rss><channel>
        <item><title>[SALAH] Paparan Uji Bansos Indonesia Fiktif</title>
        <link>https://turnbackhoax.id/articles/fixture</link></item>
        <item><title>[SALAH] Prabowo Kabar Lama Fiktif</title>
        <link>https://turnbackhoax.id/articles/old-fixture</link></item>
        </channel></rss>"""

        def raise_for_status(self):
            pass

    now = datetime.now(timezone.utc)
    monkeypatch.setattr(fact_check_sync.httpx, "get", lambda *args, **kwargs: Feed())
    monkeypatch.setattr(
        fact_check_sync, "article_date", lambda url: now if url.endswith("/fixture") else now - timedelta(days=7)
    )
    with get_session() as session:
        assert fact_check_sync.sync_fact_checks(session) == 1
        assert fact_check_sync.sync_fact_checks(session) == 0
        (topic, ref), = session.query(Issue, IssueReference).join(IssueReference).filter_by(kind="fact_check")
        assert topic.active and topic.name.startswith("[Cek Fakta]")
        assert ref.source_url.endswith("/fixture") and "salah" in ref.note


def test_matrix_counts_negative_authors_without_affiliation(client):
    from app.buzzer_map import invalidate_buzzer_map

    with get_session() as session:
        issue = Issue(name="Matriks akun uji", query='"matriks akun"')
        camp = Camp(id="matriks-uji", label="Kelompok Uji")
        session.add_all([issue, camp])
        session.flush()
        for key in ("tagged", "untagged", "unknown"):
            aid = f"matrix-{key}|twitter"
            session.add(Account(id=aid, handle=f"matrix-{key}", platform="twitter"))
            session.add(Post(id=f"matrix-{key}", issue_id=issue.id, account_id=aid,
                             sentiment=None if key == "unknown" else "negative"))
        session.add(Post(id="matrix-repeat", issue_id=issue.id, account_id="matrix-untagged|twitter",
                         sentiment="positive", engagement=70))
        session.add(AccountCamp(account_id="matrix-tagged|twitter", camp_id=camp.id, basis="manual"))
        name = issue.name
        session.commit()

    invalidate_buzzer_map()
    matrix = {row["camp"]: row for row in client.get("/api/buzzer_map").json()["matrix"] if row["issue"] == name}
    assert matrix["all"]["n"] == 3 and matrix["all"]["negative"] == 2
    assert matrix["all"]["unknown"] == 1 and matrix["all"]["avg_stance"] is None
    assert matrix["matriks-uji"]["n"] == 1 and matrix["matriks-uji"]["negative"] == 1
    assert matrix["__unassigned__"]["n"] == 2 and matrix["__unassigned__"]["negative"] == 1
    response = client.get("/api/issue_actors", params={"issue": name, "camp": "__unassigned__", "tone": "negative"}).json()
    assert [row["id"] for row in response["accounts"]] == ["matrix-untagged|twitter"]
    assert response["accounts"][0]["negative"] == response["accounts"][0]["positive"] == 1
    invalidate_buzzer_map()


def test_discovery_groups_independent_news_and_keeps_fact_check_archive(monkeypatch):
    from app import trend_sync
    from app.models import IssueReference

    assert trend_sync.publisher_domain("nasional.tvrinews.com") == trend_sync.publisher_domain("tvrinews.com")
    now = datetime.now(timezone.utc)
    stories = [
        {"title": "Presiden Resmikan Bendungan Tirta Warga", "url": "https://a.invalid/story",
         "outlet": "a.invalid", "published": now},
        {"title": "Menteri Hadiri Peresmian Bendungan Tirta", "url": "https://b.invalid/story",
         "outlet": "b.invalid", "published": now},
    ]
    candidates = trend_sync.news_candidates(stories, [("bendungantirta", 35)])
    assert candidates[0]["outlets"] == ["a.invalid", "b.invalid"]
    assert candidates[0]["social"] == ("bendungantirta", 35)
    monkeypatch.setattr(trend_sync, "discover_trends", lambda limit: candidates[:1])

    with get_session() as session:
        old = Issue(name="[Cek Fakta] Arsip pengujian", query='"arsip cek fakta"', active=1)
        session.add(old)
        session.flush()
        session.add(IssueReference(issue_id=old.id, kind="fact_check", source_url="https://example.com/check"))
        session.commit()
        first = trend_sync.sync_trending_topics(session)
        assert len(first["added"]) == 1 and old.name in first["retired"]
        assert trend_sync.sync_trending_topics(session)["added"] == []
        assert session.get(Issue, old.id).active == 0
        issued = session.query(IssueReference).filter_by(kind="trending").one()
        assert "2 media online" in issued.note and "35 kemunculan" in issued.note


def test_issue_profile_uses_names_without_losing_numeric_id_reference(client):
    with get_session() as session:
        issue = Issue(name="Uji nama akun sumber", query='"nama akun uji"')
        session.add(issue)
        session.flush()
        for index, (handle, name) in enumerate([("12345000001", None), ("12345000002", "Nama sumber uji"), ("akun_uji_baca", None)]):
            account = Account(id=f"{handle}|facebook", handle=handle, display_name=name, platform="facebook")
            session.add(account)
            session.add(Post(id=f"profile-name-{index}", issue_id=issue.id, account_id=account.id,
                             post_type="post", engagement=100 - index))
        session.commit()

    params = {"issue": "Uji nama akun sumber", "named_only": True}
    result = client.get("/api/issue_participants", params=params).json()
    assert result["rankings"]["engagement"] == ["12345000002|facebook", "akun_uji_baca|facebook"]
    first = next(row for row in result["accounts"] if row["id"] == "12345000002|facebook")
    assert first["label"] == "Nama sumber uji" and first["public_handle"] is None
    focused = client.get("/api/issue_participants", params={**params, "focus": "12345000001|facebook"}).json()
    row = next(actor for actor in focused["accounts"] if actor["id"] == "12345000001|facebook")
    assert row["label"] == "Nama akun belum tersedia" and row["has_name"] is False


@pytest.mark.parametrize(("body", "expected"), [
    ("@teman Saat Tokoh Merah buruk kebijakannya awak kritik habis-habisan, tapi saat "
     "Tokoh Merah melawan oligarki, awak full di belakang Tokoh Merah.",
     {"merah": {"membela", "menyerang"}}),
    ("Awak kritik Tokoh Merah, tapi dukung Tokoh Biru soal subsidi.",
     {"merah": {"menyerang"}, "biru": {"membela"}}),
    ("Kami mendukung Tokoh Merah dan mengecam Tokoh Biru.",
     {"merah": {"membela"}, "biru": {"menyerang"}}),
    ("Tokoh Merah kami kritik, Tokoh Biru kami dukung.",
     {"merah": {"menyerang"}, "biru": {"membela"}}),
    ("Awak kritik kebijakan ini, dukung Tokoh Biru.", {"biru": {"membela"}}),
    ("@TokohBiru Kami tolak kebijakan @TokohMerah.", {"merah": {"menyerang"}}),
    ('"Saya mendukung Tokoh Biru," ujar warga. Aku kritik Tokoh Merah.', {"merah": {"menyerang"}}),
    ("Menurut warga, Tokoh Biru layak didukung, tapi aku kritik Tokoh Merah.", {"merah": {"menyerang"}}),
    ("Awak kapal mendukung Tokoh Merah saat audiensi.", {}),
    ("Setuju gak sama sikap Tokoh Biru ini?", {}),
    ("Gue yakin Tokoh Biru akan dilengserkan oleh rakyat yang dulu memilih Tokoh Biru.", {}),
    ("Gue termasuk yang dulu memilih Tokoh Biru, tapi sekarang gue kritik Tokoh Biru.", {"biru": {"menyerang"}}),
    ("Dukung Rencana Tokoh Biru Gratiskan Kuliah Negeri, Menteri HAM: Amanat Konstitusi", {}),
    ("Kawal Program Prioritas Tokoh Biru, Mendagri dan Menteri PKP Tinjau BSPS", {}),
    ("Borgol Tokoh Merah kata Tokoh Biru.", {}),
    ("Apresiasi tersebut disampaikan Tokoh Biru saat rapat.", {}),
    ("Awak mendukung Tokoh Biru jika menurunkan pajak.", {}),
    ("Dukung aksi pemakzulan Tokoh Merah.", {"merah": {"menyerang"}}),
    ("Awak dengar bahwa warga mendukung Tokoh Merah.", {}),
    ("Saya berada di belakang Tokoh Merah saat berfoto.", {}),
    ("Kritik Tokoh Merah boleh. Kalau kebijakannya salah, kritik.", {}),
    ("Bravo, Tokoh Biru! Tokoh Merah gagal total.", {"biru": {"membela"}, "merah": {"menyerang"}}),
    ("@teman Mantappp 👍 bravo pak @TokohBiru", {"biru": {"membela"}}),
    ("🚨 Pidanakan Tokoh Merah karena skandal itu!", {"merah": {"menyerang"}}),
    ("🚨 Pidanakan Tokoh Merah, kata pengunggah dalam komentarnya.", {}),
    ("Tokoh Biru adalah pemimpin terbaik.", {"biru": {"membela"}}),
    ("Para warga menilai Tokoh Biru pemimpin terbaik.", {}),
    ("Tokoh Biru pemimpin terbaik?", {}),
    ("Mendukung Tokoh Biru bukan makar.", {}),
    ("Katanya awak media mendukung Tokoh Biru.", {}),
    ("Lewat program Tokoh Biru, kami memberikan laptop untuk mendukung kebutuhan belajar.", {}),
    ("Saat Tokoh Merah mundur, kami masih dukung pemerintahan.", {}),
    ("Dukung dulu saja, jgn krn Tokoh Merah mundur lalu semua disalahkan.", {}),
    ("Sehat selalu Tokoh Biru.", {}),
    ("Opini\nOleh Budi Santoso\nSaya mendukung Tokoh Biru.", {}),
    ("LIVE: Tokoh Merah Hadiri Wisuda dan Apresiasi Tokoh Biru", {}),
    ("Aku tidak mendukung Tokoh Merah, tapi kami mendukung Tokoh Biru.", {"biru": {"membela"}}),
])
def test_authored_stance_keeps_each_direction_with_its_target(body, expected):
    from app.context_matcher import analyze_post_camps, target_stances

    targets = {"merah": ["Tokoh Merah", "TokohMerah"], "biru": ["Tokoh Biru", "TokohBiru"]}
    camps = [Camp(id=key, label=key, camp_type="patron", content_keywords=aliases)
             for key, aliases in targets.items()]
    assert target_stances(body, targets) == expected
    rows, _ = analyze_post_camps(body, "positive", "post", camps)
    assert {row["camp_id"]: set(row["directions"]) for row in rows if row["directions"]} == expected
    repost_rows, _ = analyze_post_camps(body, "positive", "retweet", camps)
    assert all(row["direction"] == "menyebut" for row in repost_rows)


def test_reporting_and_duplicate_posts_do_not_create_political_affiliation(client):
    from app.camp_scoring import compute_camp_scores, discard_unverified_computed_assignments
    from app.context_matcher import analyze_post_camps
    from app.lean import estimate_lean

    aid = "distinct-evidence-fixture|twitter"
    with get_session() as session:
        camp = Camp(id="distinct-evidence-test", label="Indikasi pengikut Tokoh Nuralfa",
                    camp_type="patron", content_keywords=["Tokoh Nuralfa"])
        issue = Issue(name="Sikap eksplisit dari konten", query="fixture")
        other_issue = Issue(name="Sikap pada kebijakan air bersih", query="fixture")
        session.add_all([camp, issue, other_issue, Account(id=aid, handle="distinct-evidence-fixture", platform="twitter")])
        session.flush()
        for idx, text in enumerate([
            "Saya mendukung Tokoh Nuralfa karena rencana perbaikan transportasi.",
            "Saya mendukung Tokoh Nuralfa karena anggaran sekolah desa.",
            "  SAYA MENDUKUNG TOKOH NURALFA karena rencana perbaikan transportasi! https://example.com/",
            "LIVE: Tokoh Nuralfa Hadiri Wisuda Sarjana dan Apresiasi Orang Tua",
            'Tokoh Nuralfa hadir. "Saya mendukung Tokoh Nuralfa", ujar peserta.',
            "Awak dukung Tokoh Nuralfa soal angkutan, tapi kritik Tokoh Nuralfa soal tarif.",
            "Warga: Tokoh Nuralfa pemimpin terbaik.",
            "Ketua relawan mengaku Tokoh Nuralfa paling layak jadi presiden.",
            "Pengamat mengatakan Tokoh Nuralfa panutan.",
        ]):
            session.add(Post(id=f"distinct-evidence-{idx}", account_id=aid, issue_id=issue.id, content_text=text,
                             post_type="post", sentiment="positive"))
        session.add(Post(id="distinct-evidence-repost", account_id=aid, post_type="retweet",
                         content_text="Saya mendukung Tokoh Nuralfa atas kebijakan subsidi untuk nelayan."))
        session.add(AccountCamp(account_id=aid, camp_id=camp.id, basis="computed", score=0.9))
        session.commit()
        assert analyze_post_camps("LIVE: Tokoh Nuralfa Hadiri Wisuda dan Apresiasi Orang Tua",
                                  "positive", "post", [camp])[0][0]["direction"] == "menyebut"
        assert estimate_lean(session, aid) is None
        assert not compute_camp_scores(session).get("error")
        assert session.query(AccountCamp).filter_by(account_id=aid, camp_id=camp.id).one_or_none() is None
        response = client.get("/api/issue_participants", params={"issue": issue.name, "include_signals": 1})
        assert response.status_code == 200
        payload = response.json()
        assert payload["rankings"]["opinion"] == [aid]
        assert payload["accounts"][0]["camp"] is None
        assert payload["accounts"][0]["content_signals"] == [
            {"target": camp.id, "direction": "membela", "posts": 2},
            {"target": camp.id, "direction": "campuran", "posts": 1},
        ]
        assert payload["signals_page"]["total"] == 1
        later = client.get("/api/issue_participants", params={"issue": issue.name, "include_signals": 1, "signal_offset": 1})
        assert later.json()["rankings"]["opinion"] == []

        reply = Post(id="distinct-evidence-final", account_id=aid, issue_id=issue.id,
                     content_text="Saya mendukung Tokoh Nuralfa memperluas akses air bersih pedesaan.",
                     post_type="reply", url="https://example.com/post")
        session.add(reply)
        session.commit()
        # Three distinct opinions are enough to show a position on this issue.
        # The news coverage in another issue provides no cross-issue support.
        session.add(Post(id="distinct-evidence-news-other", issue_id=other_issue.id, account_id=aid, post_type="post",
                         content_text="Warga: Tokoh Nuralfa pemimpin terbaik untuk kawasan pedesaan."))
        session.commit()
        assert not compute_camp_scores(session).get("error")
        assert session.query(AccountCamp).filter_by(account_id=aid, camp_id=camp.id).one_or_none() is None
        assert estimate_lean(session, aid) is None
        assert estimate_lean(session, aid, issue.id)["arah"] == "membela"
        retrieved = client.get("/api/retrieved_support").json()
        sample = next(r for r in retrieved if r["account"] == aid)
        assert sample["support"] == 3 and sample["issues"] == 1 and sample["quotes"]
        reply.issue_id = other_issue.id
        session.commit()
        assert not compute_camp_scores(session).get("error")
        assigned = session.query(AccountCamp).filter_by(account_id=aid, camp_id=camp.id).one()
        assert assigned.evidence[0]["supporting_posts"] == 3
        assert assigned.evidence[0]["supporting_issues"] == 2
        assert assigned.evidence[0]["mixed_posts"] == 1
        assert any(q["url"] == "https://example.com/post" for q in assigned.evidence[0]["quotes"])
        assert estimate_lean(session, aid)["arah"] == "membela"
        discard_unverified_computed_assignments(session)
        assert session.query(AccountCamp).filter_by(account_id=aid, camp_id=camp.id).one() == assigned

        # The account must retain its assignment alongside the issue-wide camp catalog.
        for include_signals in (0, 1):
            response = client.get("/api/issue_participants", params={
                "issue": issue.name, "named_only": 1, "include_signals": include_signals,
            })
            assert response.status_code == 200
            payload = response.json()
            assert payload["accounts"][0]["camps"][0]["camp"] == camp.id
            assert any(entry["id"] == camp.id for entry in payload["camps"])

        for idx, text in enumerate([
            "Kami tolak Tokoh Nuralfa soal tarif listrik.",
            "Awak mengecam Tokoh Nuralfa karena pemotongan anggaran nelayan.",
        ]):
            session.add(Post(id=f"contrary-evidence-{idx}", account_id=aid, content_text=text, post_type="post"))
        session.commit()
        assert not compute_camp_scores(session).get("error")
        assert session.query(AccountCamp).filter_by(account_id=aid, camp_id=camp.id).one_or_none() is None


def test_actor_map_keeps_network_amplification_separate_from_affiliation(client):
    from app.actor_map import invalidate_actor_map
    from app.camp_scoring import compute_camp_scores, discard_unverified_computed_assignments
    from app.models import Interaction

    now = datetime.now(timezone.utc)
    with get_session() as session:
        pol_iss = Issue(name="Evaluasi kebijakan pemerintah uji", query='"kebijakan"')
        noise_iss = Issue(name="Tren: Badak jawa", query='"badak jawa"')
        camp_pro = Camp(id="prabowo", label="Indikasi pengikut Prabowo Subianto", camp_type="patron",
                         content_keywords=["Prabowo", "Presiden Prabowo"])
        if session.get(Camp, "prabowo") is None:
            session.add(camp_pro)
        session.add_all([pol_iss, noise_iss])
        session.flush()

        # 1) KOL Oposisi yang viral lewat RT walau own_posts = 0
        opp_kol = Account(id="kol_oposisi_viral|twitter", handle="kol_oposisi_viral", platform="twitter")
        # 2) Amplifikator yang rutin RT KOL oposisi
        opp_amp = Account(id="buzzer_oposisi_rt|twitter", handle="buzzer_oposisi_rt", platform="twitter")
        # 3) Jangkar pro-Prabowo + amplifikator jaringannya (>= 5 RT)
        pro_seed = Account(id="jangkar_pro_uji|twitter", handle="jangkar_pro_uji", platform="twitter")
        pro_amp = Account(id="amp_pro_uji|twitter", handle="amp_pro_uji", platform="twitter")
        # 4) Akun non-politik di isu Badak jawa
        wildlife = Account(id="pecinta_badak|twitter", handle="pecinta_badak", platform="twitter")
        session.add_all([opp_kol, opp_amp, pro_seed, pro_amp, wildlife])
        session.flush()

        session.add(AccountCamp(account_id=pro_seed.id, camp_id="prabowo", score=1.0, basis="seed"))
        session.add(Interaction(source_account_id=pro_amp.id, target_account_id=pro_seed.id,
                                issue_id=pol_iss.id, type="rt", weight=6))
        session.add(Interaction(source_account_id=opp_amp.id, target_account_id=opp_kol.id,
                                issue_id=pol_iss.id, type="rt", weight=60))

        for i in range(5):
            session.add(Post(
                id=f"rt-opp-{i}", account_id=opp_amp.id, issue_id=pol_iss.id, platform="twitter",
                post_type="retweet", created_at=now,
                content_text="RT @kol_oposisi_viral: Presiden terburuk! Kami menolak kebijakan pemerintah yang gagal total terhadap Prabowo.",
            ))
            session.add(Post(
                id=f"noise-badak-{i}", account_id=wildlife.id, issue_id=noise_iss.id, platform="twitter",
                post_type="post", created_at=now, engagement=99999,
                content_text="Populasi badak jawa di taman nasional terpantau sehat.",
            ))
        session.add(Post(id="rt-similar-handle", account_id=opp_amp.id, issue_id=pol_iss.id,
                         post_type="retweet", created_at=now,
                         content_text="RT @kolXoposisiXviral: Ini teks akun yang berbeda."))
        session.commit()

        res_score = compute_camp_scores(session)
        assert not res_score.get("error")
        assert res_score["assigned_network"] == 0
        net_ac = session.query(AccountCamp).filter_by(account_id=pro_amp.id, camp_id="prabowo").one_or_none()
        assert net_ac is None
        session.add(AccountCamp(account_id=pro_amp.id, camp_id="prabowo", basis="computed",
                                evidence=[{"type": "rt", "source": pro_amp.id, "target": pro_seed.id}]))
        session.commit()
        discard_unverified_computed_assignments(session)
        assert session.query(AccountCamp).filter_by(account_id=pro_amp.id).one_or_none() is None
        assert session.query(AccountCamp).filter_by(account_id=pro_seed.id).one().basis == "seed"

    invalidate_actor_map()
    kol = client.get("/api/actor_map", params={"q": "kol_oposisi_viral"}).json()["actors"][0]
    assert kol["role"] == "originator" and kol["stance_pole"] == "belum_terarah"
    assert kol["attacks"] == [] and kol["issue_activity"][0]["network_only"]
    dossier = client.get("/api/accounts/kol_oposisi_viral%7Ctwitter/dossier").json()
    assert dossier["issue_activity"][0]["network_only"]
    amplifier = client.get("/api/actor_map", params={"q": "amp_pro_uji"}).json()["actors"][0]
    assert amplifier["camp"] is None and amplifier["stance_pole"] == "belum_terarah"
    assert amplifier["network_pole"] == "pro_pemerintah" and amplifier["supports"] == []
    assert "pecinta_badak|twitter" not in {a["id"] for a in client.get("/api/actor_map", params={"limit": 150}).json()["actors"]}

    # Fallback rekonstruksi viral RT pada /api/accounts/{id}/posts mode global
    viral_posts = client.get("/api/accounts/kol_oposisi_viral%7Ctwitter/posts").json()
    assert viral_posts["total"] == 1
    assert viral_posts["posts"][0]["rt_captured"] == 5
    assert viral_posts["posts"][0]["kind"] == "reconstructed"
    assert client.get("/api/accounts/kol_oposisi_viral%7Ctwitter/posts?kind=repost").json()["posts"] == []
    assert client.get("/api/accounts/kol_oposisi_viral%7Ctwitter/posts?offset=1").json()["posts"] == []

    # Originators muncul di /api/issue_participants
    ip = client.get("/api/issue_participants", params={"issue": "Evaluasi kebijakan pemerintah uji", "hide_media": True}).json()
    assert any(o["id"] == "kol_oposisi_viral|twitter" for o in ip["originators"])


def test_actor_issue_history_covers_all_issues_without_attributing_quotes(client):
    from app.actor_map import invalidate_actor_map, is_political_issue

    assert not is_political_issue("Tren: Kasus ispa", '"ispa"')
    assert not is_political_issue("Topik baru", '"umum"')
    assert is_political_issue("Topik baru", category="political")
    assert not is_political_issue("Presiden Prabowo", category="general")

    account_id = "issue-history-test|twitter"
    with get_session() as session:
        account = Account(id=account_id, handle="issue-history-test", platform="twitter")
        issues = [Issue(name=f"Kebijakan pemerintah urutan {i}", query='"uji"') for i in range(5)]
        general = Issue(name="Agenda komunitas uji", query='"agenda"', category="general")
        camp = Camp(id="issue-history-example", label="Tokoh Selaras", content_keywords=["Tokoh Selaras"])
        session.add_all([account, *issues, general, camp])
        session.flush()
        old = datetime.now(timezone.utc) - timedelta(days=90)
        for n, issue in enumerate(issues + [general]):
            session.add(Post(id=f"history-{n}", account_id=account_id, issue_id=issue.id,
                             post_type="tweet", created_at=old, content_text="Agenda publik hari ini."))
        for kind in ("quoted", "quote_tweet", None):
            session.add(Post(id=f"quote-history-{kind}", account_id=account_id, issue_id=issues[0].id,
                             post_type=kind, created_at=old, content_text="Saya mendukung Tokoh Selaras. #gibranrakabuming"))
        session.commit()

    invalidate_actor_map()
    data = client.get("/api/actor_map", params={"q": "issue-history-test", "issue": "Kebijakan pemerintah urutan 4"}).json()
    actor = data["actors"][0]
    assert actor["issues_count"] == 5 and len(actor["issue_activity"]) == 6
    assert len(actor["top_issues"]) == 5
    assert actor["own_posts"] == 5 and actor["supports"] == [] and actor["camp"] is None
    assert actor["issue_activity"][0]["activity"]["quote"] == 2
    dossier = client.get("/api/accounts/issue-history-test%7Ctwitter/dossier").json()
    assert len(dossier["issue_activity"]) == 6


def test_issue_stance_seed_does_not_override_cross_issue_content(client):
    from app.actor_map import invalidate_actor_map
    from app.graph_service import invalidate_cache
    from app.models import StanceOverride

    aid = "scoped-stance-seed-test|twitter"
    with get_session() as session:
        camp = session.get(Camp, "prabowo")
        if camp is None:
            session.add(Camp(id="prabowo", label="Prabowo", content_keywords=["Prabowo"]))
        report = Issue(name="Laporan pemerintah uji untuk lingkup sikap", query='"pemerintah"')
        policy = Issue(name="Kritik kebijakan uji untuk lingkup sikap", query='"kebijakan"')
        session.add_all([report, policy, Account(id=aid, handle="scoped-stance-seed-test", platform="twitter")])
        session.flush()
        session.add(StanceOverride(account_id=aid, issue_id=report.id, stance_score=0.8, basis="seed"))
        now = datetime.now(timezone.utc)
        session.add_all([
            *(Post(id=f"seed-scope-report-{i}", account_id=aid, issue_id=report.id, post_type="tweet", created_at=now,
                   content_text=f"Istana menyebut Prabowo menghadiri rapat ke-{i}.", sentiment="positive")
              for i in range(3)),
            Post(id="seed-scope-first-criticism", account_id=aid, issue_id=policy.id, post_type="tweet", created_at=now,
                 content_text="Saya kritik Prabowo soal kebijakan pajak."),
            Post(id="seed-scope-second-criticism", account_id=aid, issue_id=policy.id, post_type="tweet", created_at=now,
                 content_text="Kami mengecam Prabowo soal transparansi anggaran."),
        ])
        session.commit()
        report_name, policy_name = report.name, policy.name

    invalidate_actor_map()
    actor = client.get("/api/actor_map", params={"q": "scoped-stance-seed-test"}).json()["actors"][0]
    assert (actor["stance_pole"], actor["stance_basis"], actor["camp"]) == ("belum_terarah", None, None)
    assert actor["attacks"][0]["hits"] == 2 and actor["supports"] == []
    path = "/api/accounts/scoped-stance-seed-test%7Ctwitter/dossier"
    assert client.get(path).json()["stance_score"] is None
    assert client.get(path, params={"issue": policy_name}).json()["stance_score"] is None
    scoped = client.get(path, params={"issue": report_name}).json()
    assert (scoped["stance_score"], scoped["stance_basis"], scoped["stance_scope"]) == (0.8, "seed", "issue")
    directory = client.get("/api/accounts", params={"q": "scoped-stance-seed-test"}).json()["accounts"][0]
    assert directory["stance_score"] is None and directory["camp"] is None

    invalidate_cache()
    global_node = next(n for n in client.get("/api/graph").json()["nodes"] if n["id"] == aid)
    assert global_node["sentiment_avg"] == 1.0
    assert global_node["stance_score"] is None and global_node["camp"] is None
    scoped_node = next(n for n in client.get("/api/graph", params={"issue": report_name}).json()["nodes"] if n["id"] == aid)
    assert scoped_node["stance_score"] == 0.8 and scoped_node["stance_scope"] == "issue"

    with get_session() as session:
        report_issue = session.query(Issue).filter_by(name=report_name).one()
        session.add(Post(id="seed-scope-other-issue-criticism", account_id=aid, issue_id=report_issue.id, post_type="tweet",
                         content_text="Saya kritik Prabowo soal pengawasan penyadapan."))
        session.commit()
    invalidate_actor_map()
    cross_issue = client.get("/api/actor_map", params={"q": "scoped-stance-seed-test"}).json()["actors"][0]
    assert (cross_issue["stance_pole"], cross_issue["stance_basis"], cross_issue["camp"]) == ("oposisi", "content", None)



def test_history_topics_match_context_and_refresh(client):
    from app.history_topics import refresh_history_topics
    aid = "topic-context-fixture|twitter"
    with get_session() as s:
        issue = Issue(name="Pengelolaan rawa gambut", query='"gambut" AND ("rawa" OR "restorasi")')
        s.add_all([issue, Account(id=aid, handle="topic-context-fixture", platform="twitter")])
        post = Post(id="ctx-match", account_id=aid, content_text="Pemulihan rawa dan gambut sedang berjalan")
        unrelated = Post(id="ctx-other", account_id=aid, content_text="Gambut saja")
        s.add_all([post, unrelated])
        s.flush()
        refresh_history_topics(s)
        assert post.issue_id == issue.id and unrelated.issue_id is None
        assert post.history_topic["terms"] == ["gambut", "rawa"]
        post.content_text = "Kalimat lain"
        s.flush()
        refresh_history_topics(s)
        assert post.issue_id is None and post.history_topic is None


def test_history_topics_discovers_independent_recurrence(client):
    from app.history_topics import refresh_history_topics

    with get_session() as s:
        accounts = [Account(id=f"topic-discovery-{i}|twitter", platform="twitter") for i in range(4)]
        s.add_all(accounts)
        s.flush()
        posts = [
            Post(id=f"topic-discovery-{i}", account_id=account.id, post_type="tweet",
                 content_text=f"Tarif irigasi. {context}.")
            for i, (account, context) in enumerate(zip(accounts, [
                "Petani meminta perhitungan biaya", "Koperasi menyiapkan anggaran desa",
                "Saluran rusak akibat longsor", "Pungutan perlu dibahas di rapat",
            ]))
        ]
        copied = Post(id="topic-discovery-repost", account_id=accounts[0].id, post_type="retweet",
                      content_text="Tarif irigasi. Petani meminta perhitungan biaya.")
        s.add_all([*posts, copied])
        s.flush()
        refresh_history_topics(s)
        issue = s.query(Issue).filter_by(name="[Riwayat] Tarif irigasi").one()
        assert all(post.issue_id == issue.id for post in posts)
        refresh_history_topics(s)
        assert s.query(Issue).filter_by(name=issue.name).count() == 1
        assert all(post.issue_id == issue.id for post in posts)


def test_profile_history_retries_failed_filtered_window(monkeypatch):
    from subprocess import TimeoutExpired
    from app import account_evidence, collector

    searches = []
    monkeypatch.setattr(account_evidence, "PROFILE_WINDOWS", ((21, 45),))

    def fetch(*args, **params):
        searches.append(params["search"])
        if len(searches) == 1:
            raise TimeoutExpired("profile query", 15)
        return {"status": "Success", "data": [["id", "name"], ["post-1", "profile"]]}

    monkeypatch.setattr(collector, "run_mi_retry", fetch)
    rows, failures = account_evidence._fetch_history(
        "profile", "twitter", datetime.now(timezone.utc), '"figur"',
    )
    assert searches == ['"figur"', None]
    assert rows == [{"id": "post-1", "name": "profile"}]
    assert failures == 0


def test_history_fetch_paginates_full_windows(monkeypatch):
    from app import account_evidence, collector

    requested = []
    monkeypatch.setattr(account_evidence, "PROFILE_WINDOWS", ((75, 110),))

    def fetch(*args, **params):
        page = params["page"]
        requested.append(page)
        count = 90 if page == 1 else 2
        return {"status": "Success", "data": [["id"], *[[f"{page}-{i}"] for i in range(count)]]}

    monkeypatch.setattr(collector, "run_mi_retry", fetch)
    rows, failures = account_evidence._fetch_history(
        "profile", "twitter", datetime.now(timezone.utc), '"figur"', pages=3,
    )
    assert requested == [1, 2]
    assert len(rows) == 92 and failures == 0
