SETTINGS = "/api/v1/settings"


def test_settings_defaults_update_and_permissions(client, admin_headers, operator_headers):
    assert client.get(SETTINGS, headers=operator_headers).status_code == 403
    default = client.get(SETTINGS, headers=admin_headers).json()
    assert default["alert_recipients"] == [] and default["retention_days"] == 30

    res = client.put(SETTINGS, headers=admin_headers, json={"alert_recipients": ["a@example.com"]})
    assert res.json()["alert_recipients"] == ["a@example.com"]
    res = client.put(SETTINGS, headers=admin_headers, json={"retention_days": 7})
    assert res.json()["retention_days"] == 7
    assert res.json()["alert_recipients"] == ["a@example.com"]  # untouched fields persist


def test_settings_validation(client, admin_headers):
    bad = client.put(SETTINGS, headers=admin_headers, json={"alert_recipients": ["nope"]})
    assert bad.status_code == 422
