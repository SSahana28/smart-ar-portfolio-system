"""Unit and integration tests for Smart AR-Based Interactive Business Card & Portfolio System."""

from __future__ import annotations

import os
import tempfile
import unittest


class SmartARPortfolioTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.environ["DATABASE_PATH"] = os.path.join(self.tmp_dir.name, "test_smart_ar.db")

        import backend.db as db
        import app as app_module

        db.init_db()
        app_module.app.config["TESTING"] = True
        self.app = app_module.app
        self.client = app_module.app.test_client()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_all_pages_and_health(self) -> None:
        for path in ("/", "/account", "/scanner", "/studio", "/blueprint", "/card/AR101", "/health"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, f"Failed on {path}")

        bp = self.client.get("/blueprint")
        self.assertIn(b"PT-01", bp.data)
        self.assertIn(b"ARPortfolioClient", bp.data)

        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest.get_json()["display"], "standalone")

        sw = self.client.get("/sw.js")
        self.assertEqual(sw.status_code, 200)
        self.assertEqual(sw.headers.get("Service-Worker-Allowed"), "/")

        for icon_path in ("/static/icons/icon-192.png", "/static/icons/icon-512.png"):
            self.assertEqual(self.client.get(icon_path).status_code, 200)

        for model in ("polyhedron", "torus", "cube", "dna"):
            self.assertEqual(self.client.get(f"/static/models/{model}.obj").status_code, 200)
            self.assertEqual(self.client.get(f"/static/models/{model}.mtl").status_code, 200)

    def test_team_profiles_isolation_and_entrance_gate(self) -> None:
        anon_home = self.client.get("/")
        self.assertIn(b"Sign In to Your Individual AR Portfolio Account", anon_home.data)

        login = self.client.post(
            "/api/auth/login",
            json={"email": "ssahana932005@gmail.com", "password": "sahana123"},
        )
        self.assertEqual(login.status_code, 200)
        mine = self.client.get("/api/cards?mine=1").get_json()["cards"]
        self.assertEqual([c["card_id"] for c in mine], ["AR101"])
        self.assertIn("Unity 3D", mine[0]["skills"])

        other_client = self.app.test_client()
        self.assertEqual(
            other_client.post(
                "/api/auth/register",
                json={"name": "Guest User", "email": "guest@smartar.app", "password": "guest123"},
            ).status_code,
            201,
        )
        other_mine = other_client.get("/api/cards?mine=1").get_json()["cards"]
        self.assertEqual(other_mine, [])

    def test_skills_resume_and_security_gate(self) -> None:
        # Locked before PIN verification
        locked = self.client.get("/api/cards/AR101").get_json()["card"]
        self.assertTrue(locked["locked"])
        self.assertEqual(locked["skills"], [])
        self.assertEqual(locked["resume_summary"], "")
        self.assertEqual(self.client.get("/api/cards/AR101/vcard").status_code, 403)

        # Wrong PIN rejected
        self.assertEqual(self.client.post("/api/cards/AR101/unlock", json={"passcode": "9999"}).status_code, 401)

        # Correct PIN unlocks Skills, Resume, Projects & vCard
        ok = self.client.post("/api/cards/AR101/unlock", json={"passcode": "1234"})
        self.assertEqual(ok.status_code, 200)
        card = ok.get_json()["card"]
        self.assertFalse(card["locked"])
        self.assertIn("Vuforia SDK", card["skills"])
        self.assertIn("Augmented Reality", card["resume_summary"])

        vcard = self.client.get("/api/cards/AR101/vcard")
        self.assertEqual(vcard.status_code, 200)
        self.assertIn(b"Sahana", vcard.data)

        card_html = self.client.get("/card/AR101")
        self.assertEqual(card_html.status_code, 200)
        self.assertIn(b"mail.google.com/mail/?view=cm", card_html.data)
        self.assertIn(b"Copy Email", card_html.data)

    def test_create_card_with_skills_resume_and_public_default(self) -> None:
        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                json={"name": "New Member", "email": "new@smartar.app", "password": "secret123"},
            ).status_code,
            201,
        )
        created = self.client.post(
            "/api/cards",
            json={
                "name": "New Member",
                "designation": "AR Developer",
                "company": "Smart AR Studio",
                "skills": "Unity 3D, C#, Blender",
                "resume_url": "https://example.com/resume.pdf",
                "resume_summary": "Full-stack AR engineer.",
                "model_preset": "torus",
                "require_passcode": True,
                "passcode": "4321",
                "portfolio": [{"title": "AR Campus Map", "tech": "Unity, ARCore", "description": "Nav demo", "url": "https://github.com"}],
            },
        )
        self.assertEqual(created.status_code, 201)
        card = created.get_json()["card"]
        self.assertEqual(card["card_id"], "AR102")
        self.assertTrue(card["is_public"])
        self.assertEqual(card["skills"], ["Unity 3D", "C#", "Blender"])

        # Visible in public Live Registered Business Cards list
        all_ids = [c["card_id"] for c in self.client.get("/api/cards").get_json()["cards"]]
        self.assertIn("AR102", all_ids)

    def test_admin_rbac_and_moderation(self) -> None:
        # Unauthenticated cannot access admin
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)
        self.assertEqual(self.client.get("/admin").status_code, 401)

        # Standard registered user gets 403 Forbidden
        user_client = self.app.test_client()
        self.assertEqual(
            user_client.post(
                "/api/auth/register",
                json={"name": "Regular User", "email": "regular@smartar.app", "password": "user1234"},
            ).status_code,
            201,
        )
        self.assertEqual(user_client.get("/api/admin/overview").status_code, 403)
        self.assertEqual(user_client.get("/admin").status_code, 403)
        self.assertEqual(
            user_client.patch("/api/admin/cards/AR101/visibility", json={"is_public": False}).status_code,
            403,
        )

        # Admin (Sahana / ssahana932005@gmail.com) gets full access
        admin_client = self.app.test_client()
        login_res = admin_client.post(
            "/api/auth/login",
            json={"email": "ssahana932005@gmail.com", "password": "sahana123"},
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.get_json()["user"]["role"], "admin")
        self.assertEqual(admin_client.get("/admin").status_code, 200)

        overview = admin_client.get("/api/admin/overview")
        self.assertEqual(overview.status_code, 200)
        data = overview.get_json()
        self.assertEqual(data["system"]["total_users"], 2)
        self.assertEqual(data["system"]["total_cards"], 1)

        # Toggle AR101 visibility
        vis = admin_client.patch("/api/admin/cards/AR101/visibility", json={"is_public": False})
        self.assertEqual(vis.status_code, 200)
        self.assertFalse(vis.get_json()["is_public"])

        # Promote regular user to admin
        reg_id = next(u["id"] for u in data["users"] if u["email"] == "regular@smartar.app")
        prom = admin_client.patch(f"/api/admin/users/{reg_id}/role", json={"role": "admin"})
        self.assertEqual(prom.status_code, 200)
        self.assertEqual(prom.get_json()["role"], "admin")

        # Non-admin cannot reset another user's password (after demoting regular user back to user)
        admin_client.patch(f"/api/admin/users/{reg_id}/role", json={"role": "user"})
        self.assertEqual(
            user_client.patch(f"/api/admin/users/{reg_id}/password", json={"password": "hacked12"}).status_code,
            403,
        )

        # Admin password reset validates length (>= 6) and updates login credentials
        self.assertEqual(
            admin_client.patch(f"/api/admin/users/{reg_id}/password", json={"password": "123"}).status_code,
            400,
        )
        reset_res = admin_client.patch(
            f"/api/admin/users/{reg_id}/password",
            json={"password": "newpass99"},
        )
        self.assertEqual(reset_res.status_code, 200)
        self.assertTrue(reset_res.get_json()["password_reset"])

        # User cannot log in with old password, succeeds with reset password
        verify_client = self.app.test_client()
        self.assertEqual(
            verify_client.post(
                "/api/auth/login",
                json={"email": "regular@smartar.app", "password": "user1234"},
            ).status_code,
            401,
        )
        self.assertEqual(
            verify_client.post(
                "/api/auth/login",
                json={"email": "regular@smartar.app", "password": "newpass99"},
            ).status_code,
            200,
        )

    def test_legacy_admin_migration_preserves_real_admin_and_removes_demo(self) -> None:
        import backend.db as db
        from werkzeug.security import generate_password_hash

        # Simulate pre-migration DB having legacy demo admin owning AR101 + registered user ssahana932005@gmail.com
        with db.get_connection() as conn:
            conn.execute("DELETE FROM app_meta")
            conn.execute("UPDATE users SET email = 'sahana@smartar.app', name = 'S Sahana' WHERE LOWER(email) = 'ssahana932005@gmail.com'")
            conn.execute("UPDATE cards SET email = 'sahana@smartar.app', name = 'S Sahana' WHERE card_id = 'AR101'")
            db.insert_returning_id(
                conn,
                "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                ("Sahana", "ssahana932005@gmail.com", generate_password_hash("user-custom-pw"), "user", db.utc_now_iso()),
            )

        db.init_db()

        # Legacy demo admin is removed; ssahana932005@gmail.com cannot login with old demo email
        self.assertEqual(
            self.client.post("/api/auth/login", json={"email": "sahana@smartar.app", "password": "sahana123"}).status_code,
            401,
        )
        # Registered user preserves custom password, is promoted to admin, and inherits AR101
        login_res = self.client.post(
            "/api/auth/login",
            json={"email": "ssahana932005@gmail.com", "password": "user-custom-pw"},
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.get_json()["user"]["role"], "admin")
        mine = self.client.get("/api/cards?mine=1").get_json()["cards"]
        self.assertEqual([c["card_id"] for c in mine], ["AR101"])
        self.assertEqual(mine[0]["email"], "ssahana932005@gmail.com")

    def test_login_three_strikes_lockout_try_after_2_min(self) -> None:
        from datetime import datetime, timedelta, timezone
        import backend.db as db

        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                json={"name": "Lock User", "email": "lock@smartar.app", "password": "rightpw123"},
            ).status_code,
            201,
        )
        self.client.post("/api/auth/logout")

        for expected_status in (401, 401):
            r = self.client.post(
                "/api/auth/login",
                json={"email": "lock@smartar.app", "password": "wrongpw"},
            )
            self.assertEqual(r.status_code, expected_status)

        r3 = self.client.post(
            "/api/auth/login",
            json={"email": "lock@smartar.app", "password": "wrongpw"},
        )
        self.assertEqual(r3.status_code, 429)
        self.assertIn("Try after 2 min", r3.get_json()["error"])

        # Locked even with right password during 2-min cooldown
        r_blocked = self.client.post(
            "/api/auth/login",
            json={"email": "lock@smartar.app", "password": "rightpw123"},
        )
        self.assertEqual(r_blocked.status_code, 429)
        self.assertIn("Try after 2 min", r_blocked.get_json()["error"])

        # After cooldown expires, right password succeeds
        expired = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        with db.get_connection() as conn:
            conn.execute("UPDATE users SET locked_until = ? WHERE email = ?", (expired, "lock@smartar.app"))
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "lock@smartar.app", "password": "rightpw123"},
            ).status_code,
            200,
        )

    def test_forgot_password_email_otp_and_reset(self) -> None:
        import re
        from unittest.mock import MagicMock, patch

        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                json={"name": "OTP User", "email": "otpuser@smartar.app", "password": "oldpass123"},
            ).status_code,
            201,
        )
        self.client.post("/api/auth/logout")

        # Fails gracefully with 503 if SMTP is not configured
        os.environ.pop("SMTP_USER", None)
        os.environ.pop("SMTP_PASS", None)
        self.assertEqual(
            self.client.post("/api/auth/forgot-password", json={"email": "otpuser@smartar.app"}).status_code,
            503,
        )

        # With SMTP configured, sends 6-digit OTP and allows resetting password
        sent_messages = []
        mock_smtp_instance = MagicMock()
        mock_smtp_instance.__enter__.return_value = mock_smtp_instance
        mock_smtp_instance.send_message.side_effect = lambda msg: sent_messages.append(msg.get_content())

        with patch.dict(os.environ, {"SMTP_USER": "sender@example.com", "SMTP_PASS": "apppass"}):
            with patch("smtplib.SMTP", return_value=mock_smtp_instance):
                res = self.client.post(
                    "/api/auth/forgot-password",
                    json={"email": "otpuser@smartar.app"},
                )
                self.assertEqual(res.status_code, 200)
                self.assertEqual(len(sent_messages), 1)

        otp_match = re.search(r"(\d{6})", sent_messages[0])
        self.assertIsNotNone(otp_match)
        otp = otp_match.group(1)

        # Wrong OTP rejected
        self.assertEqual(
            self.client.post(
                "/api/auth/reset-password",
                json={"email": "otpuser@smartar.app", "otp": "000000" if otp != "000000" else "111111", "password": "newpass99"},
            ).status_code,
            401,
        )

        # Valid OTP resets password cleanly
        reset_ok = self.client.post(
            "/api/auth/reset-password",
            json={"email": "otpuser@smartar.app", "otp": otp, "password": "newpass99"},
        )
        self.assertEqual(reset_ok.status_code, 200)

        # Old password rejected, new password succeeds
        self.assertEqual(
            self.client.post("/api/auth/login", json={"email": "otpuser@smartar.app", "password": "oldpass123"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post("/api/auth/login", json={"email": "otpuser@smartar.app", "password": "newpass99"}).status_code,
            200,
        )


if __name__ == "__main__":
    unittest.main()
