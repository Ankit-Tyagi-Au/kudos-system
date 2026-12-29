import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app, MAX_MESSAGE_LENGTH  # noqa: E402


class KudosTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.app = create_app({"TESTING": True, "DATABASE": self.tmp.name})
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    # helpers
    def login(self, email="alice@example.com", password="password123", client=None):
        client = client or self.client
        return client.post("/api/login", json={"email": email, "password": password})

    def user_id(self, name):
        with self.app.app_context():
            import sqlite3
            db = sqlite3.connect(self.app.config["DATABASE"])
            row = db.execute("SELECT id FROM users WHERE name LIKE ?", (name + "%",)).fetchone()
            db.close()
            return row[0]

    def send(self, message="Thanks for your help!", to="Bob", client=None):
        client = client or self.client
        return client.post("/api/kudos", json={"recipient_id": self.user_id(to), "message": message})

    def admin_client(self):
        c = self.app.test_client()
        self.login("admin@example.com", "admin123", client=c)
        return c


class TestAuthentication(KudosTestCase):
    def test_login_success(self):
        self.assertEqual(self.login().status_code, 200)

    def test_login_wrong_password_gives_generic_message(self):
        r = self.login(password="wrong")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["error"], "Invalid email or password.")

    def test_login_unknown_email_gives_same_message(self):
        r = self.login(email="nobody@example.com")
        self.assertEqual(r.get_json()["error"], "Invalid email or password.")

    def test_api_requires_sign_in(self):
        self.assertEqual(self.client.get("/api/kudos").status_code, 401)
        self.assertEqual(self.client.get("/api/users").status_code, 401)
        self.assertEqual(self.client.post("/api/kudos", json={}).status_code, 401)

    def test_dashboard_redirects_when_signed_out(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_logout(self):
        self.login()
        self.client.post("/api/logout")
        self.assertEqual(self.client.get("/api/kudos").status_code, 401)


class TestCreatingKudos(KudosTestCase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_user_list_excludes_self(self):
        names = [u["name"] for u in self.client.get("/api/users").get_json()]
        self.assertNotIn("Alice Brown", names)
        self.assertIn("Bob Johnson", names)

    def test_create_and_appear_in_feed(self):
        self.assertEqual(self.send().status_code, 201)
        feed = self.client.get("/api/kudos").get_json()["kudos"]
        self.assertEqual(len(feed), 1)
        self.assertEqual(feed[0]["sender"], "Alice Brown")
        self.assertEqual(feed[0]["recipient"], "Bob Johnson")

    def test_empty_message_rejected(self):
        self.assertEqual(self.send(message="   ").status_code, 400)

    def test_500_characters_allowed(self):
        self.assertEqual(self.send(message="a" * MAX_MESSAGE_LENGTH).status_code, 201)

    def test_501_characters_rejected(self):
        self.assertEqual(self.send(message="a" * (MAX_MESSAGE_LENGTH + 1)).status_code, 400)

    def test_missing_recipient_rejected(self):
        r = self.client.post("/api/kudos", json={"message": "Hi"})
        self.assertEqual(r.status_code, 400)

    def test_unknown_recipient_rejected(self):
        r = self.client.post("/api/kudos", json={"recipient_id": 9999, "message": "Hi"})
        self.assertEqual(r.status_code, 400)

    def test_kudos_to_self_rejected(self):
        self.assertEqual(self.send(to="Alice").status_code, 400)

    def test_blocked_word_rejected(self):
        self.assertEqual(self.send(message="You are an idiot").status_code, 400)

    def test_duplicate_rejected(self):
        self.assertEqual(self.send(message="Great job").status_code, 201)
        r = self.send(message="Great job")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already sent", r.get_json()["error"])

    def test_spam_limit_on_sixth_kudos(self):
        for i in range(5):
            self.assertEqual(self.send(message=f"Thanks number {i}").status_code, 201)
        r = self.send(message="One too many")
        self.assertEqual(r.status_code, 429)

    def test_non_json_request_rejected(self):
        r = self.client.post("/api/kudos", data="hello", content_type="text/plain")
        self.assertEqual(r.status_code, 400)


class TestFeed(KudosTestCase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_newest_first(self):
        self.send(message="first")
        self.send(message="second")
        feed = self.client.get("/api/kudos").get_json()["kudos"]
        self.assertEqual([k["message"] for k in feed], ["second", "first"])

    def test_pagination(self):
        import sqlite3
        db = sqlite3.connect(self.app.config["DATABASE"])
        a, b = self.user_id("Alice"), self.user_id("Bob")
        for i in range(25):
            db.execute(
                "INSERT INTO kudos (sender_id, recipient_id, message, created_at) VALUES (?, ?, ?, ?)",
                (a, b, f"msg {i}", f"2026-01-01T00:00:{i:02d}.000Z"),
            )
        db.commit()
        db.close()
        page1 = self.client.get("/api/kudos?page=1").get_json()
        page2 = self.client.get("/api/kudos?page=2").get_json()
        self.assertEqual(len(page1["kudos"]), 20)
        self.assertTrue(page1["has_more"])
        self.assertEqual(len(page2["kudos"]), 5)
        self.assertFalse(page2["has_more"])

    def test_bad_page_number(self):
        self.assertEqual(self.client.get("/api/kudos?page=abc").status_code, 400)


class TestModeration(KudosTestCase):
    def setUp(self):
        super().setUp()
        self.login()
        self.kudos_id = self.send().get_json()["id"]
        self.admin = self.admin_client()

    def feed_count(self):
        return len(self.client.get("/api/kudos").get_json()["kudos"])

    def test_normal_user_cannot_use_admin_api(self):
        self.assertEqual(self.client.get("/api/admin/kudos").status_code, 403)
        r = self.client.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={"reason": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.feed_count(), 1)

    def test_normal_user_cannot_open_moderation_page(self):
        self.assertEqual(self.client.get("/admin").status_code, 403)

    def test_admin_can_open_moderation_page(self):
        self.assertEqual(self.admin.get("/admin").status_code, 200)

    def test_hide_removes_from_feed(self):
        r = self.admin.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={"reason": "Off topic"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.feed_count(), 0)

    def test_hide_requires_reason(self):
        r = self.admin.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.feed_count(), 1)

    def test_reason_too_long(self):
        r = self.admin.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={"reason": "x" * 201})
        self.assertEqual(r.status_code, 400)

    def test_unhide_restores(self):
        self.admin.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={"reason": "Check"})
        self.assertEqual(self.admin.post(f"/api/admin/kudos/{self.kudos_id}/unhide").status_code, 200)
        self.assertEqual(self.feed_count(), 1)

    def test_delete_is_soft_and_permanent_for_feed(self):
        r = self.admin.post(f"/api/admin/kudos/{self.kudos_id}/delete", json={"reason": "Abusive"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.feed_count(), 0)
        items = self.admin.get("/api/admin/kudos?status=deleted").get_json()
        self.assertEqual(len(items), 1)  # still in the database for the audit trail
        self.assertEqual(items[0]["moderation_reason"], "Abusive")

    def test_deleted_kudos_cannot_be_unhidden(self):
        self.admin.post(f"/api/admin/kudos/{self.kudos_id}/delete", json={"reason": "Abusive"})
        r = self.admin.post(f"/api/admin/kudos/{self.kudos_id}/unhide")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.feed_count(), 0)

    def test_audit_fields_saved(self):
        self.admin.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={"reason": "Spam"})
        import sqlite3
        db = sqlite3.connect(self.app.config["DATABASE"])
        row = db.execute(
            "SELECT moderated_by, moderated_at, moderation_reason, is_visible FROM kudos WHERE id = ?",
            (self.kudos_id,),
        ).fetchone()
        db.close()
        self.assertEqual(row[0], self.user_id("Admin"))
        self.assertIsNotNone(row[1])
        self.assertEqual(row[2], "Spam")
        self.assertEqual(row[3], 0)

    def test_unknown_kudos_404(self):
        r = self.admin.post("/api/admin/kudos/9999/hide", json={"reason": "x"})
        self.assertEqual(r.status_code, 404)

    def test_status_filter(self):
        self.admin.post(f"/api/admin/kudos/{self.kudos_id}/hide", json={"reason": "Check"})
        self.assertEqual(len(self.admin.get("/api/admin/kudos?status=hidden").get_json()), 1)
        self.assertEqual(len(self.admin.get("/api/admin/kudos?status=visible").get_json()), 0)
        self.assertEqual(self.admin.get("/api/admin/kudos?status=bogus").status_code, 400)


class TestSecurity(KudosTestCase):
    def test_script_in_message_is_returned_as_plain_json_text(self):
        self.login()
        evil = "<script>alert(1)</script>"
        self.send(message=evil)
        r = self.client.get("/api/kudos")
        self.assertEqual(r.mimetype, "application/json")
        self.assertEqual(r.get_json()["kudos"][0]["message"], evil)

    def test_frontend_never_uses_innerhtml(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "app.js")
        with open(path) as f:
            code = f.read()
        self.assertNotIn("innerHTML", code.replace("never innerHTML", ""))

    def test_sql_injection_attempt_in_login(self):
        r = self.login(email="' OR 1=1 --", password="x")
        self.assertEqual(r.status_code, 401)

    def test_passwords_are_hashed(self):
        import sqlite3
        db = sqlite3.connect(self.app.config["DATABASE"])
        hashes = [r[0] for r in db.execute("SELECT password_hash FROM users")]
        db.close()
        self.assertTrue(all("password123" not in h and "admin123" not in h for h in hashes))

    def test_session_cookie_flags(self):
        r = self.login()
        cookie = r.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)


if __name__ == "__main__":
    unittest.main(verbosity=2)
