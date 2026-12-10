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

    def test_team_profiles_isolation_and_entrance_gate(self) -> None:
        anon_home = self.client.get("/")
        self.assertIn(b"Sign In to Your Individual AR Portfolio Account", anon_home.data)

        login = self.client.post(
            "/api/auth/login",
            json={"email": "sahana@pesce.example", "password": "sahana123"},
        )
        self.assertEqual(login.status_code, 200)
        mine = self.client.get("/api/cards?mine=1").get_json()["cards"]
        self.assertEqual([c["card_id"] for c in mine], ["AR101"])
        self.assertIn("Unity 3D", mine[0]["skills"])

        harsha_client = self.app.test_client()
        self.assertEqual(
            harsha_client.post(
                "/api/auth/login",
                json={"email": "harsha@pesce.example", "password": "harsha123"},
            ).status_code,
            200,
        )
        harsha_mine = harsha_client.get("/api/cards?mine=1").get_json()["cards"]
        self.assertEqual([c["card_id"] for c in harsha_mine], ["AR102"])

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
        self.assertIn("PESCE Mandya", card["resume_summary"])

        vcard = self.client.get("/api/cards/AR101/vcard")
        self.assertEqual(vcard.status_code, 200)
        self.assertIn(b"S Sahana", vcard.data)

    def test_create_card_with_skills_resume_and_public_default(self) -> None:
        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                json={"name": "New Member", "email": "new@pesce.example", "password": "secret123"},
            ).status_code,
            201,
        )
        created = self.client.post(
            "/api/cards",
            json={
                "name": "New Member",
                "designation": "AR Developer",
                "company": "PESCE Mandya",
                "skills": "Unity 3D, C#, Blender",
                "resume_url": "https://example.com/resume.pdf",
                "resume_summary": "Final year CS&E DS student.",
                "model_preset": "torus",
                "require_passcode": True,
                "passcode": "4321",
                "portfolio": [{"title": "AR Campus Map", "tech": "Unity, ARCore", "description": "Nav demo", "url": "https://github.com"}],
            },
        )
        self.assertEqual(created.status_code, 201)
        card = created.get_json()["card"]
        self.assertEqual(card["card_id"], "AR105")
        self.assertTrue(card["is_public"])
        self.assertEqual(card["skills"], ["Unity 3D", "C#", "Blender"])

        # Visible in public Live Registered Business Cards list
        all_ids = [c["card_id"] for c in self.client.get("/api/cards").get_json()["cards"]]
        self.assertIn("AR105", all_ids)

    def test_admin_rbac_and_moderation(self) -> None:
        # Unauthenticated cannot access admin
        self.assertEqual(self.client.get("/api/admin/overview").status_code, 401)
        self.assertEqual(self.client.get("/admin").status_code, 401)

        # Standard user (Harsha) gets 403 Forbidden
        user_client = self.app.test_client()
        self.assertEqual(
            user_client.post(
                "/api/auth/login",
                json={"email": "harsha@pesce.example", "password": "harsha123"},
            ).status_code,
            200,
        )
        self.assertEqual(user_client.get("/api/admin/overview").status_code, 403)
        self.assertEqual(user_client.get("/admin").status_code, 403)
        self.assertEqual(
            user_client.patch("/api/admin/cards/AR101/visibility", json={"is_public": False}).status_code,
            403,
        )

        # Admin (S Sahana) gets full access
        admin_client = self.app.test_client()
        login_res = admin_client.post(
            "/api/auth/login",
            json={"email": "sahana@pesce.example", "password": "sahana123"},
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.get_json()["user"]["role"], "admin")
        self.assertEqual(admin_client.get("/admin").status_code, 200)

        overview = admin_client.get("/api/admin/overview")
        self.assertEqual(overview.status_code, 200)
        data = overview.get_json()
        self.assertGreaterEqual(data["system"]["total_users"], 4)
        self.assertGreaterEqual(data["system"]["total_cards"], 4)

        # Toggle AR102 visibility
        vis = admin_client.patch("/api/admin/cards/AR102/visibility", json={"is_public": False})
        self.assertEqual(vis.status_code, 200)
        self.assertFalse(vis.get_json()["is_public"])

        # Promote Harsha (user #2) then restore
        harsha_id = next(u["id"] for u in data["users"] if u["email"] == "harsha@pesce.example")
        prom = admin_client.patch(f"/api/admin/users/{harsha_id}/role", json={"role": "admin"})
        self.assertEqual(prom.status_code, 200)
        self.assertEqual(prom.get_json()["role"], "admin")


if __name__ == "__main__":
    unittest.main()
