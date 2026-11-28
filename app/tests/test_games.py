def _create(client, home="Canucks", away="Oilers"):
    return client.post("/api/games", json={"home": home, "away": away})


def test_create_and_get_game(client):
    resp = _create(client)
    assert resp.status_code == 201
    game = resp.get_json()
    assert game["home"] == "Canucks" and game["status"] == "scheduled"
    assert client.get(f"/api/games/{game['id']}").get_json()["away"] == "Oilers"


def test_list_and_filter(client):
    a = _create(client).get_json()
    _create(client, "Leafs", "Habs")
    client.post(f"/api/games/{a['id']}/score", json={"team": "home", "points": 1})
    assert client.get("/api/games").get_json()["count"] == 2
    live = client.get("/api/games?status=live").get_json()
    assert [g["id"] for g in live["games"]] == [a["id"]]


def test_scoring_updates_and_goes_live(client):
    gid = _create(client).get_json()["id"]
    client.post(f"/api/games/{gid}/score", json={"team": "home", "points": 2})
    game = client.post(f"/api/games/{gid}/score", json={"team": "away", "points": 1}).get_json()
    assert (game["home_score"], game["away_score"], game["status"]) == (2, 1, "live")


def test_final_game_rejects_scores(client):
    gid = _create(client).get_json()["id"]
    client.post(f"/api/games/{gid}/status", json={"status": "final"})
    resp = client.post(f"/api/games/{gid}/score", json={"team": "home"})
    assert resp.status_code == 400


def test_validation_errors(client):
    assert client.post("/api/games", json={"home": "A"}).status_code == 400
    assert _create(client, "Same", "same").status_code == 400
    assert _create(client, "x" * 65, "B").status_code == 400
    gid = _create(client).get_json()["id"]
    assert client.post(f"/api/games/{gid}/score", json={"team": "ref"}).status_code == 400
    assert client.post(f"/api/games/{gid}/score", json={"team": "home", "points": 0}).status_code == 400
    assert client.post(f"/api/games/{gid}/score", json={"team": "home", "points": True}).status_code == 400
    assert client.post(f"/api/games/{gid}/status", json={"status": "paused"}).status_code == 400


def test_missing_game_is_404(client):
    assert client.get("/api/games/999").status_code == 404
    assert client.post("/api/games/999/score", json={"team": "home"}).status_code == 404
    assert client.post("/api/games/999/status", json={"status": "live"}).status_code == 404


def test_unknown_route_and_method(client):
    assert client.get("/nope").get_json() == {"error": "not found"}
    assert client.delete("/api/games").status_code == 405
